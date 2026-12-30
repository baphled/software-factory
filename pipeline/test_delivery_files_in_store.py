"""The scripts that keep a delivery's files in the store (`evidence.deliveries = "store"`): ship.sh, open-pr.sh,
pi-review.sh, review-status.sh, approve.sh and attest.sh.
With the key on, each reads and writes its task, body, patch, prompt, review output, session id and records files in
the delivery's folder (delivery_dir.sh) and keeps a bulk log by the digest rule: verdict, exit, size and sha256
always, the log whole when it is at most `evidence.log_max_bytes`, else its first and last 50 lines. open-pr.sh
still writes `KEY.num` and `KEY.sid` in paths.work, where wait-merge.sh and rebase-confirm.sh read them, and copies
the session id to the delivery's folder; attest.sh keeps `pr-N-attest.argv`, a command line, there too. Nothing else
may appear there, and nothing in the home. A script that obeys the rule is listed in SCRIPTS; a script that only
reads a file of paths.work is in READ_ONLY with its reason; a Python script that reads it through the loaded profile (READS) is in READERS. This spec fails a work-folder file that KEEP of
work_keep.py does not match, and so guards the rule.
Stub commands, a temporary store, work folder and HOME, as in test_ship_sh.py. Every case that stops on an
unwritable store needs a user the mode bits bind, so it is skipped for root."""
import os
import re
import signal
import subprocess
import time
import unittest

import test_support
import work_keep
from test_attest_sh import base_is_current
from test_delivery_dir import store_profile
from test_open_pr_sh import BODY, COMMENT, GH_WITH_TITLE, TASK, TITLE
from test_pi_review_sh import GIVEN, PROMPT, REPLY
from test_review_status_sh import LINES, SID
from test_support import SLUG, HarnessTest, write_executable, yaml_path

SCRIPTS = ("ship.sh", "open-pr.sh", "pi-review.sh", "review-status.sh", "approve.sh", "attest.sh")  # obey the rule
# Scripts that read or write paths.work and are not on SCRIPTS, with the reason: each uses only files KEEP names.
READ_ONLY = {"wait-merge.sh": "reads *.num and pr-N-attest.argv, writes SLUG-queue-msg.txt and merge-trial.lock",
             "rebase-confirm.sh": "reads SLUG.sid, keeps its own state files",
             "gates.py": "writes the log a gate or command names",
             "delivery_dir.sh": "the helper: names paths.work for a profile whose key is off"}
# Scripts that read paths.work by `PATHS_WORK` or a subscript of the loaded profile (READS), with the reason each is not on SCRIPTS.
READERS = {"delivery_status.py": "gives a delivery its stage: reads its store folder, then paths.work",
           "dispatcher.py": "lists the stalled deliveries from delivery_status.rows; reads rerun records in the store folder",
           "evidence_migrate.py": "the migrator: copies a delivery's SLUG-* files from paths.work into its store folder",
           "live_sync.py": "names the folder of the release run lock",
           "release_cli.py": "names the folder of the release run lock",
           "profile.py": "prints the key in the settings listing"}
READS = re.compile(r"""PATHS_WORK|\["paths"\]\["work"\]|\['paths'\]\['work'\]|\["paths\.work"\]|\['paths\.work'\]""")
HERE = os.path.dirname(os.path.abspath(__file__))
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\n$")
NOT_ROOT = unittest.skipIf(os.geteuid() == 0, "root ignores the mode bits")


def files(root):
    return {os.path.relpath(os.path.join(here, name), root) for here, _dirs, names in os.walk(root) for name in names}


class StoreTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.on()
        h = self.h
        self.store = os.path.join(os.path.realpath(h.tree), "Metadata", "attempts", "fx", "work")
        self.ship_store = os.path.join(os.path.realpath(h.tree), "Metadata", "attempts", SLUG, "work")
        self.home_before = files(h.home)

    def on(self, extra=""):
        store_profile(self.h, 'deliveries = "store"' + extra)

    def ship(self, slug=SLUG, **extra):
        return self.h.run("ship.sh", self.h.wt, slug, self.h.message, "Pi", **extra)

    def open_pr(self, task=True, **extra):
        """open-pr.sh for a PR that exists, its task and body in the delivery's folder, the branch pushed."""
        h = self.h
        write_executable(os.path.join(h.home, "bin", "gh"), GH_WITH_TITLE)
        os.makedirs(self.store, exist_ok=True)
        for name, text in (("fx-body.md", BODY % "x"), ("fx-task.txt", TASK))[:2 if task else 1]:
            if not os.path.exists(os.path.join(self.store, name)):
                with open(os.path.join(self.store, name), "w") as handle:
                    handle.write(text)
        os.makedirs(os.path.join(h.tree, "Metadata", "attempts", "fx"), exist_ok=True)
        with open(os.path.join(h.tree, "Metadata", "attempts", "fx", "packet.json"), "w") as handle:
            handle.write('{"packet_id": "PLAN-SF-020/PD3", "title": "feature-x: x"}\n')
        if h.git(h.wt, "status", "--porcelain"):
            h.git(h.wt, "add", "-A")
            h.git(h.wt, "commit", "-q", "-m", "fixture: open the PR")
        h.git(h.wt, "push", "-q", "-u", "origin", "feature/x")
        self.check_record(os.path.join(h.tree, "Metadata", "attempts", "fx"))
        extra.setdefault("GH_PR_TITLE", TITLE)
        extra.setdefault("GH_COPILOT_REVIEWS", "1")
        extra.setdefault("GH_COPILOT_COMMENTS", COMMENT)
        return h.run("open-pr.sh", "fx", h.wt, "20", **extra)

    def check_record(self, folder):
        """The independent check's pass for the worktree's HEAD, in the delivery's attempts folder."""
        with open(os.path.join(folder, "check.md"), "w") as handle:
            handle.write("pass\nHead: %s\n" % self.h.git(self.h.wt, "rev-parse", "HEAD"))

    def work(self):
        """The files in paths.work that are not the harness's own scripts."""
        return {name for name in files(self.h.pipeline) if name.startswith("fx") or name.startswith(SLUG)}

    def strays(self):
        """Files this run left in the HOME outside the store, the work folder, the repositories and the stubs' logs."""
        added = files(self.h.home) - self.home_before
        kept = ("Projects/", "evidence/", ".cache/example-pipeline/", "stub.log", "stub-state/")
        return sorted(name for name in added if not name.startswith(kept))

    def check_work(self, key="fx"):
        """The rule: the work folder holds only files KEEP matches, the HOME holds nothing new, and the work
        folder's session id is the one in the store."""
        names = self.work()
        self.assertEqual({n for n in names if not work_keep.matches(n, key)}, set(),
                         "a file of the delivery is in the work folder")
        self.assertEqual(self.strays(), [])
        self.assertEqual(self.read(self.h.pipeline, key + ".sid"), self.read(self.store, key + ".sid"))

    def read(self, folder, name):
        with open(os.path.join(folder, name)) as handle:
            return handle.read()

    def test_ship_leaves_its_files_in_the_delivery_s_folder_and_a_small_log_whole(self):
        run = self.ship()
        self.assertEqual((run.code, run.stderr), (0, ""), run.stdout)
        self.assertEqual(sorted(files(self.ship_store)), [
            SLUG + "-gates.digest", SLUG + "-gates.log", SLUG + "-gosec.txt", SLUG + "-push.digest",
            SLUG + "-push.log", SLUG + "-records.json"])
        size = len(self.read(self.ship_store, SLUG + "-gates.log"))
        self.assertEqual(self.read(self.ship_store, SLUG + "-gates.digest").splitlines()[:3],
                         ["verdict: pass", "exit: 0", "size: %d" % size])
        self.assertEqual(self.work() - {"fx.num", "fx.sid"}, set())
        self.assertEqual(self.strays(), [])
        self.assertEqual(os.listdir(self.h.scratch), [])

    def test_a_large_log_is_kept_as_its_digest_head_and_tail(self):
        self.on("\nlog_max_bytes = 100")
        hook = "#!/bin/bash\nfor i in $(seq 1 300); do echo \"hook line $i\" >&2; done\n"
        write_executable(os.path.join(self.h.home, "Projects", "origin.git", "hooks", "pre-receive"), hook)
        self.assertEqual(self.ship().code, 0)
        names = os.listdir(self.ship_store)
        self.assertEqual(sorted(n for n in names if "push" in n), [SLUG + "-push.digest", SLUG + "-push.head",
                                                                   SLUG + "-push.tail"])
        head, tail = (self.read(self.ship_store, SLUG + "-push." + part).splitlines() for part in ("head", "tail"))
        self.assertEqual((len(head), len(tail), "hook line 1" in head[0], any("hook line 300" in l for l in tail)),
                         (50, 50, True, True))
        digest = self.read(self.ship_store, SLUG + "-push.digest")
        self.assertRegex(digest, r"^verdict: pass\nexit: 0\nsize: \d{4,}\nsha256: [0-9a-f]{64}\n$")

    def test_a_second_run_leaves_nothing_of_the_first_beside_its_digest(self):
        self.on("\nlog_max_bytes = 100")
        hook = "#!/bin/bash\nfor i in $(seq 1 300); do echo \"hook line $i\" >&2; done\n"
        write_executable(os.path.join(self.h.home, "Projects", "origin.git", "hooks", "pre-receive"), hook)
        self.assertEqual(self.ship().code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.ship_store, SLUG + "-push.head")))
        self.on("\nlog_max_bytes = 100000")
        run = self.h.run("ship.sh", self.h.wt, SLUG, self.h.message, "Pi", "amend",
                         STUB_FAIL="make:check-documentation")
        self.assertEqual((run.code, run.stderr), (1, "ship: a gate failed; not pushing\n"), run.stdout)
        self.assertEqual(sorted(n for n in os.listdir(self.ship_store) if "push" in n), [],
                         "a failed gate left the digest of an earlier push")

    def test_the_digest_is_written_when_the_gates_fail_as_well_as_when_they_pass(self):
        run = self.ship(STUB_FAIL="make:check-documentation")
        self.assertEqual(run.code, 1)
        digest = self.read(self.ship_store, SLUG + "-gates.digest")
        self.assertTrue(digest.startswith("verdict: fail\nexit: 1\n"), digest)
        self.assertFalse(os.path.exists(os.path.join(self.ship_store, SLUG + "-push.digest")), "nothing was pushed")
        self.assertEqual(self.strays(), [])

    def test_open_pr_leaves_its_files_in_the_delivery_s_folder_and_two_in_the_work_folder(self):
        run = self.open_pr()
        self.assertEqual((run.code, run.stderr), (0, ""), run.stdout)
        self.assertEqual(sorted(files(self.store)), ["fx-body.md", "fx-bot.txt", "fx-review.out", "fx-review.txt",
                                                     "fx-task.txt", "fx.patch", "fx.sid"])
        self.check_work()
        self.assertEqual(self.work(), {"fx.num", "fx.sid"})
        self.assertEqual(self.read(self.h.pipeline, "fx.num"), "7\n")
        self.assertRegex(self.read(self.h.pipeline, "fx.sid"), UUID)
        self.assertRegex(self.read(self.h.pipeline, "fx.num"), r"^[0-9]+\n$")
        self.assertEqual(os.listdir(self.h.scratch), [])

    def test_both_files_exist_before_the_reviewer_is_started(self):
        mark = os.path.join(self.h.home, "mark")
        probe = ('#!/bin/bash\ncd %s && [ -s fx.num ] && [ -s fx.sid ] && [ -s %s/fx.sid ] && [ -s %s/fx-review.txt ] '
                 '&& echo seen > %s\n') % (self.h.pipeline, self.store, self.store, mark)
        write_executable(os.path.join(self.h.home, "bin", "nohup"), probe)
        self.assertEqual(self.open_pr().code, 0)
        self.assertTrue(os.path.exists(mark), "the reviewer started before its files were written")

    def test_with_the_key_off_both_scripts_keep_their_files_in_the_work_folder_as_today(self):
        test_support.Harness.use_profile(self.h)  # the example profile as it is: no key
        self.assertEqual(self.ship().code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.h.pipeline, SLUG + "-records.json")))
        self.assertEqual(files(self.ship_store) if os.path.isdir(self.ship_store) else set(), set())
        self.store = self.h.pipeline  # task and body where they were
        run = self.open_pr()
        self.assertEqual(run.code, 0, run.stdout)
        self.assertEqual({n for n in self.work() if n.startswith("fx")},
                         {"fx-body.md", "fx-bot.txt", "fx-review.out", "fx-review.txt", "fx-task.txt", "fx.num",
                          "fx.patch", "fx.sid"})
        self.assertFalse(os.path.exists(os.path.join(self.h.tree, "Metadata", "attempts", "fx", "work")))

    @NOT_ROOT
    def test_a_read_only_store_stops_open_pr_with_one_line_and_no_pr_call(self):
        os.makedirs(self.store)
        os.chmod(self.store, 0o555)
        self.addCleanup(os.chmod, self.store, 0o755)
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH_WITH_TITLE)
        run = self.h.run("open-pr.sh", "fx", self.h.wt, "20")
        self.assertEqual((run.code, run.stdout, len(run.stderr.splitlines()), "attempts/fx/work" in run.stderr),
                         (1, "", 1, True))
        self.assertEqual([line for line in run.trace if line.startswith("gh ")], [])

    @NOT_ROOT
    def test_a_read_only_store_stops_ship_before_anything_is_committed(self):
        os.makedirs(self.ship_store)
        os.chmod(self.ship_store, 0o555)
        self.addCleanup(os.chmod, self.ship_store, 0o755)
        run = self.ship()
        self.assertEqual((run.code, len(run.stderr.splitlines()), "attempts/%s/work" % SLUG in run.stderr),
                         (1, 1, True))
        self.assertEqual(self.h.git(self.h.wt, "rev-parse", "HEAD"), self.h.next_sha)

    def test_a_failure_after_the_first_file_leaves_what_was_written_and_no_empty_file(self):
        run = self.open_pr(task=False)  # the prompt cannot be built: the patch and the bot's file are already there
        self.assertNotEqual(run.code, 0)
        left = files(self.store)
        self.assertEqual(sorted(left), ["fx-body.md", "fx-bot.txt", "fx.patch"])
        for name in left:
            self.assertGreater(os.path.getsize(os.path.join(self.store, name)), 0, name)
        self.assertEqual(os.listdir(self.h.scratch), [])

    def test_a_slug_from_a_branch_name_with_a_slash_is_refused_before_anything_is_staged(self):
        run = self.ship(slug="feature/x")
        self.assertEqual((run.code, len(run.stderr.splitlines()), "delivery_dir" in run.stderr), (1, 1, True))
        self.assertEqual(self.h.git(self.h.wt, "diff", "--cached", "--name-only"), "")

    def test_the_scratch_is_removed_when_ship_is_cancelled(self):
        h = self.h
        mark = os.path.join(h.home, "hanging")
        write_executable(os.path.join(h.home, "bin", "make"),
                         '#!/bin/bash\necho up > %s\nexec "$(command -v -p sleep)" 60\n' % mark)
        argv = [os.path.join(h.pipeline, "ship.sh"), h.wt, SLUG, h.message, "Pi"]
        with subprocess.Popen(argv, cwd=h.home, env=h.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, start_new_session=True) as child:
            deadline = time.monotonic() + 60
            while not os.path.exists(mark) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(os.path.exists(mark), "ship.sh never reached the commit")
            self.assertNotEqual(os.listdir(h.scratch), [], "the scratch exists while it runs")
            os.killpg(child.pid, signal.SIGTERM)
            child.communicate(timeout=60)
        h.settle(child.pid)
        self.assertEqual(os.listdir(h.scratch), [])

    def test_the_spec_fails_a_third_file_in_the_work_folder_and_a_session_id_that_differs_from_the_store(self):
        self.assertEqual(self.open_pr().code, 0)
        self.check_work()
        sid = os.path.join(self.h.pipeline, "fx.sid")
        with open(sid) as handle:
            good = handle.read()
        with open(sid, "w") as handle:
            handle.write("0" * 8 + good[8:])
        with self.assertRaises(AssertionError):
            self.check_work()
        with open(sid, "w") as handle:
            handle.write(good)
        with open(os.path.join(self.h.pipeline, "fx-review.txt"), "w") as handle:
            handle.write("a third file\n")
        with self.assertRaises(AssertionError):
            self.check_work()

    def test_the_listed_scripts_are_the_ones_that_name_the_helper(self):
        for name in SCRIPTS:
            self.assertIn("delivery_dir.sh", self.source(name), name)

    def source(self, name):
        with open(os.path.join(HERE, name)) as handle:
            return handle.read()

    def test_a_script_that_reads_the_work_folder_is_listed_or_read_only_with_a_reason(self):
        used = {n for n in os.listdir(HERE) if n.endswith((".sh", ".py")) and not n.startswith("test_")
                and READS.search(self.source(n))}
        self.assertEqual(sorted(used - set(SCRIPTS) - set(READ_ONLY) - set(READERS)), [])
        self.assertEqual(sorted((set(READ_ONLY) | set(READERS)) - used), [], "a listed script that no longer reads the folder")
        self.assertTrue(all(READ_ONLY.values()) and all(READERS.values()))
        for name in ("delivery_status.py", "dispatcher.py"):  # the two that give a delivery its stage read the store key
            self.assertIn('["deliveries"]', self.source(name), name)

    # --- the keep list: work_keep.py -----------------------------------------------------------------------------
    def test_the_keep_list_names_the_files_the_read_only_scripts_use_and_the_gate_logs(self):
        patterns = {entry.pattern for entry in work_keep.KEEP}
        self.assertLessEqual({"SLUG-queue-msg.txt", "pr-N-attest.argv", "*.num", "SLUG.sid", "merge-trial.lock",
                              work_keep.GATE_LOG},
                             patterns)
        self.assertTrue(all(entry.script and entry.reason for entry in work_keep.KEEP))
        profile = {"gates": [{"log": "$FACTORY_NAME-gosec.txt"}, {"name": "no log"}],
                   "commands": {"c": {"log": "r.log"}}}
        for name in ("fx.num", "fx.sid", "pr-12-attest.argv", "fx-queue-msg.txt", "merge-trial.lock", "r.log",
                     "anything-gosec.txt"):
            self.assertTrue(work_keep.matches(name, "fx", profile), name)
        for name in ("fx-review.out", "fx-plan-review.session", "pr-x-attest.argv", "fx-gosec.txt.bak", "other.sid"):
            self.assertFalse(work_keep.matches(name, "fx", profile), name)

    def test_a_profile_with_no_gate_log_name_keeps_the_fixed_patterns_only(self):
        for profile in (None, {}, {"gates": [], "commands": {}}):
            self.assertTrue(work_keep.matches("fx.sid", "fx", profile))
            self.assertFalse(work_keep.matches("r.log", "fx", profile))

    def test_every_keep_entry_names_a_file_its_script_still_uses(self):
        for entry in work_keep.KEEP:
            if entry.pattern == work_keep.GATE_LOG:
                continue
            form = entry.pattern.replace("SLUG", "").replace("*", "").replace("pr-N-", "").strip(".-")
            self.assertIn(form, self.source(entry.script), entry)

    def test_a_keep_entry_whose_script_no_longer_uses_its_file_fails(self):
        gone = work_keep.Keep("SLUG-nothing-uses-this.txt", "wait-merge.sh", "stale")
        with self.assertRaises(AssertionError):
            self.assertIn("nothing-uses-this.txt", self.source(gone.script))

    # --- pi-review.sh, review-status.sh, approve.sh, attest.sh -----------------------------------------------------
    def turn(self, *args, **extra):
        extra.setdefault("PYTHONPATH", yaml_path())
        extra.setdefault("PI_REPLY", REPLY)
        extra.setdefault("PI_SESSION", "here")
        prompt = self.h._write("prompt.txt", PROMPT)
        return self.h.run("pi-review.sh", "--turn", "--slug", "x", *args, "QA-Engineer", self.h.wt, prompt, **extra)

    def keys_in(self, folder):
        return [n for n in os.listdir(folder) if re.search(r"key|token|secret|argv", n, re.I)]

    def test_a_review_turn_leaves_its_reply_and_session_in_the_store_and_the_work_files_alone(self):
        self.h._write(".cache/example-pipeline/x.sid", GIVEN + "\n")
        self.h._write(".cache/example-pipeline/x.num", "7\n")
        xstore = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work")
        run = self.turn("--session", GIVEN)
        self.assertEqual(run.code, 0, run.process.stderr)
        self.assertEqual(sorted(files(xstore)), ["x-review.out", "x-review.session"])
        self.assertEqual(self.read(xstore, "x-review.session"), GIVEN + "\n")
        self.assertEqual(sorted(n for n in files(self.h.pipeline) if n.startswith("x")), ["x.num", "x.sid"])
        self.assertEqual((self.read(self.h.pipeline, "x.num"), self.read(self.h.pipeline, "x.sid")),
                         ("7\n", GIVEN + "\n"))
        self.assertEqual(os.listdir(self.h.scratch), [])
        self.assertEqual([n for n in self.strays() if not n.startswith(".pi/") and n != "prompt.txt"], [])

    def test_a_reviewer_that_exits_non_zero_still_leaves_its_output_and_exit_status_in_the_store(self):
        xstore = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work")
        run = self.turn(PI_EXIT="3")
        self.assertEqual(run.code, 3, run.pin())
        self.assertIn(REPLY, self.read(xstore, "x-review.out"))
        self.assertEqual(self.read(xstore, "x-review.exit"), "3\n")
        self.assertFalse(os.path.exists(os.path.join(xstore, "x-review.session")))

    @NOT_ROOT
    def test_a_store_that_cannot_be_written_stops_the_turn_before_the_reviewer_runs(self):
        xstore = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work")
        os.makedirs(xstore)
        os.chmod(xstore, 0o555)
        self.addCleanup(os.chmod, xstore, 0o755)
        run = self.turn()
        ran = os.path.exists(os.path.join(self.h.state, "pi.argv"))
        self.assertEqual((run.code, len(run.process.stderr.splitlines()), ran), (1, 1, False), run.process.stderr)

    def test_a_killed_turn_leaves_no_session_file_and_no_scratch(self):
        xstore = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work")
        run = self.turn(PI_EXIT="143")
        self.assertEqual(run.code, 143, run.pin())
        self.assertEqual(sorted(os.listdir(xstore)), ["x-review.exit", "x-review.out", "x-review.rerun"])
        self.assertEqual(os.listdir(self.h.scratch), [])

    def test_review_status_reads_the_session_id_the_store_holds(self):
        """open-pr.sh keeps fx.sid in the store as well as in paths.work; with the key on a key's status is read from
        the store, so the copy in paths.work may be gone."""
        os.makedirs(self.store)
        with open(os.path.join(self.store, "fx.sid"), "w") as handle:
            handle.write(SID + "\n")
        self.h._write(".pi/agent/sessions/2026-12-07/abc_" + SID + ".jsonl", "\n".join(LINES) + "\n")
        run = self.h.run("review-status.sh", "fx", FACTORY_HOME=self.h.factory, ALL="1")
        self.assertEqual((run.code, "fx: " in run.stdout and "finished" in run.stdout), (0, True), run.pin())
        self.assertEqual(self.read(self.store, "fx.sid"), SID + "\n")

    def test_approve_reads_the_plan_review_session_from_the_store(self):
        sid = "01a217ce-07d3-738b-9863-28a360afef28"
        folder = os.path.join(self.h.attempt, "work")
        os.makedirs(folder)
        with open(os.path.join(folder, SLUG + "-plan-review.session"), "w") as handle:
            handle.write(sid + "\n")
        run = self.h.run("approve.sh", self.h.wt, SLUG, os.path.join(self.h.attempt, "findings.json"))
        self.assertNotIn("no plan-review session id", run.stderr)  # it got past the session, to the plan check
        os.rename(os.path.join(folder, SLUG + "-plan-review.session"), os.path.join(self.h.pipeline, "s"))
        run = self.h.run("approve.sh", self.h.wt, SLUG, os.path.join(self.h.attempt, "findings.json"))
        self.assertIn("no plan-review session id in " + run.normalised(os.path.join(folder, "")), run.stderr)

    def attest(self, lines, **extra):
        write_executable(os.path.join(self.h.home, "bin", "nohup"),
                         "#!/bin/bash\nfor i in $(seq 1 %d); do echo \"gate line $i\"; done\n" % lines)
        base_is_current(self.h)
        a = self.h.attempt
        self.check_record(a)
        return self.h.run("attest.sh", self.h.wt, SLUG, "7", "reviewer-session-0002", "implementer-session-0001",
                          a + "/findings.json", "No findings", "nothing was run", a + "/body.md", **extra)

    def test_attest_keeps_the_release_log_by_the_digest_rule_and_its_argument_file_in_the_work_folder(self):
        run = self.attest(3)
        self.assertEqual(run.code, 0, run.pin())
        folder = self.ship_store
        self.assertEqual(sorted(files(folder)), [SLUG + "-release.digest", SLUG + "-release.log"])
        self.assertEqual(self.read(folder, SLUG + "-release.log"), "gate line 1\ngate line 2\ngate line 3\n")
        self.assertRegex(self.read(folder, SLUG + "-release.digest"),
                         r"^verdict: pass\nexit: 0\nsize: 36\nsha256: [0-9a-f]{64}\n$")
        self.assertEqual(self.keys_in(folder), [])
        self.assertFalse(os.path.exists(os.path.join(self.h.pipeline, SLUG + "-release.log")))
        self.assertEqual(os.listdir(self.h.scratch), [])

    def test_attest_keeps_the_head_and_tail_of_a_large_release_log(self):
        self.on("\nlog_max_bytes = 100")
        self.assertEqual(self.attest(300).code, 0)
        self.assertEqual(sorted(files(self.ship_store)), [SLUG + "-release.digest", SLUG + "-release.head",
                                                          SLUG + "-release.tail"])
        self.assertEqual(len(self.read(self.ship_store, SLUG + "-release.head").splitlines()), 50)

    def test_attest_never_writes_its_command_line_to_the_store(self):
        """pr-N-attest.argv holds the signer's arguments: it is made in paths.work, where wait-merge.sh reads it; the
        store gets no file named for it."""
        self.attest(1)
        self.assertEqual([n for n in files(self.ship_store) if "argv" in n], [])
        self.assertTrue(os.path.exists(os.path.join(self.h.pipeline, "pr-7-attest.argv")))
        self.assertIn("pr-$pr-attest.argv", self.source("attest.sh"))
        self.assertNotIn('$SD/pr-', self.source("attest.sh"))

    def test_with_the_key_off_attest_keeps_its_release_log_in_the_work_folder_as_today(self):
        test_support.Harness.use_profile(self.h)
        self.assertEqual(self.attest(2).code, 0)
        self.assertEqual(self.read(self.h.pipeline, SLUG + "-release.log"), "gate line 1\ngate line 2\n")
        self.assertFalse(os.path.exists(self.ship_store))

    def test_a_file_named_for_a_key_or_a_token_in_a_store_folder_fails_the_spec(self):
        os.makedirs(self.store)
        self.assertEqual(self.keys_in(self.store), [])
        with open(os.path.join(self.store, "fx-signing.key"), "w") as handle:
            handle.write("x")
        self.assertEqual(self.keys_in(self.store), ["fx-signing.key"])


if __name__ == "__main__":
    unittest.main()
