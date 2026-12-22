"""This repository's own profile releases by finished plan: `release.auto = "plan"`, the age ceiling at its default and
the live clone named (owner's word of 18 December). Packets PLAN-SF-022/JWE1 and PLAN-SF-027/LCS1. It reads the worktree's `factory.toml`, as
test_evidence_root.py does, because release_policy.py reads the profile from the reviewed commit."""
import os
import subprocess
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # pipeline/: it also runs on its own, under -I
import profile  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(ROOT, 'factory.toml')


class OwnReleaseModeTest(unittest.TestCase):
    def test_the_profile_releases_by_finished_plan_and_names_the_live_clone(self):
        with open(FILE, 'rb') as handle:
            release = profile.validate(tomllib.load(handle), profile.SCHEMA)['release']
        self.assertEqual(release['auto'], 'plan')
        self.assertEqual(release['max_age_days'], 14)
        self.assertEqual(release['live_checkout'], os.path.expanduser('~/Projects/software-factory.git/live'))

    def test_profile_check_accepts_the_file(self):
        done = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'pipeline', 'profile.py'), 'check', '--file', FILE],
                              capture_output=True, text=True, check=False, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == '__main__':
    unittest.main()
