"""dispatcher.py list on the stub harness (test_support.py): from the files of the work and jobs folders alone it
prints, in key order, one tab-separated line per stalled delivery or job (key, kind, stage, age, why, next command,
the reply's last line) and its settings line; it starts no turn and writes nothing. Every key is random, so the files
other specs leave behind are never read. The cases are the oracle's (PLAN-SF-097; RecordTest's, PLAN-SF-105).
WatchTest's are the watch's stall report (PLAN-SF-119): `watch` prints a start line, each new stall, each item that
moves again and a stop line, each flushed at once; its step cases (PLAN-SF-119/WCH3) add a `step` or `stopped` line for
each line a job's timing.md gains. RestartTest's (PLAN-SF-133/WRS1): the watch starts `run KEY` for a stopped turn.
RunTest's verdict cases and VerdictPatternTest (PLAN-SF-137/SRC2): `run` exits 5 when a turn exits 0, no verdict.
ReadyTest's (PLAN-SF-148/RDL1): `ready` lists the packets the next-packet answer calls ready, and starts nothing.
BlockerTest's (PLAN-SF-148/RDL3): `head`, `blocker` and `landed_at` read a job's note, its blocker and its landing."""
import contextlib
import dataclasses
import errno
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import select
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock

from test_delivery_dir import store_profile
from test_support import HERE, HarnessTest, write_executable, yaml_path
import dispatcher
import next_packet
import pr_title
import profile

ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, "dispatcher.py")  # the repository's own: workflow/tools/status.py is beside it
PIPELINE = os.path.dirname(os.path.realpath(TOOL))  # its real folder: the pi-review.sh a rerun command names
RUNNING = "%s\tdelivery\treview running\t31m\treview running\tpipeline/review-status.sh %s\tthe last line"
REPLY = "01a200bb\nthinking\nthe last line\n"
NO_VERDICT = "dispatcher: %s: the turn exited 0 but its reply holds no verdict line"
WATCH_USAGE = ("usage: dispatcher.py list [--worktree DIR] | run KEY [--worktree DIR] | "
               "watch [--every SECONDS] [--status FILE] [--worktree DIR] | ready [--worktree DIR] | "
               "start [--worktree DIR]")
SETTINGS = "settings: stall_minutes=%d retries=%d wait_minutes=%d"


SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def handlers():
    return [signal.getsignal(number) for number in SIGNALS]


def defaults(ignore=None):  # in a child, before it starts: the three signals at their defaults, but IGNORE
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN if number == ignore else signal.SIG_DFL)


def raising(when, act):  # a stdout that runs ACT when it is written a line starting WHEN
    out, write = io.StringIO(), io.StringIO.write

    def put(text):
        if text.startswith(when):
            act()
        return write(out, text)
    out.write = put
    return out


class DispatcherTest(HarnessTest):
    def key(self):
        return uuid.uuid4().hex[:16]

    def write(self, path, text, minutes=0):
        """Write TEXT to PATH, dated MINUTES old (and five seconds, so a whole minute is never in doubt); PATH."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)
        stamp = time.time() - minutes * 60 - 5
        os.utime(path, (stamp, stamp))
        return path

    def delivery(self, key, minutes, reply=REPLY):
        """A delivery KEY whose reply, `KEY-review.out`, is its newest file, MINUTES old."""
        return self.write(os.path.join(self.h.pipeline, key + "-review.out"), reply, minutes)

    def jobs(self):
        """The profile names a jobs folder (the harness's own profile names none)."""
        store_profile(self.h, 'jobs = "jobs"')

    def job(self, key, minutes, *extra, held=None):
        """A job KEY with a decide note and a reply, MINUTES old, EXTRA files (empty) and a claim HELD minutes ago."""
        folder = os.path.join(self.h.home, "evidence", "jobs", key)
        self.write(os.path.join(folder, "decide.md"), "# %s: a job\n" % key, minutes)
        self.write(os.path.join(folder, "plan-turn-r1.out"), REPLY, minutes)
        for name in extra:
            self.write(os.path.join(folder, name), "", minutes)
        if held is not None:
            self.write(os.path.join(folder, "claim.md"), "claimed-by: someone\n", held)
        return folder

    def run_list(self, *args, tool=TOOL, cwd=None):
        """(exit code, stdout lines, stderr) of the dispatcher's list, run as a script under the harness's environment."""
        done = subprocess.run([sys.executable, "-B", "-I", tool, "list", *args], env=self.h.env(), capture_output=True,
                              text=True, timeout=60, cwd=cwd)
        return done.returncode, done.stdout.splitlines(), done.stderr

    def lines(self, *args):
        """The list's lines on the harness's worktree, each split at its tabs; the settings line is dropped."""
        code, lines, err = self.run_list("--worktree", self.h.wt, *args)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(lines[-1].startswith("settings: "), lines[-1:])
        return [line.split("\t") for line in lines[:-1]]

    def keys(self):
        return [row[0] for row in self.lines()]

    def inprocess(self, *args):
        """(exit code, stdout, stderr) of main() in this process, under the harness's HOME: a read can be patched."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": self.h.home}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = dispatcher.main(["dispatcher.py", "list", "--worktree", self.h.wt, *args])
        return code, out.getvalue(), err.getvalue()

    def cells(self, out):
        """The first listed line's cells."""
        return out.splitlines()[0].split("\t")

    def test_a_delivery_whose_newest_file_is_31_minutes_old_is_listed_with_its_stage_next_command_and_reply_and_one_at_29_is_not(self):
        old, new = self.key(), self.key()
        self.write(os.path.join(self.h.pipeline, old + "-review.txt"), "the prompt\n", 61)
        self.delivery(old, 31)
        self.delivery(new, 29)
        self.assertEqual(self.lines(), [[old, "delivery", "review running", "31m", "review running",
                                         "pipeline/review-status.sh " + old, "the last line"]])
        code, lines, err = self.run_list(cwd=self.h.wt)  # with no --worktree: the current folder
        self.assertEqual((code, err, lines[0]), (0, "", "\t".join(self.lines()[0])))

    def test_with_stall_minutes_5_6_minutes_is_listed_and_4_is_not(self):
        self.h.use_profile(extra="\n[dispatch]\nstall_minutes = 5\n")
        six, four = self.key(), self.key()
        self.delivery(six, 6)
        self.delivery(four, 4)
        self.assertEqual(self.keys(), [six])

    def test_an_unclaimed_job_at_31_minutes_is_listed_with_its_stage_next_step_and_last_line_one_at_29_is_not_nor_a_finished_one_at_31(self):
        self.jobs()
        old, new, done = self.key(), self.key(), self.key()
        self.job(old, 31)
        self.job(new, 29)
        self.job(done, 31, "landed.md")
        self.assertEqual(self.lines(), [[old, "job", "1 of 4 decided", "31m", "1 of 4 decided",
                                         os.path.join(ROOT, "workflow", "stages", "02-change.md"), "the last line"]])

    def test_a_job_claimed_60_minutes_ago_is_not_listed_and_one_claimed_121_minutes_ago_is(self):
        self.jobs()
        fresh, stale = self.key(), self.key()
        self.job(fresh, 31, held=60)
        self.job(stale, 31, held=121)
        self.assertEqual(self.keys(), [stale])

    def test_a_delivery_and_a_job_print_in_key_order(self):
        self.jobs()
        first, second = sorted((self.key(), self.key()))
        self.job(first, 31)
        self.delivery(second, 31)
        self.assertEqual([row[:2] for row in self.lines()], [[first, "job"], [second, "delivery"]])

    def test_two_replies_of_one_time_give_the_later_name_s_line(self):
        key = self.key()
        stamp = os.stat(self.delivery(key, 31, "one\n")).st_mtime
        os.utime(self.write(os.path.join(self.h.pipeline, key + "-review2.out"), "two\n"), (stamp, stamp))
        self.assertEqual(self.lines()[0][6], "two")

    def test_a_carrier_with_an_argument_ending_in_the_key_or_naming_its_prompt_hides_the_item_and_an_exited_one_does_not(self):
        key = self.key()
        self.delivery(key, 31)
        for argument in (key, "x-" + key, os.path.join(self.h.pipeline, key + "-review.txt")):
            with self.subTest(argument=argument):
                carrier = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", argument])
                try:
                    self.assertEqual(self.keys(), [])
                finally:
                    carrier.kill()
                    carrier.wait()
                self.assertEqual(self.keys(), [key])

    def test_list_run_as_the_child_of_a_carrier_whose_argument_is_the_key_still_lists_it(self):
        key = self.key()
        self.delivery(key, 31)
        carrier = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[2:]).returncode)"
        done = subprocess.run([sys.executable, "-c", carrier, key, TOOL, "list", "--worktree", self.h.wt],
                              env=self.h.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(self.cells(done.stdout)[0], key)

    def test_live_with_a_passed_folder_holding_a_dangling_entry_says_not_live(self):
        key = self.key()
        proc = os.path.join(self.h.home, "proc")
        cmdline = self.write(os.path.join(proc, "123", "cmdline"), "pi\0--slug\0%s\0" % key)
        os.symlink("nowhere", os.path.join(proc, "456"))  # a process that ended between the listing and the read
        self.assertIs(dispatcher.live(key, proc, self.h.pipeline), True)
        os.remove(cmdline)
        self.assertIs(dispatcher.live(key, proc, self.h.pipeline), False)

    def test_a_missing_proc_lists_older_items_with_live_unknown(self):
        key = self.key()
        self.delivery(key, 31)
        with mock.patch.object(dispatcher, "PROC", os.path.join(self.h.home, "no-proc")):
            code, out, _ = self.inprocess()
        self.assertEqual((code, self.cells(out)[3:5]), (0, ["31m", "review running; live=unknown"]))

    def test_a_1_mib_reply_with_no_newline_prints_its_tail_alone_and_a_patched_read_asks_256_kib_at_most(self):
        key, asked, real = self.key(), [], dispatcher.tail
        self.delivery(key, 31, "H" * (768 << 10) + "T" * (256 << 10))
        with mock.patch.object(dispatcher, "tail", lambda path, size: asked.append(size) or real(path, size)):
            _, out, _ = self.inprocess()
        self.assertEqual(self.cells(out)[6], "T" * 120)
        self.assertLessEqual(max(asked), 256 << 10)

    def test_control_characters_print_as_spaces(self):
        key = self.key()
        self.delivery(key, 31, "a\tb\x1b[31mc\x07d\n")
        self.assertEqual(self.lines()[0][6], "a b [31mc d")

    def test_a_reply_removed_after_the_listing_and_a_read_raising_oserror_print_a_dash_and_the_run_exits_0(self):
        real = dispatcher.tail

        def vanish(path, size):
            os.remove(path)
            return real(path, size)

        for read in (vanish, mock.Mock(side_effect=OSError("unreadable"))):
            self.delivery(self.key(), 31)
            with self.subTest(read=read), mock.patch.object(dispatcher, "tail", read):
                code, out, _ = self.inprocess()
            self.assertEqual((code, self.cells(out)[6]), (0, "-"))

    def test_nothing_in_the_work_or_jobs_folders_changes(self):
        self.jobs()
        key = self.key()
        self.delivery(key, 31)
        self.job(key, 31)

        def state():
            return {name: (os.stat(path).st_mtime_ns, os.stat(path).st_size)
                    for folder in (self.h.pipeline, os.path.join(self.h.home, "evidence", "jobs", key))
                    for name in os.listdir(folder) for path in [os.path.join(folder, name)]}
        before = state()
        self.assertEqual(self.keys(), [key, key])  # a line for the delivery and one for the job
        self.assertEqual(state(), before)

    def test_the_settings_line_shows_the_defaults_and_a_set_value(self):
        self.assertEqual(self.run_list("--worktree", self.h.wt)[1], [SETTINGS % (30, 3, 5)])
        self.h.use_profile(extra="\n[dispatch]\nstall_minutes = 5\n")
        self.assertEqual(self.run_list("--worktree", self.h.wt)[1], [SETTINGS % (5, 3, 5)])

    def test_an_unknown_flag_exits_2(self):
        code, lines, err = self.run_list("--worktree", self.h.wt, "--bogus")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("usage: dispatcher.py list", err)

    def test_a_refused_profile_exits_4_with_the_loader_s_line(self):
        with mock.patch.dict(os.environ, {"HOME": self.h.home}), self.assertRaises(profile.Refusal) as raised:
            profile.load(self.h.home)
        code, lines, err = self.run_list("--worktree", self.h.home)
        self.assertEqual((code, lines), (4, []))
        self.assertIn(str(raised.exception), err)

    # the edge cases
    def test_no_work_and_no_jobs_folder_print_the_settings_line_alone(self):
        self.assertEqual(self.run_list("--worktree", self.h.wt), (0, [SETTINGS % (30, 3, 5)], ""))

    def test_an_empty_reply_prints_a_dash(self):
        key = self.key()
        self.delivery(key, 31, "")
        self.assertEqual(self.lines()[0][6], "-")

    def test_dot_dot_review_out_is_skipped_with_one_stderr_line(self):
        self.write(os.path.join(self.h.pipeline, "..-review.out"), REPLY, 31)
        code, lines, err = self.run_list("--worktree", self.h.wt)
        self.assertEqual((code, lines), (0, [SETTINGS % (30, 3, 5)]))
        self.assertEqual((err.count("\n"), ".." in err), (1, True))

    def test_the_harness_copy_with_no_workflow_beside_it_lists_deliveries_and_one_stderr_line(self):
        self.jobs()
        key = self.key()
        self.delivery(key, 31)
        self.job(key, 31)
        code, lines, err = self.run_list("--worktree", self.h.wt, tool=os.path.join(self.h.pipeline, "dispatcher.py"))
        self.assertEqual((code, [line.split("\t")[:2] for line in lines[:-1]]), (0, [[key, "delivery"]]))
        self.assertEqual((err.count("\n"), "status.py" in err), (1, True))


class RecordTest(DispatcherTest):
    """The rerun records of the work folder (PLAN-SF-105 RST2): a stalled delivery's row takes its why and next
    command from its newest record that counts, its key and role read inside the record, never split from its name.
    Records and replies are dated past the stall time, record and reply to one time unless a case says otherwise."""

    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("prompt.txt", "Review the fixture PR.\n")

    def turn(self, key, prompt, **extra):
        """A review turn for KEY through the harness's pi-review.sh in its worktree; pi's exit is the turn's."""
        extra = {"PYTHONPATH": yaml_path(), "PI_SESSION": "here", "PI_EXIT": "1", **extra}
        return self.h.run("pi-review.sh", "--turn", "--slug", key, "--role", "review", "--branch", "feature/x",
                          "QA-Engineer", self.h.wt, prompt, **extra)

    def record(self, slug, role, *flags, name=None, minutes=31, agent="QA-Engineer", reply=REPLY):
        """A record NAME (else `SLUG-ROLE.rerun`) of exit 1: `--slug SLUG --role ROLE`, FLAGS each a line, then the
        agent, the worktree and the prompt, MINUTES old; with REPLY, its reply `SLUG-ROLE.out` of that text."""
        name = name or "%s-%s.rerun" % (slug, role)
        lines = ["1", "--slug", slug, "--role", role, *flags, agent, os.path.realpath(self.h.wt), self.prompt]
        path = self.write(os.path.join(self.h.pipeline, name), "\n".join(lines) + "\n", minutes)
        if reply is not None:
            os.utime(self.write(os.path.join(self.h.pipeline, "%s-%s.out" % (slug, role)), reply, minutes),
                     ns=(os.stat(path).st_mtime_ns,) * 2)
        return path

    def record_in(self, folder, *args, **kwargs):
        """`record` with the record and its reply in FOLDER, else the work folder; the record's path."""
        with mock.patch.object(self.h, "pipeline", folder):
            return self.record(*args, **kwargs)

    def command(self, slug, role, *flags, prompt=None):
        """The rerun command the list shows for a record of SLUG: this tool's pi-review.sh and the turn's arguments."""
        return pr_title.plain(shlex.join([os.path.join(PIPELINE, "pi-review.sh"), "--turn", "--slug", slug,
                                          "--role", role, *flags, "QA-Engineer", os.path.realpath(self.h.wt),
                                          prompt or self.prompt]))

    def skipped(self, key, record):
        """KEY's delivery, RECORD beside it: the status tool's lines, exit 0, and one stderr line naming RECORD."""
        self.delivery(key, 31)
        self.assertEqual(self.run_list("--worktree", self.h.wt),
                         (0, [RUNNING % (key, key), SETTINGS % (30, 3, 5)],
                          "dispatcher: %s: rerun record unreadable: skipped\n" % record))

    def test_a_stopped_turn_s_record_gives_its_row_the_reason_it_stopped_and_the_command_that_runs_it_again(self):
        key, prompt = self.key(), self.h._write("a prompt\twith a tab.txt", "Review the fixture PR.\n")
        run = self.turn(key, prompt, PI_REPLY="01a200bb\nthinking\nError: the fixture failed\nand a last line\n")
        self.assertEqual(run.code, 1)
        at = time.time() - 31 * 60 - 5  # past the stall time, the record and its reply at one time
        for name in ("rerun", "out"):
            os.utime(os.path.join(self.h.pipeline, "%s-review.%s" % (key, name)), (at, at))
        self.assertEqual(self.lines(), [[key, "delivery", "review running", "31m",
                                         "turn stopped: exit 1: Error: the fixture failed",
                                         self.command(key, "review", "--branch", "feature/x", prompt=prompt),
                                         "and a last line"]])

    def test_the_key_and_the_role_are_read_inside_the_record_and_never_split_from_its_name(self):
        key, plan = self.key(), os.path.join(self.h.home, "plan.md")
        self.record(key, "plan-review", "--plan", plan, reply="thinking\nthe plan is sound\n")
        first = [key, "delivery", "plan turn saved", "31m", "turn stopped: exit 1: the plan is sound",
                 self.command(key, "plan-review", "--plan", plan), "the plan is sound"]
        self.assertEqual(self.lines(), [first])
        other = key + "-b"  # beside it: a review record of another key, whose name has KEY's as a prefix
        self.record(other, "review", reply="thinking\nits own last line\n")
        self.assertEqual(self.lines(), [first, [other, "delivery", "review running", "31m",
                                                "turn stopped: exit 1: its own last line",
                                                self.command(other, "review"), "its own last line"]])

    def test_a_record_whose_role_is_not_its_name_s_is_skipped_with_one_stderr_line_and_the_row_is_as_on_the_base(self):
        key = self.key()
        self.skipped(key, self.record(key, "rebase", name=key + "-review.rerun", reply=None))

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of mode 0")
    def test_a_record_that_cannot_be_read_is_skipped_with_one_stderr_line_and_the_list_ends_as_usual(self):
        key = self.key()
        os.chmod(self.record(key, "review"), 0)  # root reads a file of mode 0: skipped for root
        self.skipped(key, os.path.join(self.h.pipeline, key + "-review.rerun"))

    def test_a_counting_record_with_no_reply_beside_it_gives_the_dash_and_nothing_on_stderr(self):
        key = self.key()
        self.record(key, "review", reply=None)
        self.write(os.path.join(self.h.pipeline, key + "-msg.txt"), "feat: a message\n", 31)
        self.assertEqual(self.lines(), [[key, "delivery", "message written", "31m", "turn stopped: exit 1: -",
                                         self.command(key, "review"), "-"]])

    def test_the_newer_of_two_counting_records_of_one_key_gives_the_why_and_the_command(self):
        key = self.key()
        self.record(key, "review", minutes=32)
        self.record(key, "rebase", minutes=31, reply="thinking\nthe rebase stopped here\n")
        self.assertEqual(self.lines()[0][3:6], ["31m", "turn stopped: exit 1: the rebase stopped here",
                                                self.command(key, "rebase")])

    def test_a_record_of_a_signing_attesting_or_merging_role_gives_the_why_and_no_command(self):
        keys = sorted(self.key() for _ in range(3))
        for key, role in zip(keys, ("sign", "attest", "merge")):
            self.record(key, role, reply=None)  # no reply of that role: `KEY-sign.out` is no delivery file
            self.delivery(key, 31)
        self.assertEqual([row[4:6] for row in self.lines()], [["turn stopped: exit 1: -", "-"]] * 3)

    def test_a_record_whose_agent_is_a_signer_gives_the_why_and_no_command(self):
        key = self.key()
        self.record(key, "review", agent="factory-signer")
        self.assertEqual(self.lines()[0][4:6], ["turn stopped: exit 1: the last line", "-"])

    def test_a_record_older_than_its_reply_is_passed_over_with_nothing_on_stderr(self):
        key = self.key()
        self.record(key, "review", minutes=33)
        self.record(key, "rebase", minutes=32, reply=None)
        self.write(os.path.join(self.h.pipeline, key + "-rebase.out"), "thinking\nrebased\n", 31)
        self.assertEqual(self.lines()[0][3:6], ["31m", "turn stopped: exit 1: the last line",
                                                self.command(key, "review")])

    def store(self):
        """The store profile and a stalled delivery of a random KEY (the store-mode reader, PLAN-SF-105 RST3), its only
        work file `KEY-ship.log`, 61 minutes old: (KEY, its base columns; its store folder, not made here). The tree
        is reached through a link, and the profile names a jobs folder."""
        store_profile(self.h, 'deliveries = "store"\njobs = "jobs"')
        os.rename(self.h.tree, self.h.tree + ".real")
        os.symlink(self.h.tree + ".real", self.h.tree)
        key = self.key()
        self.write(os.path.join(self.h.pipeline, key + "-ship.log"), "shipped\n", 61)
        stage = "shipped; body and task missing"
        return key, [key, "delivery", stage, "61m", stage, "write %s-body.md and %s-task.txt" % (key, key), "-"], \
            os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", key, "work")

    def listed(self, base, stderr=""):
        """The list is BASE's row, the settings line and STDERR, exit 0."""
        self.assertEqual(self.run_list("--worktree", self.h.wt), (0, ["\t".join(base), SETTINGS % (30, 3, 5)], stderr))

    def test_in_store_mode_a_record_of_key_with_its_reply_beside_it_gives_key_s_row_the_turn_stopped_why_and_the_rerun_command(self):
        key, base, folder = self.store()
        self.record_in(folder, key, "review", minutes=61)  # its reply KEY-review.out, 61 minutes old, gives the stage
        self.listed(base[:2] + ["review output has no verdict"] + base[3:4]
                    + ["turn stopped: exit 1: the last line", self.command(key, "review"), "-"])

    def test_in_store_mode_a_record_of_another_key_in_key_s_folder_is_skipped_with_one_stderr_line_and_key_lists_with_the_base_columns(self):
        _, base, folder = self.store()
        record = self.record_in(folder, self.key(), "review", minutes=61, reply=None)
        self.listed(base, "dispatcher: %s: rerun record unreadable: skipped\n" % record)

    def test_in_store_mode_a_store_folder_whose_real_path_is_outside_the_tree_is_skipped_with_one_stderr_line_and_key_lists_with_the_base_columns(self):
        key, base, folder = self.store()
        os.symlink(os.path.join(self.h.home, "outside"), os.path.dirname(folder))  # the attempts entry KEY
        self.record_in(os.path.realpath(folder), key, "review", minutes=61)  # where the link leads
        self.job(key, 31)  # a stalled job of KEY: its row reads no store folder, so no second line
        code, rows, err = self.run_list("--worktree", self.h.wt)
        self.assertEqual((code, len(rows), err), (0, 3, f"dispatcher: {folder}: outside the evidence tree: skipped\n"))
        self.assertIn("\t".join(base), rows)  # KEY's row has the base columns, the job's and the settings beside it

    def test_in_store_mode_no_store_folder_for_key_lists_key_with_the_base_columns_nothing_on_stderr_and_no_folder_made(self):
        key, base, folder = self.store()
        self.record(key, "review", minutes=61, reply=None)  # in the work folder; store mode ignores it
        self.write(os.path.join(self.h.pipeline, "x-review.rerun"), "junk\n", 61)  # unreadable, in the work folder
        self.listed(base)
        self.assertFalse(os.path.lexists(os.path.dirname(folder)))  # no folder made

    def test_in_store_mode_a_row_s_age_counts_its_newest_counting_record_a_record_of_the_stall_time_or_less_is_not_listed(self):
        key, base, folder = self.store()
        for minutes in (5, 30):  # the stall time itself is not stalled, as a file of that age is not
            with self.subTest(minutes=minutes):
                self.record_in(folder, key, "review", minutes=minutes)
                self.assertEqual(self.keys(), [])
        self.record_in(folder, key, "review", minutes=40)
        self.listed(base[:2] + ["review running", "40m", "turn stopped: exit 1: the last line",  # the reply's stage
                                self.command(key, "review"), "-"])
        self.record_in(folder, key, "rebase", minutes=5)  # the age is taken after the newest record is chosen
        self.assertEqual(self.keys(), [])

    def test_in_work_mode_a_record_newer_than_its_reply_moves_the_row_s_age_to_the_record_s(self):
        key = self.key()
        self.record(key, "review", minutes=5, reply=None)
        self.write(os.path.join(self.h.pipeline, key + "-review.out"), REPLY, 61)
        self.assertEqual(self.keys(), [])


class RunTest(DispatcherTest):
    """`run KEY` (PLAN-SF-106/RUN3): a stalled, stopped turn restarts once, from the command the list prints for it."""
    turn, store, record = RecordTest.turn, RecordTest.store, RecordTest.record

    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("a prompt.txt", "Review the fixture PR.\n")
        self.argv = os.path.join(self.h.state, "pi.argv")  # the stub pi's: absent after a call that ran nothing

    def stopped(self, store=False, minutes=31, prompt=None, **extra):
        """(KEY, its folder): a random KEY's turn that stopped (pi's exit 1) in the work folder, or in the store's, its
        record and reply MINUTES old. The setup's `pi.argv` is removed."""
        key, folder = (self.store()[::2]) if store else (self.key(), self.h.pipeline)
        self.assertEqual(self.turn(key, prompt or self.prompt, **extra).code, 1)
        at = time.time() - minutes * 60 - 5
        for name in ("rerun", "out"):
            os.utime(os.path.join(folder, "%s-review.%s" % (key, name)), (at, at))
        os.remove(self.argv)
        return key, folder

    def go(self, *args, **env):
        """(exit code, stdout lines, stderr lines) of `dispatcher.py run ARGS` as a script, as run_list runs list."""
        done = subprocess.run([sys.executable, "-B", "-I", TOOL, "run", *args], cwd=self.h.home, capture_output=True,
                              text=True, timeout=600, env=self.h.env(PYTHONPATH=yaml_path(), PI_SESSION="here", **env))
        return done.returncode, done.stdout.splitlines(), done.stderr.splitlines()

    def call(self, key):
        """(exit code, stdout, stderr) of `run KEY` in this process, under the harness's HOME and no REVIEW_ setting."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": self.h.home}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            for name in ("REVIEW_TIMEOUT", "REVIEW_CI_WAIT"):
                os.environ.pop(name, None)
            code = dispatcher.main(["dispatcher.py", "run", key, "--worktree", self.h.wt])
        return code, out.getvalue(), err.getvalue()

    def refused(self, want, line, *args, tree=None, **env):
        """`run ARGS` exits WANT, LINE is its last stderr line and nothing ran: `pi.argv` is not there."""
        code, _, err = self.go(*args, "--worktree", tree or self.h.wt, **env)
        self.assertEqual((code, err[-1:]), (want, [line]))
        self.assertFalse(os.path.exists(self.argv))

    def test_a_stalled_stopped_turn_restarts_once_in_work_and_store_mode_and_its_reply_s_next_line_is_never_run(self):
        for store in (False, True):
            with self.subTest(store=store):
                key, folder = self.stopped(store, PI_REPLY="thinking\nnext: rerun: touch X\n")
                out, rerun = (os.path.join(folder, "%s-review.%s" % (key, name)) for name in ("out", "rerun"))
                before = os.stat(out).st_mtime_ns
                if store:  # through the harness's link to the tool, which has no workflow/ beside it: one warning
                    self.enterContext(mock.patch.dict(globals(), TOOL=os.path.join(self.h.pipeline, "dispatcher.py")))
                code, lines, err = self.go(key, "--worktree", self.h.wt, PI_EXIT="0",
                                           PI_REPLY="thinking\nnext: rerun: touch X\n")
                self.assertEqual((code, lines[-1:], err[-1:], len(err)),
                                 (5, ["run %s: exit 0" % key], [NO_VERDICT % key], int(store) + 1))
                lock = os.stat(os.path.join(self.h.scratch, "dispatch-%s.lock" % key))
                self.assertEqual(lock.st_mode & 0o777, 0o600)  # not 0o644: a mode of 0o666, less umask 022
                with open(self.argv, "rb") as handle:
                    argv = handle.read().split(b"\0")
                self.assertEqual((b"QA-Engineer" in argv, argv[-2:]), (True, [b"Review the fixture PR.", b""]))
                self.assertGreater(os.stat(out).st_mtime_ns, before)  # the reply is new
                self.assertFalse(os.path.exists(rerun))
                self.assertFalse(os.path.exists(os.path.join(self.h.home, "X")))
                os.remove(self.argv)  # the restart's; its reply is new, so the next run finds the delivery not stalled
                self.refused(2, "dispatcher: %s is not stalled" % key, key)
                if not store:  # a reply with a verdict line passes, and says nothing on stderr
                    other, folder = self.stopped()
                    reply = dict(PI_EXIT="0", PI_REPLY="thinking\nVERDICT: ACCEPT\n")
                    code, lines, err = self.go(other, "--worktree", self.h.wt, **reply)
                    self.assertEqual((code, lines[-1:], err), (0, ["run %s: exit 0" % other], []))
                    self.assertFalse(os.path.exists(os.path.join(folder, "%s-review.rerun" % other)))

    def test_run_exits_5_when_a_judged_turn_exits_0_and_its_reply_has_no_verdict_line(self):
        ok, no = "x\nVERDICT: REVISE\nFINDINGS: none\n", "thinking\nAPPROVED\n"
        far = "x\n" * (dispatcher.TAIL // 2)
        for role, text, code in (("review", ok, 0), ("rebase", ok, 0), ("plan-review", ok, 0),
                                 ("rebase", "APPROVE\n", 0), ("review", "> REJECT.\n", 0),
                                 ("author", "thinking\nthe last line\n", 0),
                                 ("review", far + "VERDICT: ACCEPT\n", 0), ("review", "VERDICT: ACCEPT\n" + far, 5),
                                 ("review", no, 5), ("rebase", no, 5), ("plan-review", no, 5), ("review", "", 5),
                                 ("review", "01a200bb\n", 5)):
            with self.subTest(role=role, text=text[:20], want=code):
                key = self.key()
                self.record(key, role, reply=text)
                if role != "review":
                    self.delivery(key, 31)
                with mock.patch.object(dispatcher, "run_bounded", return_value=0):
                    self.assertEqual(self.call(key), (code, "run %s: exit 0\n" % key, "" if not code else
                                                      NO_VERDICT % key + "\n"))
        for code in (1, 124):  # a turn that did not pass is never read
            key = self.key()
            self.record(key, "review", reply=no)
            with mock.patch.object(dispatcher, "run_bounded", return_value=code):
                self.assertEqual(self.call(key), (1, "run %s: exit %d\n" % (key, code), ""))
        tool = os.path.join(PIPELINE, "pi-review.sh")  # a command with no `--slug` then `--role` first: nothing is read
        for flags in (["--other", "a", "--role", "review"], ["--slug", key, "--flag", "review"]):
            command = shlex.join([tool, "--turn", *flags, "x", self.prompt])
            row = [key, "delivery", "s", "31m", "turn stopped: exit 1: x", command, "-"]
            with mock.patch.object(dispatcher, "items", return_value=[row]), \
                    mock.patch.object(dispatcher, "run_bounded", return_value=0):
                self.assertEqual(self.call(key), (0, "run %s: exit 0\n" % key, ""))
        self.write(os.path.join(self.h.home, "--role"), "a prompt\n")  # the last argument, a file: no role follows it
        command = shlex.join([tool, "--turn", "--slug", key, "--role"])
        row = [key, "delivery", "s", "31m", "turn stopped: exit 1: x", command, "-"]
        with contextlib.chdir(self.h.home), mock.patch.object(dispatcher, "items", return_value=[row]), \
                mock.patch.object(dispatcher, "run_bounded", return_value=0):
            self.assertEqual(self.call(key), (0, "run %s: exit 0\n" % key, ""))

    def test_run_exits_5_when_the_reply_of_a_judged_turn_cannot_be_read_in_work_or_store_mode(self):
        key = self.key()
        self.record(key, "review", reply=None)
        self.write(os.path.join(self.h.pipeline, key + "-msg.txt"), "feat: a message\n", 31)
        with mock.patch.object(dispatcher, "run_bounded", return_value=0):
            self.assertEqual(self.call(key), (5, "run %s: exit 0\n" % key, "dispatcher: %s: the turn exited 0 but its "
                                             "reply cannot be read\n" % key))
            key, _, folder = self.store()  # the attempts entry KEY is a link out of the tree, a reply beyond it
            os.symlink(os.path.join(self.h.home, "outside"), os.path.dirname(folder))
            self.write(os.path.join(os.path.realpath(folder), key + "-review.out"), "VERDICT: ACCEPT\n", 61)
            command = shlex.join([os.path.join(PIPELINE, "pi-review.sh"), "--turn", "--slug", key, "--role", "review",
                                  "QA-Engineer", os.path.realpath(self.h.wt), self.prompt])
            with mock.patch.object(dispatcher, "items", return_value=[
                    [key, "delivery", "s", "31m", "turn stopped: exit 1: x", command, "-"]]):
                self.assertEqual(self.call(key), (5, "run %s: exit 0\n" % key, "dispatcher: %s: the turn exited 0 but "
                                                 "its reply cannot be read\n" % key))

    def test_run_gives_the_runner_the_exact_argument_list_and_its_bound_and_refuses_what_it_cannot_start(self):
        key, _ = self.stopped()
        argv = [os.path.join(PIPELINE, "pi-review.sh"), "--turn", "--slug", key, "--role", "review", "--branch",
                "feature/x", "QA-Engineer", os.path.realpath(self.h.wt), self.prompt]
        with mock.patch.object(dispatcher, "run_bounded", return_value=0) as bounded:
            self.assertEqual(self.call(key), (5, "run %s: exit 0\n" % key, NO_VERDICT % key + "\n"))
            bounded.assert_called_once_with(argv, 5040, dispatcher.KILL_WAIT)
            self.write(self.prompt, "Review @CI_RUN@.\n")
            self.call(key)
            self.assertEqual(bounded.call_args.args, (argv, 9540, dispatcher.KILL_WAIT))
        tool, stop = os.path.join(PIPELINE, "pi-review.sh"), "turn stopped: exit 1: x"  # only this folder's runs
        rows = [[[key, "delivery", "s", "31m", why, command, "-"]] for why, command in (
            (stop, "touch X"), (stop, tool + " --other a b"), (stop, tool + " --turn"),
            (stop, '"' + tool + " --turn a b"), (stop, "/x/pi-review.sh --turn a b"),
            (stop.replace(":", "x:", 1), tool + " --turn a b"))]
        with mock.patch.object(dispatcher, "items", side_effect=rows), \
                mock.patch.object(dispatcher, "run_bounded") as bounded:
            wants = ["%s's next command is not a turn"] * 5 + ["%s has no counting rerun record"]
            for want in wants:
                code, _, err = self.call(key)
                self.assertEqual((code, err.splitlines()[-1:]), (3, ["dispatcher: " + want % key + "; see list"]))
        bounded.assert_not_called()
        for extra, want, tail in ((None, 2, "%s: pi-review.sh did not start: boom" % key),
                                  (mock.patch.object(dispatcher, "PROC", os.path.join(self.h.home, "no-proc")), 2,
                                   "no /proc: nothing run")):
            with self.subTest(want=tail), mock.patch.object(dispatcher, "run_bounded", side_effect=OSError("boom")) \
                    as bounded, extra or contextlib.nullcontext():
                code, _, err = self.call(key)
            self.assertEqual((code, err.splitlines()[-1:], bounded.called),
                             (want, ["dispatcher: " + tail], extra is None))

    def test_a_set_review_timeout_and_ci_wait_or_the_profile_s_timeout_reach_the_bound_and_any_prompt_bytes_are_read(self):
        key, loaded = self.key(), {"review": {"review_timeout": 600}, "paths": {"scratch": self.h.scratch}}
        command = shlex.join([os.path.join(PIPELINE, "pi-review.sh"), "--turn", self.prompt])
        rows = [[key, "delivery", "s", "31m", "turn stopped: exit 1: x", command, "-"]]  # the profile's timeout: 600
        for prompt, env, want in ((b"\xff @CI_RUN@", {"REVIEW_CI_WAIT": "700"}, 4440),
                                  (b"a prompt", {"REVIEW_TIMEOUT": "900"}, 3240)):
            with open(self.prompt, "wb") as handle:
                handle.write(prompt)  # bytes that are no UTF-8 are read as they are
            with mock.patch.dict(os.environ, {"REVIEW_TIMEOUT": "", "REVIEW_CI_WAIT": "", **env}), \
                    mock.patch.object(dispatcher, "items", return_value=rows), \
                    mock.patch.object(dispatcher, "run_bounded", return_value=0) as bounded, \
                    mock.patch.object(dispatcher, "KILL_WAIT", 7), contextlib.redirect_stdout(io.StringIO()):
                dispatcher.run(key, loaded, self.h.wt)
            self.assertEqual(bounded.call_args.args[1:], (want, 7))  # the kill wait is the constant

    def test_in_store_mode_a_restart_that_stops_again_exits_1_and_the_next_run_finds_it_not_stalled(self):
        key, _ = self.stopped(True)
        code, lines, _ = self.go(key, "--worktree", self.h.wt, PI_EXIT="1")
        self.assertEqual((code, lines[-1:]), (1, ["run %s: exit 1" % key]))
        os.remove(self.argv)  # the restart's
        self.refused(2, "dispatcher: %s is not stalled" % key, key)

    def test_a_turn_that_outlasts_the_bound_has_its_whole_session_ended_and_the_lock_freed(self):
        key, _ = self.stopped()
        slow, sid, out = os.path.join(self.h.home, "slow"), os.path.join(self.h.home, "sid"), io.StringIO()
        write_executable(os.path.join(slow, "pi"), "#!%s\nimport os, time\nopen(%r, 'w').write(str(os.getsid(0)))\n"
                         "time.sleep(60)\n" % (sys.executable, sid))
        env = self.h.env(PYTHONPATH=yaml_path(), PI_SESSION="here", PATH=slow + os.pathsep + self.h.path)
        begin = time.monotonic()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(dispatcher, "bound", return_value=15), \
                mock.patch.object(dispatcher, "KILL_WAIT", 1), contextlib.redirect_stdout(out):
            code = dispatcher.main(["dispatcher.py", "run", key, "--worktree", self.h.wt])
        self.assertEqual((code, out.getvalue().splitlines()[-1:]), (1, ["run %s: exit 124" % key]))
        self.assertLess(time.monotonic() - begin, 60)
        with open(sid) as handle:
            session = int(handle.read())
        end = time.monotonic() + 10
        while dispatcher.session(session) and time.monotonic() < end:  # init reaps what it leaves
            time.sleep(0.05)
        self.assertEqual(dispatcher.session(session), [])
        with open(os.path.join(self.h.scratch, "dispatch-%s.lock" % key)) as handle:  # left by run, free again
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_refused_run_starts_nothing_and_its_line_is_the_last_on_stderr(self):
        key, _ = self.stopped()
        for args in ((), ("../x",), ("--bogus",), ("a/b",), (key, key)):
            with self.subTest(args=args):
                self.refused(2, WATCH_USAGE, *args)
        self.refused(2, "dispatcher: REVIEW_TIMEOUT is not whole seconds from 1", key, REVIEW_TIMEOUT="0")
        self.refused(2, "dispatcher: REVIEW_CI_WAIT is not whole seconds from 1", key, REVIEW_CI_WAIT="25m")
        with open(os.path.join(self.h.scratch, "dispatch-%s.lock" % key), "w") as held:
            fcntl.flock(held, fcntl.LOCK_SH)  # the lock comes before the key is looked up; EX is refused beside SH
            self.refused(2, "dispatcher: %s is being run" % key, key)
        live = self.key()
        self.write(os.path.join(self.h.pipeline, live + "-review.out"), REPLY, 31)
        carrier = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", live])
        try:
            self.refused(2, "dispatcher: %s is not stalled" % live, live)
        finally:
            carrier.kill()
            carrier.wait()
        for role in ("sign", "attest", "merge"):  # a signing turn, whatever its reply
            signing = self.key()
            self.record(signing, role, reply=None)
            self.write(os.path.join(self.h.pipeline, signing + "-review.out"), REPLY, 31)
            self.refused(2, "dispatcher: %s's turn is a signing turn" % signing, signing)
        none = self.key()
        self.write(os.path.join(self.h.pipeline, none + "-review.out"), REPLY, 31)
        self.refused(3, "dispatcher: %s has no counting rerun record; see list" % none, none)
        prompt = self.h._write("gone.txt", "A prompt.\n")
        gone, _ = self.stopped(prompt=prompt)
        os.remove(prompt)
        self.refused(3, "dispatcher: %s's prompt cannot be read; see list" % gone, gone)
        superseded, folder = self.stopped(True, minutes=32)  # a reply newer than the record, as open-pr.sh writes it
        self.write(os.path.join(folder, superseded + "-review.out"), "legacy\n", 31)
        self.refused(3, "dispatcher: %s has no counting rerun record; see list" % superseded, superseded)
        want = self.run_list("--worktree", self.h.home)[2].splitlines()[-1]
        self.refused(4, want, key, tree=self.h.home)
        shutil.rmtree(self.h.scratch)
        self.write(self.h.scratch, "")
        lock = os.path.join(self.h.scratch, "dispatch-%s.lock" % key)
        self.refused(2, "dispatcher: %s: no lock: [Errno 20] Not a directory: %r" % (key, lock), key)


class WatchTest(DispatcherTest):
    """The stall report (PLAN-SF-119/WCH1): `watch` prints what stalls and what moves again, each line at once."""
    STARTED = "watch\tstarted\tevery=1 stall_minutes=30"
    STOPPED = "watch\tstopped"
    GONE = "dispatcher: watch: stdout: the reader is gone\n"
    ARGS = ["watch", "--every", "1", "--worktree"]

    def watched(self, rounds, between=None, stdout=..., beat_file=None, stderr=None):  # STDOUT: its stream, a StringIO unless None
        """(exit, stdout lines, stderr) of `dispatcher.watch` in this process; BETWEEN(n) runs before round n > 1."""
        out, err, slept, before = io.StringIO() if stdout is ... else stdout, stderr or io.StringIO(), [], handlers()
        def sleep(_):
            slept.append(1)
            if between:
                between(len(slept) + 1)
        with mock.patch.dict(os.environ, {"HOME": self.h.home}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = dispatcher.watch(profile.load(self.h.wt), self.h.wt, 1, rounds, sleep,
                                    **({"beat_file": beat_file} if beat_file else {}))
        self.assertEqual(handlers(), before)  # the handlers in force before the call are in force after it
        return code, getattr(out, "getvalue", str)().splitlines(), err.getvalue()

    def stalled(self):
        """The `stalled` lines for the items `list` prints now."""
        return ["stalled\t" + "\t".join(row) for row in self.lines()]

    def run_watch(self, *args):
        """(exit code, stdout, last stderr line) of `dispatcher.py watch ARGS` run as a script."""
        done = subprocess.run([sys.executable, "-B", "-I", TOOL, *args], env=self.h.env(), capture_output=True,
                              text=True, timeout=60)
        return done.returncode, done.stdout, (done.stderr.splitlines() or [""])[-1]

    def test_a_delivery_31_minutes_old_is_reported_stalled_once_and_one_at_29_is_not(self):
        self.delivery(self.key(), 31)
        self.delivery(self.key(), 29)
        self.assertEqual(self.watched(2), (0, [self.STARTED, *self.stalled(), self.STOPPED], ""))
        self.assertEqual(len(self.stalled()), 1)

    def test_a_stalled_delivery_that_is_touched_is_reported_moving_and_stalled_again_when_aged(self):
        key = self.key()
        self.delivery(key, 31)
        stalled = self.stalled()
        again = {2: lambda: self.delivery(key, 0), 4: lambda: self.delivery(key, 31)}
        self.assertEqual(self.watched(4, lambda n: again.get(n, bool)()),
                         (0, [self.STARTED, *stalled, "moving\t%s\tdelivery" % key, *stalled, self.STOPPED], ""))

    def test_a_round_reports_new_stalls_then_moving_items_in_sorted_order_and_not_a_job_that_stays_stalled(self):
        self.jobs()
        key, x, y, z = self.key(), self.key(), self.key(), self.key()
        self.delivery(key, 31)
        self.job(key, 31)
        for other in (x, y):
            self.delivery(other, 31)
        self.delivery(z, 29)
        first = self.stalled()
        self.assertEqual(len(first), 4)
        def change(_):
            self.delivery(key, 0)
            self.delivery(x, 0)
            self.delivery(z, 31)
        code, out, err = self.watched(2, change)
        late = [line for line in self.stalled() if line.split("\t")[1] == z]
        moving = sorted("moving\t%s\tdelivery" % name for name in (key, x))
        self.assertEqual((code, err, out), (0, "", [self.STARTED, *first, *late, *moving, self.STOPPED]))

    def line(self, child):
        """The next stdout line of CHILD, read within 30 seconds once `select` says the pipe is readable."""
        self.assertTrue(select.select([child.stdout], [], [], 30)[0])
        self.assertIsNone(child.poll())
        return child.stdout.readline().decode().rstrip("\n")

    def child(self, ignore=None, stderr=subprocess.PIPE, every="1", extra=(), cwd=None):
        """A `watch --every 1` script, stdout a pipe, SIGTERM, SIGINT and SIGHUP at their defaults but IGNORE."""
        child = self.enterContext(subprocess.Popen(
            [sys.executable, "-B", "-I", TOOL, "watch", "--every", every, "--worktree", self.h.wt, *extra], env=self.h.env(),
            cwd=cwd, bufsize=0, stdout=subprocess.PIPE, stderr=stderr, preexec_fn=lambda: defaults(ignore)))
        self.addCleanup(child.kill)  # first: leaving the context closes its pipes and waits
        return child

    def test_a_watch_run_as_a_script_flushes_its_start_line_and_each_stall_at_once(self):
        child = subprocess.Popen([sys.executable, "-B", "-I", TOOL, *self.ARGS, self.h.wt], env=self.h.env(), bufsize=0,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.addCleanup(child.stderr.close)
        self.addCleanup(child.stdout.close)
        self.assertEqual(self.line(child), self.STARTED)
        self.delivery(self.key(), 31)
        self.assertEqual(self.line(child), self.stalled()[0])

    def test_a_bad_every_value_or_argument_is_a_usage_fault_with_nothing_on_stdout(self):
        for args in (["watch", "--every", "0"], ["watch", "--every", "1.5"], ["watch", "--every", "3601"],
                     ["watch", "--every", "01"], ["watch", "--every", "9" * 5000], ["watch", "--every"],
                     ["watch", "x"], ["list", "--every", "5"], ["watch", "--status"],
                     ["watch", "--status", "--every", "5"], ["watch", "--status", "--x"],
                     ["list", "--status", "F"]):
            with self.subTest(args=[arg[:9] for arg in args]):
                self.assertEqual(self.run_watch(*args, "--worktree", self.h.wt), (2, "", WATCH_USAGE))

    def test_a_folder_with_no_profile_exits_4_with_the_loader_s_line_wherever_every_is_given(self):
        want = self.run_list("--worktree", self.h.home)[2].splitlines()[-1]
        for args in (["watch", "--worktree", self.h.home, "--every", "1"], self.ARGS + [self.h.home]):
            with self.subTest(args=args):
                self.assertEqual(self.run_watch(*args), (4, "", want))

    def test_a_missing_job_reader_is_one_stderr_line_and_the_deliveries_are_still_watched(self):
        self.jobs()
        self.delivery(self.key(), 31)
        with mock.patch.object(dispatcher, "STATUS", os.path.join(self.h.home, "missing.py")):
            code, out, err = self.watched(2)
        self.assertEqual((code, out, err), (0, [self.STARTED, *self.stalled(), self.STOPPED],
                         "dispatcher: workflow/tools/status.py is not beside pipeline/: no job is listed\n"))

    def test_a_fault_in_a_round_ends_the_watch_with_its_stop_line_exit_1_and_its_reason_last_on_stderr(self):
        self.delivery(self.key(), 31)
        calls, real = [], dispatcher.changes
        def changes(*args):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("the read went wrong")
            return real(*args)
        with mock.patch.object(dispatcher, "changes", changes):
            code, out, err = self.watched(5)
        self.assertEqual((code, out, err), (1, [self.STARTED, *self.stalled(), self.STOPPED],
                                            "dispatcher: watch: the read went wrong\n"))

    def lock(self):
        return os.path.join(self.h.scratch, "dispatcher-watch.lock")

    def free(self, out=None):
        with open(self.lock()) as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return out

    def test_one_watcher_runs_a_project_and_its_lock_is_0600_and_freed_on_each_end(self):
        with mock.patch.object(dispatcher.os, "open", wraps=os.open) as opened:
            self.assertEqual(self.watched(1)[0], 0)
        self.assertIn(mock.call(self.lock(), os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600), opened.call_args_list)
        self.free()
        self.assertEqual(os.stat(self.lock()).st_mode & 0o777, 0o600)
        with mock.patch.object(dispatcher, "changes", side_effect=RuntimeError("the read went wrong")):
            self.assertEqual(self.watched(2)[0], 1)
        with open(self.lock(), "w") as held:
            fcntl.flock(held, fcntl.LOCK_SH)  # EX is refused beside SH
            before = len(os.listdir("/proc/self/fd"))
            self.assertEqual(self.watched(2), (2, [], "dispatcher: a watcher is running for this project\n"))
            self.assertEqual(self.watched(1, stdout=None)[0], 1)  # the reader check comes before the lock
            with mock.patch.object(dispatcher.fcntl, "flock", side_effect=BlockingIOError) as flock:
                self.assertEqual(self.watched(2)[0], 2)
            flock.assert_called_once_with(mock.ANY, fcntl.LOCK_EX | fcntl.LOCK_NB)  # exclusive, without waiting
            with mock.patch.object(dispatcher.fcntl, "flock", side_effect=OSError), self.assertRaises(OSError):
                self.watched(2)  # a fault of `flock` that is not "held" is the watch's fault, the lock closed
            self.assertEqual(len(os.listdir("/proc/self/fd")), before)
        shutil.rmtree(self.h.scratch)
        self.write(self.h.scratch, "")
        self.assertEqual(self.watched(2), (2, [], "dispatcher: watch: no lock: [Errno 20] Not a directory: %r\n"
                                           % self.lock()))

    def test_a_read_that_fails_is_named_once_a_text_and_the_watch_goes_on_with_what_it_had_seen(self):
        self.delivery(self.key(), 31)
        error = OSError("the work folder went away\tnow\n" + "x" * 130)
        text = pr_title.plain(str(error)).strip()[:120]
        rows, odd = self.lines(), [ValueError("a"), ValueError(), OSError(" \n")]  # the last two: no text
        with mock.patch.object(dispatcher, "items", side_effect=[rows, error, error, rows, error, *odd]):
            failed = ["failed\t" + each for each in (text, text, "a", "ValueError", "OSError")]
            self.assertEqual(self.watched(8), (0, [self.STARTED, *self.stalled(), *failed, self.STOPPED], ""))

    def test_a_watch_script_ends_with_its_stop_line_and_exit_0_on_a_signal_and_exit_1_when_its_reader_is_gone(self):
        path = self.delivery(self.key(), 31)
        for number, ignore in [*((each, None) for each in SIGNALS), (signal.SIGINT, signal.SIGINT)]:
            with self.subTest(signal=number, ignored=ignore):
                child = self.child(ignore)
                self.assertEqual(self.line(child), self.STARTED)
                child.send_signal(number)
                self.assertEqual(child.wait(30), 0)
                self.assertEqual(child.stdout.read().decode().splitlines()[-1], self.STOPPED)
        os.remove(path)  # nothing stalled: the child prints no more, and with one pipe for both only the poll finds it
        with open("/dev/full", "wb") as full:  # a stderr that takes nothing, as well
            for stderr in (subprocess.STDOUT, full):
                child = self.child(stderr=stderr)
                self.assertEqual(self.line(child), self.STARTED)
                child.stdout.close()
                self.assertEqual(child.wait(30), 1)
        child = self.child(every="30")  # the reader goes, then a signal comes before the next round's poll
        self.assertEqual(self.line(child), self.STARTED.replace("=1 ", "=30 "))
        time.sleep(2.5)  # past round 1
        child.stdout.close()
        child.send_signal(signal.SIGTERM)
        self.assertEqual((child.wait(30), child.stderr.read()), (0, b""))  # not 120: stdout is at the null device
        child = self.child()  # a later round's poll of a healthy pipe must not hold the watch
        self.assertEqual(self.line(child), self.STARTED)
        time.sleep(2.5)  # past round 1
        self.delivery(self.key(), 31)
        self.assertEqual(self.line(child), self.stalled()[0])

    def test_a_signal_or_a_reader_that_has_gone_ends_the_watch_in_process_with_the_handlers_restored(self):
        self.delivery(self.key(), 31)
        with mock.patch.object(dispatcher, "items", side_effect=dispatcher.Halted):
            self.assertEqual(self.free(self.watched(2)), (0, [self.STARTED, self.STOPPED], ""))
        with mock.patch.object(dispatcher, "items", side_effect=KeyboardInterrupt):
            self.assertEqual(self.watched(2)[:2], (0, [self.STARTED, self.STOPPED]))

        def interrupt():
            try:
                os.kill(os.getpid(), signal.SIGINT)
            except KeyboardInterrupt:
                self.fail("the handlers were put back before the stop line")
        out = raising(self.STOPPED, interrupt)  # a second signal, as the watch ends, is dropped
        self.assertEqual(self.watched(1, stdout=out)[:2], (0, [self.STARTED, *self.stalled(), self.STOPPED]))
        broken = mock.Mock(side_effect=BrokenPipeError)
        self.assertEqual(self.free(self.watched(1, stdout=raising("stalled", broken)))[::2], (1, self.GONE))
        with mock.patch.object(dispatcher, "items", side_effect=AssertionError):  # no round runs: no `failed` line
            self.assertEqual(self.watched(1, stdout=None), (1, [], self.GONE))
        self.assertEqual(self.free(self.watched(1, stdout=raising(self.STOPPED, broken)))[::2], (0, ""))
        armed = raising("watch\tstarted", lambda: self.assertIs(signal.getsignal(signal.SIGTERM), dispatcher.halt))
        self.assertEqual(self.watched(1, stdout=armed)[::2], (0, ""))  # the handlers are set before the start line
        for fileno in (ValueError, OSError, lambda: 9999):  # no descriptor, or one nothing holds (POLLNVAL): none gone
            out = io.StringIO()
            out.fileno = mock.Mock(side_effect=fileno)
            self.assertEqual(self.watched(2, stdout=out)[::2], (0, ""))
        out, err = io.StringIO(), raising("dispatcher:", broken)  # `vanish` finds no descriptor to point, on either
        out.fileno = err.fileno = mock.Mock(side_effect=OSError)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            dispatcher.vanish()
        with mock.patch.object(dispatcher.signal, "signal") as ignore, self.assertRaises(dispatcher.Halted):
            dispatcher.halt(signal.SIGTERM, None)  # all three signals are ignored before it ends the watch
        self.assertEqual(ignore.call_args_list, [mock.call(number, signal.SIG_IGN) for number in SIGNALS])
        for peer in (os.pipe, lambda: [end.detach() for end in socket.socketpair()]):  # POLLERR, then POLLHUP
            reader, writer = peer()
            os.close(reader)
            out, before = io.StringIO(), len(os.listdir("/proc/self/fd"))
            out.fileno = lambda: writer
            self.assertEqual(self.watched(3, stdout=out), (1, [self.STARTED, *self.stalled(), self.STOPPED], self.GONE))
            os.write(writer, b"x")  # the null device takes it, and no descriptor is left over
            self.assertEqual(os.fstat(writer).st_rdev, os.stat(os.devnull).st_rdev)
            self.assertEqual(len(os.listdir("/proc/self/fd")), before)
            os.close(writer)

    def made(self, key, text="picked up 18:08\n"):
        """A job KEY, not stalled, whose timing.md holds TEXT."""
        self.job(key, 0)
        self.add(key, text)

    def add(self, key, text):
        """Append TEXT to job KEY's timing.md."""
        with open(os.path.join(self.h.home, "evidence", "jobs", key, "timing.md"), "a") as handle:
            handle.write(text)

    def test_m_each_line_a_job_gains_is_printed_in_name_order_before_the_stall_lines_and_none_from_before_the_watch(self):
        self.jobs()
        key, real = self.key(), os.listdir
        for job in ("jobA", "jobB", "a b"):
            self.made(job)
        self.delivery(key, 29)

        def backwards(path="."):  # the jobs folder's names in reverse order, any other folder's as they come
            return sorted(real(path), reverse=True) if str(path).endswith(os.sep + "jobs") else real(path)

        def gain(_):
            self.add("jobB", "build 18:10-18:20 ok exit 0 slug=x\nship 18:21-18:22 failed exit 3\n")
            self.add("jobA", "plan-turn-r1 18:32 exit=0\ncheck 18:40 exit=124\na\ttab\n%s exit=7\n" % ("x" * 125))
            self.add("a b", "ship 18:41 exit=2\n")
            self.delivery(key, 31)
        with mock.patch.object(os, "listdir", backwards):
            code, out, _ = self.watched(2, gain)
        self.assertEqual((code, out), (0, [
            self.STARTED, "step\tjobA\tplan-turn-r1 18:32 exit=0", "stopped\tjobA\tcheck 18:40 exit=124",
            "step\tjobA\ta tab", "stopped\tjobA\t" + "x" * 120, "step\tjobB\tbuild 18:10-18:20 ok exit 0 slug=x",
            "stopped\tjobB\tship 18:21-18:22 failed exit 3", "stalled\t" + RUNNING % (key, key), self.STOPPED]))

    def test_n_a_job_with_no_timing_file_has_its_first_file_printed_whole_and_a_part_line_waits_for_its_end(self):
        self.jobs()
        self.job("jobC", 0)
        gain = {2: lambda: (self.add("jobC", "ship 18:50-18:51 failed exit 3\n"), self.job("jobD", 0)),
                3: lambda: self.add("jobD", "picked up 19:00\nhalf"), 4: lambda: self.add("jobD", " a line\n")}
        self.assertEqual(self.watched(4, lambda n: gain.get(n, bool)())[1], [
            self.STARTED, "stopped\tjobC\tship 18:50-18:51 failed exit 3", "step\tjobD\tpicked up 19:00",
            "step\tjobD\thalf a line", self.STOPPED])

    def test_o_a_replaced_cut_or_removed_file_is_held_at_its_new_end_and_a_link_folder_or_gone_job_prints_nothing(self):
        self.jobs()
        jobs, there = os.path.join(self.h.home, "evidence", "jobs"), os.path.join(self.h.home, "elsewhere")
        own = lambda name: os.path.join(jobs, name, "timing.md")
        for job, text in (("jobP", "one\n"), ("jobQ", "one\ntwo\n"), ("jobR", "old\n"), ("jobV", "v\n")):
            self.made(job, text)
        for job in ("jobS", "jobU"):
            self.job(job, 0)
        os.mkdir(own("jobU"))  # a timing.md that is a folder
        self.write(os.path.join(there, "decide.md"), "# a job\n")
        self.write(os.path.join(there, "timing.md"), "linked\n")

        def change(n):
            if n == 2:  # a longer file beside the old one, put in its place; one cut shorter in place
                self.write(own("jobP") + ".new", "one\nnew1\nnew2\n")
                os.replace(own("jobP") + ".new", own("jobP"))
                self.write(own("jobQ"), "x\n")
                os.symlink(os.path.join(there, "timing.md"), own("jobS"))
                os.symlink(there, os.path.join(jobs, "jobT"))
                shutil.rmtree(os.path.join(jobs, "jobV"))
            elif n == 3:
                self.add("jobP", "p-line\n")
                self.add("jobQ", "q-line\n")
                os.remove(own("jobR"))
            elif n == 4:
                self.write(own("jobR"), "new-one\nnew-two\n")
            elif n == 5:
                self.add("jobR", "r-line\n")
        before = len(os.listdir("/proc/self/fd"))
        code, out, _ = self.watched(5, change)
        self.assertEqual((code, out, len(os.listdir("/proc/self/fd"))), (0, [
            self.STARTED, "step\tjobP\tp-line", "step\tjobQ\tq-line", "step\tjobR\tr-line", self.STOPPED], before))

    def test_p_a_round_reads_at_most_tail_bytes_a_file_and_no_jobs_folder_means_no_step_line(self):
        self.jobs()
        self.made("jobX", "start\n")
        gain, out, rounds = {2: lambda: self.add("jobX", "aaaaaaaaa\nbbbbbbbbb\nccccccccc\n")}, io.StringIO(), []

        def count(n):  # the lines printed before round N: one a round, not all three at once
            rounds.append(len(out.getvalue().splitlines()))
            gain.get(n, bool)()
        with mock.patch.object(dispatcher, "TAIL", 16):
            self.watched(4, count, stdout=out)
        self.assertEqual(rounds, [1, 2, 3])
        self.assertEqual(out.getvalue().splitlines(), [self.STARTED, "step\tjobX\taaaaaaaaa", "step\tjobX\tbbbbbbbbb", "step\tjobX\tccccccccc",
                               self.STOPPED])
        here, other = os.getcwd(), tempfile.mkdtemp(dir=self.h.home)
        self.addCleanup(os.chdir, here)
        self.write(os.path.join(other, "J", "timing.md"), "line\n")
        os.chdir(other)  # `os.listdir(None)` would list it
        self.assertEqual(dispatcher.steps(None, {}, True), ([], {}, True))

    def test_r_a_gone_mark_a_file_that_is_not_regular_and_a_job_removed_and_made_again_each_change_what_is_printed(self):
        self.jobs()
        real, opened = os.fstat, os.open
        own = lambda name: os.path.join(self.h.home, "evidence", "jobs", name, "timing.md")
        for job in ("jobG", "jobH", "jobI"):
            self.made(job, "old line here\n")

        def faked(index, value):  # os.fstat as it is, but field INDEX of its answer is VALUE
            return mock.patch.object(os, "fstat", lambda fd: os.stat_result([*real(fd)][:index] + [value] + [*real(fd)][index + 1:10]))

        fails = {}

        def refuse(path, *args, **kwargs):  # an open whose path ends as a key of FAILS raises that error
            for end, error in fails.items():
                if path.endswith(end):
                    raise error
            return opened(path, *args, **kwargs)
        gone = {2: lambda: os.remove(own("jobG")), 3: lambda: self.write(own("jobG"), "new line one\nnew line two\n"),
                4: lambda: self.add("jobG", "tail\n")}
        with faked(1, 7):  # every file has the inode 7: only the gone mark tells the new file from the old
            out = self.watched(4, lambda n: gone.get(n, bool)())[1]
        self.assertEqual(out, [self.STARTED, "step\tjobG\ttail", self.STOPPED])
        out, before, fifo, deny = io.StringIO(), [], faked(0, stat.S_IFIFO | 0o644), mock.patch.object(os, "open", refuse)
        self.addCleanup(fifo.stop)
        self.addCleanup(deny.stop)
        skip = {2: lambda: (self.add("jobH", "more\n"), fifo.start()),  # a round with a file that is not regular, then
                3: lambda: (fifo.stop(), deny.start(), fails.update({"timing.md": PermissionError})),  # one whose
                4: lambda: (fails.clear(), fails.update({"/jobH": FileNotFoundError})),  # open fails, then one whose
                5: lambda: (deny.stop(), before.extend(out.getvalue().splitlines()))}  # folder is gone: no line, entry kept
        self.watched(5, lambda n: skip.get(n, bool)(), stdout=out)
        self.assertEqual((before, out.getvalue().splitlines()), ([self.STARTED], [self.STARTED, "step\tjobH\tmore", self.STOPPED]))
        again = {2: lambda: shutil.rmtree(os.path.dirname(own("jobI"))), 3: lambda: self.made("jobI", "again\n")}
        self.assertEqual(self.watched(3, lambda n: again.get(n, bool)())[1], [self.STARTED, "step\tjobI\tagain", self.STOPPED])

    def test_q_a_fault_after_the_step_lines_keeps_them_printed_once_and_a_fault_in_them_keeps_the_map_and_skips_the_read(self):
        self.jobs()
        self.made("jobJ")
        gain = {2: lambda: self.add("jobJ", "ship 18:21-18:22 failed exit 3\n")}
        with mock.patch.object(dispatcher, "items", side_effect=[[], OSError("gone"), []]):
            out = self.watched(3, lambda n: gain.get(n, bool)())[1]
        self.assertEqual(out, [self.STARTED, "stopped\tjobJ\tship 18:21-18:22 failed exit 3", "failed\tgone", self.STOPPED])
        key, real, calls = self.key(), dispatcher.steps, []
        self.delivery(key, 29)
        self.made("jobK")

        def steps(*args):
            calls.append(1)
            if len(calls) in (2, 4):  # round 4's fault must not print round 3's step line again
                raise OSError("jobs gone")
            return real(*args)
        gain = {2: lambda: (self.add("jobK", "build 18:21-18:22 ok exit 0\n"), self.delivery(key, 31))}
        with mock.patch.object(dispatcher, "steps", steps):
            out = self.watched(4, lambda n: gain.get(n, bool)())[1]
        self.assertEqual(out, [self.STARTED, "failed\tjobs gone", "step\tjobK\tbuild 18:21-18:22 ok exit 0",
                               "stalled\t" + RUNNING % (key, key), "failed\tjobs gone", self.STOPPED])

    def test_edge_cases_of_the_step_lines_an_empty_line_a_crlf_the_exit_words_a_full_tail_and_a_jobs_folder_made_late(self):
        self.jobs()
        jobs = os.path.join(self.h.home, "evidence", "jobs")

        def late(n):  # the jobs folder is not there in round 1
            if n == 2:
                self.write(os.path.join(jobs, "plain"), "a file named as a job\n")
                self.made("jobK", "early\n")
            elif n == 3:
                self.add("jobK", "late\n")
        self.assertEqual(self.watched(3, late)[1], [self.STARTED, "step\tjobK\tlate", self.STOPPED])
        self.made("jobE", "start\n")
        gain = {2: lambda: self.add("jobE", "\nline\r\nexit=0\nok exit 0\nexit=10 later\nfooexit=3\nexit=3x\nfailed exit 0\n")}
        step = lambda *words: ["step\tjobE\t" + word for word in words]  # a whole word `exit=N` or `failed exit N`, N not 0
        self.assertEqual(self.watched(2, lambda n: gain.get(n, bool)())[1], [
            self.STARTED, *step("line", "exit=0", "ok exit 0"), "stopped\tjobE\texit=10 later",
            *step("fooexit=3", "exit=3x", "failed exit 0"), self.STOPPED])
        self.made("jobT", "start\n")  # TAIL bytes with no newline are skipped whole
        gain = {2: lambda: self.add("jobT", "y" * 16), 3: lambda: self.add("jobT", "z\n")}
        with mock.patch.object(dispatcher, "TAIL", 16):
            out = self.watched(3, lambda n: gain.get(n, bool)())[1]
        self.assertEqual(out, [self.STARTED, "step\tjobT\tz", self.STOPPED])

    def beat(self):
        return os.path.join(self.h.home, "beat.json")

    def beaten(self):
        """The beat file, parsed."""
        with open(self.beat()) as handle:
            return json.load(handle)

    def leftovers(self):
        return [name for name in os.listdir(self.h.home) if name.endswith(".tmp")]

    def test_beat_r_a_round_rewrites_the_file_through_links_at_it_and_at_the_temporary_name_and_the_end_marks_it_stopped(self):
        self.jobs()
        key, home, old = self.key(), self.h.home, os.umask(0o022)
        self.addCleanup(os.umask, old)
        self.delivery(key, 31)
        self.job(key, 31)
        targets = [self.write(os.path.join(home, name), name) for name in ("one", "two")]
        for link, target in zip((self.beat(), os.path.join(home, ".beat.json.tmp")), targets):
            os.symlink(target, link)
        mid = []
        code, _, _ = self.watched(2, lambda n: mid.append((os.lstat(self.beat()), self.beaten())), beat_file=self.beat())
        (made, first), last = mid[0], self.beaten()
        self.assertEqual((code, stat.S_ISREG(made.st_mode), stat.S_IMODE(made.st_mode)), (0, True, 0o644))
        self.assertRegex(first.pop("beat"), r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
        self.assertEqual(first, {"every": 1, "stalled": [key], "watcher": "running"})
        kept = [open(target).read() for target in targets]
        self.assertEqual((last["watcher"], kept, self.leftovers()), ("stopped", ["one", "two"], []))

    def test_beat_s_a_status_file_that_cannot_be_written_at_start_is_exit_2_with_nothing_on_stdout_and_the_lock_freed(self):
        path = os.path.join(self.h.home, "none", "beat.json")
        self.delivery(self.key(), 31)
        code, out, err = self.watched(2, beat_file=path)
        self.assertEqual((code, out), (2, []))
        self.assertTrue(err.splitlines()[-1].startswith("dispatcher: watch: %s: cannot write: " % path), err)
        self.free()

    def test_beat_t_a_failed_write_is_named_once_while_its_text_lasts_leaves_no_temporary_file_and_closes_its_descriptor(self):
        key, real, calls, mid, left = self.key(), os.replace, [], [], []
        self.delivery(key, 31)
        first = self.stalled()

        def replace(*args):  # the start's write is the first call: those after rounds 2, 3 and 5 fail
            calls.append(1)
            if len(calls) in (3, 4, 6):
                raise OSError("no room")
            real(*args)

        def between(n):
            left.append(self.leftovers())  # a failed write has removed its temporary file by the next round
            if n == 2:
                self.delivery(key, 0)
            elif n == 5:
                mid.append(self.beaten())
        with mock.patch.object(os, "replace", replace):
            code, out, _ = self.watched(5, between, beat_file=self.beat())
        failed = "failed\tstatus: no room"
        self.assertEqual((code, out), (0, [self.STARTED, *first, "moving\t%s\tdelivery" % key, failed, failed, self.STOPPED]))
        self.assertEqual((mid[0]["watcher"], mid[0]["stalled"], left, self.leftovers()), ("running", [], [[]] * 4, []))
        write, before = os.write, len(os.listdir("/proc/self/fd"))
        for short, why in ((False, "[Errno 28] No space left on device"), (True, "short write")):
            beats = []

            def full(fd, data):  # the write after round 1 is the second beat: it fails, or takes a byte too few
                beats.append(data.startswith(b'{"beat"'))
                if beats[-1] and beats.count(True) == 2:
                    if short:
                        return write(fd, data[:-1])
                    raise OSError(28, "No space left on device")
                return write(fd, data)
            left.clear()
            with mock.patch.object(os, "write", full), self.subTest(why=why):
                out = self.watched(2, lambda n: left.append(self.leftovers()), beat_file=self.beat())[1]
                self.assertEqual((out[1], left, self.leftovers(), len(os.listdir("/proc/self/fd"))),
                                 ("failed\tstatus: " + why, [[]], [], before))

    def test_beat_u_the_file_says_failing_after_a_failed_read_running_after_a_good_one_and_stopped_when_a_signal_ends_it(self):
        key, real, calls, mid = self.key(), dispatcher.items, [], []
        self.delivery(key, 31)

        def items(*args):
            calls.append(1)
            if len(calls) == 2:
                raise OSError("gone")
            if len(calls) == 4:
                raise dispatcher.Halted
            return real(*args)
        with mock.patch.object(dispatcher, "items", items):
            code = self.watched(5, lambda n: mid.append(self.beaten()), beat_file=self.beat())[0]
        self.assertEqual([(each["watcher"], each["stalled"]) for each in [*mid, self.beaten()]],
                         [("running", [key]), ("failing", [key]), ("running", [key]), ("stopped", [key])])
        self.assertEqual(code, 0)
        calls.clear()
        replace, leaky = os.replace, io.StringIO()

        def keep(text):  # a stderr that keeps what it is given, then fails
            io.StringIO.write(leaky, text)
            raise OSError("gone")
        leaky.write = keep

        def stopped(*args):  # the third write is the `stopped` one
            calls.append(1)
            if len(calls) == 3:
                raise OSError("no room")
            replace(*args)
        with mock.patch.object(os, "replace", stopped):
            code, _, err = self.watched(1, beat_file=self.beat(), stderr=leaky)
        self.assertEqual((code, err.startswith("dispatcher: watch: %s: cannot write: " % self.beat())), (0, True))
        self.free()

    def test_beat_v_a_script_has_its_file_when_its_started_line_is_read_and_marks_it_stopped_on_sigterm(self):
        self.delivery(self.key(), 31)
        child = self.child(extra=("--status", "beat.json"), cwd=self.h.home)
        self.assertEqual(self.line(child), self.STARTED)
        self.assertEqual(self.beaten()["watcher"], "running")
        child.send_signal(signal.SIGTERM)
        self.assertEqual(child.wait(30), 0)
        self.assertEqual(self.beaten()["watcher"], "stopped")


class RestartTest(HarnessTest):
    """The watch restarts a stalled, stopped turn through `run`, within `dispatch.retries` tries, never a signing one
    (PLAN-SF-133/WRS1). A stand-in restart is an object whose poll() gives its exit (None: still running)."""
    key, write, delivery, run_list, lines = (DispatcherTest.key, DispatcherTest.write, DispatcherTest.delivery,
                                             DispatcherTest.run_list, DispatcherTest.lines)
    turn, record, stopped = RecordTest.turn, RecordTest.record, RunTest.stopped
    STARTED, STOPPED, watched, stalled = WatchTest.STARTED, WatchTest.STOPPED, WatchTest.watched, WatchTest.stalled

    def setUp(self):
        HarnessTest.setUp(self)
        self.prompt = self.h._write("a prompt.txt", "Review the fixture PR.\n")
        self.argv = os.path.join(self.h.state, "pi.argv")

    def rounds(self, count, between=None, **launch):
        """(the watch's result, the patched `launch`) of a fresh watch of COUNT rounds, `launch` given LAUNCH."""
        with mock.patch.object(dispatcher, "launch", **launch) as started:
            return self.watched(count, between), started

    def over(self, *codes):
        """`launch` keywords giving, one a call, an error in CODES as it is, else a stand-in restart of that exit."""
        return dict(side_effect=[code if isinstance(code, Exception) else mock.Mock(**{"poll.return_value": code})
                                 for code in codes])

    def test_a_stopped_review_turn_is_started_once_through_run_in_a_new_session_and_its_end_is_printed(self):
        key, _ = self.stopped()
        stalled, real, kept = self.stalled(), dispatcher.launch, []
        env = self.h.env(PYTHONPATH=yaml_path(), PI_SESSION="here", PI_EXIT="0")

        def keep(argv):
            kept.append(real(argv))
            return kept[-1]
        with mock.patch.dict(os.environ, env, clear=True):
            got, started = self.rounds(2, lambda _: [child.wait(60) for child in kept], side_effect=keep)
        self.assertEqual(got, (0, [self.STARTED, *stalled, "restart\t%s\ttry 1 of 3" % key,
                                   "moving\t%s\tdelivery" % key, "ran\t%s\texit 5" % key, self.STOPPED], ""))
        started.assert_called_once_with([sys.executable, "-B", "-I", os.path.join(PIPELINE, "dispatcher.py"), "run",
                                         key, "--worktree", self.h.wt])
        with open(self.argv, "rb") as handle:
            argv = handle.read().split(b"\0")
        self.assertEqual((b"QA-Engineer" in argv, argv[-2]), (True, b"Review the fixture PR."))
        self.assertFalse(os.path.exists(os.path.join(self.h.pipeline, key + "-review.rerun")))
        with mock.patch.object(dispatcher.subprocess, "Popen") as popen:
            dispatcher.launch(["x"])
        popen.assert_called_once_with(["x"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, start_new_session=True)

    def test_b_a_signing_a_job_a_plain_or_an_unknown_row_is_never_started_and_one_turn_runs_at_a_time(self):
        first = ["0" + self.key() for _ in range(5)]
        for key, role in zip(first, ("sign", "attest", "merge")):
            self.record(key, role, reply=None)
            self.delivery(key, 31)
        self.record(first[3], "review", agent="factory-signer")
        self.delivery(first[4], 31)
        a, b = "1" + self.key(), "2" + self.key()
        self.record(a, "review")
        self.record(b, "review")
        stalled = self.stalled()
        self.assertEqual(len(stalled), 7)
        got, started = self.rounds(2, return_value=mock.Mock(**{"poll.return_value": None}))
        self.assertEqual(got, (0, [self.STARTED, *stalled, "restart\t%s\ttry 1 of 3" % a, self.STOPPED], ""))
        self.assertEqual([call.args[0][5] for call in started.call_args_list], [a])
        with mock.patch.object(dispatcher, "PROC", os.path.join(self.h.home, "no-proc")):
            (_, out, _), started = self.rounds(2, return_value=mock.Mock())
        self.assertEqual([sum("; live=unknown\t" in row for row in out), any(row.startswith("restart") for row in out)],
                         [7, False])
        started.assert_not_called()

    def test_c_a_turn_gets_its_tries_from_the_profile_is_given_up_once_and_forgets_them_on_exit_0(self):
        key = "2" + self.key()
        self.record(key, "review")
        stalled = self.stalled()
        got, started = self.rounds(5, **self.over(1, 1, -9))
        self.assertEqual(got, (0, [self.STARTED, *stalled, "restart\t%s\ttry 1 of 3" % key, "ran\t%s\texit 1" % key,
                                   "restart\t%s\ttry 2 of 3" % key, "ran\t%s\texit 1" % key,
                                   "restart\t%s\ttry 3 of 3" % key, "ran\t%s\texit 137" % key,
                                   "gave-up\t%s\t3 of 3 tries" % key, self.STOPPED], ""))
        self.assertEqual(started.call_count, 3)
        self.h.use_profile(extra="\n[dispatch]\nretries = 1\n")
        got, started = self.rounds(3, **self.over(0, None))
        self.assertEqual(got, (0, [self.STARTED, *stalled, "restart\t%s\ttry 1 of 1" % key, "ran\t%s\texit 0" % key,
                                   "restart\t%s\ttry 1 of 1" % key, self.STOPPED], ""))
        self.assertEqual(started.call_count, 2)
        other = "1" + self.key()  # an exit of 0 forgets the tries and the given up of its key's turns alone
        self.record(other, "review")
        stalled, later = self.stalled(), {4: lambda: self.record(key, "review", "--branch", "y"),
                                          5: lambda: self.record(key, "review")}
        got, started = self.rounds(6, lambda n: later.get(n, bool)(), **self.over(1, 1, 0, 1))
        self.assertEqual(got, (0, [self.STARTED, *stalled, "restart\t%s\ttry 1 of 1" % other,
                                   "ran\t%s\texit 1" % other, "gave-up\t%s\t1 of 1 tries" % other,
                                   "restart\t%s\ttry 1 of 1" % key, "ran\t%s\texit 1" % key,
                                   "gave-up\t%s\t1 of 1 tries" % key, "restart\t%s\ttry 1 of 1" % key,
                                   "ran\t%s\texit 0" % key, "restart\t%s\ttry 1 of 1" % key,
                                   "ran\t%s\texit 1" % key, "gave-up\t%s\t1 of 1 tries" % key, self.STOPPED], ""))

    def test_d_a_start_that_fails_is_a_line_and_a_counted_try_and_a_round_that_fails_to_read_still_reaps(self):
        key = "1" + self.key()
        self.record(key, "review")
        self.record("2" + self.key(), "review")  # no start is tried for it in a round whose first start failed
        stalled = self.stalled()

        def boom(n):
            if n == 3:
                self.enterContext(mock.patch.object(dispatcher, "items", side_effect=RuntimeError("boom")))
        got, started = self.rounds(3, boom, **self.over(OSError(11, "Resource temporarily unavailable"), 0))
        self.assertEqual(got, (0, [self.STARTED, *stalled,
                                   "ran\t%s\tdid not start: [Errno 11] Resource temporarily unavailable" % key,
                                   "restart\t%s\ttry 2 of 3" % key, "failed\tboom", "ran\t%s\texit 0" % key,
                                   self.STOPPED], ""))
        self.assertEqual(started.call_count, 2)


class VerdictPatternTest(unittest.TestCase):
    """The dispatcher's verdict pattern and the turn tool's (`local verdict=` in pi-review.sh) find the same lines."""

    def test_the_pattern_finds_the_lines_of_the_turn_tool_s_pattern_and_no_others(self):
        with open(os.path.join(HERE, "pi-review.sh"), encoding="utf-8") as handle:
            (pattern,) = re.findall(r"local verdict='([^']*)'", handle.read())
        found = ("VERDICT: ACCEPT", "verdict: revise", "  **VERDICT:** x", "> APPROVE", "# REJECT.", "ACCEPT", "REVISE",
                 "\tACCEPT", "\vACCEPT", "\fACCEPT", "\rACCEPT")  # the tool's [[:space:]]
        lost = ("APPROVED", "approve", "the VERDICT: no", "  - VERDICT: x", "")
        for line in found + lost:
            with self.subTest(line=line):
                grep = subprocess.run(["grep", "-E", "-q", "-a", "--", pattern], input=line + "\n", text=True)
                self.assertEqual((grep.returncode == 0, bool(dispatcher.VERDICT.search(line))), (line in found,) * 2)


class RunnerTest(unittest.TestCase):
    """The runner (PLAN-SF-106/RUN2): a command in a new session, bounded, its whole session ended on expiry."""
    GRAND = "import time; time.sleep(60)"  # leaves the child's group and ignores SIGTERM: only SIGKILL ends it
    CHILD = ("import os, signal, subprocess, sys\n"  # writes its own pid and the grandchild's to the file it is given
             "grand = subprocess.Popen([sys.executable, '-c', %r], preexec_fn=lambda: (os.setpgid(0, 0), "
             "signal.signal(signal.SIGTERM, signal.SIG_IGN)))\n"
             "open(sys.argv[1], 'w').write('%%d %%d' %% (os.getpid(), grand.pid))\n"
             "grand.wait()\n") % GRAND
    LATE = ("import os, signal, subprocess, sys, time\n"  # on SIGTERM it starts a process in its session and exits
            "def join(*_):\n"
            "    open(sys.argv[1], 'w').write(str(subprocess.Popen([sys.executable, '-c', %r]).pid))\n"
            "    os._exit(0)\n"
            "signal.signal(signal.SIGTERM, join)\ntime.sleep(60)\n") % GRAND

    def alive(self, pid):
        """True while PID is a process that is not a zombie; read from /proc, not by the runner's own `session`."""
        try:
            with open("/proc/%d/stat" % pid, "rb") as handle:
                return handle.read().rpartition(b")")[2].split()[0] != b"Z"
        except OSError:
            return False

    def test_bound_counts_the_tool_s_three_tries_and_its_constants_are_the_tool_s_figures(self):
        for ci_wait, want in ((0, 5040), (1500, 9540)):
            with self.subTest(ci_wait=ci_wait):
                self.assertEqual(dispatcher.bound(1500, ci_wait), want)
        with open(os.path.join(PIPELINE, "pi-review.sh")) as handle:
            tool = handle.read()
        for name, pattern in (("TRIES", r"try <= (\d+)"), ("WAIT", r"sleep \$\(\( try \* (\d+) \)\)"),
                              ("KILL_AFTER", r"--kill-after=(\d+)")):
            with self.subTest(name=name):
                self.assertEqual(getattr(dispatcher, name), int(re.search(pattern, tool).group(1)))
        self.assertEqual((dispatcher.LOADS, dispatcher.KILL_WAIT), (120, 30))  # the plan's own figures

    def test_seconds_takes_unset_and_empty_as_the_default_and_refuses_what_is_not_whole_seconds_from_1(self):
        for value, default, want in ((None, 1500, 1500), ("", 1500, 1500), ("60", 1500, 60), ("25m", 1500, None),
                                     ("0", 1500, None), (None, "25m", None)):
            with self.subTest(value=value, default=default), mock.patch.dict(os.environ):
                os.environ.pop("REVIEW_TIMEOUT", None)
                if value is not None:
                    os.environ["REVIEW_TIMEOUT"] = value
                if want is None:
                    with self.assertRaisesRegex(ValueError, "^REVIEW_TIMEOUT is not whole seconds from 1$"):
                        dispatcher.seconds("REVIEW_TIMEOUT", default)
                else:
                    self.assertEqual(dispatcher.seconds("REVIEW_TIMEOUT", default), want)

    def test_run_bounded_ends_a_session_whose_process_left_its_group_and_ignored_sigterm_and_returns_124(self):
        begin = time.monotonic()
        with tempfile.TemporaryDirectory() as folder:
            code = dispatcher.run_bounded([sys.executable, "-c", self.CHILD, os.path.join(folder, "grand")], 1, 1)
            took = time.monotonic() - begin
            with open(os.path.join(folder, "grand")) as handle:
                child, grand = map(int, handle.read().split())
        self.assertEqual(code, 124)
        self.assertTrue(2 <= took < 4, took)  # the bound of 1 s, then the kill wait of 1 s; no further wait
        while self.alive(grand) and time.monotonic() < begin + 10:  # init reaps it later
            time.sleep(0.05)
        self.assertFalse(self.alive(grand))  # found by its pid, not by the runner's reading of the session
        self.assertEqual(dispatcher.session(child), [])

    def test_run_bounded_gives_the_child_s_exit_or_128_plus_its_signal_and_starts_it_alone_in_a_new_session(self):
        own = "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"
        for code, want in (("import sys; sys.exit(3)", 3), (own, 143), ("pass", 0)):
            argv = [sys.executable, "-c", code]
            with self.subTest(want=want), mock.patch.object(dispatcher.os, "kill") as kill, \
                    mock.patch.object(dispatcher.subprocess, "Popen", wraps=subprocess.Popen) as popen:
                self.assertEqual(dispatcher.run_bounded(argv, 30, 1), want)
            kill.assert_not_called()  # a child that ends before the bound is never signalled
            self.assertEqual((popen.call_args.args, popen.call_args.kwargs), ((argv,), {"start_new_session": True}))

    def test_session_lists_the_pids_of_the_session_and_skips_zombies_and_unreadable_entries(self):
        stats = {"11": "11 (a) S 2 3 7 0", "12": "12 (a) Z 2 3 7 0", "13": "13 (a) S 7 7 9 0",  # live, zombie, decoy
                 "14": "14 (b) c) R 2 3 7 0", "15": "garbage", "17": "17 (a) S 2 3 x 0"}  # `)` in a name; junk
        stats["+9"] = "9 (a) S 2 3 7 0"  # not a pid, though int() reads it as one
        with tempfile.TemporaryDirectory() as proc:
            for name, text in {**stats, "16": None}.items():  # 16 has no stat file
                os.makedirs(os.path.join(proc, name))
                if text:
                    with open(os.path.join(proc, name, "stat"), "w") as handle:
                        handle.write(text)
            self.assertEqual(sorted(dispatcher.session(7, proc)), [11, 14])
            self.assertEqual(dispatcher.session(7, os.path.join(proc, "missing")), [])

    def test_run_bounded_carries_on_past_a_process_that_ended_or_refuses_a_signal_and_signals_in_order(self):
        """`ghost` ends before its signal and `other` refuses it: each is passed over, and the session is listed anew
        for each pass: SIGTERM, the kill wait, SIGKILL, then no more wait; the child is signalled in both passes."""
        ghost, other, events, made, real = 2 ** 22 + 1, 2 ** 22 + 2, [], [], os.kill
        popen = subprocess.Popen
        def kill(pid, number):
            events.append(number)
            if pid in (ghost, other):
                raise (ProcessLookupError if pid == ghost else PermissionError)(pid)
            real(pid, number)
        with mock.patch.object(dispatcher, "session", return_value=[ghost, other]) as listing, \
                mock.patch.object(dispatcher.os, "kill", side_effect=kill), \
                mock.patch.object(dispatcher, "time") as clock, mock.patch.object(
                    dispatcher.subprocess, "Popen", side_effect=lambda *a, **k: made.append(popen(*a, **k)) or made[0]):
            clock.sleep.side_effect = events.append
            self.assertEqual(dispatcher.run_bounded([sys.executable, "-c", self.GRAND], 1, 4, "/fake"), 124)
        self.assertEqual(events, [signal.SIGTERM] * 3 + [4] + [signal.SIGKILL] * 3 + [0])  # three pids a pass
        self.assertEqual([call.args[1] for call in listing.call_args_list], ["/fake"] * 2)
        self.assertIsNotNone(made[0].returncode)  # the child is reaped: its Popen is held, so no collection does it

    def test_run_bounded_lists_the_session_again_after_sigterm_and_ends_a_process_that_joined_it_since(self):
        """The first listing holds the child alone; the process the child starts on SIGTERM is in the second only."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "late")
            self.assertEqual(dispatcher.run_bounded([sys.executable, "-c", self.LATE, path], 1, 1), 124)
            with open(path) as handle:
                late = int(handle.read())
            end = time.monotonic() + 10
            while self.alive(late) and time.monotonic() < end:  # init reaps it later
                time.sleep(0.05)
            self.assertFalse(self.alive(late))


class ReadyTest(HarnessTest):
    def key(self):
        return uuid.uuid4().hex[:16]

    def entry(self, slug, word="ready", state=0):
        """A packet_states entry: (full id, word, why, title, plan file, attempt state, slug)."""
        return ("PLAN-SF-9/" + slug, word, "", "a title", "plan-%s.md" % slug, state, slug)

    def line(self, entry):
        return "\t".join(("ready", "packet", entry[0], entry[6], str(entry[5]), entry[4]))

    def delivery(self, slug, minutes):
        """A delivery row for SLUG: its reply, the newest file, MINUTES old."""
        path = os.path.join(self.h.pipeline, slug + "-review.out")
        with open(path, "w") as handle:
            handle.write(REPLY)
        os.utime(path, (time.time() - minutes * 60,) * 2)

    job = DispatcherTest.job  # a job under <evidence root>/jobs: its decide note and reply, MINUTES old
    write = DispatcherTest.write

    def blocked(self, name, line=None, by=None, extra=()):
        """A job NAME whose decide.md has LINE, else `Blocked by: BY`, and whose files are all 90 minutes old."""
        folder = self.job(name, 90, *extra)
        text = "# %s: a job\n\n%s\n" % (name, line or "Blocked by: %s" % by)
        self.write(os.path.join(folder, "decide.md"), text, 90)
        return folder

    def landed(self, name, merge="Merge commit: abc1234\n"):
        """The landing of the job folder NAME, 60 minutes old."""
        path = os.path.join(self.h.home, "evidence", "jobs", name, "landed.md")
        return self.write(path, "# %s: landed\n\n%s" % (name, merge), 60)

    def jobline(self, name, tail=""):
        return "ready\tjob\t%s\t%s\t0\t-%s\n" % (name, name, tail)

    def verb(self, name, *args, entries=None, plan_home=None):
        """(exit code, stdout, stderr) of `dispatcher.py NAME ARGS` in this process under the harness's HOME, with
        --worktree added unless ARGS hold one; ENTRIES, a list or a function, replaces packet_states (kept in
        self.states) and PLAN_HOME is FACTORY_PLAN_HOME."""
        argv = ["dispatcher.py", name, *args] + ([] if "--worktree" in args else ["--worktree", self.h.wt])
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": self.h.home}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), contextlib.ExitStack() as stack:
            os.environ.pop("FACTORY_PLAN_HOME", None)
            if plan_home:
                os.environ["FACTORY_PLAN_HOME"] = plan_home
            if entries is not None:
                self.states = stack.enter_context(mock.patch.object(
                    next_packet, "packet_states", side_effect=entries if callable(entries) else (lambda *a: (entries, []))))
            code = dispatcher.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_ready_prints_a_line_for_each_ready_packet_in_the_answer_s_order_and_a_second_run_prints_the_same(self):
        first, second = self.entry(self.key() + ".a-b"), self.entry(self.key(), state=1)
        want = (0, "\n".join(map(self.line, (first, second))) + "\n", "")
        self.assertEqual(self.verb("ready", entries=[first, second]), want)
        self.assertEqual(self.verb("ready", entries=[first, second]), want)

    def test_ready_prints_nothing_for_a_packet_that_is_blocked_landed_archived_or_started_nor_for_no_packet(self):
        ready = self.entry(self.key())
        others = [self.entry(self.key(), word) for word in ("blocked", "landed", "archived", "started")]
        self.assertEqual(self.verb("ready", entries=others + [ready] + others), (0, self.line(ready) + "\n", ""))
        self.assertEqual(self.verb("ready", entries=[]), (0, "", ""))

    def test_a_packet_the_start_check_refuses_is_not_listed_and_the_check_gets_the_loaded_profile_and_worktree(self):
        ready, refused = self.entry(self.key()), self.entry(self.key(), "refused")
        found = self.verb("ready", entries=lambda values, jobs, only, start=None: (
            [ready, refused if start else self.entry(refused[6])], []))
        self.assertEqual(found, (0, self.line(ready) + "\n", ""))
        values, jobs, only, start = self.states.call_args.args
        self.assertEqual((only, start[1], start[0].values), (None, self.h.wt, values))

    def test_a_read_that_fails_exits_2_with_one_ready_line_and_nothing_on_stdout_even_after_a_ready_entry(self):
        def broken(*args):
            yield self.entry(self.key())
            raise next_packet.Unreadable("late")
        for error in (next_packet.Unreadable("the page\nis gone"), NameError("a validator fault")):
            self.assertEqual(self.verb("ready", entries=mock.Mock(side_effect=error)),
                             (2, "", "dispatcher: ready: %s\n" % dispatcher.plainly(error)))
        self.assertEqual(self.verb("ready", entries=lambda *a: (broken(), [])), (2, "", "dispatcher: ready: late\n"))

    def test_a_slug_that_is_not_one_plain_word_is_skipped_with_one_stderr_line_beside_a_plain_slug_that_prints(self):
        plain = self.entry(self.key())
        bad = [self.entry("a;b"), self.entry("a\nb")]
        self.assertEqual(self.verb("ready", entries=bad + [plain]), (0, self.line(plain) + "\n", (
            "dispatcher: a;b is not a plain word: skipped\ndispatcher: a b is not a plain word: skipped\n")))

    def test_the_jobs_folder_is_the_plan_home_s_jobs_when_it_is_set_else_the_evidence_root_s(self):
        home = os.path.join(self.h.home, "plans-" + self.key())
        self.assertEqual(self.verb("ready", entries=[], plan_home=home), (0, "", ""))
        self.assertEqual(self.states.call_args.args[1], os.path.join(home, "jobs"))
        self.assertEqual(self.verb("ready", entries=[]), (0, "", ""))
        self.assertEqual(self.states.call_args.args[1], os.path.join(self.h.home, "evidence", "jobs"))

    def test_ready_writes_no_bytecode_cache_for_the_pipeline_the_validator_or_a_standard_library_module(self):
        cache, env = tempfile.mkdtemp(dir=self.h.home), self.h.env()
        del env["PYTHONDONTWRITEBYTECODE"]  # the harness's own flag must not do the work
        done = subprocess.run([sys.executable, "-I", "-X", "pycache_prefix=" + cache, TOOL, "ready", "--worktree",
                               self.h.wt], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout, len(done.stderr.splitlines())), (2, "", 1))
        self.assertIn("PLAN-INDEX.md", done.stderr)
        written = [os.path.join(folder, name) for folder, _, names in os.walk(cache) for name in names]
        for source in (PIPELINE, os.path.join(self.h.tree, "Knowledge", "Plans"), os.path.dirname(json.__file__)):
            self.assertEqual([path for path in written if path.startswith(cache + os.path.realpath(source) + os.sep)], [])

    def test_ready_takes_no_other_argument_exits_2_with_the_usage_line_and_a_refused_profile_exits_4(self):
        for args in (("extra",), ("--every", "5"), ("--worktree",)):
            with self.subTest(args=args):
                self.assertEqual(self.verb("ready", *args), (2, "", WATCH_USAGE + "\n"))
        want = self.verb("list", "--worktree", self.h.home)
        self.assertEqual(want[:2], (4, ""))
        self.assertEqual(self.verb("ready", "--worktree", self.h.home), want)

    def test_a_packet_with_a_delivery_row_shown_or_hidden_is_not_listed_and_a_row_for_a_blocked_one_changes_nothing(self):
        a, b, c, d, e = (self.key() for _ in range(5))
        self.delivery(a, 5000)  # stale: `rows` hides it unless told
        self.delivery(b, 5)
        self.delivery(e, 5)
        entries = [self.entry(a), self.entry(b), self.entry(c), self.entry(e, "blocked"), self.entry(d)]
        self.assertEqual(self.verb("ready", entries=entries),
                         (0, "\n".join(map(self.line, (entries[2], entries[4]))) + "\n", ""))

    def test_a_failing_read_of_the_delivery_rows_exits_2_with_one_ready_line_and_nothing_on_stdout(self):
        with mock.patch.object(dispatcher.delivery_status, "rows", side_effect=OSError("no rows")):
            self.assertEqual(self.verb("ready", entries=[self.entry(self.key())]),
                             (2, "", "dispatcher: ready: no rows\n"))

    def test_a_packet_a_live_process_names_is_not_listed_while_it_runs_and_is_listed_again_when_it_has_exited(self):
        c, d, f = self.entry(self.key()), self.entry(self.key()), self.entry(self.key())
        sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
        carriers = [subprocess.Popen(sleeper + [c[6]]),  # its prompt in the work folder names F, as `list` reads it
                    subprocess.Popen(sleeper + [os.path.join(self.h.pipeline, f[6] + "-review.txt")])]
        try:
            self.assertEqual(self.verb("ready", entries=[c, d, f]), (0, self.line(d) + "\n", ""))
        finally:
            for carrier in carriers:
                carrier.kill()
                carrier.wait()
        want = "".join(self.line(each) + "\n" for each in (c, d, f))
        self.assertEqual(self.verb("ready", entries=[c, d, f]), (0, want, ""))

    def test_a_missing_process_table_lists_every_ready_packet_with_live_unknown_after_its_last_cell(self):
        entries = [self.entry(self.key()) for _ in range(4)]
        with mock.patch.object(dispatcher, "PROC", os.path.join(self.h.home, "no-proc")):
            found = self.verb("ready", entries=entries)
        self.assertEqual(found, (0, "".join(self.line(each) + "\tlive=unknown\n" for each in entries), ""))


    def test_a_job_whose_first_blocked_by_line_names_a_landed_job_folder_is_listed_after_the_packets_in_name_order(self):
        packet, (a, b, c), other = self.entry(self.key()), sorted(self.key() for _ in range(3)), self.key()
        self.landed(BlockerTest.BUG_CYCLE.split()[2])  # the id the bug-cycle line names
        self.landed(other)
        self.blocked(c, by=other)
        self.blocked(b, line=BlockerTest.BUG_CYCLE)
        self.job(a, 90)  # a decide note with no Blocked by line
        found = self.verb("ready", entries=[packet])
        self.assertEqual(found, (0, self.line(packet) + "\n" + self.jobline(b) + self.jobline(c), ""))

    def test_a_job_whose_blocker_has_no_merge_line_or_is_missing_or_that_is_stopped_or_landed_by_packets_is_not_listed(self):
        landed, bare, gone, control = (self.key() for _ in range(4))
        self.landed(landed)
        self.landed(bare, "No merge here\n")
        self.blocked(self.key(), by=bare)
        self.blocked(self.key(), by=gone)
        self.blocked(self.key(), by=landed, extra=("stopped.md",))
        self.blocked(self.key(), by=landed, extra=("change-x.md", "landed-x.md"))
        self.blocked(control, by=landed)
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(control), ""))

    def test_a_folder_that_is_not_one_plain_word_or_a_blocker_that_climbs_out_is_not_read_and_a_plain_job_is_listed(self):
        landed, plain, outside = self.key(), self.key(), self.key()
        self.landed(landed)
        self.write(os.path.join(self.h.home, "evidence", "x", "landed.md"), "Merge commit: abc1234\n", 60)
        self.blocked("a;b", by=landed)
        self.blocked(outside, by="../x")
        self.blocked(plain, by=landed)
        self.assertEqual(self.verb("ready", entries=[]),
                         (0, self.jobline(plain), "dispatcher: a;b is not a plain word: skipped\n"))

    def test_a_missing_jobs_folder_lists_no_job_and_a_missing_job_reader_prints_its_line_first_and_a_failed_read_last(self):
        packet, name, landed = self.entry(self.key()), self.key(), self.key()
        self.assertEqual(self.verb("ready", entries=[packet]), (0, self.line(packet) + "\n", ""))
        self.landed(landed)
        self.blocked(name, by=landed)
        self.assertEqual(self.verb("ready", entries=[packet]), (0, self.line(packet) + "\n" + self.jobline(name), ""))
        reader = "dispatcher: workflow/tools/status.py is not beside pipeline/: no job is listed\n"
        with mock.patch.object(dispatcher, "job_reader", return_value=None):
            self.assertEqual(self.verb("ready", entries=[packet]), (0, self.line(packet) + "\n", reader))
            self.assertEqual(self.verb("ready", entries=mock.Mock(side_effect=OSError("late"))),
                             (2, "", reader + "dispatcher: ready: late\n"))

    def test_a_job_a_live_process_names_is_not_listed_while_it_runs_and_a_missing_process_table_says_live_unknown(self):
        name, landed = self.key(), self.key()
        self.landed(landed)
        self.blocked(name, by=landed)
        carrier = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", name])
        try:
            self.assertEqual(self.verb("ready", entries=[]), (0, "", ""))
        finally:
            carrier.kill()
            carrier.wait()
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(name), ""))
        with mock.patch.object(dispatcher, "PROC", os.path.join(self.h.home, "no-proc")):
            self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(name, "\tlive=unknown"), ""))

    def test_a_job_folder_that_is_a_link_or_whose_decide_note_is_a_link_is_not_read_beside_a_plain_job_that_is_listed(self):
        landed, plain, linked, noted, text = (self.key() for _ in range(5))
        self.landed(landed)
        folder = self.blocked(plain, by=landed)
        os.symlink(folder, os.path.join(os.path.dirname(folder), linked))
        note = self.blocked(noted, by=landed)
        os.replace(os.path.join(note, "decide.md"), os.path.join(self.h.home, text))
        os.symlink(os.path.join(self.h.home, text), os.path.join(note, "decide.md"))
        self.assertEqual(self.verb("ready", entries=[]),
                         (0, self.jobline(plain), "dispatcher: %s is a link: skipped\n" % linked))

    def held(self, name, by, minutes, text="", **claim):
        """A job NAME blocked by BY, its files MINUTES old, its decide.md holding TEXT after the blocker line."""
        folder = self.job(name, minutes, **claim)
        self.write(os.path.join(folder, "decide.md"), "# %s: a job\n\nBlocked by: %s\n%s" % (name, by, text), minutes)

    def test_a_job_with_a_file_newer_than_its_blockers_landing_is_not_listed_equal_a_sub_folder_file_or_no_listing_is(self):
        packet, landed = self.entry(self.key()), self.key()
        new, equal, old, empty = sorted(self.key() for _ in range(4))
        at = os.stat(self.landed(landed)).st_mtime_ns
        self.blocked(new, by=landed)
        self.write(os.path.join(self.h.home, "evidence", "jobs", new, "new.txt"), "", 30)
        folder = self.blocked(equal, by=landed)
        os.utime(self.write(os.path.join(folder, "edge.txt"), ""), ns=(at, at))
        self.write(os.path.join(folder, "sub", "deep.txt"), "", 10)
        self.blocked(old, by=landed)
        self.blocked(empty, by=landed)
        real = dispatcher.stamps
        with mock.patch.object(dispatcher, "stamps", lambda path: {} if os.path.basename(path) == empty else real(path)):
            found = self.verb("ready", entries=[packet])
        self.assertEqual(found, (0, self.line(packet) + "\n" + "".join(map(self.jobline, (equal, old, empty))), ""))

    def test_a_job_with_a_claim_under_120_minutes_old_is_not_listed_and_one_with_a_stale_claim_is(self):
        landed, fresh, stale = self.key(), self.key(), self.key()
        self.landed(landed)
        self.held(fresh, landed, 130, held=100)
        self.held(stale, landed, 130, held=121)
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(stale), ""))

    def test_a_job_waiting_for_the_owner_is_not_listed_and_one_on_a_default_or_with_the_owner_s_answer_is(self):
        landed, owner, default, answered = sorted(self.key() for _ in range(4))
        self.landed(landed)
        self.held(owner, landed, 90, "\nOwner decision: pick\nOwner-only: a secret\n")
        self.held(default, landed, 90, "\nOwner decision: pick\nDefault: the first\n")
        self.held(answered, landed, 90, "\nOwner decision: pick\nOwner-only: a secret\nOwner's answer: the first\n")
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(default) + self.jobline(answered), ""))

    def closer(self, name, text, minutes=60, merge="Merge commit: abc1234\n"):
        """A job NAME whose landing and decide.md, which holds TEXT, are MINUTES old; the path of its decide.md."""
        folder = os.path.join(self.h.home, "evidence", "jobs", name)
        self.write(os.path.join(folder, "landed.md"), "# %s: landed\n\n%s" % (name, merge), minutes)
        return self.write(os.path.join(folder, "decide.md"), "# %s: a job\n\n%s\n" % (name, text), minutes)

    def test_a_job_blocked_by_a_name_with_no_landed_folder_is_listed_once_a_landed_job_closes_it_and_one_blocked_by_an_unclosed_name_is_not(self):
        b, waits, other = self.key(), self.key(), self.key()
        self.job(b, 150)  # a folder B with a decide note and no landing: it has not landed
        self.closer(self.key(), "Closes: %s (the dispatcher)" % b)
        self.held(waits, b, 150)
        self.held(self.key(), other, 150)
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(waits), ""))

    def test_a_closes_line_that_is_not_exactly_the_name_or_a_closer_with_no_merge_line_closes_nothing_beside_a_plain_closer_that_does(self):
        b, c, waits, control = (self.key() for _ in range(4))
        for text in ("Closes: %sx", "Closes: %s-more", "Closes:%s", " Closes: %s", "Closes: %s\r\n"):
            self.closer(self.key(), text % b)
        self.closer(self.key(), "Closes: " + b, merge="No merge here\n")
        self.closer(self.key(), "Closes: " + c)
        self.held(waits, b, 150)
        self.held(control, c, 150)
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(control), ""))

    def test_the_earliest_landing_of_the_jobs_that_close_a_name_counts_whichever_job_name_holds_it(self):
        b, c, k1, k2, k3, k4 = (self.key() for _ in range(6))
        self.closer("a-" + k1, "Closes: " + b, 60)
        self.closer("z-" + k2, "Closes: " + b, 120)
        self.closer("a-" + k3, "Closes: " + c, 120)
        self.closer("z-" + k4, "Closes: " + c, 60)
        listed = sorted(self.key() for _ in range(2))
        self.held(self.key(), b, 90)
        self.held(self.key(), c, 90)
        self.held(listed[0], b, 150)
        self.held(listed[1], c, 150)
        self.assertEqual(self.verb("ready", entries=[]), (0, "".join(map(self.jobline, listed)), ""))

    def test_a_closing_job_whose_decide_note_or_folder_is_a_link_closes_nothing_and_a_failed_listing_closes_nothing_and_the_verb_goes_on(self):
        c, e, f, landed, home = self.key(), self.key(), self.key(), self.key(), self.h.home
        waits_c, waits_e, waits_f, waits_l = sorted(self.key() for _ in range(4))
        self.closer(self.key(), "Closes: " + c)
        note = self.closer(self.key(), "")
        os.remove(note)
        os.symlink(self.write(os.path.join(home, "e.md"), "Closes: %s\n" % e), note)
        self.write(os.path.join(home, "outside", "landed.md"), "Merge commit: abc1234\n", 60)
        self.write(os.path.join(home, "outside", "decide.md"), "Closes: %s\n" % f, 60)
        os.symlink(os.path.join(home, "outside"), os.path.join(home, "evidence", "jobs", self.key()))
        self.landed(landed)
        for name, by in ((waits_c, c), (waits_e, e), (waits_f, f), (waits_l, landed)):
            self.held(name, by, 150)
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(waits_c) + self.jobline(waits_l), ""))
        real, seen, jobs = os.listdir, [], os.path.realpath(os.path.join(home, "evidence", "jobs"))

        def listing(path="."):  # the second listing of the jobs folder is the closers'
            if os.path.realpath(path) == jobs:
                seen.append(path)
                if len(seen) == 2:
                    raise OSError("busy")
            return real(path)
        with mock.patch.object(os, "listdir", listing):
            self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(waits_l), ""))
        self.assertEqual(len(seen), 2)

    def test_a_closing_scan_is_read_once_a_call_never_when_a_landed_folder_decides_and_a_second_call_scans_afresh(self):
        b, d, landed, w_l, w_b, w_d = (self.key() for _ in range(6))
        v, x1, x2, y = sorted(self.key() for _ in range(4))
        decide = lambda name: os.path.join(self.h.home, "evidence", "jobs", name, "decide.md")

        def run(closing):  # the verb's output and the opens of the decide.md of the job CLOSING
            with mock.patch.object(os, "open", wraps=os.open) as seen:
                found = self.verb("ready", entries=[])
            return found, [call.args[0] for call in seen.call_args_list if call.args[0] == decide(closing)]
        self.landed(landed)
        self.closer(w_l, "Closes: " + landed, 120)  # an earlier landing that the landed folder must outweigh
        self.held(v, landed, 90)
        self.job(self.key(), 90)  # a job with no blocker scans nothing
        self.assertEqual(run(w_l), ((0, self.jobline(v), ""), []))
        self.closer(w_b, "Closes: " + b)
        for name, by in ((x1, b), (x2, b), (y, d)):
            self.held(name, by, 150)
        self.assertEqual(run(w_b), ((0, "".join(map(self.jobline, (v, x1, x2))), ""), [decide(w_b)]))
        self.closer(w_d, "Closes: " + d)
        self.assertEqual(run(w_d), ((0, "".join(map(self.jobline, (v, x1, x2, y))), ""), [decide(w_d)]))

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of mode 0")
    def test_a_closing_job_whose_decide_note_cannot_be_read_closes_nothing_beside_a_plain_closer_that_does(self):
        c, g, waits_c, waits_g = (self.key() for _ in range(4))
        self.closer(self.key(), "Closes: " + c)
        os.chmod(self.closer(self.key(), "Closes: " + g), 0)
        self.held(waits_c, c, 150)
        self.held(waits_g, g, 150)
        self.assertEqual(self.verb("ready", entries=[]), (0, self.jobline(waits_c), ""))


class BlockerTest(unittest.TestCase):
    LANDED = "# %s: landed\n\nPull request: 7\n\nMerge commit: abc1234\n\nDate: 2026-12-31\n"  # as record_merge.py writes it
    MERGE = "Merge commit: abc1234\n"
    BUG_CYCLE = ("Blocked by: 2026-12-25-the-factory-has-no-dispatcher-that-picks-up (the dispatcher). Goes on its own "
                 "when that lands (Decisions/delivery-workflow.md, entries 10 and 11).")

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.jobs = os.path.join(self.root, "jobs")

    def key(self):
        return uuid.uuid4().hex[:16]

    def file(self, *parts, text=""):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(text.encode() if isinstance(text, str) else text)
        return path

    def landed(self, name, text=None):
        return self.file("jobs", name, "landed.md", text=self.LANDED % name if text is None else text)

    def pipe(self, *parts):
        path = os.path.join(self.root, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.mkfifo(path)
        return path

    def test_head_gives_the_first_bytes_of_a_regular_file_all_of_a_short_or_exact_one_and_replacement_text_for_a_bad_byte(self):
        size = dispatcher.TAIL
        for text, want in (("a" * size + "0123456789", "a" * size), ("b" * size, "b" * size), ("short\n", "short\n"),
                           ("", ""), (b"a\xffb", "a\ufffdb")):
            with self.subTest(len(text)):
                self.assertEqual(dispatcher.head(self.file("f", text=text)), want)
        self.assertEqual(dispatcher.head(self.file("g", text="0123456789"), 3), "012")

    def test_head_gives_an_empty_string_for_a_link_a_dangling_link_and_a_missing_file_but_the_target_gives_its_text(self):
        target, missing = self.file("target", text="text\n"), os.path.join(self.root, "none")
        os.symlink(target, os.path.join(self.root, "link"))
        os.symlink(missing, os.path.join(self.root, "dangling"))
        self.assertEqual([dispatcher.head(os.path.join(self.root, name)) for name in ("target", "link", "dangling", "none")],
                         ["text\n", "", "", ""])

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of mode 0")
    def test_head_gives_an_empty_string_for_a_file_that_cannot_be_read(self):
        path = self.file("closed", text="text\n")
        os.chmod(path, 0)
        self.assertEqual(dispatcher.head(path), "")

    def test_head_opens_without_following_a_link_or_waiting_and_closes_every_descriptor_for_a_file_a_folder_a_link_and_a_gap(self):
        paths = [self.file("f", text="text\n"), self.root, os.path.join(self.root, "none")]
        os.symlink(paths[0], os.path.join(self.root, "l"))
        before = len(os.listdir(dispatcher.PROC + "/self/fd"))
        with mock.patch.object(os, "open", wraps=os.open) as opened:
            for each in paths + [os.path.join(self.root, "l")]:
                dispatcher.head(each)
        self.assertEqual(len(os.listdir(dispatcher.PROC + "/self/fd")), before)
        wanted = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        self.assertEqual([call.args[1] & wanted for call in opened.call_args_list], [wanted] * 4)

    def test_blocker_gives_the_word_of_the_first_line_that_starts_blocked_by_and_none_when_that_line_does_not_fit(self):
        for text, want in (
                ("# a job\n\n" + self.BUG_CYCLE + "\n", "2026-12-25-the-factory-has-no-dispatcher-that-picks-up"),
                (self.BUG_CYCLE, "2026-12-25-the-factory-has-no-dispatcher-that-picks-up"),
                ("Blocked by: B", "B"), ("Blocked by:\tB", "B"), ("Blocked by: \tB x", "B"), ("x\nBlocked by: B\ny", "B"),
                ("Blocked by:B", None), ("  Blocked by: B", None), ("see Blocked by: B", None), ("Blocked by: B\r\n", None),
                ("Blocked by:", None), ("Blocked by: ", None), ("", None), ("Blocked by: ../x", None),
                ("Blocked by: a/b", None), ("Blocked by: a;b", None), ("Blocked by: .hidden", None),
                ("x Blocked by: A\nBlocked by: B", "B"), ("Blocked by: A\nBlocked by: a;b", "A"), ("Blocked by: a;b\nBlocked by: B", None)):
            with self.subTest(text):
                self.assertEqual(dispatcher.blocker(text), want)

    def test_landed_at_gives_the_time_of_a_landed_file_that_holds_a_merge_line_wherever_it_sits_and_none_otherwise(self):
        job, brief, bare, wrong = self.key(), self.key(), self.key(), self.key()
        for name, text in ((job, None), (brief, self.MERGE), (bare, "# landed\n\nNo merge here\n"),
                           (wrong, "# landed\n\nMerge commit: xyz\n")):
            path = self.landed(name, text)
            os.utime(path, ns=(1_700_000_000_000_000_001,) * 2)
        want = os.lstat(os.path.join(self.jobs, job, "landed.md")).st_mtime_ns
        self.assertEqual(want, 1_700_000_000_000_000_001)
        self.assertEqual([dispatcher.landed_at(self.jobs, name) for name in (job, brief, bare, wrong, self.key())],
                         [want, want, None, None, None])

    def test_landed_at_gives_none_for_a_landed_file_that_is_a_link_or_in_a_folder_that_is_a_link(self):
        out, linked, folder = self.file("out", text=self.MERGE), self.key(), self.key()
        self.landed(self.key())
        os.makedirs(os.path.join(self.jobs, linked))
        os.symlink(out, os.path.join(self.jobs, linked, "landed.md"))
        self.landed("real")
        os.symlink(os.path.join(self.jobs, "real"), os.path.join(self.jobs, folder))
        self.assertEqual([dispatcher.landed_at(self.jobs, name) for name in (linked, folder)], [None, None])
        self.assertIsNotNone(dispatcher.landed_at(self.jobs, "real"))

    def test_landed_at_gives_none_for_a_name_that_is_not_one_plain_word_even_where_a_landed_file_waits_for_it(self):
        job = self.key()
        self.landed(job)
        self.file("x", "landed.md", text=self.MERGE)
        self.file("jobs", "a;b", "landed.md", text=self.MERGE)
        self.assertEqual([dispatcher.landed_at(self.jobs, name) for name in ("../x", "a;b", "", ".", "..")], [None] * 5)
        self.assertIsNotNone(dispatcher.landed_at(self.jobs, job))

    def test_head_gives_an_empty_string_at_once_for_a_named_pipe_with_no_writer(self):
        path, found = self.pipe("p"), []
        reader = threading.Thread(target=lambda: found.append(dispatcher.head(path)), daemon=True)
        reader.start()
        reader.join(5)
        stuck = reader.is_alive()
        if stuck:  # free a reader blocked in its open
            try:
                os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
            except OSError as error:
                self.assertEqual(error.errno, errno.ENXIO)
        self.assertEqual((stuck, found), (False, [""]))

    def test_head_gives_an_empty_string_and_landed_at_none_for_a_pipe_that_holds_a_merge_line(self):
        job = self.key()
        path = self.pipe("jobs", job, "landed.md")
        held = os.open(path, os.O_RDWR)
        try:
            os.write(held, self.MERGE.encode())
            self.assertEqual((dispatcher.head(path), dispatcher.landed_at(self.jobs, job)), ("", None))
        finally:
            os.close(held)


class StartVerbTest(HarnessTest):
    """The `start` verb (PLAN-SF-149/DSI2): it runs `dispatch.start` for the first ready item and prints one line."""

    def setUp(self):
        super().setUp()
        self.script = os.path.join(self.h.home, "stub.py")
        self.out = os.path.join(self.h.home, "stub.out")
        with open(self.script, "w") as handle:  # one line a run: the arguments it was given
            handle.write("import json, sys\nopen(%r, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n" % self.out)

    def stub(self, extra="", start=None):
        """One profile whose single [dispatch] table holds START (TOML text of an argv; by default the stub, given
        the six words) and EXTRA."""
        words = ", ".join('"$FACTORY_%s"' % word for word in ("KIND", "ITEM", "SLUG", "STATE", "PLAN_FILE", "WORKTREE"))
        start = start or "[%s, %s, %s]" % (json.dumps(sys.executable), json.dumps(self.script), words)
        self.h.use_profile(extra="\n[dispatch]\nstart = %s\n%s" % (start, extra))

    def starting(self, *args, entries=()):
        """(exit code, stdout, stderr) of `start` in this process under the harness's HOME, `readiness` patched to
        give ENTRIES (or raise it, an exception; None leaves it), each child it starts waited for before this returns."""
        children, real = [], dispatcher.launch
        out, err = io.StringIO(), io.StringIO()

        def keep(argv, *where):
            children.append(real(argv, *where))
            return children[-1]
        try:
            with mock.patch.dict(os.environ, {"HOME": self.h.home}), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err), mock.patch.object(dispatcher, "launch", keep), \
                    contextlib.ExitStack() as stack:
                os.environ.pop("FACTORY_PLAN_HOME", None)
                if entries is not None:
                    self.readiness = stack.enter_context(mock.patch.object(dispatcher, "readiness", **{
                        "side_effect" if isinstance(entries, Exception) else "return_value": entries}))
                code = dispatcher.main(["dispatcher.py", "start", "--worktree", self.h.wt, *args])
            for child in children:
                child.wait(timeout=30)
        finally:
            for child in children:
                child.kill()
                child.wait()
        return code, out.getvalue(), err.getvalue()

    def packet(self, slug, live=False):
        return ("packet", "PLAN-SF-9/" + slug, slug, 2, "plan-%s.md" % slug, live)

    def ran(self):
        """The argument lists the stub was run with, one a run."""
        if not os.path.exists(self.out):
            return []
        with open(self.out) as handle:
            return [json.loads(line) for line in handle]

    def test_start_runs_the_command_for_the_first_startable_entry_only_and_prints_its_one_line(self):
        self.stub()
        first, second = self.packet("a-" + uuid.uuid4().hex[:8]), self.packet("b-" + uuid.uuid4().hex[:8])
        self.assertEqual(self.starting(entries=[first, second]), (0, "start\t%s\tstarted\n" % first[2], ""))
        self.assertEqual(self.ran(), [["packet", first[1], first[2], "2", first[4], os.path.realpath(self.h.wt)]])
        os.remove(self.out)
        job = ("job", "2026-12-30-a-job", "2026-12-30-a-job", 0, "-", False)
        self.assertEqual(self.starting(entries=[job, first]), (0, "start\t%s\tstarted\n" % job[2], ""))
        self.assertEqual(self.ran(), [["job", job[1], job[1], "0", "-", os.path.realpath(self.h.wt)]])

    def test_the_command_runs_in_the_real_path_of_the_worktree_and_not_in_the_folder_the_verb_was_run_from(self):
        code = "import os; open(%r, 'a').write(os.getcwd())" % self.out
        self.stub(start=json.dumps([sys.executable, "-c", code]))
        self.assertNotEqual(os.path.realpath(self.h.wt), os.path.realpath(os.getcwd()))
        self.assertEqual(self.starting(entries=[self.packet("abc")]), (0, "start\tabc\tstarted\n", ""))
        with open(self.out) as handle:
            self.assertEqual(handle.read(), os.path.realpath(self.h.wt))

    def test_an_unbound_word_or_a_missing_program_refuses_with_exit_2_after_the_pick_and_nothing_started(self):
        missing = "/no/such-program-" + uuid.uuid4().hex
        entries = [self.packet("abc")]
        for start, line in ((json.dumps([sys.executable, self.script, "$FACTORY_OTHER"]),
                             "dispatcher: dispatch.start: FACTORY_OTHER is not bound"),
                            (json.dumps([missing]), "dispatcher: abc: the start command did not start: ")):
            with self.subTest(start=start):
                self.stub(start=start)
                code, out, err = self.starting(entries=entries)
                self.assertEqual((code, out, err.splitlines()[-1].startswith(line), self.ran()), (2, "", True, []))
                self.assertEqual(len(err.splitlines()), 1)
        self.assertIn(missing, err)

    def test_an_empty_start_command_exits_3_runs_nothing_and_never_reads_the_ready_list(self):
        self.assertEqual(self.starting(entries=NameError("not read")),
                         (3, "", "dispatcher: dispatch.start is empty: nothing run\n"))
        self.readiness.assert_not_called()

    def test_a_failed_read_exits_2_with_one_start_line_and_nothing_on_stdout_for_any_exception(self):
        self.stub()
        code, out, err = self.starting(entries=None)  # the harness has no PLAN-INDEX.md
        self.assertEqual((code, out, err.splitlines()[-1].startswith("dispatcher: start: ")), (2, "", True))
        self.assertIn("PLAN-INDEX.md", err)
        self.assertEqual(self.starting(entries=NameError("x")), (2, "", "dispatcher: start: x\n"))
        self.assertEqual(self.ran(), [])

    def test_entries_that_are_running_or_unknown_and_an_empty_list_start_nothing_and_print_nothing_ready(self):
        self.stub()
        for entries in ([], [self.packet("a", True), self.packet("b", None)]):
            with self.subTest(entries=entries):
                self.assertEqual(self.starting(entries=entries), (0, "start: nothing ready\n", ""))
        self.assertEqual(self.ran(), [])

    def test_start_takes_no_other_argument_and_prints_the_usage_line_and_runs_nothing(self):
        self.stub()
        for args in (("junk",), ("--bogus",)):
            with self.subTest(args=args):
                self.assertEqual(self.starting(*args, entries=[self.packet("abc")]), (2, "", WATCH_USAGE + "\n"))
        self.assertEqual(self.ran(), [])

    def lock(self, slug=None):
        return os.path.join(self.h.scratch, "dispatcher-start-%s.lock" % hashlib.sha256((slug or profile.load(self.h.wt)["repository.slug"]).encode()).hexdigest()[:12])

    def locked(self):  # whether another open file finds the start lock held (flock holds per open file)
        with open(self.lock()) as handle, contextlib.suppress(BlockingIOError):
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        return True

    def test_a_held_start_lock_refuses_a_second_start_of_its_slug_not_another_slug_and_the_empty_check_comes_first(self):
        self.stub()
        real = profile.load

        def other(*a, **k):  # the project's profile under another repository slug
            loaded = real(*a, **k)
            values = {**loaded.values, "repository": {**loaded["repository"], "slug": "other/slug"}}
            return dataclasses.replace(loaded, values=values)
        with open(self.lock(), "w") as held:
            fcntl.flock(held, fcntl.LOCK_SH)  # EX is refused beside SH
            self.assertEqual(self.starting(entries=[self.packet("abc")]), (2, "", "dispatcher: a start is running for this project\n"))
            self.readiness.assert_not_called()
            self.assertEqual(self.ran(), [])
            with mock.patch.object(profile, "load", other):
                self.assertEqual(self.starting(entries=[self.packet("abc")]), (0, "start\tabc\tstarted\n", ""))
            self.assertTrue(os.path.exists(self.lock("other/slug")))  # its own file, beside this one's
            self.stub(start="[]")
            self.assertEqual(self.starting(entries=[self.packet("abc")])[0], 3)
        with mock.patch.object(dispatcher, "start_first", side_effect=BlockingIOError), self.assertRaises(BlockingIOError), \
                mock.patch.object(os, "open", wraps=os.open) as opened:
            self.stub()
            self.starting(entries=[])
        self.assertIn(mock.call(self.lock(), os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600), opened.call_args_list)

    def test_no_lock_refuses_with_exit_2_and_the_raw_error_and_runs_nothing(self):
        self.stub()
        with mock.patch.object(fcntl, "flock", side_effect=OSError(errno.ENOLCK, "No locks available")):
            self.assertEqual(self.starting(entries=[self.packet("abc")]), (2, "", "dispatcher: start: no lock: [Errno 37] No locks available\n"))
        shutil.rmtree(self.h.scratch)
        open(self.h.scratch, "w").close()
        self.assertEqual(self.starting(entries=[self.packet("abc")]), (2, "", "dispatcher: start: no lock: [Errno 20] Not a directory: %r\n" % self.lock()))
        self.readiness.assert_not_called()
        self.assertEqual(self.ran(), [])

    def test_the_lock_is_held_from_before_the_read_to_the_exit_and_freed_with_its_file_kept_on_every_exit(self):
        held, launched, begin = [], [], dispatcher.begin  # launched: the lock held at the launch, failed or not
        for want, start, result in (
                (2, None, NameError("x")), (0, None, []),
                (2, json.dumps([sys.executable, self.script, "$FACTORY_OTHER"]), [self.packet("b")]),
                (2, "[\"/no/such-program-%s\"]" % uuid.uuid4().hex, [self.packet("c")]),
                (0, None, [self.packet("d")])):
            read = lambda *a, **k: (held.append(self.locked()), mock.Mock(side_effect=[result])())[1]  # noqa: E731
            with self.subTest(result=result), mock.patch.object(dispatcher, "readiness", side_effect=read), \
                    mock.patch.object(dispatcher, "begin", side_effect=lambda *a: (launched.append(self.locked()), begin(*a))[1]):
                self.stub(start=start)
                self.assertEqual(self.starting(entries=None)[0], want)
                self.assertEqual(os.stat(self.lock()).st_mode & 0o777, 0o600)
                self.assertFalse(self.locked())  # the exit left it free
        self.assertEqual((held, launched), ([True] * 5, [True] * 2))  # the failed launch and the successful one
        for phrase in ("`start`: its lock file and", "lock held (`a start is running for this project`)", "(`start: no lock: <why>`)"):
            self.assertIn(phrase, " ".join(dispatcher.__doc__.split()))  # the write contract and the exit 2 list name them


class StartPartsTest(unittest.TestCase):
    """The parts of the start command (PLAN-SF-149/DSI1): `bind_words`, `start_command`, `pick_start` and `begin`."""

    PACKET = ("packet", "PLAN-SF-9/ABC1", "abc-slug", 2, "plan-abc.md", False)
    JOB = ("job", "2026-12-30-a-job", "2026-12-30-a-job", 0, "-", False)

    def command(self, entry, argv, worktree="."):
        return dispatcher.start_command({"dispatch": {"start": tuple(argv)}}, entry, worktree)

    def test_start_command_binds_the_six_words_of_a_packet_and_of_a_job_in_place_and_the_worktree_as_its_real_path(self):
        with tempfile.TemporaryDirectory() as folder:
            real = os.path.join(os.path.realpath(folder), "real")
            os.mkdir(real)
            os.symlink(real, os.path.join(folder, "link"))
            argv = ["go", "$FACTORY_KIND", "$FACTORY_ITEM", "$FACTORY_SLUG", "$FACTORY_STATE", "$FACTORY_PLAN_FILE",
                    "$FACTORY_WORKTREE", "--item=$FACTORY_ITEM"]
            self.assertEqual(self.command(self.PACKET, argv, os.path.join(folder, "link")),
                             ["go", "packet", "PLAN-SF-9/ABC1", "abc-slug", "2", "plan-abc.md", real,
                              "--item=PLAN-SF-9/ABC1"])
            self.assertEqual(self.command(self.JOB, argv[:6], real),
                             ["go", "job", self.JOB[1], self.JOB[1], "0", "-"])

    def test_bind_words_binds_in_one_pass_never_into_a_sh_c_script_and_leaves_one_argument_whole(self):
        item = ("packet", "P/$FACTORY_SLUG", "slug", 1, "a b;c", False)
        self.assertEqual(self.command(item, ["x", "$FACTORY_ITEM", "$FACTORY_PLAN_FILE"]),
                         ["x", "P/$FACTORY_SLUG", "a b;c"])
        self.assertEqual(dispatcher.bind_words(["x", "y"], {}), ["x", "y"])
        script = ["sh", "-c", "run \"$1\" $FACTORY_PLAN_FILE", "sh", "$FACTORY_PLAN_FILE"]
        self.assertEqual(self.command(item, script), script[:4] + ["a b;c"])
        other = ["env", "A=1", "bash", "-lc", "echo $FACTORY_OTHER", "x"]
        self.assertEqual(dispatcher.bind_words(other, {"FACTORY_SLUG": "s"}), other)

    def test_bind_words_refuses_an_unbound_factory_word_and_leaves_a_bare_prefix_and_lower_case_alone(self):
        with self.assertRaises(ValueError) as raised:
            dispatcher.bind_words(["x", "a$FACTORY_OTHER"], {"FACTORY_SLUG": "s"})
        self.assertEqual(str(raised.exception), "FACTORY_OTHER is not bound")
        words = ["x", "$FACTORY_", "$factory_slug"]
        self.assertEqual(dispatcher.bind_words(words, {"FACTORY_SLUG": "s"}), words)

    def test_start_command_of_an_empty_setting_is_an_empty_list(self):
        self.assertEqual(self.command(self.PACKET, []), [])

    def test_pick_start_gives_the_first_entry_whose_liveness_is_false_and_whose_key_is_one_plain_word(self):
        def entry(key, live):
            return ("packet", "P/" + key, key, 0, "-", live)
        found = [entry("a", True), entry("b", None), entry("c/d", False), entry("e", False), entry("f", False)]
        self.assertEqual(dispatcher.pick_start(found), found[3])
        self.assertIsNone(dispatcher.pick_start(found[:3]))
        self.assertIsNone(dispatcher.pick_start([]))

    def test_begin_starts_a_command_and_gives_the_why_of_a_missing_program_and_of_a_nul_byte(self):
        child, why = dispatcher.begin([sys.executable, "-c", "pass"])
        try:
            self.assertEqual((child.wait(timeout=30), why), (0, ""))
        finally:
            child.kill()
            child.wait()
        missing = "no-such-program-" + uuid.uuid4().hex
        found = dispatcher.begin([missing])
        self.assertEqual(found[0], None)
        self.assertIn(missing, found[1])
        found = dispatcher.begin([sys.executable, "-c", "pass\0"])
        self.assertEqual(found[0], None)
        self.assertTrue(found[1])


if __name__ == "__main__":
    unittest.main()
