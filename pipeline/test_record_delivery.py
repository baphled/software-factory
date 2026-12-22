"""record_delivery.py on a temporary project: the delivery note carries the profile's delivery type and is read
and written under the profile's packet and delivery file names; an existing note naming another commit, or a
commit that is no full SHA, is refused and nothing is written."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import record_delivery
from test_profile_home import HelperTestCase, Project, set_key, sha256_of

COMMIT = 'ab' * 20
PACKET = json.dumps({'packet_id': 'P/fixture', 'title': 'Fixture'}, indent=2).encode('utf-8')


class DeliveryTest(HelperTestCase):
    def setUp(self):
        super().setUp()
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.records = self.project.values['records']
        self.attempt = self.project.evidence_path(self.project.values['evidence']['attempts'] + '/d1')
        os.makedirs(self.attempt)
        with open(os.path.join(self.attempt, self.records['packet_file']), 'wb') as handle:
            handle.write(PACKET)
        self.note = os.path.join(self.attempt, self.records['delivery_file'])

    def deliver(self, commit=COMMIT, attempt=None):
        """`record_delivery.py WORKTREE ATTEMPT COMMIT`: the exit code and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = record_delivery.main([self.project.worktree, attempt or self.attempt, commit])
        return code, out.getvalue(), err.getvalue()

    def test_the_note_carries_the_profiles_delivery_type_and_the_packet_s_id_and_digest(self):
        code, out, _ = self.deliver()
        self.assertEqual((code, out), (0, 'delivery P/fixture %s\n' % COMMIT))
        with open(self.note, 'rb') as handle:
            raw = handle.read()
        self.assertEqual(json.loads(raw), {'commit': COMMIT, 'packet_id': 'P/fixture',
                                           'packet_sha256': sha256_of(PACKET),
                                           'record_type': 'blank-packet-delivery-v1'})
        self.assertEqual(raw, json.dumps(json.loads(raw), indent=2, sort_keys=True).encode('utf-8'))

    def test_an_existing_note_naming_another_commit_is_refused_and_left_as_it_was(self):
        with open(self.note, 'w', encoding='utf-8') as handle:
            json.dump({'commit': 'cd' * 20}, handle)
        with open(self.note, 'rb') as handle:
            before = handle.read()
        code, out, err = self.deliver()
        self.assertEqual((code, out), (3, ''))
        self.assertIn('%s already names %s' % (self.note, 'cd' * 20), err)
        with open(self.note, 'rb') as handle:
            self.assertEqual(handle.read(), before)

    def test_an_existing_note_that_names_no_commit_key_is_refused_by_name(self):
        for old in ({}, {'commit': None}, {'packet_id': 'P/other'}):
            with self.subTest(old=old):
                write = os.path.join(self.attempt, self.records['delivery_file'])
                with open(write, 'w', encoding='utf-8') as handle:
                    json.dump(old, handle)
                with open(write, 'rb') as handle:
                    before = handle.read()
                code, out, err = self.deliver()
                self.assertEqual((code, out), (3, ''))
                self.assertIn('%s already names no merge commit' % write, err)
                with open(write, 'rb') as handle:
                    self.assertEqual(handle.read(), before)

    def test_an_existing_note_naming_no_commit_or_this_one_is_rewritten(self):
        for empty in ({'commit': ''}, {'commit': COMMIT}):
            with open(self.note, 'w', encoding='utf-8') as handle:
                json.dump(empty, handle)
            self.assertEqual(self.deliver()[0], 0)
            with open(self.note, encoding='utf-8') as handle:
                self.assertEqual(json.load(handle)['packet_id'], 'P/fixture')

    def fail_part_way(self):
        """`json.dump` that writes some bytes and then raises, as a full disk would."""
        def dump(_value, handle, **_kwargs):
            handle.write('{"commit": ')
            raise OSError('disk full')
        return mock.patch.object(record_delivery.json, 'dump', dump)

    def test_a_write_that_fails_part_way_keeps_an_existing_note_and_the_folder_as_it_was(self):
        with open(self.note, 'w', encoding='utf-8') as handle:
            json.dump({'commit': ''}, handle)
        with open(self.note, 'rb') as handle:
            before = handle.read()
        held = sorted(os.listdir(self.attempt))
        with self.fail_part_way(), self.assertRaises(OSError):
            self.deliver()
        with open(self.note, 'rb') as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(sorted(os.listdir(self.attempt)), held)

    def test_a_write_that_fails_part_way_with_no_prior_note_leaves_no_note(self):
        held = sorted(os.listdir(self.attempt))
        with self.fail_part_way(), self.assertRaises(OSError):
            self.deliver()
        self.assertEqual(sorted(os.listdir(self.attempt)), held)

    def test_a_commit_that_is_not_a_full_sha_is_refused_and_nothing_is_written(self):
        for commit in ('abc', 'AB' * 20, COMMIT + '0', ''):
            with self.subTest(commit=commit):
                code, out, err = self.deliver(commit)
                self.assertEqual((code, out), (2, ''))
                self.assertIn('not a full commit SHA', err)
                self.assertEqual(os.path.exists(self.note), False)

    def test_an_attempt_without_a_packet_record_writes_no_note(self):
        """(f) No packet record is no error (attest.sh runs this after the merge, and the release gate must
        still run): the message, exit 0, nothing written."""
        code, out, err = self.deliver(attempt=self.project.tmp)
        note = os.path.join(self.project.tmp, self.records['delivery_file'])
        self.assertEqual((code, out, err), (0, 'no packet record in %s: no delivery note\n' % self.project.tmp, ''))
        self.assertEqual(os.path.exists(note), False)

    def test_another_profiles_names_give_another_note(self):
        def change(text):
            text = set_key(text, 'records', 'delivery_type', 'other-delivery-v9')
            text = set_key(text, 'records', 'packet_file', 'work-packet.json')
            return set_key(text, 'records', 'delivery_file', 'note.json')
        project = Project(change)
        self.addCleanup(project.remove)
        attempt = project.evidence_path('Metadata/attempts/d2')
        os.makedirs(attempt)
        with open(os.path.join(attempt, 'work-packet.json'), 'wb') as handle:
            handle.write(PACKET)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(record_delivery.main([project.worktree, attempt, COMMIT]), 0)
        with open(os.path.join(attempt, 'note.json'), encoding='utf-8') as handle:
            self.assertEqual(json.load(handle)['record_type'], 'other-delivery-v9')

    def test_a_project_without_a_profile_writes_nothing_and_exits_four_naming_the_fix(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(record_delivery.main([project.worktree, project.tmp, COMMIT]), 4)
        self.assertIn('has no factory.toml at %s' % project.head, err.getvalue())


if __name__ == '__main__':
    unittest.main()
