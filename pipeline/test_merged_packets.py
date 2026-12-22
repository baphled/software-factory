"""Specs for merged_packets.py: a scratch project (test_new_packet.Project), a bare remote, a second clone that "merges"."""
import os
import pathlib
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import merged_packets  # noqa: E402
import profile  # noqa: E402
from test_new_packet import COMMIT, PLAN_TEXT, Project, git_env  # noqa: E402

READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "merged_packets.py")


class MergedPackets(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        plan = pathlib.Path(self.project.tmp, "plan.md")
        plan.write_text(PLAN_TEXT)
        run = self.project.install(str(plan))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.enterContext(mock.patch.dict(os.environ, FACTORY_HOME=self.project.home))
        self.remote, self.branch = (profile.load(self.project.worktree).values["repository"][k] for k in ("remote", "integration_branch"))
        self.bare = os.path.join(self.project.tmp, "remote.git")
        self.other = os.path.join(self.project.tmp, "other")
        self.git(self.project.tmp, "init", "-q", "--bare", self.bare)
        self.git(self.project.tmp, "init", "-q", "-b", self.branch, self.other)
        self.git(self.other, "remote", "add", "origin", self.bare)
        self.merge("start")
        self.project.git("remote", "add", self.remote, self.bare)
        self.project.git("fetch", "-q", self.remote)

    def git(self, where, *args):
        done = subprocess.run(["git", "-C", where, *args], env=git_env(self.project.user_home), capture_output=True,
                              check=True)
        return done.stdout.decode().strip()

    def merge(self, subject):
        self.git(self.other, *COMMIT, "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", subject)
        self.git(self.other, "push", "-q", "origin", self.branch)
        return self.git(self.other, "rev-parse", "HEAD")

    def run_reader(self, *extra, path="", **more):
        env = git_env(self.project.user_home)
        env.update(FACTORY_HOME=self.project.home, PATH=path + os.pathsep + env["PATH"], **more)
        return subprocess.run([sys.executable, "-I", "-B", READER, "--worktree", self.project.worktree, *extra], env=env,
                              capture_output=True, text=True, check=False, timeout=60)

    def fake_git(self, word, body):
        script = pathlib.Path(self.project.tmp, "bin-" + word, "git")
        script.parent.mkdir()
        script.write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = %s ] && { echo "$@" >"$0.args"; %s; }; done\nexec %s "$@"\n'
                          % (word, body, shutil.which("git")))
        script.chmod(0o755)
        return str(script.parent)

    def assert_run(self, run, status, errors, *lines):
        self.assertEqual((run.returncode, len(run.stderr.splitlines()), run.stdout.splitlines()),
                         (status, errors, list(lines)), run.stderr)

    def test_only_the_end_bracket_names_and_case_folds(self):
        first = self.merge("feat(x): add it (PLAN-SF-001 WM1) (#12)")
        for subject in ("chore: nothing (#13)", "chore: no number (PLAN-SF-001 WM9)", "fix: (PLAN-SF-001 WM9) in (#1)",
                        'revert: "feat: add it (PLAN-SF-001 WM9) (#12)" (#2)', "fix: (.*)[ (PLAN-SF-001 ZZ(1)) (#3)",
                        "x (PLAN-SF-001 WM1) (#%s)" % ("9" * 5000)):
            self.merge(subject)
        lower = self.merge("fix: it (plan-sf-001 wm1.2) (#4)")
        control = self.merge("fix: \x1b]0;t\x07 $(x) (PLAN-SF-001 WM2a) (#5)")
        self.assert_run(self.run_reader(), 0, 0, "PLAN-SF-001/WM2a\t5\t%s" % control,
                        "plan-sf-001/wm1.2\t4\t%s" % lower, "PLAN-SF-001/WM1\t12\t%s" % first)

    def test_the_fetch_runs_before_the_read_and_a_failed_one_leaves_the_local_ref(self):
        first = self.merge("feat: a (PLAN-SF-001 WM1) (#1)")
        second = self.merge("feat: b (PLAN-SF-001 WM1) (#2)")
        lines = ("PLAN-SF-001/WM1\t2\t%s" % second, "PLAN-SF-001/WM1\t1\t%s" % first)
        self.assert_run(self.run_reader("--offline"), 0, 0)
        self.assert_run(self.run_reader(), 0, 0, *lines)
        self.assertEqual(self.project.git("status", "--porcelain", "--untracked-files=all"), "")
        self.project.git("remote", "set-url", self.remote, os.path.join(self.project.tmp, "gone"))
        self.assert_run(self.run_reader(), 0, 1, *lines)

    def test_a_fetch_that_hangs_is_ended_by_its_timeout(self):
        path = self.fake_git("fetch", "exec sleep 30") + os.pathsep + os.environ["PATH"]
        with mock.patch.object(merged_packets, "FETCH_SECONDS", 1), mock.patch.dict(os.environ, PATH=path):
            why = merged_packets.fetch_ref(self.project.worktree, self.remote, self.branch, "refs/remotes/x/y")
        self.assertEqual(why, "timed out after 1 s")
        self.assertIn(" -- %s +refs/" % self.remote, pathlib.Path(self.project.tmp, "bin-fetch/git.args").read_text())

    def test_a_missing_ref_or_a_read_that_fails_part_way_is_exit_2_and_no_line(self):
        path = self.fake_git("log", "printf '%s x (PLAN-SF-001 WM1) (#1)\\0' " + "a" * 40 + "; exit 128")
        self.assert_run(self.run_reader("--offline", path=path), 2, 1)
        self.assertIn(" --end-of-options refs/", pathlib.Path(self.project.tmp, "bin-log/git.args").read_text())
        self.project.git("update-ref", "-d", "refs/remotes/%s/%s" % (self.remote, self.branch))
        self.assert_run(self.run_reader("--offline"), 2, 1)

    def test_only_the_first_parent_line_names_a_packet(self):
        side = self.merge("feat: side (PLAN-SF-001 WM1) (#7)")
        self.git(self.other, "reset", "-q", "--hard", "HEAD~")
        self.git(self.other, *COMMIT, "merge", "-q", "--no-ff", "-m", "Merge side", side)
        self.git(self.other, "push", "-q", "origin", self.branch)
        self.assert_run(self.run_reader(), 0, 0)

    def test_a_git_redirect_in_the_environment_changes_neither_the_fetch_nor_the_read(self):
        first = self.merge("feat: a (PLAN-SF-001 WM1) (#1)")
        self.assert_run(self.run_reader(GIT_DIR=self.bare), 0, 0, "PLAN-SF-001/WM1\t1\t" + first)


if __name__ == "__main__":
    unittest.main()
