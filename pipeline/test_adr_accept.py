"""adr_accept.py: a design review's saved ACCEPT sets one numbered store ADR to accepted."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import adr_accept  # noqa: E402

T = 1798673400 * 10**9  # 2026-12-30 23:30:00 UTC, the session's time: near midnight, so only UTC gives DAY
DAY, OLD, NEW = "2026-12-30", "review: design review dr1 2026-12-25, stays proposed (a)\n", "review: design review 2026-12-30, ACCEPT (jobs/x-design.out)\n"
ADR = ("---\nadr: ADR-0003\nstatus: proposed\n" + OLD + "updated: 2026-12-25\nadrs: 1\nstatuses: 1\nreviewer: me\nupdatedby: me\n---\n# ADR-0003: x\n\n* Status: proposed\n"
       "* Deciders: mé\n\n## Context\n\n* Status: proposed (a later bullet is not the status)\nadr: b\nstatus: b\nreview: b\nupdated: b\n")
DONE = (ADR.replace("status: proposed\n", "status: accepted\n", 1).replace(OLD, NEW).replace("2026-12-25\n", DAY + "\n", 1)
        .replace("* Status: proposed\n*", "* Status: accepted\n*", 1))


class Accept(unittest.TestCase):
    def setUp(self):
        self.store = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.store)
        self.folder = os.path.join(self.store, "evidence", "Knowledge", "ADRs")
        self.file = self.adr()
        self.reply = self.saved("ADR-0003: ACCEPT\n")
        self.gone = self.reply.replace("x-", "gone-")

    def adr(self, text=ADR, folder=None):
        os.makedirs(folder or self.folder, exist_ok=True)
        path = os.path.join(folder or self.folder, "0003-x.md")
        with open(path, "wb") as handle:
            handle.write(text if isinstance(text, bytes) else text.encode())
        os.chmod(path, 0o640)
        return path

    def saved(self, text, folder=None, stem="x-design"):
        out = os.path.join(folder or os.path.join(self.store, "jobs"), stem + ".out")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        for path, ns, data in ((out, T - 1, text), (out[:-4] + ".session", T, "abc-123\n")):
            with open(path, "wb") as handle:
                handle.write(data if isinstance(data, bytes) else data.encode())
            os.utime(path, ns=(ns, ns))
        return out

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return adr_accept.main(list(argv)), out.getvalue(), err.getvalue()

    def read(self, path=None):
        with open(path or self.file, "rb") as handle:
            return handle.read()

    def unchanged(self):
        self.assertEqual((sorted(os.listdir(self.folder)), self.read()), (["0003-x.md"], ADR.encode()))

    def test_accept_writes_the_four_lines_keeps_every_other_byte_and_the_mode(self):
        code, out, err = self.run_main(self.file, self.reply)
        self.assertEqual((code, err, self.read(), out.count("\n"), "ADR-0003" in out, "ADRs/INDEX.md was not changed" in out,
                          os.stat(self.file).st_mode & 0o777, os.listdir(self.folder)),
                         (0, "", DONE.encode(), 1, True, True, 0o640, ["0003-x.md"]))
        done = subprocess.run([sys.executable, "-I", os.path.join(HERE, "adr_accept.py"), os.path.basename(self.adr()),
                               os.path.relpath(self.reply, self.folder)], capture_output=True, text=True, check=False, cwd=self.folder)
        self.assertEqual((done.returncode, done.stderr, self.read()), (0, "", DONE.encode()))

    def test_the_path_is_absolute_outside_the_store_and_absent_lines_are_not_made(self):
        self.addCleanup(shutil.rmtree, self.store + "-far dir")
        far = self.saved("ADR-0003: ACCEPT\n", self.store + "-far dir")
        for label, text, reply, want in (
                ("outside", ADR, far, DONE.replace("(jobs/x-design.out)", "(%s)" % far)),
                ("no bullet", ADR.replace("* Status: proposed\n", ""), self.reply, DONE.replace("* Status: accepted\n", "")),
                ("no review", ADR.replace(OLD, ""), self.reply, DONE.replace(NEW, "").replace("ed\nu", "ed\n" + NEW + "u")),
                ("no updated", ADR.replace("updated: 2026-12-25\n", ""), self.reply, DONE.replace("updated: " + DAY + "\n", ""))):
            with self.subTest(label):
                self.adr(text)
                self.assertEqual((self.run_main(self.file, reply)[0], self.read()), (0, want.encode()))

    def test_every_refusal_is_one_stderr_line_and_writes_nothing(self):
        link, txt = os.path.join(self.store, "link.md"), shutil.copy(self.file, os.path.join(self.store, "a.txt"))
        os.symlink(self.file, link)
        stays, bad = self.saved("ADR-0003: STAYS PROPOSED\n", stem="s-design"), self.saved(b"\xff", stem="b-design")
        ctl = [("control %r" % c, ADR, 2, "control character", [None, self.reply + c]) for c in "\n\x1f\x7f\x00"]
        adr = [("adr " + v, ADR.replace("ADR-0003", v), 2, "neither none nor ADR-NNNN", None) for v in ("ADR-12", "ADR-00031", "ADR-abcd", "adr-0003", "nonex")]
        front = [(l, ADR.replace(a, b, 1), 2, "front matter", None) for l, a, b in (("no front matter", ADR, "# x\n"), ("no adr", "adr: ADR-0003\n", ""),
                 ("two adrs", "updated:", "adr: ADR-0003\nupdated:"), ("no status", "status: proposed\n", ""), ("two statuses", "updated:", "status: x\nupdated:"),
                 ("unclosed", "---\n# ADR", "# ADR"), ("text first", "---\nadr", "x\nadr"))]
        other = [("status " + v, ADR.replace("proposed\n", v + "\n", 1), 1, "not proposed", [None, self.gone]) for v in ("rejected", "deprecated")]
        for label, text, code, said, argv in ctl + adr + front + other + [
                ("no file", ADR, 1, "is missing", [None, self.gone]), ("link", ADR, 2, "not a regular .md file", [link, self.reply]),
                ("in:docs/adr", ADR, 1, "named ADRs", None), ("in:ADRs2", ADR, 1, "named ADRs", None), ("txt", ADR, 2, "not a regular .md file", [txt, self.reply]),
                ("none", ADR.replace("ADR-0003\n", "none\n"), 1, "no number", [None, self.gone]), ("another number", ADR.replace("ADR-0003", "ADR-0004"), 1, "no line for ADR-0004", None),
                ("rejected and none", ADR.replace("ADR-0003\n", "none\n", 1).replace("proposed\n", "rejected\n", 1), 1, "not proposed", [None, self.gone]),
                ("two reviews", ADR.replace("updated:", "review: x\nupdated:", 1), 1, "more than one review:", [None, self.gone]),
                ("two bullets, no file", ADR.replace("\n## Context", "* Status: x\n## Context"), 1, "Status bullets", [None, self.gone]),
                ("utf-8", ADR.encode() + b"\xff", 2, "utf-8", None), ("cr", ADR.replace("\n", "\r\n", 1), 2, "carriage", None),
                ("missing ADR", ADR, 2, "No such file", [os.path.join(self.folder, "nope.md"), self.reply]),
                ("stays", ADR, 1, "not ACCEPT", [None, stays]), ("reply utf-8", ADR, 2, "utf-8", [None, bad]),
                ("one argument", ADR, 2, "usage", [None]), ("three arguments", ADR, 2, "usage", [None, self.reply, "x"])]:
            with self.subTest(label):
                path = self.adr(text, os.path.join(self.store, label[3:]) if label.startswith("in:") else None)
                got = self.run_main(*[path if arg is None else arg for arg in argv or [None, self.reply]])
                self.assertEqual((got[0], got[1], got[2].count("\n"), said in got[2] and got[2].startswith("adr_accept.py: "), self.read(path)), (code, "", 1, True, text if isinstance(text, bytes) else text.encode()))

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_an_unwritable_folder_is_exit_2_with_no_temporary_file(self):
        os.chmod(self.folder, 0o500)
        self.addCleanup(os.chmod, self.folder, 0o700)
        code, out, err = self.run_main(self.file, self.reply)
        self.assertEqual((code, out, err.count("\n")), (2, "", 1))
        self.unchanged()

    def test_a_failing_rename_or_an_interrupt_leaves_no_temporary_file_and_the_bytes(self):
        with mock.patch.object(adr_accept.os, "replace", side_effect=OSError(5, "disk on fire")) as rename:
            code, out, err = self.run_main(self.file, self.reply)
        self.assertEqual((code, out, "disk on fire" in err, os.path.dirname(rename.call_args[0][0])), (2, "", True, self.folder))
        self.unchanged()
        with mock.patch.object(adr_accept.os, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            adr_accept.main([self.file, self.reply])
        self.unchanged()

    def test_a_second_run_and_an_accepted_adr_are_exit_0_without_reading_the_reply(self):
        self.assertEqual(self.run_main(self.file, self.reply)[0], 0)
        for text in (DONE, ADR.replace("status: proposed", "status: ACCEPTED")):
            self.adr(text)
            code, out, err = self.run_main(self.file, self.gone)
            self.assertEqual((code, err, "already accepted; ADRs/INDEX.md was not changed" in out, self.read()), (0, "", True, text.encode()))


if __name__ == "__main__":
    unittest.main()
