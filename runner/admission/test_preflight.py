"""Moved from the source project and adapted: preflight rejects real admission failure classes without publishing a
status, the ready phase gates the head first, and an unreachable evidence root or API refuses. Example data only."""
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import URLError

from runner.admission import preflight
from runner.admission.metadata import AdmissionError, AdmissionPending
from runner.admission.preflight import Project, main, ready_preflight, verify_live
from runner.admission.reconcile.wiring import UNBOUND
from runner.admission.test_candidate import BRANCH, HEAD, PARENT, REVIEW_GRAMMAR, pr
from runner.admission.test_decide import FakeDropbox, FakeGitHub
from runner.admission.test_metadata import GRAMMAR, REF, record

GOVERNANCE = ["example/Dev/00-START-HERE.md", "example/Dev/AGENTS.md"]
ACTIVE, PACK, PACKET = "example/Metadata/ACTIVE.json", "c" * 64, "PLAN-EX-001/LOAD1.1"
VALUES = {"repository": {"slug": "example/project", "integration_branch": BRANCH}, "checks": {"required": ["Build", "Test"]},
          "records": {"review_trailer": REVIEW_GRAMMAR.trailer, "agent_review_type": REVIEW_GRAMMAR.agent_type,
                      "review_execution_type": REVIEW_GRAMMAR.execution_type, "signature_domain": REVIEW_GRAMMAR.domain},
          "evidence": {"ref_pattern": GRAMMAR.reference.pattern, "tree": "example", "active": "Metadata/ACTIVE.json",
                       "read_roots": ["/example/Dev", "/example/Metadata"], "required_reads": ["/" + n for n in GOVERNANCE + [ACTIVE]]}}
RULES = SimpleNamespace(metadata=GRAMMAR, read_roots=tuple(VALUES["evidence"]["read_roots"]))
KEYS = ("review-key", "execution-key")


def project(home="/nonexistent-home"):
    return Project(VALUES, RULES, home)


def digest(name):
    return hashlib.sha256(name.encode()).hexdigest()


class Readiness(unittest.TestCase):
    def ready(self, github=None, records=None, clock=lambda: 150):
        """`ready_preflight` with the gate and the signature check stood in for: each has its own specs."""
        gate = self.enterContext(mock.patch.object(preflight, "gate"))
        self.enterContext(mock.patch.object(preflight, "head_packet", return_value=PACKET))
        self.enterContext(mock.patch.object(preflight, "authenticate_review"))
        ready_preflight(225, PARENT, HEAD, github or FakeGitHub(), records or FakeDropbox(), KEYS, clock, project())
        return gate

    def test_a_reviewed_head_with_green_checks_passes_without_a_publisher(self):
        github = FakeGitHub()
        self.ready(github).assert_called_once_with("preflight", PACKET, HEAD, None)
        self.assertEqual(github.statuses, [])

    def test_a_missing_review_reference_or_a_wrong_local_base_fails(self):
        for changes in ({"body": ""}, {"base": {"ref": BRANCH, "sha": "f" * 40}}):
            github = FakeGitHub()
            github.pr = lambda _: pr(**changes)
            with self.subTest(changes=changes), self.assertRaises(AdmissionError):
                self.ready(github)

    def test_a_missing_failed_or_skipped_required_check_fails(self):
        for verdict in ("missing", "failure", "skipped"):
            github = FakeGitHub()
            github.checks = [] if verdict == "missing" else [dict(github.checks[0], conclusion=verdict)]
            with self.subTest(verdict=verdict), self.assertRaisesRegex(AdmissionError, "required check Build"):
                self.ready(github)

    def test_a_changed_head_or_an_expiring_review_fails(self):
        with self.assertRaisesRegex(AdmissionError, "state changed"):
            self.ready(FakeGitHub(change_head=True))
        times = iter([150, 200])
        with self.assertRaisesRegex(AdmissionError, "stale"):
            self.ready(clock=lambda: next(times))

    def test_the_profile_names_the_branch_and_the_checks(self):
        github = FakeGitHub()
        github.pr = lambda _: pr(base={"ref": "elsewhere", "sha": PARENT})
        with self.assertRaisesRegex(AdmissionError, "targeting next"):
            self.ready(github)


class SyncTree:
    """A temporary owner-private Dropbox tree, its private configuration and a live record."""
    def __init__(self, directory):
        self.root, self.config = Path(directory) / "dropbox", Path(directory) / "admission.json"
        for name in GOVERNANCE:
            self.write(name, name.encode())
        self.write(ACTIVE, json.dumps({"docs_pack_manifest_sha256": PACK}).encode())
        self.root.chmod(0o700)
        self.configure({"dropbox_local_path": str(self.root)})

    def write(self, name, data):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_bytes(data)

    def configure(self, value):
        self.config.write_text(json.dumps(value))
        self.config.chmod(0o600)

    def live_record(self):
        reads = [{"path": "/" + name, "file_id": "id", "sha256": digest(name)} for name in GOVERNANCE]
        reads.append({"path": "/" + ACTIVE, "file_id": "id", "sha256": "f" * 64})
        return dict(record(), docs_pack_manifest_sha256=PACK, dropbox_reads=reads)


class LiveEvidence(unittest.TestCase):
    """The commits phase compares read evidence with live bytes from the configured root."""
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tree = SyncTree(self.dir)
        repo = self.dir / "repo"
        repo.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(repo)
        for args in (["init", "-q"], ["config", "user.name", "Synthetic"], ["config", "user.email", "f@e.invalid"],
                     ["config", "commit.gpgsign", "false"], ["commit", "--allow-empty", "-qm", "chore: base"]):
            self.git(*args)
        self.base = self.git("rev-parse", "HEAD")
        Path("demo").write_bytes(b"demo")
        self.git("add", "demo")
        self.git("commit", "-qm", "chore: candidate\n\nExample-Evidence: " + REF)
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", *args], stderr=subprocess.PIPE).decode().strip()

    def run_preflight(self, evidence, config=None, root=None):
        evidence["base_sha"] = self.base
        evidence["local_candidate"] = {"paths": {"demo": {"sha256": hashlib.sha256(b"demo").hexdigest(), "bytes": 4}}}
        cache = self.dir / "records.json"
        cache.write_text(json.dumps({REF: evidence}))
        out, err = io.StringIO(), io.StringIO()
        args = ["--base", self.base, "--head", self.head, "--records", str(cache), "--config", str(config or self.tree.config)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(preflight, "dropbox_root", return_value=root) if root else contextlib.nullcontext():
            return main(args, project(str(self.dir))), out.getvalue(), err.getvalue()

    def test_a_valid_record_passes_end_to_end(self):
        code, out, _ = self.run_preflight(self.tree.live_record())
        self.assertEqual((code, "Commit evidence preflight passed" in out), (0, True))

    def test_a_stale_governance_hash_is_refused_naming_the_path_and_the_remedy(self):
        stale = self.tree.live_record()
        stale["dropbox_reads"][1]["sha256"] = "b" * 64
        code, _, err = self.run_preflight(stale)
        self.assertEqual((code, GOVERNANCE[1] in err, "rebuild the external record" in err), (1, True, True))

    def test_a_pack_digest_that_differs_from_the_profiles_active_file_is_refused_and_active_itself_may_move(self):
        self.tree.write(ACTIVE, json.dumps({"docs_pack_manifest_sha256": "d" * 64}).encode())
        code, _, err = self.run_preflight(self.tree.live_record())
        self.assertEqual((code, "docs_pack_manifest_sha256" in err), (1, True))
        self.tree.write(ACTIVE, json.dumps({"docs_pack_manifest_sha256": PACK, "moving": "pointer"}).encode())
        self.assertEqual(self.run_preflight(self.tree.live_record())[0], 0)

    def test_without_a_root_the_check_fails_closed_naming_the_setting(self):
        self.tree.configure({"repository": "example/project"})
        for config in (self.tree.config, self.dir / "absent.json"):
            with self.subTest(config=config.name):
                code, _, err = self.run_preflight(self.tree.live_record(), config)
                self.assertEqual((code, "dropbox_local_path" in err), (1, True))

    def test_a_group_readable_configuration_is_refused(self):
        self.tree.config.chmod(0o644)
        self.assertEqual(self.run_preflight(self.tree.live_record())[0], 1)

    def test_offline_the_check_refuses_rather_than_passes(self):
        """The sync root vanishes after the configuration was read (Dropbox offline, a drive gone): exit 1, one FAIL
        line naming it, never the passed line and never a traceback."""
        code, out, err = self.run_preflight(self.tree.live_record(), root=str(self.dir / "gone"))
        self.assertEqual((code, "passed" in out, "Traceback" in err, any(line.startswith("FAIL: ") for line in err.splitlines())), (1, False, False, True))
        with self.assertRaises(AdmissionPending):
            verify_live(self.tree.live_record(), str(self.dir / "gone"), VALUES)

    def test_the_active_path_and_the_read_roots_are_the_profiles(self):
        moved = dict(VALUES, evidence=dict(VALUES["evidence"], active="Metadata/OTHER.json"))
        with self.assertRaisesRegex(AdmissionError, "missing, unreadable"):
            verify_live(self.tree.live_record(), str(self.tree.root), moved)
        narrow = dict(VALUES, evidence=dict(VALUES["evidence"], read_roots=["/example/Dev"]))
        with self.assertRaisesRegex(AdmissionError, "not a readable evidence path"):
            verify_live(self.tree.live_record(), str(self.tree.root), narrow)

    def test_a_rebuilt_record_at_the_same_path_passes_and_a_stale_one_does_not(self):
        stale = self.tree.live_record()
        stale["dropbox_reads"][0]["sha256"] = "b" * 64
        with self.assertRaisesRegex(AdmissionError, "rebuild the external record"):
            verify_live(stale, str(self.tree.root), VALUES)
        self.assertIsNone(verify_live(self.tree.live_record(), str(self.tree.root), VALUES))


class GateBeforeReadiness(unittest.TestCase):
    """`ready_preflight` runs the reconciliation gate first: the hook's verb, the packet through `packet_id`."""
    ARGS = ["--base", PARENT, "--head", HEAD, "--phase", "ready", "--pr", "225"]

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, GITHUB_TOKEN="stub-env-token", DROPBOX_READ_TOKEN="stub-dropbox-token"))
        os.environ.pop("GH_TOKEN", None)
        self.enterContext(mock.patch.object(preflight, "authenticate_review"))
        self.github = FakeGitHub()
        self.enterContext(mock.patch.object(preflight, "GitHub", return_value=self.github))
        self.enterContext(mock.patch.object(preflight, "Dropbox", return_value=FakeDropbox()))

    def run_main(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return main(self.ARGS, project()), out.getvalue(), err.getvalue()

    def test_the_head_is_bound_through_packet_id_alone_and_the_gate_runs_first(self):
        source, read = mock.Mock(), mock.Mock()
        source.return_value.commit_message.return_value = "message"
        bind = self.enterContext(mock.patch.object(preflight, "packet_id", return_value=PACKET))
        self.enterContext(mock.patch.object(preflight, "GitSource", source))
        self.enterContext(mock.patch.object(preflight, "dropbox_reader", return_value=read))
        gate = self.enterContext(mock.patch.object(preflight, "gate"))
        ready_preflight(225, PARENT, HEAD, self.github, FakeDropbox(), KEYS, lambda: 150, project("/home"), gate_timeout=7)
        bind.assert_called_once_with("message", read, GRAMMAR)
        gate.assert_called_once_with("preflight", PACKET, HEAD, 7)

    def test_an_unreadable_message_or_private_setting_binds_nothing_and_still_reaches_the_gate(self):
        for name, source, reader in (("no such commit", mock.Mock(side_effect=OSError("no git")), mock.Mock()),
                                     ("no private setting", mock.Mock(), mock.Mock(side_effect=ValueError("setting")))):
            with self.subTest(name=name), mock.patch.object(preflight, "gate") as gate, \
                    mock.patch.object(preflight, "GitSource", source), mock.patch.object(preflight, "dropbox_reader", reader):
                ready_preflight(225, PARENT, HEAD, FakeGitHub(), FakeDropbox(), KEYS, lambda: 150, project())
                gate.assert_called_once_with("preflight", UNBOUND, HEAD, None)

    def test_a_refused_gate_a_timeout_and_an_unrunnable_verb_each_give_one_fail_line_and_exit_1(self):
        cases = (("exit 1", mock.Mock(return_value=SimpleNamespace(returncode=1)), "the reconciliation gate exited 1 for " + HEAD),
                 ("exit 2", mock.Mock(return_value=SimpleNamespace(returncode=2)), "the reconciliation gate exited 2 for " + HEAD),
                 ("timeout", mock.Mock(side_effect=subprocess.TimeoutExpired("gate", 1)), "the reconciliation gate did not finish within"),
                 ("no interpreter", mock.Mock(side_effect=OSError("gone")), "the reconciliation gate could not run"))
        for name, runner, expected in cases:
            with self.subTest(name=name), mock.patch.object(preflight.subprocess, "run", runner), \
                    mock.patch.object(preflight, "head_packet", return_value=PACKET):
                code, out, err = self.run_main()
                self.assertEqual((code, out, "Traceback" in err), (1, "", False))
                self.assertEqual([line for line in err.splitlines() if line.startswith("FAIL:")][0].startswith("FAIL: " + expected), True)

    def test_the_gate_child_is_the_cli_with_the_token_in_its_environment_alone(self):
        for name, environment, token in (("GITHUB_TOKEN", {"GITHUB_TOKEN": "stub-env-token"}, "stub-env-token"),
                                         ("GH_TOKEN", {"GITHUB_TOKEN": "", "GH_TOKEN": "stub-gh-token"}, "stub-gh-token")):
            with self.subTest(name=name), mock.patch.dict(os.environ, environment), \
                    mock.patch.object(preflight.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                self.assertIsNone(preflight.gate("preflight", "unbound", HEAD, 5))
                command, options = run.call_args.args[0], run.call_args.kwargs
                self.assertEqual(command[1:], ["-B", "-m", "runner.admission.cli", "gate", "--checkpoint", "preflight",
                                               "--packet", "unbound", "--candidate", HEAD])
                self.assertEqual((options["env"]["GH_TOKEN"], options["env"]["PYTHONPATH"], options["timeout"]),
                                 (token, preflight.TOOL, 5))
                self.assertNotIn(token, " ".join(command))
        self.assertTrue((Path(preflight.TOOL) / "runner/admission/cli.py").is_file())

    def test_without_a_token_the_gate_is_not_run(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "", "GH_TOKEN": ""}), \
                mock.patch.object(preflight, "api_token", return_value=""), \
                mock.patch.object(preflight.subprocess, "run") as run, self.assertRaisesRegex(AdmissionError, re.escape(preflight.NO_TOKEN)):
            preflight.gate("preflight", PACKET, HEAD)
        run.assert_not_called()

    def test_missing_credentials_and_a_ready_cache_fail_closed(self):
        args = ["--base", PARENT, "--head", HEAD]
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(args, project()), 1)
            self.assertEqual(main(args + ["--phase", "ready", "--pr", "225", "--records", "/cache"], project()), 1)

    def test_an_unreachable_api_in_the_ready_phase_refuses_rather_than_passes(self):
        self.github.pr = mock.Mock(side_effect=URLError("offline"))
        with mock.patch.object(preflight, "gate"), mock.patch.object(preflight, "head_packet", return_value=PACKET):
            code, out, err = self.run_main()
        self.assertEqual((code, "passed" in out, any(line.startswith("FAIL: ") for line in err.splitlines())), (1, False, True))


if __name__ == "__main__":
    unittest.main()
