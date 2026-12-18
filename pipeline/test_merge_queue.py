"""merge_queue.py: every vector of specs/merge-queue/, then the commands (state, records, lock, refusals)."""
import hashlib
import io
import json
import os
import pathlib
import tempfile
import unittest

import merge_queue as mq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def slurp(path, mode='r'):
    return pathlib.Path(path).read_bytes() if mode == 'rb' else pathlib.Path(path).read_text()


VECTORS = json.loads(slurp(os.path.join(ROOT, 'specs', 'merge-queue', 'vectors.json')))
SOURCE = os.path.join(ROOT, 'pipeline', 'merge_queue.py')


def entry(row):
    """The vectors' compact entry: [pr, head, base, arrived], then phase and since unless q, then extras."""
    rest = [x for x in row[4:] if not isinstance(x, dict)]
    return {'pr': row[0], 'head': row[1], 'base': row[2], 'arrived': row[3], 'phase': rest[0] if rest else 'q',
            'since': rest[1] if rest else None, **(row[-1] if isinstance(row[-1], dict) else {})}


def state_of(raw):
    return {'target': 'next', 'tip': raw['tip'], 'entries': [entry(r) for r in raw['entries']]}


class VectorTest(unittest.TestCase):
    def test_every_vector(self):
        self.assertEqual(len(VECTORS['cases']), 26)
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
        self.assertEqual((code, lines), (1, ['refused second entry: no qualification record']))
        self.assertFalse(os.path.exists(os.path.join(self.attempts, 'a-10', 'queue-entry.json')))
        self.qualify()
        self.assertEqual(self.enqueue(10, 5), (0, ['record 10']))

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


class LockTest(Fixture):
    def test_a_second_run_at_once_is_refused_and_changes_nothing(self):
        self.enqueue(9, 1)
        before = slurp(os.path.join(self.state_dir(), 'state.json'))
        with mq.writer(self.state_dir(), 'next'):  # flock holds per open file, so this one blocks run_cmd's
            code, lines = self.run_cmd(['step'], {'kind': 'observe', 'tip': 't2', 'now': 1})
        self.assertEqual((code, lines), (1, ['refused another writer holds the queue of next']))
        self.assertEqual(slurp(os.path.join(self.state_dir(), 'state.json')), before)


if __name__ == '__main__':
    unittest.main()
