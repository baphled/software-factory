"""pipeline/decision_match.py on a scratch Decisions folder: pages and entries read in order, what counts and why not,
which entries name an item by id, the doubt phrases, unreadable input and edges. The module's absence is the red."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FM = "---\nstatus: active\n---\n"
Y = '\nOwner: "y"'  # one quoted owner line
NW = "no owner's words quoted"
B = FM + ("preamble\x0c1. **Ghost**\n1. **One**\n   - Owner's words: \"yes\"\n2. **Two**\n   - Superseded by: 3\n"
          "## Later (26 December)" + Y + "\n1. **Again**\nOwner: \"ok\"\n"
          "- **Third shape (26 December).** Owner: \"fine\"")


class DecisionMatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dir = self.root / "Decisions"
        self.dir.mkdir()

    def mod(self):
        import decision_match  # when a case runs it: the module's absence is the red
        return decision_match

    def page(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def entry(self, text):
        return self.mod().Entry("p.md", "n", text, True, None)

    def test_a_pages_by_name_then_entries_in_file_order_whatever_the_order_written(self):
        self.page("b.md", B)
        self.page("a.md", FM + "## First\nOwner: \"x\"")
        real = os.listdir
        with patch("os.listdir", lambda p: sorted(real(p), reverse=True)):  # the file system's order is not the rule
            got = self.mod().entries(self.dir)
        self.assertEqual([(e.page, e.name, e.why_not) for e in got], [
            ("a.md", '"First"', None), ("b.md", "entry 1, line 5", None), ("b.md", "entry 2, line 7", "superseded"),
            ("b.md", '"Later (26 December)"', None), ("b.md", "entry 1, line 11", None),
            ("b.md", '"Third shape (26 December)"', None)])
        self.assertEqual([e.counts for e in got], [True, True, False, True, True, True])
        self.assertEqual([got[i].text for i in (2, 4, 5)],  # a heading and a bullet each end the entry above them
                         ["2. **Two**\n   - Superseded by: 3", '1. **Again**\nOwner: "ok"',
                          '- **Third shape (26 December).** Owner: "fine"'])
        self.assertNotIn("preamble", "".join(e.text for e in got))

    def test_b_what_counts_and_which_files_are_read(self):
        text, expect = FM, []
        for body, why in (
                ("**Proposed: x**" + Y, "proposed"), ("**Plain**\n   - Status: proposed", "proposed"),
                ("**Applied**" + Y + "\nApplied: x.md (proposed)", None), ("**Bare**\nOwner's words: none", NW),
                ("**Agent**\n   - Owner's words: none. An agent decision (\"Findings go to intake\")", NW),
                ("**Quoted**\nOwner's words: none quoted; the job records that \"the owner archived it\"", NW),
                ("**Pointer**\n- Owner's words: the same answer as entry 1", NW),
                ("**Low proposed**" + Y + "\nsuperseded by: 9", "superseded"), ("**Unproposed**" + Y, None),
                ("**Proposedly**\n- Owner's words: nonetheless \"y\"", None),
                ("**Mentions**" + Y + "\nsee Owner's words: none above\nStatus: accepted\nnot superseded by a plan\n"
                 "   - **Bold bullet**\n- plain bullet\n### Sub\n1. a plain line\n1x **not an entry**", None),
                ('**Quote only**\nthe record says "go"', NW),
                ("**Plain status**" + Y + "\nStatus: proposed", "proposed")):
            expect.append(("p.md", "entry %d, line %d" % (len(expect) + 1, text.count("\n") + 1), why))
            text += "%d. %s\n" % (len(expect), body)
        self.page("p.md", text)
        off, first = "its page is not active", []
        draft = "---\nstatus: draft\n---\n"
        for name, head in (("act", "---\nstatus: active soon\n---\n"), ("bare", "# T\nstatus: active\n---\n"),
                           ("open", "---\nstatus: active\n"), ("draft", draft), ("late", draft + "status: active\n")):
            self.page(name + ".md", head + "1. **A**" + Y + "\n2. **B**\nplain\n3. **C**\nSuperseded by: 1")
            n = head.count("\n") + 1
            first += [(name + ".md", "entry %d, line %d" % (k + 1, n + 2 * k), why)
                      for k, why in enumerate((off, NW, "superseded"))]
        for skipped in ("CONTEXT.md", "register.md", "notes.txt"):
            self.page(skipped, FM + "1. **A**" + Y)
        (self.dir / "x.md").mkdir()
        (self.root / "outside.md").write_text(FM + "1. **A**" + Y)
        (self.dir / "link.md").symlink_to(self.root / "outside.md")
        self.assertEqual([(e.page, e.name, e.why_not) for e in self.mod().entries(self.dir)], sorted(first) + expect)

    def test_c_naming_is_by_whole_id_or_its_long_part_and_once(self):
        d, ident = self.mod(), "2026-12-26-alpha-beta-gamma"
        yes = [self.entry("Intake: %s." % ident), self.entry("the finding alpha-beta-gamma"),
               self.entry("Intake: %s\nlater: alpha-beta-gamma" % ident)]
        no = [self.entry(t) for t in ("alpha-beta-gamma-delta", "alpha beta gamma", "x" + ident, ident + "-delta",
                                      "Alpha-Beta-Gamma", *(c + "alpha-beta-gamma" for c in "x9"),
                                      *("alpha-beta-gamma" + c for c in "x9"))]
        self.assertEqual(d.naming(yes + no, ident), yes)
        self.assertEqual(d.naming(yes, ""), [])
        for odd in ("abc-def-ghi-jkl-mno", "2026-1-26-alpha-beta-gamma", "2026-12-6-alpha-beta-gamma",
                    "2026-12-26alpha-beta-gamma-delta", "x" + ident):  # no date to cut: no part
            self.assertEqual(d.naming([self.entry("x " + odd[11:])], odd), [])
        dotted = "2026-12-26-alpha.beta-gamma-delta"  # a regex character in an id is text
        yes = ["Intake: " + dotted, "see alpha.beta-gamma-delta"]
        no = ["alphaxbeta-gamma-delta", "2026-12-26-alphaxbeta-gamma-delta"]
        self.assertEqual(d.naming([self.entry(t) for t in yes + no], dotted), [self.entry(t) for t in yes])
        short = ("specs/merge-queue/README.md", "Intake: 2026-12-26-merge-queue")
        self.assertEqual(d.naming([self.entry(t) for t in short], "2026-12-26-merge-queue"), [self.entry(short[1])])

    def test_d_doubt_is_the_first_listed_phrase_held_whole(self):
        d = self.mod()
        self.assertEqual(d.doubt(self.entry("Direction, not yet a plan")), "not yet")
        self.assertEqual(d.doubt(self.entry("went to\n  intake: x")), "went to intake")
        self.assertEqual([d.doubt(self.entry(t)) for t in ("reconsider", "directions", "")], [None] * 3)
        phrases = ("not bet", "not yet", "stays awaiting", "direction", "on hold", "exploration", "consider",
                   "none adopted", "parked", "until weighed", "went to intake")
        self.assertEqual(d.PHRASES, phrases)
        for phrase in phrases:
            self.assertEqual(d.doubt(self.entry("x " + phrase.upper())), phrase)

    def unreadable(self):
        with self.assertRaises(self.mod().Unreadable) as raised:
            self.mod().entries(self.dir)
        return str(raised.exception)

    def test_e_unreadable_input_raises_naming_it_and_a_missing_folder_is_none(self):
        self.assertEqual(self.mod().entries(self.root / "nope"), [])
        self.page("a.md", FM + "## First" + Y)
        (self.dir / "bad.md").write_bytes(b"\xff")
        self.page("a-lock.md", FM)  # sorts before bad.md, so it is the page met first once it is mode 0
        self.assertEqual(self.unreadable(), "the decision page bad.md")
        if os.geteuid() == 0:
            self.skipTest("root reads a mode 0 page and folder")
        (self.dir / "a-lock.md").chmod(0)
        self.assertEqual(self.unreadable(), "the decision page a-lock.md")
        self.dir.chmod(0)
        self.addCleanup(self.dir.chmod, 0o700)
        self.assertEqual(self.unreadable(), "the decision folder %s" % self.dir)

    def test_f_edges_of_a_page_and_a_name(self):
        self.page("empty.md", "")
        self.page("end.md", FM + "## Z\nOwner: \"q\"\nlast line")
        self.page("long.md", FM + "## " + "x" * 200 + "\nOwner: \"q\"")
        self.page("tab.md", FM + "## A\tB.\nOwner: \"q\"\n- **No dot** x")
        got = self.mod().entries(self.dir)
        self.assertEqual([e.name for e in got], ['"Z"', '"%s"' % ("x" * 80), '"A B."', '"No dot"'])
        self.assertTrue(got[0].text.endswith("\nlast line"))


if __name__ == "__main__":
    unittest.main()
