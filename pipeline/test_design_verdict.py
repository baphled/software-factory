"""checks/design_verdict.py: whether one saved design-review reply (`W/SLUG-design.out`, its `.session` and any
`.exit`) is a finished turn that ends its lines for one KEY with ACCEPT. Run as
`python3 -B -m unittest discover -s pipeline -p test_design_verdict.py`."""
import calendar
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "checks"))

import delivery_status  # noqa: E402
import design_verdict  # noqa: E402

T = calendar.timegm((2026, 12, 30, 23, 30, 0)) * 10**9  # the session's time: near midnight, so only UTC gives DAY
DAY, KEY, OK = "2026-12-30", "ADR-0003", "ADR-0003: ACCEPT\n"
LATER = "**ADR-0003: STAYS PROPOSED** (the draft's text is not)\n"


class Saved(unittest.TestCase):
    def setUp(self):
        self.dir, self.other = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(shutil.rmtree, self.other)

    def turn(self, text=OK, session="abc-123\n", out=T - 1, stem="x-design", exit_at=None, kind="file", of="out"):
        """A saved turn in an empty folder (None leaves a file out; the file OF is a link when KIND is `link`)."""
        shutil.rmtree(self.dir)
        os.mkdir(self.dir)
        for ext, content, ns in (("out", text, out), ("session", session, T), ("exit", "0\n", exit_at)):
            if content is None or ns is None:
                continue
            real, path = os.path.join(self.other, "%s.%s" % (stem, ext)), os.path.join(self.dir, "%s.%s" % (stem, ext))
            with open(real, "wb") as handle:
                handle.write(content if isinstance(content, bytes) else content.encode("utf-8"))
            os.utime(real, ns=(ns, ns))
            (os.symlink if kind == "link" and of == ext else shutil.copy2)(real, path)
        return os.path.join(self.dir, stem + ".out")

    def refused(self, reply, said, key=KEY):
        with self.assertRaises(design_verdict.Refused) as caught:
            design_verdict.accepted(reply, key)
        self.assertIn(said, str(caught.exception))
        self.assertNotIn("\n", str(caught.exception))

    def test_positives(self):
        for label, text, key, kw in [
                ("bold ACCEPT, session after the reply", "**ADR-0003: ACCEPT**\n", KEY, {}),
                ("session at the reply's exact time", OK, KEY, {"out": T}),
                ("note in brackets", "ADR-0003: ACCEPT (owner quote, 23 December)\n", KEY, {}),
                ("bold ACCEPT then a note", "**ADR-0003: ACCEPT** (owner quote)\n", KEY, {}),
                ("old .exit, later good turn", OK, KEY, {"exit_at": T - 9}),
                ("CRLF line ends", "ADR-0003: ACCEPT\r\n", KEY, {}),
                ("a draft's file name", "draft-status-from-records: ACCEPT\n", "draft-status-from-records", {}),
                ("the reverse order", LATER + "**ADR-0003: ACCEPT**\n", KEY, {})]:
            with self.subTest(label):
                self.assertEqual(design_verdict.accepted(self.turn(text, **kw), key), DAY)

    def test_verdict_line(self):
        for label, text, said in [
                ("ACCEPT then STAYS PROPOSED", OK + LATER, "STAYS"),
                ("ACCEPT then a heading", OK + "## ADR-0003: notes\n", "notes"),
                ("another KEY's ACCEPT", "ADR-0004: ACCEPT\n", "no line for ADR-0003"),
                ("a longer number", "ADR-00031: ACCEPT\n", "no line for ADR-0003"),
                ("ACCEPTED", "ADR-0003: ACCEPTED\n", "ACCEPTED"),
                ("lower case", "ADR-0003: accept\n", "accept"),
                ("ACCEPT with a condition", "ADR-0003: ACCEPT once the redraft lands\n", "once the redraft"),
                ("ACCEPT turned round", "ADR-0003: ACCEPT is not warranted\n", "is not warranted"),
                ("ACCEPT then a full stop", "ADR-0003: ACCEPT.\n", "ACCEPT."),
                ("an empty reply", "", "no line for ADR-0003"),
                ("a line split by a form feed", "ADR-0003: STAYS PROPOSED\x0cADR-0003: ACCEPT\n", "STAYS")]:
            with self.subTest(label):
                self.refused(self.turn(text), said)

    def test_saved_files(self):
        for label, kw, said in [
                ("a missing reply", {"text": None}, "missing"),
                ("a missing session", {"session": None}, ".session"),
                ("a newer reply (stopped turn)", {"out": T + 1}, "stopped"),
                ("a newer .exit (stopped turn)", {"exit_at": T + 1}, "stopped"),
                ("a link as the reply", {"kind": "link"}, "regular file"),
                ("a link as the session", {"kind": "link", "of": "session"}, "regular file"),
                ("a link as the .exit", {"exit_at": T - 9, "kind": "link", "of": "exit"}, "regular file"),
                ("a two-line session", {"session": "abc\ndef\n"}, "one line"),
                ("two newlines ending the session", {"session": "abc\n\n"}, "one line"),
                ("a session with a space", {"session": "abc def\n"}, "one line"),
                ("a reply named -plan-review.out", {"stem": "x-plan-review"}, "-design.out"),
                ("a reply named x-plan-design.out", {"stem": "x-plan-design"}, "-plan-design.out")]:
            with self.subTest(label):
                self.refused(self.turn(**kw), said)

    def test_unreadable_reply(self):
        for label, kw in [("a reply that is not UTF-8", {"text": b"\xff\xfe ADR-0003: ACCEPT\n"}),
                          ("a session that is not UTF-8", {"session": b"\xff\xfe\n"})]:
            with self.subTest(label), self.assertRaises(ValueError):
                design_verdict.accepted(self.turn(**kw), KEY)
        with self.subTest("an empty KEY"), self.assertRaises(ValueError):
            design_verdict.accepted(self.turn(": ACCEPT\n"), "")

    def test_saved_names_are_never_a_delivery_review(self):
        slug = "2026-12-30-design-review-adrs"
        self.assertIsNone(delivery_status.glue([]).match(slug + "-design.out"))
        self.assertEqual(delivery_status.stage(self.dir, slug, {slug + "-design.session": 1}, "", "")[0],
                         delivery_status.CLOSED)
