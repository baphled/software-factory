"""Owning tests for runner.py, moved from the source project's runner tests and adapted: the gate the publisher is
handed as `extra_checks`, driven directly (the publisher's own scan is the worker's, job 8a). Example data only."""
import copy
import hashlib
import io
import itertools
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError

from runner.admission.dropbox import LocalDropbox
from runner.admission.metadata import AdmissionError
from runner.admission.reconcile import runner
from runner.admission.reconcile.config import CONTEXTS
from runner.admission.reconcile.evidence import load
from runner.admission.reconcile.gate import decide
from runner.admission.reconcile.runner import API_ONLY, NO_ROOT, gate
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.test_gate import (ACTIVATION_REF, ADMISSION, ADMISSION_RECORD, APPROVAL_REF, HEAD, NEEDS, PACKET,
                                                  PACKET_RECORD, PACKET_REF, PLAN_BYTES, PLAN_REF, RECEIPT, RULES, TIP, VALUES,
                                                  raw, settings, sha, signed)

MOVED, TREE, PATH, BLOB_SHA, TOKEN = "b" * 40, "e" * 40, "docs/gate.md", "c" * 40, "ghp_" + "s3cr3t" * 8
ACTIVE, PACK, GOVERNED = "/example/Metadata/ACTIVE.json", "d" * 64, "/example/Dev/AGENTS.md"
LIVE = copy.deepcopy(VALUES)
LIVE["evidence"].update(tree="example", active="Metadata/ACTIVE.json", required_reads=[GOVERNED, ACTIVE])


def admission(**changes):
    """The head's record: the binding the gate compares, plus read digests equal to the live files."""
    reads = [{"path": GOVERNED, "file_id": "id:1", "sha256": sha(b"agents\n")}, {"path": ACTIVE, "file_id": "id:2", "sha256": "b" * 64}]
    return dict(ADMISSION_RECORD, dropbox_reads=reads, docs_pack_manifest_sha256=PACK, **changes)


def files(**changes):
    tree = {ADMISSION: raw(admission()), PACKET_REF: raw(PACKET_RECORD), APPROVAL_REF: signed(RECEIPT), PLAN_REF: PLAN_BYTES,
            "local:" + GOVERNED: b"agents\n", "local:" + ACTIVE: raw({"docs_pack_manifest_sha256": PACK})}
    return dict(tree, **changes)


class Api:
    """The runner's GitHub reader over one repository: `tips` is read once per resolution and repeats TIP, `diffs` maps
    a compare range to its changed paths and `faults` holds `(path prefix, exception)` pairs the next match raises."""

    def __init__(self, tips=None, message=None, diffs=None, rows=(PATH,), faults=(), diverged=()):
        self.diverged = set(diverged)
        self.tips = itertools.repeat(TIP) if tips is None else iter(tips)
        self.message = "feat: x\n\nExample-Metadata: " + ADMISSION if message is None else message
        self.diffs, self.rows, self.faults, self.paths = {(TIP, HEAD): list(rows), **(diffs or {})}, list(rows), list(faults), []

    def request(self, method, path):
        self.paths.append(path)
        for fault in [f for f in self.faults if path.startswith(f[0])]:
            self.faults.remove(fault)
            raise fault[1]
        name, _, _ = path.partition("?")
        if name == "":
            return {"full_name": "acme/widget"}
        if name == "/branches/dev":
            return {"commit": {"sha": next(self.tips)}}
        if name.startswith("/compare/"):
            base, head = name[len("/compare/"):].split("...")
            if (base, head) in self.diverged:
                return {"status": "diverged", "files": []}
            return {"status": "ahead", "files": [{"filename": p, "status": "modified"} for p in self.diffs.get((base, head), [])]}
        if name.startswith("/git/trees/"):
            tree = name[len("/git/trees/"):]  # the head's tree holds the change, the target's none
            return {"sha": tree, "truncated": False, "tree": [{"path": p, "mode": "100644", "type": "blob", "sha": BLOB_SHA} for p in self.rows if tree == TREE]}
        if name.startswith("/commits/"):
            return {"sha": name[len("/commits/"):], "commit": {"message": self.message, "tree": {"sha": TREE if name.endswith(HEAD) else "f" * 40}}}
        raise AssertionError(path)


def reconcile_json(**changes):
    document = dict(settings(), resolve_modes={context: ["api"] for context in CONTEXTS}, activation_ref=ACTIVATION_REF)
    return json.dumps(dict(document, **changes)).encode()


@NEEDS
class GateTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.sync, self.home, self.cache = [os.path.join(root, name) for name in ("sync", "home", "cache")]
        for folder in (self.sync, self.home):
            os.mkdir(folder)
        os.chmod(self.sync, 0o700)
        Path(self.home, "reconcile.json").write_bytes(reconcile_json())

    def reader(self, **changes):
        for reference, content in files(**changes).items():
            path = Path(self.sync + reference.removeprefix("local:"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return LocalDropbox(self.sync, ["/example"], RULES.metadata.reference)

    def check(self, api, reader=None, **options):
        """The reconciled tip for HEAD, or the AdmissionError the publisher would publish as a failure."""
        return gate(RULES, LIVE, self.home, self.cache, **options)(HEAD, api, reader or self.reader())

    def refused(self, api, reader=None):
        with self.assertRaises(AdmissionError) as raised:
            self.check(api, reader)
        return str(raised.exception)

    def cached(self):
        return load(Path(self.cache, "pre-merge-" + HEAD + ".json").read_bytes(), RULES.evidence_type)

    def test_a_bound_approved_head_returns_the_live_tip_and_never_the_reported_base(self):
        api = Api()
        with mock.patch.object(runner, "decide", wraps=decide) as judged:
            tip = self.check(api)
        compares = [p for p in api.paths if p.startswith("/compare/")]
        self.assertEqual((tip, judged.call_args.args[0].packet_id, compares), (TIP, PACKET, [f"/compare/{TIP}...{HEAD}"]))
        self.assertEqual(self.cached()["outcome"], "current")

    def test_a_tip_that_advanced_with_a_watched_change_is_refused_and_one_without_is_re_evaluated(self):
        reader = self.reader()
        api = Api(diffs={(TIP, MOVED): ["Makefile"]})
        self.assertEqual(self.check(api, reader), TIP)
        api.tips = itertools.repeat(MOVED)
        self.assertEqual(self.refused(api, reader), "reconcile material: WATCHED_PATH_CHANGED")
        self.assertEqual(self.cached()["previous_sha"], TIP)
        api = Api(diffs={(TIP, MOVED): ["docs/other.md"]})
        self.check(api, reader)
        api.tips = itertools.repeat(MOVED)
        self.assertEqual(self.check(api, reader), MOVED)
        self.assertEqual((self.cached()["outcome"], self.cached()["upstream_paths"]), ("non_material", ["docs/other.md"]))

    def test_a_record_only_in_the_hook_cache_sets_the_baseline_and_the_publisher_never_writes_there(self):
        # #685: no record of its own, the hook's record holds the tip at push time, and the tip has since moved
        reader, hooks = self.reader(), os.path.join(os.path.dirname(self.cache), "hooks")
        self.check(Api(), reader)
        os.mkdir(hooks)
        name = "pre-merge-" + HEAD + ".json"
        os.rename(os.path.join(self.cache, name), os.path.join(hooks, name))
        api = Api(tips=itertools.repeat(MOVED), diffs={(TIP, MOVED): ["docs/other.md"]}, diverged=[(MOVED, HEAD)])
        before = Path(hooks, name).read_bytes()
        self.assertEqual(self.check(api, reader, fallback=hooks), MOVED)
        self.assertEqual((Path(hooks, name).read_bytes(), os.listdir(hooks)), (before, [name]))
        self.assertEqual(self.cached()["previous_sha"], TIP)  # its own copy, from then on
        os.remove(os.path.join(self.cache, name))
        os.remove(os.path.join(hooks, name))  # without the hook's record it is refused as before
        api = Api(tips=itertools.repeat(MOVED), diverged=[(MOVED, HEAD)])
        self.assertEqual(self.refused(api, reader), "reconcile refused: compare is not ahead or identical, or has no file list")

    def test_a_tip_that_moves_between_the_two_resolutions_of_every_try_is_refused(self):
        self.assertTrue(self.refused(Api(tips=[TIP, MOVED, TIP, MOVED])).startswith("reconcile refused: "))

    def test_a_missing_trailer_attempt_directory_or_unapproved_packet_is_refused_never_allowed(self):
        packet = dict(PACKET_RECORD, packet_id="PLAN-X-001/NOPE1")
        cases = {"no trailer": (Api(message="feat: none"), {}),
                 "trailer naming a missing record": (Api(message="feat: x\n\nExample-Metadata: local:/example/attempts/gone/commit.json"), {}),
                 "packet not in the approved plan": (Api(), {ADMISSION: raw(admission(packet_id="PLAN-X-001/NOPE1", packet_sha256=sha(raw(packet)))),
                                                             PACKET_REF: raw(packet), APPROVAL_REF: signed(dict(RECEIPT, packet_id="PLAN-X-001/NOPE1", packet_sha256=sha(raw(packet))))})}
        for name, (api, changes) in cases.items():
            with self.subTest(name=name):
                self.assertTrue(self.refused(api, self.reader(**changes)).startswith("reconcile "))

    def test_a_404_compare_a_5xx_or_a_dropped_connection_is_refused_naming_the_step_and_the_type(self):
        for name, error in {"404": HTTPError("https://api.example.test", 404, "Not Found", None, io.BytesIO()),
                            "5xx": HTTPError("https://api.example.test", 503, "unavailable", None, io.BytesIO()),
                            "refused connection": ConnectionRefusedError(), "timeout": TimeoutError()}.items():
            with self.subTest(name=name):
                api = Api(faults=[("/compare/", error)])
                self.assertEqual(self.refused(api), "reconcile refused: changed_paths failed: " + type(error).__name__)
                self.assertEqual(api.faults, [])  # the adapter met the outage
                if isinstance(error, HTTPError):
                    error.close()

    def test_an_exception_publishes_its_type_alone_and_an_interrupt_escapes(self):
        with mock.patch.object(runner, "decide", side_effect=KeyError(TOKEN)):
            message = self.refused(Api())
        self.assertEqual((message, TOKEN in message), ("reconcile refused: KeyError", False))
        with mock.patch.object(runner, "decide", side_effect=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            self.check(Api())

    def test_a_missing_configuration_a_mode_other_than_api_or_a_reader_without_a_sync_root_is_refused(self):
        Path(self.home, "reconcile.json").write_bytes(reconcile_json(resolve_modes={**{c: ["api"] for c in CONTEXTS}, "runner": ["ls-remote", "api"]}))
        self.assertEqual(self.refused(Api()), API_ONLY)
        Path(self.home, "reconcile.json").write_bytes(reconcile_json())
        self.assertEqual(self.refused(Api(), SimpleNamespace(record=lambda reference: {})), NO_ROOT)
        Path(self.home, "reconcile.json").unlink()
        self.assertEqual(self.refused(Api()), "reconcile refused: ReconcileError")

    def test_a_head_that_binds_no_packet_reaches_the_gate_as_unbound_and_only_an_activation_record_allows_it(self):
        unbound = {key: value for key, value in admission().items() if key != "packet_id"}
        listed = {"record_type": "example-activation-v1", "exempt": [{"pr_number": 7, "head_sha": HEAD}], "issued_at": "2026-11-27T11:00:00Z"}
        with mock.patch.object(runner, "decide", wraps=decide) as judged:
            self.assertTrue(self.refused(Api(), self.reader(**{ADMISSION: raw(unbound)})).startswith("reconcile "))
            self.assertEqual(judged.call_args.args[0].packet_id, "unbound")
            self.assertEqual(self.check(Api(), self.reader(**{ADMISSION: raw(unbound), ACTIVATION_REF: signed(listed)})), TIP)

    def test_a_record_with_read_evidence_that_differs_from_the_live_files_is_refused_naming_them(self):
        stale = admission()
        stale["dropbox_reads"][0]["sha256"] = "a" * 64
        self.assertIn("read evidence differs", self.refused(Api(), self.reader(**{ADMISSION: raw(stale)})))

    def test_a_change_outside_the_packet_is_refused(self):
        rogue = "internal/app/rogue.go"
        message = self.refused(Api(rows=[rogue]))
        self.assertEqual((message, rogue in message), ("reconcile refused: scope refused: changed path outside allowed_paths", False))

    def test_a_read_only_cache_is_refused_naming_the_cause(self):
        os.mkdir(self.cache, 0o500)
        self.addCleanup(os.chmod, self.cache, 0o700)
        if os.access(self.cache, os.W_OK):
            self.skipTest("the cache stays writable (running as root)")
        self.assertEqual(self.refused(Api()), "reconcile refused: decide failed: PermissionError")

    def test_the_services_gate_admits_with_a_read_only_profile_cache_and_caches_in_the_project_folder(self):
        from runner.admission.scan import Deps
        os.mkdir(self.cache, 0o500)
        self.addCleanup(os.chmod, self.cache, 0o700)
        project = os.path.join(os.path.dirname(self.home), "project")
        os.mkdir(project)
        values = dict(LIVE, admission={"gate_cache": self.cache})
        checks = Deps().gate(RULES, values, self.home, project)
        self.assertEqual(checks(HEAD, Api(), self.reader()), TIP)
        self.assertTrue(Path(project, "gate-cache", "pre-merge-" + HEAD + ".json").is_file())

    def test_a_cache_under_the_service_home_is_refused_when_the_gate_is_built(self):
        with self.assertRaises(ReconcileError):
            gate(RULES, dict(LIVE, admission={"gate_cache": self.home + "/c"}), self.home)


class PublishTest(unittest.TestCase):
    """What a refusal publishes, with `evaluate` replaced: no `cryptography`, no folder, so CI runs it."""

    def published(self, raised):
        with mock.patch.object(runner, "evaluate", side_effect=ReconcileError(raised)), self.assertRaises(AdmissionError) as caught:
            gate(None, {}, "/nonexistent", cache="/nonexistent")("0" * 40, None, None)
        return str(caught.exception)

    def test_a_refusal_publishes_its_fixed_form_and_never_the_text_after_it(self):
        rows = [("work-packet record keys must be exactly record_type, title: missing ['title'], unexpected ['%s']" % TOKEN,
                 "work-packet record keys must be exactly"),
                ("work-packet record packet_id is invalid", "work-packet record packet_id is invalid"),
                ("approval receipt signature refused: " + TOKEN, "approval receipt signature refused"),
                ("the stored packet is %s, not the requested one" % TOKEN, "ReconcileError"),
                ("decide failed: PermissionError\n" + TOKEN, "ReconcileError"),
                ("scope refused: changed path outside allowed_paths: " + TOKEN, "scope refused: changed path outside allowed_paths"),
                ("compare is not ahead or identical, or has no file list", "compare is not ahead or identical, or has no file list"),
                ("changed_paths failed: HTTPError", "changed_paths failed: HTTPError"),
                ("sources disagree", "ReconcileError")]
        shown = [self.published(raised) for raised, _ in rows]
        self.assertEqual(shown, ["reconcile refused: " + form for _, form in rows])

    def test_every_other_form_publishes_whole_and_nothing_else_publishes_more_than_the_type(self):
        labels = ("work-packet record", "approval receipt", "delivery note", "admission record")
        fields = ("record_type packet_id title plan_ref plan_sha256 author_session allowed_paths protected_paths deliverables_new "
                  "watched dependencies release_disposition packet_ref packet_sha256 reviewer protected_paths_approved verdict "
                  "findings approved_at delivered_commit attestation commit").split()
        steps = ("decide", "target resolution", "changed_paths", "tree_entries", "commit_message", "is_ancestor", "check_changes",
                 "check_dependencies", "check_duplicates", "check_packet")
        tails = ("", " must be at most 128 KiB of bytes", " is not strict JSON", " root must be a JSON object", " holds a control character")
        heads = ["scope refused: a symlink or gitlink change is not allowed", "scope refused: changed protected path absent from",
                 "dependency refused", "duplicate work refused", "evidence refused", "approval receipt refused", "release disposition rejected",
                 "repository identity mismatch", "target moved between resolutions", "compare status is not ahead, identical or behind",
                 "plan bytes carry no front-matter id or no packet section"]
        heads += ["the admission record's %s does not bind this packet to the candidate commit" % key
                  for key in ("packet_id", "packet_ref", "approval_ref", "packet_sha256")]
        heads += [label + tail for label in labels for tail in tails] + [label + " " + field + " is invalid" for label in labels for field in fields]
        named = [step + " failed: ValueError" for step in steps]
        rows = [(form, form) for form in heads + named] + [(form + ": " + TOKEN, form) for form in heads]
        rows += [("x " + heads[7], "ReconcileError"), ("work-packet record bogus is invalid", "work-packet record"),
                 ("the admission record must be a JSON object", "ReconcileError"),
                 ("decide failed: PermissionError\n", "ReconcileError"), ("decide failed: 1x", "ReconcileError"),
                 ("decide failed: _x", "ReconcileError"), ("decide failed: A-b", "ReconcileError"),
                 ("decide failed: " + "A" * 65, "ReconcileError"), ("decide failed: " + "A" * 64, "decide failed: " + "A" * 64),
                 ("decide failed: Ab_9", "decide failed: Ab_9"), ("a decide failed: Ab", "ReconcileError")]
        for raised, form in rows:
            with self.subTest(raised=raised[:60]):
                self.assertEqual(self.published(raised), "reconcile refused: " + form)


class SourceTest(unittest.TestCase):
    def test_the_module_imports_nothing_from_the_worker_the_publisher_or_the_installer(self):
        source = (Path(__file__).parent / "runner.py").read_text()
        imported = re.findall(r"^(?:from|import) (runner\.admission[\w.]*)", source, re.M)
        self.assertEqual(sorted(imported), ["runner.admission.metadata", "runner.admission.preflight", "runner.admission.reconcile.changes",
                                            "runner.admission.reconcile.config", "runner.admission.reconcile.gate",
                                            "runner.admission.reconcile.wiring", "runner.admission.transport"])
        self.assertNotRegex(source, r"\.status\(|StatusIssuer|ChangedStatusPublisher|paired|install_root")


if __name__ == "__main__":
    unittest.main()
