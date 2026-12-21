"""merge_queue.py: every vector of specs/merge-queue/, then the commands (state, records, lock, refusals)."""
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

import merge_queue as mq
from test_hook_ci_phases import Stub, toml_gate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def slurp(path, mode='r'):
    return pathlib.Path(path).read_bytes() if mode == 'rb' else pathlib.Path(path).read_text()


VECTORS = json.loads(slurp(os.path.join(ROOT, 'specs', 'merge-queue', 'vectors.json')))
SOURCE = os.path.join(ROOT, 'pipeline', 'merge_queue.py')
REFUSED = ('refused second entry: no qualification record; the head is pull request 9; '
           'run python3 -B pipeline/merge_queue.py prune')


def entry(row):
    """The vectors' compact entry: [pr, head, base, arrived], then phase and since unless q, then extras."""
    rest = [x for x in row[4:] if not isinstance(x, dict)]
    return {'pr': row[0], 'head': row[1], 'base': row[2], 'arrived': row[3], 'phase': rest[0] if rest else 'q',
            'since': rest[1] if rest else None, **(row[-1] if isinstance(row[-1], dict) else {})}


def state_of(raw):
    return {'target': 'next', 'tip': raw['tip'], 'entries': [entry(r) for r in raw['entries']]}


class VectorTest(unittest.TestCase):
    def test_every_vector(self):
        self.assertEqual(len(VECTORS['cases']), 27)
        for case in VECTORS['cases']:
            with self.subTest(case['name']):
                settings = dict(VECTORS['settings'], **case.get('settings', {}))
                state = state_of(case['state'])
                before = json.dumps(state, sort_keys=True)
                new, actions = mq.step(settings, state, case['event'])
                self.assertEqual(json.dumps(state, sort_keys=True), before, 'the input state is changed')
                self.assertEqual(actions, case['actions'])
                want = state if case['expect'] == 'unchanged' else state_of(case['expect'])
                self.assertEqual(new, want)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.attempts = os.path.join(self.dir.name, 'attempts')
        for name in ('a-9', 'a-10'):
            os.makedirs(os.path.join(self.attempts, name))
        self.config = {'attempts': self.attempts, 'target': 'next', 'depth': 0, 'timeout': 60,
                       'qualification': os.path.join(self.dir.name, 'Q.json')}

    def run_cmd(self, argv, event=None, config=None):
        out = io.StringIO()
        code = mq.run(argv, config or self.config, source=SOURCE, out=out, now=lambda: 100,
                      stdin=io.StringIO(json.dumps(event)))
        return code, out.getvalue().splitlines()

    def enqueue(self, pr, at, config=None):
        return self.run_cmd(['enqueue', '--attempt', 'a-%d' % pr, '--pr', str(pr), '--head', 'h%d' % pr, '--base', 't1',
                             '--at', str(at)], config=config)

    def state_dir(self):
        return os.path.join(self.attempts, 'merge-queue', 'next')

    def read(self, *path):
        return json.loads(slurp(os.path.join(*path)))

    def qualify(self):
        record = dict.fromkeys(mq.QUALIFICATION_FIELDS, 'x')
        record.update(kind='queue-qualification', result='pass', queue_digest=hashlib.sha256(slurp(SOURCE, 'rb')).hexdigest())
        pathlib.Path(self.config['qualification']).write_text(json.dumps(record))


class CommandTest(Fixture):
    def test_enqueue_writes_the_state_then_the_record_and_prints_the_action(self):
        code, lines = self.enqueue(9, 1)
        self.assertEqual((code, lines), (0, ['record 9']))
        self.assertEqual(self.read(self.state_dir(), 'state.json')['entries'][0]['pr'], 9)
        self.assertEqual(self.read(self.attempts, 'a-9', 'queue-entry.json')['state'], 'queued')

    def test_a_second_entry_is_refused_without_the_record_and_accepted_with_it(self):
        self.enqueue(9, 1)
        code, lines = self.enqueue(10, 5)
        self.assertEqual((code, lines), (1, [REFUSED]))
        self.assertFalse(os.path.exists(os.path.join(self.attempts, 'a-10', 'queue-entry.json')))
        self.qualify()
        self.assertEqual(self.enqueue(10, 5), (0, ['record 10']))

    def test_the_refusal_still_names_a_head_and_prune_when_every_live_entry_is_held(self):
        self.enqueue(9, 1)
        self.run_cmd(['hold', '9'])
        self.run_cmd(['step'], {'kind': 'observe', 'tip': 't1', 'now': 100, 'branch': {'9': 'h9'}})
        self.assertTrue(self.read(self.state_dir(), 'state.json')['entries'][0]['held'])
        self.assertEqual(self.enqueue(10, 5), (1, [REFUSED]))

    def test_stage_05_no_longer_says_no_command_removes_an_entry(self):
        page = slurp(os.path.join(ROOT, 'stages', '05-attest.md'))
        for old in ('no command removes an entry', 'hold PR` and `release PR` only', 'edits the queue'):
            self.assertNotIn(old, page)
        self.assertIn('merge_queue.py prune', page)

    def test_a_broken_qualification_record_or_state_file_is_refused_by_name_and_never_reset(self):
        os.makedirs(self.state_dir())
        state = os.path.join(self.state_dir(), 'state.json')
        for path, text in ((self.config['qualification'], '{'), (self.config['qualification'], '{"kind": "other"}'),
                           (state, '{'), (state, '{"tip": 1}'), (state, '{"tip": 1, "entries": [1]}'), (os.path.join(self.state_dir(), 'holds.json'), '{}')):
            pathlib.Path(path).write_text(text)
            with self.subTest(path=path, text=text), self.assertRaises(mq.Cannot) as raised:
                self.enqueue(9, 1)
            self.assertIn(path, str(raised.exception))
            self.assertEqual(slurp(path), text)
            os.remove(path)

    def test_an_event_that_is_not_an_object_is_cannot_run_and_one_without_a_kind_is_refused(self):
        self.enqueue(9, 1)
        for text in ('["x"]', 'x'):
            with self.subTest(text=text), self.assertRaises(mq.Cannot):
                mq.run(['step'], self.config, SOURCE, io.StringIO(), io.StringIO(text))
        self.assertEqual(self.run_cmd(['step'], {'tip': 't1'})[0], 1)

    def test_a_crash_between_the_state_and_its_record_heals_at_the_next_observe(self):
        self.enqueue(9, 1)
        os.remove(os.path.join(self.attempts, 'a-9', 'queue-entry.json'))
        code, lines = self.run_cmd(['step'], {'kind': 'observe', 'tip': 't1', 'now': 100, 'branch': {'9': 'h9'}})
        self.assertEqual((code, 'record 9' in lines), (0, True))
        self.assertEqual(self.read(self.attempts, 'a-9', 'queue-entry.json')['state'], 'checking')

    def test_a_merge_and_an_ejection_end_in_the_record(self):
        self.qualify()
        self.enqueue(9, 1)
        self.enqueue(10, 2)
        self.run_cmd(['step'], {'kind': 'merged', 'pr': 9, 'commit': 't2'})
        self.assertEqual(self.read(self.attempts, 'a-9', 'queue-entry.json')['state'], 'merged')
        self.assertEqual(self.run_cmd(['step'], {'kind': 'failed', 'pr': 10, 'exit': 2, 'line': 'FAIL'})[1][0],
                         'eject 10 wait-merge exit 2: FAIL')
        record = self.read(self.attempts, 'a-10', 'queue-entry.json')
        self.assertEqual((record['state'], record['reason']), ('ejected', 'wait-merge exit 2: FAIL'))

    def test_hold_and_release_write_only_the_hold_file(self):
        self.enqueue(9, 1)
        state, record = os.path.join(self.state_dir(), 'state.json'), os.path.join(self.attempts, 'a-9', 'queue-entry.json')
        before = slurp(state), slurp(record)
        self.assertEqual(self.run_cmd(['hold', '9']), (0, ['hold 9']))
        self.assertEqual(self.read(self.state_dir(), 'holds.json'), [9])
        self.assertEqual((slurp(state), slurp(record)), before)
        self.assertEqual(self.run_cmd(['status']), (0, ['tip t1', '9 h9 q since None']))
        self.assertEqual(self.run_cmd(['release', '9']), (0, ['release 9']))
        self.assertEqual(self.read(self.state_dir(), 'holds.json'), [])


class GhStateTest(unittest.TestCase):
    def gh(self, body):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        pathlib.Path(d, 'gh').write_text('#!/bin/sh\necho "$@" >%s/argv\n%s\n' % (d, body))
        os.chmod(d + '/gh', 0o755)
        patch = unittest.mock.patch.dict(os.environ, {'PATH': d + ':/usr/bin'})
        patch.start()
        self.addCleanup(patch.stop)
        return d

    def test_it_runs_gh_pr_view_and_returns_the_state_or_none(self):
        d = self.gh('echo OPEN')
        self.assertEqual(mq.gh_state(7), 'OPEN')
        self.assertEqual(open(d + '/argv').read(), 'pr view 7 --json state --jq .state\n')
        self.assertEqual(mq.gh_state(7, 'o/r'), 'OPEN')
        self.assertEqual(open(d + '/argv').read(), 'pr view 7 --json state --jq .state --repo o/r\n')
        self.gh('echo MERGED')
        self.assertEqual(mq.gh_state(7), 'MERGED')
        for body in ('echo OPEN; exit 1', 'true'):
            self.gh(body)
            self.assertIsNone(mq.gh_state(7))
        with unittest.mock.patch.dict(os.environ, {'PATH': '/nonexistent'}):
            self.assertIsNone(mq.gh_state(7))


class PruneTest(Fixture):
    def setUp(self):
        super().setUp()
        self.states = {9: 'OPEN', 10: 'MERGED', 11: 'CLOSED', 12: None}
        self.config['pr_state'] = self.states.get
        self.qualify()
        for pr in (9, 10, 11, 12):
            os.makedirs(os.path.join(self.attempts, 'a-%d' % pr), exist_ok=True)
            self.enqueue(pr, pr)

    def prs(self):
        return [e['pr'] for e in self.read(self.state_dir(), 'state.json')['entries']]

    def test_a_merged_event_removes_a_non_head_entry_and_leaves_the_tip(self):
        self.assertEqual(self.run_cmd(['step'], {'kind': 'merged', 'pr': 10, 'commit': 't9'})[0], 0)
        self.assertEqual((self.prs(), self.read(self.state_dir(), 'state.json')['tip']), ([9, 11, 12], 't1'))
        self.assertEqual(self.read(self.attempts, 'a-10', 'queue-entry.json')['state'], 'merged')

    def test_prune_drops_merged_and_closed_keeps_open_and_unreadable_and_says_so(self):
        code, lines = self.run_cmd(['prune'])
        self.assertEqual((code, self.prs()), (0, [9, 12]))
        self.assertEqual(lines, ['drop 10 merged', 'drop 11 closed', 'keep 12 state unreadable'])
        self.assertEqual(self.read(self.attempts, 'a-10', 'queue-entry.json')['state'], 'merged')
        record = self.read(self.attempts, 'a-11', 'queue-entry.json')
        self.assertEqual((record['state'], record['reason']), ('ejected', 'pull request closed'))
        self.assertEqual(self.read(self.attempts, 'a-9', 'queue-entry.json')['state'], 'queued')

    def test_prune_drops_an_entry_whose_attempt_folder_is_gone(self):
        shutil.rmtree(os.path.join(self.attempts, 'a-10'))
        code, lines = self.run_cmd(['prune'])
        self.assertEqual((code, self.prs()), (0, [9, 12]))
        self.assertIn('drop 10 merged', lines)

    def test_prune_writes_the_records_before_the_state(self):
        real = mq.write_json

        def fail_on_state(path, value):
            if os.path.basename(path) == 'state.json':
                raise OSError('disk full')
            real(path, value)
        before = slurp(os.path.join(self.state_dir(), 'state.json'))
        with unittest.mock.patch.object(mq, 'write_json', fail_on_state), self.assertRaises(OSError):
            self.run_cmd(['prune'])
        self.assertEqual(self.read(self.attempts, 'a-10', 'queue-entry.json')['state'], 'merged')
        self.assertEqual(slurp(os.path.join(self.state_dir(), 'state.json')), before)

    def test_prune_says_so_when_nothing_is_dropped(self):
        self.states.update({10: 'OPEN', 11: 'OPEN', 12: 'OPEN'})
        self.assertEqual(self.run_cmd(['prune']), (0, ['nothing to prune']))

    def test_prune_refuses_while_another_writer_holds_the_lock_and_changes_nothing(self):
        path = os.path.join(self.state_dir(), 'state.json')
        before = slurp(path)
        with mq.writer(self.state_dir(), 'next'):
            self.assertEqual(self.run_cmd(['prune']), (1, ['refused another writer holds the queue of next']))
        self.assertEqual(slurp(path), before)

    def test_the_refusal_of_a_second_entry_names_the_head_and_the_command(self):
        os.remove(self.config['qualification'])
        os.makedirs(os.path.join(self.attempts, 'a-13'))
        self.assertEqual(self.enqueue(13, 20), (1, [REFUSED]))


class LockTest(Fixture):
    def test_a_second_run_at_once_is_refused_and_changes_nothing(self):
        self.enqueue(9, 1)
        before = slurp(os.path.join(self.state_dir(), 'state.json'))
        with mq.writer(self.state_dir(), 'next'):  # flock holds per open file, so this one blocks run_cmd's
            code, lines = self.run_cmd(['step'], {'kind': 'observe', 'tip': 't2', 'now': 1})
        self.assertEqual((code, lines), (1, ['refused another writer holds the queue of next']))
        self.assertEqual(slurp(os.path.join(self.state_dir(), 'state.json')), before)


class SpeculateTest(Fixture):
    """The speculate command on a real repository: the tip, then each entry's file; the gates are a stand-in command."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.dir.name, 'repo')
        os.makedirs(self.repo)
        self.git('init', '-q', '-b', 'next')
        self.shas = {}
        for name in ('t1', 'a1', 'b1'):
            if name != 't1':
                self.git('checkout', '-q', '-b', name, self.shas['t1'])
            pathlib.Path(self.repo, name + '.txt').write_text(name)
            self.git('add', '.')
            self.git('commit', '-q', '-m', name)
            self.shas[name] = self.git('rev-parse', 'HEAD')
        self.config.update(depth=1, gates=lambda tree: ['sh', '-c', self.script])
        self.script = 'test -f a1.txt && test -f b1.txt'
        self.qualify()
        self.run_cmd(['enqueue', '--attempt', 'a-9', '--pr', '9', '--head', self.shas['a1'], '--base', self.shas['t1'],
                      '--at', '1', '--path', 'a1.txt'])

    def git(self, *argv):
        env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@x', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@x')
        return subprocess.run(['git', *argv], cwd=self.repo, env=env, check=True, capture_output=True, text=True).stdout.strip()

    def join(self, paths):
        self.run_cmd(['enqueue', '--attempt', 'a-10', '--pr', '10', '--head', self.shas['b1'], '--base', self.shas['t1'],
                      '--at', '5'] + [x for path in paths for x in ('--path', path)])
        self.run_cmd(['step'], {'kind': 'observe', 'tip': self.shas['t1'], 'now': 6,
                                'branch': {'9': self.shas['a1'], '10': self.shas['b1']}})

    def speculate(self):
        return self.run_cmd(['--worktree', self.repo, 'speculate'])

    def entries(self):
        return {e['pr']: e for e in self.read(self.state_dir(), 'state.json')['entries']}

    def test_a_pass_is_stored_advisory_and_the_scratch_worktree_is_gone(self):
        self.join(['b1.txt'])
        self.assertEqual(self.speculate(), (0, ['record 10']))
        self.assertEqual(self.entries()[10]['spec'], {'of': [self.shas['t1'], self.shas['a1']], 'result': 'pass'})
        self.assertEqual((self.entries()[10]['phase'], self.entries()[10]['head']), ('q', self.shas['b1']))
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)

    def test_a_failed_run_ejects_the_entry_and_ends_its_record(self):
        self.join(['b1.txt'])
        self.script = 'test ! -f b1.txt'
        code, lines = self.speculate()
        self.assertEqual((code, lines[0].startswith('eject 10 speculative gates failed')), (0, True))
        self.assertNotIn(10, self.entries())
        self.assertEqual(self.read(self.attempts, 'a-10', 'queue-entry.json')['state'], 'ejected')

    def test_the_scratch_worktree_is_on_a_throwaway_branch_while_the_gates_run_and_the_branch_is_gone_after(self):
        self.join(['b1.txt'])
        self.script = 'git symbolic-ref -q HEAD || exit 1'
        self.assertEqual(self.speculate(), (0, ['record 10']))
        self.assertEqual(self.git('branch', '--format=%(refname:short)').split(), ['a1', 'b1', 'next'])

    def never_speculated(self, paths):
        self.join(paths)
        self.config['gates'] = lambda tree: self.fail('the gates ran')
        self.assertEqual(self.speculate(), (0, []))
        self.assertNotIn('spec', self.entries()[10])

    def test_overlapping_paths_are_never_speculated(self):
        self.never_speculated(['a1.txt'])

    def test_unknown_paths_are_never_speculated(self):
        self.never_speculated([])

    def test_a_gates_run_that_could_not_run_is_cannot_not_an_ejection(self):
        self.join(['b1.txt'])
        self.script = 'exit 2'
        with self.assertRaises(mq.Cannot):
            self.speculate()
        self.assertIn(10, self.entries())

    def test_a_merge_that_fails_for_a_reason_other_than_a_conflict_is_cannot(self):
        with self.assertRaises(mq.Cannot):
            mq.check_projection(self.repo, [self.shas['t1']], '0' * 40, self.config['gates'])

    def test_a_merge_conflict_is_a_failed_projection(self):
        self.git('checkout', '-q', '-b', 'c1', self.shas['t1'])
        pathlib.Path(self.repo, 'a1.txt').write_text('other')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'c1')
        result, line = mq.check_projection(self.repo, [self.shas['t1'], self.shas['a1']], self.git('rev-parse', 'HEAD'), self.config['gates'])
        self.assertEqual(result, 'fail')

    def test_the_eject_reason_is_the_last_line_of_the_gates_output_alone(self):
        self.join(['b1.txt'])
        self.script = "printf 'a\\nb\\001\\n'; exit 1"
        code, lines = self.speculate()
        self.assertEqual((code, lines), (0, ['eject 10 speculative gates failed: b', 'record 10']))

    def test_depth_above_0_is_refused_without_the_record(self):
        self.join(['b1.txt'])
        os.remove(self.config['qualification'])
        self.config['depth'] = 1
        self.assertEqual(self.speculate()[0], 1)

    def test_a_commit_name_that_is_an_option_is_refused(self):
        with self.assertRaises(mq.Cannot):
            mq.check_projection(self.repo, [self.shas['t1'], '--help'], self.shas['b1'], self.config['gates'])
        with self.assertRaises(mq.Cannot):
            mq.check_projection(self.repo, ['nope'], self.shas['b1'], self.config['gates'])


class ModeAndRejoinTest(Fixture):
    def pilot(self, **change):
        stub = os.path.join(self.dir.name, 'bin')
        os.makedirs(stub, exist_ok=True)
        gh = os.path.join(stub, 'gh')
        pathlib.Path(gh).write_text('#!/bin/sh\n')
        os.chmod(gh, 0o755)
        env = dict({'FACTORY_QUEUE_PILOT_RUN': '1', 'PATH': stub + ':/usr/bin'}, **change)
        return mq.pilot_mode({k: v for k, v in env.items() if v is not None}, mq.PILOT_SLUG)

    def test_the_mode_needs_the_marker_the_sentinel_slug_no_token_and_the_stand_in_first(self):
        self.assertTrue(self.pilot())
        self.assertFalse(mq.pilot_mode({'PATH': '/usr/bin'}, mq.PILOT_SLUG))
        self.assertFalse(self.pilot(FACTORY_QUEUE_PILOT_RUN=None))
        self.assertFalse(self.pilot(GH_TOKEN='x'))
        self.assertFalse(self.pilot(PATH=self.dir.name + ':' + self.dir.name + '/bin'))
        self.assertFalse(mq.pilot_mode({'FACTORY_QUEUE_PILOT_RUN': '1', 'PATH': self.dir.name + '/bin'}, 'owner/live'))

    def test_a_live_profile_is_not_in_the_mode_whatever_the_environment_says(self):
        self.enqueue(9, 1)
        with unittest.mock.patch.dict(os.environ, {'FACTORY_QUEUE_PILOT_RUN': '1'}):
            self.assertEqual(self.enqueue(10, 5), (1, [REFUSED]))

    def test_a_void_and_rejoin_ends_the_old_attempts_record(self):
        self.qualify()
        self.enqueue(9, 1)
        self.run_cmd(['enqueue', '--attempt', 'a-10', '--pr', '9', '--head', 'h9b', '--base', 't1', '--at', '7'])
        self.assertEqual(self.read(self.attempts, 'a-9', 'queue-entry.json')['state'], 'ejected')
        self.assertEqual(self.read(self.attempts, 'a-10', 'queue-entry.json')['head'], 'h9b')


if __name__ == '__main__':
    unittest.main()


class DefaultGatesTest(Stub):
    """The real gates_argv through the real gates.py on a repository whose profile has one passing pre-push gate."""

    def test_the_default_gates_run_the_profile_at_the_tip_and_exit_0(self):
        tip = self.commit('chore(config): profile', self.profile(toml_gate('ok', ['true'], 'pre-push')))
        ran = subprocess.run(mq.gates_argv(self.wt, tip), cwd=self.wt, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
