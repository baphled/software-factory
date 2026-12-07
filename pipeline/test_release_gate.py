"""release_gate.py on a throwaway repository: a set is due only when every packet is delivered on the integration
branch and at least one delivered commit is not on the release branch. Nothing here reaches GitHub or Dropbox."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import release_gate


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


class ReleaseGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="release-gate-test.", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
        git(self.repo, "branch", "next")
        git(self.repo, "switch", "-q", "next")
        self.a = self.commit("a")
        self.b = self.commit("b")
        self.attempts = os.path.join(self.tmp, "attempts")

    def commit(self, msg):
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def deliver(self, name, packet, commit):
        os.makedirs(os.path.join(self.attempts, name))
        with open(os.path.join(self.attempts, name, "delivery.json"), "w") as handle:
            json.dump({"record_type": "flowstate-packet-delivery-v1", "packet_id": packet, "commit": commit}, handle)

    def due(self):
        sets = [{"id": "s", "packets": ["P/A", "P/B"]}]
        return release_gate.due(sets, release_gate.deliveries(self.attempts), self.repo, "next", "main")

    def test_a_complete_unreleased_set_is_due(self):
        self.deliver("a", "P/A", self.a)
        self.deliver("b", "P/B", self.b)
        self.assertEqual([e["set"] for e in self.due()], ["s"])

    def test_a_set_with_an_undelivered_packet_is_not_due(self):
        self.deliver("a", "P/A", self.a)
        self.assertEqual(self.due(), [])

    def test_a_released_set_is_not_due(self):
        self.deliver("a", "P/A", self.a)
        self.deliver("b", "P/B", self.b)
        git(self.repo, "branch", "-f", "main", "next")
        self.assertEqual(self.due(), [])

    def test_a_delivery_note_without_a_commit_does_not_count(self):
        self.deliver("a", "P/A", self.a)
        self.deliver("b", "P/B", "")
        self.assertEqual(self.due(), [])


if __name__ == "__main__":
    unittest.main()
