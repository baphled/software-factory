"""stage_note.py and stage_note.sh (PLAN-SF-074 SW1, PLAN-SF-092 WB1): the outermost stage of a run appends its line to
the job's timing.md, its finish line last; a child and a run with no jobs key change nothing. The writer is the one beside
stage_note.sh: missing or failing, it costs the line, and the stage ends with one `stage_note:` stderr line and exit 11 in
place of a 0. The cases are the oracle's."""
import contextlib
import io
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

import record_merge
import test_new_packet
from test_attest_sh import base_is_current
from test_delivery_dir import store_profile
from test_plans_install import add_key
from test_support import HERE, Harness, SLUG, HarnessTest

BOARD = re.compile(r"^(installed|merged|stopped|done)\b|\b(merged|installed) (at|as|r\d)", re.I)  # what finishes a job
APPENDS = ("import sys; sys.path.insert(0, sys.argv[1]); import stage_note\n"
           "for i in range(100): stage_note.append(sys.argv[2], sys.argv[3] + ' %d\\n' % i)")
FAULT = 'import sys; print("writer fault", file=sys.stderr); sys.exit(3)'  # a writer that fails: one line of its own, exit 3
MISSING = "stage_note: %s is missing: no timing line written; restore the checkout (git -C %s status) or reinstall"
FAILING = "stage_note: %s exited %d: no timing line written; fix the writer (its lines above) or restore the checkout"


class StageNoteTest(HarnessTest):
    def setUp(self):
        super().setUp()
        os.environ.pop("FACTORY_STAGE_OUTER", None)  # an outermost stage may have started this very run
        self.root = os.path.dirname(self.h.tree)  # the evidence root: jobs/ under it is the profile's jobs folder
        self.tool = os.path.join(self.h.tool, "pipeline", "stage_note.py")  # the writer, beside the stage_note.sh a stage sources

    def job(self, slug, root=None):  # JOBS/SLUG under the evidence root (the harness's, else ROOT), made
        folder = os.path.join(root or self.root, "jobs", slug)
        os.makedirs(folder, exist_ok=True)
        return folder

    def timing(self, folder):  # the job's timing.md lines, each clock time as HH:MM
        with open(os.path.join(folder, "timing.md")) as handle:
            return [re.sub(r"\d\d:\d\d", "HH:MM", line) for line in handle.read().splitlines()]

    def merged(self, stage, head, merge):  # a stage that merged PR 7 at MERGE: its line (no `head` when HEAD is empty), the finish
        return ["%s HH:MM-HH:MM ok exit 0 slug=%s%s pr=7 merge=%s" % (stage, SLUG, " head=" + head if head else "", merge),
                "merged at HH:MM as PR 7 (%s)" % merge]

    def project(self, cap=2):  # a test_new_packet.Project whose profile also holds the jobs key and a method, its breaker at CAP
        method, plain = '\n[method]\nname = "shaped-kanban"\nbreaker_revisions = %d\n' % cap, test_new_packet.blank_text
        with mock.patch.object(test_new_packet, "blank_text", lambda: add_key(plain(), "evidence", 'jobs = "jobs"') + method):
            project = test_new_packet.Project()
        self.addCleanup(project.remove)
        return project

    def notes(self, run):  # the run's stderr lines that start `stage_note:`: the writer's gap lines, and stage_end's lost line
        return [line for line in run.stderr.splitlines() if line.startswith("stage_note:")]

    def call(self, *slugs, worktree=None):  # the writer as stage_end runs it: the command form, beside stage_note.sh
        writer = [sys.executable, "-I", self.tool, "record", "--stage", "approve",
                  "--start", "09:00", "--exit", "0", "--worktree", worktree or self.h.wt, "--"]
        return subprocess.run(writer + list(slugs), env=self.h.env(), capture_output=True, text=True, check=False)

    def test_a_line_is_appended_whole_and_two_writers_at_once_leave_every_line_whole(self):
        import stage_note
        path = os.path.join(self.job("one"), "timing.md")
        with open(path, "w") as handle:
            handle.write("old line")  # no last newline
        for _ in range(2):  # a run, then a rerun: its line again, whole
            stage_note.append(os.path.dirname(path), "new line\n")
        writers = [subprocess.Popen([sys.executable, "-c", APPENDS, HERE, os.path.dirname(path), name]) for name in ("a", "b")]
        self.assertEqual([writer.wait() for writer in writers], [0, 0])
        with open(path) as handle:
            lines = handle.read().splitlines()
        self.assertEqual((lines[:3], sorted(lines[3:])), (["old line", "new line", "new line"],
                                                          sorted("%s %d" % (name, i) for name in ("a", "b") for i in range(100))))

    def test_stage_lines_match_no_board_pattern_and_fit_120_columns_and_the_pages_name_the_files(self):
        import stage_note
        keys = dict(slug="s", head="a" * 40, pr="7", merge="b" * 40, plan="PLAN-1")
        for stage in ("new-packet", "approve", "ship", "open-pr", "attest", "wait-merge", "record-merge", "install"):
            for end in ("merged", "installed r1 PLAN-1 (x.md)", "stopped: " + "word " * 40):
                line, finish = stage_note.text(stage, "09:05", 0, keys, end).split("\n")
                self.assertRegex(line, r"^%s 09:05-\d\d:\d\d ok exit 0 slug=s head=a{12} pr=7 merge=b{12} plan=PLAN-1$" % stage)
                self.assertEqual((BOARD.search(line), bool(BOARD.search(finish)), max(len(line), len(finish)) <= 120,
                                  finish[-1] != " "), (None, True, True, True))
        self.assertRegex(stage_note.text("attest", "09:05", 0, dict(keys, slug="s" * 60), None), r"^attest 09:05-\d\d:\d\d ok exit 0 slug=s{60} head=a{12} pr=7$")  # whole keys go, the last that fits stays
        self.assertRegex(stage_note.text("attest", "09:05", 9, keys, "merged"), r"^attest 09:05-\d\d:\d\d failed exit 9 slug=s head=a{12} pr=7 merge=b{12} plan=PLAN-1$")  # no finish: the job stays open
        page = lambda *path: open(os.path.join(HERE, "..", *path)).read()
        section = lambda heading: page("templates", "evidence", "RECORDS.md").split("\n## %s\n" % heading, 1)[1].split("\n## ", 1)[0]
        for heading, writer in (("timing.md", "pipeline/stage_note.py"), ("landed.md", "pipeline/record_merge.py")):
            self.assertIn(writer, section(heading))
        self.assertIn("`<stage> <HH:MM>-<HH:MM> <ok|failed> exit <N>[ <key>=<value>]...`", section("timing.md"))  # raw: one line
        self.assertIn("exit 11", section("timing.md"))
        self.assertIn("jobs/<date>-<name>/timing.md", page("workflow", "CONTEXT.md"))

    def test_the_stage_pages_state_the_timing_line(self):
        page = lambda name: open(os.path.join(HERE, "..", "stages", name), encoding="utf-8").read()
        section = lambda name, heading: re.sub(r"\s+", " ", page(name).split("\n## %s\n" % heading, 1)[1].split("\n## ", 1)[0])
        outputs = section("00-plan-approval.md", "Outputs")
        self.assertIn("No receipt on any refusal; the timing line is written either way.", outputs)
        self.assertNotIn("Nothing on any refusal.", outputs)
        outputs, check = section("05-attest.md", "Outputs"), section("05-attest.md", "Check")
        for words in ("Signed, under `<attempts>/SLUG/`", "(`{head}` filled in)", "The pull request body",
                      "this stage's line in the job's `timing.md`"):
            self.assertIn(words, outputs)
        self.assertIn("the pull request is merged", check)

    def test_a_gap_is_one_stderr_line_and_the_exit_is_0(self):
        store_profile(self.h, 'jobs = "jobs"')
        jobs, outside = os.path.join(self.root, "jobs"), os.path.join(self.h.home, "outside")
        os.makedirs(outside)
        rows = [("no-such-job", "no job folder for no-such-job", None, None), ("../x", "timing.md not written", None, None),
                ("a\nb", "timing.md not written", None, None), ("", "timing.md not written", None, None),
                ("linked-file", "timing.md not written", lambda: os.symlink(outside + "/timing.md", os.path.join(self.job("linked-file"), "timing.md")), None),
                ("linked-folder", "timing.md not written", lambda: os.symlink(outside, os.path.join(jobs, "linked-folder")), None),
                (SLUG, "timing.md not written: 2 job folders name this packet", lambda: [open(os.path.join(self.job(name), "decide.md"), "w").write("# the P packet fixture\n") for name in ("j1", "j2")], None),
                (SLUG, "timing.md not written", None, outside)]  # the last: a folder with no profile
        held = lambda: sorted(os.path.realpath(os.path.join(here, name)) for here, _dirs, names in os.walk(jobs) for name in names)
        for slug, words, setup, load in rows:
            with self.subTest(slug=slug):
                setup and setup()
                before = held()
                run = self.call(slug, worktree=load)
                self.assertEqual((run.returncode, run.stderr.count("\n"), "stage_note: " + words in run.stderr), (0, 1, True), run.stderr)
                self.assertEqual((held(), os.listdir(outside)), (before, []))  # nothing written, here or through a link

    def test_a_refused_batch_approve_writes_failed_exit_1_in_each_slugs_job(self):
        slugs = ("fx-one", "fx-two")
        jobs = [self.job(slug) for slug in slugs]
        store_profile(self.h, 'jobs = "jobs"')
        argv = ("approve.sh", self.h.wt, os.path.join(self.h.attempt, "findings.json"), *slugs)
        run = self.h.run(*argv)
        self.assertEqual((run.code, "no plan-review session id" in run.stderr), (1, True), run.stderr)  # refused before the work
        self.assertEqual([self.timing(folder)[-1] for folder in jobs], ["approve HH:MM-HH:MM failed exit 1 slug=%s" % slug for slug in slugs])
        os.remove(os.path.join(self.h.pipeline, "stage_note.py"))  # not linked: the writer beside stage_note.sh runs, a line each again
        again = [self.timing(folder) * 2 for folder in jobs]
        run = self.h.run(*argv)
        self.assertEqual((run.code, [self.timing(folder) for folder in jobs]), (1, again), run.stderr)
        os.remove(self.tool)  # missing: the stage's own exit is kept, nothing is written, one line names the file and the fix
        run = self.h.run(*argv)
        self.assertEqual((run.code, [self.timing(folder) for folder in jobs], self.notes(run)),
                         (1, again, [run.normalised(MISSING % (self.tool, self.h.tool))]), run.stderr)
        with open(self.tool, "w") as handle:
            handle.write(FAULT)  # failing: as missing, the writer's own line first
        run = self.h.run(*argv)
        self.assertEqual((run.code, [self.timing(folder) for folder in jobs], self.notes(run)),
                         (1, again, [run.normalised(FAILING % (self.tool, 3))]), run.stderr)

    def test_a_missing_writer_fails_a_stage_that_would_exit_0(self):
        folder = self.job(SLUG)  # fresh: no timing.md yet
        store_profile(self.h, 'deliveries = "store"\njobs = "jobs"')
        os.remove(self.tool)
        run = self.h.run("ship.sh", self.h.wt, SLUG, self.h.message, "Pi")  # store mode: the trap that removes its scratch first
        self.assertEqual((run.code, self.notes(run), os.path.exists(os.path.join(folder, "timing.md")),
                          [name for name in os.listdir(self.h.scratch) if name.startswith("ship.")]),
                         (11, [run.normalised(MISSING % (self.tool, self.h.tool))], False, []), run.stderr)

    def test_a_writer_that_exits_non_zero_fails_the_stage(self):
        folder = self.job(SLUG)
        store_profile(self.h, 'jobs = "jobs"')
        with open(self.tool, "w") as handle:
            handle.write(FAULT)
        run = self.h.run("ship.sh", self.h.wt, SLUG, self.h.message, "Pi")  # plain ship: the first trap shape
        stderr, notes = run.stderr.splitlines(), self.notes(run)
        self.assertEqual((run.code, notes, os.path.exists(os.path.join(folder, "timing.md"))),
                         (11, [run.normalised(FAILING % (self.tool, 3))], False), run.stderr)
        self.assertLess(stderr.index("writer fault"), stderr.index(notes[0]), run.stderr)  # the writer's own line comes first

    def test_no_jobs_key_and_no_writer_change_nothing(self):
        folder = self.job(SLUG)  # a folder a writer would find, though the profile names no jobs folder
        os.remove(self.tool)
        run = self.h.run("ship.sh", self.h.wt, SLUG, self.h.message, "Pi")
        self.assertEqual((run.code, self.notes(run), os.path.exists(os.path.join(folder, "timing.md"))), (0, [], False), run.stderr)

    def test_on_the_attest_merge_path_and_wait_merge_alone_the_finish_line_is_last(self):
        other = Harness()
        self.addCleanup(other.cleanup)
        a = self.h.attempt
        attest = (self.h.wt, SLUG, "7", "reviewer-session-0002", "implementer-session-0001", a + "/findings.json",
                  "No findings", "nothing was run", a + "/body.md")
        for h, script, argv in ((self.h, "attest.sh", attest), (other, "wait-merge.sh", (other.wt, "7", SLUG))):
            folder = self.job(SLUG, os.path.dirname(h.tree))
            store_profile(h, 'jobs = "jobs"')
            base_is_current(h)
            h._write("evidence/example/Metadata/attempts/%s/check.md" % SLUG, "pass\nHead: %s\n" % h.git(h.wt, "rev-parse", "HEAD"))
            run = h.run(script, *argv)
            self.assertEqual((run.code, self.timing(folder)), (0, self.merged(script[:-3], h.git(h.wt, "rev-parse", "HEAD")[:12], h.next_sha[:12])), run.stderr)

    def test_record_merge_run_as_a_script_writes_both_lines_and_in_process_none(self):
        h, folder = self.h, self.job(SLUG)
        store_profile(h, 'jobs = "jobs"')
        args = ["--worktree", h.wt, "--pr", "7", "--commit", h.next_sha, "--slug", SLUG]
        run = lambda *tail: subprocess.run([sys.executable, "-I", os.path.join(h.pipeline, "record_merge.py"), *args, *tail], env=h.env(), capture_output=True, text=True, check=False)
        self.assertEqual((run().returncode, run().returncode, self.timing(folder)), (0, 0, self.merged("record-merge", "", h.next_sha[:12]) * 2))  # a run, then a rerun
        self.assertEqual(run("--job", SLUG, "--check-title", "a title").returncode, 0)  # the title mode
        written, kept = self.timing(folder), dict(os.environ)
        out = io.StringIO()
        with mock.patch.dict(os.environ, h.env(), clear=True), contextlib.redirect_stdout(out):  # in process, under the script's environment
            code = record_merge.main(args)
        self.assertEqual((code, self.timing(folder)), (0, written))  # the job found, no line: in process names no stage
        self.assertIn("unchanged %s\n" % os.path.join(folder, "landed.md"), out.getvalue())
        self.assertTrue(dict(os.environ) == kept)  # restored; not assertEqual: its message would print the environment
        h.use_profile()  # no jobs key now, though the folder is found
        last = run()
        self.assertEqual((last.returncode, "unchanged" in last.stdout, self.notes(last), self.timing(folder)), (0, True, [], written))  # no line, no stderr line: note's return for no jobs folder

    def test_install_writes_installed_and_the_breaker_writes_stopped_within_120_columns(self):
        project = self.project()
        folder = self.job("2026-01-02-plan-001-fixture", project.tmp)
        save = lambda name, text: open(os.path.join(project.tmp, name), "w").write(text) and os.path.join(project.tmp, name)
        first = save("PLAN-SF-001-r1-feature-x.md", test_new_packet.PLAN_TEXT)
        third = save("PLAN-SF-001-r3-feature-x.md", test_new_packet.PLAN_TEXT.replace("revision: r1", "revision: r3"))
        self.assertEqual((project.install(first).returncode, self.timing(folder)),
                         (0, ["install HH:MM-HH:MM ok exit 0 plan=PLAN-SF-001", "installed r1 PLAN-SF-001 (PLAN-SF-001-r1-feature-x.md)"]))
        self.assertEqual(project.install(third).returncode, 1)
        self.assertEqual(self.timing(folder)[2:], ["install HH:MM-HH:MM failed exit 1 plan=PLAN-SF-001",
                                                   "stopped: PLAN-SF-001-r3-feature-x.md: revision r3 is past the circuit breaker ([method] breaker_revisions = 2):"])
        save("PLAN-SF-001-r1-feature-x.md", test_new_packet.PLAN_TEXT + "A later line.\n")
        self.assertEqual((project.install(first).returncode, len(self.timing(folder))), (1, 4))  # another refusal: nothing

    def test_new_packet_writes_its_line_in_the_slugs_job(self):
        project = self.project()
        plan = "PLAN-SF-001-r1-feature-x.md"
        open(os.path.join(project.tmp, plan), "w").write(test_new_packet.PLAN_TEXT)
        self.assertEqual(project.install(os.path.join(project.tmp, plan)).returncode, 0)
        folder = self.job("feature-stage-line", project.tmp)
        run = project.run("feature-stage-line", "WM1", plan=plan)
        self.assertEqual((run.returncode, self.timing(folder)), (0, ["new-packet HH:MM-HH:MM ok exit 0 slug=feature-stage-line"]))

    def test_ship_in_store_mode_ends_its_job_with_its_line_keeps_its_exit_and_removes_its_scratch(self):
        folder = self.job(SLUG)
        store_profile(self.h, 'deliveries = "store"\njobs = "jobs"')
        for mode, extra, code, verdict in (([], {}, 0, "ok"), (["amend"], {"STUB_FAIL": "make:check-documentation"}, 1, "failed")):
            run = self.h.run("ship.sh", self.h.wt, SLUG, self.h.message, "Pi", *mode, **extra)
            head = self.h.git(self.h.wt, "rev-parse", "HEAD")[:12]
            self.assertEqual((run.code, self.timing(folder)[-1]), (code, "ship HH:MM-HH:MM %s exit %d slug=%s head=%s" % (verdict, code, SLUG, head)), run.stderr)
            self.assertEqual([name for name in os.listdir(self.h.scratch) if name.startswith("ship.")], [])


if __name__ == "__main__":
    unittest.main()
