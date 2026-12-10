"""`publisher_install.py --ack-policy` with 8a's scan: the stored hash is what the next scan compares the tip's policy with."""
import contextlib
import hashlib
import importlib.util
import io
import os
import unittest
from pathlib import Path

from runner.admission.publish import PublishedRecords
from runner.admission.scan import scan
from runner.admission.service.fakes import DIGEST, HEAD, POLICY, FakeDeps, project, scratch

SCRIPT = Path(__file__).resolve().parents[3].joinpath("pipeline", "publisher_install.py")


def installer():
    spec = importlib.util.spec_from_file_location("publisher_install_for_ack", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Acknowledge(unittest.TestCase):
    def test_the_stored_hash_makes_the_next_scan_decide(self):
        home = scratch(self)
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        deps = FakeDeps(policy=POLICY.replace(b"policy", b"changed"), admit=True)
        tip_hash = hashlib.sha256(deps.files["admission-policy.json"]).hexdigest()
        held, published = project(os.path.join(home, "projects", "example")), PublishedRecords()
        self.assertEqual(scan(held, published, deps).unacknowledged, {"pinned": DIGEST, "tip": tip_hash})
        installer().acknowledge(home, "example", tip_hash, out=io.StringIO())
        self.assertIsNone(scan(held, published, deps).unacknowledged)
        self.assertEqual(deps.decided, [HEAD])


if __name__ == "__main__":
    unittest.main()
