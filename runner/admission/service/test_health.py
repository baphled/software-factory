"""`health`: exit codes, the shadow rule and that no secret is printed."""
import contextlib
import io
import json
import os
import unittest

from runner.admission.health import main
from runner.admission.service.fakes import scratch
from runner.admission.supervisor import touch

NOW = 5000.0
PIN, TIP = "a" * 64, "b" * 64
ROW = '[[project]]\nname="p"\nrepository="o/p"\nrepository_id=1\nbranch="next"\nmode="%s"\n'


class Health(unittest.TestCase):
    def setUp(self):
        self.home = scratch(self)
        self.state = os.path.join(self.home, "projects", "p", "state")
        os.makedirs(self.state)

    def run_health(self, mode="live", health=None, beat=NOW):
        with open(os.path.join(self.home, "projects.toml"), "w") as handle:
            handle.write(ROW % mode)
        if health is not None:
            with open(os.path.join(self.state, "health.json"), "w") as handle:
                json.dump(health, handle)
            touch(os.path.join(self.state, "heartbeat"))
            os.utime(os.path.join(self.state, "heartbeat"), (beat, beat))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["p", "--home", self.home], now=lambda: NOW)
        return code, out.getvalue()

    def up(self, **more):
        return dict({"status": "up", "remaining": 4000, "skew": 0.5, "policy_unacknowledged": None}, **more)

    def test_a_shadow_project_that_scans_is_up(self):
        self.assertEqual(self.run_health("shadow", self.up())[0], 0)

    def test_an_unacknowledged_policy_exits_four_naming_both_hashes(self):
        code, out = self.run_health(health=self.up(policy_unacknowledged={"pinned": PIN, "tip": TIP}))
        self.assertEqual((code, out.strip()), (4, "p policy_unacknowledged: pinned %s tip %s" % (PIN, TIP)))

    def test_a_worker_whose_scans_fail_is_still_up_and_says_how_many_and_why(self):
        code, out = self.run_health(health=self.up(remaining=None, skew=None, failures=3, reason="no installation\x1b[0m"))
        self.assertEqual((code, out.strip()), (0, "p up: remaining ? skew ? failing 3 scans: no installation [0m"))

    def test_a_worker_with_no_failed_scan_prints_the_line_it_always_did(self):
        for failures in (0, None, "3", True, -1):
            with self.subTest(failures=failures):
                code, out = self.run_health(health=self.up(failures=failures, reason="old"))
                self.assertEqual((code, out.strip()), (0, "p up: remaining 4000 skew 0.5"))

    def test_a_down_project_exits_three_with_its_reason(self):
        code, out = self.run_health(health={"status": "down", "reason": "tip fetch failed"})
        self.assertEqual((code, out.strip()), (3, "p down: tip fetch failed"))

    def test_down_wins_over_an_unacknowledged_policy(self):
        self.assertEqual(self.run_health(health={"status": "down", "policy_unacknowledged": {"pinned": PIN, "tip": TIP}})[0], 3)

    def test_a_silent_worker_a_missing_file_and_mode_off_exit_three(self):
        self.assertEqual(self.run_health(health=self.up(), beat=NOW - 301)[0], 3)
        self.assertEqual(self.run_health()[0], 3)
        self.assertEqual(self.run_health("off", self.up())[0], 3)

    def test_nothing_but_the_whitelisted_fields_is_printed(self):
        health = self.up(token="ghs_secret", private_key="PEM", github_read_token="read-secret", skew="ghs_secret")
        self.assertNotIn("secret", self.run_health(health=health)[1])

    def test_an_unknown_project_exits_two(self):
        self.run_health()
        self.assertEqual(main(["q", "--home", self.home]), 2)

    def test_a_project_is_found_by_its_repository_slug(self):
        self.run_health("live", self.up())
        with open(os.path.join(self.home, "projects.toml"), "w") as handle:
            handle.write(ROW.replace('name="p"', 'name="renamed"') % "live")
        os.rename(os.path.join(self.home, "projects", "p"), os.path.join(self.home, "projects", "renamed"))
        self.assertEqual(main(["o/p", "--home", self.home], now=lambda: NOW), 0)

    def test_that_project_is_still_found_by_its_name(self):
        self.test_a_project_is_found_by_its_repository_slug()
        self.assertEqual(main(["renamed", "--home", self.home], now=lambda: NOW), 0)
