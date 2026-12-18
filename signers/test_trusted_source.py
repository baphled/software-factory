"""The trusted source is the tip of the project's integration branch, fetched every time the signer runs (runner/common.py).

`common.update_trusted_source(trusted-src)` is what runs when the signer imports runner/common.py, before anything
is imported from the home: it refuses a worktree that is not one of its own or has changes, fetches the profile's
integration branch into the worktree's repository (its common dir), resolves its remote-tracking ref, moves the
worktree there, detached, when it differs, and returns the commit id (`common.SOURCE_COMMIT`), printing nothing. A
failed fetch is a refusal naming the fix, never a fallback to the commit already checked out.

Everything here is scratch: a bare `origin` standing in for GitHub, its bare clone (the project), the home in the
bare root and `trusted-src` in the home, a worktree of it. The origin's branch holds the blank profile beside the
pure modules, so the signer reads a project's identity from the reviewed commit of a scratch project as it does for
a real one; the scratch repositories have no .gitignore, so a bytecode file the signer's own imports wrote into the
worktree would show as a change. The signer runs in a process of its own from the tool, under a temporary HOME: the
attempts tree is the profile's, under that HOME, and so is the Pi store. Nothing reaches a real repository, the
real home, a real key or a real evidence folder.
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
from runner.admission.review import signature as review_signature  # noqa: E402  (the factory's own)
verify_signature = spec.verify_signature

TOOL = spec.BASE
PROGRAM = r"""
import os, sys
sys.path.insert(0, os.environ["SIGNERS"])  # the tool's signers/, as attest.sh's path to attest.py does
import attest
sys.argv = ["attest.py"] + sys.argv[1:]
sys.exit(attest.main())
"""
REAL_GIT = shutil.which("git")
NO_STALE = "nothing is signed against a stale source"
CLEAN = "commit or clean them"
# The repository the retired pin named, built in two parts as test_signer_home.py builds the harness's name, so
# this file never holds a project's name either.
OLD_REPO = "Projects/Flow" + "State.git"


class Scratch:
    """A scratch project under a temporary folder (made when absent): `origin` (bare, the stand-in for GitHub),
    `project` (its bare clone), `home` in the bare root, `trusted` (`<home>/trusted-src`), a worktree of the
    project detached at the integration branch, and `worktree`, where the signer is run from as attest.sh runs it.
    The origin's branch holds the blank profile, its evidence root under the temporary folder, beside the pure
    modules the signer imports. `user_home` holds the hermetic git's config, which is none."""

    def __init__(self, folder):
        self.tmp = os.path.realpath(folder)
        os.makedirs(self.tmp, exist_ok=True)
        self.user_home = os.path.join(self.tmp, "user-home")
        os.mkdir(self.user_home)
        self.text = spec.profile_text(self.tmp)
        self.values = spec.fixture.values_of(self.text)
        self.origin = spec.scratch_origin(os.path.join(self.tmp, "origin.git"), self.user_home, self.text)
        self.project = spec.clone_bare(self.origin, os.path.join(self.tmp, "project.git"), self.user_home)
        self.home = os.path.join(self.project, ".factory")
        os.mkdir(self.home, 0o700)
        spec.write(os.path.join(self.home, ".gitignore"), "*\n")
        # The profile is read from the commit the origin was made at: nothing is fetched for it, so the one fetch
        # under test is update_trusted_source's, and a failed one is its refusal that reaches the signer.
        spec.write(os.path.join(self.home, "source.toml"), 'ref = "%s"\n' % self.ref())
        self.trusted = spec.add_trusted_worktree(self.project, self.home, self.user_home)
        self.worktree = os.path.join(self.tmp, "wt")
        self.git(self.project, "worktree", "add", "-q", self.worktree, spec.BRANCH)

    def git(self, cwd, *args):
        return spec.git(cwd, *args, env=spec.git_env(self.user_home))

    def push(self, files):
        """A new commit on the origin's integration branch, pushed from a clone: the project's copy of the ref stays
        behind."""
        return spec.push(self.origin, self.user_home, files)

    def head(self):
        return self.git(self.trusted, "rev-parse", "HEAD")

    def ref(self):
        """The project's copy of the remote-tracking ref: behind the origin until something fetches."""
        return self.git(self.project, "rev-parse", spec.REF)

    def entries(self):
        """What git status lists in the trusted source: nothing when it is clean."""
        return self.git(self.trusted, "status", "--porcelain")

    def head_file(self):
        """The worktree's HEAD file: rewritten by every checkout, even one to the commit it already names."""
        return os.path.join(self.git(self.trusted, "rev-parse", "--absolute-git-dir"), "HEAD")

    def keys(self):
        return home_spec.mint_keys(os.path.join(self.home, "keys"), home_spec.HOME_KEYS)

    def path(self, under_tree):
        """A folder of the profile's tree: the evidence root, the tree, then the relative path."""
        evidence = self.values["evidence"]
        return os.path.join(evidence["root"], evidence["tree"], under_tree)

    def reference(self, under_tree):
        """A record's reference: the profile's prefix, then a path under the tree."""
        return "%s/%s" % (self.values["evidence"]["ref_prefix"], under_tree)

    def signer(self, *args, **environment):
        """The tool's signer in a process of its own, run from the scratch worktree as attest.sh runs it: no
        FACTORY_HOME, a temporary HOME (the Pi store the signer reads is under it, and the attempts tree is the
        profile's, under it too), and no -B and no PYTHONDONTWRITEBYTECODE, because the signer itself must not
        write into the worktree it requires clean."""
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("GIT_")
               and key not in ("FACTORY_HOME", "FACTORY_SOURCE_WORKTREE", "PYTHONDONTWRITEBYTECODE")}
        env.update(HOME=self.tmp, LC_ALL="C.UTF-8", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                   SIGNERS=os.path.join(TOOL, "signers"))
        if getattr(self, "signer_session", None):
            env.update(PI_SESSION_ID=self.signer_session)
        env.update(environment)
        return subprocess.run([sys.executable, "-I", "-c", PROGRAM, *args], cwd=self.worktree, env=env,
                              capture_output=True, text=True, timeout=120)

    def review_args(self, name="agent-review.json"):
        """`attest.py review` over two Pi sessions under the temporary HOME; the record's path beside the arguments.
        The attempts tree and the references are the profile's."""
        attempts = self.path("%s/signer1" % self.values["evidence"]["attempts"])
        sessions = os.path.join(self.tmp, ".pi", "agent", "sessions")
        spec.write_session(sessions, spec.REVIEWER, "Code-Reviewer",
                           ["reviewed head %s of PR 7: PASS" % home_spec.HEAD])
        spec.write_session(sessions, spec.AUTHOR, "Senior-Engineer", ["implemented head " + home_spec.HEAD])
        spec.write_session(sessions, home_spec.SIGNER_SESSION, "factory-signer",
                           ["sign head %s of PR 7" % home_spec.HEAD])
        self.signer_session = home_spec.SIGNER_SESSION  # the signer turn's session: `signer` runs the next call as it
        findings = spec.write(os.path.join(self.tmp, "findings.json"), b"[]\n")
        out = os.path.join(attempts, name)
        under = "%s/signer1" % self.values["evidence"]["attempts"]
        return ["review", "--metadata-ref", self.reference("%s/%s" % (under, name)),
                "--head-sha", home_spec.HEAD, "--base-sha", home_spec.BASE_SHA, "--pr-number", "7",
                "--reviewer-session", spec.REVIEWER, "--implementer-session", spec.AUTHOR,
                "--findings", findings, "--summary", "No findings", "--oracle-evidence", "nothing was run",
                "--execution-ref", self.reference("%s/review-execution.json" % under),
                "--out", out], out

    def plan_approval_args(self):
        """`attest.py plan-approval` over the fixture's inputs under the temporary HOME: the profile's plans folder
        (the stand-in validator, the index, the plan), the attempt's packet, the reviewer's and the author's Pi
        sessions and the home's plan-approval key. The arguments, the receipt's path and the key's public hex."""
        evidence = self.values["evidence"]
        plans = self.path(evidence["plans"])
        attempt = self.path("%s/%s" % (evidence["attempts"], spec.ATTEMPT))
        sessions = os.path.join(self.tmp, ".pi", "agent", "sessions")
        for directory in (plans, attempt, sessions):
            os.makedirs(directory, exist_ok=True)
        validator = spec.write(os.path.join(plans, evidence["plan_validator"]), spec.FAKE_VALIDATOR)
        spec.write(os.path.join(plans, evidence["plan_index"]), (
            "# Example planning index\n\n| File | SHA-256 |\n|---|---|\n"
            "| `validate_plan.py` | `%s` |\n") % spec.sha256(spec.read_bytes(validator)))
        spec.write(os.path.join(plans, spec.PLAN_NAME), spec.PLAN)
        packet = spec.write(os.path.join(attempt, "packet.json"), json.dumps(spec.work_packet(), indent=2))
        plan_sha, packet_sha = spec.sha256(spec.PLAN.encode("utf-8")), spec.sha256(spec.read_bytes(packet))
        spec.write_session(sessions, spec.REVIEWER, "plan-reviewer", ["plan %s and packet %s" % (plan_sha, packet_sha)],
                           final=spec.ACCEPTED)
        spec.write_session(sessions, spec.AUTHOR, "Senior-Engineer", ["wrote the packet"])
        spec.write_session(sessions, spec.SIGNER, "factory-signer", ["sign packet %s" % packet_sha])
        self.signer_session = spec.SIGNER  # the signer turn's session: `signer` runs the next call as it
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

    def test_a_commit_pushed_to_the_origin_s_integration_branch_is_the_trusted_source_after_one_call(self):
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
        message = refused(self, scratch, "fetch of %s in %s failed" % (common.SOURCE_REF, scratch.project),
                          NO_STALE, "git -C %s fetch %s %s" % (scratch.project, common.SOURCE_REMOTE,
                                                                 common.SOURCE_BRANCH),
                          "run the signer again")
        self.assertIn(gone, message)  # git's own line names the remote it could not reach
        self.assertEqual((scratch.head(), scratch.ref()), (old, old))
        scratch.git(scratch.project, "remote", "set-url", "origin", scratch.origin)
        scratch.git(scratch.origin, "update-ref", "-d", "refs/heads/%s" % spec.BRANCH)  # the branch is gone upstream
        refused(self, scratch, "fetch of %s in %s failed" % (common.SOURCE_REF, scratch.project),
                "couldn't find remote ref refs/heads/%s" % spec.BRANCH, NO_STALE)
        self.assertEqual((scratch.head(), scratch.ref()), (old, old))
        # A lock file a killed fetch left behind: git names it, and nothing moves.
        scratch.git(scratch.origin, "update-ref", "refs/heads/%s" % spec.BRANCH, old)
        scratch.push({"scripts/added.py": "ADDED = 1\n"})
        lock = os.path.join(scratch.project, "refs", "remotes", "origin", "%s.lock" % spec.BRANCH)
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        spec.write(lock, "")
        refused(self, scratch, "cannot lock ref '%s'" % common.SOURCE_REF, "%s.lock" % common.SOURCE_REF,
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

    def test_a_worktree_already_at_the_integration_branch_is_left_alone(self):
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
        refused(self, scratch, "%s does not resolve to a commit in %s after the fetch"
                % (common.SOURCE_REF, scratch.project), "fetch it by hand", **path)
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

    def test_the_signer_moves_the_home_s_trusted_src_to_the_integration_branch_before_it_imports_from_it(self):
        scratch = self.scratch()
        public = scratch.keys()
        first = scratch.git(scratch.project, "rev-parse", spec.REF + "^")  # before the modules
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

    def test_plan_approval_without_source_worktree_signs_with_the_source_fetched_from_the_integration_branch(self):
        scratch = self.scratch()
        args, out, public = scratch.plan_approval_args()
        old = scratch.head()
        run = scratch.signer(*args)  # the home's trusted-src is at the integration branch, which holds no records module yet
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("source checkout %s has no scripts/reconcile_records.py" % scratch.trusted, run.stderr)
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
                         (spec.RECORDS["plan_approval_type"], spec.PACKET_ID, "ACCEPT"))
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
        run = scratch.signer(*args, "--source-worktree", stand_in)
        self.assertEqual(run.returncode, 0, run.stderr)
        verify_signature(json.loads(spec.read_bytes(out)), public)
        os.remove(out)
        run = scratch.signer(*args, FACTORY_SOURCE_WORKTREE=stand_in)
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
        self.assertIn("fetch of %s in %s failed" % (common.SOURCE_REF, scratch.project), run.stderr)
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
        self.assertEqual(pa.DEFAULT_SOURCE_WORKTREE, os.path.join(attest.common.PROJECT_HOME, "trusted-src"))
        self.assertEqual(pa.DEFAULT_SOURCE_WORKTREE, attest.common.PINNED_SRC)
        self.assertFalse(pa.DEFAULT_SOURCE_WORKTREE.startswith(TOOL), "a worktree named by hand, as the old default was")

    def test_source_commit_names_the_commit_the_trusted_source_was_moved_to(self):
        project, home = spec.IMPORT_PROJECT.worktree, spec.IMPORT_HOME
        git = lambda cwd, *args: spec.git(cwd, *args, env=spec.git_env(spec.IMPORT_USER_HOME))
        self.assertEqual(attest.common.SOURCE_COMMIT, git(project, "rev-parse", spec.REF))
        self.assertEqual(attest.common.SOURCE_COMMIT, git(os.path.join(home, "trusted-src"), "rev-parse", "HEAD"))
        self.assertEqual(review_signature.__file__, os.path.join(TOOL, "runner", "admission", "review", "signature.py"))

    def test_the_retired_pin_is_read_by_nothing(self):
        for name in ("pinned_source", "REPO_ROOT"):
            self.assertFalse(hasattr(common, name), name)
        for folder in ("signers", "runner"):
            for name in sorted(os.listdir(os.path.join(TOOL, folder))):
                if not name.endswith(".py") or name.startswith("test_"):
                    continue
                text = spec.read_bytes(os.path.join(TOOL, folder, name)).decode("utf-8")
                for retired in ("source_sha", "pinned_source", OLD_REPO):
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
