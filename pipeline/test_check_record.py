"""check_record.py ATTEMPTDIR HEAD BASE: the gate that reads the independent check's record (check.md) before a pull
request opens or a review is signed. It exits 0 only for a `pass` written for this head, or for this patch."""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "check_record.py")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test"]


def git(cwd, *args, stdin=None):
    return subprocess.run(GIT + list(args), cwd=cwd, input=stdin, capture_output=True, text=True, check=True).stdout.strip()


class CheckRecordTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        self.attempt = os.path.join(tmp.name, "attempt")
        os.makedirs(self.repo)
        os.makedirs(self.attempt)
        git(self.repo, "init", "-q", "-b", "next")
        self.commit("base.txt", "base\n")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.commit("change.txt", "change\n")
        self.head = git(self.repo, "rev-parse", "HEAD")

    def commit(self, name, text):
        with open(os.path.join(self.repo, name), "w") as handle:
            handle.write(text)
        git(self.repo, "add", name)
        git(self.repo, "commit", "-q", "-m", name)

    def record(self, text):
        with open(os.path.join(self.attempt, "check.md"), "w") as handle:
            handle.write(text)

    def patch_id(self, base, head):
        diff = git(self.repo, "diff", base + ".." + head) + "\n"
        return git(self.repo, "patch-id", "--stable", stdin=diff).split()[0]

    def run_gate(self, head=None, base=None, **env):
        full = dict(os.environ, **env)
        return subprocess.run(["python3", "-I", SCRIPT, self.attempt, head or self.head, base or self.base],
                              cwd=self.repo, env=full, capture_output=True, text=True)

    def refused(self, run, words):
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertEqual(len(run.stdout.splitlines()) + len(run.stderr.splitlines()), 1, run.stdout + run.stderr)
        self.assertIn(words, run.stdout + run.stderr)

    def test_a_pass_for_this_head_exits_0(self):
        self.record("pass\nHead: %s\n" % self.head)
        run = self.run_gate()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_a_pass_after_a_front_matter_block_exits_0(self):
        self.record("---\njob: x\nkind: check\n---\npass\nHead: %s\n" % self.head)
        self.assertEqual(self.run_gate().returncode, 0)

    def test_no_record_is_refused(self):
        self.refused(self.run_gate(), "missing")

    def test_a_fail_is_refused_and_its_reason_printed(self):
        self.record("fail: the spec guards nothing\nHead: %s\n" % self.head)
        self.refused(self.run_gate(), "fail: the spec guards nothing")

    def test_fail_with_no_reason_is_not_a_pass(self):
        for text in ("fail\n", "fail: \n", "fail:\n"):
            self.record(text + "Head: %s\n" % self.head)
            self.assertEqual(self.run_gate().returncode, 1, text)

    def test_a_pass_with_a_leading_space_or_extra_words_is_not_a_pass(self):
        for first in (" pass", "pass.", "Pass", "pass because", "passed", ""):
            self.record(first + "\nHead: %s\n" % self.head)
            self.assertEqual(self.run_gate().returncode, 1, repr(first))

    def test_a_pass_with_no_head_line_is_refused(self):
        self.record("pass\n")
        self.refused(self.run_gate(), "no Head")

    def test_a_pass_for_an_older_head_is_refused(self):
        self.record("pass\nHead: %s\n" % self.base)
        self.refused(self.run_gate(), "wrong head")

    def test_a_head_that_only_starts_with_the_commit_is_wrong(self):
        self.record("pass\nHead: %s\n" % self.head[:12])
        self.assertEqual(self.run_gate().returncode, 1)

    def rebased(self):
        """The same change on a new base: a new head, the same patch."""
        git(self.repo, "checkout", "-q", "-b", "other", self.base)
        self.commit("moved.txt", "moved\n")
        moved = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "cherry-pick", self.head)
        return moved, git(self.repo, "rev-parse", "HEAD")

    def test_a_rebased_head_with_the_same_patch_passes(self):
        self.record("pass\nHead: %s\nPatch-id: %s\n" % (self.head, self.patch_id(self.base, self.head)))
        moved, head = self.rebased()
        self.assertNotEqual(head, self.head)
        run = self.run_gate(head=head, base=moved)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_a_rebased_head_passes_with_the_reattest_variable_set_or_not(self):
        self.record("pass\nPatch-id: %s\n" % self.patch_id(self.base, self.head))
        moved, head = self.rebased()
        for env in ({}, {"FACTORY_REATTEST": "1"}):
            self.assertEqual(self.run_gate(head=head, base=moved, **env).returncode, 0, env)

    def test_a_changed_patch_is_refused(self):
        self.record("pass\nHead: %s\nPatch-id: %s\n" % (self.head, self.patch_id(self.base, self.head)))
        self.commit("more.txt", "more\n")
        head = git(self.repo, "rev-parse", "HEAD")
        self.refused(self.run_gate(head=head), "patch changed")

    def test_a_replace_ref_does_not_change_the_patch_id_read(self):
        """A ref that swaps the head for another change on the base must not change which patch the gate reads."""
        real = self.patch_id(self.base, self.head)  # before the ref: a plain git diff reads the swapped change after
        git(self.repo, "checkout", "-q", "-b", "other", self.base)
        self.commit("forged.txt", "forged\n")
        forged = self.patch_id(self.base, git(self.repo, "rev-parse", "HEAD"))
        git(self.repo, "replace", self.head, git(self.repo, "rev-parse", "HEAD"))
        self.assertNotEqual(real, forged)
        self.record("pass\nPatch-id: %s\n" % real)
        run = self.run_gate()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.record("pass\nPatch-id: %s\n" % forged)
        self.refused(self.run_gate(), "patch changed")

    def test_no_variable_changes_the_result(self):
        self.record("fail: no\nHead: %s\n" % self.head)
        for env in ({"FACTORY_REATTEST": "1"}, {"FACTORY_SKIP_CHECK": "1"}, {"SKIP_CHECK_RECORD": "1"}, {"CI": "1"}):
            self.assertEqual(self.run_gate(**env).returncode, 1, env)
        os.remove(os.path.join(self.attempt, "check.md"))
        self.assertEqual(self.run_gate(FACTORY_SKIP_CHECK="1", FACTORY_REATTEST="1").returncode, 1)


if __name__ == "__main__":
    unittest.main()
