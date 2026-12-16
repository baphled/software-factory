"""release_gate.py on a temporary project: a set is due only when every packet has a delivery note, of the profile's
delivery type and under its file name, whose commit is on the integration branch, and at least one of those
commits is not yet on the release branch. The sets file, the attempts folder and both branches are the profile's
unless the arguments name others. Nothing here reaches GitHub or a real evidence folder."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import release_gate
from test_profile_home import Project

SLUG = 'fixture-packet'
PACKETS = ['P/A', 'P/B']


def git(repo, *args):
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def deliver(attempts, name, packet, commit, record_type=None, file_name='delivery.json'):
    os.makedirs(os.path.join(attempts, name), exist_ok=True)
    with open(os.path.join(attempts, name, file_name), 'w', encoding='utf-8') as handle:
        json.dump({'record_type': record_type or 'blank-packet-delivery-v1', 'packet_id': packet,
                   'commit': commit}, handle)


class DueTest(unittest.TestCase):
    """The decision over a throwaway repository: branches, not the profile."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='release-gate-test.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, 'repo')
        os.mkdir(self.repo)
        git(self.repo, 'init', '-q', '-b', 'main')
        self.commit('base')
        git(self.repo, 'branch', 'next')
        git(self.repo, 'switch', '-q', 'next')
        self.a = self.commit('a')
        self.b = self.commit('b')
        self.attempts = os.path.join(self.tmp, 'attempts')

    def commit(self, message):
        git(self.repo, '-c', 'commit.gpgsign=false', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q',
            '--allow-empty', '-m', message)
        return git(self.repo, 'rev-parse', 'HEAD')

    def due(self):
        sets = [{'id': 's', 'packets': PACKETS}]
        return release_gate.due(sets, release_gate.deliveries(self.attempts, {'delivery_type': 'blank-x-v1',
                                                                             'delivery_file': 'note.json'}), self.repo,
                                'next', 'main')

    def test_a_complete_unreleased_set_is_due(self):
        deliver(self.attempts, 'a', 'P/A', self.a, 'blank-x-v1', 'note.json')
        deliver(self.attempts, 'b', 'P/B', self.b, 'blank-x-v1', 'note.json')
        self.assertEqual([entry['set'] for entry in self.due()], ['s'])
        self.assertEqual(self.due(), [{'set': 's', 'packets': PACKETS, 'unreleased': PACKETS}])

    def test_a_set_with_an_undelivered_packet_is_not_due(self):
        deliver(self.attempts, 'a', 'P/A', self.a, 'blank-x-v1', 'note.json')
        self.assertEqual(self.due(), [])

    def test_a_released_set_is_not_due(self):
        deliver(self.attempts, 'a', 'P/A', self.a, 'blank-x-v1', 'note.json')
        deliver(self.attempts, 'b', 'P/B', self.b, 'blank-x-v1', 'note.json')
        git(self.repo, 'branch', '-f', 'main', 'next')
        self.assertEqual(self.due(), [])

    def test_a_delivery_note_without_a_commit_does_not_count(self):
        deliver(self.attempts, 'a', 'P/A', self.a, 'blank-x-v1', 'note.json')
        deliver(self.attempts, 'b', 'P/B', '', 'blank-x-v1', 'note.json')
        self.assertEqual(self.due(), [])

    def test_part_of_a_set_released_is_due_for_the_rest(self):
        git(self.repo, 'branch', '-f', 'main', self.a)
        deliver(self.attempts, 'a', 'P/A', self.a, 'blank-x-v1', 'note.json')
        deliver(self.attempts, 'b', 'P/B', self.b, 'blank-x-v1', 'note.json')
        self.assertEqual(self.due(), [{'set': 's', 'packets': PACKETS, 'unreleased': ['P/B']}])

    def test_a_set_with_no_packets_or_a_packet_delivered_off_the_branch_is_not_due(self):
        git(self.repo, 'switch', '-q', '-c', 'aside', 'main')
        aside = self.commit('aside')
        git(self.repo, 'switch', '-q', 'next')
        deliver(self.attempts, 'a', 'P/A', self.a, 'blank-x-v1', 'note.json')
        deliver(self.attempts, 'b', 'P/B', aside, 'blank-x-v1', 'note.json')
        self.assertEqual(release_gate.due([{'id': 's', 'packets': []}, {'id': 't', 'packets': PACKETS}],
                                         release_gate.deliveries(self.attempts, {'delivery_type': 'blank-x-v1',
                                                                                 'delivery_file': 'note.json'}),
                                         self.repo, 'next', 'main'), [])


class DeliveriesTest(unittest.TestCase):
    """The notes that count: the profile's delivery type, read under its file name, naming a commit."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='release-gate-notes.')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.records = {'delivery_type': 'blank-packet-delivery-v1', 'delivery_file': 'delivery.json'}

    def test_every_note_of_the_profiles_type_under_its_file_name_counts_by_packet(self):
        deliver(self.tmp, 'b', 'P/B', 'b' * 20)
        deliver(self.tmp, 'a', 'P/A', 'a' * 20)
        deliver(self.tmp, 'c', 'P/C', 'c' * 20, record_type='another-type-v1')  # another type: not a delivery
        deliver(self.tmp, 'd', 'P/D', '', file_name='note.json')  # under another name: not read
        deliver(self.tmp, 'e', 'P/E', '')  # no commit: not a delivery
        self.assertEqual(release_gate.deliveries(self.tmp, self.records), {'P/A': 'a' * 20, 'P/B': 'b' * 20})

    def test_another_profiles_names_read_other_notes(self):
        deliver(self.tmp, 'a', 'P/A', 'a' * 20, record_type='other-v9', file_name='note.json')
        deliver(self.tmp, 'b', 'P/B', 'b' * 20)
        self.assertEqual(release_gate.deliveries(self.tmp, {'delivery_type': 'other-v9', 'delivery_file': 'note.json'}),
                         {'P/A': 'a' * 20})

    def test_the_last_packet_delivery_wins_by_attempt_name(self):
        deliver(self.tmp, 'a', 'P/A', 'a' * 20)
        deliver(self.tmp, 'b', 'P/A', 'b' * 20)
        self.assertEqual(release_gate.deliveries(self.tmp, self.records), {'P/A': 'b' * 20})


class MainTest(unittest.TestCase):
    """The program over a temporary project: the profile's sets file, attempts folder and branches, unless named."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.values = self.project.values
        self.repo = self.project.worktree
        self.base = self.project.head
        # The profile's branches: stable holds the base commit, trunk two more; both are also the remote's copies.
        git(self.repo, 'branch', '-m', 'main', 'stable')
        git(self.repo, 'switch', '-q', '-c', 'trunk')
        self.a = self.commit('a')
        self.b = self.commit('b')
        git(self.repo, 'update-ref', 'refs/remotes/origin/trunk', 'trunk')
        git(self.repo, 'update-ref', 'refs/remotes/origin/stable', 'stable')
        evidence = self.values['evidence']
        self.sets = self.project.evidence_path(evidence['plans'] + '/' + evidence['release_sets'])
        os.makedirs(os.path.dirname(self.sets))
        with open(self.sets, 'w', encoding='utf-8') as handle:
            json.dump({'sets': [{'id': 'S1', 'packets': PACKETS}]}, handle)
        self.attempts = self.project.evidence_path(evidence['attempts'])

    def commit(self, message):
        git(self.repo, '-c', 'commit.gpgsign=false', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q',
            '--allow-empty', '-m', message)
        return git(self.repo, 'rev-parse', 'HEAD')

    def gate(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop('FACTORY_HOME', None)
            code = release_gate.main(list(argv))
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_nothing_delivered_means_nothing_due(self):
        self.assertEqual(self.gate('--worktree', self.repo), (0, [], ''))

    def test_a_complete_unreleased_set_is_due_and_printed_as_one_json_line(self):
        deliver(self.attempts, 'b', 'P/B', self.b)
        deliver(self.attempts, 'a', 'P/A', self.a)
        code, out, _ = self.gate('--worktree', self.repo)
        self.assertEqual(code, 10)
        self.assertEqual(out, [json.dumps({'set': 'S1', 'packets': PACKETS, 'unreleased': PACKETS}, sort_keys=True)])

    def test_a_note_of_another_type_under_another_name_is_not_a_delivery(self):
        deliver(self.attempts, 'b', 'P/B', self.b, record_type='other-v1')
        deliver(self.attempts, 'a', 'P/A', self.a, file_name='note.json')
        self.assertEqual(self.gate('--worktree', self.repo), (0, [], ''))

    def test_the_repository_of_the_profile_is_enough_and_the_worktree_need_not_be_named(self):
        deliver(self.attempts, 'b', 'P/B', self.b)
        deliver(self.attempts, 'a', 'P/A', self.a)
        self.assertEqual(self.gate('--repo', self.repo)[0], 10)

    def test_named_arguments_override_the_profile(self):
        deliver(self.attempts, 'b', 'P/B', self.b)
        deliver(self.attempts, 'a', 'P/A', self.a)
        other_sets = os.path.join(self.project.tmp, 'sets.json')
        with open(other_sets, 'w', encoding='utf-8') as handle:
            json.dump({'sets': [{'id': 'OTHER', 'packets': ['P/A']}]}, handle)
        code, out, _ = self.gate('--sets', other_sets, '--attempts', self.attempts, '--repo', self.repo,
                                 '--integration', 'trunk', '--release', 'trunk')
        self.assertEqual(code, 0)  # both delivered commits are on trunk: nothing is unreleased
        code, out, _ = self.gate('--sets', other_sets, '--attempts', self.attempts, '--repo', self.repo,
                                 '--integration', 'trunk', '--release', 'stable')
        self.assertEqual((code, out), (10, [json.dumps({'set': 'OTHER', 'packets': ['P/A'], 'unreleased': ['P/A']},
                                                      sort_keys=True)]))

    def test_unreadable_input_exits_two_and_names_it(self):
        with open(self.sets, 'w', encoding='utf-8') as handle:
            handle.write('not json')
        code, out, err = self.gate('--worktree', self.repo)
        self.assertEqual((code, out), (2, []))
        self.assertIn('release gate: unreadable input:', err)

    def test_an_absent_sets_file_means_no_set_is_due_with_a_note_and_no_output(self):
        os.remove(self.sets)
        before = os.listdir(self.attempts) if os.path.isdir(self.attempts) else []
        code, out, err = self.gate('--worktree', self.repo)
        self.assertEqual((code, out), (0, []))
        self.assertEqual(err, 'release gate: no release sets file at %s: no set is due\n' % self.sets)
        self.assertEqual(os.listdir(self.attempts) if os.path.isdir(self.attempts) else [], before)

    def test_an_absent_sets_file_and_an_absent_attempts_folder_still_mean_nothing_due(self):
        os.remove(self.sets)
        self.assertFalse(os.path.exists(self.attempts))
        self.assertEqual(self.gate('--worktree', self.repo)[:2], (0, []))

    def test_a_dangling_link_in_place_of_the_sets_file_is_absent(self):
        os.remove(self.sets)
        os.symlink(os.path.join(self.project.tmp, 'nowhere.json'), self.sets)
        code, out, err = self.gate('--worktree', self.repo)
        self.assertEqual((code, out), (0, []))
        self.assertIn('no release sets file at', err)

    def test_a_present_file_that_cannot_be_used_still_exits_two(self):
        loop = self.sets + '.loop'
        cases = {'malformed': 'not json', 'no sets key': '{}'}
        for name, text in cases.items():
            with self.subTest(name):
                with open(self.sets, 'w', encoding='utf-8') as handle:
                    handle.write(text)
                code, out, err = self.gate('--worktree', self.repo)
                self.assertEqual((code, out), (2, []))
                self.assertIn('release gate: unreadable input:', err)
        os.remove(self.sets)
        with self.subTest('a folder'):
            os.mkdir(self.sets)
            code, out, err = self.gate('--worktree', self.repo)
            self.assertEqual((code, out), (2, []))
            self.assertIn('release gate: unreadable input:', err)
            os.rmdir(self.sets)
        with self.subTest('a symlink loop'):
            os.symlink(loop, self.sets)
            os.symlink(self.sets, loop)
            code, out, err = self.gate('--worktree', self.repo)
            self.assertEqual((code, out), (2, []))
            self.assertIn('release gate: unreadable input:', err)

    def test_a_file_that_cannot_be_read_for_permission_exits_two(self):
        if os.geteuid() == 0:
            self.skipTest('root reads anything')
        os.chmod(self.sets, 0)
        self.addCleanup(os.chmod, self.sets, 0o600)
        code, out, err = self.gate('--worktree', self.repo)
        self.assertEqual((code, out), (2, []))
        self.assertIn('release gate: unreadable input:', err)

    def test_an_empty_sets_list_means_nothing_due(self):
        with open(self.sets, 'w', encoding='utf-8') as handle:
            json.dump({'sets': []}, handle)
        self.assertEqual(self.gate('--worktree', self.repo), (0, [], ''))

    def test_a_project_without_a_profile_exits_four_naming_the_fix(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        code, out, err = self.gate('--worktree', project.worktree)
        self.assertEqual((code, out), (4, []))
        self.assertIn('has no factory.toml at %s' % project.head, err)


if __name__ == '__main__':
    unittest.main()
