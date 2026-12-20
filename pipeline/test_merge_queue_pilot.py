"""The merge queue pilot: four deliveries at once through the real merge_queue.py at depth 0 and 1, beside the same
deliveries merged one after the other. The forge is the stub gh of test_release_tool_forge.py first on PATH over a
disposable bare repository, with every forge token scrubbed from the environment first. Time is counted in ticks (one queue round, or one
gate run or merge of the baseline; a rebase takes no tick in either mode), never in seconds, so the run is
deterministic. A delivery's own work is its rebases, its gate run and its merge, one unit each; wait is its lead
time minus that own work.

    python3 -B pipeline/test_merge_queue_pilot.py --report    prints the comparison written to qualification.md
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import merge_queue as mq
from test_release_tool_forge import install

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'testdata', 'merge-queue-pilot')
GATES = os.path.join(DATA, 'gates.sh')
with open(os.path.join(DATA, 'deliveries.json')) as _handle:
    FIXTURE = json.load(_handle)
GIT_ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null'}


class World:
    """A bare repository (the forge's next), a working clone, and the stub gh first on PATH."""

    def __init__(self, tmp):
        self.tmp, self.runs = tmp, 0
        bin_dir, state = os.path.join(tmp, 'bin'), os.path.join(tmp, 'state')
        self.origin, self.repo, self.attempts = (os.path.join(tmp, n) for n in ('origin.git', 'repo', 'attempts'))
        install(bin_dir, state)
        self.env = dict(GIT_ENV, HOME=tmp, PATH=bin_dir + os.pathsep + os.environ['PATH'], STUB_LOG=os.path.join(tmp, 'trace'),
                        STUB_STATE=state, GH_FORGE_ORIGIN=self.origin, GH_FORGE_GIT='git', FACTORY_QUEUE_PILOT_RUN='1')
        self.git('init', '-q', '--bare', '-b', 'next', self.origin, cwd=tmp)
        self.git('init', '-q', '-b', 'next', self.repo, cwd=tmp)
        self.commit(FIXTURE['base'], 'base')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('push', '-q', self.origin, 'next')
        self.order = [d['pr'] for d in FIXTURE['deliveries']]
        self.heads, self.paths = {}, {}
        for d in FIXTURE['deliveries']:
            self.git('checkout', '-q', '--detach', self.base)
            self.commit(d['files'], 'pr %d' % d['pr'])
            self.heads[d['pr']], self.paths[d['pr']] = self.git('rev-parse', 'HEAD'), sorted(d['files'])
            os.makedirs(os.path.join(self.attempts, 'a-%d' % d['pr']))

    def git(self, *argv, cwd=None):
        done = subprocess.run(['git', *argv], cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(self, files, message):
        for name, text in files.items():
            with open(os.path.join(self.repo, name), 'w') as handle:
                handle.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)

    def gh(self, *argv, **extra):
        return subprocess.run(['gh', *argv], env=dict(self.env, **extra), capture_output=True, text=True, check=True).stdout

    def tip(self):
        return json.loads(self.gh('api', 'repos/%s/branches/next' % FIXTURE['slug']))['commit']['sha']

    def gate_run(self, sha):
        """One gate run on a commit; the forge answers its status. Returns whether it passed."""
        self.git('checkout', '-q', '--detach', sha)
        ok = subprocess.run(['sh', GATES], cwd=self.repo).returncode == 0
        state = json.dumps({'state': 'success' if ok else 'failure', 'statuses': []})
        self.runs += 1
        return json.loads(self.gh('api', 'repos/%s/commits/%s/status' % (FIXTURE['slug'], sha), GH_STATUS=state))['state'] == 'success'

    def rebase(self, sha, tip):
        self.git('checkout', '-q', '--detach', sha)
        self.git('rebase', '-q', tip)
        return self.git('rev-parse', 'HEAD')

    def merge(self, sha):
        self.git('push', '-q', self.origin, '%s:refs/heads/next' % sha)


def stand_in_first(env):
    """Whether the gh that env's PATH finds is the stub, in the first PATH entry (read while its folder exists)."""
    path = env.get('PATH', '')
    found = shutil.which('gh', path=path)
    if found is None or os.path.dirname(found) != path.split(':')[0]:
        return False
    with open(found, errors='replace') as handle:
        return 'Stub gh' in handle.read()


def new_run(mode, depth):
    return {'stand_in': stand_in_first(os.environ), 'mode': mode, 'depth': depth, 'merged': [], 'ejected': [], 'merge_at_head': [], 'lead': {}, 'own': {}, 'ticks': 0,
            'runs': 0, 'env': {}}


def drive_baseline(world):
    """The deliveries merged one after the other: rebase if the tip moved, one gate run, then the merge or a rejection."""
    run, tip, tick = new_run('one at a time', None), world.base, 0
    run['env'] = dict(os.environ)  # the world's: pilot() patches it in
    for pr in world.order:
        sha, own = world.heads[pr], 0
        if tip != world.base:
            sha, own = world.rebase(sha, tip), 1
        tick, own = tick + 1, own + 1
        if world.gate_run(sha):
            world.merge(sha)
            tip, tick, own = sha, tick + 1, own + 1
            run['merged'].append(pr)
            run['merge_at_head'].append((pr, pr))
            run['lead'][pr], run['own'][pr] = tick, own
        else:
            run['ejected'].append(pr)
    run.update(ticks=tick, runs=world.runs)
    return run


def drive_queue(world, depth):
    """The same deliveries through merge_queue.py: the driver is the forge and the stages (rebase, gates, merge)."""
    config = {'attempts': world.attempts, 'target': 'next', 'depth': depth, 'timeout': 10 ** 6, 'slug': mq.PILOT_SLUG,
              'qualification': os.path.join(world.tmp, 'no-record.json'), 'gates': lambda tree: (setattr(world, 'runs', world.runs + 1), ['sh', GATES])[1]}
    run, queue_dir = new_run('queue depth %d' % depth, depth), os.path.join(world.attempts, 'merge-queue', 'next')
    ci, own, tick = {}, dict.fromkeys(world.order, 0), 0

    def q(argv, event=None):
        out = io.StringIO()
        code = mq.run(argv, config, out=out, stdin=io.StringIO(json.dumps(event)), now=lambda: 0)
        assert code == 0, (argv, out.getvalue())
        return handle(out.getvalue().splitlines())

    def entries():
        with open(os.path.join(queue_dir, 'state.json')) as handle:
            return [e for e in json.load(handle)['entries'] if not e.get('held')]

    def enqueue(pr):
        q(['enqueue', '--attempt', 'a-%d' % pr, '--pr', str(pr), '--head', world.heads[pr], '--base', world.tip(),
           '--at', str(world.order.index(pr) + 1)] + [x for p in world.paths[pr] for x in ('--path', p)])

    def handle(lines):
        for words in (line.split() for line in lines):
            pr = int(words[1]) if len(words) > 1 and words[1].isdigit() else None
            if words[0] == 'rebase':
                world.heads[pr], own[pr] = world.rebase(world.heads[pr], world.tip()), own[pr] + 1
                q(['step'], {'kind': 'rebased', 'pr': pr, 'exit': 0, 'head': world.heads[pr]})
            elif words[0] == 're-attest':
                enqueue(pr)
            elif words[0] == 'eject':
                run['ejected'].append(pr)
            elif words[0] == 'merge':
                run['merge_at_head'].append((pr, entries()[0]['pr']))
                world.merge(words[2])
                run['merged'].append(pr)
                run['lead'][pr], run['own'][pr] = tick, own[pr] + 1
                q(['step'], {'kind': 'merged', 'pr': pr, 'commit': words[2]})

    run['env'] = dict(os.environ)
    for pr in world.order:
        enqueue(pr)
    while entries() and tick < 60:
        tick += 1
        head, tip, done = entries()[0], world.tip(), {}
        if (head['pr'], head['head'], tip) in ci and not ci[(head['pr'], head['head'], tip)]:
            q(['step'], {'kind': 'failed', 'pr': head['pr'], 'exit': 5, 'line': 'gates failed'})
        elif (head['pr'], head['head'], tip) in ci:
            done = {'ci': {str(head['pr']): 'pass'}, 'admission': [[head['pr'], head['head'], tip]]}
        q(['step'], dict(kind='observe', tip=tip, now=tick, branch={str(p): s for p, s in world.heads.items()}, **done))
        if entries():
            head = entries()[0]
            key = (head['pr'], head['head'], tip)
            if head['phase'] == 'c' and head['base'] == tip and key not in ci:
                ci[key], own[head['pr']] = world.gate_run(head['head']), own[head['pr']] + 1
        if depth:
            q(['--worktree', world.repo, 'speculate'])
    run.update(ticks=tick, runs=world.runs)  # the speculative runs count through config['gates']
    return run


def faults(run, order, failing, rendered=None):
    """What a run breaks: merges out of arrival order, the failing entry merged, a merge outside the head, a number
    without its window, the stand-in not first on PATH, or a token in the environment."""
    broke = []
    if run['merged'] != [pr for pr in order if pr in run['merged']]:
        broke.append('merges out of arrival order')
    if failing in run['merged'] or failing not in run['ejected']:
        broke.append('the failing entry was merged or not ejected')
    if any(pr != head for pr, head in run['merge_at_head']):
        broke.append('a merge outside the queue head')
    broke += ['no window: ' + line for line in unwindowed(rendered or render([run]))]
    if not run['stand_in']:
        broke.append('the stand-in gh is not first on PATH')
    if any(run['env'].get(t) for t in mq.PILOT_TOKENS):
        broke.append('a forge token is in the environment')
    return broke


def metrics(run):
    lead = sum(run['lead'].values())
    return {'lead_time': lead, 'wait': lead - sum(run['own'].values()), 'reruns': run['runs'] - len(run['merged']) - len(run['ejected']),
            'ejections': len(run['ejected']), 'window': 'ticks 0-%d' % run['ticks']}


def render(runs):
    """One line per mode; every number carries its window."""
    rows = []
    for run in runs:
        m = metrics(run)
        rows.append('%s: lead time %d, wait %d, re-runs %d, ejections %d (window: %s, %d deliveries arriving at tick 0)'
                    % (run['mode'], m['lead_time'], m['wait'], m['reruns'], m['ejections'], m['window'], len(FIXTURE['deliveries'])))
    return rows


def unwindowed(lines):
    return [line for line in lines if any(c.isdigit() for c in line) and 'window: ticks 0-' not in line]


def verdicts(runs):
    base = metrics(runs[0])
    for r in runs[1:]:
        if sorted(r['merged']) != sorted(runs[0]['merged']):
            raise ValueError('%s merged %s, the baseline %s: no verdict' % (r['mode'], r['merged'], runs[0]['merged']))
    return ['%s: %s than the baseline on lead time (%d against %d, window: %s)'
            % (r['mode'], 'qualified, no worse' if metrics(r)['lead_time'] <= base['lead_time'] else 'FAILED, worse',
               metrics(r)['lead_time'], base['lead_time'], base['window']) for r in runs[1:]]


def pilot():
    """The baseline, then the queue at depth 0 and 1, each on its own disposable repository."""
    runs = []
    for mode in (None, 0, 1):
        tmp = tempfile.mkdtemp(prefix='queue-pilot.')
        try:
            world = World(tmp)
            with unittest.mock.patch.dict(os.environ, world.env, clear=True):  # the stand-in first, any incoming token scrubbed
                runs.append(drive_baseline(world) if mode is None else drive_queue(world, mode))
        finally:
            shutil.rmtree(tmp)
    return runs


def report():
    runs = pilot()
    for run in runs:
        broke = faults(run, [d['pr'] for d in FIXTURE['deliveries']], 10)
        if broke:
            raise AssertionError('%s: %s' % (run['mode'], '; '.join(broke)))
    return '\n'.join(render(runs) + verdicts(runs))


class PilotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = pilot()
        cls.order, cls.failing = [d['pr'] for d in FIXTURE['deliveries']], 10
        print('\n' + '\n'.join(render(cls.runs) + verdicts(cls.runs)))

    def test_every_mode_keeps_the_invariants(self):
        for run in self.runs:
            with self.subTest(run['mode']):
                self.assertEqual(faults(run, self.order, self.failing), [])
                self.assertEqual(run['merged'], [9, 11, 12])
                self.assertEqual(run['ejected'], [10])

    def test_every_reported_number_has_its_window(self):
        self.assertEqual(unwindowed(render(self.runs) + verdicts(self.runs)), [])

    def test_the_pilot_is_no_worse_than_the_baseline_and_a_worse_one_is_recorded_not_raised(self):
        self.assertTrue(all('qualified' in line for line in verdicts(self.runs)), verdicts(self.runs))
        worse = dict(self.runs[1], lead={9: 99}, own={9: 1})
        self.assertIn('FAILED', verdicts([self.runs[0], worse])[0])

    def test_a_stuck_queue_that_merged_fewer_deliveries_is_refused_not_qualified(self):
        stuck = dict(self.runs[1], merged=[9], lead={9: 1}, own={9: 1})
        with self.assertRaises(ValueError):
            verdicts([self.runs[0], stuck])

    def test_report_raises_when_a_run_breaks_an_invariant(self):
        broken = [self.runs[0], dict(self.runs[1], ejected=[]), self.runs[2]]
        with unittest.mock.patch.object(sys.modules[__name__], 'pilot', lambda: broken):
            with self.assertRaises(AssertionError):
                report()

    def test_the_speculative_depth_ejects_the_failing_entry_before_it_reaches_the_head(self):
        self.assertLess(metrics(self.runs[2])['lead_time'], metrics(self.runs[0])['lead_time'])

    def test_the_checks_fail_when_an_invariant_is_broken(self):
        run = self.runs[1]
        for name, change in (('order', {'merged': [11, 9, 12]}), ('merged failing', {'merged': [9, 10, 11, 12]}),
                             ('not ejected', {'ejected': []}), ('outside head', {'merge_at_head': [(9, 9), (11, 12)]}),
                             ('no stand-in', {'stand_in': stand_in_first({'PATH': '/usr/bin'})}),
                             ('token', {'env': dict(run['env'], GH_TOKEN='x')}),
                             ('window', {})):
            with self.subTest(name):
                shown = ['lead time 3'] if name == 'window' else None
                self.assertTrue(faults(dict(run, **change), self.order, self.failing, shown))

    def test_the_stand_in_is_first_on_path_and_the_environment_holds_no_token(self):
        for run in self.runs:
            self.assertFalse(any(run['env'].get(t) for t in mq.PILOT_TOKENS))
            self.assertTrue(run['stand_in'])
            self.assertTrue(run['env']['PATH'].split(':')[0].endswith('/bin'))


if __name__ == '__main__':
    print(report()) if '--report' in sys.argv else unittest.main()
