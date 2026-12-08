"""Tests for the plan-approval and activation signer (signers).

Hermetic tests use a stand-in validator, a stand-in FlowState root and fake Pi sessions.
`RealFlowStateModulesTest` runs the same signer against the real pinned validator and
index and against a real FlowState worktree that holds RECORDS1 and APPROVAL1, and
ends in APPROVAL1's own decision. It is skipped, naming the remedy, when neither
`FLOWSTATE_SRC` nor the signer default points at such a worktree or when the Dropbox
Plans directory is not synced. No test writes into Dropbox or into a worktree.

`attest.py` reads `trusted-src/` from the project's home (FACTORY_HOME, else `<project>/.factory` of the working
directory's repository) and from nowhere else, and the trusted source is the project's latest `origin/next`,
fetched every time the signer runs (runner/common.py). So before the signer is imported this module makes a
scratch FlowState: a bare `origin` whose `next` holds the pure modules the signer imports, a bare clone of it
(`FlowState.git`), the home in the bare root and `trusted-src` in the home as a worktree of it; it sets
`FACTORY_HOME` to that home for the process. The modules are copied read-only from `SOFTWARE_FACTORY_TRUSTED_SRC`,
a folder whose `scripts/` hold them and everything they import (the live checkout's `trusted-src`, or a copy).

`scratch_origin`, `clone_bare`, `add_trusted_worktree`, `link_trusted_source` and `push` build such scratch
repositories for the other test modules: nothing in them reaches a real repository.
"""
import argparse
import atexit
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The modules the signer imports come from this folder's scripts/, read-only: the live checkout's trusted-src or a
# copy of one. They are committed into each scratch origin's next, so the home's trusted-src is a real worktree.
TRUSTED_SRC = os.path.abspath(os.path.expanduser(
    os.environ.get("SOFTWARE_FACTORY_TRUSTED_SRC") or "/home/baphled/Projects/software-factory/trusted-src"))
if not os.path.isfile(os.path.join(TRUSTED_SRC, "scripts", "review_signature.py")):
    raise ImportError("SOFTWARE_FACTORY_TRUSTED_SRC must name a checkout's trusted-src, which holds "
                      "scripts/review_signature.py; " + TRUSTED_SRC + " does not")
HOME_MODULES = tuple(sorted(name for name in os.listdir(os.path.join(TRUSTED_SRC, "scripts"))
                             if name.endswith(".py")))
COMMITTER = ("-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t")


def write(path, raw):
    with open(path, "wb") as handle:
        handle.write(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    return path


def git_env(home):
    """A hermetic git: no global or system config, so no signing and no hooks of this workstation."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "FACTORY_HOME"}
    env.update(HOME=home, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    return env


def git(cwd, *args, env):
    """git in cwd under a hermetic environment; its trimmed stdout, or git's last stderr line when it fails."""
    run = subprocess.run(["git", "-C", cwd, *args], env=env, capture_output=True)
    if run.returncode:
        raise AssertionError("git -C %s %s failed: %s" % (cwd, " ".join(args), run.stderr.decode().strip()))
    return run.stdout.decode().strip()


def copy_modules(source, target):
    """Every Python module of a checkout's scripts/, copied read-only from one checkout into another."""
    names = sorted(name for name in os.listdir(os.path.join(source, "scripts")) if name.endswith(".py"))
    os.makedirs(os.path.join(target, "scripts"), exist_ok=True)
    for name in names:
        shutil.copy(os.path.join(source, "scripts", name), os.path.join(target, "scripts", name))


def scratch_origin(path, user_home):
    """A scratch stand-in for GitHub at PATH: a bare repository whose `next` holds two commits, a README and the
    pure modules the signer imports (TRUSTED_SRC's scripts/). Made through a temporary clone, removed after."""
    env = git_env(user_home)
    seed = path + "-seed"
    git(os.path.dirname(path), "init", "-q", "-b", "next", seed, env=env)
    try:
        write(os.path.join(seed, "README.md"), "# A scratch FlowState\n")
        git(seed, "add", "-A", env=env)
        git(seed, *COMMITTER, "commit", "-q", "-m", "one", env=env)
        copy_modules(TRUSTED_SRC, seed)
        git(seed, "add", "-A", env=env)
        git(seed, *COMMITTER, "commit", "-q", "-m", "the pure modules the signer imports", env=env)
        git(os.path.dirname(path), "init", "-q", "--bare", "-b", "next", path, env=env)
        git(seed, "push", "-q", path, "next", env=env)
    finally:
        shutil.rmtree(seed, True)
    return path


def clone_bare(origin, path, user_home):
    """A bare clone of a scratch origin, as FlowState's repository is: `next` fetched into refs/remotes/origin/next."""
    env = git_env(user_home)
    git(os.path.dirname(path), "clone", "-q", "--bare", origin, path, env=env)
    git(path, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*", env=env)
    git(path, "fetch", "-q", "origin", env=env)
    return path


def add_trusted_worktree(project, home, user_home):
    """`<home>/trusted-src`, a worktree of PROJECT (plain or bare) detached at origin/next: what the move leaves in
    the real home. PROJECT must already know origin/next."""
    trusted = os.path.join(home, "trusted-src")
    git(project, "worktree", "add", "-q", "--detach", trusted, "origin/next", env=git_env(user_home))
    return trusted


def link_trusted_source(project, home, user_home):
    """Gives PROJECT (a repository with no origin worth keeping) a scratch origin and the home its trusted-src.

    The origin's `next` is PROJECT's own history and, on top of it, the pure modules the signer imports; PROJECT
    takes it as `origin`, fetches `refs/remotes/origin/next` and adds `<home>/trusted-src` there, detached.
    Returns the origin's path, for the tests that push to it.
    """
    project = os.path.abspath(project)
    origin = os.path.join(os.path.dirname(project), os.path.basename(project) + "-origin.git")
    seed = os.path.join(os.path.dirname(project), os.path.basename(project) + "-origin-seed")
    env = git_env(user_home)
    git(os.path.dirname(project), "init", "-q", "--bare", "-b", "next", origin, env=env)
    git(os.path.dirname(project), "clone", "-q", project, seed, env=env)
    try:
        git(seed, "checkout", "-q", "-b", "next", env=env)
        copy_modules(TRUSTED_SRC, seed)
        git(seed, "add", "-A", env=env)
        git(seed, *COMMITTER, "commit", "-q", "-m", "the pure modules the signer imports", env=env)
        git(seed, "push", "-q", origin, "next", env=env)
    finally:
        shutil.rmtree(seed, True)
    subprocess.run(["git", "-C", project, "remote", "remove", "origin"], env=env, capture_output=True)
    git(project, "remote", "add", "origin", origin, env=env)
    git(project, "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*", env=env)
    add_trusted_worktree(project, home, user_home)
    return origin


def push(origin, user_home, files):
    """A new commit on a scratch origin's `next`: FILES (path to bytes) written through a temporary clone and
    pushed; the commit id."""
    work = tempfile.mkdtemp(prefix="signer-push.")
    env = git_env(user_home)
    try:
        git(os.path.dirname(work), "clone", "-q", origin, work, env=env)
        for path, raw in files.items():
            write(os.path.join(work, path), raw)
        git(work, "add", "-A", env=env)
        git(work, *COMMITTER, "commit", "-q", "-m", "pushed by a test", env=env)
        git(work, "push", "-q", "origin", "next", env=env)
        return git(work, "rev-parse", "HEAD", env=env)
    finally:
        shutil.rmtree(work, True)


def make_import_home():
    """A scratch FlowState with its home, and FACTORY_HOME naming it: what the signer needs to be importable.

    The layout of the real one: a bare `FlowState.git` cloned from a scratch origin, the home in the bare root
    (mode 0700, a .gitignore holding *, source.toml naming refs/remotes/origin/next) and `trusted-src` in the
    home, a worktree at origin/next whose commit holds the modules the signer imports. The home holds no key
    and no config.json, which every test makes for itself. Both paths are module attributes, for the specs on the
    home itself. It lives as long as the process (removed at exit): every later test module imports the same
    signer, which keeps its paths.
    """
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="signer-import-home."))
    atexit.register(shutil.rmtree, tmp, True)
    user_home = os.path.join(tmp, "user-home")
    os.mkdir(user_home)
    origin = scratch_origin(os.path.join(tmp, "FlowState-origin.git"), user_home)
    project = clone_bare(origin, os.path.join(tmp, "FlowState.git"), user_home)
    home = os.path.join(project, ".factory")
    os.mkdir(home, 0o700)
    with open(os.path.join(home, ".gitignore"), "w", encoding="utf-8") as handle:
        handle.write("*\n")
    with open(os.path.join(home, "source.toml"), "w", encoding="utf-8") as handle:
        handle.write('ref = "refs/remotes/origin/next"\n')
    add_trusted_worktree(project, home, user_home)
    previous = os.environ.get("FACTORY_HOME")
    os.environ["FACTORY_HOME"] = home

    def restore():
        if previous is None:
            os.environ.pop("FACTORY_HOME", None)
        else:
            os.environ["FACTORY_HOME"] = previous
    atexit.register(restore)
    return project, home


IMPORT_PROJECT, IMPORT_HOME = make_import_home()
sys.path.insert(0, os.path.join(BASE, "signers"))

import attest  # noqa: E402  (binds FlowState's scripts.review_signature from the home's trusted-src, read-only)
import plan_approval as pa  # noqa: E402
import session_observation as so  # noqa: E402
from scripts.review_signature import verify_signature  # noqa: E402

ATTEMPT = "2026-11-27-signer1"
PLAN_NAME = "PLAN-SDLC-001-r11-continuous-reconciliation.md"
PLAN_REF = "dropbox:/FlowState/Knowledge/Plans/" + PLAN_NAME
PACKET_ID, PACKET_NAME = "PLAN-SDLC-001/SIGNER1", "Signer subcommand for plan approvals"
IDS = ["PLAN-SDLC-001", PACKET_ID]
REVIEWER = "01a2b3c4-8d8e-7061-9621-50a9cec592e1"
AUTHOR = "01a3c4d5-9e9f-7061-9621-50a9cec592e2"
UNKNOWN = "01a2b3c4-8d8e-7061-9621-000000000000"
TEMPLATE = "PLAN-TEMPLATE-v1.md"
# The template's own name is outside the plan_ref grammar, so the real-module tests copy it under one.
TEMPLATE_COPY = "PLAN-EXAMPLE-001-r1-template.md"
TEMPLATE_REF = "dropbox:/FlowState/Knowledge/Plans/" + TEMPLATE_COPY
REAL_MODULES = ("scripts/reconcile_records.py", "scripts/reconcile_approval.py",
                "scripts/reconcile_disposition.py", "scripts/reconcile_paths.py",
                "scripts/reconcile_config.py", "scripts/review_signature.py",
                "scripts/admission_metadata.py", "scripts/admission_transport.py")
RECEIPT_KEYS = {"record_type", "packet_id", "packet_ref", "packet_sha256", "plan_ref", "plan_sha256",
                "reviewer", "author_session", "protected_paths_approved", "verdict", "findings",
                "approved_at", "delivered_commit", "attestation"}
ACTIVATION_KEYS = {"record_type", "exempt", "issued_at", "attestation"}
MOMENT = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
TOPICS = ("semantic_versioning", "breaking_changes", "api_schema_compatibility",
          "database_migrations", "dependency_management", "packaging_distribution", "supported_platforms",
          "artefact_integrity", "release_qualification", "documentation_changelogs",
          "rollback_forward_recovery", "post_release_acceptance")
STATEMENT = ("This packet touches nothing in this area, so there is no behaviour or record for "
             "the topic to constrain.")

PLAN = """---
schema: flowstate-plan-v1
id: PLAN-SDLC-001
revision: r11
status: draft
---

# PLAN-SDLC-001 — Continuous reconciliation and release management (r11)

## 9. Delivery packets

| Packet | Plain name | Status |
|---|---|---|
| SIGNER1 | Signer subcommand for plan approvals | Blocked on D-SDLC-07 |

### SIGNER1 — Signer subcommand for plan approvals

- **Kind:** implementation

## 10. Verification and quality gates

Every negative control is rejected.
"""

FAKE_VALIDATOR = r'''"""Stand-in for the pinned validator: the grammar names and one refusal marker."""
import sys
from pathlib import Path

PLAN = r"PLAN-[A-Z][A-Z0-9-]*-[0-9]{3}"
PACKET = r"[A-Z][A-Z0-9]*[0-9]+[a-z]?(?:\.[0-9]+)?"


def unfenced(lines):
    return list(lines)


def main():
    failed = "INVALID-PLAN" in Path(sys.argv[1]).read_text(encoding="utf-8")
    if failed:
        print("FAIL plan.md: invalid on purpose", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
'''

FAKE_CONFIG = """class ReconcileError(Exception):
    pass
"""

FAKE_RECORDS = '''"""Stand-in for FlowState's reconcile_records: closed keys and packet-id membership only."""
import json
from scripts.reconcile_config import ReconcileError

PACKET_KEYS = {"record_type", "packet_id", "title", "plan_ref", "plan_sha256", "author_session",
               "allowed_paths", "protected_paths", "deliverables_new", "watched", "dependencies",
               "release_disposition"}
APPROVAL_KEYS = {"record_type", "packet_id", "packet_ref", "packet_sha256", "plan_ref", "plan_sha256",
                 "reviewer", "author_session", "protected_paths_approved", "verdict", "findings",
                 "approved_at", "delivered_commit", "attestation"}


def _load(raw, keys, label, packet_ids):
    try:
        record = json.loads(raw)
    except ValueError:
        raise ReconcileError(label + " is not strict JSON")
    if not isinstance(record, dict) or set(record) != keys:
        raise ReconcileError(label + " keys must be exactly the closed set")
    if record["packet_id"] not in packet_ids:
        raise ReconcileError(label + " packet_id is invalid")
    return record


def load_packet(raw, packet_ids):
    return _load(raw, PACKET_KEYS, "work-packet record", packet_ids)


def load_approval(raw, packet_ids):
    record = _load(raw, APPROVAL_KEYS, "approval receipt", packet_ids)
    if set(record["reviewer"]) != {"actor", "session", "evidence"}:
        raise ReconcileError("approval receipt reviewer is invalid")
    return record
'''

VERIFY_APPROVAL = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from scripts.reconcile_approval import verify_approval
from scripts.reconcile_config import ReconcileError
read = lambda path: open(path, "rb").read()
try:
    verify_approval(read(sys.argv[2]), read(sys.argv[3]), read(sys.argv[4]), bytes.fromhex(sys.argv[5]),
                    json.loads(sys.argv[6]))
except ReconcileError as error:
    sys.exit(str(error))
print("accepted")
"""


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def read_json(path):
    return json.loads(read_bytes(path))


def mint(path, seed):
    """A throwaway Ed25519 key in the signer's PEM layout, readable by its owner only."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.from_private_bytes(bytes(range(seed, seed + 32)))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(pem)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return public.hex()


def write_session(sessions, sid, name, texts, models=("anthropic/claude-sonnet-5-5",), slug="--tmp-work--"):
    """One Pi session file: header, optional session name, user turns, one assistant turn per model."""
    directory = os.path.join(sessions, slug)
    os.makedirs(directory, exist_ok=True)
    entries = [{"type": "session", "version": 3, "id": sid,
                "timestamp": "2026-11-27T10:00:00.000Z", "cwd": "/tmp/work"}]
    if name is not None:
        entries.append({"type": "session_info", "name": name})
    for text in texts:
        entries.append({"type": "message", "message": {
            "role": "user", "content": [{"type": "text", "text": text}]}})
    for model in models:
        provider, label = model.split("/", 1)
        entries.append({"type": "message", "message": {
            "role": "assistant", "provider": provider, "model": label,
            "content": [{"type": "text", "text": "reviewed"}]}})
    path = os.path.join(directory, "2026-11-27T10-00-00-000Z_{0}.jsonl".format(sid))
    with open(path, "w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")
    return path


def quiet():
    return mock.patch("sys.stdout", new_callable=io.StringIO)


def work_packet(**changes):
    """A work-packet record over the fixed plan, as the fixture and the signer's subprocess specs write it."""
    record = {"record_type": "flowstate-work-packet-v1", "packet_id": PACKET_ID, "title": PACKET_NAME,
              "plan_ref": PLAN_REF, "plan_sha256": sha256(PLAN.encode()), "author_session": AUTHOR,
              "allowed_paths": ["signers/attest.py", "signers/*.py"],
              "protected_paths": ["signers/plan_approval.py", "signers/attest.py"],
              "deliverables_new": ["signers/plan_approval.py"], "watched": ["signers/**"],
              "dependencies": [], "release_disposition": {}}
    record.update(changes)
    return record


class SignerFixture:
    """Temp plans directory, attempts tree, Pi store, keys and a stand-in FlowState root."""

    REAL_PLANS = False

    def setUp(self):
        real_plans = pa.PLANS_DIR
        if self.REAL_PLANS:
            self._require_real_inputs(real_plans)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans = os.path.join(self.tmp, "Dropbox", "FlowState", "Knowledge", "Plans")
        self.attempts = os.path.join(self.tmp, "Dropbox", "FlowState", "Metadata", "attempts")
        self.attempt = os.path.join(self.attempts, ATTEMPT)
        self.sessions = os.path.join(self.tmp, "sessions")
        self.keys = os.path.join(self.tmp, "keys")
        self.root = os.path.join(self.tmp, "flowstate")
        for directory in (self.plans, self.attempt, self.sessions, self.keys,
                          os.path.join(self.root, "scripts")):
            os.makedirs(directory, exist_ok=True)
        if self.REAL_PLANS:
            # The real pinned bytes, copied so that no test writes into Dropbox.
            self.validator = shutil.copy(os.path.join(real_plans, "validate_plan.py"), self.plans)
            self.index = shutil.copy(os.path.join(real_plans, "PLAN-INDEX.md"), self.plans)
            shutil.copy(os.path.join(real_plans, TEMPLATE), os.path.join(self.plans, TEMPLATE_COPY))
            self.real_plans = real_plans
        else:
            self.validator = write(os.path.join(self.plans, "validate_plan.py"), FAKE_VALIDATOR)
            self.index = write(os.path.join(self.plans, "PLAN-INDEX.md"), (
                "# FlowState planning index\n\n| File | SHA-256 |\n|---|---|\n"
                "| `validate_plan.py` | `%s` |\n") % sha256(read_bytes(self.validator)))
            write(os.path.join(self.plans, PLAN_NAME), PLAN)
        # The stand-in worktree: FlowState's pure signature modules plus the fake records module.
        copy_modules(TRUSTED_SRC, self.root)
        write(os.path.join(self.root, "scripts", "reconcile_config.py"), FAKE_CONFIG)
        write(os.path.join(self.root, "scripts", "reconcile_records.py"), FAKE_RECORDS)
        self.approval_key = os.path.join(self.keys, "plan-approval.pem")
        self.review_key = os.path.join(self.keys, "review-attestor.pem")
        self.execution_key = os.path.join(self.keys, "execution-authority.pem")
        self.public = mint(self.approval_key, 1)
        mint(self.review_key, 33)
        mint(self.execution_key, 65)
        self.findings = write(os.path.join(self.tmp, "findings.json"),
                              json.dumps([{"id": "F1", "severity": "P3", "status": "resolved"}]))
        self.out = os.path.join(self.attempt, "plan-approval.json")
        self.write_packet(self.packet())
        patches = [
            mock.patch.multiple(
                pa, PLANS_DIR=self.plans, VALIDATOR=self.validator, PLAN_INDEX=self.index,
                APPROVAL_KEY=self.approval_key,
                PUBLIC_KEY_HEX=os.path.join(self.keys, "plan-approval.pub.hex"),
                FLOWSTATE_SRC=self.root),
            mock.patch.multiple(attest, META_ATTEMPTS=self.attempts, REVIEW_KEY=self.review_key,
                                EXECUTION_KEY=self.execution_key),
            mock.patch.object(so, "PI_SESSIONS_DIR", self.sessions),
            mock.patch.dict(os.environ),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("FLOWSTATE_SRC", None)

    def _require_real_inputs(self, real_plans):
        """Skip, naming the remedy, unless a real worktree and the real Plans files are available."""
        root = os.path.abspath(os.path.expanduser(os.environ.get("FLOWSTATE_SRC") or pa.FLOWSTATE_SRC))
        missing = [name for name in REAL_MODULES if not os.path.isfile(os.path.join(root, name))]
        if missing:
            self.skipTest("FLOWSTATE_SRC (or the signer default) must name a FlowState worktree at or "
                          "after origin/next 70f84ef5; {0} lacks {1}".format(root, ", ".join(missing)))
        for name in ("validate_plan.py", "PLAN-INDEX.md", TEMPLATE, PLAN_NAME):
            if not os.path.isfile(os.path.join(real_plans, name)):
                self.skipTest("Dropbox Plans directory is not synced: no " + name)
        self.real_root = root

    def packet(self, **changes):
        return work_packet(**changes)

    def write_packet(self, record):
        """Write the packet bytes; the reviewer's transcript cites the live digests of both inputs."""
        path = write(os.path.join(self.attempt, "packet.json"), json.dumps(record, indent=2).encode("utf-8"))
        self.packet_sha = sha256(read_bytes(path))
        plan_path = os.path.join(self.plans, os.path.basename(record["plan_ref"]))
        # The plan digest the reviewer saw is the live file's, so a packet that binds other plan
        # bytes is refused for that mismatch and not for its transcript.
        self.plan_sha = (sha256(read_bytes(plan_path)) if os.path.isfile(plan_path)
                         else record["plan_sha256"])
        write_session(self.sessions, REVIEWER, "plan-reviewer",
                      ["plan %s and packet %s" % (self.plan_sha, self.packet_sha)])
        write_session(self.sessions, AUTHOR, "Senior-Engineer", ["wrote the packet"])
        return path

    def sign(self, **overrides):
        options = {"packet": os.path.join(self.attempt, "packet.json"), "reviewer_session": REVIEWER,
                   "verdict": "ACCEPT", "findings": self.findings, "delivered_commit": "",
                   "flowstate_src": None}
        options.update(overrides)
        with quiet():
            return pa.cmd_plan_approval(argparse.Namespace(**options))

    def refused(self, *fragments, **overrides):
        """Sign, expect a refusal naming every fragment, and prove nothing was written."""
        with self.assertRaises(SystemExit) as raised:
            self.sign(**overrides)
        for fragment in fragments:
            self.assertIn(fragment, str(raised.exception))
        self.assertFalse(os.path.exists(self.out), "a refusal writes no receipt")
        return str(raised.exception)


class PlanApprovalReceiptTest(SignerFixture, unittest.TestCase):
    def test_valid_inputs_sign_a_receipt_that_verifies_under_the_public_key(self):
        self.assertEqual(self.sign(), 0)
        raw = read_bytes(self.out)
        receipt = json.loads(raw)
        verify_signature(receipt, self.public)
        self.assertEqual(raw, json.dumps(receipt, indent=2, sort_keys=True).encode("utf-8"))
        self.assertEqual(set(receipt), RECEIPT_KEYS)
        packet = read_json(os.path.join(self.attempt, "packet.json"))
        self.assertEqual(receipt["record_type"], "flowstate-plan-approval-v1")
        self.assertEqual(receipt["packet_id"], PACKET_ID)
        self.assertEqual(receipt["packet_ref"],
                         "dropbox:/FlowState/Metadata/attempts/%s/packet.json" % ATTEMPT)
        self.assertEqual(receipt["packet_sha256"], self.packet_sha)
        self.assertEqual(receipt["plan_ref"], PLAN_REF)
        self.assertEqual(receipt["plan_sha256"], sha256(PLAN.encode()))
        self.assertEqual(receipt["author_session"], packet["author_session"])
        self.assertEqual(receipt["protected_paths_approved"], sorted(packet["protected_paths"]))
        self.assertEqual(receipt["verdict"], "ACCEPT")
        self.assertEqual(receipt["findings"], [{"id": "F1", "severity": "P3", "status": "resolved"}])
        self.assertRegex(receipt["approved_at"], "^" + MOMENT + "$")
        self.assertEqual(receipt["delivered_commit"], "")
        self.assertEqual(receipt["attestation"]["algorithm"], "Ed25519")
        self.assertEqual(receipt["attestation"]["key_id"], hashlib.sha256(bytes.fromhex(self.public)).hexdigest())
        self.assertRegex(receipt["attestation"]["signature"], "^[0-9a-f]{128}$")

    def test_reviewer_triple_is_projected_from_the_observation(self):
        self.sign()
        reviewer = read_json(self.out)["reviewer"]
        self.assertEqual(set(reviewer), {"actor", "session", "evidence"})
        self.assertEqual(reviewer["session"], REVIEWER)
        # RECORDS1 admits no colon in a label: the observed user:<name>:<agent> is written with dots.
        self.assertRegex(reviewer["actor"], r"^user\.[a-z_][a-z0-9_-]*\.plan-reviewer$")
        self.assertLessEqual(len(reviewer["actor"]), 64)
        self.assertTrue(reviewer["evidence"].startswith("local pi harness store: session " + REVIEWER))
        self.assertIn("answered by anthropic/claude-sonnet-5-5", reviewer["evidence"])
        self.assertLessEqual(len(reviewer["evidence"]), 200)
        self.assertNotIn("\n", reviewer["evidence"])

    def test_a_delivered_commit_is_carried(self):
        self.sign(delivered_commit="ab" * 20)
        self.assertEqual(read_json(self.out)["delivered_commit"], "ab" * 20)

    def test_packet_ids_reach_the_flowstate_module_from_the_plan_bytes(self):
        self.write_packet(self.packet(packet_id="PLAN-SDLC-001/OTHER9"))
        self.refused("refused by FlowState scripts/reconcile_records.py", "packet_id is invalid")

    def test_reviewer_transcript_lacking_the_digests_is_refused(self):
        write_session(self.sessions, REVIEWER, "plan-reviewer", ["reviewed something else"])
        message = self.refused("reviewer session", "cannot be corroborated", "does not reference candidate terms")
        self.assertIn(self.plan_sha, message)
        self.assertIn(self.packet_sha, message)

    def test_reviewer_transcript_lacking_only_the_packet_digest_is_refused(self):
        write_session(self.sessions, REVIEWER, "plan-reviewer", ["plan %s" % self.plan_sha])
        self.refused("does not reference candidate terms ['" + self.packet_sha + "']")

    def test_reviewer_launched_without_a_review_role_is_refused(self):
        for name in ("Junior-Engineer", "Code-Reviewer", None):
            with self.subTest(name=name):
                write_session(self.sessions, REVIEWER, name,
                              ["plan %s packet %s" % (self.plan_sha, self.packet_sha)])
                self.refused("was launched as")

    def test_reviewer_launched_as_qa_engineer_is_accepted(self):
        write_session(self.sessions, REVIEWER, "QA-Engineer",
                      ["plan %s packet %s" % (self.plan_sha, self.packet_sha)])
        self.assertEqual(self.sign(), 0)

    def test_reviewer_whose_agent_name_cannot_be_read_is_refused(self):
        path = write_session(self.sessions, REVIEWER, None,
                             ["plan %s packet %s" % (self.plan_sha, self.packet_sha)])
        with open(path, "w", encoding="utf-8") as handle:
            for entry in ({"type": "session", "id": REVIEWER, "timestamp": "2026-11-27T10:00:00.000Z"},
                          {"type": "session_info", "name": 123},
                          {"type": "message", "message": {"role": "assistant", "provider": "p", "model": "m",
                                                          "content": [{"type": "text",
                                                                       "text": self.plan_sha + self.packet_sha}]}}):
                handle.write(json.dumps(entry) + "\n")
        self.refused("was launched as 'pi'")

    def test_reviewer_ambiguous_in_the_store_is_refused(self):
        write_session(self.sessions, REVIEWER, "plan-reviewer", ["x"], slug="--tmp-other--")
        self.refused("reviewer session", "cannot be corroborated", "ambiguous")

    def test_reviewer_absent_from_the_pi_store_is_refused(self):
        self.refused("reviewer session " + UNKNOWN, "cannot be corroborated", "not found",
                     reviewer_session=UNKNOWN)

    def test_reviewer_that_is_not_a_pi_session_is_refused(self):
        for sid in ("553c98c6-0a19-4a71-b12d-16456dfc7067", "ses_abc123", "garbage", ""):
            with self.subTest(sid=sid):
                self.refused("reviewer session", "is not a persisted Pi session", reviewer_session=sid)

    def test_reviewer_equal_to_the_packets_author_is_refused(self):
        write_session(self.sessions, AUTHOR, "plan-reviewer",
                      ["plan %s packet %s" % (self.plan_sha, self.packet_sha)])
        self.refused("is also the packet's author session", reviewer_session=AUTHOR)

    def test_author_absent_from_the_pi_store_is_refused(self):
        self.write_packet(self.packet(author_session=UNKNOWN))
        self.refused("author session " + UNKNOWN, "cannot be corroborated")

    def test_author_that_is_not_a_pi_session_is_refused(self):
        self.write_packet(self.packet(author_session="unverified"))
        self.refused("author session 'unverified'", "is not a persisted Pi session")

    def test_plan_failing_the_validator_is_refused(self):
        write(os.path.join(self.plans, PLAN_NAME), PLAN.replace("status: draft", "status: INVALID-PLAN"))
        self.refused("fail the pinned validator", "FAIL plan.md")

    def test_validator_digest_differing_from_its_pin_is_refused(self):
        with open(self.validator, "a", encoding="utf-8") as handle:
            handle.write("\n# one more byte\n")
        self.refused("differs from its PLAN-INDEX.md pin")

    def test_index_without_a_pin_is_refused(self):
        write(self.index, "# FlowState planning index\n\nNo table here.\n")
        self.refused("pins no validate_plan.py digest")

    def test_packet_that_does_not_load_is_refused(self):
        self.write_packet(self.packet(extra="x"))
        self.refused("refused by FlowState scripts/reconcile_records.py", "closed set")

    def test_packet_binding_other_plan_bytes_is_refused(self):
        self.write_packet(self.packet(plan_sha256="ab" * 32))
        self.refused("binds plan sha256 " + "ab" * 32)

    def test_plan_named_by_the_packet_must_exist(self):
        self.write_packet(self.packet(plan_ref="dropbox:/FlowState/Knowledge/Plans/PLAN-OTHER-999-r1-x.md"))
        self.refused("plan bytes of dropbox:/FlowState/Knowledge/Plans/PLAN-OTHER-999-r1-x.md", "is unreadable")

    def test_packet_outside_the_attempts_tree_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        elsewhere = write(os.path.join(self.tmp, "elsewhere", "packet.json"),
                          read_bytes(os.path.join(self.attempt, "packet.json")))
        self.refused("must sit in the Metadata attempts tree", packet=elsewhere)

    def test_missing_key_is_refused_and_nothing_is_signed(self):
        os.remove(self.approval_key)
        self.refused("plan-approval.pem is missing", "attest.py keygen")

    def test_review_key_is_never_used(self):
        shutil.copy(self.review_key, self.approval_key)
        self.refused("is the review or execution key")
        shutil.copy(self.execution_key, self.approval_key)
        self.refused("is the review or execution key")

    def test_key_readable_by_others_is_refused(self):
        os.chmod(self.approval_key, 0o644)
        self.refused("readable by its owner only", "0644")

    def test_existing_receipt_is_never_overwritten(self):
        write(self.out, "sentinel")
        with self.assertRaises(SystemExit) as raised:
            self.sign()
        self.assertIn("refusing to overwrite existing signed record", str(raised.exception))
        self.assertEqual(read_bytes(self.out), b"sentinel")

    def test_findings_must_carry_exactly_id_severity_and_status(self):
        for findings in ({"id": "F1"}, [{"id": "F1", "severity": "P3", "status": "resolved", "note": "x"}],
                         [{"id": "F1", "severity": "P3"}], [{"id": "", "severity": "P3", "status": "resolved"}]):
            with self.subTest(findings=findings):
                path = write(os.path.join(self.tmp, "findings.json"), json.dumps(findings))
                self.refused("findings must be a list", findings=path)

    def test_delivered_commit_must_be_a_commit_or_empty(self):
        self.refused("40-character commit", delivered_commit="abc")

    def test_a_non_accept_verdict_is_refused(self):
        self.refused("accepted packets only", verdict="REJECT")

    def test_an_unresolved_p0_to_p2_finding_is_refused(self):
        path = write(os.path.join(self.tmp, "open.json"),
                     json.dumps([{"id": "F1", "severity": "P0", "status": "open"}]))
        self.refused("unresolved P0 to P2", findings=path)
        path = write(os.path.join(self.tmp, "deferred.json"),
                     json.dumps([{"id": "F1", "severity": "P2", "status": "deferred"}]))
        self.refused("unresolved P0 to P2", findings=path)

    def test_a_resolved_p2_finding_is_signable(self):
        path = write(os.path.join(self.tmp, "resolved.json"),
                     json.dumps([{"id": "F1", "severity": "P2", "status": "resolved"}]))
        receipt = self.sign(findings=path)
        self.assertTrue(os.path.exists(self.out), "a resolved finding signs")

    def test_worktree_without_the_records_module_is_refused(self):
        os.remove(os.path.join(self.root, "scripts", "reconcile_records.py"))
        self.refused("has no scripts/reconcile_records.py", "FLOWSTATE_SRC", "70f84ef5")

    def test_source_root_comes_from_the_flag_then_the_environment_then_the_default(self):
        empty = os.path.join(self.tmp, "empty-worktree")
        os.makedirs(os.path.join(empty, "scripts"))
        with mock.patch.object(pa, "FLOWSTATE_SRC", empty):
            self.refused("FlowState worktree " + empty)
            os.environ["FLOWSTATE_SRC"] = self.root
            self.assertEqual(self.sign(), 0)
            os.remove(self.out)
            self.assertEqual(self.sign(flowstate_src=self.root), 0)


class ActivationRecordTest(SignerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.activation = os.path.join(self.attempt, "activation.json")

    def activate(self, exempt=None, out=None):
        with quiet():
            return pa.cmd_activation(argparse.Namespace(exempt=exempt, out=out or self.activation))

    def activation_refused(self, fragment, **overrides):
        with self.assertRaises(SystemExit) as raised:
            self.activate(**overrides)
        self.assertIn(fragment, str(raised.exception))
        self.assertFalse(os.path.exists(overrides.get("out") or self.activation))

    def test_signs_the_closed_key_set_with_the_plan_approval_key(self):
        pairs = [{"pr_number": 502, "head_sha": "a" * 40}, {"pr_number": 502, "head_sha": "b" * 40},
                 {"pr_number": 501, "head_sha": "c" * 40}, {"pr_number": 502, "head_sha": "a" * 40}]
        exempt = write(os.path.join(self.tmp, "exempt.json"), json.dumps(pairs))
        self.assertEqual(self.activate(exempt), 0)
        raw = read_bytes(self.activation)
        record = json.loads(raw)
        self.assertEqual(raw, json.dumps(record, indent=2, sort_keys=True).encode("utf-8"))
        self.assertEqual(set(record), ACTIVATION_KEYS)
        self.assertEqual(record["record_type"], "flowstate-activation-v1")
        self.assertEqual(record["exempt"], [pairs[2], pairs[0], pairs[1]])
        self.assertRegex(record["issued_at"], "^" + MOMENT + "$")
        verify_signature(record, self.public)  # the plan-approval key, not a new one
        with self.assertRaises(Exception):
            verify_signature(record, pa.public_key_hex(self.review_key))

    def test_an_empty_list_is_signed_when_no_file_is_given(self):
        self.assertEqual(self.activate(), 0)
        self.assertEqual(read_json(self.activation)["exempt"], [])

    def test_malformed_pairs_are_refused(self):
        for pairs in ([{"pr_number": 0, "head_sha": "a" * 40}], [{"pr_number": True, "head_sha": "a" * 40}],
                      [{"pr_number": 5, "head_sha": "abc"}], [{"pr": 5, "head_sha": "a" * 40}],
                      [{"pr_number": 5, "head_sha": "a" * 40, "extra": 1}],
                      [{"pr_number": "5", "head_sha": "a" * 40}]):
            with self.subTest(pairs=pairs):
                path = write(os.path.join(self.tmp, "exempt.json"), json.dumps(pairs))
                self.activation_refused("pr_number and head_sha pairs", exempt=path)

    def test_missing_key_is_refused(self):
        os.remove(self.approval_key)
        self.activation_refused("is missing")

    def test_outside_the_attempts_tree_is_refused(self):
        self.activation_refused("refusing to write outside the Metadata attempts tree",
                                out=os.path.join(self.tmp, "activation.json"))

    def test_existing_record_is_never_overwritten(self):
        write(self.activation, "sentinel")
        with self.assertRaises(SystemExit) as raised:
            self.activate()
        self.assertIn("never rewritten", str(raised.exception))
        self.assertEqual(read_bytes(self.activation), b"sentinel")


class KeygenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.key = os.path.join(self.tmp, "keys", "plan-approval.pem")
        self.public = os.path.join(self.tmp, "keys", "plan-approval.pub.hex")

    def test_generates_an_owner_only_key_and_its_public_hex_once(self):
        with quiet() as stdout:
            self.assertEqual(pa.generate_key(self.key, self.public), 0)
        self.assertIn("mode 0600", stdout.getvalue())
        self.assertEqual(stat.S_IMODE(os.stat(self.key).st_mode), 0o600)
        self.assertEqual(read_bytes(self.key).splitlines()[0], b"-----BEGIN PRIVATE KEY-----")
        public = read_bytes(self.public).decode("ascii")
        self.assertRegex(public, r"^[0-9a-f]{64}$")
        self.assertEqual(pa.public_key_hex(self.key), public)
        before = read_bytes(self.key)
        with quiet() as stdout:
            self.assertEqual(pa.generate_key(self.key, self.public), 0)
        self.assertIn("already exists", stdout.getvalue())
        self.assertEqual(read_bytes(self.key), before)

    def test_default_paths_sit_in_the_projects_home_never_beside_the_script(self):
        self.assertEqual(pa.APPROVAL_KEY, os.path.join(attest.common.PROJECT_HOME, "keys", "plan-approval.pem"))
        self.assertEqual(pa.PUBLIC_KEY_HEX, os.path.join(attest.common.PROJECT_HOME, "keys", "plan-approval.pub.hex"))
        self.assertNotIn(pa.APPROVAL_KEY, (attest.REVIEW_KEY, attest.EXECUTION_KEY))
        self.assertFalse(pa.APPROVAL_KEY.startswith(BASE), "a key is never looked for in the tool's folder")


class ReviewerIdentityTest(unittest.TestCase):
    """The pure projection of an observation into RECORDS1's reviewer triple."""

    def test_actor_drops_colons_and_evidence_is_bounded(self):
        models = ["anthropic/" + "m" * 30] * 6
        identity = pa._reviewer_identity({"actor_id": "user:baphled:plan-reviewer"}, REVIEWER, models)
        self.assertEqual(identity["actor"], "user.baphled.plan-reviewer")
        self.assertEqual(identity["session"], REVIEWER)
        self.assertLessEqual(len(identity["evidence"]), 200)
        self.assertTrue(identity["evidence"].startswith("local pi harness store: session " + REVIEWER))
        self.assertIn("answered by anthropic/mmmmmmmmmmmmmmmmmmmmmmmmmmmm", identity["evidence"])
        self.assertLess(identity["evidence"].count("anthropic/"), len(models))

    def test_evidence_without_models_names_the_session_only(self):
        identity = pa._reviewer_identity({"actor_id": "user:baphled:QA-Engineer"}, REVIEWER, [])
        self.assertEqual(identity["actor"], "user.baphled.QA-Engineer")
        self.assertNotIn("answered by", identity["evidence"])


class SubcommandWiringTest(unittest.TestCase):
    def help_for(self, *words):
        with mock.patch.object(sys, "argv", ["attest.py", *words, "--help"]), quiet() as stdout:
            with self.assertRaises(SystemExit) as raised:
                attest.main()
        self.assertEqual(raised.exception.code, 0)
        return stdout.getvalue()

    def test_every_subcommand_is_registered(self):
        for name, option in (("plan-approval", "--reviewer-session"), ("activation", "--exempt"),
                             ("keygen", "usage")):
            with self.subTest(name=name):
                self.assertIn(option, self.help_for(name))
        for name in ("review", "execution", "plan-approval", "activation", "keygen"):
            self.assertIn(name, self.help_for())


class RealFlowStateModulesTest(SignerFixture, unittest.TestCase):
    """The real pinned validator and index, the real RECORDS1 and APPROVAL1, and the gate's own decision."""

    REAL_PLANS = True

    def gate(self, receipt, packet, plan, public, ids):
        """APPROVAL1's own decision, in an isolated interpreter inside the real worktree."""
        run = subprocess.run([sys.executable, "-I", "-B", "-c", VERIFY_APPROVAL, self.real_root,
                              receipt, packet, plan, public, json.dumps(ids)],
                             capture_output=True, cwd=self.real_root, check=False)
        return run.returncode, run.stdout.decode().strip(), run.stderr.decode().strip()

    def template_packet(self, **changes):
        record = {"record_type": "flowstate-work-packet-v1", "packet_id": "PLAN-EXAMPLE-001/E0",
                  "title": "Resolve source and contract", "plan_ref": TEMPLATE_REF,
                  "plan_sha256": sha256(read_bytes(os.path.join(self.plans, TEMPLATE_COPY))),
                  "author_session": AUTHOR, "allowed_paths": ["signers/attest.py", "signers/tests/**"],
                  "protected_paths": ["signers/attest.py"], "deliverables_new": ["signers/plan_approval.py"],
                  "watched": ["**/Makefile"], "dependencies": [],
                  "release_disposition": {topic: {"status": "not-applicable", "statement": STATEMENT}
                                          for topic in TOPICS}}
        record.update(changes)
        return record

    def test_pinned_validator_matches_the_index_today(self):
        self.assertEqual(pa.check_validator_pin(os.path.join(self.real_plans, "validate_plan.py"),
                                               os.path.join(self.real_plans, "PLAN-INDEX.md")),
                         os.path.join(self.real_plans, "validate_plan.py"))

    def test_receipt_signs_through_the_real_modules_and_passes_the_real_gate(self):
        ids = ["PLAN-EXAMPLE-001", "PLAN-EXAMPLE-001/E0"]
        self.write_packet(self.template_packet())
        self.assertEqual(self.sign(flowstate_src=self.real_root), 0)
        receipt_path, packet_path = self.out, os.path.join(self.attempt, "packet.json")
        plan_path = os.path.join(self.plans, TEMPLATE_COPY)
        self.assertEqual(self.gate(receipt_path, packet_path, plan_path, self.public, ids),
                         (0, "accepted", ""))
        # Under any other key, or after one changed byte of the packet, the gate refuses it.
        receipt = read_json(receipt_path)
        receipt.pop("attestation")
        with quiet():
            forged_path = write(os.path.join(self.tmp, "forged.json"),
                                json.dumps(attest.ed25519_sign(receipt, self.review_key)).encode("utf-8"))
        self.assertIn("signature refused",
                      self.gate(forged_path, packet_path, plan_path, self.public, ids)[2])
        changed = write(os.path.join(self.tmp, "changed-packet.json"), read_bytes(packet_path) + b" ")
        self.assertIn("packet digest differs",
                      self.gate(receipt_path, changed, plan_path, self.public, ids)[2])

    def test_packet_ids_come_from_the_pinned_validators_own_grammar(self):
        validator = os.path.join(self.real_plans, "validate_plan.py")
        _, ids = pa.admit_plan(read_bytes(os.path.join(self.real_plans, PLAN_NAME)), validator)
        self.assertIn("PLAN-SDLC-001", ids)
        self.assertIn("PLAN-SDLC-001/SIGNER1", ids)
        self.assertIn("PLAN-SDLC-001/RECORDS1", ids)
        self.assertNotIn("PLAN-SDLC-001/R4", ids)  # an earlier label in the section 9 table, not a heading
        template = read_bytes(os.path.join(self.real_plans, TEMPLATE)).decode("utf-8")
        fenced = template.replace(
            "### E0 — Resolve source and contract",
            "```\n### Z9 — Not a packet\n```\n\n### E0 — Resolve source and contract", 1)
        self.assertEqual(pa.admit_plan(fenced.encode("utf-8"), validator)[1],
                         ["PLAN-EXAMPLE-001", "PLAN-EXAMPLE-001/E0"])

    def test_a_packet_the_real_module_refuses_never_reaches_the_key(self):
        self.write_packet(self.template_packet(deliverables_new=["*.py"]))  # a pattern, not a literal
        with self.assertRaises(SystemExit) as raised:
            self.sign(flowstate_src=self.real_root)
        self.assertIn("refused by FlowState scripts/reconcile_records.py", str(raised.exception))
        self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
