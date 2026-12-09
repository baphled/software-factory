"""Owning tests for gate.py: the decision order on injected fixtures and the command line, on example data."""
import contextlib
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from runner.admission.reconcile import gate
from runner.admission.reconcile.changes import Change
from runner.admission.reconcile.config import CONTEXTS, ReconcileError, parse_config
from runner.admission.reconcile.disposition import TOPICS
from runner.admission.reconcile.evidence import canonical_bytes, load, seal
from runner.admission.reconcile.gate import ALLOWED, TABLE, Rules, World, cache_folder, decide, main
from runner.admission.review.signature import canonical_payload

HAVE_CRYPTO = importlib.util.find_spec("cryptography") is not None
if HAVE_CRYPTO:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
NEEDS = unittest.skipUnless(HAVE_CRYPTO, "the cryptography package is not installed (the publisher's venv has it)")
DOMAIN = "example-signature-domain-v1"
EVIDENCE_TYPE = "example-reconciliation-v1"
POLICY = {"evidence_type": EVIDENCE_TYPE, "plan": {
    "id": r"(?m)^id: (PLAN-[A-Z][A-Z0-9-]*-[0-9]{3})$", "section": r"(?ms)^## 9\. .*(?=^## 10\. )",
    "heading": "(?m)^### ([A-Z][A-Z0-9]*[0-9]+[a-z]?(?:\\.[0-9]+)?) \u2014 "}}
VALUES = {"records": {"packet_type": "example-work-packet-v1", "plan_approval_type": "example-plan-approval-v1",
                      "signature_domain": DOMAIN, "delivery_type": "example-delivery-v1",
                      "activation_type": "example-activation-v1", "project_metadata_type": "example-project-metadata-v1",
                      "metadata_trailer": "Example-Metadata"},
          "evidence": {"ref_prefix": "local:/example", "plans": "plans", "attempts": "attempts", "read_roots": ["/example"],
                       "ref_pattern": r"local:/example/(?:[A-Za-z0-9_-]+/)+[A-Za-z0-9_-]+\.json", "required_reads": []},
          "admission": {"policy": "rules/policy.json"}, "repository": {"slug": "acme/widget"}}
RULES = Rules.from_values(VALUES, POLICY, "profile.toml")
NOW = datetime(2026, 11, 27, 12, 0, 0, tzinfo=timezone.utc)
TIP, MOVED, HEAD, STRANGER = "a" * 40, "b" * 40, "c" * 40, "d" * 40
PACKET, PATH = "PLAN-X-001/GATE1", "docs/gate.md"
ATTEMPT = "local:/example/attempts/2026-11-27-gate/"
ADMISSION, PACKET_REF, APPROVAL_REF, ACTIVATION_REF = [ATTEMPT + name + ".json" for name in ("admission", "packet", "plan-approval", "activation")]
PLAN_REF = "local:/example/plans/PLAN-X-001-r1-gate.md"
PLAN_BYTES = "---\nid: PLAN-X-001\n---\n\n## 9. Delivery packets\n\n### GATE1 \u2014 Gate\n\n### OTHER1 \u2014 Other\n\n## 10. Verification\n".encode()
AUTHOR, REVIEWER = "01a217ce-07d3-738b-9863-28a360afef28", "01a21a01-9dc3-7036-8939-65f53321682d"
STATEMENT = "This packet touches nothing in this area, so there is no behaviour or record for the topic to constrain."
KEY, OTHER = (Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()) if HAVE_CRYPTO else (None, None)


def sha(raw_bytes):
    return hashlib.sha256(raw_bytes).hexdigest()


def public(key):
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw) if HAVE_CRYPTO else bytes(32)


def raw(value):
    return json.dumps(value).encode()


def signed(record, key=KEY):
    """The record with an attestation signed over its canonical payload, as the signer issues it."""
    if not HAVE_CRYPTO:
        return raw(record)
    attestation = {"algorithm": "Ed25519", "key_id": sha(public(key)), "signature": key.sign(canonical_payload(record, DOMAIN)).hex()}
    return raw(dict(record, attestation=attestation))


def settings(url="https://example.test/acme/widget.git"):
    """A configuration document: every context resolves through git only, so no network or token is needed."""
    return {"repo": "acme/widget", "remote": {"name": "origin", "url": url}, "integration_branch": "dev", "release_branch": "stable",
            "resolve_modes": {context: ["ls-remote"] for context in CONTEXTS}, "plan_approval_public_key": public(KEY).hex(),
            "activation_ref": ACTIVATION_REF, "protected_globs": [], "system_one_model": "", "release_sensitive_paths": []}


def config(**changes):
    return parse_config(dict(settings(), **changes), VALUES["evidence"]["ref_pattern"])


PACKET_RECORD = {"record_type": "example-work-packet-v1", "packet_id": PACKET, "title": "Gate", "plan_ref": PLAN_REF,
                 "plan_sha256": sha(PLAN_BYTES), "author_session": AUTHOR, "allowed_paths": [PATH], "protected_paths": [],
                 "deliverables_new": [PATH], "watched": ["Makefile"], "dependencies": [],
                 "release_disposition": {topic: {"status": "not-applicable", "statement": STATEMENT} for topic in TOPICS}}
RECEIPT = {"record_type": "example-plan-approval-v1", "packet_id": PACKET, "packet_ref": PACKET_REF,
           "packet_sha256": sha(raw(PACKET_RECORD)), "plan_ref": PLAN_REF, "plan_sha256": sha(PLAN_BYTES),
           "reviewer": {"actor": "QA-Engineer", "session": REVIEWER, "evidence": "persisted session read-back"},
           "author_session": AUTHOR, "protected_paths_approved": [], "verdict": "ACCEPT", "findings": [],
           "approved_at": "2026-11-26T10:00:00Z", "delivered_commit": ""}
ADMISSION_RECORD = {"record_type": "example-project-metadata-v1", "packet_id": PACKET, "packet_ref": PACKET_REF,
                    "packet_sha256": RECEIPT["packet_sha256"], "approval_ref": APPROVAL_REF}
FILES = {ADMISSION: raw(ADMISSION_RECORD), PACKET_REF: raw(PACKET_RECORD), PLAN_REF: PLAN_BYTES, APPROVAL_REF: signed(RECEIPT)}


class Fake:
    """Transport, change source and Dropbox tree in one fixture: `tips` is read once per resolution and repeats the
    tip unless given, `diffs` maps a (base, head) range to its changed paths, `tree` is the target tree and `files`
    maps a Dropbox reference to bytes or to the error it raises."""

    def __init__(self, tips=None, diffs=None, tree=None, message="candidate\n\nExample-Metadata: " + ADMISSION, **files):
        self.tips = iter(tips) if tips else itertools.repeat(TIP)
        self.diffs, self.tree, self.message, self.ref, self.reads = diffs or {}, tree or {}, message, None, []
        self.files = dict(FILES, **files)

    def commit_message(self, commit):
        return self.message

    def tree_entries(self, commit):
        return self.tree

    def ls_remote(self, url, ref):
        self.ref = ref
        return next(self.tips)

    def read(self, reference):
        self.reads.append(reference)
        if isinstance(self.files[reference], Exception):
            raise self.files[reference]
        return self.files[reference]

    def changed_paths(self, base, head):
        return [Change(path, "M", "100644", "100644") for path in self.diffs.get((base, head), [])]


@NEEDS
class DecisionTest(unittest.TestCase):
    """`decide` on injected fixtures; the exit code is the one the command line returns."""

    def gate(self, fake, checkpoint="pre-push", cache=None, context=None, candidate=HEAD, **options):
        """(exit code, record or refusal) for one evaluation of `fake`."""
        world = World(config(**options), RULES, checkpoint, PACKET, candidate, fake, fake.read, cache, lambda: NOW, fake)
        try:
            record, _ = decide(world, context)
        except ReconcileError as error:
            return 1, error
        return int(record is not None and record["outcome"] not in ALLOWED), record

    def test_a_validly_signed_activation_record_exempts_a_listed_head_from_binding_and_approval_only(self):
        """The commit carries no binding and nothing holds an approval: only a valid record that lists the head allows."""
        listed = {"record_type": "example-activation-v1", "exempt": [{"pr_number": 7, "head_sha": HEAD}], "issued_at": "2026-11-27T11:00:00Z"}
        cases = {"signed and listed": (signed(listed), 0), "unsigned": (raw(dict(listed, attestation={})), 1),
                 "another key": (signed(listed, OTHER), 1), "future issued_at": (signed(dict(listed, issued_at="2026-11-27T12:00:01Z")), 1),
                 "not rfc 3339": (signed(dict(listed, issued_at="2026-11-27")), 1),
                 "another head": (signed(dict(listed, exempt=[{"pr_number": 7, "head_sha": STRANGER}])), 1),
                 "extra key": (signed(dict(listed, note="x")), 1), "malformed entry": (signed(dict(listed, exempt=[{"head_sha": HEAD}])), 1)}
        for name, (record, code) in cases.items():
            with self.subTest(name=name):
                fake = Fake(message="feat: no trailer", **{ACTIVATION_REF: record})
                self.assertEqual((self.gate(fake)[0], fake.reads[0]), (code, ACTIVATION_REF))
        self.assertEqual(self.gate(Fake(message="feat: no trailer"), activation_ref="")[0], 1)

    def test_any_other_head_needs_its_binding_approval_and_scope(self):
        other = raw(dict(PACKET_RECORD, packet_id="PLAN-X-001/OTHER1"))  # validly approved, but not the packet asked for
        cases = {"no trailer": dict(message="feat: no trailer"), "another packet": {ADMISSION: raw(dict(ADMISSION_RECORD, packet_id="PLAN-X-001/OTHER"))},
                 "another stored packet": {PACKET_REF: other, ADMISSION: raw(dict(ADMISSION_RECORD, packet_sha256=sha(other))),
                                           APPROVAL_REF: signed(dict(RECEIPT, packet_id="PLAN-X-001/OTHER1", packet_sha256=sha(other)))},
                 "changed packet bytes": {PACKET_REF: raw(dict(PACKET_RECORD, title="Other"))}, "no approval": {APPROVAL_REF: b"{}"},
                 "rejected verdict": {APPROVAL_REF: signed(dict(RECEIPT, verdict="REJECT"))},
                 "out of scope change": dict(diffs={(TIP, HEAD): ["internal/app/rogue.go"]}),
                 "protected path unapproved": dict(diffs={(TIP, HEAD): ["docs/gate.md", "profile.toml"]}),
                 "unreadable plan": {PLAN_REF: OSError("down")}}
        for name, changes in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.gate(Fake(**changes))[0], 1)
        self.assertEqual(self.gate(Fake())[0], 0)
        fake = Fake(tree={PATH: "100644"})  # the deliverable is already on the live target
        self.assertEqual([self.gate(fake, checkpoint=name)[0] for name in ("pre-merge", "preflight", "pre-push", "closeout")], [1, 1, 0, 0])

    def test_the_ci_context_and_the_release_checkpoints_run_no_dropbox_backed_check(self):
        fake = Fake(message="feat: no trailer")
        self.assertEqual((self.gate(fake, context="ci")[0], fake.reads, fake.ref), (0, [], "refs/heads/dev"))
        for checkpoint in ("release-prepare", "release-publish", "release-verify"):
            with self.subTest(checkpoint=checkpoint):
                self.assertEqual((self.gate(fake, checkpoint)[0], fake.reads, fake.ref), (0, [], "refs/heads/stable"))
        self.assertEqual({context for context, _, _, _ in TABLE.values()}, {"hook", "merge_script", "runner"})
        world = World(config(), RULES, "bogus", PACKET, HEAD, fake, fake.read, None, lambda: NOW, fake)
        with self.assertRaises(ReconcileError):  # outside the command line an unknown checkpoint is a refusal
            decide(world)

    def test_a_sha_that_moves_between_resolutions_gets_one_bounded_retry(self):
        self.assertEqual(self.gate(Fake(tips=[TIP, MOVED, TIP, TIP]))[0], 0)
        self.assertIn("moved", str(self.gate(Fake(tips=[TIP, MOVED, TIP, MOVED]))[1]))
        self.assertIn("40-character", str(self.gate(Fake(), candidate="abc")[1]))


class SourceTest(unittest.TestCase):
    def test_no_gate_module_imports_an_advisor(self):
        """Every `runner.admission` module the gate and the wiring reach through imports is free of an advisor."""
        pending, seen = {"gate.py", "wiring.py"}, set()
        folder = Path(__file__).parent
        while pending - seen:
            path = (pending - seen).pop()
            seen.add(path)
            imported = re.findall(r"(?:from|import) runner\.admission\.reconcile(?:\.| import )(\w+)", (folder / path).read_text())
            self.assertFalse([name for name in imported if "advisor" in name], path)
            pending.update(name + ".py" for name in imported)
        self.assertLessEqual({"scope.py", "evidence.py", "classify.py"}, seen)


def git(*args, cwd):
    """Run git in `cwd` under a fixed identity; return its output."""
    ident = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    done = subprocess.run(("git", "-c", "commit.gpgsign=false", *args), cwd=cwd, env=dict(os.environ, **ident), check=True,
                          capture_output=True, text=True)
    return done.stdout.strip()


@NEEDS
class EntryTest(unittest.TestCase):
    """The real command line against a local bare remote and an owner-private Dropbox tree."""

    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.home, self.work, self.bare = [os.path.join(self.root, name) for name in ("home", "work", "remote.git")]
        self.config, self.private = os.path.join(self.root, "reconcile.json"), os.path.join(self.home, "admission.json")
        dropbox, self.cache = os.path.join(self.root, "dropbox"), os.path.join(self.root, "cache")
        for reference, value in FILES.items():
            path = Path(dropbox + reference.partition(":")[2])  # concatenated: never an absolute path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        os.chmod(dropbox, 0o700)
        Path(self.private).parent.mkdir(parents=True)
        Path(self.private).write_text(json.dumps({"dropbox_local_path": dropbox}))
        Path(self.config).write_text(json.dumps(settings("file://" + self.bare)))
        git("init", "--bare", self.bare, cwd=self.root)
        git("init", self.work, cwd=self.root)
        git("commit", "--allow-empty", "-m", "target", cwd=self.work)
        git("push", "--quiet", self.bare, "HEAD:refs/heads/dev", cwd=self.work)
        self.tip = git("rev-parse", "HEAD", cwd=self.work)
        Path(self.work, PATH).parent.mkdir(parents=True)
        Path(self.work, PATH).write_text("gate\n")
        git("add", "-A", cwd=self.work)
        git("commit", "-m", "candidate\n\nExample-Metadata: " + ADMISSION, cwd=self.work)
        self.head = git("rev-parse", "HEAD", cwd=self.work)

    def gate(self, *arguments):
        """Run `main` in this process from the checkout under a private home, so nothing touches the user's own files."""
        out, err, values = io.TextIOWrapper(io.BytesIO()), io.StringIO(), dict(VALUES, admission={"gate_cache": self.cache})
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(["--config", self.config, *arguments], RULES, values, self.home, self.work)
            except SystemExit as usage:
                code = usage.code
        out.flush()
        return SimpleNamespace(returncode=code, stdout=out.buffer.getvalue().decode(), stderr=err.getvalue())

    def command(self, checkpoint="pre-push"):
        """The command line for this world's candidate head. Never `run`: that name is TestCase's own entry point."""
        return ("--checkpoint", checkpoint, "--packet", PACKET, "--candidate", self.head)

    def advance(self, path):
        """Move the remote target one commit beyond the tip, changing `path`; return the new tip."""
        git("checkout", "-q", "-b", "upstream", self.tip, cwd=self.work)
        Path(self.work, path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.work, path).write_text("upstream\n")
        for args in (("add", "-A"), ("commit", "-m", "upstream"), ("push", "--quiet", self.bare, "upstream:refs/heads/dev")):
            git(*args, cwd=self.work)
        return git("rev-parse", "HEAD", cwd=self.work)

    def test_a_target_that_advanced_with_a_watched_change_blocks_the_next_run(self):
        first = self.gate(*self.command())
        self.assertEqual((first.returncode, load(first.stdout.encode(), EVIDENCE_TYPE)["outcome"], first.stderr.count("allowed")), (0, "current", 1))
        moved = self.advance("Makefile")
        second = self.gate(*self.command())
        record = load(second.stdout.encode(), EVIDENCE_TYPE)
        self.assertEqual((second.returncode, record["outcome"], record["reasons"], record["previous_sha"], record["resolved_sha"], record["upstream_paths"]),
                         (1, "material", ["WATCHED_PATH_CHANGED"], self.tip, moved, ["Makefile"]))
        third = self.gate(*self.command())  # re-running cannot walk past a refusal
        self.assertEqual((third.returncode, load(third.stdout.encode(), EVIDENCE_TYPE)["previous_sha"]), (1, self.tip))
        self.assertIn("blocked: material WATCHED_PATH_CHANGED", third.stderr)

    def test_an_advance_with_no_watched_change_allows_with_a_fresh_non_material_record(self):
        self.assertEqual(self.gate(*self.command()).returncode, 0)
        moved = self.advance("docs/other.md")
        done = self.gate(*self.command())
        record = load(done.stdout.encode(), EVIDENCE_TYPE)  # stdout is exactly the canonical record
        self.assertEqual((done.returncode, record["outcome"], record["previous_sha"], record["resolved_sha"], record["upstream_paths"]),
                         (0, "non_material", self.tip, moved, ["docs/other.md"]))
        self.assertLess((datetime.now(timezone.utc) - datetime.fromisoformat(record["observed_at"])).total_seconds(), 300)  # fresh
        recorded = seal({"checkpoint": "pre-push", "repository": "acme/widget", "ref": "refs/heads/dev", "previous_sha": self.tip, "resolved_sha": moved,
                         "candidate_sha": self.head, "packet_id": PACKET, "packet_sha256": RECEIPT["packet_sha256"], "plan_sha256": sha(PLAN_BYTES),
                         "upstream_paths": ["docs/other.md"], "outcome": "non_material", "reasons": ["NO_WATCHED_CHANGE"], "observed_at": record["observed_at"]}, EVIDENCE_TYPE)
        self.assertEqual(canonical_bytes(record), canonical_bytes(recorded))  # identical fixtures, the recorded decision
        self.assertEqual(self.gate(*self.command()).returncode, 0)  # an allowance never becomes the head's own baseline

    def test_a_checkpoint_outside_the_table_or_a_missing_argument_is_usage(self):
        for arguments in (("--checkpoint", "bogus", "--packet", PACKET, "--candidate", self.head),
                          ("--checkpoint", "pre-push", "--candidate", self.head), ("--checkpoint", "", "--packet", "", "--candidate", "")):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.gate(*arguments).returncode, 2)

    def test_a_malformed_candidate_or_a_missing_sync_root_blocks_naming_the_cause(self):
        Path(self.private).write_text("{}")
        self.assertEqual((self.gate(*self.command()).returncode, "dropbox_local_path" in self.gate(*self.command()).stderr), (1, True))

    def test_session_with_no_packet_allows_writes_no_record_and_needs_no_dropbox_setting(self):
        Path(self.private).write_text("{}")
        done = self.gate("--checkpoint", "session", "--packet", "", "--candidate", self.head)
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_session_with_a_packet_or_dispatch_without_one_is_usage(self):
        for checkpoint, packet in (("session", PACKET), ("dispatch", "")):
            with self.subTest(checkpoint=checkpoint):
                self.assertEqual(self.gate("--checkpoint", checkpoint, "--packet", packet, "--candidate", self.head).returncode, 2)

    def test_session_blocks_when_the_remote_is_unreachable(self):
        Path(self.config).write_text(json.dumps(settings("file://" + self.bare + ".missing")))
        self.assertEqual(self.gate("--checkpoint", "session", "--packet", "", "--candidate", self.head).returncode, 1)
