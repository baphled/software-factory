"""Specs for checks/live_deliveries.py (REQ-FP-01): every attempt gets one state from its records alone; the command
prints the open and live ones, exit 1 when it prints any, and exits 2 when it cannot judge. `states` runs in this
process on a scratch project whose profile names records other than the defaults; `main` and the file as a command run
on it. The module is imported inside each case, so a base that lacks it is red."""
import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "checks"))

import profile  # noqa: E402
from test_plans_install import Project, git_env, set_key  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "pipeline", "checks", "live_deliveries.py")
RECORDS = {"packet_file": "p.json", "plan_approval_file": "a.json", "delivery_file": "d.json"}  # not the defaults
R1, SHA = "PLAN-SF-001-r1-feature-x.md", "a" * 64
PACKET, ESCAPED = "PLAN-SF-001/WM1", "PLAN-SF-001/WM\\u001b1"  # the fixture packet; one holding ESC, as printed
LINE = "%s\t%s\t%s\t%s\t%s\n"  # a printed line: STATE, SLUG, PACKET_ID, PLAN_FILE, PLAN_SHA256
USAGE = "live_deliveries: usage: live_deliveries.py [--worktree DIR]\n"


def touch(path):
    open(path, "wb").close()  # an empty regular file


def held(folder):
    """{path: (lstat mode, bytes)} of every entry under FOLDER, a folder's bytes None: what a run leaves as it was."""
    return {path: (os.lstat(path).st_mode, open(path, "rb").read() if os.path.isfile(path) else None)
            for base, dirs, names in os.walk(folder) for path in (os.path.join(base, name) for name in dirs + names)}


class LiveDeliveries(unittest.TestCase):
    """One scratch project per case: its attempts folder is the case's folder, named as its profile says."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        text = self.project.profile_text()
        for key, value in RECORDS.items():
            text = set_key(text, "records", key, value)
        self.project.reprofile(text)
        evidence = profile.load(self.project.worktree, self.project.home)["evidence"]
        self.folder = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["attempts"])

    def attempt(self, slug, approval=False, delivery=False, closed=False, packet_id=PACKET, sha=SHA, raw=None):
        """An attempt folder of SLUG: a packet record (RAW, else one citing R1 at SHA for PACKET_ID; its plan_ref is
        text, never a path) and, as asked, the approval, the delivery record and closed.md. Its folder."""
        folder = os.path.join(self.folder, slug)
        os.makedirs(folder)
        record = {"packet_id": packet_id, "plan_ref": "local:/x/Knowledge/Plans/" + R1, "plan_sha256": sha}
        files = {RECORDS["packet_file"]: raw if raw is not None else json.dumps(record).encode("utf-8")}
        files.update({name: b"{}" for on, name in ((approval, RECORDS["plan_approval_file"]),
                                                   (delivery, RECORDS["delivery_file"]), (closed, "closed.md")) if on})
        for name, content in files.items():
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(content)
        return folder

    def states(self):
        """[(state, slug)] of the case's folder."""
        import live_deliveries
        return [row[:2] for row in live_deliveries.states(self.folder, RECORDS)[0]]

    def main(self, *args):
        """`main` in this process on the project's worktree: (exit, stdout, stderr)."""
        import live_deliveries
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FACTORY_HOME": self.project.home}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = live_deliveries.main(["--worktree", self.project.worktree, *args])
        return code, out.getvalue(), err.getvalue()

    def cannot(self, *names):
        """`main` exits 2 with one stderr line naming NAMES, nothing on stdout."""
        code, out, err = self.main()
        self.assertEqual((code, out, err.count("\n"), [name in err for name in names]), (2, "", 1, [True] * len(names)), err)

    def command(self, *args):
        """The file as a command, `python3 -I -B`: the completed run."""
        env = dict(git_env(self.project.user_home), FACTORY_HOME=self.project.home)
        return subprocess.run([sys.executable, "-I", "-B", CHECK, *args], env=env, capture_output=True, text=True,
                              check=False)

    def test_four_states_and_the_lines_of_the_open_and_live(self):
        import live_deliveries
        self.attempt("1-open")
        self.attempt("2-live", approval=True)
        self.attempt("3-merged", approval=True, delivery=True)
        self.attempt("4-closed", approval=True, closed=True)
        self.attempt("5-both", approval=True, delivery=True, closed=True)
        self.attempt("6-default-name")  # a plan-approval.json beside a record of the fixture names is not the approval
        touch(os.path.join(self.folder, "6-default-name", "plan-approval.json"))
        self.attempt("7-escape", approval=True, packet_id="PLAN-SF-001/WM\x1b1")
        found, skipped = live_deliveries.states(self.folder, RECORDS)
        self.assertEqual((skipped, found[1][2:5]), ([], (PACKET, R1, SHA)))
        self.assertEqual([(row[0], row[1], row[5]) for row in found],
                         [("open", "1-open", False), ("live", "2-live", True), ("merged", "3-merged", True),
                          ("closed", "4-closed", True), ("merged", "5-both", True), ("open", "6-default-name", False),
                          ("live", "7-escape", True)])
        self.assertEqual(self.main(), (1, "".join(LINE % row for row in (("open", "1-open", PACKET, R1, SHA),
                                                                       ("live", "2-live", PACKET, R1, SHA),
                                                                       ("open", "6-default-name", PACKET, R1, SHA),
                                                                       ("live", "7-escape", ESCAPED, R1, SHA))), ""))

    def test_merged_or_closed_stops_being_live_and_age_never_does(self):
        import live_deliveries
        folder = self.attempt("live", approval=True)
        back = time.time() - 30 * 86400
        for name in os.listdir(folder):
            os.utime(os.path.join(folder, name), (back, back))
        self.assertEqual(self.states(), [("live", "live")])  # no state reads a time
        touch(os.path.join(folder, RECORDS["delivery_file"]))
        self.assertEqual(self.states(), [("merged", "live")])
        os.remove(os.path.join(folder, RECORDS["delivery_file"]))
        touch(os.path.join(folder, "closed.md"))
        self.assertEqual(self.states(), [("closed", "live")])

    def test_no_folder_is_no_attempt_and_one_that_cannot_be_listed_cannot_judge(self):
        import live_deliveries
        none = (([], []), (0, "", ""))
        self.assertEqual((live_deliveries.states(self.folder, RECORDS), self.main()), none)  # missing
        os.makedirs(self.folder)
        self.assertEqual((live_deliveries.states(self.folder, RECORDS), self.main()), none)  # empty
        os.rmdir(self.folder)
        touch(self.folder)  # a regular file in the attempts folder's place
        with self.assertRaisesRegex(live_deliveries.Cannot, re.escape(self.folder)):
            live_deliveries.states(self.folder, RECORDS)
        self.cannot(self.folder)

    def test_a_bad_packet_record_cannot_judge_and_a_folder_without_one_is_skipped(self):
        import live_deliveries
        for raw in (b"{not json", b"[1]", b'{"packet_id": "PLAN-SF-001/WM1", "pad": "' + b"x" * (70 * 1024) + b'"}'):
            with self.subTest(raw=raw[:14]):
                shutil.rmtree(self.folder, True)
                self.attempt("bad", approval=True, raw=raw)
                self.cannot("bad")
        shutil.rmtree(self.folder, True)
        os.makedirs(os.path.join(self.folder, "2026-12-25-release-1"))  # a release's folder holds no packet record
        touch(os.path.join(self.folder, "notes.txt"))  # a plain file
        self.assertEqual((live_deliveries.states(self.folder, RECORDS), self.main()), (([], []), (0, "", "")))

    def test_a_symlink_is_never_followed(self):
        import live_deliveries
        elsewhere = os.path.join(self.project.tmp, "elsewhere")
        shutil.move(self.attempt("real", approval=True), elsewhere)
        os.symlink(elsewhere, os.path.join(self.folder, "linked"))  # a symlinked attempt folder
        self.attempt("a..b", approval=True)  # holding a live record: skipped all the same
        self.assertEqual(live_deliveries.states(self.folder, RECORDS), ([], ["a..b", "linked"]))
        self.assertEqual(self.main(), (0, "", "live_deliveries: skipped a..b\nlive_deliveries: skipped linked\n"))
        for name in (*RECORDS.values(), "closed.md"):
            with self.subTest(name=name):
                shutil.rmtree(self.folder, True)
                link = os.path.join(self.attempt("linked-record", approval=True), name)
                os.path.lexists(link) and os.remove(link)
                os.symlink(os.path.join(elsewhere, RECORDS["packet_file"]), link)  # to a regular file: never followed
                self.cannot("linked-record", name)

    def test_the_file_runs_as_a_command_writes_nothing_and_says_usage_once(self):
        self.attempt("live", approval=True)
        self.assertEqual((os.stat(CHECK).st_mode & 0o111, open(CHECK, "rb").read(2)), (0o111, b"#!"))
        before = held(self.folder)
        run = self.command("--worktree", self.project.worktree)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (1, LINE % ("live", "live", PACKET, R1, SHA), ""))
        self.assertEqual(held(self.folder), before)
        for args in (["--bogus"], ["--worktree"], [self.project.worktree], ["--worktree", self.project.worktree, "x"]):
            with self.subTest(args=args):
                run = self.command(*args)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (2, "", USAGE))


if __name__ == "__main__":
    unittest.main()
