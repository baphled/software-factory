"""delivery_status.py on the stub harness (test_support.py): from the files of the profile's work folder, and with
`evidence.deliveries = "store"` those of each attempt's `work/` folder too (the store's copy wins), it prints, for each delivery that is not finished, `slug<TAB>stage<TAB>next command<TAB>age<TAB>title`; finished ones (the
merge is recorded: the delivery note of the attempt, or a MERGED line in the attest log) only with --all. It writes
nothing: the folders are the same, byte for byte and in modification time, after every run."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

from test_support import HarnessTest
import delivery_status
import evidence_store
import profile
from test_delivery_dir import store_profile

APPROVE = "01a200bb\nWarning: no model matches\n**Verdict: APPROVE.** Nothing to fix.\n"
REJECT = "01a200bb\nREJECT\nP1 pipeline/x.sh:3 the guard is wrong.\n"
TIMED_OUT = "REVIEW TIMED OUT after 1500s without a verdict (session s). See review-status.sh.\n"


class StatusTest(HarnessTest):
    def put(self, name, text="x\n"):
        with open(os.path.join(self.h.pipeline, name), "w") as handle:
            handle.write(text)

    def deliver(self, slug):
        folder = os.path.join(self.h.tree, "Metadata", "attempts", slug)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "delivery.json"), "w") as handle:
            json.dump({"commit": "a" * 40}, handle)

    def status(self, *args, notes=False):
        """(exit code, stdout lines, stderr); the store, branch and forge lines are dropped unless `notes`."""
        tool = os.path.join(self.h.tool, "pipeline", "delivery_status.py")
        done = subprocess.run([sys.executable, "-B", "-I", tool, *args], env=self.h.env(), capture_output=True,
                              text=True, timeout=60)
        lines = [line for line in done.stdout.splitlines() if notes or not line.startswith(delivery_status.NOTES)]
        return done.returncode, lines, done.stderr

    def rows(self, *args):
        """The rows without the title column, which the title specs read."""
        return [row[:4] + row[5:] for row in self.titled(*args)]

    def titled(self, *args):
        code, lines, err = self.status("--worktree", self.h.wt, *args)
        self.assertEqual((code, err), (0, ""))
        return [line.split("\t") for line in lines]

    def test_a_folder_with_no_delivery_in_it_says_so(self):
        self.assertEqual(self.status("--worktree", self.h.wt), (0, ["no deliveries in %s: start one with new-delivery.sh SLUG" % self.h.pipeline], ""))

    def test_a_message_alone_is_ready_to_ship(self):
        self.put("a-msg.txt")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "message written"])
        self.assertIn("ship.sh %s a a-msg.txt SOURCE" % self.h.wt, row[2])

    def test_shipped_with_no_body_or_task_asks_for_them(self):
        self.put("a-msg.txt")
        self.put("a-ship.log")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "shipped; body and task missing"])

    def test_a_body_and_a_task_are_ready_to_open_the_pull_request(self):
        self.put("a-body.md")
        self.put("a-task.txt")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "ready to open the pull request"])
        self.assertIn("open-pr.sh a %s BUDGET_MINUTES" % self.h.wt, row[2])

    def test_one_of_the_two_is_not_ready(self):
        self.put("a-body.md")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "task missing"])

    def test_a_review_with_no_verdict_points_at_review_status(self):
        self.put("a-body.md")
        self.put("a-task.txt")
        self.put("a-review.out", "01a200bb\nthinking\n")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "review running"])
        self.assertIn("review-status.sh a", row[2])

    def test_a_timed_out_review_says_so(self):
        self.put("a-review.out", TIMED_OUT)
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "review timed out"])

    def test_an_approved_review_is_ready_to_attest_with_the_pull_request_number(self):
        self.put("a-review.out", APPROVE)
        self.put("a.num", "7\n")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "review approved (PR 7)"])
        self.assertIn("pi-review.sh --turn --slug a --role sign factory-signer %s PROMPT" % self.h.wt, row[2])
        self.assertIn("attest.sh %s a 7 REVIEWER_SESSION IMPLEMENTER_SESSION a-findings.json SUMMARY ORACLE a-body.md"
                      % self.h.wt, row[2])

    def test_a_rejected_review_goes_back_to_ship_in_amend_mode(self):
        self.put("a-review.out", REJECT)
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "review rejected"])
        self.assertIn("amend", row[2])

    def test_the_newest_review_output_decides(self):
        self.put("a-review.out", REJECT)
        self.put("a-rereview.out", APPROVE)
        os.utime(os.path.join(self.h.pipeline, "a-review.out"), (1, 1))
        [row] = self.rows()
        self.assertEqual(row[1], "review approved")

    def test_an_attest_log_with_no_merge_goes_to_wait_merge(self):
        self.put("a-review.out", APPROVE)
        self.put("a-attest.log", "admission=failure not yet\n")
        self.put("a.num", "7\n")
        [row] = self.rows()
        self.assertEqual(row[:2], ["a", "attested, not merged (PR 7): admission=failure not yet [attested, not on branch (waiting)]"])
        self.assertIn("wait-merge.sh %s 7" % self.h.wt, row[2])

    def test_a_merged_line_in_the_attest_log_finishes_the_delivery(self):
        self.put("a-attest.log", "admission=success ok\nMERGED " + "b" * 40 + "\n")
        self.put("live-body.md")
        self.assertEqual([row[0] for row in self.rows()][:1], ["live"])
        self.assertEqual([row[:2] for row in self.rows("--all")], [["a", "merged [merged, but no delivery record was saved]"], ["live", "task missing"]])

    def test_a_delivery_note_in_the_attempts_folder_finishes_the_delivery(self):
        self.put("a-review.out", APPROVE)
        self.deliver("a")
        self.assertEqual(self.rows(), [["(1 finished deliveries not listed; --all lists them)"]])
        self.assertEqual([row[:2] for row in self.rows("--all")], [["a", "merged"]])

    def attempt(self, name, file="delivery.json"):
        folder = os.path.join(self.h.tree, "Metadata", "attempts", name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, file), "w") as handle:
            handle.write("{}")

    def test_a_delivery_note_under_a_dated_attempt_name_ending_in_the_slug_finishes_the_delivery(self):
        self.put("a-review.out", APPROVE)
        self.attempt("2026-11-21-a")
        self.assertEqual([row[:2] for row in self.rows("--all")], [["a", "merged"]])

    def test_an_attempt_that_only_ends_like_the_slug_does_not_finish_it(self):
        self.put("a-review.out", APPROVE)
        self.attempt("2026-11-21-ba")
        self.assertEqual([row[1] for row in self.rows("--all")], ["review approved"])

    def test_glob_characters_in_a_slug_match_nothing_else(self):
        self.put("a*-review.out", APPROVE)
        self.put("[ab]-review.out", APPROVE)
        self.attempt("2026-11-21-ab")
        self.assertEqual(sorted(row[1] for row in self.rows("--all")), ["review approved", "review approved"])

    def test_a_merge_log_holding_a_merged_line_finishes_the_delivery(self):
        self.put("a-review.out", APPROVE)
        self.put("a-merge.log", "waiting\nMERGED " + "c" * 40 + "\n")
        self.assertEqual([row[:2] for row in self.rows("--all")], [["a", "merged [merged, but no delivery record was saved]"]])

    def test_a_merge_log_with_no_merged_line_does_not(self):
        self.put("a-review.out", APPROVE)
        self.put("a-merge.log", "waiting\n")
        self.assertEqual([row[1] for row in self.rows("--all")], ["review approved"])

    def test_accept_and_a_verdict_line_count_as_approved(self):
        for slug, text in (("a", "id\nACCEPT\nAll fine.\n"), ("b", "id\n**ACCEPT** the plan\n"),
                           ("c", "id\nnotes\nVERDICT: approve\n")):
            self.put(slug + "-review.out", text)
        self.assertEqual([row[1] for row in self.rows()], ["review approved"] * 3)

    def age_days(self, name, days):
        stamp = time.time() - days * 86400
        os.utime(os.path.join(self.h.pipeline, name), (stamp, stamp))

    def test_rows_waiting_longer_than_the_stale_age_are_stale_and_listed_only_with_all(self):
        self.put("a-review.out", APPROVE)
        self.age_days("a-review.out", delivery_status.STALE_DAYS + 1)
        self.put("b-review.out", APPROVE)
        self.age_days("b-review.out", delivery_status.STALE_DAYS - 1)
        self.assertEqual([row[0] for row in self.rows()], ["b", "(1 stale deliveries not listed; --all lists them)"])
        self.assertEqual([row[1][:5] for row in self.rows("--all")], ["stale", "revie"])
        self.assertIn("review approved", self.rows("--all")[0][1])

    def test_each_waiting_state_goes_stale(self):
        for name, text in (("r-review.out", REJECT), ("u-review.out", "id\nthinking\n"), ("m-body.md", "x\n")):
            self.put(name, text)
            self.age_days(name, delivery_status.STALE_DAYS + 1)
        self.assertEqual([row[1][:5] for row in self.rows("--all")], ["stale"] * 3)

    def test_an_attested_delivery_is_stale_only_after_the_longer_age(self):
        for slug, days in (("a", delivery_status.STALE_DAYS + 1), ("b", delivery_status.ATTESTED_STALE_DAYS + 1)):
            self.put(slug + "-attest.log", "waiting\n")
            self.age_days(slug + "-attest.log", days)
        self.assertEqual([row[1][:5] for row in self.rows("--all")], ["attes", "stale"])

    def test_the_default_hides_finished_ones_and_counts_them(self):
        self.put("a-attest.log", "MERGED " + "b" * 40 + "\n")
        self.put("b-msg.txt")
        _, lines, _ = self.status("--worktree", self.h.wt)
        self.assertEqual((len(lines), lines[-1]), (2, "(1 finished deliveries not listed; --all lists them)"))

    def test_a_delivery_with_only_its_ship_records_left_is_closed_and_listed_only_with_all(self):
        self.put("old-records.json")
        self.put("old-gosec.txt")
        self.assertEqual(self.rows(), [["(1 finished deliveries not listed; --all lists them)"]])
        self.assertEqual([row[:2] for row in self.rows("--all")], [["old", "closed: only ship records remain"]])

    def test_every_name_a_script_writes_belongs_to_its_slug(self):
        for name in ("a-body.md", "a-task.txt", "a-review.txt", "a-review.out", "a-bot.txt", "a-copilot.txt", "a.patch", "a.sid",
                     "a.num", "a-gosec.txt", "a-records.json", "a-ship2.log", "a-rereview2.out", "a-attest2.log",
                     "a-rebase.out", "a-confirm.log", "a-release.log", "a-findings.json", "a-msg.txt",
                     "a-rebase.txt"):
            self.put(name, "" if name.endswith(".out") else "x\n")
        self.assertEqual([row[0] for row in self.rows("--all")], ["a"])

    def test_the_bot_s_file_alone_names_its_delivery_under_either_name(self):
        for name in ("a-bot.txt", "a-copilot.txt"):  # the new name, and the old one deliveries still hold
            with self.subTest(name=name):
                self.put(name)
                try:
                    self.assertEqual([row[0] for row in self.rows("--all")], ["a"])
                finally:
                    os.remove(os.path.join(self.h.pipeline, name))

    def test_the_security_gate_s_log_is_the_one_the_profile_names(self):
        self.h.use_profile("second-profile.toml")
        self.put("a-audit.txt")
        self.put("b-gosec.txt")
        self.assertEqual([row[0] for row in self.rows("--all")], ["a"])

    def test_with_a_profile_that_has_no_such_log_none_is_looked_for(self):
        self.h.use_profile("blank-profile.toml")
        self.put("a-audit.txt")
        self.put("a-gosec.txt")
        self.assertEqual([row[0][:15] for row in self.rows("--all")], ["no deliveries i"])

    def test_each_row_ends_with_the_age_of_its_newest_file(self):
        self.put("a-msg.txt")
        os.utime(os.path.join(self.h.pipeline, "a-msg.txt"), (1, 1))
        self.put("b-msg.txt")
        self.assertEqual([row[3] for row in self.rows("--all")][1:], ["0h ago"])
        self.assertEqual(self.rows("--all")[0][3][-5:], "d ago")

    def test_it_writes_nothing_to_the_work_folder(self):
        self.put("a-body.md")
        self.put("a-review.out", APPROVE)
        self.put("b-attest.log", "MERGED x\n")

        def state():
            return {name: (os.stat(os.path.join(self.h.pipeline, name)).st_mtime_ns,
                           os.stat(os.path.join(self.h.pipeline, name)).st_size)
                    for name in sorted(os.listdir(self.h.pipeline))}
        before = state()
        self.rows("--all")
        self.assertEqual(state(), before)

    def test_a_worktree_with_no_profile_is_refused_with_the_loaders_exit(self):
        code, lines, err = self.status("--worktree", self.h.home)
        self.assertEqual((code, lines), (4, []))
        self.assertIn("delivery_status:", err)

    def test_what_rows_returns_printed_as_main_prints_it_is_main_s_output(self):
        """rows() gives main's lines as data, for pipeline/dispatcher.py: what it returns, printed as main prints it,
        is main's output with and without --all; a row is (slug, columns, files), and no delivery gives its line."""
        with mock.patch.dict(os.environ, {"HOME": self.h.home}):
            loaded = profile.load(self.h.wt, self.h.factory)
        self.assertEqual(delivery_status.rows(loaded, self.h.wt),
                         ([], ["no deliveries in %s: start one with new-delivery.sh SLUG" % self.h.pipeline]))
        self.put("a-review.out", APPROVE)
        self.put("b-attest.log", "MERGED " + "b" * 40 + "\n")
        self.put("c-body.md")
        for show_all, slugs in ((False, ["a", "c"]), (True, ["a", "b", "c"])):
            with self.subTest(show_all=show_all):
                listed, closing = delivery_status.rows(loaded, self.h.wt, show_all, False)
                printed = ("".join("\t".join(columns) + "\n" for _, columns, _ in listed)
                           + "".join(line + "\n" for line in closing))
                done = subprocess.run([sys.executable, "-B", "-I", os.path.join(self.h.tool, "pipeline", "delivery_status.py"),
                                       "--worktree", self.h.wt] + (["--all"] if show_all else []), env=self.h.env(),
                                      capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, printed, ""))
            self.assertEqual([slug for slug, _, _ in listed], slugs)
            self.assertEqual(listed[0][2], {"a-review.out": os.stat(os.path.join(self.h.pipeline, "a-review.out")).st_mtime_ns})

    # store mode (`evidence.deliveries = "store"`): a delivery's files are in `<attempts>/SLUG/work`, its number in paths.work
    def folder(self, slug):
        return os.path.join(self.h.tree, "Metadata", "attempts", slug, "work")

    def keep(self, folder, name, text="x\n", days=0):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w") as handle:
            handle.write(text)
        if days:
            os.utime(path, (time.time() - days * 86400,) * 2)

    def snapshot(self, *folders):
        return {(folder, name): os.stat(os.path.join(folder, name)).st_mtime_ns
                for folder in folders for name in sorted(os.listdir(folder))}

    def test_in_store_mode_the_files_of_the_attempt_s_work_folder_give_the_delivery_its_stage(self):
        store_profile(self.h)
        self.keep(self.folder("a"), "a-review.out", APPROVE)
        for name, text in (("a.num", "7\n"), ("a.sid", "x\n"), ("b-body.md", "x\n"), ("b-task.txt", "x\n")):
            self.put(name, text)
        before = self.snapshot(self.folder("a"), self.h.pipeline)
        a, b = self.rows()  # exactly two rows, and no closing line that starts with a bracket
        self.assertEqual((a[:2], b[:2]), (["a", "review approved (PR 7)"], ["b", "ready to open the pull request"]))
        self.assertIn("attest.sh %s a 7 REVIEWER_SESSION" % self.h.wt, a[2])
        self.assertEqual(self.snapshot(self.folder("a"), self.h.pipeline), before)
        # a plain folder given to stage() is one folder
        self.assertEqual(delivery_status.stage(self.folder("a"), "a", {"a-review.out": 1}, "", "")[0], "review approved")
        # work mode: the same store folder is not read, so a's message in the work folder gives its stage
        self.h.use_profile()
        self.put("a-msg.txt")
        self.assertEqual([row[:2] for row in self.rows()],
                         [["a", "message written"], ["b", "ready to open the pull request"]])

    def test_in_store_mode_a_name_in_both_folders_is_read_from_the_store_with_the_store_s_time(self):
        store_profile(self.h)
        self.keep(self.folder("a"), "a-review.out", APPROVE, days=2)
        self.put("a-review.out", REJECT)
        self.put("a.num", "7\n")
        self.age_days("a.num", 2)
        [row] = self.rows()
        self.assertEqual((row[:2], row[3]), (["a", "review approved (PR 7)"], "2d ago"))

    def test_in_store_mode_a_store_alone_gives_a_delivery_its_stage_and_the_mixed_layout_its_whole_stage(self):
        store_profile(self.h)
        self.keep(self.folder("a"), "a-msg.txt")
        self.keep(self.folder("b"), "b-body.md")
        self.keep(self.folder("b"), "b-task.txt")
        self.assertEqual([row[:2] for row in self.rows()],
                         [["a", "message written"], ["b", "ready to open the pull request"]])  # work folder empty
        self.keep(self.folder("c"), "c-review.out", APPROVE)
        self.put("c.num", "8\n")
        self.keep(self.folder("d"), "d-review.out", APPROVE)
        self.put("d.num", "9\n")
        self.put("d-attest.log", "waiting for checks\n")
        rows = [["a", "message written"], ["b", "ready to open the pull request"], ["c", "review approved (PR 8)"],
                ["d", "attested, not merged (PR 9): waiting for checks [attested, not on branch (waiting)]"]]
        self.assertEqual([row[:2] for row in self.rows()], rows)
        # folders that are not a slug's own add no row and nothing on stderr (self.rows checks it); the link leads out
        self.keep(self.folder("other"), "a-review.out", APPROVE)  # another slug's file
        self.keep(self.folder("bad name"), "bad name-review.out", APPROVE)  # not a plain slug
        self.keep(self.folder(".dot"), ".dot-review.out", APPROVE)  # a slug that starts with a dot
        self.keep(os.path.join(self.h.home, "outside", "work"), "e-review.out", APPROVE)
        os.symlink(os.path.join(self.h.home, "outside"), os.path.dirname(self.folder("e")))  # out of the tree
        self.put("e-msg.txt")
        rows.append(["e", "message written"])
        self.assertEqual([row[:2] for row in self.rows()], rows)
        # an attempts folder that cannot be listed leaves the work folder's rows only
        shutil.rmtree(os.path.dirname(os.path.dirname(self.folder("a"))))
        self.assertEqual([row[:2] for row in self.rows()], [rows[3], rows[4],
                                                            ["(1 finished deliveries not listed; --all lists them)"]])

    # the fifth column, after the age: the packet's plain title from `<attempts>/<slug>/packet.json`, `-` when there is none
    def packet(self, slug, text):
        folder = os.path.join(self.h.tree, "Metadata", "attempts", slug)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "packet.json"), "w") as handle:
            handle.write(text)

    def title(self, slug="a"):
        [row] = self.titled()
        self.assertEqual(row[0], slug)
        return row[4]

    def test_the_title_is_the_packets_whole_plain_title(self):
        self.put("a-msg.txt")
        self.packet("a", json.dumps({"title": "feature-packet-titles-line: Packet titles in status"}))
        self.assertEqual(self.title(), "feature-packet-titles-line: Packet titles in status")

    def test_no_record_or_one_that_gives_no_text_title_gives_a_dash(self):
        self.put("a-msg.txt")
        self.assertEqual(self.title(), "-")
        # one byte over the cap, and no more: read_json reads MAX_RECORD + 1 bytes, so only the size check refuses it
        big = json.dumps({"title": "BIG", "pad": ""})
        big = json.dumps({"title": "BIG", "pad": "y" * (evidence_store.MAX_RECORD + 1 - len(big))})
        self.assertEqual(len(big), evidence_store.MAX_RECORD + 1)
        for text in ("not json", "[]", "{}", '{"title": 3}', '{"title": ""}', '{"title": " \\t "}', "\x00", big):
            with self.subTest(text=text[:20]):
                self.packet("a", text)
                self.assertEqual(self.title(), "-")

    def test_control_characters_in_a_title_become_spaces(self):
        self.put("a-msg.txt")
        self.packet("a", json.dumps({"title": "x\ty\nz\x1b[31m"}))
        self.assertEqual(self.title(), "x y z [31m")

    def test_a_lone_surrogate_in_a_title_cannot_fail_the_status(self):
        self.put("a-msg.txt")
        self.packet("a", '{"title": "bad \\ud800 title"}')
        self.assertEqual(self.title(), "bad title")
        self.packet("a", '{"title": "\\udfff"}')
        self.assertEqual(self.title(), "-")

    def test_a_slug_that_would_leave_the_attempts_folder_gives_a_dash(self):
        for slug in ("", ".", "..", "a/b", "..x"):
            with self.subTest(slug=slug):
                self.assertEqual(delivery_status.title_of(self.h.tree, "packet.json", slug), "-")

    def test_a_slug_of_dots_from_a_file_name_does_not_read_the_record_above_the_attempts_folder(self):
        self.put("..-msg.txt")
        with open(os.path.join(self.h.tree, "Metadata", "packet.json"), "w") as handle:
            handle.write(json.dumps({"title": "LEAKED"}))
        [row] = self.titled()
        self.assertEqual([row[0], row[4]], ["..", "-"])

    def test_the_first_four_columns_are_those_of_the_layout_before_the_title_and_the_title_is_the_fifth(self):
        # next_packet.py reads cells[0] (slug) and cells[2] (the command) by index: the title must not move them
        self.put("a-msg.txt")
        self.packet("a", json.dumps({"title": "A plain title"}))
        [row] = self.titled()
        ship = "pipeline/ship.sh %s a a-msg.txt SOURCE" % self.h.wt
        self.assertEqual(row[:4], ["a", "message written", ship, "0h ago"])
        self.assertEqual(row[4], "A plain title")
        self.assertEqual(self.rows()[0][:4], row[:4])  # the rows the other specs read are the old layout

if __name__ == "__main__":
    unittest.main()
