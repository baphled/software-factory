"""Synthetic key fixtures and negative controls for public-key review checks; the domain is the profile's."""
import hashlib
import importlib.util
import unittest

from runner.admission.metadata import AdmissionError
from runner.admission.review.signature import canonical_payload, verify_signature

DOMAIN = "EXAMPLE-REVIEW-V1"
HAVE_CRYPTO = importlib.util.find_spec("cryptography") is not None
NEEDS = unittest.skipUnless(HAVE_CRYPTO, "the cryptography package is not installed (the publisher's venv has it)")


class Canonical(unittest.TestCase):
    def test_canonical_encoding_has_language_independent_unicode_vector(self):
        expected = b'EXAMPLE-REVIEW-V1\x00o2:s1:aa3:b1ni-2;s2:\xc3\xa9s3:\xe2\x98\x95'
        self.assertEqual(canonical_payload({"é": "☕", "a": [True, None, -2]}, DOMAIN), expected)

    def test_key_order_does_not_change_signing_bytes(self):
        self.assertEqual(canonical_payload({"é": 1, "z": 2}, DOMAIN), canonical_payload({"z": 2, "é": 1}, DOMAIN))

    def test_the_domain_is_part_of_the_bytes(self):
        self.assertNotEqual(canonical_payload({"a": 1}, DOMAIN), canonical_payload({"a": 1}, "OTHER-REVIEW-V1"))

    def test_an_empty_domain_signs_and_verifies_nothing(self):
        for domain in ("", None):
            with self.subTest(domain=domain):
                with self.assertRaisesRegex(AdmissionError, "signature_domain"):
                    canonical_payload({"a": 1}, domain)

    def test_non_json_or_ambiguous_values_are_rejected(self):
        for value in (1.0, float("nan"), b"bytes", {1: "key"}, "\ud800"):
            with self.subTest(value=repr(value)):
                with self.assertRaises(AdmissionError):
                    canonical_payload({"value": value}, DOMAIN)


@NEEDS
class ReviewSignature(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.serialization = serialization
        self.Ed25519PrivateKey = Ed25519PrivateKey
        self.private = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
        self.public = self.raw(self.private)
        self.review = {"repository": "owner/repo", "summary": "café ☕", "pr_number": 7, "findings": [],
                       "verdict": "PASS"}

    def raw(self, private):
        return private.public_key().public_bytes(self.serialization.Encoding.Raw,
                                                 self.serialization.PublicFormat.Raw).hex()

    def sign(self, review, domain=DOMAIN, private=None, public=None):
        private, public = private or self.private, public or self.public
        review["attestation"] = {"algorithm": "Ed25519", "key_id": hashlib.sha256(bytes.fromhex(public)).hexdigest(),
                                 "signature": private.sign(canonical_payload(review, domain)).hex()}
        return review

    def test_public_key_accepts_separately_signed_unicode_payload(self):
        self.assertIsNone(verify_signature(self.sign(self.review), self.public, DOMAIN))

    def test_signature_under_another_domain_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "authentication failed"):
            verify_signature(self.sign(self.review, "OTHER-REVIEW-V1"), self.public, DOMAIN)

    def test_payload_tamper_fails(self):
        review = self.sign(self.review)
        review["summary"] = "forged"
        with self.assertRaisesRegex(AdmissionError, "signature"):
            verify_signature(review, self.public, DOMAIN)

    def test_wrong_public_key_fails(self):
        review = self.sign(self.review)
        wrong = self.raw(self.Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33))))
        with self.assertRaises(AdmissionError):
            verify_signature(review, wrong, DOMAIN)

    def test_signature_by_a_key_the_envelope_names_but_the_verifier_does_not_hold_fails(self):
        other = self.Ed25519PrivateKey.from_private_bytes(bytes(range(2, 34)))
        review = self.sign(self.review, private=other, public=self.raw(other))
        with self.assertRaisesRegex(AdmissionError, "issuer"):
            verify_signature(review, self.public, DOMAIN)

    def test_missing_malformed_or_non_ascii_signatures_fail(self):
        review = self.sign(self.review)
        for signature in (None, "é" * 128, "g" * 128, "0" * 126, 4):
            with self.subTest(signature=signature):
                review["attestation"]["signature"] = signature
                with self.assertRaises(AdmissionError):
                    verify_signature(review, self.public, DOMAIN)
        review.pop("attestation")
        with self.assertRaises(AdmissionError):
            verify_signature(review, self.public, DOMAIN)

    def test_missing_private_or_malformed_key_is_rejected(self):
        pem = self.private.private_bytes(self.serialization.Encoding.PEM, self.serialization.PrivateFormat.PKCS8,
                                         self.serialization.NoEncryption()).decode()
        for key in (None, "", "01", pem):
            with self.subTest(key=key):
                with self.assertRaises(AdmissionError):
                    verify_signature(self.sign(self.review), key, DOMAIN)

    def test_wrong_algorithm_key_id_or_envelope_fails(self):
        for name, value in (("algorithm", "HMAC"), ("key_id", "0" * 64), ("extra", "ignored")):
            review = self.sign(dict(self.review))
            review["attestation"][name] = value
            with self.assertRaises(AdmissionError):
                verify_signature(review, self.public, DOMAIN)

    def test_an_empty_domain_refuses_a_valid_signature(self):
        with self.assertRaisesRegex(AdmissionError, "signature_domain"):
            verify_signature(self.sign(self.review), self.public, "")
