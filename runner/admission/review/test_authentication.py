"""Require separately signed observer evidence rather than raw project-record claims."""
import hashlib
import importlib.util
import unittest

from runner.admission.metadata import AdmissionError
from runner.admission.review.authentication import authenticate_review
from runner.admission.review.signature import canonical_payload
from runner.admission.review.test_agent import GRAMMAR, AuthenticatedReview

NEEDS = unittest.skipUnless(importlib.util.find_spec("cryptography") is not None,
                            "the cryptography package is not installed (the publisher's venv has it)")


@NEEDS
class ReviewAuthentication(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        fixture = AuthenticatedReview("authenticate")
        fixture.setUp()
        self.review, self.reference, self.candidate = fixture.review, fixture.reference, fixture.candidate
        self.review_key, self.execution = fixture.public, dict(fixture.execution)
        private = Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
        self.execution_key = private.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
        self.execution["attestation"] = {
            "algorithm": "Ed25519", "key_id": hashlib.sha256(bytes.fromhex(self.execution_key)).hexdigest(),
            "signature": private.sign(canonical_payload(self.execution, GRAMMAR.domain)).hex()}

    def authenticate(self, read, review_key=None, execution_key=None):
        return authenticate_review(self.review, self.reference, self.candidate,
                                   self.review_key if review_key is None else review_key,
                                   self.execution_key if execution_key is None else execution_key,
                                   read, 150, GRAMMAR)

    def test_review_and_separately_signed_execution_succeed(self):
        self.assertIsNone(self.authenticate(lambda reference: self.execution))

    def test_missing_or_identical_public_authorities_fail(self):
        for review_key, execution_key in (("", self.execution_key), (self.review_key, ""),
                                          (self.review_key, self.review_key)):
            with self.subTest(keys=(review_key, execution_key)), self.assertRaisesRegex(AdmissionError, "distinct"):
                self.authenticate(lambda reference: self.execution, review_key, execution_key)

    def test_unsigned_tampered_or_wrong_authority_execution_fails(self):
        unsigned = {k: v for k, v in self.execution.items() if k != "attestation"}
        tampered = dict(self.execution, state="queued")
        wrong = dict(self.execution, attestation=self.review["attestation"])
        for name, execution in (("unsigned", unsigned), ("tampered", tampered), ("wrong authority", wrong)):
            with self.subTest(mode=name), self.assertRaises(AdmissionError):
                self.authenticate(lambda reference: execution)

    def test_unavailable_execution_authority_fails(self):
        def unavailable(reference):
            raise AdmissionError("authority unavailable")
        with self.assertRaisesRegex(AdmissionError, "authority unavailable"):
            self.authenticate(unavailable)
