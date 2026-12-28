"""pipeline/triage.py on a scratch project (the `Intake` helper of test_intake.py): each case runs triage.main in this
process after os.chdir into the worktree, with no FACTORY_ variable; exit 10 something to bet, 0 none, 2 cannot run,
4 profile refused; the script's absence is the red."""
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import profile  # noqa: E402
import test_intake  # noqa: E402
from test_intake import ITEM, NEXT  # noqa: E402

DECISION = {"bug": "a bug goes to the fix lane (the owner, 25 and 27 December)",
            "research": "research goes to the research route (the owner, 27 December)",
            "feature": "a feature is shaped into a pitch and bet by the owner (the owner, 25 December)",
            "finding": "no settled decision routes a finding: the owner picks fix, research, plan or decision"}
HINT = "next: the owner bets one: python3 -I pipeline/intake.py bet ID ROUTE (fix, research, plan or decision)\n"
ZERO = "triage: 0 to bet, 0 for the owner\n"
BRANCH = "refs/remotes/origin/trunk"
DAY = "2026-12-30"  # the bet day, fixed
BODY = "body one\nbody two\n\nbody four\n"
OWNER = "owner: %s %s -- %s: %s\n"


class Triage(test_intake.Intake):
    def write(self, ident, kind, title, status="awaiting-bet", more="", created="", body=""):
        return self.put(self.intake / (ident + ".md"),
                        ITEM % (ident, kind, title, status, created or ident[:10], more) + body)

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
        self.write("2026-12-03-bravo-item", "bug", "bravo item", more="route: plan\nnote: later\n")  # the kind rules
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


class BetTest(Triage):
    def bet_run(self, code):
        """(stdout, stderr) of `--bet` with the bet day fixed."""
        import triage
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env(), clear=True), patch("sys.stdout", out), patch("sys.stderr", err), \
                patch("intake.time.strftime", return_value=DAY):
            self.assertEqual(triage.main(["--bet"]), code, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_c_a_hold_keeps_any_item_for_the_owner_printed_as_one_line(self):
        for kind, title, more, why in (("research", "alpha item", "hold: waits for it\n", "waits for it"),
                                       ("research", "alpha item", "hold: \n", "no reason written"),
                                       ("research", "alpha\x1b item", "hold: wa\x1b[0m\n", "wa?[0m"),
                                       ("feature", "alpha item", "hold: x\n", "x"),
                                       ("finding", "alpha item", "hold: x\n", "x")):
            with self.subTest(kind=kind, more=more):
                self.write("2026-12-01-alpha-item", kind, title, more=more)
                before = self.snapshot()
                self.assertEqual(self.run_triage(0), "triage: 0 to bet, 1 for the owner\n" + HINT.join(
                    [OWNER % ("2026-12-01-alpha-item", kind, title.replace("\x1b", "?"), "held: " + why), ""]))
                self.assertEqual(self.snapshot(), before)
                os.unlink(self.intake / "2026-12-01-alpha-item.md")

    def test_h_bet_bets_the_covered_items_in_order_and_keeps_every_body(self):
        for ident, kind, more in (("2026-12-02-bug-item", "bug", ""), ("2026-12-01-research-item", "research", ""),
                                  ("2026-12-03-feature-item", "feature", ""),
                                  ("2026-12-04-held-item", "bug", "hold: later\n")):
            self.write(ident, kind, ident[11:].replace("-", " "), more=more, body=BODY)
        before = self.snapshot()
        tail = (OWNER % ("2026-12-03-feature-item", "feature", "feature item", DECISION["feature"])
                + OWNER % ("2026-12-04-held-item", "bug", "held item", "held: later") + HINT)
        bets = "bet: 2026-12-01-research-item %s research\n%s\nbet: 2026-12-02-bug-item %s fix\n%s\n"
        self.assertEqual(self.bet_run(0), (bets % (DAY, NEXT["research"], DAY, NEXT["fix"])
                                           + "triage: 2 bet, 2 for the owner\n" + tail, ""))
        after = self.snapshot()
        for name, route in (("2026-12-01-research-item.md", "research"), ("2026-12-02-bug-item.md", "fix")):
            text = after[name].decode()
            self.assertTrue(text.endswith("---\n" + BODY))
            for line in ("status: bet", "bet: " + DAY, "route: " + route):
                self.assertIn(line + "\n", text)
        for name in ("2026-12-03-feature-item.md", "2026-12-04-held-item.md"):
            self.assertEqual(after[name], before[name])
        self.assertEqual(self.bet_run(0), ("triage: 0 bet, 2 for the owner\n" + tail, ""))
        self.assertEqual(self.snapshot(), after)

    def test_i_a_bet_intake_refuses_is_named_on_stderr_and_the_rest_go_on(self):
        import intake
        real, seen = intake.bet, []

        def raced(ident, route, folder):
            if not seen:
                real(ident, route, folder)  # another run bets the first since the read
            seen.append(ident)
            return real(ident, route, folder)
        for ident in ("2026-12-01-first-item", "2026-12-02-second-item"):
            self.write(ident, "bug", ident[11:].replace("-", " "))
        with patch.object(intake, "bet", raced):
            out, err = self.bet_run(1)
        self.assertEqual(err, "intake: refused: 2026-12-01-first-item is no id awaiting a bet: "
                              "unknown, malformed or already bet\n")
        self.assertEqual(out, "bet: 2026-12-02-second-item %s fix\n%s\ntriage: 1 bet, 0 for the owner\n"
                         % (DAY, NEXT["fix"]))

    def test_j_a_failed_write_stops_the_run_with_the_bets_made_on_stdout(self):
        real, calls = os.replace, []

        def failing(src, dst):
            calls.append(src)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(src, dst)
        for ident in ("2026-12-01-first-item", "2026-12-02-second-item"):
            self.write(ident, "bug", ident[11:].replace("-", " "))
        before = self.snapshot()
        with patch("os.replace", failing):
            out, err = self.bet_run(2)
        self.assertEqual(out, "bet: 2026-12-01-first-item %s fix\n%s\n" % (DAY, NEXT["fix"]))
        self.assertRegex(err, r"\Atriage: [^\n]*2026-12-02-second-item[^\n]*\n\Z")
        self.assertEqual(sorted(os.listdir(self.intake)), sorted(before))  # no .tmp left
        self.assertEqual(self.snapshot()["2026-12-02-second-item.md"], before["2026-12-02-second-item.md"])

    def test_o_an_oserror_out_of_a_bet_stops_the_run_naming_the_item(self):
        import intake
        for ident in ("2026-12-01-first-item", "2026-12-02-second-item"):
            self.write(ident, "bug", ident[11:].replace("-", " "))
        before = self.snapshot()
        with patch.object(intake, "bet", side_effect=OSError("vanished")):
            self.assertEqual(self.bet_run(2), ("", "triage: 2026-12-01-first-item: vanished\n"))
        self.assertEqual(self.snapshot(), before)  # the second item is not bet either

    def test_n_a_read_fault_or_a_refused_profile_under_bet_stops_before_any_bet(self):
        self.write("2026-12-01-alpha-item", "bug", "alpha item")
        before = self.snapshot()
        self.put(self.intake / "2026-12-02-broken.md", "no front matter\n")
        self.assertIn("2026-12-02-broken.md", self.run_triage(2, ["--bet"]))
        os.unlink(self.intake / "2026-12-02-broken.md")
        with patch.object(profile, "load", side_effect=profile.Refusal("no profile here")):
            self.assertEqual(self.run_triage(4, ["--bet"]), "triage: no profile here\n")
        self.assertEqual(self.snapshot(), before)


class JsonTest(Triage):
    def test_k_json_gives_one_object_for_a_board_refuses_bet_and_runs_as_a_process(self):
        for ident, kind, more in (("2026-12-01-bug-item", "bug", ""), ("2026-12-02-feature-item", "feature", ""),
                                  ("2026-12-03-held-item", "research", "hold: later\n")):
            self.write(ident, kind, ident[11:].replace("-", " "), more=more)
        before = self.snapshot()

        def row(ident, kind, why, **more):
            return dict(created=ident[:10], id=ident, kind=kind, title=ident[11:].replace("-", " "), why=why, **more)
        out = self.run_triage(10, ["--json"])
        self.assertEqual(json.loads(out), {"bet": [row("2026-12-01-bug-item", "bug", DECISION["bug"], route="fix")],
                                           "owner": [row("2026-12-02-feature-item", "feature", DECISION["feature"]),
                                                     row("2026-12-03-held-item", "research", "held: later")]})
        self.assertEqual(out, json.dumps(json.loads(out), sort_keys=True) + "\n")
        self.assertRegex(self.run_triage(2, ["--json", "--bet"]), r"usage: triage\.py .*--json")
        self.assertEqual(self.snapshot(), before)  # neither run wrote
        shutil.rmtree(self.intake)  # an empty folder, the file run as a process
        path = os.path.join(HERE, "triage.py")
        run = subprocess.run([sys.executable, "-I", "-B", path, "--json"], cwd=self.project.worktree,
                             env=self.env(), capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, '{"bet": [], "owner": []}\n', ""))
        text = Path(path).read_text(encoding="utf-8")
        self.assertTrue(os.stat(path).st_mode & 0o111 == 0o111 and text.startswith("#!") and "PLAN-" not in text)


if __name__ == "__main__":
    unittest.main()
