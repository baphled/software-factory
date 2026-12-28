"""pipeline/triage.py on a scratch project (the `Intake` helper of test_intake.py): each case runs triage.main in this
process after os.chdir into the worktree, with no FACTORY_ variable; exit 10 something to bet, 0 none, 2 cannot run,
4 profile refused; the script's absence is the red."""
import io
import os
import shutil
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import test_intake  # noqa: E402
from test_intake import ITEM  # noqa: E402

DECISION = {"bug": "a bug goes to the fix lane (the owner, 25 and 27 December)",
            "research": "research goes to the research route (the owner, 27 December)",
            "feature": "a feature is shaped into a pitch and bet by the owner (the owner, 25 December)",
            "finding": "no settled decision routes a finding: the owner picks fix, research, plan or decision"}
HINT = "next: the owner bets one: python3 -I pipeline/intake.py bet ID ROUTE (fix, research, plan or decision)\n"
ZERO = "triage: 0 to bet, 0 for the owner\n"
BRANCH = "refs/remotes/origin/trunk"


class Triage(test_intake.Intake):
    def write(self, ident, kind, title, status="awaiting-bet", more="", created=""):
        return self.put(self.intake / (ident + ".md"), ITEM % (ident, kind, title, status, created or ident[:10], more))

    def run_triage(self, code, argv=(), **env):
        """stdout for exit 10 or 0 (stderr empty); else one `triage:` stderr line and no stdout."""
        import triage  # when a case runs it: the script's absence is the red
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env() | env, clear=True), patch("sys.stdout", out), patch("sys.stderr", err):
            got = triage.main(list(argv))
        self.assertEqual(got, code, err.getvalue())
        if code in (0, 10):
            self.assertEqual(err.getvalue(), "")
            return out.getvalue()
        self.assertEqual(out.getvalue(), "")
        self.assertRegex(err.getvalue(), r"triage: [^\n]+\n")
        self.assertEqual(err.getvalue().count("\n"), 1, err.getvalue())
        return err.getvalue()

    def snapshot(self):
        return {name: (self.intake / name).read_bytes() for name in os.listdir(self.intake)}


class ReportTest(Triage):
    def test_a_items_are_judged_by_kind_in_created_order_and_nothing_is_written(self):
        self.write("2026-12-01-zulu-item", "research", "zulu item")  # written out of order
        self.write("2026-12-04-alpha-item", "finding", "alpha item", created="2026-12-01")  # the created day rules
        self.write("2026-12-02-gamma-item", "feature", "g" * 100)  # a 100-character title is printed whole
        self.write("2026-12-03-bravo-item", "bug", "bravo item", more="route: plan\nhold: later\n")  # the kind rules
        self.write("2026-12-01-bet-item", "bug", "bet item", "bet")
        before = self.snapshot()
        self.assertEqual(self.run_triage(10), "triage: 2 to bet, 2 for the owner\n"
                         "bet: 2026-12-01-zulu-item research -- zulu item: %(research)s\n"
                         "bet: 2026-12-03-bravo-item fix -- bravo item: %(bug)s\n"
                         "owner: 2026-12-04-alpha-item finding -- alpha item: %(finding)s\n"
                         "owner: 2026-12-02-gamma-item feature -- %(long)s: %(feature)s\n"
                         % dict(DECISION, long="g" * 100) + HINT)
        self.assertEqual(self.snapshot(), before)

    def test_b_none_to_bet_exits_0(self):
        self.assertEqual(self.run_triage(0), ZERO)  # no intake folder
        os.mkdir(self.intake)
        self.assertEqual(self.run_triage(0), ZERO)  # an empty one
        self.write("2026-12-01-alpha-item", "bug", "alpha item", "bet")
        self.assertEqual(self.run_triage(0), ZERO)  # a bet item is skipped
        self.write("2026-12-02-gamma-item", "feature", "gamma item")
        self.assertEqual(self.run_triage(0), "triage: 0 to bet, 1 for the owner\n"
                         "owner: 2026-12-02-gamma-item feature -- gamma item: %s\n" % DECISION["feature"] + HINT)

    def test_g_a_title_is_printed_as_one_printable_line(self):
        self.write("2026-12-01-alpha-item", "bug", "alpha\x1b[31m \t item")  # a control character, runs of white space
        self.assertEqual(self.run_triage(10), "triage: 1 to bet, 0 for the owner\n"
                         "bet: 2026-12-01-alpha-item fix -- alpha?[31m item: %s\n" % DECISION["bug"])

    def test_h_a_usage_fault_exits_2_with_one_triage_line(self):
        self.assertIn("--bogus", self.run_triage(2, ["--bogus"]))

    def test_i_an_abbreviated_option_is_a_usage_fault(self):
        self.assertIn("--he", self.run_triage(2, ["--he"]))  # --help abbreviated: no abbreviation is read

    def test_j_help_prints_the_first_sentence_and_exits_0(self):
        import triage
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.stdout", out), patch("sys.stderr", err), self.assertRaises(SystemExit) as stop:
            triage.main(["-h"])
        self.assertEqual((stop.exception.code, err.getvalue()), (0, ""))
        self.assertRegex(" ".join(out.getvalue().split()), r"in one report\. (options|optional arguments):")

    def test_k_an_error_text_is_one_line_cut_at_400_characters_on_both_exit_paths(self):
        import intake
        import release_due
        for error, code in ((release_due.Cannot, 2), (intake.CannotRun, 2), (profile.Refusal, 4)):
            for text, want in (("first\nsecond", "first second"), ("x" * 500, "x" * 400)):
                with self.subTest(error=error.__name__, size=len(text)):
                    with patch.object(profile, "load", side_effect=error(text)):
                        self.assertEqual(self.run_triage(code), "triage: %s\n" % want)

    def test_d_every_kind_has_one_rule_and_every_covered_route_exists(self):
        import intake
        import triage
        self.assertEqual(sorted([*triage.COVERED, *triage.OWNER]), sorted(intake.KINDS))
        self.assertLessEqual({route for route, _ in triage.COVERED.values()}, set(intake.NEXT))

    def test_e_a_fault_exits_with_one_stderr_line_and_nothing_on_stdout(self):
        self.write("2026-12-01-alpha-item", "bug", "alpha item")
        for text, line in (("no profile here", "no profile here"), ("first\nsecond", "first second")):  # one line
            with patch.object(profile, "load", side_effect=profile.Refusal(text)):
                self.assertEqual(self.run_triage(4), "triage: %s\n" % line)
        self.assertIn("plans folder", self.run_triage(2, FACTORY_PLAN_HOME=os.path.join(self.project.tmp, "nowhere")))
        for name in ("2026-12-02-broken.md", "2026-12-03-unreadable.md", "2026-12-04-folder.md"):
            with self.subTest(name=name):
                path = self.intake / name
                if name.endswith("broken.md"):
                    self.put(path, "no front matter\n")
                elif name.endswith("folder.md"):
                    os.mkdir(path)
                elif os.geteuid() == 0:
                    continue
                else:
                    self.write(name[:-3], "bug", "unreadable item").chmod(0)
                self.assertIn(name, self.run_triage(2))
                shutil.rmtree(path) if path.is_dir() else os.unlink(path)
        with patch.object(profile, "git", side_effect=FileNotFoundError("git")):
            self.assertIn("git", self.run_triage(2))

    def test_f_a_branch_ref_profile_is_read_with_no_fetch(self):
        self.project.git("update-ref", BRANCH, "HEAD")
        self.project.git("remote", "add", "origin", os.path.join(self.project.tmp, "no-such-remote"))
        self.project.put(".factory/source.toml", 'ref = "%s"\n' % BRANCH)
        with patch.object(profile, "git", wraps=profile.git) as seen:
            self.assertEqual(self.run_triage(0), ZERO)
            self.project.git("update-ref", "-d", BRANCH)
            self.assertIn("the profile ref %s is missing: fetch it first" % BRANCH, self.run_triage(2))
        self.assertTrue(seen.call_args_list)
        self.assertNotIn("fetch", [call.args[0] for call in seen.call_args_list if call.args])


if __name__ == "__main__":
    unittest.main()
