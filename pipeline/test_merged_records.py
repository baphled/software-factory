"""Specs for checks/merged_records.py: a scratch project, a bare remote, a second clone that "merges"."""
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
from test_new_packet import COMMIT, Project, git_env  # noqa: E402
from test_plans_install import standard_plan  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK, ANSWER, READER, WRITER = (os.path.join(HERE, *name) for name in (
    ("checks", "merged_records.py"), ("next_packet.py",), ("merged_packets.py",), ("record_merge.py",)))
PLAN = "PLAN-SF-001"
NONE = "merged records: none missing, 1 merged packets read"


BLOCK = ('```json\n{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": ["a.py"], "watched": [], '
         '"depends_on": %s}\n```\n')
FIVE = standard_plan(PLAN, "r1", [(ident, title, after, BLOCK % ("[]" if after == "none" else '["%s"]' % after))
                                  for ident, title, after in (
    ("WM1", "Delivered by a note", "none"), ("WM2", "Delivered by a landed file", "none"),
    ("WM3", "Merged and ready", "none"), ("WM4", "Not merged", "none"), ("WM5", "Merged and blocked", "WM4"))])


class MergedRecords(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        plan = os.path.join(self.project.tmp, "plan.md")
        open(plan, "w").write(FIVE)
        self.assertEqual(self.project.install(plan).returncode, 0)
        values = profile.load(self.project.worktree, self.project.home).values["repository"]
        self.remote, self.branch = values["remote"], values["integration_branch"]
        self.jobs, self.bare, self.other = (os.path.join(self.project.tmp, name) for name in ("jobs", "remote.git", "other"))
        os.makedirs(self.jobs)
        self.git(self.project.tmp, "init", "-q", "--bare", self.bare)
        self.git(self.project.tmp, "init", "-q", "-b", self.branch, self.other)
        self.git(self.other, "remote", "add", "origin", self.bare)
        self.merge("start", sync=False)
        self.project.git("remote", "add", "-f", self.remote, self.bare)

    def git(self, where, *args):
        return subprocess.run(["git", "-C", where, *args], env=git_env(self.project.user_home), capture_output=True,
                              check=True).stdout.decode().strip()

    def merge(self, subject, sync=True):
        self.git(self.other, *COMMIT, "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", subject)
        self.git(self.other, "push", "-q", "origin", self.branch)
        if sync:
            self.project.git("fetch", "-q", self.remote)
        return self.git(self.other, "rev-parse", "HEAD")

    def job(self, name, first_line, landed=False):
        folder = os.path.join(self.jobs, name)
        os.makedirs(folder, exist_ok=True)
        for note in ("decide.md",) + (("landed.md",) if landed else ()):
            open(os.path.join(folder, note), "w").write(first_line + "\n")
        return folder

    def run_py(self, script, *extra, flags=("-I", "-B"), **more):
        env = git_env(self.project.user_home)
        env.update(FACTORY_HOME=self.project.home, **more)
        return subprocess.run([sys.executable, *flags, script, "--worktree", self.project.worktree, *extra], env=env,
                              capture_output=True, text=True, check=False, timeout=90)

    def check(self, *extra, **more):
        return self.run_py(CHECK, "--jobs", self.jobs, *extra, **more)

    def assert_run(self, run, status, errors, *lines):
        self.assertEqual((run.returncode, len(run.stderr.splitlines()), run.stdout.splitlines()), (status, errors, list(lines)))

    def test_a_merged_packet_without_a_record_is_named_and_after_the_writer_is_not(self):
        commit = self.merge("feat: it (%s WM3) (#12)" % PLAN)
        self.assert_run(self.check(), 1, 0, "merged records: %s/WM3 merged with no record: pull request 12 %s" % (PLAN, commit))
        self.job("j3", "# j3: %s packet WM3" % PLAN)
        done = self.run_py(WRITER, "--pr", "12", "--commit", commit, "--job", "j3", "--jobs", self.jobs)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assert_run(self.check(), 0, 0, NONE)

    def test_the_check_names_what_the_reader_and_the_answer_agree_on(self):
        self.project.deliver("one", "%s/WM1" % PLAN)
        self.job("j2", "# j2: %s packet WM2" % PLAN, landed=True)
        for number, ident in enumerate(("WM1", "WM2", "WM3", "WM5"), 1):
            self.merge("feat: %s (%s %s) (#%d)" % (ident, PLAN, ident, number))
        reader = {line.split("\t")[0] for line in self.run_py(READER, "--offline").stdout.splitlines()}
        listed = {line.split(": ", 1)[1].split(" -- ")[0] for line in self.run_py(ANSWER, "--jobs", self.jobs).stdout
                  .splitlines() if line.split(":")[0] in ("next", "ready", "blocked")}
        expected = reader & listed
        self.assertEqual(expected, {"%s/WM3" % PLAN, "%s/WM5" % PLAN})
        run = self.check("--offline")
        names = [line.split()[2] for line in run.stdout.splitlines()]
        self.assertEqual((run.returncode, len(names), set(names)), (1, 2, expected))

    def test_a_symlinked_landed_folder_is_delivered_and_a_plan_not_installed_is_not_listed(self):
        os.symlink(self.job("real", "# j: %s packet WM3" % PLAN, landed=True), os.path.join(self.jobs, "link"))
        self.merge("feat: it (%s WM3) (#1)" % PLAN)
        self.merge("feat: it (PLAN-SF-009 WM3) (#2)")
        self.assert_run(self.check("--offline"), 0, 0, "merged records: none missing, 2 merged packets read")

    def test_a_lower_case_title_is_named_as_printed_and_two_pull_requests_give_one_line_in_order(self):
        first = self.merge("feat: it (plan-sf-001 wm3) (#4)")
        second = self.merge("feat: b (%s WM3) (#5)" % PLAN)
        self.assert_run(self.check("--offline"), 1, 0, "merged records: %s/WM3 merged with no record: pull request 5 %s; "
                        "pull request 4 %s" % (PLAN, second, first))

    def test_unreadable_plans_or_a_missing_ref_is_exit_2_with_one_line_and_no_list(self):
        self.project.git("update-ref", "-d", "refs/remotes/%s/%s" % (self.remote, self.branch))
        self.assert_run(self.check("--offline"), 2, 1)
        self.project.git("fetch", "-q", self.remote)
        plans = self.project.evidence_dir("plans")
        os.rename(plans, plans + ".gone")
        self.assert_run(self.check("--offline"), 2, 1)

    def test_a_fault_after_some_packets_are_found_prints_none_of_them(self):
        sys.path.insert(0, os.path.join(HERE, "checks"))
        self.addCleanup(sys.path.remove, os.path.join(HERE, "checks"))
        import merged_records
        self.merge("feat: it (%s WM3) (#1)" % PLAN)
        with mock.patch.object(merged_records.next_packet, "answer",
                               side_effect=merged_records.next_packet.Unreadable("late fault")):
            out, err = mock.MagicMock(), mock.MagicMock()
            with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
                code = merged_records.main(["--worktree", self.project.worktree, "--jobs", self.jobs, "--offline"])
        self.assertEqual((code, out.write.called, err.write.call_count), (2, False, 1))

    def test_the_error_text_is_one_line_with_every_control_character_replaced(self):
        index = os.path.join(self.project.evidence_dir("plans"), self.project.values()["evidence"]["plan_index"])
        kept = open(index).read()
        for name, shown in (("x\x1b[31m", "x?[31m"), ("x\x7f", "x?"), ("x\ny", "x y")):
            with self.subTest(name=name):
                open(index, "w").write(kept + "\n`%s.md`\n" % name)
                run = self.check("--offline")
                self.assert_run(run, 2, 1)
                self.assertIn(shown + ".md cannot be read", run.stderr)
                self.assertFalse(any(ord(c) < 32 and c != "\n" or ord(c) == 127 for c in run.stderr))
                self.assertTrue(run.stderr.endswith("\n") and run.stdout == "")

    def test_a_directory_that_is_not_a_worktree_is_exit_2_with_one_line(self):
        run = subprocess.run([sys.executable, "-I", "-B", CHECK, "--worktree", self.project.tmp, "--offline"],
                             env=dict(git_env(self.project.user_home), FACTORY_HOME=self.project.home),
                             capture_output=True, text=True, check=False, timeout=90)
        self.assert_run(run, 2, 1)

    def test_jobs_come_from_the_flag_else_the_plan_home_not_from_the_evidence_root(self):
        other = os.path.join(self.project.tmp, "elsewhere")
        os.makedirs(other)
        folder = self.job("real", "# j: %s packet WM3" % PLAN, landed=True)
        os.rename(folder, os.path.join(other, "real"))
        self.merge("feat: it (%s WM3) (#1)" % PLAN)
        self.assert_run(self.check("--offline"), 1, 0, "merged records: %s/WM3 merged with no record: pull request 1 %s" % (
            PLAN, self.git(self.other, "rev-parse", "HEAD")))
        self.assert_run(self.run_py(CHECK, "--jobs", other, "--offline"), 0, 0, "merged records: none missing, 1 merged packets read")
        home = os.path.join(self.project.tmp, "plan-home")
        os.makedirs(home)
        os.rename(other, os.path.join(home, "jobs"))
        self.assert_run(self.run_py(CHECK, "--offline", FACTORY_PLAN_HOME=home), 0, 0,
                        "merged records: none missing, 1 merged packets read")

    def test_an_os_error_from_the_reader_is_exit_2_with_one_line(self):
        sys.path.insert(0, os.path.join(HERE, "checks"))
        self.addCleanup(sys.path.remove, os.path.join(HERE, "checks"))
        import merged_records
        err = mock.MagicMock()
        with mock.patch.object(merged_records.merged_packets, "named", side_effect=OSError("no git")), \
                mock.patch.object(sys, "stderr", err):
            code = merged_records.main(["--worktree", self.project.worktree, "--jobs", self.jobs, "--offline"])
        self.assertEqual((code, err.write.call_count), (2, 1))

    def test_the_fetch_runs_before_the_answer_is_compared(self):
        late = self.merge("feat: late (%s WM5) (#2)" % PLAN, sync=False)
        self.assert_run(self.check("--offline"), 0, 0, "merged records: none missing, 0 merged packets read")
        self.assertIn("%s/WM5 merged with no record: pull request 2 %s" % (PLAN, late), self.check().stdout)

    def test_nothing_is_written_without_dash_b_and_control_characters_are_not_printed(self):
        self.job("j\x1b]0;x\x07", "# j: %s packet WM3 \x1b[31m" % PLAN)
        self.merge("feat: \x1b]0;t\x07 (%s WM3) (#1)" % PLAN)
        tree = lambda: sorted(os.path.join(d, f) for d, _, fs in os.walk(self.project.tmp) for f in fs + [""])  # noqa: E731
        before = tree()
        run = self.run_py(CHECK, "--jobs", self.jobs, "--offline", flags=("-I",))
        self.assertEqual((run.returncode, tree()), (1, before), run.stderr)
        self.assertFalse([d for d, _, _ in os.walk(self.project.tmp) if os.path.basename(d) == "__pycache__"])
        self.assertFalse(any(ord(c) < 32 and c != "\n" or ord(c) == 127 for c in run.stdout + run.stderr))


if __name__ == "__main__":
    unittest.main()
