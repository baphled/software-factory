"""The signer reads keys/, config.json, trusted-src/ and state/ from the project's home and from nowhere else.

Plan step A3, the home in code. Every project, home, tool copy, session store and key here is temporary, under
one folder removed afterwards; nothing reaches the real ~/.config, ~/.cache, ~/Dropbox, the live checkout or any
real key. The signer runs in a process of its own, from a copy of the tool, with a clean environment in which
`FACTORY_HOME` is never set unless a test names it: the home is found from the working directory's repository, as
`attest.sh` finds it (it cds into the worktree before it calls the signer).

The copy of the tool holds the decoys the old signer would have read: `keys/`, `config.json`, `trusted-src/` and
`state/` beside the script, all valid. With no home the signer must refuse and name the home; with a home it must
sign with the home's keys and read the home's config, so a decoy is never used. A few lines of Python stand in for
`python attest.py`: they point the attempts tree and the Pi store at the temporary folder (both are hard-coded
project facts outside this change) and call `attest.main()` with the arguments given.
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
from scripts.review_signature import verify_signature  # noqa: E402

TOOL = spec.BASE
HOME_MODULES = spec.HOME_MODULES
RUNTIME_FILES = ("signers/attest.py", "signers/plan_approval.py", "signers/session_observation.py",
                 "runner/common.py", "runner/admit.py", "runner/watchdog.py", "pipeline/profile.py",
                 "pipeline/install.sh")
# The old signer read these beside the script; a file that joins BASE to one of them falls back to the tool's folder.
OLD_PATHS = ('BASE, "keys"', 'BASE, "config.json"', 'BASE, "trusted-src"', 'BASE, "state"',
             '"keys", "app.private-key.pem"')
HOME_KEYS = (("review-attestor.pem", 1), ("execution-authority.pem", 33), ("plan-approval.pem", 65))
DECOY_KEYS = (("review-attestor.pem", 101), ("execution-authority.pem", 102), ("plan-approval.pem", 103))
HEAD = "2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a"
BASE_SHA = "9a8b7c6d5e4f30415263748596a7b8c9d0e1f2a3"
SHIM = r"""
import os, sys
import attest, session_observation
attest.META_ATTEMPTS = os.environ["SHIM_ATTEMPTS"]
session_observation.PI_SESSIONS_DIR = os.environ["SHIM_SESSIONS"]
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
    return json.dumps({"repository": "baphled/FlowState", "repository_id": "R", "app_id": 1, "installation_id": 2,
                       "source_sha": BASE_SHA, "review_key": review_public, "execution_key": execution_public})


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
        self.attempts = os.path.join(self.tmp, "dropbox", "FlowState", "Metadata", "attempts", "signer1")
        for path in (self.user_home, self.sessions, self.attempts):
            os.makedirs(path)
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
        """A plain repository with one commit: a project, as far as git is concerned."""
        path = os.path.join(self.tmp, name)
        os.mkdir(path)

        def git(*args):
            return subprocess.run(["git", "-C", path, *args], env=git_env(self.user_home), check=True,
                                  capture_output=True).stdout.decode().strip()
        git("init", "-q", "-b", "main")
        write(os.path.join(path, "README.md"), "# A temporary project\n")
        git("add", "-A")
        git("-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
        return path, git("rev-parse", "HEAD")

    def bare_project(self, name):
        """A bare repository with one linked worktree: FlowState's layout, where the home sits beside the worktrees."""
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
        trusted-src is a worktree of PROJECT (the one the home was made for) at origin/next; a plain copy stands
        in only where the home is refused before the source is looked at."""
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
               "PYTHONPATH": os.path.join(self.tool, "signers"),
               "SHIM_ATTEMPTS": self.attempts, "SHIM_SESSIONS": self.sessions}
        env.update(extra)
        return env

    def signer(self, *args, cwd=None, **extra):
        """`python attest.py ARGS`, run in the project (its worktree) unless a test says otherwise."""
        return subprocess.run([sys.executable, "-B", "-c", SHIM, *args], cwd=cwd or self.project,
                              env=self.env(**extra), capture_output=True, text=True, timeout=120)

    def review_args(self, out=None):
        return ["review", "--metadata-ref", "dropbox:/FlowState/Metadata/attempts/signer1/agent-review.json",
                "--head-sha", HEAD, "--base-sha", BASE_SHA, "--pr-number", "7",
                "--reviewer-session", spec.REVIEWER, "--implementer-session", spec.AUTHOR,
                "--findings", self.findings, "--summary", "No findings", "--oracle-evidence", "nothing was run",
                "--execution-ref", "dropbox:/FlowState/Metadata/attempts/signer1/review-execution.json",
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
        program = ("import os, sys; os.chdir(sys.argv[1]); os.rmdir(sys.argv[1]); "
                  "import attest") + SHIM.replace("import attest, session_observation", "import session_observation")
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
        """FlowState's layout: the home in the bare root, beside the worktrees and inside none of them."""
        self.copy_tool(decoys=True)
        bare, worktree, head = self.bare_project("FlowState.git")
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
        bare, worktree, head = self.bare_project("FlowState.git")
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
        self.assertEqual(review["repository"], "baphled/FlowState")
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
        self.assertEqual(execution["attestation"]["key_id"], key_id(public["execution-authority.pem"]))
        verify_signature(execution, public["execution-authority.pem"])
        # Without the home's config.json the signer fails; the decoy beside the script is not read.
        os.remove(os.path.join(self.home, "config.json"))
        run = self.signer(*self.execution_args(), out=os.path.join(self.attempts, "again.json"))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(os.path.join(self.home, "config.json"), run.stderr)
        self.assertEqual(os.path.exists(os.path.join(self.attempts, "again.json")), False)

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
        self.copy_tool(decoys=False)
        first_public = self.move_runtime_files_in(self.install_home())
        other, other_head = self.new_project("other")
        other_home = self.install_home(other, other_head)
        spec.link_trusted_source(other, other_home, self.user_home)
        other_public = mint_keys(os.path.join(other_home, "keys"), HOME_KEYS)
        write(os.path.join(other_home, "config.json"),
              config(other_public["review-attestor.pem"], other_public["execution-authority.pem"]))
        self.assertEqual(self.signer(*self.review_args()).returncode, 0)  # from the first project: its home
        self.assertEqual(json.loads(read_bytes(self.review_out))["attestation"]["key_id"],
                         key_id(first_public["review-attestor.pem"]))
        run = self.signer(*self.review_args(out=os.path.join(self.attempts, "other.json")), FACTORY_HOME=other_home)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(read_bytes(os.path.join(self.attempts, "other.json")))["attestation"]["key_id"],
                         key_id(other_public["review-attestor.pem"]))


class ImportHomeTest(unittest.TestCase):
    """The home test_attest_plan_approval.py made for importing the signer: a temporary project's, complete."""

    def test_the_import_home_is_a_temporary_projects_home_outside_every_worktree_of_this_repository(self):
        """The real layout in miniature: a bare FlowState.git cloned from a scratch origin, the home in the bare
        root, trusted-src a clean worktree of it at origin/next."""
        project, home = spec.IMPORT_PROJECT, spec.IMPORT_HOME
        env = git_env(os.path.join(os.path.dirname(project), "user-home"))
        trusted = os.path.join(home, "trusted-src")
        self.assertEqual(home, os.path.join(project, ".factory"))
        self.assertEqual(mode(home), 0o700)
        self.assertNotIn(TOOL, home)
        self.assertEqual(read_bytes(os.path.join(home, ".gitignore")), b"*\n")
        with open(os.path.join(home, "source.toml"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), 'ref = "refs/remotes/origin/next"\n')
        self.assertEqual(spec.git(project, "rev-parse", "--is-bare-repository", env=env), "true")
        self.assertEqual(profile.worktrees(project), [os.path.realpath(trusted)])
        self.assertFalse(any(profile.under(home, path) for path in profile.worktrees(project)))
        self.assertEqual(spec.git(trusted, "status", "--porcelain", env=env), "")
        self.assertEqual(spec.git(trusted, "rev-parse", "HEAD", env=env),
                         spec.git(project, "rev-parse", "refs/remotes/origin/next", env=env))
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

    def test_the_modules_the_signer_imports_came_from_the_homes_trusted_src(self):
        home = spec.IMPORT_HOME
        self.assertEqual(review_signature.__file__, os.path.join(home, "trusted-src", "scripts", "review_signature.py"))
        self.assertEqual(attest.common.__file__, os.path.join(TOOL, "runner", "common.py"))
        self.assertEqual(profile.__file__, os.path.join(TOOL, "pipeline", "profile.py"))
        self.assertNotIn(spec.TRUSTED_SRC, sys.path)  # the live copy is read to make the home, never imported

    def test_the_loaders_lookup_from_the_project_finds_the_same_home(self):
        self.assertEqual(profile.home_path(spec.IMPORT_PROJECT), spec.IMPORT_HOME)
        with mock.patch.dict(os.environ, {"FACTORY_HOME": ""}):
            self.assertEqual(profile.home_path(spec.IMPORT_PROJECT), spec.IMPORT_HOME)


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


class HomeChecksTest(unittest.TestCase):
    """The checks the loader leaves to its callers, in this process: a file's owner cannot be changed in a test, so
    the owner check is exercised through os.getuid; the import home is the control that passes every check."""

    def test_the_import_home_passes_every_home_check(self):
        self.assertEqual(attest.common.project_home(), spec.IMPORT_HOME)

    def test_a_home_owned_by_another_user_is_refused(self):
        uid = os.getuid()
        with mock.patch("os.getuid", return_value=uid + 1):
            with self.assertRaises(SystemExit) as raised:
                attest.common.project_home()
        self.assertEqual(str(raised.exception), "home %s is owned by uid %d, not %d: chown it to the account that "
                         "signs" % (spec.IMPORT_HOME, uid, uid + 1))  # SystemExit's text: the newline is print's


class NoFallbackTest(unittest.TestCase):
    def test_no_signer_or_runner_file_joins_the_tool_folder_to_a_runtime_folder(self):
        for folder in ("signers", "runner"):
            for name in sorted(os.listdir(os.path.join(TOOL, folder))):
                if not name.endswith(".py") or name.startswith("test_"):
                    continue
                text = read_bytes(os.path.join(TOOL, folder, name)).decode("utf-8")
                for old in OLD_PATHS:
                    self.assertNotIn(old, text, "%s/%s still names %s" % (folder, name, old))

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
        # A complete home found from the working folder (0700, ignored, untracked, with trusted-src): not enough.
        project = os.path.join(tmp, "project")
        os.mkdir(project)
        env = git_env(user_home)

        def git(*args):
            return subprocess.run(["git", "-C", project, *args], env=env, check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        write(os.path.join(project, "README.md"), "# A temporary project\n")
        git("add", "-A")
        git("-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
        head = git("rev-parse", "HEAD").stdout.decode().strip()
        home = os.path.join(project, ".factory")
        os.mkdir(home, 0o700)
        write(os.path.join(home, ".gitignore"), "*\n")
        write(os.path.join(home, "source.toml"), 'ref = "%s"\n' % head)
        spec.link_trusted_source(project, home, user_home)
        for name, args in (("admit.py", ["1"]), ("watchdog.py", [])):
            script = os.path.join(tool, "runner", name)
            with self.subTest(script=name, FACTORY_HOME="unset"):
                run = subprocess.run([sys.executable, "-B", script, *args], cwd=project, capture_output=True,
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
