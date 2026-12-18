"""Tests for the plan-approval and activation signer (signers).

Hermetic tests use a stand-in plan validator, a stand-in source checkout and fake Pi sessions. The project's
identity is the profile its temporary repository commits: a copy of pipeline/testdata/blank-profile.toml whose
evidence root and source modules are the test's own (pipeline/test_profile_home.py builds the project).

`attest.py` reads `trusted-src/` from the project's home (FACTORY_HOME, else `<project>/.factory` of the working
directory's repository) and from nowhere else, and its record types, evidence paths, reviewer roles and source
modules from the profile that repository commits; the trusted source is the tip of the integration branch on the
remote, fetched every time the signer runs (runner/common.py). So before the signer is imported this module makes a
temporary project, commits its profile (pipeline/test_profile_home.py builds it), installs the home, gives the
project a scratch origin whose integration branch holds the pure modules the signer imports and adds `trusted-src`
in the home as a worktree of it; it sets `FACTORY_HOME` to that home for the process and changes into the project
for the import (the program is asked about the repository it runs in). The modules are copied read-only from
`SOFTWARE_FACTORY_TRUSTED_SRC`, a folder whose `scripts/` hold them and everything they import (a project's
trusted-src, or a copy); without one these specs are skipped, naming it, because the signature module is the
project's own and is never faked here. No test writes into a real evidence folder or into a worktree.

The scratch project's remote and integration branch are the blank profile's, which every temporary project here
commits: `scratch_origin`, `clone_bare`, `add_trusted_worktree`, `link_trusted_source` and `push` build such
scratch repositories for the other test modules, and nothing in them reaches a real repository.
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
sys.path.insert(0, BASE)  # the factory's own runner.admission
sys.path.insert(0, os.path.join(BASE, "pipeline"))
from runner.admission.reconcile.disposition import TOPICS  # noqa: E402
import test_profile_home as fixture  # noqa: E402  (a temporary project whose profile is committed and home installed)

# A project's trusted source, for the pure modules the signer imports; only a real checkout holds them.
TRUSTED_SRC = os.path.abspath(os.path.expanduser(
    os.environ.get("SOFTWARE_FACTORY_TRUSTED_SRC") or os.path.join(BASE, "trusted-src")))
if not os.path.isfile(os.path.join(TRUSTED_SRC, "scripts", "review_signature.py")):
    raise unittest.SkipTest("SOFTWARE_FACTORY_TRUSTED_SRC must name a project's trusted source, which holds "
                            "scripts/review_signature.py; " + TRUSTED_SRC + " does not")
# The pure modules the signer imports: every module of the checkout's scripts/, read-only. They are committed
# into each scratch origin's integration branch, so the home's trusted-src is a real worktree holding them all.
HOME_MODULES = tuple(sorted(name for name in os.listdir(os.path.join(TRUSTED_SRC, "scripts"))
                            if name.endswith(".py")))
SIGNATURE_DOMAIN = "FLOW" + "STATE-REVIEW-V1"  # the domain the pinned bytes were signed under (the name is built so no file names it)
SOURCE_MODULES = ("scripts/reconcile_records.py", "scripts/review_signature.py")  # the profile's source.modules
# The scratch project's remote and integration branch: the blank profile's, which every temporary project here
# commits, so the trusted source is fetched from the branch the profile names.
BRANCH = fixture.values_of(fixture.blank_text())["repository"]["integration_branch"]
REF = "refs/remotes/origin/%s" % BRANCH  # the remote-tracking ref the trusted source is fetched to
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


def profile_text_of(text):
    """A blank profile text with the signature domain, the packet type and this test's source modules."""
    text = fixture.set_key(text, "records", "signature_domain", SIGNATURE_DOMAIN)
    text = fixture.set_key(text, "records", "packet_type", "example-work-packet-v1")
    return fixture.set_key(text, "source", "modules", list(SOURCE_MODULES))


def profile_text(evidence_root):
    """The blank profile with its evidence root under EVIDENCE_ROOT and this test's source modules: what each
    temporary project here commits."""
    text = fixture.set_key(fixture.blank_text(), "evidence", "root", evidence_root)
    return profile_text_of(text)


def scratch_origin(path, user_home, profile=None):
    """A scratch stand-in for GitHub at PATH: a bare repository whose integration branch holds two commits, a
    README and the pure modules the signer imports (TRUSTED_SRC's scripts/), with PROFILE (a factory.toml's text)
    beside them when a project's profile is to be read from it. Made through a temporary clone, removed after."""
    env = git_env(user_home)
    seed = path + "-seed"
    git(os.path.dirname(path), "init", "-q", "-b", BRANCH, seed, env=env)
    try:
        write(os.path.join(seed, "README.md"), "# A scratch project\n")
        git(seed, "add", "-A", env=env)
        git(seed, *COMMITTER, "commit", "-q", "-m", "one", env=env)
        copy_modules(TRUSTED_SRC, seed)
        if profile is not None:
            write(os.path.join(seed, fixture.PROFILE), profile)
        git(seed, "add", "-A", env=env)
        git(seed, *COMMITTER, "commit", "-q", "-m", "the pure modules the signer imports", env=env)
        git(os.path.dirname(path), "init", "-q", "--bare", "-b", BRANCH, path, env=env)
        git(seed, "push", "-q", path, BRANCH, env=env)
    finally:
        shutil.rmtree(seed, True)
    return path


def clone_bare(origin, path, user_home):
    """A bare clone of a scratch origin, as a project's repository is: the integration branch fetched into REF."""
    env = git_env(user_home)
    git(os.path.dirname(path), "clone", "-q", "--bare", origin, path, env=env)
    git(path, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*", env=env)
    git(path, "fetch", "-q", "origin", env=env)
    return path


def add_trusted_worktree(project, home, user_home):
    """`<home>/trusted-src`, a worktree of PROJECT (plain or bare) detached at the remote's integration branch: what
    the move leaves in the real home. PROJECT must already know that ref."""
    trusted = os.path.join(home, "trusted-src")
    git(project, "worktree", "add", "-q", "--detach", trusted, "origin/%s" % BRANCH, env=git_env(user_home))
    return trusted


def link_trusted_source(project, home, user_home):
    """Gives PROJECT (a repository with no origin worth keeping) a scratch origin and the home its trusted-src.

    The origin's integration branch is PROJECT's own history (its committed profile with it) and, on top of it,
    the pure modules the signer imports; PROJECT takes it as `origin`, fetches REF and adds `<home>/trusted-src`
    there, detached. Returns the origin's path, for the tests that push to it.
    """
    project = os.path.abspath(project)
    origin = os.path.join(os.path.dirname(project), os.path.basename(project) + "-origin.git")
    seed = os.path.join(os.path.dirname(project), os.path.basename(project) + "-origin-seed")
    env = git_env(user_home)
    git(os.path.dirname(project), "init", "-q", "--bare", "-b", BRANCH, origin, env=env)
    git(os.path.dirname(project), "clone", "-q", project, seed, env=env)
    try:
        git(seed, "checkout", "-q", "-b", BRANCH, env=env)
        copy_modules(TRUSTED_SRC, seed)
        git(seed, "add", "-A", env=env)
        git(seed, *COMMITTER, "commit", "-q", "-m", "the pure modules the signer imports", env=env)
        git(seed, "push", "-q", origin, BRANCH, env=env)
    finally:
        shutil.rmtree(seed, True)
    subprocess.run(["git", "-C", project, "remote", "remove", "origin"], env=env, capture_output=True)
    git(project, "remote", "add", "origin", origin, env=env)
    git(project, "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*", env=env)
    add_trusted_worktree(project, home, user_home)
    return origin


def push(origin, user_home, files):
    """A new commit on a scratch origin's integration branch: FILES (path to bytes) written through a temporary
    clone and pushed; the commit id."""
    work = tempfile.mkdtemp(prefix="signer-push.")
    env = git_env(user_home)
    try:
        git(os.path.dirname(work), "clone", "-q", origin, work, env=env)
        for path, raw in files.items():
            write(os.path.join(work, path), raw)
        git(work, "add", "-A", env=env)
        git(work, *COMMITTER, "commit", "-q", "-m", "pushed by a test", env=env)
        git(work, "push", "-q", "origin", BRANCH, env=env)
        return git(work, "rev-parse", "HEAD", env=env)
    finally:
        shutil.rmtree(work, True)


def make_import_home():
    """A temporary project with its profile committed, its home installed and a trusted source that is a worktree
    of a scratch origin: what the signer needs to be importable.

    pipeline/test_profile_home.py's project (the blank profile with this test's evidence root and source modules,
    committed) with the home it installs (mode 0700, a .gitignore holding *). Its source.toml names the remote's
    integration branch, as a real home does, and `link_trusted_source` gives the project a scratch origin whose
    branch is the project's own history plus the pure modules the signer imports, with `<home>/trusted-src` a
    worktree there, detached. The home holds no key and no config.json, which every test makes for itself. The
    signer is imported from inside the project: the repository it is asked about is the one it runs in. The paths
    are module attributes, for the specs on the home itself. It lives as long as the process (removed at exit):
    every later test module imports the same signer, which keeps its paths.
    """
    project = fixture.Project(lambda text: profile_text_of(text))
    atexit.register(shutil.rmtree, project.tmp, True)
    user_home = os.path.join(project.tmp, "user-home")
    os.mkdir(user_home)
    write(os.path.join(project.home, "source.toml"), 'ref = "%s"\n' % REF)
    link_trusted_source(project.worktree, project.home, user_home)
    previous = os.environ.get("FACTORY_HOME")
    os.environ["FACTORY_HOME"] = project.home
    atexit.register(restore_home, previous)
    return project


def restore_home(previous):
    if previous is None:
        os.environ.pop("FACTORY_HOME", None)
    else:
        os.environ["FACTORY_HOME"] = previous


IMPORT_PROJECT = make_import_home()
IMPORT_HOME = IMPORT_PROJECT.home
IMPORT_USER_HOME = os.path.join(IMPORT_PROJECT.tmp, "user-home")
IMPORT_VALUES = IMPORT_PROJECT.values
EVIDENCE, RECORDS = IMPORT_VALUES["evidence"], IMPORT_VALUES["records"]
sys.path.insert(0, os.path.join(BASE, "signers"))

_imported = os.getcwd()
os.chdir(IMPORT_PROJECT.worktree)  # the signer asks the loader about the repository it runs in
try:
    import attest  # noqa: E402  (binds the project's scripts.review_signature from the home's trusted-src, read-only)
    import plan_approval as pa  # noqa: E402
    import session_observation as so  # noqa: E402
    from runner.admission.review.signature import verify_signature as _verify  # noqa: E402
finally:
    os.chdir(_imported)


def verify_signature(record, public_key):
    return _verify(record, public_key, SIGNATURE_DOMAIN)


ATTEMPT = "2026-11-27-signer1"
PLANS_REF = "%s/%s" % (EVIDENCE["ref_prefix"], EVIDENCE["plans"])  # a reference: ref_prefix, the plans folder
ATTEMPTS_REF = "%s/%s" % (EVIDENCE["ref_prefix"], EVIDENCE["attempts"])
PLAN_NAME = "PLAN-EXAMPLE-001-r1-signing.md"
PLAN_REF = PLANS_REF + "/" + PLAN_NAME
PACKET_ID, PACKET_NAME = "PLAN-EXAMPLE-001/SIGNER1", "Signer subcommand for plan approvals"
IDS = ["PLAN-EXAMPLE-001", PACKET_ID]
REVIEWER = "01a2b3c4-8d8e-7061-9621-50a9cec592e1"
AUTHOR = "01a3c4d5-9e9f-7061-9621-50a9cec592e2"
UNKNOWN = "01a2b3c4-8d8e-7061-9621-000000000000"
SIGNER = "01a4d5e6-aeaf-7061-9621-50a9cec592e3"
ACCEPTED = "reviewed\nVERDICT: ACCEPT\nFINDINGS: none"  # the last message of a plan-review turn that accepts
RECEIPT_KEYS = {"record_type", "packet_id", "packet_ref", "packet_sha256", "plan_ref", "plan_sha256",
                "reviewer", "author_session", "protected_paths_approved", "verdict", "findings",
                "approved_at", "delivered_commit", "attestation"}
ACTIVATION_KEYS = {"record_type", "exempt", "issued_at", "attestation"}
MOMENT = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"

PLAN = """---
schema: example-plan-v1
id: PLAN-EXAMPLE-001
revision: r1
status: draft
---

# PLAN-EXAMPLE-001 — Signing plan approvals (r1)

## 9. Delivery packets

| Packet | Plain name | Status |
|---|---|---|
| SIGNER1 | Signer subcommand for plan approvals | Blocked on a decision |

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

FAKE_RECORDS = '''"""Stand-in for the project's records module: closed keys and packet-id membership only."""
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


def write_session(sessions, sid, name, texts, models=("anthropic/claude-sonnet-5-5",), slug="--tmp-work--",
                  final="reviewed"):
    """One Pi session file: header, optional session name, user turns, one assistant turn per model (the last
    says `final`)."""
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
            "content": [{"type": "text", "text": final}]}})
    path = os.path.join(directory, "2026-11-27T10-00-00-000Z_{0}.jsonl".format(sid))
    with open(path, "w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry) + "\n")
    return path


def quiet():
    return mock.patch("sys.stdout", new_callable=io.StringIO)

DISPOSITION = {topic: {"status": "not-applicable", "statement": "This packet touches nothing in this area, so no "
                                                                  "behaviour or record exists for the topic to constrain."}
               for topic in TOPICS}  # what the factory's own packet loader requires


def work_packet(**changes):
    """A work-packet record over the fixed plan, as the fixture and the signer's subprocess specs write it."""
    record = {"record_type": "example-work-packet-v1", "packet_id": PACKET_ID, "title": PACKET_NAME,
              "plan_ref": PLAN_REF, "plan_sha256": sha256(PLAN.encode()), "author_session": AUTHOR,
              "allowed_paths": ["signers/attest.py", "signers/*.py"],
              "protected_paths": ["signers/plan_approval.py", "signers/attest.py"],
              "deliverables_new": ["signers/plan_approval.py"], "watched": ["signers/**"],
              "dependencies": [], "release_disposition": DISPOSITION}
    record.update(changes)
    return record


class SignerFixture:
    """Temp plans folder, attempts tree, Pi store, keys and a stand-in source checkout, under one temporary folder;
    the signer's paths are pointed at them, its record types, roles and names stay the profile's."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans = os.path.join(self.tmp, "evidence", "plans")
        self.attempts = os.path.join(self.tmp, "evidence", "attempts")
        self.attempt = os.path.join(self.attempts, ATTEMPT)
        self.sessions = os.path.join(self.tmp, "sessions")
        self.keys = os.path.join(self.tmp, "keys")
        self.root = os.path.join(self.tmp, "source")
        for directory in (self.plans, self.attempt, self.sessions, self.keys,
                          os.path.join(self.root, "scripts")):
            os.makedirs(directory, exist_ok=True)
        self.validator = write(os.path.join(self.plans, EVIDENCE["plan_validator"]), FAKE_VALIDATOR)
        self.index = write(os.path.join(self.plans, EVIDENCE["plan_index"]), (
            "# Example planning index\n\n| File | SHA-256 |\n|---|---|\n"
            "| `validate_plan.py` | `%s` |\n") % sha256(read_bytes(self.validator)))
        write(os.path.join(self.plans, PLAN_NAME), PLAN)
        # The stand-in source checkout: the project's pure modules plus the fake records module.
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
        self.out = os.path.join(self.attempt, RECORDS["plan_approval_file"])
        self.write_packet(self.packet())
        patches = [
            mock.patch.multiple(
                pa, PLANS_DIR=self.plans, VALIDATOR=self.validator, PLAN_INDEX=self.index,
                APPROVAL_KEY=self.approval_key,
                PUBLIC_KEY_HEX=os.path.join(self.keys, "plan-approval.pub.hex"),
                DEFAULT_SOURCE_WORKTREE=self.root),
            mock.patch.multiple(attest, ATTEMPTS=self.attempts, REVIEW_KEY=self.review_key,
                                EXECUTION_KEY=self.execution_key),
            mock.patch.dict(so.DEFAULT_STORES, {"pi": self.sessions}),
            mock.patch.dict(os.environ),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("FACTORY_SOURCE_WORKTREE", None)

    def packet(self, **changes):
        return work_packet(**changes)

    def write_packet(self, record):
        """Write the packet bytes; the reviewer's transcript cites the live digests of both inputs."""
        path = write(os.path.join(self.attempt, RECORDS["packet_file"]), json.dumps(record, indent=2).encode("utf-8"))
        self.packet_sha = sha256(read_bytes(path))
        plan_path = os.path.join(self.plans, os.path.basename(record["plan_ref"]))
        # The plan digest the reviewer saw is the live file's, so a packet that binds other plan
        # bytes is refused for that mismatch and not for its transcript.
        self.plan_sha = (sha256(read_bytes(plan_path)) if os.path.isfile(plan_path)
                         else record["plan_sha256"])
        write_session(self.sessions, REVIEWER, "plan-reviewer",
                      ["plan %s and packet %s" % (self.plan_sha, self.packet_sha)], final=ACCEPTED)
        write_session(self.sessions, AUTHOR, "Senior-Engineer", ["wrote the packet"])
        self.write_signer(["sign packet %s" % self.packet_sha])
        return path

    def write_signer(self, texts, name="factory-signer", sid=SIGNER):
        """The signer turn's session, the running one (`PI_SESSION_ID`): by default a factory-signer that holds
        the packet's digest."""
        write_session(self.sessions, sid, name, texts)
        os.environ["PI_SESSION_ID"] = sid

    def sign(self, **overrides):
        options = {"packet": os.path.join(self.attempt, RECORDS["packet_file"]),
                   "reviewer_session": REVIEWER, "verdict": "ACCEPT", "findings": self.findings,
                   "delivered_commit": "", "source_worktree": None}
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


class ProfileIdentityTest(unittest.TestCase):
    """What the signer took from the profile at import: the import home's values, nothing hard-coded."""

    def test_the_record_types_and_names_are_the_profiles(self):
        self.assertEqual((attest.REVIEW_TYPE, attest.EXECUTION_TYPE),
                         (RECORDS["agent_review_type"], RECORDS["review_execution_type"]))
        self.assertEqual((pa.RECORD_TYPE, pa.ACTIVATION_TYPE),
                         (RECORDS["plan_approval_type"], RECORDS["activation_type"]))
        self.assertEqual((pa.RECEIPT_NAME, pa.PACKETS_HEADING),
                         (RECORDS["plan_approval_file"], EVIDENCE["packets_heading"]))

    def test_the_evidence_paths_and_the_reference_prefix_are_the_profiles(self):
        self.assertEqual(attest.ATTEMPTS, os.path.join(EVIDENCE["root"], EVIDENCE["tree"], EVIDENCE["attempts"]))
        self.assertEqual(attest.common.EVIDENCE_ROOT, EVIDENCE["root"])
        self.assertEqual((pa.PLANS_DIR, pa.VALIDATOR, pa.PLAN_INDEX), (
            os.path.join(EVIDENCE["root"], EVIDENCE["tree"], EVIDENCE["plans"]),
            os.path.join(EVIDENCE["root"], EVIDENCE["tree"], EVIDENCE["plans"], EVIDENCE["plan_validator"]),
            os.path.join(EVIDENCE["root"], EVIDENCE["tree"], EVIDENCE["plans"], EVIDENCE["plan_index"])))
        self.assertEqual((pa.REF_PREFIX, pa.ATTEMPTS_NAME), (EVIDENCE["ref_prefix"], EVIDENCE["attempts"]))

    def test_the_reviewer_roles_and_the_source_checkout_are_the_profiles(self):
        self.assertEqual(pa.REVIEWER_AGENTS, frozenset(IMPORT_VALUES["review"]["plan_reviewers"]))
        self.assertEqual(pa.SOURCE_MODULES, tuple(SOURCE_MODULES))
        # The default source is the home's trusted-src (runner/common.py moves it to the integration branch's tip
        # before the signer is imported), never a checkout the profile names by hand.
        self.assertEqual((pa.DEFAULT_SOURCE_WORKTREE, attest.common.PINNED_SRC),
                         (os.path.join(IMPORT_HOME, "trusted-src"),) * 2)

    def test_the_runner_takes_the_repository_and_the_status_context_from_the_profile(self):
        common = attest.common
        self.assertEqual(common.REPOSITORY, IMPORT_VALUES["repository"]["slug"])
        self.assertEqual((common.REMOTE, common.INTEGRATION_BRANCH, common.RELEASE_BRANCH), (
            IMPORT_VALUES["repository"]["remote"], IMPORT_VALUES["repository"]["integration_branch"],
            IMPORT_VALUES["repository"]["release_branch"]))
        self.assertEqual(common.STATUS_CONTEXT, IMPORT_VALUES["checks"]["admission_context"])
        self.assertEqual(common.REF.pattern, EVIDENCE["ref_pattern"])


class PlanApprovalSignerTest(SignerFixture, unittest.TestCase):
    """AS8: nothing is signed unless a third session, a signer, runs the command, and the reviewer's last message
    ends in the verdict and a findings line. Each refusal names its reason and writes nothing."""

    def reviewer_says(self, final, prompt="plan %s packet %s"):
        write_session(self.sessions, REVIEWER, "plan-reviewer",
                      [(prompt % (self.plan_sha, self.packet_sha)) + " ACCEPT"], final=final)

    def test_a_signer_session_signs(self):
        self.assertEqual(self.sign(), 0)
        self.assertTrue(os.path.isfile(self.out))

    def test_no_session_id_is_refused(self):
        os.environ.pop("PI_SESSION_ID")
        self.refused("signer session", "PI_SESSION_ID")
        os.environ["PI_SESSION_ID"] = ""
        self.refused("signer session", "PI_SESSION_ID")

    def test_the_signer_equal_to_the_reviewer_or_the_author_is_refused(self):
        for sid, name in ((REVIEWER, "plan-reviewer"), (AUTHOR, "factory-signer")):
            with self.subTest(sid=sid):
                self.write_signer(["sign packet %s" % self.packet_sha], name=name, sid=sid)
                if sid == REVIEWER:
                    write_session(self.sessions, REVIEWER, "plan-reviewer",
                                  ["plan %s packet %s" % (self.plan_sha, self.packet_sha)], final=ACCEPTED)
                self.refused("signer session " + sid, "also")

    def test_a_signer_launched_as_another_agent_is_refused(self):
        for name in ("plan-reviewer", "Senior-Engineer", None):
            with self.subTest(name=name):
                self.write_signer(["sign packet %s" % self.packet_sha], name=name)
                self.refused("signer session " + SIGNER, "was launched as")

    def test_a_signer_transcript_without_the_packet_digest_is_refused(self):
        self.write_signer(["sign something else"])
        self.refused("signer session " + SIGNER, self.packet_sha)

    def test_a_signer_that_is_not_a_pi_session_is_refused(self):
        for sid in ("553c98c6-0a19-4a71-b12d-16456dfc7067", "garbage", UNKNOWN):
            with self.subTest(sid=sid):
                os.environ["PI_SESSION_ID"] = sid
                self.refused("signer session")

    def test_a_reviewer_verdict_other_than_accept_is_refused(self):
        for final in ("reviewed\nVERDICT: REVISE\nFINDINGS: F1",
                      "reviewed\nVERDICT: ACCEPT",
                      "VERDICT: ACCEPT\nFINDINGS: none\nthanks",
                      "VERDICT: ACCEPT because fine\nFINDINGS: none",
                      "no verdict at all"):
            with self.subTest(final=final):
                self.reviewer_says(final)
                self.refused("reviewer session " + REVIEWER, "VERDICT: ACCEPT")

    def test_accept_only_in_the_prompt_is_no_accept(self):
        self.reviewer_says("reviewed", prompt="plan %s packet %s VERDICT: ACCEPT\nFINDINGS: none ")
        self.refused("VERDICT: ACCEPT")

    def test_trailing_blank_lines_after_the_findings_line_are_allowed(self):
        self.reviewer_says("reviewed\nVERDICT: ACCEPT\nFINDINGS: none\n\n")
        self.assertEqual(self.sign(), 0)

    def test_a_refusal_comes_before_the_key_is_read(self):
        os.remove(self.approval_key)
        os.environ.pop("PI_SESSION_ID")
        self.refused("PI_SESSION_ID")


class PlanApprovalReceiptTest(SignerFixture, unittest.TestCase):
    def test_valid_inputs_sign_a_receipt_that_verifies_under_the_public_key(self):
        self.assertEqual(self.sign(), 0)
        raw = read_bytes(self.out)
        receipt = json.loads(raw)
        verify_signature(receipt, self.public)
        self.assertEqual(raw, json.dumps(receipt, indent=2, sort_keys=True).encode("utf-8"))
        self.assertEqual(set(receipt), RECEIPT_KEYS)
        packet = read_json(os.path.join(self.attempt, RECORDS["packet_file"]))
        self.assertEqual(receipt["record_type"], RECORDS["plan_approval_type"])
        self.assertEqual(receipt["packet_id"], PACKET_ID)
        self.assertEqual(receipt["packet_ref"], "%s/%s/%s" % (ATTEMPTS_REF, ATTEMPT, RECORDS["packet_file"]))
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
        self.assertEqual(receipt["attestation"]["key_id"], sha256(bytes.fromhex(self.public)))
        self.assertRegex(receipt["attestation"]["signature"], "^[0-9a-f]{128}$")

    def test_reviewer_triple_is_projected_from_the_observation(self):
        self.sign()
        reviewer = read_json(self.out)["reviewer"]
        self.assertEqual(set(reviewer), {"actor", "session", "evidence"})
        self.assertEqual(reviewer["session"], REVIEWER)
        # The project's records module admits no colon in a label: the observed user:<name>:<agent> is written
        # with dots.
        self.assertRegex(reviewer["actor"], r"^user\.[a-z_][a-z0-9_-]*\.plan-reviewer$")
        self.assertLessEqual(len(reviewer["actor"]), 64)
        self.assertTrue(reviewer["evidence"].startswith("local pi harness store: session " + REVIEWER))
        self.assertIn("answered by anthropic/claude-sonnet-5-5", reviewer["evidence"])
        self.assertLessEqual(len(reviewer["evidence"]), 200)
        self.assertNotIn("\n", reviewer["evidence"])

    def test_a_delivered_commit_is_carried(self):
        self.sign(delivered_commit="ab" * 20)
        self.assertEqual(read_json(self.out)["delivered_commit"], "ab" * 20)

    def test_packet_ids_reach_the_records_module_from_the_plan_bytes(self):
        self.write_packet(self.packet(packet_id="PLAN-EXAMPLE-001/OTHER9"))
        self.refused("refused by scripts/reconcile_records.py", "packet_id is invalid")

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
                      ["plan %s packet %s" % (self.plan_sha, self.packet_sha)], final=ACCEPTED)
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
        self.refused("refused by scripts/reconcile_records.py", "author_session is invalid")

    def test_plan_failing_the_validator_is_refused(self):
        write(os.path.join(self.plans, PLAN_NAME), PLAN.replace("status: draft", "status: INVALID-PLAN"))
        self.refused("fail the pinned validator", "FAIL plan.md")

    def test_validator_digest_differing_from_its_pin_is_refused(self):
        with open(self.validator, "a", encoding="utf-8") as handle:
            handle.write("\n# one more byte\n")
        self.refused("differs from its %s pin" % EVIDENCE["plan_index"])

    def test_the_pin_is_still_found_with_the_plan_list_table_under_the_pin_table(self):
        with open(self.index, "a", encoding="utf-8") as handle:
            handle.write("\n| file | title | kind | status |\n| --- | --- | --- | --- |\n"
                         "| PLAN-EXAMPLE-001-r1-x.md | The plan | none | draft; 0 of 1 packets with a receipt |\n")
        self.assertEqual(self.sign(), 0)

    def test_index_without_a_pin_is_refused(self):
        write(self.index, "# Example planning index\n\nNo table here.\n")
        self.refused("pins no %s digest" % EVIDENCE["plan_validator"])

    def test_packet_that_does_not_load_is_refused(self):
        self.write_packet(self.packet(extra="x"))
        self.refused("refused by scripts/reconcile_records.py", "keys must be exactly")

    def test_packet_binding_other_plan_bytes_is_refused(self):
        self.write_packet(self.packet(plan_sha256="ab" * 32))
        self.refused("binds plan sha256 " + "ab" * 32)

    def test_plan_named_by_the_packet_must_exist(self):
        other = PLANS_REF + "/PLAN-OTHER-999-r1-x.md"
        self.write_packet(self.packet(plan_ref=other))
        self.refused("plan bytes of " + other, "is unreadable")

    def test_packet_outside_the_attempts_tree_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        elsewhere = write(os.path.join(self.tmp, "elsewhere", "packet.json"),
                          read_bytes(os.path.join(self.attempt, RECORDS["packet_file"])))
        self.refused("must sit in the attempts tree", packet=elsewhere)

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
        self.sign(findings=path)
        self.assertTrue(os.path.exists(self.out), "a resolved finding signs")

    def test_source_checkout_without_the_records_module_is_refused(self):
        os.remove(os.path.join(self.root, "scripts", "reconcile_records.py"))
        self.refused("has no scripts/reconcile_records.py", "FACTORY_SOURCE_WORKTREE")

    def test_the_source_checkout_comes_from_the_flag_then_the_environment_then_the_profile(self):
        empty = os.path.join(self.tmp, "empty-checkout")
        os.makedirs(os.path.join(empty, "scripts"))
        with mock.patch.object(pa, "DEFAULT_SOURCE_WORKTREE", empty):
            self.refused("source checkout " + empty)
            os.environ["FACTORY_SOURCE_WORKTREE"] = self.root
            self.assertEqual(self.sign(), 0)
            os.remove(self.out)
            self.assertEqual(self.sign(source_worktree=self.root), 0)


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
        self.assertEqual(record["record_type"], RECORDS["activation_type"])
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
        self.activation_refused("refusing to write outside the attempts tree",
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
    """The pure projection of an observation into the records module's reviewer triple."""

    def test_actor_drops_colons_and_evidence_is_bounded(self):
        models = ["anthropic/" + "m" * 30] * 6
        identity = pa._reviewer_identity({"actor_id": "user:someone:plan-reviewer"}, REVIEWER, models)
        self.assertEqual(identity["actor"], "user.someone.plan-reviewer")
        self.assertEqual(identity["session"], REVIEWER)
        self.assertLessEqual(len(identity["evidence"]), 200)
        self.assertTrue(identity["evidence"].startswith("local pi harness store: session " + REVIEWER))
        self.assertIn("answered by anthropic/mmmmmmmmmmmmmmmmmmmmmmmmmmmm", identity["evidence"])
        self.assertLess(identity["evidence"].count("anthropic/"), len(models))

    def test_evidence_without_models_names_the_session_only(self):
        identity = pa._reviewer_identity({"actor_id": "user:someone:QA-Engineer"}, REVIEWER, [])
        self.assertEqual(identity["actor"], "user.someone.QA-Engineer")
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

    def test_the_source_checkout_flag_is_the_neutral_one_and_names_the_variable(self):
        help_text = self.help_for("plan-approval")
        self.assertIn("--source-worktree SOURCE_WORKTREE", help_text)
        self.assertIn("FACTORY_SOURCE_WORKTREE", help_text)


if __name__ == "__main__":
    unittest.main()
