"""Specs for record_reads over a project's [evidence] table: the pack digest is returned only for a pack that is
exactly what its seal names, every required read is observed from the bytes read now, and no path, file name or
label is the tool's own.

The table is a temporary copy of the blank profile whose evidence root, manifest, seal, exempt suffixes, required
reads, repair hint and read label are names this module chose, so a value that was still hard-coded fails here.
"""
import hashlib
import os
import unittest
from unittest import mock

import record_reads
from test_profile_home import Project, set_key, sha256_of

READS = ['/blank/Dev/00-AGENT-READ-FIRST.md', '/blank/Dev/AGENTS.md', '/blank/Metadata/SEAL.json']


def profile_text(text):
    text = set_key(text, 'evidence', 'pack_manifest', 'SEAL.txt')
    text = set_key(text, 'evidence', 'active', 'Metadata/SEAL.json')
    text = set_key(text, 'evidence', 'pack_exempt', ['.paper', '.draft'])
    text = set_key(text, 'evidence', 'repair_hint', 'repair the pack through the ledger, then reseal')
    text = set_key(text, 'evidence', 'required_reads', READS)
    return set_key(text, 'evidence', 'read_source', 'fixture-store')


class ReadsTest(unittest.TestCase):
    def setUp(self):
        self.project = Project(profile_text)
        self.addCleanup(self.project.remove)
        self.evidence = self.project.values['evidence']
        self.manifest = self.project.seal_pack('00-AGENT-READ-FIRST.md', 'AGENTS.md', 'governance/RULES.md',
                                               'Plan.paper')
        self.dev = self.project.evidence_path(self.evidence['pack'])

    def write(self, relative, text):
        with open(os.path.join(self.dev, relative), 'w', encoding='utf-8') as handle:
            handle.write(text)

    def check(self):
        return record_reads.check_pack(self.evidence)

    def refuse(self):
        with self.assertRaises(SystemExit) as raised:
            self.check()
        return str(raised.exception)

    def test_sealed_pack_returns_the_digest_the_seal_names(self):
        self.assertEqual(self.check(), hashlib.sha256(self.manifest.encode('utf-8')).hexdigest())

    def test_edited_file_is_refused_and_named_with_the_profiles_repair_hint(self):
        self.write('AGENTS.md', 'tampered')
        message = self.refuse()
        self.assertIn('DOCS PACK NOT SEALED', message)
        self.assertIn('edited (hash differs from manifest): AGENTS.md', message)
        self.assertEqual(message.splitlines()[-1], 'repair the pack through the ledger, then reseal')

    def test_stray_file_is_refused_and_named(self):
        self.write('governance/stray.md', 'new')
        self.assertIn('added (not in manifest): governance/stray.md', self.refuse())

    def test_removed_file_is_refused_and_named(self):
        os.remove(os.path.join(self.dev, 'governance/RULES.md'))
        self.assertIn('removed (listed in manifest): governance/RULES.md', self.refuse())

    def test_a_seal_naming_another_digest_is_refused_by_the_profiles_file_names(self):
        self.project.activate('0' * 64)
        self.assertIn('SEAL.txt digest %s differs from Metadata/SEAL.json %s' % (
            hashlib.sha256(self.manifest.encode('utf-8')).hexdigest(), '0' * 64), self.refuse())

    def test_a_malformed_manifest_row_is_refused(self):
        with open(os.path.join(self.dev, 'SEAL.txt'), 'a', encoding='utf-8') as handle:
            handle.write('not a row\n')
        with open(os.path.join(self.dev, 'SEAL.txt'), 'rb') as handle:
            self.project.activate(sha256_of(handle.read()))
        self.assertIn('malformed or duplicate manifest row: not a row', self.refuse())

    def test_files_of_an_exempt_suffix_need_no_row_and_are_never_hashed(self):
        self.assertEqual(len(self.check()), 64)  # Plan.paper is in the pack with no row
        self.write('Another.draft', 'added later')
        self.write('Plan.paper', 'edited')
        self.assertEqual(len(self.check()), 64)

    def test_the_pack_is_read_under_the_profiles_root_and_tree(self):
        elsewhere = dict(self.evidence, root=self.project.tmp + '/elsewhere')
        with self.assertRaises(FileNotFoundError):
            record_reads.check_pack(elsewhere)  # a missing seal aborts: no placeholder digest
        with self.assertRaises(FileNotFoundError):
            record_reads.pack_digest(dict(self.evidence, tree='other'))

    def test_pack_digest_is_the_sealed_packs_and_nothing_else(self):
        self.assertEqual(record_reads.pack_digest(self.evidence), self.check())
        self.write('AGENTS.md', 'tampered')
        with self.assertRaises(SystemExit):
            record_reads.pack_digest(self.evidence)

    def test_every_required_read_is_observed_with_the_sha256_of_its_bytes_and_the_profiles_label(self):
        reads = record_reads.required_reads(self.evidence)
        self.assertEqual([read['path'] for read in reads], READS)
        for read in reads:
            with open(self.project.read_path(read['path']), 'rb') as handle:
                self.assertEqual(read['sha256'], hashlib.sha256(handle.read()).hexdigest())
            self.assertEqual(read['file_id'], 'fixture-store')
            self.assertEqual(sorted(read), ['file_id', 'path', 'sha256'])

    def test_a_missing_required_read_aborts_instead_of_writing_a_placeholder(self):
        os.remove(self.project.read_path(READS[1]))
        with self.assertRaises(FileNotFoundError):
            record_reads.required_reads(self.evidence)

    def test_a_profile_with_no_required_reads_observes_none(self):
        self.assertEqual(record_reads.required_reads(dict(self.evidence, required_reads=())), [])


class AttributionTest(unittest.TestCase):
    """Attribution is unchanged: observable identity only, never an asserted role."""

    def test_without_a_session_nothing_is_claimed(self):
        with mock.patch.dict(os.environ):
            for name in ('PI_SESSION_FILE', 'PI_SESSION_ID'):
                os.environ.pop(name, None)
            record = record_reads.attribution('worktree')
        self.assertEqual(record, {'agent': 'Pi session (role unverified)', 'provider': 'unverified',
                                  'model': 'unverified', 'harness': 'unverified', 'source': 'worktree'})

    def test_a_set_pi_session_names_the_harness_and_the_session_only(self):
        with mock.patch.dict(os.environ, {'PI_SESSION_FILE': '/x.jsonl', 'PI_SESSION_ID': '01a2'}):
            record = record_reads.attribution('worktree')
        self.assertEqual(record['harness'], 'pi (PI_SESSION_FILE set)')
        self.assertEqual(record['session_id'], '01a2')
        self.assertEqual((record['agent'], record['model']), ('Pi session (role unverified)', 'unverified'))


if __name__ == '__main__':
    unittest.main()
