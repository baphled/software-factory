"""Specs for record_reads.check_pack: the pack digest is returned only for a pack that matches its seal."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import record_reads


class CheckPackTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.dev = self.root + '/FlowState/Dev'
        os.makedirs(self.dev + '/governance')
        os.makedirs(self.root + '/FlowState/Metadata')
        self.write('AGENTS.md', 'agents')
        self.write('governance/RULES.md', 'rules')
        self.write('Plan.paper', 'cloud doc')
        self.seal()

    def write(self, relative, text):
        with open(self.dev + '/' + relative, 'w') as handle:
            handle.write(text)

    def seal(self):
        rows = ['# manifest', '']
        for here, _dirs, names in sorted(os.walk(self.dev)):
            for name in sorted(names):
                relative = os.path.relpath(os.path.join(here, name), self.dev)
                if relative != 'SHA256SUMS.txt' and not name.endswith('.paper'):
                    with open(self.dev + '/' + relative, 'rb') as handle:
                        rows.append('%s  %s' % (hashlib.sha256(handle.read()).hexdigest(), relative))
        text = '\n'.join(rows) + '\n'
        self.write('SHA256SUMS.txt', text)
        self.activate(hashlib.sha256(text.encode()).hexdigest())

    def activate(self, digest):
        with open(self.root + '/FlowState/Metadata/ACTIVE.json', 'w') as handle:
            json.dump({'docs_pack_manifest_sha256': digest}, handle)

    def check(self):
        return record_reads.check_pack(self.root)

    def test_sealed_pack_returns_the_declared_digest(self):
        with open(self.dev + '/SHA256SUMS.txt', 'rb') as handle:
            expected = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(self.check(), expected)

    def test_edited_file_is_refused_and_named(self):
        self.write('AGENTS.md', 'tampered')
        with self.assertRaises(SystemExit) as caught:
            self.check()
        self.assertIn('edited (hash differs from manifest): AGENTS.md', str(caught.exception))
        self.assertIn('CHANGE-LEDGER.md', str(caught.exception))

    def test_stray_file_is_refused_and_named(self):
        self.write('governance/stray.md', 'new')
        with self.assertRaises(SystemExit) as caught:
            self.check()
        self.assertIn('added (not in manifest): governance/stray.md', str(caught.exception))

    def test_removed_file_is_refused_and_named(self):
        os.remove(self.dev + '/governance/RULES.md')
        with self.assertRaises(SystemExit) as caught:
            self.check()
        self.assertIn('removed (listed in manifest): governance/RULES.md', str(caught.exception))

    def test_active_digest_differing_from_manifest_is_refused(self):
        self.activate('0' * 64)
        with self.assertRaises(SystemExit) as caught:
            self.check()
        self.assertIn('differs from ACTIVE.json', str(caught.exception))

    def test_paper_files_are_ignored(self):
        self.write('Another.paper', 'added later')
        self.write('Plan.paper', 'edited')
        self.assertEqual(len(self.check()), 64)

    def test_pack_digest_uses_the_module_root(self):
        original = record_reads.DROPBOX
        record_reads.DROPBOX = self.root
        self.addCleanup(setattr, record_reads, 'DROPBOX', original)
        self.write('AGENTS.md', 'tampered')
        with self.assertRaises(SystemExit):
            record_reads.pack_digest()


if __name__ == '__main__':
    unittest.main()
