"""Negative tests for the parent-bound commit metadata record, on example data and the example profile's grammar."""
import os
import re
import sys
import unittest

from runner.admission.metadata import AdmissionError, Grammar, metadata_reference, validate_record

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REF = "local:/example/Metadata/attempts/example-01/commit.json"
PARENT = "1" * 40
READS = ("/example/Dev/00-START-HERE.md", "/example/Metadata/ACTIVE.json")
GRAMMAR = Grammar(re.compile(r"local:/example/Metadata/attempts/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.json"),
                  "Project-Metadata", "example-project-metadata-v1", frozenset(READS))


def record():
    return {"record_type": GRAMMAR.record_type, "metadata_ref": REF, "base_sha": PARENT,
            "docs_pack_manifest_sha256": "c" * 64,
            "attribution": {key: "unverified" for key in ("agent", "provider", "model", "harness", "source")},
            "local_candidate": {"paths": {"demo": {"sha256": "e" * 64, "bytes": 4}}},
            "dropbox_reads": [{"path": path, "sha256": "0" * 64, "file_id": "id"} for path in READS]}


class MetadataContract(unittest.TestCase):
    def test_trailer_duplicates_fail(self):
        with self.assertRaisesRegex(AdmissionError, "one valid Project-Metadata"):
            metadata_reference("Project-Metadata: " + REF + "\nProject-Metadata: " + REF, GRAMMAR)

    def test_reference_outside_the_profile_pattern_fails(self):
        with self.assertRaises(AdmissionError):
            metadata_reference("Project-Metadata: local:/other/Metadata/attempts/a/b.json", GRAMMAR)

    def test_the_trailer_is_the_profiles(self):
        self.assertEqual(metadata_reference("subject\n\nProject-Metadata: " + REF, GRAMMAR), REF)
        with self.assertRaises(AdmissionError):
            metadata_reference("Other-Trailer: " + REF, GRAMMAR)

    def test_wrong_parent_fails(self):
        with self.assertRaises(AdmissionError):
            validate_record(record(), REF, "2" * 40, GRAMMAR)

    def test_another_projects_record_type_fails(self):
        other = record()
        other["record_type"] = "other-project-metadata-v1"
        with self.assertRaisesRegex(AdmissionError, "unsupported"):
            validate_record(other, REF, PARENT, GRAMMAR)

    def test_a_missing_required_read_fails(self):
        short = record()
        short["dropbox_reads"].pop()
        with self.assertRaisesRegex(AdmissionError, "required"):
            validate_record(short, REF, PARENT, GRAMMAR)

    def test_a_stale_but_well_formed_record_is_accepted(self):
        self.assertEqual(validate_record(record(), REF, PARENT, GRAMMAR), {"demo": {"sha256": "e" * 64, "bytes": 4}})


class FromProfile(unittest.TestCase):
    def values(self, trailer=None):
        sys.path.insert(0, os.path.join(ROOT, "pipeline"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "pipeline"))
        import profile
        with open(os.path.join(ROOT, "pipeline", "testdata", "example-profile.toml"), "rb") as handle:
            checked = profile.validate_profile(profile.parse(handle.read(), "example", "test"), "example", "test")
        values = profile.thaw(checked)
        if trailer is not None:
            values["records"]["metadata_trailer"] = trailer
        return values

    def test_the_example_profile_builds_the_grammar(self):
        grammar = Grammar.from_values(self.values())
        self.assertEqual((grammar.trailer, grammar.record_type, "/example/Metadata/ACTIVE.json" in grammar.required_reads),
                         ("Project-Metadata", "example-project-metadata-v1", True))

    def test_a_profile_without_a_trailer_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "metadata_trailer"):
            Grammar.from_values(self.values(""))
