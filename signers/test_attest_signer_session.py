"""AS10: `attest.py review` and `execution` are run in a third session, a signer turn (`PI_SESSION_ID`).

The running session must be a persisted Pi session launched as one of the profile's `review.signers` agents, whose
transcript holds the head sha and the pull request number, and which is neither the reviewer's nor the implementer's.
Every refusal names its reason and writes nothing, before a signing key is read. The records' bytes do not move
(`test_record_pins.py`); the signer's id is never written into one.
"""
import json
import os
import unittest
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402
import test_record_pins as pins  # noqa: E402

import attest  # noqa: E402


class SignerSessionTest(pins.PinFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.as_review_signer()
        self.review_out = os.path.join(self.attempt, "signed-review.json")
        self.execution_out = os.path.join(self.attempt, "execution.json")

    def refuses(self, run, *fragments):
        """Run a signing, expect a refusal naming every fragment, and prove nothing was written."""
        with self.assertRaises(SystemExit) as raised:
            run()
        for fragment in fragments:
            self.assertIn(fragment, str(raised.exception))
        for path in (self.review_out, self.execution_out):
            self.assertFalse(os.path.exists(path), "a refusal writes nothing")

    def signer_as(self, sid, agent="factory-signer", texts=None):
        texts = [self.signer_text()] if texts is None else texts
        spec.write_session(self.sessions, sid, agent, texts)
        os.environ["PI_SESSION_ID"] = sid

    def signer_text(self):
        return "sign head {0} of PR {1}".format(pins.HEAD_SHA, pins.PR_NUMBER)

    def cases(self):
        """(label, a way to break the signer session, a fragment of the refusal)."""
        return [
            ("unset", lambda: os.environ.pop("PI_SESSION_ID"), "PI_SESSION_ID"),
            ("empty", lambda: os.environ.update(PI_SESSION_ID=""), "PI_SESSION_ID"),
            ("the implementer", lambda: os.environ.update(PI_SESSION_ID=pins.IMPLEMENTER), "also"),
            ("the reviewer", lambda: os.environ.update(PI_SESSION_ID=pins.VERIFIER), "also"),
            ("another agent", lambda: self.signer_as(pins.REVIEW_SIGNER, "QA-Engineer"), "was launched as"),
            ("no head sha", lambda: self.signer_as(pins.REVIEW_SIGNER, texts=["sign PR %s" % pins.PR_NUMBER]),
             pins.HEAD_SHA),
            ("no pull request", lambda: self.signer_as(pins.REVIEW_SIGNER, texts=["sign head " + pins.HEAD_SHA]),
             str(pins.PR_NUMBER)),
        ]

    def test_a_signer_session_signs_a_review_and_its_execution_with_the_pinned_bytes(self):
        self.assertEqual(self.review(self.review_out), 0)
        pins.assertPinned(self, "review record", "REVIEW_PIN", spec.read_bytes(self.review_out), pins.REVIEW_PIN,
                          self.review_public)
        self.assertEqual(self.execution(pins.REVIEW_PIN.record, self.execution_out), 0)
        pins.assertPinned(self, "execution record", "EXECUTION_PIN", spec.read_bytes(self.execution_out),
                          pins.EXECUTION_PIN, self.execution_public)

    def test_the_signer_session_is_written_into_no_record(self):
        self.review(self.review_out)
        self.assertNotIn(pins.REVIEW_SIGNER, spec.read_bytes(self.review_out).decode("utf-8"))

    def test_a_review_is_refused_unless_a_signer_session_runs_it(self):
        for label, break_it, fragment in self.cases():
            with self.subTest(label):
                self.code_review_sessions()
                break_it()
                self.refuses(lambda: self.review(self.review_out), fragment)

    def test_an_execution_is_refused_unless_a_signer_session_runs_it(self):
        for label, break_it, fragment in self.cases():
            with self.subTest(label):
                self.code_review_sessions()
                break_it()
                self.refuses(lambda: self.execution(pins.REVIEW_PIN.record, self.execution_out), fragment)

    def test_a_refusal_comes_before_the_key_is_read(self):
        os.environ.pop("PI_SESSION_ID")
        with mock.patch.object(attest, "ed25519_sign", side_effect=AssertionError("the key was read")):
            self.refuses(lambda: self.review(self.review_out), "PI_SESSION_ID")
            self.refuses(lambda: self.execution(pins.REVIEW_PIN.record, self.execution_out), "PI_SESSION_ID")

    def test_the_agents_are_the_profiles_review_signers(self):
        self.assertEqual(attest.SIGNER_AGENTS, frozenset(spec.IMPORT_VALUES["review"]["signers"]))


if __name__ == "__main__":
    unittest.main()
