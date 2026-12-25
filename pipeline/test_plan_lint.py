"""plan_lint.py as a command on a scratch project: one run reports the faults of the validator, the label check and the
sources check, reads the settings of the committed profile, and writes nothing."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_plans_install import Project, blank_text, git_env, set_key, standard_plan  # noqa: E402

LINT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_lint.py")
BLOCK = '```json\n{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": [], "watched": [], ' \
        '"depends_on": []}\n```\n'
ROW = "| REQ-XX-01 | A behaviour | all |"


def good_plan(extra=""):
    """A plan that passes all three checks: labelled title, heading and row, and a Sources column."""
    text = standard_plan("PLAN-SF-001", "r1", [("WM1", "feature-the-installer: The installer", "none", BLOCK)])
    text = text.replace("# PLAN-SF-001 \u2014 A fixture plan", "# PLAN-SF-001 \u2014 feature-plain-fixture: A plan")
    text = text.replace(ROW, "| ID | The requirement must hold | Sources |\n| --- | --- | --- |\n"
                        "| REQ-XX-01 | feature-plain-behaviour: A behaviour | owner 2026-01-02 |")
    text = text.replace("- **Requirements:** REQ-XX-01", "- **Requirements:** plain behaviour (REQ-XX-01)")
    return text.replace("Text.\n\n## 2.", "Text.%s\n\n## 2." % extra, 1)


class PlanLintTest(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.project.reprofile(set_key(self.profile(), "checks", "label_kinds", "feature fix"))
        self.folder = os.path.join(self.project.tmp, "evidence", "Knowledge", "Plans")
        os.makedirs(self.folder)

    def profile(self):
        """The blank profile naming this repository's admission policy, as the project's own does."""
        return set_key(blank_text(), "admission", "policy", "admission-policy.json")

    def plan(self, text, name="PLAN-SF-001.md"):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def lint(self, plan, worktree=None, ledgers=()):
        flags = [word for path in ledgers for word in ("--ledger", path)]
        return subprocess.run([sys.executable, "-I", "-B", LINT] + flags + [plan, worktree or self.project.worktree],
                              env=git_env(self.project.user_home), capture_output=True, text=True, check=False)

    def listing(self):
        return sorted(os.path.join(root, name) for root, folders, files in os.walk(self.project.tmp)
                      for name in files + folders)

    def usage_fault(self, done):
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(len(done.stderr.strip().split("\n")), 1, done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_a_valid_plan_exits_0_with_one_line(self):
        done = self.lint(self.plan(good_plan()))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(len(done.stdout.strip().split("\n")), 1)

    def test_every_check_reports_even_after_a_fault(self):
        done = self.lint(self.plan(good_plan(" See WM1.").replace("revision: r1", "revision: x1")))
        self.assertEqual(done.returncode, 1)
        self.assertIn("validate_plan: front-matter revision is not rN", done.stdout)
        self.assertIn("plan_labels: line", done.stdout)
        self.assertIn("the code WM1 is bare", done.stdout)

    def test_the_sources_check_finds_the_jobs_folder_beside_the_store(self):
        text = good_plan().replace("owner 2026-01-02", "job build-it")
        self.assertIn("job build-it is not a folder", self.lint(self.plan(text)).stdout)
        os.makedirs(os.path.join(self.project.tmp, "jobs", "build-it"))
        self.assertEqual(self.lint(self.plan(text)).returncode, 0)

    def test_a_profile_with_plain_names_off_skips_the_label_check(self):
        self.project.reprofile(self.profile().replace("[checks]\n", '[checks]\nplain_names = "off"\n', 1))
        done = self.lint(self.plan(good_plan(" See WM1.")))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(done.stdout, "plan_lint: OK PLAN-SF-001.md\n"
                         "plan_lint: note: label check skipped, the profile sets no label kinds or turns plain "
                         "names off\n")

    def test_an_exit_2_after_the_checks_prints_nothing_on_stdout(self):
        import io
        import plan_lint
        import plan_sources
        from unittest import mock

        def refuse(*_):
            sys.stderr.write("cannot be read\n")
            raise SystemExit(2)

        self.project.reprofile(self.profile())
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(plan_sources, "check", refuse), mock.patch("sys.stdout", out), \
                mock.patch("sys.stderr", err):
            code = plan_lint.main(["plan_lint.py", self.plan(good_plan()), self.project.worktree])
        self.assertEqual((code, out.getvalue(), err.getvalue()), (2, "", "cannot be read\n"))

    def ledger(self, destination="PLAN-SF-001", text=None):
        path = os.path.join(self.project.tmp, "ledger.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text or "| ID | Finding | Destination |\n| --- | --- | --- |\n"
                         "| P-T-001 | A finding | %s |\n" % destination)
        return path

    def cited(self):
        return good_plan().replace("owner 2026-01-02", "the ledger finding (P-T-001)")

    def test_a_cited_ledger_row_passes_with_its_ledger(self):
        done = self.lint(self.plan(self.cited()), ledgers=[self.ledger()])
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    def test_a_cited_ledger_row_without_a_ledger_is_a_sources_fault(self):
        done = self.lint(self.plan(self.cited()))
        self.assertEqual(done.returncode, 1)
        self.assertIn("plan_sources: line", done.stdout)
        self.assertIn("P-T-001 is in no named ledger", done.stdout)

    def test_an_uncited_ledger_row_naming_the_plan_is_a_fault(self):
        done = self.lint(self.plan(good_plan()), ledgers=[self.ledger()])
        self.assertEqual(done.returncode, 1)
        self.assertIn("P-T-001 names PLAN-SF-001 but no requirement cites it", done.stdout)

    def test_an_unreadable_ledger_exits_2_with_nothing_on_stdout(self):
        done = self.lint(self.plan(good_plan()), ledgers=[os.path.join(self.project.tmp, "none.md")])
        self.usage_fault(done)
        self.assertEqual(done.stdout, "")

    def test_no_profile_exits_2_with_one_line(self):
        self.usage_fault(self.lint(self.plan(good_plan()), self.project.tmp))

    def test_no_policy_exits_2_with_one_line(self):
        self.project.reprofile(set_key(blank_text(), "checks", "label_kinds", "feature fix"))
        self.usage_fault(self.lint(self.plan(good_plan())))

    def test_no_git_on_the_path_exits_2_with_one_line(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        done = subprocess.run([sys.executable, "-I", "-B", LINT, self.plan(good_plan()),
                               self.project.worktree], env=dict(git_env(self.project.user_home), PATH=empty),
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.stdout, "")
        self.usage_fault(done)

    def test_a_folder_for_a_plan_exits_2(self):
        self.usage_fault(self.lint(self.folder))

    def test_a_run_writes_no_file(self):
        good, bad = self.plan(good_plan()), self.plan(good_plan().replace("revision: r1", "revision: x1"), "b.md")
        before = self.listing()
        self.lint(good)
        self.lint(bad)
        self.assertEqual(self.listing(), before)

    def test_a_plan_path_that_starts_with_a_dash_is_a_path(self):
        scratch = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, scratch, True)
        done = subprocess.run([sys.executable, "-I", "-B", LINT, "-x.md", self.project.worktree], cwd=scratch,
                              env=git_env(self.project.user_home), capture_output=True, text=True, check=False)
        self.usage_fault(done)
        self.assertIn("-x.md", done.stderr)


if __name__ == "__main__":
    unittest.main()
