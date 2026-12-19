"""`factory software release-due` through release_explain.py: the due report, then the policy's answer and the plans.

Fixtures are those of test_release_policy.py (a repository with a release branch, a fake forge on PATH, plans
installed with the repository's validator). Each spec names the fixture, what release_due gives and what follows."""
import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

import release_due
import release_explain
import release_plans
import test_release_due as base
import test_release_policy as pol

NOW = pol.NOW
HERE = os.path.dirname(os.path.abspath(__file__))


class ExplainCase(pol.PolicyCase):
    MODE = "plan"
    install, extra, deliver = pol.PlanTest.install, pol.PlanTest.extra, pol.PlanTest.deliver
    finished_p = pol.PlanTest.finished_p

    def setUp(self):
        super().setUp()
        self.n = 0
        self.install("PLAN-SF-001", ("feat-a: First", "feat-b: Second"))

    def explain(self, *argv, run=None, **env):
        out, err = io.StringIO(), io.StringIO()
        env.setdefault("FAKE_GH_DIR", self.bin)
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("FACTORY_HOME", None)
            os.environ["PATH"] = self.bin + os.pathsep + os.environ["PATH"]
            args = ["--worktree", self.repo, *argv]
            code = release_explain.main(args, now=NOW) if run is None else release_explain.main(args, run, NOW)
        return code, out.getvalue(), err.getvalue()

    def after(self, *argv, **env):
        """(exit, the lines printed after release_due's own report, stderr); the due lines must be a prefix."""
        code, out, err = self.explain(*argv, **env)
        due_code, due_out, _ = self.run_due(*argv, **env)
        self.assertEqual(code, due_code)
        self.assertTrue(out.startswith(due_out), out)
        return code, out[len(due_out):].splitlines(), err


class SameAsDueTest(ExplainCase):
    def test_offline_and_json_equal_release_dues_output_byte_for_byte(self):
        self.finished_p()
        for argv in (["--offline"], ["--json"], ["--json", "--offline"]):
            with self.subTest(argv):
                self.assertEqual(self.explain(*argv), self.run_due(*argv))

    def test_release_due_main_takes_the_forge_as_a_parameter_and_uses_it(self):
        self.finished_p()
        calls = []

        def run(args, stdin=None):
            calls.append(args)
            raise release_due.TransportError("stub")
        with mock.patch.dict(os.environ, {"FAKE_GH_DIR": self.bin}), contextlib.redirect_stdout(io.StringIO()):
            release_due.main(["--worktree", self.repo], run=run)
        self.assertTrue(calls)

    def test_a_missing_release_ref_is_exit_two_and_nothing_follows(self):
        base.git(self.repo, "update-ref", "-d", "refs/remotes/origin/stable")
        code, out, err = self.explain()
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("release due:"), err)


class ReadOnlyTest(ExplainCase):
    def spawn(self, *argv):
        env = dict(os.environ, FAKE_GH_DIR=self.bin, PATH=self.bin + os.pathsep + os.environ["PATH"])
        for name in ("FACTORY_HOME", "PYTHONDONTWRITEBYTECODE"):
            env.pop(name, None)
        return subprocess.run(["python3", "-I", os.path.join(HERE, "release_explain.py"), "--worktree", self.repo,
                               *argv], capture_output=True, text=True, env=env, cwd=self.repo)

    def test_the_verb_writes_no_bytecode_into_the_plans_folder(self):
        self.finished_p()
        run = self.spawn()
        self.assertIn(run.returncode, (0, 10), run.stderr)
        self.assertIn("policy: plan:", run.stdout)
        found = [d for d, names, _ in os.walk(os.path.dirname(self.sets)) if "__pycache__" in names]
        self.assertEqual(found, [])

    def test_a_failure_after_the_report_is_one_line_and_the_exit_stays(self):
        self.finished_p()
        with mock.patch.object(release_explain, "explain", side_effect=IndexError("list index out of range")):
            code, lines, err = self.after()
        self.assertEqual((code, err), (10, ""))
        self.assertEqual(lines, ["policy: cannot tell (list index out of range)"])


class NoProfileTest(unittest.TestCase):
    def test_a_directory_with_no_profile_gives_release_dues_exit_and_stderr_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as nowhere:
            outs = []
            for main in (release_due.main, release_explain.main):
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    os.environ.pop("FACTORY_HOME", None)
                    outs.append((main(["--worktree", nowhere]), out.getvalue(), err.getvalue()))
        self.assertEqual(outs[0], outs[1])
        self.assertIn(outs[0][0], (2, 4))
        self.assertEqual(outs[0][1], "")


class PolicyLineTest(ExplainCase):
    def test_off_prints_the_policy_and_reads_no_plan(self):
        self.set_mode("off")
        self.finished_p()
        with mock.patch.object(release_plans, "plans", side_effect=AssertionError("read a plan")):
            code, lines, err = self.after()
        self.assertEqual(lines, ["policy: off: no (release.auto is off: nothing is released unattended)"])
        self.assertEqual(err, "")

    def test_a_finished_plan_that_earns_a_level_goes_and_no_other_line_follows(self):
        self.finished_p()
        code, lines, err = self.after()
        self.assertEqual((code, err), (10, ""))
        self.assertEqual(lines, ["policy: plan: go (plan: PLAN-SF-001 finished (its commits earn minor), 2 packets "
                                 "delivered since the last release; minor release, 2 unreleased commits)"])

    def test_an_unfinished_plan_waits_and_a_finished_docs_plan_rides_along(self):
        self.install("PLAN-SF-002", ("feat-a: A", "feat-b: B"))
        self.deliver("PLAN-SF-002", "WM1", "feat: a (#1)")
        code, lines, _ = self.after()
        self.assertEqual(code, 10)
        self.assertEqual(lines, ["policy: plan: no (plan: no finished plan earns a release (waiting: PLAN-SF-002))",
                                 "waiting: PLAN-SF-002 1 of 2 packets"])
        self.install("PLAN-SF-003", ("docs-a: A", "docs-b: B"))
        self.deliver("PLAN-SF-003", "WM1", "docs: a (#2)")
        self.deliver("PLAN-SF-003", "WM2", "docs: b (#3)")
        code, lines, _ = self.after()
        self.assertEqual(lines[-2:], ["waiting: PLAN-SF-002 1 of 2 packets", "rides along: PLAN-SF-003"])
        self.assertEqual(len(lines), 3)

    def test_an_old_commit_of_an_unfinished_plan_goes_by_the_valve(self):
        pol.PlanTest.install(self, "PLAN-SF-004", ("feat-a: A", "feat-b: B"))
        pol.dated(self.repo, NOW - timedelta(days=15), "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c",
                  "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "feat: old (#1)")
        self.sync()
        self.deliver("PLAN-SF-004", "WM1", raw=json.dumps({"commit": base.git(self.repo, "rev-parse", "HEAD")}))
        code, lines, _ = self.after()
        self.assertEqual(code, 10)
        self.assertEqual(lines[0], "policy: plan: go (plan: the oldest unreleased commit is 15 days old; "
                                   "14 are allowed; minor release, 1 unreleased commits)")

    def test_a_delivery_with_no_commit_cannot_be_told_and_the_exit_stays_the_due_exit(self):
        self.deliver("PLAN-SF-001", "WM1", raw=json.dumps({"commit": ""}))
        self.commit("feat: x (#9)")
        code, lines, err = self.after()
        self.assertEqual((code, err), (10, ""))
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("policy: cannot tell ("), lines)
        self.assertTrue(lines[1].startswith("plans: cannot tell ("), lines)


class KindReportTest(ExplainCase):
    def kind_plan(self, plan_id, titles, *commits):
        self.install(plan_id, titles)
        for ident, message in zip(("WM1", "WM2"), commits):
            self.deliver(plan_id, ident, message)

    def test_a_kind_that_disagrees_is_shown_when_not_due_when_paused_and_when_going(self):
        self.kind_plan("PLAN-SF-005", ("fix-a: A", "fix-b: B"), "docs: a (#1)")
        code, lines, _ = self.after()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "policy: plan: no (release not due: bump none)")
        self.assertIn("kind disagrees: PLAN-SF-005/WM1 says fix, commit says docs", lines)
        self.record("2026-12-14-release-failed-abc123", age=7200)
        code, lines, _ = self.after()
        self.assertTrue(lines[0].startswith("policy: plan: no (paused: "), lines)
        self.assertIn("kind disagrees: PLAN-SF-005/WM1 says fix, commit says docs", lines)
        self.install("PLAN-SF-006", ("docs-a: A", "docs-b: B"))
        self.deliver("PLAN-SF-006", "WM1", "feat: a (#2)")
        self.deliver("PLAN-SF-006", "WM2", "feat: b (#3)")
        os.rmdir(os.path.join(self.attempts, "2026-12-14-release-failed-abc123"))
        code, lines, _ = self.after()
        self.assertEqual(code, 10)
        self.assertTrue(lines[0].startswith("policy: plan: go ("), lines)
        self.assertIn("kind disagrees: PLAN-SF-006/WM1 says docs, commit says feat", lines)

    def test_equal_types_print_no_line_even_when_breaking(self):
        self.kind_plan("PLAN-SF-007", ("fix-a: A", "fix-b: B"), "fix!: a (#1)", "fix: b (#2)")
        code, lines, _ = self.after()
        self.assertEqual(code, 10)
        self.assertEqual([x for x in lines if x.startswith("kind")], [])

    def test_a_kind_with_no_commit_type_is_unchecked_and_so_is_a_malformed_change_kinds(self):
        self.kind_plan("PLAN-SF-008", ("spike-a: A", "spike-b: B"), "feat: a (#1)")
        code, lines, _ = self.after()
        self.assertEqual(code, 10)
        self.assertTrue(any(x.startswith("kind unchecked: PLAN-SF-008/WM1 ") for x in lines), lines)
        self.project.text = re.sub(r'(?m)^change_kinds = .*$', 'change_kinds = "fix"', self.project.text, 1)
        self.assertIn('change_kinds = "fix"', self.project.text)
        self.set_mode("plan")
        self.kind_plan("PLAN-SF-009", ("fix-a: A", "fix-b: B"), "fix: a (#2)")
        code, lines, _ = self.after()
        self.assertEqual(code, 10)
        self.assertEqual(sum(x.startswith("kind unchecked: checks.change_kinds ") for x in lines), 1, lines)


if __name__ == "__main__":
    unittest.main()
