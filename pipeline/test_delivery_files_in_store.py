"""The scripts that keep a delivery's files in the store (`evidence.deliveries = "store"`): ship.sh and open-pr.sh.
With the key on, each reads and writes its task, body, patch, prompt, review output and records files in the
delivery's folder (delivery_dir.sh) and keeps a bulk log by the digest rule: verdict, exit, size and sha256 always,
the log whole when it is at most `evidence.log_max_bytes`, else its first and last 50 lines. open-pr.sh still writes
`KEY.num` and `KEY.sid` in paths.work, where wait-merge.sh and rebase-confirm.sh read them, and copies the session
id to the delivery's folder. Nothing else may appear there, and nothing in the home. A script that obeys the rule is
listed in SCRIPTS; this spec fails a work-folder file that is not on KEEP_IN_WORK, and so guards the rule.
Stub commands, a temporary store, work folder and HOME, as in test_ship_sh.py. Every case that stops on an
unwritable store needs a user the mode bits bind, so it is skipped for root."""
import os
import re
import signal
import subprocess
import time
import unittest

import test_support
from test_delivery_dir import store_profile
from test_open_pr_sh import BODY, COMMENT, GH_WITH_TITLE, TASK, TITLE
from test_support import SLUG, HarnessTest, write_executable

SCRIPTS = ("ship.sh", "open-pr.sh")  # the scripts that obey the rule
# The two files open-pr.sh keeps in paths.work, with the reason: wait-merge.sh finds a delivery's key by `*.num` there
# and rebase-confirm.sh reads KEY.sid there; neither changes in this plan. This list goes when KEEP of work_keep.py
# names `*.num` and `SLUG.sid` with open-pr.sh as their writer (feature-review-files-in-the-store).
KEEP_IN_WORK = ("fx.num", "fx.sid")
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
        extra.setdefault("GH_PR_TITLE", TITLE)
        extra.setdefault("GH_COPILOT_REVIEWS", "1")
        extra.setdefault("GH_COPILOT_COMMENTS", COMMENT)
        return h.run("open-pr.sh", "fx", h.wt, "20", **extra)

    def work(self):
        """The files in paths.work that are not the harness's own scripts."""
        return {name for name in files(self.h.pipeline) if name.startswith("fx") or name.startswith(SLUG)}

    def strays(self):
        """Files this run left in the HOME outside the store, the work folder, the repositories and the stubs' logs."""
        added = files(self.h.home) - self.home_before
        kept = ("Projects/", "evidence/", ".cache/example-pipeline/", "stub.log", "stub-state/")
        return sorted(name for name in added if not name.startswith(kept))

    def check_work(self, key="fx"):
        """The rule: the work folder holds KEY.num and KEY.sid and no other file of the run, the HOME holds nothing
        new, and the work folder's session id is the one in the store."""
        names = self.work()
        self.assertEqual(names - set(KEEP_IN_WORK), set(), "a file of the delivery is in the work folder")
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
        self.assertEqual(self.work(), set(KEEP_IN_WORK))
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
        here = os.path.dirname(os.path.abspath(__file__))
        for name in SCRIPTS:
            with open(os.path.join(here, name)) as handle:
                self.assertIn("delivery_dir.sh", handle.read(), name)


if __name__ == "__main__":
    unittest.main()
