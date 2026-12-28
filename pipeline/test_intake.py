"""pipeline/intake.py add, bet and list on a scratch project (the `Project` helper of test_plans_install.py): each case
runs intake.main in this process after os.chdir into the worktree, under a hermetic git environment with no FACTORY_
variable (case 3 runs the file as a process); exit 1 refused, exit 2 cannot run; the script's absence is the red."""
import io
import os
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
from test_plans_install import Project, git_env  # noqa: E402

SCRIPT = Path(os.path.abspath(__file__)).with_name("intake.py")
TITLE = "one script records and lists intake items"  # seven parts: the id holds them all
TRACKED = "an intake items script"  # three words a plan file, a job folder and an item can share
PLAN = "PLAN-XY-12-r1-intake-items-script.md"  # a generic id: pipeline/intake.py names no real one
ITEM = "---\nid: %s\nkind: %s\ntitle: %s\nstatus: %s\ncreated: %s\n%s---\n"  # an item file; the last %s: more lines
INDEX = ("| name | sha256 |\n| --- | --- |\n| PLAN-XY-15-r1-unrelated-label.md | an intake items script |\n"
         "| file | title | kind | status (receipts counted, not verified) |\n| --- | --- | --- | --- |\n"
         "| PLAN-XY-14-r1-other-name.md | the intake items script | implementation | installed |\n")
NEXT = {"fix": "next: the bug lane: an agent writes FIELDS from the item, then python3 -I pipeline/fix_plan.py FIELDS",
        "research": "next: a time-boxed research note in evidence.research; it may end in a plan or an owner decision",
        "plan": "next: a plan: a planner turn fills templates/evidence/PLAN-TEMPLATE.md",
        "decision": "next: an owner decision: an agent writes \"Owner decision: <question>\" in a job's decide.md"}
REFUSED = "intake: refused: link a match with --link NAME, or re-word\n"


class Intake(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project.worktree)
        evidence = profile.load(".", self.project.home).values["evidence"]
        root = Path(evidence["root"]).expanduser()
        self.plans = root / evidence["tree"] / evidence["plans"]
        self.intake, self.jobs = self.plans.parent / "Intake", root / "jobs"
        self.plans.mkdir(parents=True)
        self.days = {time.strftime("%Y-%m-%d")}  # read again after a run: either day is the item's

    def env(self):
        return {key: value for key, value in git_env(self.project.user_home).items() if not key.startswith("FACTORY_")}

    def call(self, code, *argv, **env):
        import intake  # when a case runs it: the script's absence is the red
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env() | env, clear=True), patch("sys.stdout", out), patch("sys.stderr", err):
            got = intake.main(["intake.py"] + list(argv))
        self.days.add(time.strftime("%Y-%m-%d"))
        self.assertEqual((got, out.getvalue() if code else "", bool(err.getvalue())), (code, "", bool(code)))
        self.assertTrue(code != 2 or "\n" not in err.getvalue().strip(), err.getvalue())
        return err.getvalue() if code else out.getvalue()

    def added(self, parts, *argv):
        out = self.call(0, "add", *argv)
        self.assertIn(out, ["added: %s-%s %s awaiting-bet\n" % (day, parts, argv[0]) for day in self.days])
        return out.split()[1]

    def put(self, path, text=""):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def item(self, ident, title, status="awaiting-bet"):
        return self.put(self.intake / (ident + ".md"), ITEM % (ident, "feature", title, status, ident[:10], ""))


class AddTest(Intake):
    def test_add_writes_one_item_awaiting_a_bet(self):
        ident = self.added("one-script-records-and-lists-intake-items", "feature", TITLE)  # no jobs, index, intake
        self.assertEqual(os.listdir(self.intake), [ident + ".md"])
        self.assertEqual((self.intake / (ident + ".md")).read_text(),
                         ITEM % (ident, "feature", TITLE, "awaiting-bet", ident[:10], ""))
        self.added("x" * 100, "feature", "x" * 100)  # a 100-character title is kept
        self.assertEqual(len(os.listdir(self.intake)), 2)

    def test_bad_input_is_refused_and_nothing_is_written(self):
        for argv in (["epic", TITLE], ["feature", "a: title"], ["feature", "a\ntitle"], ["feature", "a # title"],
                     ["feature", "x" * 101], ["feature", "ab"], ["feature", "the plan and its test"],
                     ["feature", "café menu items"], ["feature", TITLE, "--link", "no-such-name"]):
            with self.subTest(argv=argv):
                self.call(1, "add", *argv)
                self.assertEqual(os.listdir(self.intake) if os.path.isdir(self.intake) else [], [])

    def test_failed_write_exits_2_and_leaves_no_file(self):
        if os.geteuid() == 0:
            self.skipTest("root writes into a read-only folder")
        self.addCleanup(os.chmod, self.intake, 0o755)
        os.mkdir(self.intake, 0o555)
        self.assertIn("Permission denied", self.call(2, "add", "feature", TITLE))
        self.assertEqual(os.listdir(self.intake), [])

    def test_the_file_runs_as_a_command(self):
        source = SCRIPT.read_text()
        self.assertEqual((stat.S_IMODE(SCRIPT.stat().st_mode) & 0o111, source[:2]), (0o111, "#!"))
        self.assertNotIn("PLAN-SF", source)  # test_no_module_names_the_project fails a real plan id here
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "list"], env=self.env(), capture_output=True,
                              text=True, check=False, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual((done.returncode, done.stderr, done.stdout), (0, "", "awaiting-bet: none\n"))


class BetTest(Intake):
    def test_bet_records_the_route_and_prints_its_next_step(self):
        for kind, title, route in (("bug", "alpha item", "fix"), ("finding", "beta item", "research"),
                                   ("feature", "gamma item", "plan"), ("research", "delta item", "decision")):
            with self.subTest(route=route):
                ident = self.added(title.replace(" ", "-"), kind, title)
                out = self.call(0, "bet", ident, route)
                self.assertIn(out, ["bet: %s %s %s\n%s\n" % (ident, day, route, NEXT[route]) for day in self.days])
                self.assertTrue({"status: bet", "bet: " + out.split()[2], "route: " + route}
                                <= set((self.intake / (ident + ".md")).read_text().split("\n")))
        self.assertEqual(self.call(0, "list"), "awaiting-bet: none\n")

    def test_second_bet_unknown_unsafe_id_or_bad_route_is_refused(self):
        ident = "2026-12-01-alpha-item"
        path = self.item(ident, "alpha item")
        before = path.read_text()
        for code, argv in ((1, ("bet", ident, "ship")), (0, ("bet", ident, "fix")), (1, ("bet", ident, "plan")),
                           (1, ("bet", "2026-12-01-no-item", "fix")), (1, ("bet", "../x", "fix")), (2, ("bet", ident))):
            with self.subTest(argv=argv):
                self.call(code, *argv)  # bad route, good bet, second bet, unknown id, unsafe id, no route
                self.assertEqual(path.read_text() == before, code != 0)  # a refusal leaves the file; a bet changes it
                before = path.read_text()


    def test_bet_keeps_every_line_below_the_front_matter(self):
        ident = "2026-12-01-alpha-item"
        path, body = self.intake / (ident + ".md"), "first line\n---\nstatus: awaiting-bet\nlast line\n"
        for sent, crlf in ((body, False), ("no end", False), ("", False), (body, True)):  # CRLF is read as LF
            with self.subTest(body=sent, crlf=crlf):
                text = ITEM % (ident, "bug", "alpha item", "awaiting-bet", ident[:10], "hold: later\n") + sent
                self.put(path, text.replace("\n", "\r\n") if crlf else text)
                self.call(0, "bet", ident, "fix")
                head, _, kept = path.read_text().partition("\n---\n")  # the first marker ends the front matter
                self.assertEqual(kept, sent)
                self.assertTrue({"status: bet", "route: fix", "hold: later"} <= set(head.split("\n")), head)
                self.assertEqual(len([line for line in head.split("\n") if line.startswith("bet: ")]), 1)

    def test_bet_of_a_file_gone_before_the_read_exits_2(self):
        import intake
        ident, real = "2026-12-01-alpha-item", intake.items
        path = self.item(ident, "alpha item")

        def gone(folder):
            found = real(folder)
            path.unlink()
            return found
        with patch.object(intake, "items", gone):
            self.assertTrue(self.call(2, "bet", ident, "fix").startswith("intake: "))
        self.assertEqual(os.listdir(self.intake), [])  # no item file and no .tmp


class ListTest(Intake):
    def test_list_prints_awaiting_items_by_created_then_id(self):
        os.mkdir(self.intake)
        self.assertEqual(self.call(0, "list"), "awaiting-bet: none\n")  # an empty folder
        self.item("2026-12-02-gamma-item", "gamma item")  # written out of order
        self.item("2026-12-01-zulu-item", "zulu item")
        self.item("2026-12-01-alpha-item", "alpha item")
        self.item("2026-12-03-bet-item", "bet item", "bet")
        for name in ("CONTEXT.md", "2026-12-01-notes.txt", ".2026-12-01-wip.md.tmp", "2026-12-01-Upper.md"):
            self.put(self.intake / name, "no front matter\n")  # no item: each is skipped
        self.assertEqual(self.call(0, "list"), "awaiting-bet: 2026-12-01-alpha-item feature -- alpha item\n"
                         "awaiting-bet: 2026-12-01-zulu-item feature -- zulu item\n"
                         "awaiting-bet: 2026-12-02-gamma-item feature -- gamma item\n")

    def test_cannot_run_exits_2_with_nothing_on_stdout(self):
        os.chdir(self.project.tmp)  # no worktree: the profile cannot be read
        self.call(2, "list")
        os.chdir(self.project.worktree)
        self.call(2, "list", FACTORY_PLAN_HOME=os.path.join(self.project.tmp, "nowhere"))  # no plans folder
        self.item("2026-12-01-alpha-item", "alpha item")
        for name, text in (("2026-12-02-broken.md", "no front matter\n"),
                           ("2026-12-03-no-id.md", "---\ntitle: no id\n---\n")):  # a missing field, id included
            self.put(self.intake / name, text)  # each is listed after the good one
            self.assertIn(name, self.call(2, "list"))
            os.unlink(self.intake / name)


class LookupTest(Intake):
    def test_a_plan_matches_by_its_newest_file_name_or_index_title(self):
        for name in (PLAN, PLAN.replace("r1", "r3"), "PLAN-XY-14-r1-other-name.md"):
            self.put(self.plans / name, TRACKED + "\n")  # a body is never a text; r1 counts no more
        self.put(self.plans / "CONTEXT.md", TRACKED + "\n")
        self.put(self.plans / "PLAN-INDEX.md", INDEX)  # PLAN-XY-15's two-cell row gives no text
        self.assertEqual(self.call(1, "add", "feature", TRACKED),
                         "intake: tracked: plan PLAN-XY-12-r3-intake-items-script.md\n"
                         "intake: tracked: plan PLAN-XY-14-r1-other-name.md\n" + REFUSED)

    def test_a_job_folder_or_an_item_match_is_refused_and_named(self):
        self.item("2026-12-01-an-intake-items-script", TRACKED)
        for name in ("2026-12-24-intake-items-script", "2026-12-20-intake items script",
                     "2026-12-20-intake-items-script"):
            self.put(self.jobs / name / "decide.md")  # made out of order; a space makes no job
        self.put(self.plans / PLAN)
        self.assertEqual(self.call(1, "add", "feature", TRACKED),
                         "intake: tracked: plan %s\nintake: tracked: job 2026-12-20-intake-items-script\n"
                         "intake: tracked: job 2026-12-24-intake-items-script\n"
                         "intake: tracked: item 2026-12-01-an-intake-items-script\n" % PLAN + REFUSED)

    def test_one_shared_word_of_two_is_no_match(self):
        self.put(self.jobs / "2026-12-24-intake-report" / "decide.md")
        self.put(self.jobs / "2026-12-24-mirror-sync" / "decide.md")
        self.assertEqual(self.call(1, "add", "feature", "mirror"),  # a one-word title: a name holding it matches
                         "intake: tracked: job 2026-12-24-mirror-sync\n" + REFUSED)
        self.added("intake-mirror", "feature", "intake mirror")  # one shared word of two is no match

    def test_link_to_a_match_records_it_and_a_taken_id_is_refused(self):
        self.put(self.plans / PLAN)
        self.assertEqual(self.call(1, "add", "feature", TRACKED), "intake: tracked: plan %s\n" % PLAN + REFUSED)
        self.put(self.jobs / "2026-12-24-items-script" / "decide.md")  # a second match
        self.assertEqual(self.call(1, "add", "feature", TRACKED, "--link", "no-such-name").count("intake: tracked:"), 2)
        ident = self.added("an-intake-items-script", "feature", TRACKED, "--link", PLAN)  # two matches, one link
        text = (self.intake / (ident + ".md")).read_text()
        self.assertEqual(text, ITEM % (ident, "feature", TRACKED, "awaiting-bet", ident[:10], "links: %s\n" % PLAN))
        self.assertIn(ident, self.call(1, "add", "feature", TRACKED, "--link", PLAN, "--link", ident))  # taken
        self.assertEqual((self.intake / (ident + ".md")).read_text(), text)

    def test_plan_bodies_and_job_contents_are_never_read(self):
        self.put(self.plans / "PLAN-XY-12-r1-unrelated-label.md", TRACKED * 20)
        self.put(self.jobs / "2026-12-24-other-job" / "decide.md", TRACKED * 20)
        self.added("an-intake-items-script", "feature", TRACKED)
