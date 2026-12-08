"""Behavioural specs for release_git: command construction with a fake runner, and history behaviours against
throwaway git repositories (ported from the first project's release tool, with the worktree gate, the fixed
message from the branch names, the merge abort and the release branch in the refspec added).

The fake-runner specs pin the exact git arguments the release uses (``--no-ff`` and the fixed message on the
merge, ``--no-verify`` and the refspec and no ``--force`` on the push). The real-git specs prove the history
rules on actual commits: a no-ff merge has two parents, a squash does not, and every original commit stays
reachable; and the worktree gate on a clone of a local bare origin: on the release branch, clean, at its tip."""
import os
import shutil
import subprocess
import tempfile
import unittest

from release_git import (NothingToMerge, ReleaseGitError, Result, git_runner, merge, merge_message, parents, push,
                         require_candidate, require_originals, require_two_parents, require_worktree)

MESSAGE = merge_message("next", "main")
NEXT, MAIN = "refs/remotes/origin/next", "refs/remotes/origin/main"


class FakeRun:
    """Records git argument lists and replays canned Results by the first argument."""

    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        return self.replies.get(args[0], Result(0, "", ""))


class MessageSpec(unittest.TestCase):
    def test_the_message_names_both_branches(self):
        self.assertEqual(MESSAGE, "Merge branch 'next' into main for release")
        self.assertEqual(merge_message("trunk", "stable"), "Merge branch 'trunk' into stable for release")


class CommandConstructionSpec(unittest.TestCase):
    def test_merge_uses_no_ff_and_the_fixed_release_message(self):
        run = FakeRun({"rev-parse": Result(0, "abc123", "")})
        self.assertEqual(merge("cand", run, MESSAGE), "abc123")
        self.assertEqual(run.calls, [["merge", "--no-ff", "-m", MESSAGE, "cand"], ["rev-parse", "HEAD"]])

    def test_a_failed_merge_is_aborted_before_the_error_names_git_s_text(self):
        run = FakeRun({"merge": Result(1, "", "CONFLICT (content): Merge conflict in README")})
        with self.assertRaises(ReleaseGitError) as caught:
            merge("cand", run, MESSAGE)
        self.assertEqual(run.calls, [["merge", "--no-ff", "-m", MESSAGE, "cand"], ["merge", "--abort"]])
        self.assertIn("CONFLICT", str(caught.exception))

    def test_push_uses_no_verify_and_the_release_refspec_and_no_force(self):
        run = FakeRun({})
        push("mergesha", "origin", "main", run)
        self.assertEqual(run.calls, [["push", "--no-verify", "origin", "mergesha:refs/heads/main"]])
        self.assertNotIn("--force", run.calls[0])
        push("mergesha", "upstream", "stable", run)
        self.assertEqual(run.calls[1], ["push", "--no-verify", "upstream", "mergesha:refs/heads/stable"])

    def test_a_failed_push_is_raised(self):
        run = FakeRun({"push": Result(1, "", "rejected")})
        with self.assertRaises(ReleaseGitError):
            push("mergesha", "origin", "main", run)


class GateRun(FakeRun):
    """A fake runner whose rev-parse answers HEAD with `head` and the release branch's remote ref with `tip`."""

    def __init__(self, branch="main", status="", head="h" * 40, tip="h" * 40, fetch=0):
        super().__init__({"fetch": Result(fetch, "", "fetch failed"), "branch": Result(0, branch, ""),
                          "status": Result(0, status, "")})
        self.head, self.tip = head, tip

    def __call__(self, args):
        if args[0] == "rev-parse":
            self.calls.append(args)
            return Result(0, self.tip if args[1] == MAIN else self.head, "")
        return super().__call__(args)


class WorktreeGateSpec(unittest.TestCase):
    """The gate's own calls and messages, with a fake runner: a refusal is raised before the next call."""

    def _run(self, **kwargs):
        return GateRun(**kwargs)

    def test_a_worktree_on_the_release_branch_clean_and_at_its_remote_tip_passes(self):
        run = self._run()
        require_worktree(run, "origin", "next", "main")
        self.assertEqual([call for call in run.calls],
                         [["fetch", "-q", "origin", "next", "main"], ["branch", "--show-current"],
                          ["status", "--porcelain"], ["rev-parse", "HEAD"], ["rev-parse", MAIN]])

    def test_a_failed_fetch_is_refused_first(self):
        with self.assertRaises(ReleaseGitError) as caught:
            require_worktree(self._run(fetch=128), "origin", "next", "main")
        self.assertIn("fetch: fetch failed", str(caught.exception))

    def test_another_branch_or_a_detached_head_is_refused_naming_the_worktree_to_use(self):
        for branch in ("feature/x", ""):
            with self.subTest(branch=branch), self.assertRaises(ReleaseGitError) as caught:
                require_worktree(self._run(branch=branch), "origin", "next", "main")
            word = "feature/x" if branch else "a detached HEAD"
            self.assertEqual(str(caught.exception),
                             "release worktree is not on main but on %s: run this from the main worktree" % word)

    def test_a_dirty_worktree_is_refused_before_head_is_read(self):
        run = self._run(status=" M README.md\n?? new.md")
        with self.assertRaises(ReleaseGitError) as caught:
            require_worktree(run, "origin", "next", "main")
        self.assertEqual(str(caught.exception), "release worktree is dirty: commit or stash first (git status)")
        self.assertNotIn(["rev-parse", "HEAD"], run.calls)

    def test_a_release_branch_behind_its_remote_is_refused_naming_both_short_shas_and_the_fix(self):
        with self.assertRaises(ReleaseGitError) as caught:
            require_worktree(self._run(head="a" * 40, tip="b" * 40), "origin", "next", "main")
        self.assertEqual(str(caught.exception), "main is not at origin/main (aaaaaaa here, bbbbbbb on origin): "
                                                "bring it in line first (git merge --ff-only origin/main)")


class _Repo(unittest.TestCase):
    """A throwaway git repository with a main branch and a next branch ahead of it, pushed to a local bare
    origin it calls origin, so refs/remotes/origin/* exist as in a real checkout."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.run = git_runner(self.dir)
        env = {"GIT_CONFIG_COUNT": "4",
               "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "t",
               "GIT_CONFIG_KEY_1": "user.email", "GIT_CONFIG_VALUE_1": "t@e",
               "GIT_CONFIG_KEY_2": "commit.gpgsign", "GIT_CONFIG_VALUE_2": "false",
               "GIT_CONFIG_KEY_3": "init.defaultBranch", "GIT_CONFIG_VALUE_3": "main"}
        self.env = {**os.environ, **env}
        self._git("init")
        # Repo-local identity so merges via the production git_runner (which carries no env) have a committer.
        self._git("config", "user.name", "t")
        self._git("config", "user.email", "t@e")
        self._commit("base")
        self._git("branch", "next")
        self._git("checkout", "next")
        self.candidate = self._commit("feature on next")
        self._git("checkout", "main")
        self.old_main = self._rev("HEAD")
        self.origin = os.path.join(self.dir, "..", os.path.basename(self.dir) + "-origin.git")
        self.addCleanup(shutil.rmtree, self.origin, ignore_errors=True)
        self._git("init", "--bare", "-q", "-b", "main", self.origin)
        self._git("remote", "add", "origin", self.origin)
        self._git("push", "-q", "origin", "main", "next")

    def _git(self, *args):
        done = subprocess.run(["git", *args], cwd=self.dir, env=self.env,
                              capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def _commit(self, message):
        name = message.replace(" ", "_")
        self._write(name, message)
        self._git("add", "-A")
        self._git("commit", "-m", message)
        return self._rev("HEAD")

    def _rev(self, ref):
        return self._git("rev-parse", ref)

    def _write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as handle:
            handle.write(text)


class CandidateSpec(_Repo):
    def test_a_candidate_on_next_and_not_on_main_is_accepted(self):
        require_candidate(self.candidate, self.run, NEXT, MAIN)

    def test_a_candidate_not_on_next_is_refused(self):
        with self.assertRaises(ReleaseGitError):
            require_candidate("0" * 40, self.run, NEXT, MAIN)

    def test_a_candidate_already_on_main_is_nothing_to_release_still_a_refusal(self):
        """Already on the release branch: the range holds no commit, so there is nothing to release. It is raised as
        its own error, one every handler of a git refusal still catches."""
        with self.assertRaises(NothingToMerge) as caught:
            require_candidate(self.old_main, self.run, NEXT, MAIN)
        self.assertEqual(str(caught.exception), "candidate is already on " + MAIN + ": " + self.old_main)
        self.assertTrue(issubclass(NothingToMerge, ReleaseGitError))


class WorktreeSpec(_Repo):
    def test_main_at_origin_main_clean_passes(self):
        require_worktree(self.run, "origin", "next", "main")

    def test_a_branch_other_than_the_release_branch_is_refused(self):
        self._git("checkout", "-q", "next")
        with self.assertRaises(ReleaseGitError) as caught:
            require_worktree(self.run, "origin", "next", "main")
        self.assertIn("not on main but on next", str(caught.exception))

    def test_an_untracked_file_is_a_dirty_worktree(self):
        self._write("untracked.md", "x\n")
        with self.assertRaises(ReleaseGitError) as caught:
            require_worktree(self.run, "origin", "next", "main")
        self.assertIn("dirty", str(caught.exception))

    def test_a_main_behind_its_remote_is_refused_after_the_fetch(self):
        """The remote moves (a push from elsewhere); the local remote-tracking ref is stale until the gate's
        own fetch, which is what makes the refusal see the real tip."""
        other = os.path.join(self.dir, "..", os.path.basename(self.dir) + "-other")
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        subprocess.run(["git", "clone", "-q", "--branch", "main", self.origin, other], env=self.env, check=True)
        subprocess.run(["git", "-C", other, "commit", "-q", "--allow-empty", "-m", "upstream"],
                       env=self.env, check=True)
        subprocess.run(["git", "-C", other, "push", "-q", "origin", "main"], env=self.env, check=True)
        with self.assertRaises(ReleaseGitError) as caught:
            require_worktree(self.run, "origin", "next", "main")
        self.assertRegex(str(caught.exception), r"^main is not at origin/main \(%s here, .{7,} on origin\)"
                         % self.old_main[:7])
        self.assertEqual(self._rev(MAIN), self._git("-C", self.origin, "rev-parse", "refs/heads/main"))  # fetched

    def test_a_merge_that_conflicts_is_aborted_and_the_worktree_is_as_it_was(self):
        self._git("checkout", "-q", "-b", "side", "main")
        self._write("feature_on_next", "changed on the side\n")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "a conflicting edit on main's side")
        side = self._rev("HEAD")
        self._git("checkout", "-q", "main")
        self._git("merge", "-q", "--ff-only", "side")
        with self.assertRaises(ReleaseGitError):
            merge(self.candidate, self.run, MESSAGE)
        self.assertEqual((self._rev("HEAD"), self._git("status", "--porcelain"),
                          os.path.exists(os.path.join(self.dir, ".git", "MERGE_HEAD"))),
                         (side, "", False))


class HistorySpec(_Repo):
    def test_a_no_ff_merge_has_two_parents(self):
        merge_sha = merge(self.candidate, self.run, MESSAGE)
        self.assertEqual(require_two_parents(merge_sha, self.run), [self.old_main, self.candidate])

    def test_a_squash_is_refused_for_not_being_a_two_parent_merge(self):
        self._git("merge", "--squash", self.candidate)
        self._git("commit", "-m", "squashed")
        with self.assertRaises(ReleaseGitError):
            require_two_parents(self._rev("HEAD"), self.run)

    def test_every_original_commit_stays_reachable_after_the_merge(self):
        merge(self.candidate, self.run, MESSAGE)
        self.assertEqual(require_originals(self.old_main, self.candidate, self.run), [self.candidate])

    def test_a_missing_original_is_refused(self):
        # HEAD never merged the candidate, so the candidate is not reachable.
        with self.assertRaises(ReleaseGitError):
            require_originals(self.old_main, self.candidate, self.run)

    def test_parents_returns_the_single_parent_of_a_plain_commit(self):
        self.assertEqual(parents(self.candidate, self.run), [self.old_main])

    def test_the_root_commit_has_no_parents(self):
        self.assertEqual(parents(self.old_main, self.run), [])


if __name__ == "__main__":
    unittest.main()
