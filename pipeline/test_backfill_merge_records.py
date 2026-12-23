"""Specs for backfill_merge_records.py on the merged-records fixture: a dry run's lines, what --write writes, the exits."""
import contextlib
import io
import os
import pathlib
import subprocess
import unittest
from unittest import mock

from test_merged_records import FIVE, Fixture, NONE, files  # noqa: E402  (its import puts the pipeline and its checks on sys.path)

import backfill_merge_records  # noqa: E402
import record_merge  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backfill_merge_records.py")
M = "PLAN-SF-001/M%d"  # a packet id as the answer prints it


def line(word, n, commit="", tail=""):
    """`<word>: PLAN-SF-001/M<n> pull request <n>[ <commit>]<tail>`: most lines the backfill prints."""
    return "%s: %s pull request %d%s%s" % (word, M % n, n, " " + commit if commit else "", tail)


class Backfill(Fixture):
    TEXT = FIVE

    def backfill(self, *extra):  # (exit, stdout lines, stderr lines) of the backfill, as CI runs the pipeline
        return self.tool(SCRIPT, "--jobs", self.jobs, *extra)

    def job(self, name, *ids):  # a job folder whose first line names the packets of IDS (their numbers); no landed file
        os.makedirs(os.path.join(self.jobs, name))
        pathlib.Path(self.jobs, name, "decide.md").write_text(" and ".join("PLAN-SF-001 packet M%d" % n for n in ids) + ": a job\n")

    def store(self):  # every byte of the store and of the jobs folder
        return {path: pathlib.Path(path).read_bytes() for path in files(os.path.dirname(self.project.evidence_dir("plans")), self.jobs)}

    def test_a_dry_run_names_each_packet_with_its_target_and_write_writes_each_in_the_check_s_order(self):
        commits = [self.merge("feat: p (PLAN-SF-001 M%d) (#%d)" % (n, n)) for n in (1, 2, 3)]  # the check names 3, 2, 1
        self.project.deliver("first-thing", M % 1, with_delivery=False)
        self.job("j1", 1)  # M1: an attempt and a job; M2: a job alone; M3: an attempt alone
        self.job("j2", 2)
        self.project.deliver("third-thing", M % 3, with_delivery=False)
        before = self.store()
        self.assertEqual(self.backfill(), (0, [line("would write", 3, commits[2], " slug third-thing"), line("would write", 2, commits[1], " job j2"),
                                         line("would write", 1, commits[0], " slug first-thing")], []))
        self.assertEqual(self.store(), before)  # the dry run leaves every byte of the store and the jobs folder as it was
        self.assertEqual(self.backfill("--write"), (0, ["delivery %s %s" % (M % 3, commits[2]), line("written", 3, commits[2]),
                                         "landed j2 pull request 2 " + commits[1], line("written", 2, commits[1]), "delivery %s %s" % (M % 1, commits[0]),
                                         "landed j1 pull request 1 " + commits[0], line("written", 1, commits[0])], []))
        self.assertEqual((self.backfill("--write"), self.check()), ((0, ["backfill: nothing to write"], []), (0, [NONE % 3], [])))

    def test_a_packet_with_two_merged_pull_requests_is_ambiguous_until_its_pair_is_named_and_an_unlisted_pair_is_not_missing(self):
        first, second = (self.merge("feat: p (PLAN-SF-001 M1) (#%d)" % n) for n in (1, 2))
        self.project.deliver("first-thing", M % 1, with_delivery=False)
        self.job("j1", 1)
        pair, before = ("--packet", "plan-sf-001/m1", "--pr", "1"), self.store()  # the pair in any case
        ambiguous, notmissing = "ambiguous: %s pull request 2 %s; pull request 1 %s" % (M % 1, second, first), "backfill: not missing: %s pull request %d"
        self.assertEqual(self.backfill(), (0, [ambiguous], []))
        self.assertEqual(self.backfill(*pair), (0, [line("would write", 1, first, " slug first-thing")], []))
        self.assertEqual((self.backfill("--write"), self.backfill("--write", "--packet", M % 1, "--pr", "9")),
                         ((1, [ambiguous], []), (1, [], [notmissing % (M % 1, 9)])))
        self.assertEqual(self.store(), before)  # four runs and nothing written
        self.assertEqual(self.backfill("--write", *pair), (0, ["delivery %s %s" % (M % 1, first), "landed j1 pull request 1 " + first, line("written", 1, first)], []))
        self.assertEqual(self.backfill("--packet", M % 1, "--pr", "2"), (1, [], [notmissing % (M % 1, 2)]))  # the check names no packet now

    def test_what_cannot_be_written_is_named_and_left_a_bad_call_or_an_unreadable_store_writes_nothing(self):
        commits = [self.merge("feat: p (PLAN-SF-001 M%d) (#%d)" % (n, n)) for n in (1, 2, 3)]  # the check names 3, 2, 1
        self.job("a\x1b", 1)  # its control character prints none; two job folders name M1, none names M2, `both` names M3 and a fourth packet
        self.job("b", 1)
        self.job("both", 3, 4)
        no, before = "no record: both names several packets, no landed file written", self.store()
        named = ["no target: %s has no attempt and no job folder" % (M % 2), "refused: %s is named by 2 job folders: a, b" % (M % 1)]  # the check's order
        self.assertEqual(self.backfill(), (0, [line("would write", 3, commits[2], " job both"), *named], []))
        self.assertEqual(self.backfill("--write"), (1, [no, line("not written", 3, tail=": " + no), *named], []))
        self.assertEqual((os.listdir(os.path.join(self.jobs, "both")), self.store()), (["decide.md"], before))
        for bad in (("--packet", "PLAN-SF-001/..", "--pr", "1"), ("--packet", M % 1, "--pr", "9" * 5000), ("--packet", M % 1), ("--pr", "1"),
                    ("--packet=-x", "--pr", "1"), ("--packet", M % 1, "--pr", "x"), ("--packet", M % 1, "--pr", "-1"), ("--packet", "-x", "--pr", "1")):
            done = self.backfill("--write", *bad)
            self.assertEqual((done[0], done[1], len(done[2])), (2, [], 1), bad)  # refused before any write
        self.assertEqual(self.backfill("--packet", M % 1, "--pr", "2"), (1, [], ["backfill: not missing: %s pull request 2" % (M % 1)]))  # M2's pull request
        os.unlink(os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md"))  # the reader names the packets; the answer cannot read
        before, done = self.store(), self.backfill("--write")
        self.assertEqual(((done[0], done[1], len(done[2])), self.store()), ((2, [], 1), before))

    def test_the_writer_refusing_the_second_of_three_packets_leaves_the_first_and_third_written_and_names_the_second(self):
        commits = [self.merge("feat: p (PLAN-SF-001 M%d) (#%d)" % (n, n)) for n in (1, 2, 3)]  # the check names 3, 2, 1
        for n in (1, 2, 3):
            self.job("j%d" % n, n)
        os.rename(self.jobs + "/j2", moved := self.project.tmp + "/moved")
        os.symlink(moved, self.jobs + "/j2")  # the writer refuses a symlinked job folder: exit 3
        landed = ["landed j%d pull request %d %s" % (n, n, commits[n - 1]) for n in (3, 1)]
        self.assertEqual(self.backfill("--write"), (1, [landed[0], line("written", 3, commits[2]), line("not written", 2, tail=": writer exit 3"),
                                                   landed[1], line("written", 1, commits[0])], ["record_merge: %s/j2 is a symlink" % self.jobs]))
        self.assertEqual([os.path.exists(os.path.join(self.jobs, name, "landed.md")) for name in ("j1", "j2", "j3", "moved")], [True, False, True, False])

    def test_the_writer_is_called_in_process_and_nothing_is_left_running(self):
        commit = self.merge("feat: one (PLAN-SF-001 M1) (#1)")
        self.project.deliver("first-thing", M % 1, with_delivery=False)
        children, started, out = [], subprocess.Popen, io.StringIO()

        def popen(*args, **options):  # every process the run starts
            children.append(started(*args, **options))
            return children[-1]

        with mock.patch.object(subprocess, "Popen", popen), mock.patch.object(record_merge, "main", wraps=record_merge.main) as writer, \
                contextlib.redirect_stdout(out):
            code = backfill_merge_records.main(["--worktree", self.project.worktree, "--jobs", self.jobs, "--write"])
        self.assertEqual((code, out.getvalue().splitlines()), (0, ["delivery %s %s" % (M % 1, commit), line("written", 1, commit)]))
        writer.assert_called_once_with(["--worktree=" + self.project.worktree, "--pr=1", "--commit=" + commit, "--jobs=" + self.jobs, "--slug=first-thing"])
        self.assertTrue(children and all(child.poll() is not None for child in children))  # every process the run started has ended


if __name__ == "__main__":
    unittest.main()
