"""The trusted source is the project's latest origin/next, fetched every time the signer runs (runner/common.py).

`common.update_trusted_source(trusted-src)` is what runs when the signer imports runner/common.py, before anything
is imported from the home: it refuses a worktree that is not one of its own or has changes, fetches `origin next`
into the worktree's repository (its common dir), resolves refs/remotes/origin/next, moves the worktree there,
detached, when it differs, and returns the commit id (`common.SOURCE_COMMIT`), printing nothing. A failed fetch is
a refusal naming the fix, never a fallback to the commit already checked out.

Everything here is scratch: a bare `origin` standing in for GitHub, its bare clone `FlowState.git`, the home in the
bare root and `trusted-src` in the home, a worktree of it. The scratch repositories have no .gitignore, so a
bytecode file the signer's own imports wrote into the worktree would show as a change. The signer runs in a
process of its own from the tool, under a temporary HOME: the attempts tree, the Pi store and the Plans folder it
reads are under that HOME. Nothing reaches a real repository, the real home, a real key or Dropbox.
"""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402  (the scratch repositories, the plan-approval inputs)
import test_signer_home as home_spec  # noqa: E402  (test keys, the signer's review arguments)

import attest  # noqa: E402
import common  # noqa: E402  (runner/common.py: the function under test)
import plan_approval as pa  # noqa: E402
from scripts import review_signature  # noqa: E402
from scripts.review_signature import verify_signature  # noqa: E402

TOOL = spec.BASE
PROGRAM = r"""
import os, sys
sys.path.insert(0, os.environ["SIGNERS"])  # the tool's signers/, as attest.sh's path to attest.py does
import attest, session_observation
attest.META_ATTEMPTS = os.environ["SHIM_ATTEMPTS"]
session_observation.PI_SESSIONS_DIR = os.environ["SHIM_SESSIONS"]
sys.argv = ["attest.py"] + sys.argv[1:]
sys.exit(attest.main())
"""
REAL_GIT = shutil.which("git")
NO_STALE = "nothing is signed against a stale source"
CLEAN = "commit or clean them"


class Scratch:
    """A scratch FlowState under a temporary folder (made when absent): `origin` (bare, the stand-in for GitHub),
    `project` (its bare clone, FlowState.git), `home` in the bare root, `trusted` (`<home>/trusted-src`), a worktree
    of the project detached at origin/next, and `worktree`, where the signer is run from as attest.sh runs it.
    `user_home` holds the hermetic git's config, which is none."""

    def __init__(self, folder):
        self.tmp = os.path.realpath(folder)
        os.makedirs(self.tmp, exist_ok=True)
        self.user_home = os.path.join(self.tmp, "user-home")
        os.mkdir(self.user_home)
        self.origin = spec.scratch_origin(os.path.join(self.tmp, "FlowState-origin.git"), self.user_home)
        self.project = spec.clone_bare(self.origin, os.path.join(self.tmp, "FlowState.git"), self.user_home)
        self.home = os.path.join(self.project, ".factory")
        os.mkdir(self.home, 0o700)
        spec.write(os.path.join(self.home, ".gitignore"), "*\n")
        spec.write(os.path.join(self.home, "source.toml"), 'ref = "refs/remotes/origin/next"\n')
        self.trusted = spec.add_trusted_worktree(self.project, self.home, self.user_home)
        self.worktree = os.path.join(self.tmp, "wt")
        self.git(self.project, "worktree", "add", "-q", self.worktree, "next")

    def git(self, cwd, *args):
        return spec.git(cwd, *args, env=spec.git_env(self.user_home))

    def push(self, files):
        """A new commit on the origin's next, pushed from a clone: the project's copy of the ref stays behind."""
        return spec.push(self.origin, self.user_home, files)

    def head(self):
        return self.git(self.trusted, "rev-parse", "HEAD")

    def ref(self):
        """The project's copy of refs/remotes/origin/next: behind the origin until something fetches."""
        return self.git(self.project, "rev-parse", "refs/remotes/origin/next")

    def entries(self):
        """What git status lists in the trusted source: nothing when it is clean."""
        return self.git(self.trusted, "status", "--porcelain")

    def head_file(self):
        """The worktree's HEAD file: rewritten by every checkout, even one to the commit it already names."""
        return os.path.join(self.git(self.trusted, "rev-parse", "--absolute-git-dir"), "HEAD")

    def keys(self):
        return home_spec.mint_keys(os.path.join(self.home, "keys"), home_spec.HOME_KEYS)

    def signer(self, *args, **environment):
        """The tool's signer in a process of its own, run from the scratch worktree as attest.sh runs it: no
        FACTORY_HOME, a temporary HOME, and no -B and no PYTHONDONTWRITEBYTECODE, because the signer itself must
        not write into the worktree it requires clean. The attempts tree and the Pi store are hard-coded project
        facts outside this change; the program points them at the temporary folder before it calls attest.main()."""
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("GIT_")
               and key not in ("FACTORY_HOME", "FLOWSTATE_SRC", "PYTHONDONTWRITEBYTECODE")}
        env.update(HOME=self.tmp, LC_ALL="C.UTF-8", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                   SIGNERS=os.path.join(TOOL, "signers"),
                   SHIM_ATTEMPTS=os.path.join(self.tmp, "Dropbox", "FlowState", "Metadata", "attempts"),
                   SHIM_SESSIONS=os.path.join(self.tmp, ".pi", "agent", "sessions"))
        env.update(environment)
        return subprocess.run([sys.executable, "-I", "-c", PROGRAM, *args], cwd=self.worktree, env=env,
                              capture_output=True, text=True, timeout=120)

    def review_args(self, name="agent-review.json"):
        """`attest.py review` over two Pi sessions under the temporary HOME; the record's path beside the arguments."""
        attempts = os.path.join(self.tmp, "Dropbox", "FlowState", "Metadata", "attempts", "signer1")
        sessions = os.path.join(self.tmp, ".pi", "agent", "sessions")
        spec.write_session(sessions, spec.REVIEWER, "Code-Reviewer",
                           ["reviewed head %s of PR 7: PASS" % home_spec.HEAD])
        spec.write_session(sessions, spec.AUTHOR, "Senior-Engineer", ["implemented head " + home_spec.HEAD])
        findings = spec.write(os.path.join(self.tmp, "findings.json"), b"[]\n")
        out = os.path.join(attempts, name)
        return ["review", "--metadata-ref", "dropbox:/FlowState/Metadata/attempts/signer1/" + name,
                "--head-sha", home_spec.HEAD, "--base-sha", home_spec.BASE_SHA, "--pr-number", "7",
                "--reviewer-session", spec.REVIEWER, "--implementer-session", spec.AUTHOR,
                "--findings", findings, "--summary", "No findings", "--oracle-evidence", "nothing was run",
                "--execution-ref", "dropbox:/FlowState/Metadata/attempts/signer1/review-execution.json",
                "--out", out], out

    def plan_approval_args(self):
        """`attest.py plan-approval` over the fixture's inputs under the temporary HOME: the Plans folder (the
        stand-in validator, the index, the plan), the attempt's packet, the reviewer's and the author's Pi sessions
        and the home's plan-approval key. The arguments, the receipt's path and the key's public hex."""
        plans = os.path.join(self.tmp, "Dropbox", "FlowState", "Knowledge", "Plans")
        attempt = os.path.join(self.tmp, "Dropbox", "FlowState", "Metadata", "attempts", spec.ATTEMPT)
        sessions = os.path.join(self.tmp, ".pi", "agent", "sessions")
        for directory in (plans, attempt, sessions):
            os.makedirs(directory, exist_ok=True)
        validator = spec.write(os.path.join(plans, "validate_plan.py"), spec.FAKE_VALIDATOR)
        spec.write(os.path.join(plans, "PLAN-INDEX.md"), (
            "# FlowState planning index\n\n| File | SHA-256 |\n|---|---|\n"
            "| `validate_plan.py` | `%s` |\n") % spec.sha256(spec.read_bytes(validator)))
        spec.write(os.path.join(plans, spec.PLAN_NAME), spec.PLAN)
        packet = spec.write(os.path.join(attempt, "packet.json"), json.dumps(spec.work_packet(), indent=2))
        plan_sha, packet_sha = spec.sha256(spec.PLAN.encode("utf-8")), spec.sha256(spec.read_bytes(packet))
        spec.write_session(sessions, spec.REVIEWER, "plan-reviewer", ["plan %s and packet %s" % (plan_sha, packet_sha)])
        spec.write_session(sessions, spec.AUTHOR, "Senior-Engineer", ["wrote the packet"])
        public = home_spec.mint_keys(os.path.join(self.home, "keys"), (("plan-approval.pem", 1),))
        findings = spec.write(os.path.join(self.tmp, "findings.json"),
                              json.dumps([{"id": "F1", "severity": "P3", "status": "resolved"}]))
        args = ["plan-approval", "--packet", packet, "--reviewer-session", spec.REVIEWER, "--verdict", "ACCEPT",
                "--findings", findings]
        return args, os.path.join(attempt, "plan-approval.json"), public["plan-approval.pem"]


def update(scratch, trusted=None, **environment):
    """One run of the function on a scratch, under a hermetic git (no global or system config)."""
    env = dict(spec.git_env(scratch.user_home), **environment)
    with mock.patch.dict(os.environ, env):
        return common.update_trusted_source(trusted or scratch.trusted)


def refused(test, scratch, *fragments, **environment):
    """Run the function, expect a refusal naming every fragment, and prove nothing reaches stdout."""
    with test.assertRaises(SystemExit) as raised, spec.quiet() as stdout:
        update(scratch, **environment)
    for fragment in fragments:
        test.assertIn(fragment, str(raised.exception))
    test.assertEqual(stdout.getvalue(), "")
    return str(raised.exception)


def stub_git(scratch, when, then):
    """A `git` first on PATH: when the shell condition WHEN holds (over the arguments: the runner calls
    `git --no-optional-locks -C DIR VERB ...`, so the verb is $4) it runs THEN first; every call then goes on to
    the real git. The folder to put first on PATH."""
    folder = os.path.join(scratch.tmp, "bin")
    os.mkdir(folder)
    stub = spec.write(os.path.join(folder, "git"),
                      '#!/bin/sh\nif %s; then\n%s\nfi\nexec %s "$@"\n' % (when, then, REAL_GIT))
    os.chmod(stub, 0o755)
    return {"PATH": folder + os.pathsep + os.environ["PATH"]}


class UpdateTrustedSourceTest(unittest.TestCase):
    """runner/common.py update_trusted_source on scratch repositories: one call, one fetch, one move."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="signer-trusted-source-test."))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def scratch(self, name):
        folder = os.path.join(self.tmp, name)
        os.mkdir(folder)
        return Scratch(folder)

    def test_a_commit_pushed_to_the_origin_s_next_is_the_trusted_source_after_one_call(self):
        scratch = self.scratch("pushed")
        old = scratch.head()
        new = scratch.push({"scripts/added.py": "ADDED = 1\n"})
        self.assertEqual(scratch.ref(), old)  # pushed to the origin: the project's copy of the ref is behind
        with spec.quiet() as stdout, contextlib.redirect_stderr(io.StringIO()) as stderr:
            commit = update(scratch)
        self.assertEqual((stdout.getvalue(), stderr.getvalue()), ("", ""))
        self.assertEqual(commit, new)
        self.assertEqual((scratch.head(), scratch.ref()), (new, new))
        self.assertEqual(spec.read_bytes(os.path.join(scratch.trusted, "scripts", "added.py")), b"ADDED = 1\n")
        self.assertEqual(scratch.entries(), "")
        # A bare clone has no fetch refspec; the remote-tracking ref is updated all the same.
        scratch.git(scratch.project, "config", "--unset", "remote.origin.fetch")
        newer = scratch.push({"scripts/added.py": "ADDED = 2\n"})
        self.assertEqual(update(scratch), newer)
        self.assertEqual((scratch.head(), scratch.ref()), (newer, newer))
        self.assertEqual(spec.read_bytes(os.path.join(scratch.trusted, "scripts", "added.py")), b"ADDED = 2\n")

    def test_a_failed_fetch_refuses_naming_the_fix_and_moves_nothing(self):
        scratch = self.scratch("unfetched")
        old = scratch.head()
        scratch.push({"scripts/added.py": "ADDED = 1\n"})  # on the origin, never fetched
        gone = os.path.join(scratch.tmp, "gone.git")
        scratch.git(scratch.project, "remote", "set-url", "origin", gone)
        message = refused(self, scratch, "fetch of refs/remotes/origin/next in %s failed" % scratch.project,
                          NO_STALE, "git -C %s fetch origin next" % scratch.project, "run the signer again")
        self.assertIn(gone, message)  # git's own line names the remote it could not reach
        self.assertEqual((scratch.head(), scratch.ref()), (old, old))
        scratch.git(scratch.project, "remote", "set-url", "origin", scratch.origin)
        scratch.git(scratch.origin, "update-ref", "-d", "refs/heads/next")  # the branch is gone upstream
        refused(self, scratch, "fetch of refs/remotes/origin/next in %s failed" % scratch.project,
                "couldn't find remote ref refs/heads/next", NO_STALE)
        self.assertEqual((scratch.head(), scratch.ref()), (old, old))
        # A lock file a killed fetch left behind: git names it, and nothing moves.
        scratch.git(scratch.origin, "update-ref", "refs/heads/next", old)
        scratch.push({"scripts/added.py": "ADDED = 1\n"})
        lock = os.path.join(scratch.project, "refs", "remotes", "origin", "next.lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        spec.write(lock, "")
        refused(self, scratch, "cannot lock ref 'refs/remotes/origin/next'", "refs/remotes/origin/next.lock",
                "a left-over lock file", NO_STALE)
        self.assertEqual((scratch.head(), scratch.ref()), (old, old))

    def test_many_changes_are_counted_not_listed_whole(self):
        scratch = self.scratch("many")
        for number in range(7):
            spec.write(os.path.join(scratch.trusted, "notes-%d.txt" % number), "by hand\n")
        message = refused(self, scratch, "?? notes-0.txt, ?? notes-1.txt, ?? notes-2.txt, ?? notes-3.txt, "
                          "?? notes-4.txt and 2 more", CLEAN)
        self.assertNotIn("notes-5", message)

    def test_a_fetch_that_does_not_finish_in_time_refuses_and_moves_nothing(self):
        scratch = self.scratch("hanging")
        old = scratch.head()
        scratch.push({"scripts/added.py": "ADDED = 1\n"})
        path = stub_git(scratch, '[ "$4" = fetch ]', "exec sleep 30")
        with mock.patch.object(common, "FETCH_TIMEOUT", 1):
            message = refused(self, scratch, "did not finish in 1 s", NO_STALE, "check the network", **path)
        self.assertIn(scratch.project, message)
        self.assertEqual((scratch.head(), scratch.ref()), (old, old))

    def test_a_worktree_with_changes_refuses_before_anything_is_fetched(self):
        def modified(scratch):
            spec.write(os.path.join(scratch.trusted, "scripts", "review_signature.py"), "# changed\n")

        def untracked(scratch):
            spec.write(os.path.join(scratch.trusted, "notes.txt"), "by hand\n")

        def deleted(scratch):
            os.remove(os.path.join(scratch.trusted, "README.md"))

        for name, change, entry in (("modified", modified, "M scripts/review_signature.py"),
                                    ("untracked", untracked, "?? notes.txt"),
                                    ("deleted", deleted, "D README.md")):
            with self.subTest(change=name):
                scratch = self.scratch(name)
                old = scratch.head()
                scratch.push({"scripts/added.py": "ADDED = 1\n"})
                change(scratch)
                refused(self, scratch, "trusted-src %s has changes" % scratch.trusted, entry, CLEAN)
                self.assertEqual((scratch.head(), scratch.ref()), (old, old))  # neither moved nor fetched

    def test_a_worktree_already_at_origin_next_is_left_alone(self):
        scratch = self.scratch("current")
        before = os.stat(scratch.head_file()).st_mtime_ns
        module = os.path.join(scratch.trusted, "scripts", "review_signature.py")
        stamp = os.stat(module).st_mtime_ns
        with spec.quiet() as stdout:
            self.assertEqual(update(scratch), scratch.ref())
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(os.stat(scratch.head_file()).st_mtime_ns, before)  # no checkout ran
        self.assertEqual(os.stat(module).st_mtime_ns, stamp)
        self.assertEqual(scratch.head(), scratch.ref())

    def test_a_change_that_appears_while_the_fetch_runs_is_refused(self):
        scratch = self.scratch("raced")
        new = scratch.push({"scripts/added.py": "ADDED = 1\n"})
        stray = shlex.quote(os.path.join(scratch.trusted, "stray.txt"))
        path = stub_git(scratch, '[ "$4" = fetch ]', "echo stray > %s" % stray)
        refused(self, scratch, "trusted-src %s has changes" % scratch.trusted, "?? stray.txt", CLEAN, **path)
        # The move is done by then; the refusal stands and nothing is imported from the worktree.
        self.assertEqual(scratch.head(), new)

    def test_a_folder_that_is_not_a_worktree_of_its_own_is_refused(self):
        scratch = self.scratch("not-a-worktree")
        copy = os.path.join(scratch.tmp, "copy")  # the old pin's shape: a plain copy of the modules
        spec.copy_modules(spec.TRUSTED_SRC, copy)
        refused(self, scratch, "trusted-src %s is not a git worktree" % copy, "not a git repository",
                "make it a worktree of the project's repository", trusted=copy)
        inside = os.path.join(scratch.worktree, ".factory", "trusted-src")
        spec.copy_modules(spec.TRUSTED_SRC, inside)
        refused(self, scratch, "trusted-src %s is a folder inside the worktree %s" % (inside, scratch.worktree),
                "not a worktree of its own", trusted=inside)

    def test_a_ref_that_does_not_resolve_after_the_fetch_is_refused(self):
        scratch = self.scratch("unresolved")
        old = scratch.head()
        scratch.push({"scripts/added.py": "ADDED = 1\n"})
        path = stub_git(scratch, '[ "$4" = rev-parse ] && [ "$5" = --verify ]', "exit 128")  # updated nothing
        refused(self, scratch, "refs/remotes/origin/next does not resolve to a commit in %s after the fetch"
                % scratch.project, "fetch it by hand", **path)
        self.assertEqual(scratch.head(), old)

    def test_a_move_that_fails_is_refused_naming_the_command_to_run_by_hand(self):
        scratch = self.scratch("locked")
        old = scratch.head()
        new = scratch.push({"scripts/added.py": "ADDED = 1\n"})
        spec.write(os.path.join(scratch.git(scratch.trusted, "rev-parse", "--absolute-git-dir"), "index.lock"), "")
        refused(self, scratch, "trusted-src %s was not moved to %s" % (scratch.trusted, new),
                "git -C %s checkout --detach %s" % (scratch.trusted, new), "move it by hand")
        self.assertEqual(scratch.head(), old)


class SignerSourceTest(unittest.TestCase):
    """The tool's signer in a process of its own on a scratch project: what it imports is the home's trusted-src
    after the fetch, or it refuses and writes nothing."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="signer-trusted-source-signer-test."))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def scratch(self):
        return Scratch(os.path.join(self.tmp, "scratch"))

    def test_the_signer_moves_the_home_s_trusted_src_to_origin_next_before_it_imports_from_it(self):
        scratch = self.scratch()
        public = scratch.keys()
        first = scratch.git(scratch.project, "rev-parse", "refs/remotes/origin/next^")  # before the modules
        scratch.git(scratch.trusted, "checkout", "-q", "--detach", first)
        self.assertFalse(os.path.exists(os.path.join(scratch.trusted, "scripts")))
        args, out = scratch.review_args()
        run = scratch.signer(*args)
        self.assertEqual(run.returncode, 0, run.stderr)
        raw = spec.read_bytes(out)
        self.assertEqual((run.stdout, run.stderr), ("wrote %s (%d bytes)\n" % (out, len(raw)), ""))
        verify_signature(json.loads(raw), public["review-attestor.pem"])
        self.assertEqual(scratch.head(), scratch.ref())
        self.assertEqual(scratch.entries(), "")  # the signer's own imports wrote no bytecode into the worktree
        self.assertFalse(os.path.exists(os.path.join(scratch.trusted, "scripts", "__pycache__")))

    def test_plan_approval_without_flowstate_src_signs_with_the_source_fetched_from_origin_next(self):
        scratch = self.scratch()
        args, out, public = scratch.plan_approval_args()
        old = scratch.head()
        run = scratch.signer(*args)  # the home's trusted-src is origin/next, which holds no records module yet
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("FlowState worktree %s has no scripts/reconcile_records.py" % scratch.trusted, run.stderr)
        self.assertEqual(scratch.entries(), "")
        self.assertFalse(os.path.exists(out))
        new = scratch.push({"scripts/reconcile_config.py": spec.FAKE_CONFIG,
                            "scripts/reconcile_records.py": spec.FAKE_RECORDS})
        self.assertEqual(scratch.ref(), old)  # nobody fetched: the signer's own run does
        run = scratch.signer(*args)
        self.assertEqual(run.returncode, 0, run.stderr)
        raw = spec.read_bytes(out)
        self.assertEqual(run.stdout, "wrote %s (%d bytes)\n" % (out, len(raw)))
        receipt = json.loads(raw)
        verify_signature(receipt, public)
        self.assertEqual((receipt["record_type"], receipt["packet_id"], receipt["verdict"]),
                         ("flowstate-plan-approval-v1", spec.PACKET_ID, "ACCEPT"))
        self.assertEqual((scratch.head(), scratch.ref()), (new, new))
        self.assertEqual(scratch.entries(), "")

    def test_the_flag_and_the_variable_still_name_another_source(self):
        scratch = self.scratch()
        args, out, public = scratch.plan_approval_args()
        stand_in = os.path.join(scratch.tmp, "stand-in")  # a folder, not a worktree: what the flag always took
        spec.copy_modules(spec.TRUSTED_SRC, stand_in)
        spec.write(os.path.join(stand_in, "scripts", "reconcile_config.py"), spec.FAKE_CONFIG)
        spec.write(os.path.join(stand_in, "scripts", "reconcile_records.py"), spec.FAKE_RECORDS)
        old = scratch.head()
        run = scratch.signer(*args, "--flowstate-src", stand_in)
        self.assertEqual(run.returncode, 0, run.stderr)
        verify_signature(json.loads(spec.read_bytes(out)), public)
        os.remove(out)
        run = scratch.signer(*args, FLOWSTATE_SRC=stand_in)
        self.assertEqual(run.returncode, 0, run.stderr)
        verify_signature(json.loads(spec.read_bytes(out)), public)
        self.assertEqual(scratch.head(), old)  # the home's source, fetched and found current, gained no module
        self.assertFalse(os.path.exists(os.path.join(scratch.trusted, "scripts", "reconcile_records.py")))

    def test_a_failed_fetch_stops_the_signer_naming_the_fix_and_nothing_is_signed(self):
        scratch = self.scratch()
        scratch.keys()
        scratch.git(scratch.project, "remote", "set-url", "origin", os.path.join(scratch.tmp, "gone.git"))
        old = scratch.head()
        args, out = scratch.review_args()
        run = scratch.signer(*args)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertEqual(run.stderr.count("\n"), 1)
        self.assertIn("fetch of refs/remotes/origin/next in %s failed" % scratch.project, run.stderr)
        self.assertIn(NO_STALE, run.stderr)
        self.assertEqual(scratch.head(), old)
        self.assertFalse(os.path.exists(out))

    def test_a_dirty_trusted_src_stops_the_signer_and_nothing_is_signed(self):
        scratch = self.scratch()
        scratch.keys()
        spec.write(os.path.join(scratch.trusted, "notes.txt"), "by hand\n")
        old = scratch.head()
        args, out = scratch.review_args()
        run = scratch.signer(*args)
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("trusted-src %s has changes (?? notes.txt)" % scratch.trusted, run.stderr)
        self.assertEqual(scratch.head(), old)
        self.assertTrue(os.path.exists(os.path.join(scratch.trusted, "notes.txt")))  # left to its owner
        self.assertFalse(os.path.exists(out))


class DefaultSourceTest(unittest.TestCase):
    """The imported signer: where its default source is, what names the commit, and what is left of the pin."""

    def test_plan_approval_s_default_source_is_the_home_s_trusted_src(self):
        self.assertEqual(pa.FLOWSTATE_SRC, os.path.join(attest.common.PROJECT_HOME, "trusted-src"))
        self.assertEqual(pa.FLOWSTATE_SRC, attest.common.PINNED_SRC)
        self.assertFalse(pa.FLOWSTATE_SRC.startswith(TOOL), "a worktree named by hand, as the old default was")

    def test_source_commit_names_the_commit_the_trusted_source_was_moved_to(self):
        project, home = spec.IMPORT_PROJECT, spec.IMPORT_HOME
        git = lambda cwd, *args: spec.git(cwd, *args, env=spec.git_env(os.path.join(os.path.dirname(project),
                                                                              "user-home")))
        self.assertEqual(attest.common.SOURCE_COMMIT, git(project, "rev-parse", "refs/remotes/origin/next"))
        self.assertEqual(attest.common.SOURCE_COMMIT, git(os.path.join(home, "trusted-src"), "rev-parse", "HEAD"))
        self.assertEqual(review_signature.__file__, os.path.join(home, "trusted-src", "scripts", "review_signature.py"))

    def test_the_retired_pin_is_read_by_nothing(self):
        for name in ("pinned_source", "REPO_ROOT"):
            self.assertFalse(hasattr(common, name), name)
        for folder in ("signers", "runner"):
            for name in sorted(os.listdir(os.path.join(TOOL, folder))):
                if not name.endswith(".py") or name.startswith("test_"):
                    continue
                text = spec.read_bytes(os.path.join(TOOL, folder, name)).decode("utf-8")
                for retired in ("source_sha", "pinned_source", "Projects/FlowState.git"):
                    self.assertNotIn(retired, text, "%s/%s still names %s" % (folder, name, retired))

    def test_the_services_take_the_scripts_folder_of_the_fetched_source(self):
        self.assertEqual(common.source_scripts({"repository": common.REPOSITORY}),
                         os.path.join(common.PINNED_SRC, "scripts"))
        with self.assertRaises(ValueError) as raised:
            common.source_scripts({"repository": "other/project"})
        self.assertEqual(str(raised.exception), "unexpected trusted repository")

    def test_load_config_needs_no_pin_and_keeps_one_it_finds(self):
        tmp = tempfile.mkdtemp(prefix="signer-config-test.")
        self.addCleanup(shutil.rmtree, tmp, True)
        with_pin = json.loads(home_spec.config("a" * 64, "b" * 64))
        without = {key: value for key, value in with_pin.items() if key != "source_sha"}
        for config in (without, with_pin):
            with self.subTest(source_sha="source_sha" in config):
                path = spec.write(os.path.join(tmp, "config.json"), json.dumps(config))
                with mock.patch.object(common, "CONFIG", path):
                    loaded = common.load_config()
                self.assertEqual((loaded["review_key"], loaded["execution_key"]), ("a" * 64, "b" * 64))
                self.assertEqual(loaded.get("source_sha"), config.get("source_sha"))


class TrackedTest(unittest.TestCase):
    def test_this_spec_is_tracked_and_not_ignored(self):
        name = os.path.relpath(os.path.abspath(__file__), TOOL)
        git = lambda *args: subprocess.run(["git", "-C", TOOL, *args], capture_output=True)
        self.assertEqual(git("check-ignore", "-q", "--", name).returncode, 1, "ignored by the allowlist")
        self.assertIn(name.encode(), git("ls-files", "--", name).stdout.split(b"\n"), "not yet added")


if __name__ == "__main__":
    unittest.main()
