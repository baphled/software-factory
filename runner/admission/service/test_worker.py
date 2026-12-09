"""The worker's loop: back-off, down and up, isolation between projects, rate limit and permission, the health file."""
import contextlib
import io
import json
import os
import stat
import unittest
from functools import partial

from runner.admission.github import PermissionDenied, RateLimited
from runner.admission.metadata import AdmissionPending
from runner.admission.scan import ClockSkew, Result, scan
from runner.admission.service.fakes import CONFIG, DIGEST, FakeDeps, project, scratch
from runner.admission.worker import DOWN_AFTER, Worker, backoff


def health(worker):
    with open(os.path.join(worker.project.state, "health.json")) as handle:
        return json.load(handle)


class Loop(unittest.TestCase):
    def setUp(self):
        self.folder = scratch(self)
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def worker(self, scanner, name="example"):
        return Worker(project(os.path.join(self.folder, name), name), scanner, clock=lambda: 1000)

    def test_the_wait_doubles_from_fifteen_to_three_hundred_and_is_the_poll_after_a_good_scan(self):
        self.assertEqual([backoff(n) for n in range(1, 8)], [15, 30, 60, 120, 240, 300, 300])

    def test_twenty_failures_mark_only_that_project_down_and_another_still_publishes(self):
        broken, healthy = FakeDeps(), FakeDeps()
        broken.fail_fetch = True
        bad, good = self.worker(partial(scan, deps=broken), "broken"), self.worker(partial(scan, deps=healthy), "healthy")
        states = []
        for _ in range(DOWN_AFTER):
            bad.step(), good.step()
            states.append(health(bad)["status"])
        self.assertEqual((states[-2:], states.count("down"), health(good)["status"]), (["up", "down"], 1, "up"))
        self.assertEqual((broken.posts, [post[3] for post in healthy.posts]), ([], ["pending", "failure"]))

    def test_a_down_project_is_up_again_on_its_first_good_scan(self):
        deps = FakeDeps()
        deps.fail_fetch = True
        worker = self.worker(partial(scan, deps=deps))
        waits = [worker.step() for _ in range(DOWN_AFTER)]
        self.assertEqual((health(worker)["status"], waits[-1]), ("down", 300))
        deps.fail_fetch = False
        self.assertEqual(worker.step(), 15)
        self.assertEqual((health(worker)["status"], health(worker)["failures"]), ("up", 0))

    def test_a_rate_limit_waits_for_the_reset_and_a_permission_error_backs_off(self):
        errors = iter((RateLimited(120), PermissionDenied("refused")))
        worker = self.worker(lambda *_: (_ for _ in ()).throw(next(errors)))
        self.assertEqual([worker.step(), worker.step()], [120, 30])
        self.assertEqual(health(worker)["reason"], "refused")

    def test_a_clock_skew_marks_the_project_down_at_once(self):
        worker = self.worker(lambda *_: (_ for _ in ()).throw(ClockSkew(75.0)))
        worker.step()
        self.assertEqual((health(worker)["status"], health(worker)["skew"], health(worker)["failures"]), ("down", 75.0, 1))

    def test_health_holds_the_quota_the_skew_and_the_unacknowledged_policy_and_no_secret(self):
        pair = {"pinned": DIGEST, "tip": "d" * 64}
        worker = self.worker(lambda *_: Result(4321, 0.5, pair, "a" * 40, "e" * 64, "d" * 64))
        worker.step()
        text = open(os.path.join(worker.project.state, "health.json")).read()
        self.assertEqual((health(worker)["remaining"], health(worker)["skew"], health(worker)["policy_unacknowledged"]),
                         (4321, 0.5, pair))
        self.assertFalse(any(secret in text for secret in (CONFIG["github_read_token"], CONFIG["dropbox_read_token"])))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(worker.project.state, "health.json")).st_mode), 0o600)

    def test_an_unexpected_exception_is_a_failed_scan_naming_only_its_type(self):
        worker = self.worker(lambda *_: (_ for _ in ()).throw(KeyError("secret-token")))
        worker.step()
        self.assertEqual(health(worker)["reason"], "internal admission error: KeyError")

    def test_the_published_records_outlive_the_scans(self):
        seen = []
        worker = self.worker(lambda project, published: seen.append(published) or Result(1, 0.0, None, "", "", ""))
        worker.step(), worker.step()
        self.assertIs(seen[0], seen[1])

    def test_run_scans_until_stopped(self):
        class Stop:
            waits = []
            def is_set(self): return len(self.waits) >= 3
            def wait(self, seconds): self.waits.append(seconds)
        worker = self.worker(lambda *_: (_ for _ in ()).throw(AdmissionPending("down")))
        worker.run(Stop())
        self.assertEqual(Stop.waits, [15, 30, 60])
