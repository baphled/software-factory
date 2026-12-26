"""dispatcher.py list on the stub harness (test_support.py): from the files of the work and jobs folders alone it
prints, in key order, one tab-separated line per stalled delivery or job (key, kind, stage, age, why, next command,
the reply's last line) and its settings line; it starts no turn and writes nothing. Every key is random, so the files
other specs leave behind are never read. The cases are the oracle's (PLAN-SF-097, the list)."""
import contextlib
import io
import os
import subprocess
import sys
import time
import unittest
import uuid
from unittest import mock

from test_delivery_dir import store_profile
from test_support import HERE, HarnessTest
import dispatcher
import profile

ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, "dispatcher.py")  # the repository's own: workflow/tools/status.py is beside it
REPLY = "01a200bb\nthinking\nthe last line\n"
SETTINGS = "settings: stall_minutes=%d retries=%d wait_minutes=%d"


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


if __name__ == "__main__":
    unittest.main()
