"""The evidence root of this repository's profile holds signed records only and may be a synced folder, so the
publisher's home (its App key and tokens) must never sit under it, or the secrets would be copied wherever the
records go. Packet PLAN-SF-005/E1."""
import os
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # pipeline/: it also runs on its own, under -I
import profile  # noqa: E402
import publisher_install  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def own_values():
    """The repository's profile values, validated against the schema (as test_work_model_profile.py reads them)."""
    with open(os.path.join(ROOT, 'factory.toml'), 'rb') as handle:
        return profile.validate(tomllib.load(handle), profile.SCHEMA)


class EvidenceRootTest(unittest.TestCase):
    def test_the_publisher_s_secret_home_is_never_under_the_evidence_root(self):
        root = os.path.realpath(os.path.expanduser(own_values()['evidence']['root']))
        home = os.path.realpath(publisher_install.HOME)
        self.assertNotEqual(os.path.commonpath([root, home]), root, (root, home))


if __name__ == '__main__':
    unittest.main()
