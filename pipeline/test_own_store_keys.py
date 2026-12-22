"""This repository's own profile (factory.toml) keeps its deliveries in the evidence store: the delivery folder key,
the jobs folder and the store check are on. The spec reads the file as it is (no base copy, no store on disk)."""
import os
import subprocess
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # profile.py, not the standard library module
import profile as factory_profile  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(os.path.dirname(HERE), 'factory.toml')


def load():
    with open(FILE, 'rb') as handle:
        data = tomllib.load(handle)
    return data, factory_profile.validate(data, factory_profile.SCHEMA)


class OwnStoreKeys(unittest.TestCase):
    def test_the_store_keys_are_on(self):
        data, _ = load()
        self.assertEqual((data['evidence'].get('deliveries'), data['evidence'].get('jobs'),
                          data['docs'].get('evidence_check')), ('store', 'jobs', True))

    def test_the_jobs_folder_stays_inside_the_evidence_root(self):
        data, _ = load()
        jobs = data['evidence']['jobs']
        self.assertFalse(os.path.isabs(jobs) or '..' in jobs.split('/'), jobs)

    def test_the_log_limit_is_unset_or_the_default(self):
        data, _ = load()
        self.assertIn(data['evidence'].get('log_max_bytes', 65536), (65536,))

    def test_the_loader_accepts_the_file(self):
        done = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'profile.py'), 'check', '--file', FILE],
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)


if __name__ == '__main__':
    unittest.main()
