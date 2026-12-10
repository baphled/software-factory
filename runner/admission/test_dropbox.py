"""The local Dropbox reader on example data: read roots enforced, no symlink, no traversal, 1 MiB bound, live hashes."""
import hashlib
import os
import re
import tempfile
import unittest
from pathlib import Path

from runner.admission import dropbox as local_dropbox
from runner.admission.dropbox import LocalDropbox
from runner.admission.metadata import AdmissionError, AdmissionPending

REF = "local:/example/Metadata/attempts/example-01/commit.json"
PATTERN = re.compile(r"local:/example/.*\.json$")
ROOTS = ["/example/Dev", "/example/Knowledge/Plans", "/example/Metadata"]


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        os.chmod(self.root, 0o700)
        self.adapter = LocalDropbox(str(self.root), ROOTS, PATTERN)

    def put(self, relative, data=b"bytes"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path


class LocalDropboxAdapter(Fixture):
    def test_reads_a_record_within_the_private_root(self):
        self.put("example/Metadata/attempts/example-01/commit.json", b'{"ok":true}')
        self.assertEqual(self.adapter.record(REF), {"ok": True})

    def test_fails_closed_on_escape_missing_invalid_and_oversize(self):
        for reference in (REF, "local:/etc/passwd", "local:/example/../../etc/passwd", "not-a-reference"):
            with self.subTest(reference=reference), self.assertRaises(AdmissionError):
                self.adapter.record(reference)
        target = self.put("example/Metadata/attempts/example-01/commit.json", b'{"bad":')
        with self.assertRaises(AdmissionError):
            self.adapter.record(REF)
        target.write_text('"' + "x" * 131072 + '"')
        with self.assertRaises(AdmissionError):
            self.adapter.record(REF)

    def test_requires_a_private_root(self):
        os.chmod(self.root, 0o755)
        try:
            with self.assertRaisesRegex(AdmissionError, "owner-only"):
                LocalDropbox(str(self.root), ROOTS, PATTERN)
        finally:
            os.chmod(self.root, 0o700)

    def test_an_unreachable_root_is_pending_and_no_root_is_refused(self):
        with self.assertRaises(AdmissionPending):
            LocalDropbox(str(self.root / "absent"), ROOTS, PATTERN)
        with self.assertRaises(AdmissionError):
            LocalDropbox("", ROOTS, PATTERN)


class ReadRoots(Fixture):
    def test_reads_bytes_under_each_configured_root(self):
        for path in ("/example/Dev/governance/a.md", "/example/Knowledge/Plans/PLAN.md", "/example/Metadata/ACTIVE.json"):
            with self.subTest(path=path):
                self.put(path.lstrip("/"), path.encode())
                self.assertEqual(self.adapter.read_bytes(path), path.encode())

    def test_paths_outside_the_roots_or_with_traversal_or_absolute_forms_are_refused(self):
        self.put("example/Other/x.md")
        self.put("example/Dev/x.md")
        for path in ("/etc/passwd", "/example/Other/x.md", "/example/Dev", "/example/Dev/", "/example/Knowledge/x.md",
                     "/example/Dev/../Other/x.md", "/example/Dev//x.md", "/example/Dev/./x.md", "exampleDev/x.md",
                     "/example/Dev/x.md\0", "/example/Dev\\x.md", str(self.root / "example/Dev/x.md"), "//example/Dev/x.md"):
            with self.subTest(path=path), self.assertRaisesRegex(AdmissionError, "not a readable"):
                self.adapter.read_bytes(path)

    def test_a_root_the_profile_did_not_list_is_not_readable(self):
        self.put("example/Knowledge/Plans/PLAN.md")
        narrow = LocalDropbox(str(self.root), ["/example/Dev"], PATTERN)
        with self.assertRaisesRegex(AdmissionError, "not a readable"):
            narrow.read_bytes("/example/Knowledge/Plans/PLAN.md")

    def test_no_roots_refuses_construction_and_malformed_roots_are_refused(self):
        for roots in ([], None, ["example/Dev"], ["/example/../Dev"], ["/"], ["/example//Dev"], ["/example/./Dev"], [7]):
            with self.subTest(roots=roots), self.assertRaises(AdmissionError):
                LocalDropbox(str(self.root), roots, PATTERN)

    def test_a_record_is_read_only_under_a_root(self):
        self.put("example/Other/commit.json", b"{}")
        with self.assertRaisesRegex(AdmissionError, "not a readable"):
            self.adapter.record("local:/example/Other/commit.json")

    def test_a_symlinked_component_is_refused_even_for_a_record(self):
        outside = self.put("elsewhere/AGENTS.md", b"outside").parent
        (self.root / "example").mkdir()
        (self.root / "example/Dev").symlink_to(outside)
        self.put("example/Metadata/real.json", b"{}")
        (self.root / "example/Metadata/link.json").symlink_to(self.root / "example/Metadata/real.json")
        for path in ("/example/Dev/AGENTS.md", "/example/Metadata/link.json"):
            with self.subTest(path=path), self.assertRaisesRegex(AdmissionError, path):
                self.adapter.read_bytes(path)
        with self.assertRaises(AdmissionError):
            self.adapter.record("local:/example/Metadata/link.json")

    def test_the_file_bound_is_one_mebibyte(self):
        self.put("example/Dev/exact.md", b"x" * 1048576)
        self.put("example/Dev/over.md", b"x" * 1048577)
        self.assertEqual(len(self.adapter.read_bytes("/example/Dev/exact.md")), 1048576)
        with self.assertRaisesRegex(AdmissionError, "/example/Dev/over.md"):
            self.adapter.read_bytes("/example/Dev/over.md")

    def test_missing_and_non_regular_files_are_refused_naming_the_path(self):
        (self.root / "example/Dev/directory").mkdir(parents=True)
        os.mkfifo(self.root / "example/Dev/fifo")
        for path in ("/example/Dev/absent.md", "/example/Dev/directory", "/example/Dev/fifo"):
            with self.subTest(path=path), self.assertRaisesRegex(AdmissionError, path):
                self.adapter.read_bytes(path)

    def test_sha256_under_hashes_the_stored_bytes_and_enforces_the_roots(self):
        self.put("example/Dev/AGENTS.md", b"live")
        self.assertEqual(local_dropbox.sha256_under(str(self.root), "example/Dev/AGENTS.md", ROOTS),
                         hashlib.sha256(b"live").hexdigest())
        with self.assertRaises(AdmissionError):
            local_dropbox.sha256_under(str(self.root), "example/Dev/AGENTS.md", ["/example/Metadata"])


class TrustedClosure(unittest.TestCase):
    def test_the_byte_reader_imports_no_network_module(self):
        source = Path(local_dropbox.__file__).read_text(encoding="utf-8")
        imported = re.findall(r"^\s*(?:from|import)\s+(?:runner\.admission\.)?([A-Za-z_][A-Za-z0-9_]*)", source, flags=re.M)
        self.assertFalse({"github", "urllib", "decide"} & set(imported))


TREE = {"evidence": {"tree": "example", "active": "Metadata/ACTIVE.json",
                     "required_reads": ["/example/Dev/00-START-HERE.md", "/example/Dev/AGENTS.md",
                                        "/example/Dev/governance/CHANGE-LEDGER.md", "/example/Metadata/ACTIVE.json"]}}
GOVERNANCE, ACTIVE = local_dropbox.governance_reads(TREE)
LIVE = {path: format(index, "x") * 64 for index, path in enumerate(GOVERNANCE + [ACTIVE], 1)}
PACK = "c" * 64


def evidence(**changes):
    reads = [{"path": path, "sha256": digest, "file_id": "id"} for path, digest in LIVE.items()]
    return dict({"docs_pack_manifest_sha256": PACK, "dropbox_reads": reads}, **changes)


def live_sha256(path):
    if path not in LIVE:
        raise AdmissionError("Dropbox file missing or unreadable: " + path)
    return LIVE[path]


class ReadEvidence(unittest.TestCase):
    def verify(self, record):
        return local_dropbox.verify_read_evidence(record, live_sha256, PACK, GOVERNANCE, ACTIVE)

    def test_the_governance_reads_exclude_active(self):
        self.assertEqual((len(GOVERNANCE), ACTIVE), (3, "/example/Metadata/ACTIVE.json"))

    def test_a_record_with_the_live_hashes_is_accepted(self):
        self.assertIsNone(self.verify(evidence()))

    def test_one_stale_hash_is_refused_naming_the_path_and_the_remedy(self):
        record = evidence()
        record["dropbox_reads"][1]["sha256"] = "0" * 64
        with self.assertRaisesRegex(AdmissionError, GOVERNANCE[1]) as caught:
            self.verify(record)
        self.assertIn("rebuild the external record", str(caught.exception))
        self.assertIn("no re-review", str(caught.exception))

    def test_a_pack_digest_that_differs_from_active_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "docs_pack_manifest_sha256.*rebuild"):
            self.verify(evidence(docs_pack_manifest_sha256="d" * 64))

    def test_a_changed_active_hash_is_still_accepted(self):
        record = evidence()
        record["dropbox_reads"][3]["sha256"] = "0" * 64
        self.assertIsNone(self.verify(record))

    def test_a_namespaced_path_and_a_duplicate_stale_entry_are_compared(self):
        record = evidence()
        record["dropbox_reads"][0]["path"] = "ns:123/" + GOVERNANCE[0]
        self.assertIsNone(self.verify(record))
        record["dropbox_reads"].append({"path": GOVERNANCE[0], "sha256": "0" * 64, "file_id": "id"})
        with self.assertRaisesRegex(AdmissionError, GOVERNANCE[0]):
            self.verify(record)

    def test_a_missing_governance_read_and_an_unreadable_file_are_refused(self):
        with self.assertRaisesRegex(AdmissionError, GOVERNANCE[2]):
            self.verify(evidence(dropbox_reads=evidence()["dropbox_reads"][:2]))
        with self.assertRaisesRegex(AdmissionError, "unreadable"):
            local_dropbox.verify_read_evidence(evidence(), lambda path: live_sha256("/absent"), PACK, GOVERNANCE, ACTIVE)


if __name__ == "__main__":
    unittest.main()
