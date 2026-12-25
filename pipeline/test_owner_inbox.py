"""pipeline/owner_inbox.py on a scratch project (test_intake.Intake): each case runs owner_inbox.main in this
process after os.chdir into the worktree, under a hermetic git environment with no FACTORY_ variable (case 7 runs
the file as a process); exit 1 a fault, exit 2 cannot run, nothing on stdout for either; the script's absence is
the red."""
import io
import os
import shlex
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_intake import ITEM, Intake  # noqa: E402

SCRIPT = Path(os.path.abspath(__file__)).with_name("owner_inbox.py")
PAGE = "owner-inbox.md"  # the owner's page, beside the plans folder
FRONT = "---\nstatus: open\ncreated: 2026-12-25\n---\n"  # four lines: the block the reader skips
KINDS, ROUTES = "bug, feature, finding, research", "fix, research, plan, decision"


class OwnerInboxTest(Intake):
    def read(self, code, *argv, **env):
        import owner_inbox  # when a case runs it: the script's absence is the red
        before, out, err = self.store(), io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env() | env, clear=True), patch("sys.stdout", out), patch("sys.stderr", err):
            got = owner_inbox.main(["owner_inbox.py"] + list(argv))
        self.assertEqual((got, out.getvalue() if code else "", bool(err.getvalue())), (code, "", bool(code)))
        self.assertEqual(self.store(), before)  # every read leaves the store byte-identical
        if code == 2:  # cannot run: one stderr line, named
            self.assertEqual((err.getvalue().startswith("owner_inbox: "), err.getvalue().count("\n")), (True, 1))
        return err.getvalue() if code else out.getvalue()

    def page(self, *lines, front=FRONT):  # the inbox page: a front matter block, then LINES from page line 5
        path = self.intake / PAGE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((front + "".join(line + "\n" for line in lines)).encode("utf-8"))
        return path

    def store(self):  # every file of the scratch store (evidence.root), the worktree and the git home aside
        top = Path(self.project.tmp)
        return {path: path.read_bytes() for name in os.listdir(top) if name not in ("project", "user-home")
                for path in (top / name).rglob("*") if path.is_file()}

    def held(self, ident, kind, title, status="awaiting-bet", extra=""):  # an item of any kind; EXTRA: its last lines
        self.put(self.intake / (ident + ".md"), ITEM % (ident, kind, title, status, ident[:10], extra))

    def test_an_add_and_a_bet_print_two_run_lines_then_nothing_waiting(self):
        self.item("2026-12-01-alpha-item", "alpha item")
        self.page("- add: bug: the owner's beta item", "- bet: 2026-12-01-alpha-item fix")
        out = self.read(0)  # exactly two run lines; an apostrophe as shlex.quote writes it
        self.assertEqual(out, "run: python3 -I pipeline/intake.py add bug 'the owner'\"'\"'s beta item'\n"
                              "run: python3 -I pipeline/intake.py bet 2026-12-01-alpha-item fix\n")
        for line in out.splitlines():  # an agent runs each printed command: intake takes it
            self.call(0, *shlex.split(line)[4:])
        self.assertEqual(self.read(0), "inbox: nothing waiting\n")

    def test_a_bad_line_is_one_fault_line_exit_1_and_nothing_on_stdout(self):
        self.item("2026-12-01-alpha-item", "alpha item")
        good = "- add: bug: the owner's beta item"  # page line 5: a fault after it still prints nothing on stdout
        for line, why in (("- add: epic: ab", "kind epic is not one of " + KINDS),  # the first defect only
                          ("- add: bu\x01g: ab", "kind bu g is not one of " + KINDS),  # a control character: a space
                          ("- add: bug: ab", "title off the grammar, or no word"),
                          ("- add: bug: café item", "title off the grammar, or no word"),
                          ("- add: bug gamma item", 'not "- add: KIND: TITLE"'),
                          ("- add:bug: delta item", 'not "- add: KIND: TITLE"'),  # no space: an add line all the same
                          ("- bet: 2026-12-01-alpha-item ship", "route ship is not one of " + ROUTES),
                          ("- bet: ../x fix", "id ../x is off the id grammar"),
                          ("- bet: 2026-12-01-a/b fix", "id 2026-12-01-a/b is off the id grammar"),
                          ("- bet: / fix", "id / is off the id grammar"),
                          ("- bet: 2026-12-01-alpha-item", 'not "- bet: ID ROUTE"'),  # one part
                          ("- bet: 2026-12-02-no-item fix", "no item 2026-12-02-no-item"),
                          ("- add: feature: the owner's beta item", "conflicts with line 5")):  # one title, two kinds
            with self.subTest(line=line):
                self.page(good, line)
                self.assertEqual(self.read(1), "owner_inbox: line 6: %s\n" % why)
        self.page(good, "- add: bug: ab", "- bet: 2026-12-02-no-item fix")
        self.assertEqual(self.read(1), "owner_inbox: line 6: title off the grammar, or no word\n"
                                       "owner_inbox: line 7: no item 2026-12-02-no-item\n")

    def test_done_ness_and_its_faults_come_from_the_items(self):
        self.held("2026-12-01-alpha-item", "bug", "alpha item", "bet", "bet: 2026-12-02\nroute: fix\n")
        self.page("- bet: 2026-12-01-alpha-item fix")
        self.assertEqual(self.read(0), "inbox: nothing waiting\n")
        self.page("- bet: 2026-12-01-alpha-item plan")
        self.assertEqual(self.read(1), "owner_inbox: line 5: 2026-12-01-alpha-item is bet as fix, not plan\n")
        self.item("2026-12-03-beta-item", "beta item")  # awaiting a bet, a feature
        self.page("- add: feature: beta item", "- bet: 2026-12-03-beta-item fix")
        self.assertEqual(self.read(0), "run: python3 -I pipeline/intake.py bet 2026-12-03-beta-item fix\n")  # add done
        self.page("- add: bug: beta item")
        self.assertEqual(self.read(1), "owner_inbox: line 5: the item titled beta item is a feature, not a bug\n")
        self.held("2026-12-04-beta-item", "bug", "beta item")  # the same title under another kind
        self.page("- add: feature: beta item")
        self.assertEqual(self.read(0), "inbox: nothing waiting\n")  # done under its own kind all the same
        self.held("2026-12-05-gamma-item", "feature", "gamma item", "bet", "bet: 2026-12-05\n")  # a bet with no route
        self.page("- bet: 2026-12-05-gamma-item research")
        self.assertEqual(self.read(0), "run: python3 -I pipeline/intake.py bet 2026-12-05-gamma-item research\n")

    def test_lines_print_in_page_order_and_only_add_and_bet_lines_are_read(self):
        self.item("2026-12-01-alpha-item", "alpha item")
        self.page("# A heading", "Prose with - add: bug: a prose item.", "* add: bug: a star item",
                  "  - add: bug: an indented item", "- answer: job: words", "- add: finding: delta item   ",
                  "- bet: 2026-12-01-alpha-item research\r", "- add: finding: delta item",
                  "- bet: 2026-12-01-alpha-item research",  # a repeat of each verb: printed once
                  front="---\nstatus: open\n- add: bug: inside the block\ncreated: 2026-12-25\n---\n")
        self.assertEqual(self.read(0), "run: python3 -I pipeline/intake.py add finding 'delta item'\n"
                                       "run: python3 -I pipeline/intake.py bet 2026-12-01-alpha-item research\n")
        self.page("- bet: 2026-12-01-alpha-item fix", "- bet: 2026-12-01-alpha-item plan")
        self.assertEqual(self.read(1), "owner_inbox: line 6: conflicts with line 5\n")
        self.page("- add: bug: never read", front="---\nstatus: open\n")  # the front matter never closes
        self.assertEqual(self.read(1), "owner_inbox: line 1: the front matter never closes\n")

    def test_a_missing_or_empty_page_prints_nothing_waiting(self):
        self.assertEqual(self.read(0), "inbox: nothing waiting\n")  # no intake folder
        os.mkdir(self.intake)
        self.assertEqual(self.read(0), "inbox: nothing waiting\n")  # no page
        self.page()
        self.assertEqual(self.read(0), "inbox: nothing waiting\n")  # front matter alone: an empty page
        self.page("- add: bug: beta item")
        self.assertEqual(self.read(0, "list"), "run: python3 -I pipeline/intake.py add bug 'beta item'\n")

    def test_cannot_run_exits_2_with_one_stderr_line(self):
        for argv in (("extra",), ("list", "extra")):
            self.assertEqual(self.read(2, *argv), "owner_inbox: usage: owner_inbox.py [list]\n")
        self.assertIn("nowhere", self.read(2, FACTORY_PLAN_HOME=os.path.join(self.project.tmp, "nowhere")))
        self.put(self.intake / "2026-12-02-broken.md", "no front matter\n")  # and no page: the items are read first
        self.assertEqual(self.read(2), "owner_inbox: the item file 2026-12-02-broken.md is malformed\n")
        os.unlink(self.intake / "2026-12-02-broken.md")
        (self.intake / PAGE).write_bytes(b"\xff\n")  # not UTF-8
        self.read(2)
        os.chdir(self.project.tmp)  # outside a worktree: the profile cannot be read
        self.read(2)
        os.chdir(self.project.worktree)

    def test_the_file_runs_as_a_command_and_starts_no_command_of_its_own(self):
        source = SCRIPT.read_text()
        self.assertEqual((stat.S_IMODE(SCRIPT.stat().st_mode) & 0o111, source[:2]), (0o111, "#!"))
        for word in ("PLAN-SF", "subprocess", "os.system", "intake.main"):  # no plan id; no command; never the writer
            self.assertNotIn(word, source)
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT)], env=self.env(), capture_output=True, text=True,
                              check=False, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual((done.returncode, done.stderr, done.stdout), (0, "", "inbox: nothing waiting\n"))


if __name__ == "__main__":
    unittest.main()
