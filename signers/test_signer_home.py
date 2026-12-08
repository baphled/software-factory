"""The signer reads keys/, config.json, trusted-src/ and state/ from the project's home and from nowhere else, and
its identity from the profile the project's repository commits.

Plan step A3, the home in code, and the job project-agnostic, the profile in code. Every project, home, tool copy,
session store and key here is temporary, under one folder removed afterwards; nothing reaches the real ~/.config,
~/.cache, a real evidence folder, the live checkout or any real key. The signer runs in a process of its own, from
a copy of the tool, with a clean environment in which `FACTORY_HOME` is never set unless a test names it: the home
is found from the working directory's repository, as `attest.sh` finds it (it cds into the worktree before it calls
the signer), and the profile from that repository's reviewed commit.

Each project is pipeline/test_profile_home.py's (through test_attest_plan_approval.py): a plain checkout with a
copy of the blank profile committed, its evidence root under the test's folder, and the home installed beside it.

The copy of the tool holds the decoys the old signer would have read: `keys/`, `config.json`, `trusted-src/` and
`state/` beside the script, all valid. With no home the signer must refuse and name the home; with a home it must
sign with the home's keys and read the home's config, so a decoy is never used; with a home and no committed
profile it must refuse and name the fix. A few lines of Python stand in for `python attest.py`: they point the
Pi store at the temporary folder and call `attest.main()` with the arguments given.
"""
import hashlib
import importlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402  (the signer fixture; the home's trusted-src is a worktree)

import attest  # noqa: E402
import plan_approval as pa  # noqa: E402
import profile  # noqa: E402  (the loader, on the path through runner/common.py)
from scripts import review_signature  # noqa: E402
from scripts.admission_metadata import AdmissionError  # noqa: E402
from scripts.review_signature import verify_signature  # noqa: E402

TOOL = spec.BASE
SLUG = spec.IMPORT_VALUES["repository"]["slug"]
HOME_MODULES = spec.HOME_MODULES
RUNTIME_FILES = ("signers/attest.py", "signers/plan_approval.py", "signers/session_observation.py",
                 "runner/common.py", "runner/admit.py", "runner/watchdog.py", "pipeline/profile.py",
                 "pipeline/profile.sh", "pipeline/install.sh")
# The old signer read these beside the script; a file that joins BASE to one of them falls back to the tool's folder.
OLD_PATHS = ('BASE, "keys"', 'BASE, "config.json"', 'BASE, "trusted-src"', 'BASE, "state"',
             '"keys", "app.private-key.pem"')
HOME_KEYS = (("review-attestor.pem", 1), ("execution-authority.pem", 33), ("plan-approval.pem", 65))
DECOY_KEYS = (("review-attestor.pem", 101), ("execution-authority.pem", 102), ("plan-approval.pem", 103))
HARNESS = "flow" + "state"  # built in two parts so this file never holds the name it forbids
HEAD = "2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a"
BASE_SHA = "9a8b7c6d5e4f30415263748596a7b8c9d0e1f2a3"
SHIM = r"""
import os, sys
import attest, session_observation
session_observation.DEFAULT_STORES["pi"] = os.environ["SHIM_SESSIONS"]
sys.argv = ["attest.py"] + sys.argv[1:]
sys.exit(attest.main())
"""


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def write(path, raw):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    return path


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def key_id(public_hex):
    """The `key_id` a record carries: the sha256 of the raw public key."""
    return hashlib.sha256(bytes.fromhex(public_hex)).hexdigest()


def config(review_public, execution_public):
    """A config.json of the shape runner/common.py load_config requires; the public keys are the test keys'. The
    retired `source_sha` pin is still in it, as the real one is: it is read by nothing."""
    return json.dumps({"repository": SLUG, "repository_id": "R", "app_id": 1, "installation_id": 2,
                       "source_sha": BASE_SHA, "review_key": review_public, "execution_key": execution_public})


profile_text = spec.profile_text  # the blank profile, its evidence root under the test's folder
git_env = spec.git_env


def mint_keys(folder, keys):
    """Throwaway Ed25519 keys, readable by their owner only, in a folder of mode 0700; their public hex by name."""
    os.makedirs(folder, exist_ok=True)
    os.chmod(folder, 0o700)
    return {name: spec.mint(os.path.join(folder, name), seed) for name, seed in keys}


copy_modules = spec.copy_modules


class SignerHomeTest(unittest.TestCase):
    """A temporary project, a copy of the tool beside it, and the signer run from the project's root."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="signer-home-test."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.user_home = os.path.join(self.tmp, "user-home")
        self.sessions = os.path.join(self.tmp, "sessions")
        os.makedirs(self.user_home)
        os.makedirs(self.sessions)
        self.text = profile_text(self.tmp)
        self.values = spec.fixture.values_of(self.text)
        evidence = self.values["evidence"]
        self.ref_prefix, self.attempts_name = evidence["ref_prefix"], evidence["attempts"]
        self.attempts = os.path.join(evidence["root"], evidence["tree"], evidence["attempts"], "signer1")
        os.makedirs(self.attempts)
        self.project, self.head = self.new_project("project")
        self.home = os.path.join(self.project, ".factory")
        self.tool = os.path.join(self.tmp, "tool")
        spec.write_session(self.sessions, spec.REVIEWER, "Code-Reviewer",
                           ["reviewed head {0} of PR 7: PASS".format(HEAD)])
        spec.write_session(self.sessions, spec.AUTHOR, "Senior-Engineer", ["implemented head " + HEAD])
        self.findings = write(os.path.join(self.tmp, "findings.json"), b"[]\n")
        self.review_out = os.path.join(self.attempts, "agent-review.json")
        self.execution_out = os.path.join(self.attempts, "review-execution.json")

    def new_project(self, name):
        """A plain repository with one commit, the profile in it: a project, as far as git and the loader are
        concerned. Its home is made by the caller (install.sh --project, in these specs)."""
        path = os.path.join(self.tmp, name)
        os.mkdir(path)

        def git(*args):
            return subprocess.run(["git", "-C", path, *args], env=git_env(self.user_home), check=True,
                                  capture_output=True).stdout.decode().strip()
        git("init", "-q", "-b", "main")
        # The tree names the project: two of these repositories built in the same second would otherwise hold the
        # same commit (same tree, message, author and time), and one project's ref would resolve in the other.
        write(os.path.join(path, "README.md"), "# A temporary project\n\n%s\n" % name)
        write(os.path.join(path, "factory.toml"), self.text)
        git("add", "-A")
        git("-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
        return path, git("rev-parse", "HEAD")

    def bare_project(self, name):
        """A bare repository with one linked worktree: a project whose home sits beside its worktrees."""
        seed, head = self.new_project(name + "-seed")
        bare = os.path.join(self.tmp, name)
        worktree = os.path.join(self.tmp, name + "-wt")
        subprocess.run(["git", "clone", "-q", "--bare", seed, bare], env=git_env(self.user_home), check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", bare, "worktree", "add", "-q", worktree, "main"], env=git_env(self.user_home),
                       check=True, capture_output=True)
        return bare, worktree, head

    def git(self, repo, *args):
        subprocess.run(["git", "-C", repo, "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c",
                        "user.email=t@t", *args], env=git_env(self.user_home), check=True, capture_output=True)

    def copy_tool(self, decoys):
        """A copy of the signer's code; with decoys, the runtime files the old signer read beside the script."""
        for name in RUNTIME_FILES:
            target = os.path.join(self.tool, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy(os.path.join(TOOL, name), target)
            if name.endswith(".sh"):
                os.chmod(target, mode(target) | stat.S_IXUSR)
        # A repository of its own, as the live checkout is: install.sh refuses to run from a folder git cannot answer for.
        subprocess.run(["git", "-C", self.tool, "init", "-q"], env=git_env(self.user_home), check=True, capture_output=True)
        self.decoys = {}
        if decoys:
            self.decoys = mint_keys(os.path.join(self.tool, "keys"), DECOY_KEYS)
            write(os.path.join(self.tool, "config.json"),
                  config(self.decoys["review-attestor.pem"], self.decoys["execution-authority.pem"]))
            copy_modules(spec.TRUSTED_SRC, os.path.join(self.tool, "trusted-src"))
            os.makedirs(os.path.join(self.tool, "state"))

    def install_home(self, project=None, ref=None):
        """The home as the owner makes it: install.sh --project from the tool's copy, with nothing else in it."""
        project, ref = project or self.project, ref or self.head
        run = subprocess.run(["bash", os.path.join(self.tool, "pipeline", "install.sh"), "--project", project,
                              "--profile-ref", ref], capture_output=True, text=True,
                             env=git_env(self.user_home), timeout=120)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout + run.stderr)
        self.home_project = project
        return os.path.join(project, ".factory")

    def move_runtime_files_in(self, home, project=None, linked=True):
        """What the move does: trusted-src, keys (0700) and config.json land in the home; the public hex by key.
        trusted-src is a worktree of PROJECT (the one the home was made for) at its origin's integration branch; a
        plain copy stands in only where the home is refused before the source is looked at."""
        if linked:
            spec.link_trusted_source(project or self.home_project, home, self.user_home)
        else:
            copy_modules(spec.TRUSTED_SRC, os.path.join(home, "trusted-src"))
        public = mint_keys(os.path.join(home, "keys"), HOME_KEYS)
        write(os.path.join(home, "config.json"),
              config(public["review-attestor.pem"], public["execution-authority.pem"]))
        return public

    def env(self, **extra):
        """A clean environment for a process: no FACTORY_HOME, a temporary HOME, the copy's signer importable."""
        env = {"PATH": os.defpath + os.pathsep + os.path.dirname(shutil.which("git")),
               "HOME": self.user_home, "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "PYTHONPATH": os.path.join(self.tool, "signers"), "SHIM_SESSIONS": self.sessions}
        env.update(extra)
        return env

    def signer(self, *args, cwd=None, **extra):
        """`python attest.py ARGS`, run in the project (its worktree) unless a test says otherwise."""
        return subprocess.run([sys.executable, "-B", "-c", SHIM, *args], cwd=cwd or self.project,
                              env=self.env(**extra), capture_output=True, text=True, timeout=120)

    def ref(self, name):
        """A record's reference under the attempt: the profile's prefix, its attempts folder, the attempt, the file."""
        return "%s/%s/signer1/%s" % (self.ref_prefix, self.attempts_name, name)

    def review_args(self, out=None):
        return ["review", "--metadata-ref", self.ref("agent-review.json"),
                "--head-sha", HEAD, "--base-sha", BASE_SHA, "--pr-number", "7",
                "--reviewer-session", spec.REVIEWER, "--implementer-session", spec.AUTHOR,
                "--findings", self.findings, "--summary", "No findings", "--oracle-evidence", "nothing was run",
                "--execution-ref", self.ref("review-execution.json"),
                "--out", out or self.review_out]

    def execution_args(self, out=None):
        return ["execution", "--review-file", self.review_out, "--out", out or self.execution_out]

    def assert_refused_naming_the_home(self, run, *fragments):
        """Exit 1, nothing on stdout, the home and the fix on stderr, and no record written."""
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertEqual(run.stdout, "")
        for fragment in (self.home, "install.sh --project " + self.project, *fragments):
            self.assertIn(fragment, run.stderr)
        for path in (self.review_out, self.execution_out):
            self.assertEqual(os.path.exists(path), False, "a refusal writes no record")

    def test_with_no_home_the_signer_refuses_naming_the_home_and_the_fix_though_decoys_sit_beside_it(self):
        self.copy_tool(decoys=True)
        for decoy in ("keys/review-attestor.pem", "config.json", "trusted-src/scripts/review_signature.py", "state"):
            self.assertEqual(os.path.exists(os.path.join(self.tool, decoy)), True, decoy)
        for args in (self.review_args(), self.execution_args(),
                     ["activation", "--out", os.path.join(self.attempts, "activation.json")], ["keygen"]):
            with self.subTest(command=args[0]):
                self.assert_refused_naming_the_home(self.signer(*args))
        self.assertEqual(os.path.exists(self.home), False, "nothing is created")

    def test_outside_every_repository_the_signer_refuses_naming_both_ways_to_name_a_project(self):
        self.copy_tool(decoys=False)
        run = self.signer(*self.review_args(), cwd=self.tmp)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("FACTORY_HOME", run.stderr)
        self.assertIn("install.sh --project", run.stderr)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_working_directory_that_is_gone_is_refused_not_a_traceback(self):
        """os.getcwd() fails once the directory is removed; the signer still names the fix."""
        self.copy_tool(decoys=False)
        gone = os.path.join(self.tmp, "gone")
        os.mkdir(gone)
        program = "import os, sys; os.chdir(sys.argv[1]); os.rmdir(sys.argv[1]); " + SHIM
        run = subprocess.run([sys.executable, "-B", "-c", program, gone, *self.review_args()], cwd=self.tmp,
                             env=self.env(), capture_output=True, text=True, timeout=120)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("no home:", run.stderr)
        self.assertIn("install.sh --project", run.stderr)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_home_that_is_a_file_is_refused(self):
        self.copy_tool(decoys=False)
        write(self.home, "not a folder")
        run = self.signer(*self.review_args())
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "home %s is not a folder\n" % self.home)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_home_without_trusted_src_is_refused_naming_the_home(self):
        """Between install.sh --project and the move's sixth step: the home exists, the source checkout is not in it."""
        self.copy_tool(decoys=True)
        self.assertEqual(self.install_home(), self.home)
        run = self.signer(*self.review_args())
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn(self.home, run.stderr)
        self.assertIn("trusted-src", run.stderr)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_home_whose_project_commits_no_profile_is_refused_naming_the_fix(self):
        """The home is complete and the repository holds no factory.toml at the reviewed commit: the last refusal."""
        self.copy_tool(decoys=False)
        self.git(self.project, "rm", "-q", "factory.toml")  # a later commit of the same branch holds no profile
        self.git(self.project, "commit", "-q", "-m", "no profile")
        head = subprocess.run(["git", "-C", self.project, "rev-parse", "HEAD"], capture_output=True, text=True,
                              env=git_env(self.user_home), check=True).stdout.strip()
        public = self.move_runtime_files_in(self.install_home(ref=head))
        run = self.signer(*self.review_args())
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "profile: project has no factory.toml at %s; add one through the project's own "
                         "review (profile.py template prints a starting file)\n" % head)
        self.assertEqual(os.path.exists(self.review_out), False)
        self.assertTrue(public)  # the keys were in place: the profile, not a key, is what was missing

    def test_a_plain_checkout_whose_branch_tracks_the_home_is_refused(self):
        """A branch that tracks .factory/ could, once checked out, replace the home's files: the loader's check refuses it."""
        self.copy_tool(decoys=True)
        self.move_runtime_files_in(self.install_home())
        self.git(self.project, "add", "-f", ".factory/source.toml")  # ignored by the home's .gitignore, so forced
        self.git(self.project, "commit", "-q", "-m", "track the home")
        run = self.signer(*self.review_args())
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("home %s has tracked files (.factory/source.toml)" % self.home, run.stderr)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_home_of_mode_0755_is_refused(self):
        self.copy_tool(decoys=True)
        self.move_runtime_files_in(self.install_home())
        os.chmod(self.home, 0o755)
        run = self.signer(*self.review_args())
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "home %s has mode 0755: chmod 700 it (the keys are for the owner alone)\n" % self.home)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_keys_folder_of_another_mode_is_refused_naming_it_relative_to_the_home(self):
        self.copy_tool(decoys=False)
        self.move_runtime_files_in(self.install_home())
        os.chmod(os.path.join(self.home, "keys"), 0o755)
        run = self.signer(*self.review_args())
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "home %s: keys folder keys has mode 0755: chmod 700 it (the keys are for the owner "
                         "alone)\n" % self.home)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_the_bare_repository_layout_passes_the_home_checks_and_signs(self):
        """A bare repository: the home in its root, beside the worktrees and inside none of them."""
        self.copy_tool(decoys=True)
        bare, worktree, head = self.bare_project("project.git")
        self.home = self.install_home(bare, head)
        public = self.move_runtime_files_in(self.home)
        self.assertEqual(self.home, os.path.join(bare, ".factory"))
        self.assertEqual(os.path.dirname(self.home), bare)
        run = self.signer(*self.review_args(), cwd=worktree)
        self.assertEqual(run.returncode, 0, run.stderr)
        review = json.loads(read_bytes(self.review_out))
        self.assertEqual(review["attestation"]["key_id"], key_id(public["review-attestor.pem"]))
        verify_signature(review, public["review-attestor.pem"])
        self.assertNotEqual(review["attestation"]["key_id"], key_id(self.decoys["review-attestor.pem"]))
        self.assertEqual(subprocess.run(["git", "-C", worktree, "status", "--porcelain"], env=git_env(self.user_home),
                                        capture_output=True, text=True).stdout, "")

    def test_a_home_inside_a_linked_worktree_is_refused(self):
        self.copy_tool(decoys=False)
        bare, worktree, head = self.bare_project("project.git")
        inside = os.path.join(worktree, ".factory")  # complete, but where `git add -A` runs and agents work
        self.move_runtime_files_in(inside, bare, linked=False)
        run = self.signer(*self.review_args(), cwd=worktree, FACTORY_HOME=inside)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("home %s is inside the worktree %s" % (inside, worktree), run.stderr)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_keygen_makes_the_home_s_keys_folder_0700_when_there_is_none(self):
        self.copy_tool(decoys=False)
        self.install_home()
        spec.link_trusted_source(self.project, self.home, self.user_home)
        run = self.signer("keygen")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(mode(os.path.join(self.home, "keys")), 0o700)
        self.assertEqual(mode(os.path.join(self.home, "keys", "plan-approval.pem")), 0o600)

    def test_refusals_and_keygen_name_paths_relative_to_the_home(self):
        """No absolute key path reaches a transcript: what sits under the home is named as the home names it."""
        self.copy_tool(decoys=False)
        self.install_home()
        spec.link_trusted_source(self.project, self.home, self.user_home)
        run = self.signer("keygen")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "generated keys/plan-approval.pem (mode 0600) and keys/plan-approval.pub.hex\n")
        self.assertNotIn(self.home, run.stdout + run.stderr)
        run = self.signer("keygen")  # the second run names the key the same way
        self.assertEqual(run.stdout, "plan-approval key already exists at keys/plan-approval.pem; unchanged\n")
        os.remove(os.path.join(self.home, "keys", "plan-approval.pem"))
        run = self.signer("activation", "--out", os.path.join(self.attempts, "activation.json"))
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "plan-approval key keys/plan-approval.pem is missing; create it with `attest.py "
                         "keygen`\n")

    def test_with_a_home_the_signer_signs_with_its_keys_and_reads_its_config_never_the_decoys(self):
        self.copy_tool(decoys=True)
        public = self.move_runtime_files_in(self.install_home())
        run = self.signer(*self.review_args())
        self.assertEqual(run.returncode, 0, run.stderr)
        review = json.loads(read_bytes(self.review_out))
        self.assertEqual(review["repository"], SLUG)
        self.assertEqual(review["record_type"], spec.RECORDS["agent_review_type"])
        self.assertEqual(review["attestation"]["key_id"], key_id(public["review-attestor.pem"]))
        self.assertNotEqual(review["attestation"]["key_id"], key_id(self.decoys["review-attestor.pem"]))
        verify_signature(review, public["review-attestor.pem"])
        with self.assertRaises(Exception):
            verify_signature(review, self.decoys["review-attestor.pem"])
        # execution verifies the review with the review_key in config.json: only the home's config holds the
        # home's public key, so a decoy config would refuse the review above.
        run = self.signer(*self.execution_args())
        self.assertEqual(run.returncode, 0, run.stderr)
        execution = json.loads(read_bytes(self.execution_out))
        self.assertEqual(execution["record_type"], spec.RECORDS["review_execution_type"])
        self.assertEqual(execution["attestation"]["key_id"], key_id(public["execution-authority.pem"]))
        verify_signature(execution, public["execution-authority.pem"])
        # Without the home's config.json the signer fails; the decoy beside the script is not read.
        os.remove(os.path.join(self.home, "config.json"))
        run = self.signer(*self.execution_args(), out=os.path.join(self.attempts, "again.json"))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(os.path.join(self.home, "config.json"), run.stderr)
        self.assertEqual(os.path.exists(os.path.join(self.attempts, "again.json")), False)

    def test_the_records_are_written_only_under_the_profiles_attempts_tree(self):
        """The tree records may be written into is the profile's: beside it, the signer refuses and writes nothing."""
        self.copy_tool(decoys=False)
        self.move_runtime_files_in(self.install_home())
        outside = os.path.join(self.tmp, "elsewhere", "agent-review.json")
        run = self.signer(*self.review_args(out=outside))
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "refusing to write outside the attempts tree %s\n" % os.path.dirname(self.attempts))
        self.assertEqual(os.path.exists(outside), False)
        # A path under the tree but not in an attempt directory is still inside the tree: it is the caller's.
        loose = os.path.join(os.path.dirname(self.attempts), "signer2", "agent-review.json")
        self.assertEqual(self.signer(*self.review_args(out=loose)).returncode, 0)

    def test_a_tool_tree_with_no_keys_signs_with_a_test_key_when_given_a_home(self):
        self.copy_tool(decoys=False)
        self.assertEqual(os.path.exists(os.path.join(self.tool, "keys")), False)
        self.assertEqual(os.path.exists(os.path.join(self.tool, "config.json")), False)
        public = self.move_runtime_files_in(self.install_home())
        self.assertEqual(self.signer(*self.review_args()).returncode, 0)
        verify_signature(json.loads(read_bytes(self.review_out)), public["review-attestor.pem"])
        activation = os.path.join(self.attempts, "activation.json")
        self.assertEqual(self.signer("activation", "--out", activation).returncode, 0)
        verify_signature(json.loads(read_bytes(activation)), public["plan-approval.pem"])
        self.assertEqual(json.loads(read_bytes(activation))["record_type"], spec.RECORDS["activation_type"])
        # keygen writes into the home's keys folder and nowhere beside the script.
        os.remove(os.path.join(self.home, "keys", "plan-approval.pem"))
        self.assertEqual(self.signer("keygen").returncode, 0)
        self.assertEqual(os.path.isfile(os.path.join(self.home, "keys", "plan-approval.pem")), True)
        self.assertEqual(os.path.exists(os.path.join(self.tool, "keys")), False)

    def test_factory_home_names_the_home_when_the_signer_is_started_from_no_repository(self):
        """attest.sh cds into the worktree; a signer or service started elsewhere is told its home by the variable,
        and the home must then sit beside its own repository (the loader's rule for a program with no worktree)."""
        self.copy_tool(decoys=False)
        public = self.move_runtime_files_in(self.install_home())
        run = self.signer(*self.review_args(), cwd=self.tmp, FACTORY_HOME=self.home)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(read_bytes(self.review_out))["attestation"]["key_id"],
                         key_id(public["review-attestor.pem"]))
        loose = os.path.join(self.tmp, "loose")  # complete, but beside no repository
        os.mkdir(loose, 0o700)
        write(os.path.join(loose, ".gitignore"), "*\n")
        shutil.copytree(os.path.join(self.home, "trusted-src"), os.path.join(loose, "trusted-src"))
        run = self.signer(*self.review_args(out=os.path.join(self.attempts, "loose.json")), cwd=self.tmp, FACTORY_HOME=loose)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("no home: home %s is not beside a git repository" % loose, run.stderr)
        self.assertEqual(os.path.exists(os.path.join(self.attempts, "loose.json")), False)

    def test_factory_home_in_the_environment_names_the_home_over_the_working_directory(self):
        """The project is the one the signer runs in; its home is where FACTORY_HOME says. A second home of the same
        project, placed elsewhere, is used over the one beside the checkout: its keys sign, and the profile is still
        read from the project's repository. (A home of another repository cannot be used from here: its source.toml
        names a commit this repository does not hold, and the loader refuses it.)"""
        self.copy_tool(decoys=False)
        first_public = self.move_runtime_files_in(self.install_home())
        second = os.path.join(self.tmp, "elsewhere", "home")  # the same project's home, outside every worktree
        os.makedirs(os.path.dirname(second))
        os.mkdir(second, 0o700)
        write(os.path.join(second, ".gitignore"), "*\n")
        write(os.path.join(second, "source.toml"), 'ref = "%s"\n' % self.head)
        spec.add_trusted_worktree(self.project, second, self.user_home)  # the project knows its origin's branch
        second_public = mint_keys(os.path.join(second, "keys"), HOME_KEYS)
        write(os.path.join(second, "config.json"),
              config(second_public["review-attestor.pem"], second_public["execution-authority.pem"]))
        self.assertEqual(self.signer(*self.review_args()).returncode, 0)  # from the project: its default home
        self.assertEqual(json.loads(read_bytes(self.review_out))["attestation"]["key_id"],
                         key_id(first_public["review-attestor.pem"]))
        run = self.signer(*self.review_args(out=os.path.join(self.attempts, "second.json")), FACTORY_HOME=second)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(read_bytes(os.path.join(self.attempts, "second.json")))["attestation"]["key_id"],
                         key_id(second_public["review-attestor.pem"]))

    def test_a_home_of_another_repository_is_refused_from_this_one_naming_the_ref(self):
        """FACTORY_HOME naming a home whose source.toml points at another repository's commit: the loader refuses the
        ref in this repository, and nothing is signed with that home's keys."""
        self.copy_tool(decoys=False)
        _other, other_head = self.new_project("other")
        other_home = os.path.join(self.tmp, "elsewhere", "home")
        os.makedirs(os.path.dirname(other_home))
        os.mkdir(other_home, 0o700)
        write(os.path.join(other_home, ".gitignore"), "*\n")
        write(os.path.join(other_home, "source.toml"), 'ref = "%s"\n' % other_head)
        copy_modules(spec.TRUSTED_SRC, os.path.join(other_home, "trusted-src"))
        run = self.signer(*self.review_args(), FACTORY_HOME=other_home)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("profile: ref %s does not resolve to a commit in %s" % (other_head, self.project), run.stderr)
        self.assertEqual(os.path.exists(self.review_out), False)

    def test_a_factory_home_of_another_project_is_refused_from_this_one_naming_both_and_nothing_is_signed(self):
        """FACTORY_HOME naming the home of a second project, complete with keys of its own, whose source.toml names the
        integration branch (a ref that resolves in this project too, so the ref guard does not hold): the signer
        running in this project refuses, naming the home's repository and the working folder's, before any key is
        read. The same home signs from its own project, and the refusal is not retried as a service's (which would
        sign this project's record with the other home's key)."""
        self.copy_tool(decoys=False)
        self.move_runtime_files_in(self.install_home())
        other, other_head = self.new_project("other")
        other_home = self.install_home(other, other_head)
        other_public = self.move_runtime_files_in(other_home, other)
        write(os.path.join(other_home, "source.toml"), 'ref = "%s"\n' % spec.REF)  # as a real home names it
        run = self.signer(*self.review_args(), FACTORY_HOME=other_home)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "home %s belongs to the repository %s, not to the working folder's (%s): unset "
                         "FACTORY_HOME, or point it at %s\n" % (other_home, other, self.project, self.home))
        self.assertEqual(os.path.exists(self.review_out), False)
        run = self.signer(*self.review_args(), cwd=other, FACTORY_HOME=other_home)  # its own project: the home signs
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(read_bytes(self.review_out))["attestation"]["key_id"],
                         key_id(other_public["review-attestor.pem"]))

    def keys_project(self):
        """A second project whose profile sets paths.keys to a folder outside every worktree; its home, installed, with
        trusted-src and config.json in it; (project, home, keys folder, the keys minted there, the home's own keys)."""
        keys = os.path.join(self.tmp, "elsewhere", "keys")
        self.text = spec.fixture.set_key(self.text, "paths", "keys", keys)
        project, head = self.new_project("keys-project")
        home = self.install_home(project, head)
        spec.link_trusted_source(project, home, self.user_home)
        public = mint_keys(keys, HOME_KEYS)
        write(os.path.join(home, "config.json"),
              config(public["review-attestor.pem"], public["execution-authority.pem"]))
        own = mint_keys(os.path.join(home, "keys"), DECOY_KEYS)  # the home's own keys/: the same file names, other keys
        return project, home, keys, public, own

    def test_the_signer_signs_with_the_keys_of_the_profiles_paths_keys_and_keygen_writes_there(self):
        """paths.keys names a folder outside every worktree: the review, execution and plan-approval keys are read from
        it, never from the home's own keys/; keygen writes into it; a path under it is named as the home's are."""
        self.copy_tool(decoys=False)
        project, home, keys, public, own = self.keys_project()
        run = self.signer(*self.review_args(), cwd=project)
        self.assertEqual(run.returncode, 0, run.stderr)
        review = json.loads(read_bytes(self.review_out))
        self.assertEqual(review["attestation"]["key_id"], key_id(public["review-attestor.pem"]))
        self.assertNotEqual(review["attestation"]["key_id"], key_id(own["review-attestor.pem"]))
        verify_signature(review, public["review-attestor.pem"])
        run = self.signer(*self.execution_args(), cwd=project)
        self.assertEqual(run.returncode, 0, run.stderr)
        execution = json.loads(read_bytes(self.execution_out))
        self.assertEqual(execution["attestation"]["key_id"], key_id(public["execution-authority.pem"]))
        verify_signature(execution, public["execution-authority.pem"])
        os.remove(os.path.join(keys, "plan-approval.pem"))
        run = self.signer("keygen", cwd=project)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "generated keys/plan-approval.pem (mode 0600) and keys/plan-approval.pub.hex\n")
        self.assertEqual(mode(os.path.join(keys, "plan-approval.pem")), 0o600)
        self.assertEqual(sorted(os.listdir(os.path.join(home, "keys"))), sorted(name for name, _ in DECOY_KEYS))
        regenerated = read_bytes(os.path.join(keys, "plan-approval.pub.hex")).decode("ascii")  # the key keygen made
        self.assertNotEqual(regenerated, public["plan-approval.pem"])
        activation = os.path.join(self.attempts, "activation.json")
        self.assertEqual(self.signer("activation", "--out", activation, cwd=project).returncode, 0)
        verify_signature(json.loads(read_bytes(activation)), regenerated)

    def test_the_profiles_keys_folder_of_another_mode_is_refused_before_any_key_is_read(self):
        """The loader's rule for the default keys folder holds for the one the profile names: 0700, or refused."""
        self.copy_tool(decoys=False)
        project, _home, keys, _public, _own = self.keys_project()
        os.chmod(keys, 0o755)
        run = self.signer(*self.review_args(), cwd=project)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr, "profile: keys folder %s has mode 0755: chmod 700 it (the keys are for the owner "
                         "alone)\n" % keys)
        self.assertEqual(os.path.exists(self.review_out), False)


class ImportHomeTest(unittest.TestCase):
    """The home test_attest_plan_approval.py made for importing the signer: a temporary project's, complete."""

    def test_the_import_home_is_a_temporary_projects_home_outside_every_worktree_of_this_repository(self):
        """The real layout in miniature: a plain checkout whose profile is committed, a scratch origin it takes as
        its own, the home installed beside the profile, trusted-src a clean worktree of it at the integration
        branch."""
        project, home = spec.IMPORT_PROJECT.worktree, spec.IMPORT_HOME
        env = git_env(spec.IMPORT_USER_HOME)
        trusted = os.path.join(home, "trusted-src")
        self.assertEqual(home, os.path.join(project, ".factory"))
        self.assertEqual(mode(home), 0o700)
        self.assertNotIn(TOOL, home)
        self.assertEqual(read_bytes(os.path.join(home, ".gitignore")), b"*\n")
        with open(os.path.join(home, "source.toml"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), 'ref = "%s"\n' % spec.REF)
        self.assertEqual(profile.worktrees(project)[-1], os.path.realpath(trusted))  # its one linked worktree
        self.assertEqual([path for path in profile.worktrees(project) if profile.under(home, path)],
                         [os.path.realpath(project)])  # the main worktree alone: the home sits in it, ignored
        self.assertEqual(spec.git(trusted, "status", "--porcelain", env=env), "")
        self.assertEqual(spec.git(trusted, "rev-parse", "HEAD", env=env),
                         spec.git(project, "rev-parse", spec.REF, env=env))
        self.assertEqual(spec.git(project, "status", "--porcelain", env=env), "")
        self.assertEqual(spec.git(project, "ls-files", "--", ".factory", env=env), "")
        self.assertEqual(spec.git(project, "show", "HEAD:factory.toml", env=env), spec.IMPORT_PROJECT.text.strip())
        self.assertEqual(sorted(os.listdir(home)), [".gitignore", "source.toml", "trusted-src"])
        self.assertEqual(sorted(name for name in os.listdir(os.path.join(trusted, "scripts"))
                                 if name != "__pycache__"), sorted(HOME_MODULES))

    def test_every_runtime_path_of_the_imported_signer_is_under_that_home(self):
        home = spec.IMPORT_HOME
        self.assertEqual(os.environ.get("FACTORY_HOME"), home)
        self.assertEqual(attest.common.PROJECT_HOME, home)
        self.assertEqual(attest.common.KEYS_DIR, os.path.join(home, "keys"))
        self.assertEqual(attest.common.PINNED_SRC, os.path.join(home, "trusted-src"))
        self.assertEqual(attest.common.STATE_DIR, os.path.join(home, "state"))
        self.assertEqual(attest.common.CONFIG, os.path.join(home, "config.json"))
        self.assertEqual(attest.REVIEW_KEY, os.path.join(home, "keys", "review-attestor.pem"))
        self.assertEqual(attest.EXECUTION_KEY, os.path.join(home, "keys", "execution-authority.pem"))
        self.assertEqual((pa.KEYS, pa.APPROVAL_KEY, pa.PUBLIC_KEY_HEX),
                         (attest.common.KEYS_DIR, os.path.join(home, "keys", "plan-approval.pem"),
                          os.path.join(home, "keys", "plan-approval.pub.hex")))
        self.assertEqual(attest.common.lease_path(), os.path.join(home, "state", "lease.json"))

    def test_the_identity_paths_are_the_import_home_s_profile(self):
        values, common = spec.IMPORT_VALUES, attest.common
        evidence = values["evidence"]
        tree = os.path.join(evidence["root"], evidence["tree"])
        self.assertEqual(common.PROFILE.values, values)
        self.assertEqual((common.REPOSITORY, attest.REVIEW_TYPE), (values["repository"]["slug"],
                                                                   values["records"]["agent_review_type"]))
        self.assertEqual((common.EVIDENCE_ROOT, common.TREE, common.ATTEMPTS, attest.ATTEMPTS),
                         (evidence["root"], evidence["tree"], os.path.join(tree, evidence["attempts"]),
                          os.path.join(tree, evidence["attempts"])))
        self.assertEqual(pa.PLANS_DIR, os.path.join(tree, evidence["plans"]))
        self.assertTrue(all(path.startswith(evidence["root"] + os.sep)
                            for path in (common.ATTEMPTS, pa.PLANS_DIR, pa.VALIDATOR, pa.PLAN_INDEX)))

    def test_the_modules_the_signer_imports_came_from_the_homes_trusted_src(self):
        home = spec.IMPORT_HOME
        self.assertEqual(review_signature.__file__, os.path.join(home, "trusted-src", "scripts", "review_signature.py"))
        self.assertEqual(attest.common.__file__, os.path.join(TOOL, "runner", "common.py"))
        self.assertEqual(profile.__file__, os.path.join(TOOL, "pipeline", "profile.py"))
        self.assertNotIn(spec.TRUSTED_SRC, sys.path)  # the live copy is read to make the home, never imported

    def test_the_loaders_lookup_from_the_project_finds_the_same_home(self):
        self.assertEqual(profile.home_path(spec.IMPORT_PROJECT.worktree), spec.IMPORT_HOME)
        with mock.patch.dict(os.environ, {"FACTORY_HOME": ""}):
            self.assertEqual(profile.home_path(spec.IMPORT_PROJECT.worktree), spec.IMPORT_HOME)


class KeygenFolderTest(unittest.TestCase):
    """keygen makes the home's keys folder as the loader demands it: mode 0700 whatever the umask, and one that exists
    with another mode is refused, never used."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="signer-keygen-test."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")  # the keys folder's parent, as the home is
        self.keys = os.path.join(self.home, "keys")
        self.key = os.path.join(self.keys, "plan-approval.pem")
        self.public = os.path.join(self.keys, "plan-approval.pub.hex")

    def ready(self):
        os.mkdir(self.home, 0o700)

    def test_keygen_creates_the_keys_folder_at_mode_0700_whatever_the_umask(self):
        self.ready()
        previous = os.umask(0)  # the widest there is: a mode left to the umask would come out 0777
        self.addCleanup(os.umask, previous)
        with spec.quiet() as stdout:
            self.assertEqual(pa.generate_key(self.key, self.public), 0)
        self.assertEqual("mode 0600" in stdout.getvalue(), True)
        self.assertEqual((mode(self.home), mode(self.keys), mode(self.key)), (0o700, 0o700, 0o600))
        self.assertEqual(read_bytes(self.public).decode("ascii"), pa.public_key_hex(self.key))
        with spec.quiet() as stdout:  # the folder it made is accepted, and the key is never replaced
            self.assertEqual(pa.generate_key(self.key, self.public), 0)
        self.assertIn("already exists", stdout.getvalue())

    def test_a_missing_parent_is_refused_not_made_at_the_umask_s_width(self):
        """The keys folder is the home's direct child; a parent that is missing is the home's absence, not keygen's to
        fill with a folder of the umask's mode."""
        with spec.quiet() as stdout, self.assertRaises(FileNotFoundError):
            pa.generate_key(self.key, self.public)
        self.assertEqual((stdout.getvalue(), os.listdir(self.tmp)), ("", []))

    def test_an_existing_keys_folder_of_another_mode_is_refused_and_no_key_is_written(self):
        self.ready()
        os.makedirs(self.keys)
        os.chmod(self.keys, 0o755)
        with spec.quiet() as stdout, self.assertRaises(SystemExit) as raised:
            pa.generate_key(self.key, self.public)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(str(raised.exception), "keys folder %s has mode 0755: chmod 700 it (the keys are for the owner "
                         "alone)" % self.keys)
        self.assertEqual(os.listdir(self.keys), [])


class StateFolderTest(unittest.TestCase):
    """lease_acquired makes the home's state folder as the loader demands of the keys folder: mode 0700 whatever the
    umask, and one that exists with another mode, or is not a folder, is refused, never used, and no lease is
    written."""

    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="signer-state-test."))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.home = os.path.join(tmp, "home")  # as the home is: 0700
        self.state = os.path.join(self.home, "state")
        os.mkdir(self.home, 0o700)
        patched = mock.patch.object(attest.common, "STATE_DIR", self.state)  # the import home's state is left alone
        patched.start()
        self.addCleanup(patched.stop)

    def test_the_lease_makes_the_state_folder_0700_whatever_the_umask(self):
        previous = os.umask(0)  # the widest there is: a mode left to the umask would come out 0777
        self.addCleanup(os.umask, previous)
        attest.common.lease_acquired("7", HEAD)
        self.assertEqual((mode(self.home), mode(self.state), mode(attest.common.lease_path())), (0o700, 0o700, 0o600))
        self.assertEqual(attest.common.lease_valid("7", HEAD), True)

    def test_an_existing_state_folder_of_another_mode_is_refused_and_no_lease_is_written(self):
        os.mkdir(self.state, 0o755)
        os.chmod(self.state, 0o755)
        with self.assertRaises(SystemExit) as raised:
            attest.common.lease_acquired("7", HEAD)
        self.assertEqual(str(raised.exception), "home %s: state folder has mode 0755: chmod 700 it (the home's files "
                         "are for the owner alone)" % attest.common.PROJECT_HOME)
        self.assertEqual(os.listdir(self.state), [])

    def test_a_folder_another_run_made_between_the_check_and_the_mkdir_is_used_when_it_is_0700(self):
        real_mkdir = os.mkdir

        def racing(folder, mode):
            real_mkdir(folder, 0o700)  # the other run's folder, as it makes it
            raise FileExistsError(17, "exists", folder)

        with mock.patch.object(attest.common.os, "mkdir", side_effect=racing):
            attest.common.lease_acquired("7", HEAD)
        self.assertEqual((mode(self.state), attest.common.lease_valid("7", HEAD)), (0o700, True))

    def test_a_state_folder_that_is_not_a_folder_is_refused_and_no_lease_is_written(self):
        write(self.state, "not a folder")
        with self.assertRaises(SystemExit) as raised:
            attest.common.lease_acquired("7", HEAD)
        self.assertEqual(str(raised.exception), "home %s: state folder is not a folder" % attest.common.PROJECT_HOME)
        self.assertEqual(read_bytes(self.state), b"not a folder")


class LocalEvidenceTest(unittest.TestCase):
    """The legacy runner's reader of the evidence tree: a reference must match the profile's grammar and resolve to a
    file inside the profile's tree, read-only, within the admission code's bound."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="local-evidence-test."))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tree = os.path.join(self.tmp, "blank")
        os.makedirs(os.path.join(self.tree, "attempts"))
        self.write(os.path.join(self.tree, "attempts", "a.json"), b'{"x": 1}')
        self.reader = attest.common.LocalEvidence(self.tmp)
        self.assertEqual((self.reader.root, self.reader.tree), (self.tmp, self.tree))

    def write(self, path, raw):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(raw)

    def test_a_reference_under_the_tree_is_read_strictly(self):
        self.assertEqual(self.reader.record("local:/blank/attempts/a.json"), {"x": 1})

    def test_a_reference_of_another_scheme_tree_or_ending_is_refused(self):
        for reference in ("dropbox:/blank/attempts/a.json", "local:/other/attempts/a.json", "local:/blank/a.txt",
                          "local:/blank/attempts/../../etc/passwd.json", "local:/blank/../../etc/x.json", "",
                          "local:blank/attempts/a.json"):
            with self.subTest(reference=reference), self.assertRaises(AdmissionError):
                self.reader.record(reference)

    def test_a_missing_record_is_refused(self):
        with self.assertRaises(AdmissionError) as raised:
            self.reader.record("local:/blank/attempts/none.json")
        self.assertEqual(str(raised.exception), "record missing or unreadable")

    def test_a_record_over_the_bound_is_refused(self):
        self.write(os.path.join(self.tree, "attempts", "big.json"), b'{"x": "' + b"y" * 131072 + b'"}')
        with self.assertRaises(AdmissionError) as raised:
            self.reader.record("local:/blank/attempts/big.json")
        self.assertEqual(str(raised.exception), "record exceeds 128KiB bound")

    def test_a_symlink_out_of_the_tree_is_refused(self):
        os.symlink(os.path.join(self.tmp, "outside.json"), os.path.join(self.tree, "attempts", "link.json"))
        self.write(os.path.join(self.tmp, "outside.json"), b'{"x": 2}')
        try:
            with self.assertRaises(AdmissionError) as raised:
                self.reader.record("local:/blank/attempts/link.json")
            self.assertEqual(str(raised.exception), "reference escapes the tree")
        finally:
            os.remove(os.path.join(self.tree, "attempts", "link.json"))


class HomeChecksTest(unittest.TestCase):
    """The checks the loader leaves to its callers, in this process: a file's owner cannot be changed in a test, so
    the owner check is exercised through os.getuid; the import home is the control that passes every check."""

    def test_the_import_home_passes_every_home_check(self):
        with mock.patch("os.getcwd", return_value=spec.IMPORT_PROJECT.worktree):  # the program runs in the project
            self.assertEqual(attest.common.project_profile()[0], spec.IMPORT_HOME)

    def test_a_home_owned_by_another_user_is_refused(self):
        uid = os.getuid()
        with mock.patch("os.getuid", return_value=uid + 1), mock.patch("os.getcwd",
                                                                      return_value=spec.IMPORT_PROJECT.worktree):
            with self.assertRaises(SystemExit) as raised:
                attest.common.project_profile()
        self.assertEqual(str(raised.exception), "home %s is owned by uid %d, not %d: chown it to the account that "
                         "signs" % (spec.IMPORT_HOME, uid, uid + 1))  # SystemExit's text: the newline is print's


class NoFallbackTest(unittest.TestCase):
    def source_files(self, folder):
        for name in sorted(os.listdir(os.path.join(TOOL, folder))):
            if name.endswith(".py") and not name.startswith("test_"):
                with open(os.path.join(TOOL, folder, name), encoding="utf-8") as handle:
                    yield name, handle.read()

    def test_no_signer_or_runner_file_joins_the_tool_folder_to_a_runtime_folder(self):
        for folder in ("signers", "runner"):
            for name, text in self.source_files(folder):
                for old in OLD_PATHS:
                    self.assertNotIn(old, text, "%s/%s still names %s" % (folder, name, old))

    def test_no_signer_or_runner_file_holds_a_users_home_or_another_project_s_name(self):
        """The identity is the profile's: no file of the signer or the runner holds a home path, an evidence root
        another tool syncs, or a project's name; the one name that stays is a harness's, the session store
        session_observation.py reads (one harness of three, like Pi and OpenCode), and nowhere else."""
        for folder in ("signers", "runner"):
            for name, text in self.source_files(folder):
                with self.subTest(file="%s/%s" % (folder, name)):
                    self.assertNotIn("/home/", text)
                    self.assertNotIn("Dropbox", text)
                    if name != "session_observation.py":
                        self.assertNotIn(HARNESS, text.lower())

    def test_the_session_store_s_file_names_the_harness_only_as_its_store(self):
        """The store's own path and the harness's name are the mentions allowed; each line that has one is a store
        entry, its documentation, or the dispatch that names the store in the evidence."""
        with open(os.path.join(TOOL, "signers", "session_observation.py"), encoding="utf-8") as handle:
            lines = [line for line in handle.read().split("\n") if HARNESS in line.lower()]
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line, r'harness|store|"%s"' % HARNESS, line)

    def test_admit_and_watchdog_take_the_app_key_from_the_home(self):
        sys.path.insert(0, os.path.join(TOOL, "runner"))
        self.addCleanup(sys.path.remove, os.path.join(TOOL, "runner"))
        for name in ("admit", "watchdog"):
            with self.subTest(script=name):
                module = importlib.import_module(name)
                text = read_bytes(os.path.join(TOOL, "runner", name + ".py")).decode("utf-8")
                self.assertIn('os.path.join(common.KEYS_DIR, "app.private-key.pem")', text)
                self.assertNotIn("common.BASE", text)
                self.assertEqual(module.common.KEYS_DIR, os.path.join(spec.IMPORT_HOME, "keys"))

    def test_the_services_publish_under_the_profiles_context_and_wait_on_its_branch(self):
        sys.path.insert(0, os.path.join(TOOL, "runner"))
        self.addCleanup(sys.path.remove, os.path.join(TOOL, "runner"))
        admit, watchdog = importlib.import_module("admit"), importlib.import_module("watchdog")
        context, branch = spec.IMPORT_VALUES["checks"]["admission_context"], spec.IMPORT_VALUES["repository"][
            "integration_branch"]
        self.assertEqual(admit.STATUS_CONTEXT, context)
        self.assertEqual(watchdog.STATUS_CONTEXT, context)
        self.assertEqual(admit.protection_branch(), "/branches/%s/protection" % branch)
        self.assertEqual(watchdog.open_prs_query(), "/pulls?state=open&base=%s" % branch)

    def test_the_branch_reaches_each_api_path_encoded(self):
        """A branch is the profile's; in a path segment or a query value every character that would read as
        structure is encoded, so `release/1.0` or a `#` is one name."""
        sys.path.insert(0, os.path.join(TOOL, "runner"))
        self.addCleanup(sys.path.remove, os.path.join(TOOL, "runner"))
        admit, watchdog = importlib.import_module("admit"), importlib.import_module("watchdog")
        self.assertEqual(admit.protection_branch("release/1.0#x"), "/branches/release%2F1.0%23x/protection")
        self.assertEqual(watchdog.open_prs_query("release/1.0#x"), "/pulls?state=open&base=release%2F1.0%23x")

    def test_the_services_refuse_unless_factory_home_names_the_home_however_complete_the_working_folder_s_home(self):
        """admit.py and watchdog.py hold the App key and import the trusted source: their home is named by
        FACTORY_HOME and is never taken from the working folder, which is wherever the launcher started them."""
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="runner-factory-home-test."))
        self.addCleanup(shutil.rmtree, tmp, True)
        tool, user_home = os.path.join(tmp, "tool"), os.path.join(tmp, "user-home")
        os.makedirs(user_home)
        os.makedirs(os.path.join(tool, "runner"))
        os.makedirs(os.path.join(tool, "pipeline"))
        for name in ("common.py", "admit.py", "watchdog.py"):
            shutil.copy(os.path.join(TOOL, "runner", name), os.path.join(tool, "runner", name))
        shutil.copy(os.path.join(TOOL, "pipeline", "profile.py"), os.path.join(tool, "pipeline", "profile.py"))
        # A complete home found from the working folder (0700, ignored, untracked, the profile committed, with
        # trusted-src a worktree of the project at its origin's branch): not enough.
        project = spec.fixture.Project(lambda text: spec.fixture.set_key(text, "evidence", "root",
                                                                        os.path.join(tmp, "evidence")))
        worktree, home = project.worktree, project.home
        spec.link_trusted_source(worktree, home, user_home)
        env = git_env(user_home)
        for name, args in (("admit.py", ["1"]), ("watchdog.py", [])):
            script = os.path.join(tool, "runner", name)
            with self.subTest(script=name, FACTORY_HOME="unset"):
                run = subprocess.run([sys.executable, "-B", script, *args], cwd=worktree, capture_output=True,
                                     text=True, env=env, timeout=120)
                self.assertEqual((run.returncode, run.stdout), (1, ""))
                self.assertEqual(run.stderr, "%s: FACTORY_HOME is not set; the home of this service is named by that variable "
                                 "and is never taken from the working folder; set FACTORY_HOME to the project's home "
                                 "(install.sh --project DIR makes it)\n" % name)
            with self.subTest(script=name, FACTORY_HOME="set"):
                run = subprocess.run([sys.executable, "-B", script, *args], cwd=tmp, capture_output=True, text=True,
                                     env=dict(env, FACTORY_HOME=home), timeout=120)
                self.assertNotEqual(run.returncode, 0)
                self.assertNotIn("FACTORY_HOME is not set", run.stderr)  # past the check, even from no repository
                self.assertIn(os.path.join(home, "config.json"), run.stderr)  # to the first file the home lacks
        project.remove()

    def test_the_runners_refuse_without_a_home(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="runner-home-test."))
        self.addCleanup(shutil.rmtree, tmp, True)
        tool = os.path.join(tmp, "tool")
        for name in ("common.py", "admit.py", "watchdog.py"):
            os.makedirs(os.path.join(tool, "runner"), exist_ok=True)
            shutil.copy(os.path.join(TOOL, "runner", name), os.path.join(tool, "runner", name))
        os.makedirs(os.path.join(tool, "pipeline"))
        shutil.copy(os.path.join(TOOL, "pipeline", "profile.py"), os.path.join(tool, "pipeline", "profile.py"))
        for name, args in (("admit.py", ["1"]), ("watchdog.py", [])):
            with self.subTest(script=name):
                run = subprocess.run([sys.executable, "-B", os.path.join(tool, "runner", name), *args],
                                     cwd=tmp, capture_output=True, text=True, env=git_env(tmp), timeout=120)
                self.assertEqual((run.returncode, run.stdout), (1, ""))
                self.assertIn("FACTORY_HOME", run.stderr)
                self.assertIn("install.sh --project", run.stderr)


class TrackedTest(unittest.TestCase):
    def test_this_spec_is_tracked_and_not_ignored(self):
        name = os.path.relpath(os.path.abspath(__file__), TOOL)
        git = lambda *args: subprocess.run(["git", "-C", TOOL, *args], capture_output=True)
        self.assertEqual(git("check-ignore", "-q", "--", name).returncode, 1, "ignored by the allowlist")
        self.assertIn(name.encode(), git("ls-files", "--", name).stdout.split(b"\n"), "not yet added")


if __name__ == "__main__":
    unittest.main()
