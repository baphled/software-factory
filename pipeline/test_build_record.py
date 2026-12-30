"""build_record.py on a temporary project: the admission record carries the profile's record type, reference prefix
and file names, the digest of the sealed pack, the required reads observed now and the candidate's paths; a
project without a profile, or whose pack is not sealed, gets no record."""
import contextlib
import hashlib
import io
import json
import os
import unittest

import build_record
import record_reads
from test_profile_home import HelperTestCase, Project, set_key, sha256_of

SLUG = '2026-12-08-fixture'
READS = ['/blank/Dev/00-AGENT-READ-FIRST.md', '/blank/Metadata/ACTIVE.json']


def candidate(project):
    """The committed candidate: one edited file, one new one, one deleted one."""
    project.put('README.md', '# A temporary project\n\nAn edit to ship.\n')
    project.put('NEW.md', '# New\n')
    os.remove(os.path.join(project.worktree, 'docs', 'RULES.md'))
    return project.commit('feat: the candidate')


class BuildRecordTest(HelperTestCase):
    def setUp(self):
        super().setUp()
        self.project = Project(lambda text: set_key(text, 'evidence', 'required_reads', READS))
        self.addCleanup(self.project.remove)
        self.project.seal_pack('00-AGENT-READ-FIRST.md', 'AGENTS.md')
        self.base = self.project.head
        self.head = candidate(self.project)
        self.values = self.project.values
        self.attempt = self.project.evidence_path('%s/%s' % (self.values['evidence']['attempts'], SLUG))
        os.makedirs(self.attempt)
        self.ref = '%s/%s/%s/%s' % (self.values['evidence']['ref_prefix'], self.values['evidence']['attempts'], SLUG,
                                    self.values['records']['admission_file'])
        self.map = os.path.join(self.project.tmp, 'records.json')

    def build(self, *extra):
        argv = [self.project.worktree, self.head, self.base, self.ref, self.attempt, 'worktree', self.map]
        return build_record.main(argv + list(extra))

    def read(self, name):
        with open(os.path.join(self.attempt, name), encoding='utf-8') as handle:
            return handle.read()

    def test_the_record_carries_the_profiles_identity_and_the_evidence_read_now(self):
        self.assertEqual(self.build(), 0)
        raw = self.read('admission.json')
        record = json.loads(raw)
        self.assertEqual(raw, json.dumps(record, indent=2, sort_keys=True))
        self.assertEqual(record, {
            'record_type': 'blank-project-metadata-v1',
            'metadata_ref': self.ref,
            'base_sha': self.base,
            'docs_pack_manifest_sha256': record_reads.pack_digest(self.values['evidence']),
            'attribution': record_reads.attribution('worktree'),
            'dropbox_reads': record_reads.required_reads(self.values['evidence']),
            'local_candidate': {
                'patch_path': 'commit %s' % self.head[:8],
                'paths': {
                    'README.md': self.blob('# A temporary project\n\nAn edit to ship.\n'),
                    'NEW.md': self.blob('# New\n'),
                    'docs/RULES.md': {'deleted': True},
                },
            },
        })
        self.assertEqual([read['path'] for read in record['dropbox_reads']], READS)
        self.assertEqual(record['docs_pack_manifest_sha256'], self.seal())

    def blob(self, text):
        raw = text.encode('utf-8')
        return {'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}

    def seal(self):
        with open(self.project.evidence_path(self.values['evidence']['active']), encoding='utf-8') as handle:
            return json.load(handle)['docs_pack_manifest_sha256']

    def test_the_map_file_holds_the_record_under_its_reference(self):
        self.assertEqual(self.build(), 0)
        with open(self.map, encoding='utf-8') as handle:
            self.assertEqual(json.load(handle), {self.ref: json.loads(self.read('admission.json'))})

    def test_an_attempt_with_a_packet_record_is_bound_to_it_by_the_profiles_names(self):
        packet = json.dumps({'packet_id': 'P/fixture', 'title': 'Fixture'}).encode('utf-8')
        with open(os.path.join(self.attempt, self.values['records']['packet_file']), 'wb') as handle:
            handle.write(packet)
        self.assertEqual(self.build(), 0)
        record = json.loads(self.read('admission.json'))
        prefix = '%s/%s/%s' % (self.values['evidence']['ref_prefix'], self.values['evidence']['attempts'], SLUG)
        self.assertEqual(record['packet_id'], 'P/fixture')
        self.assertEqual(record['packet_ref'], prefix + '/packet.json')
        self.assertEqual(record['approval_ref'], prefix + '/' + self.values['records']['plan_approval_file'])
        self.assertEqual(record['packet_sha256'], sha256_of(packet))

    def test_an_attempt_folder_with_a_trailing_slash_gives_the_same_references(self):
        packet = json.dumps({'packet_id': 'P/fixture'}).encode('utf-8')
        with open(os.path.join(self.attempt, self.values['records']['packet_file']), 'wb') as handle:
            handle.write(packet)
        argv = [self.project.worktree, self.head, self.base, self.ref, self.attempt + '/', 'worktree', self.map]
        self.assertEqual(build_record.main(argv), 0)
        record = json.loads(self.read('admission.json'))
        self.assertEqual(record['packet_ref'], '%s/%s/%s/packet.json' % (
            self.values['evidence']['ref_prefix'], self.values['evidence']['attempts'], SLUG))

    def test_another_profiles_names_give_another_record(self):
        def change(text):
            text = set_key(text, 'records', 'project_metadata_type', 'other-project-metadata-v9')
            text = set_key(text, 'records', 'packet_file', 'work-packet.json')
            text = set_key(text, 'records', 'plan_approval_file', 'approval.json')
            text = set_key(text, 'records', 'admission_file', 'meta.json')
            return set_key(text, 'evidence', 'ref_prefix', 'tree:/other')
        project = Project(change)
        self.addCleanup(project.remove)
        project.seal_pack('RULES.md')
        base, head = project.head, candidate(project)
        attempt = project.evidence_path('Metadata/attempts/%s' % SLUG)
        os.makedirs(attempt)
        with open(os.path.join(attempt, 'work-packet.json'), 'w', encoding='utf-8') as handle:
            json.dump({'packet_id': 'X/1'}, handle)
        map_out = os.path.join(project.tmp, 'map.json')
        argv = [project.worktree, head, base, 'tree:/other/Metadata/attempts/%s/meta.json' % SLUG, attempt, 'w',
                map_out]
        self.assertEqual(build_record.main(argv), 0)
        with open(os.path.join(attempt, 'meta.json'), encoding='utf-8') as handle:
            record = json.load(handle)
        self.assertEqual(record['record_type'], 'other-project-metadata-v9')
        self.assertEqual(record['metadata_ref'], 'tree:/other/Metadata/attempts/%s/meta.json' % SLUG)
        self.assertEqual(record['packet_ref'], 'tree:/other/Metadata/attempts/%s/work-packet.json' % SLUG)
        self.assertEqual(record['approval_ref'], 'tree:/other/Metadata/attempts/%s/approval.json' % SLUG)
        with open(map_out, encoding='utf-8') as handle:
            self.assertEqual(json.load(handle), {record['metadata_ref']: record})

    def test_a_project_without_a_profile_writes_nothing_and_exits_four_naming_the_fix(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        map_out = os.path.join(project.tmp, 'map.json')
        argv = [project.worktree, project.head, project.head, 'local:/x/admission.json', project.tmp, 'w', map_out]
        with contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(build_record.main(argv), 4)
        self.assertIn('has no factory.toml at %s' % project.head, stderr.getvalue())
        self.assertIn('add one through the project\'s own review', stderr.getvalue())
        self.assertEqual(os.path.exists(map_out), False)

    def test_the_wrong_number_of_arguments_is_a_usage_error(self):
        for argv in ([], ['--pending', self.project.worktree], [self.project.worktree, self.head, self.base, self.ref,
                                                                  self.attempt, 'w']):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(build_record.main(argv), 2)
            self.assertIn('usage: build_record.py', stderr.getvalue())
        self.assertEqual(os.listdir(self.attempt), [])

    def test_the_pending_record_is_written_before_the_commit_with_no_paths_and_no_binding(self):
        """What the commit step finds in the attempt before there is a candidate: the same identity, evidence and
        attribution, no paths, no packet binding; no map file."""
        with open(os.path.join(self.attempt, self.values['records']['packet_file']), 'w', encoding='utf-8') as handle:
            json.dump({'packet_id': 'P/fixture'}, handle)
        code = build_record.main(['--pending', self.project.worktree, self.base, self.ref, self.attempt, 'worktree'])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.read('admission.json')), {
            'record_type': 'blank-project-metadata-v1',
            'metadata_ref': self.ref,
            'base_sha': self.base,
            'docs_pack_manifest_sha256': self.seal(),
            'attribution': record_reads.attribution('worktree'),
            'dropbox_reads': record_reads.required_reads(self.values['evidence']),
            'local_candidate': {'patch_path': 'pending', 'paths': {}},
        })
        self.assertEqual(sorted(os.listdir(self.attempt)), ['admission.json', 'packet.json'])

    def test_a_pack_that_is_not_sealed_stops_the_record_before_anything_is_written(self):
        with open(self.project.evidence_path('Dev/AGENTS.md'), 'w', encoding='utf-8') as handle:
            handle.write('tampered')
        with self.assertRaises(SystemExit):
            self.build()
        self.assertEqual(os.path.exists(os.path.join(self.attempt, 'admission.json')), False)
        self.assertEqual(os.path.exists(self.map), False)

    def seed_note(self, text):
        """A delivery note and an admission record holding MERGED, as a merged delivery leaves them."""
        note = os.path.join(self.attempt, self.values['records']['delivery_file'])
        with open(note, 'w', encoding='utf-8') as handle:
            handle.write(text)
        with open(os.path.join(self.attempt, 'admission.json'), 'w', encoding='utf-8') as handle:
            handle.write('MERGED\nand a new line\n')
        return note

    def run_main(self, call):
        with contextlib.redirect_stdout(io.StringIO()) as stdout, contextlib.redirect_stderr(io.StringIO()) as stderr:
            code = call()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_the_pending_form_keeps_a_merged_delivery_s_record(self):
        note = self.seed_note(json.dumps({'commit': 'a' * 40}))
        code, out, err = self.run_main(lambda: build_record.main(
            ['--pending', self.project.worktree, self.base, self.ref, self.attempt, 'worktree']))
        self.assertEqual(code, 3)
        self.assertEqual(out, '')
        self.assertEqual(err, 'build_record: %s names the merge commit %s: a merged delivery\'s admission record is '
                              'never rewritten; nothing written\n' % (note, 'a' * 40))
        self.assertEqual(self.read('admission.json'), 'MERGED\nand a new line\n')
        self.assertEqual(sorted(os.listdir(self.attempt)), ['admission.json', 'delivery.json'])

    def test_the_committed_form_keeps_it_and_writes_no_map(self):
        note = self.seed_note(json.dumps({'commit': 'b' * 40}))
        code, out, err = self.run_main(self.build)
        self.assertEqual(code, 3)
        self.assertEqual(out, '')
        self.assertIn('build_record: %s names the merge commit %s: ' % (note, 'b' * 40), err)
        self.assertEqual(self.read('admission.json'), 'MERGED\nand a new line\n')
        self.assertEqual(sorted(os.listdir(self.attempt)), ['admission.json', 'delivery.json'])
        self.assertEqual(os.path.exists(self.map), False)

    def test_an_unreadable_note_refuses_and_an_empty_one_writes_as_before(self):
        note = self.seed_note('not json')
        cannot = 'build_record: %s cannot be read as a delivery note: a merged delivery\'s admission record is never ' \
                 'rewritten; nothing written\n' % note
        for name, make in (('not json', lambda: None),
                           ('a dangling link', lambda: (os.remove(note), os.symlink('nowhere', note))),
                           ('a FIFO', lambda: (os.remove(note), os.mkfifo(note))),
                           ('an array', lambda: (os.remove(note), self.seed_note('[1]'))),
                           ('an object without a commit', lambda: (os.remove(note), self.seed_note('{}'))),
                           ('a null commit', lambda: (os.remove(note), self.seed_note('{"commit": null}'))),
                           ('an unreadable file', lambda: (os.remove(note), os.chmod(self.seed_note('{}'), 0))),
                           ('a number commit', lambda: (os.remove(note), self.seed_note('{"commit": 5}')))):
            with self.subTest(name):
                make()
                code, out, err = self.run_main(self.build)
                self.assertEqual((code, out, err), (3, '', cannot))
                self.assertEqual(self.read('admission.json'), 'MERGED\nand a new line\n')
                self.assertEqual(sorted(os.listdir(self.attempt)), ['admission.json', 'delivery.json'])
                self.assertEqual(os.path.exists(self.map), False)
        os.remove(note)
        self.seed_note('{"commit": ""}')
        self.assertEqual(self.run_main(self.build)[0], 0)
        self.assertEqual(json.loads(self.read('admission.json'))['local_candidate']['patch_path'],
                         'commit %s' % self.head[:8])


if __name__ == '__main__':
    unittest.main()
