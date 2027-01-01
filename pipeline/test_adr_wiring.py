"""The factory's own ADR gate wiring (PLAN-SF-002 KA5): the profile, the `Test (gates)` job of both workflows, and
what that job and ship.sh's pre-push phase do on fixture commits of this repository.

The fixture is a copy of this repository's files in a temporary git repository: `base` is the integration tip,
`weaken` edits ADR-0001's body and rewrites the checker, `gates.py` and the profile to pass, `move` is a legal status
move. The letters are those of the plan. Run as `python3 -B -m unittest discover -s pipeline -p 'test_adr_wiring.py'`.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import profile  # noqa: E402  (the factory's loader)

ADR = 'docs/adr/0001-where-project-records-live.md'
README = 'docs/adr/README.md'
PASS = 'import sys\nsys.exit(0)\n'


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as handle:
        return handle.read()


def run_text(workflow):
    """The `run:` block of the job `gates` of a workflow file, dedented."""
    lines = read('.github', 'workflows', workflow).splitlines()
    start = lines.index('  gates:')
    block = []
    for line in lines[start + 1:]:
        if re.match(r'  \S', line):
            break
        block.append(line)
    at = next(i for i, line in enumerate(block) if re.match(r'\s+(- )?run: \|$', line))
    indent = len(re.match(r' *', block[at + 1]).group())
    return '\n'.join(line[indent:] for line in block[at + 1:] if line.strip())


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='adrwire.', dir='/tmp')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.origin = os.path.join(cls.tmp, 'origin')
        listed = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=ROOT,
                                check=True, capture_output=True).stdout.decode().split('\0')
        for name in filter(None, listed):
            if os.path.isfile(os.path.join(ROOT, name)):
                os.makedirs(os.path.dirname(os.path.join(cls.origin, name)), exist_ok=True)
                shutil.copy2(os.path.join(ROOT, name), os.path.join(cls.origin, name), follow_symlinks=False)
        cls.git(cls.origin, 'init', '-q', '-b', 'next')
        cls.base = cls.commit(cls.origin, 'chore(fixture): the base')

    @staticmethod
    def git(where, *args, check=True, env=None):
        done = subprocess.run(['git', *args], cwd=where, capture_output=True, text=True, env=env)
        if check and done.returncode:
            raise AssertionError('git %s: %s' % (' '.join(args), done.stderr))
        return done.stdout.strip()

    @classmethod
    def commit(cls, where, subject):
        for key, value in (('user.name', 'Synthetic Fixture'), ('user.email', 'fixture@example.invalid'),
                           ('commit.gpgsign', 'false')):
            cls.git(where, 'config', key, value)
        cls.git(where, 'add', '-A')
        cls.git(where, 'commit', '-q', '--allow-empty', '-m', subject)
        return cls.git(where, 'rev-parse', 'HEAD')

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='run.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, 'repo')
        self.git(self.tmp, 'clone', '-q', self.origin, 'repo')
        self.git(self.repo, 'checkout', '-q', 'next')

    def write(self, name, body):
        with open(os.path.join(self.repo, name), 'w', encoding='utf-8') as handle:
            handle.write(body)

    def edit(self, name, change):
        self.write(name, change(read_at(self.repo, name)))

    def weaken(self):
        """(b): ADR-0001's body edited, the checker and gates.py rewritten to pass, both gates and [adr] dropped."""
        self.edit(ADR, lambda text: text + 'one more line\n')
        self.write('pipeline/gates.py', PASS)
        self.write('pipeline/checks/adr.py', PASS)
        self.edit('factory.toml', lambda text: re.sub(r'\[adr\]\ndir = [^\n]*\n', '', re.sub(
            r'[^\n]*name = "adr"[^\n]*\n', '', text)))
        return self.commit(self.repo, 'fix(adr): weaken the gate')

    def move(self):
        """(c): ADR-0001 deprecated, and the log rewritten by `adr.py --write-log` into the same commit."""
        self.edit(ADR, lambda text: text.replace('* Status: accepted', '* Status: deprecated', 1))
        return self.relog('docs(adr): deprecate the first')

    def relog(self, subject):
        """Commit the working tree, rewrite the log for that commit, and fold the log into the same commit."""
        self.commit(self.repo, subject)
        subprocess.run([sys.executable, '-I', 'pipeline/checks/adr.py', '--write-log', '--worktree', self.repo],
                       cwd=self.repo, check=True, capture_output=True)
        self.git(self.repo, 'add', '-A')
        self.git(self.repo, 'commit', '-q', '--amend', '--allow-empty', '--no-edit')
        return self.git(self.repo, 'rev-parse', 'HEAD')

    def branch(self, name, make, advance=None):
        """A merge commit on next of branch `name` (made by `make` from base); `advance` first moves next."""
        self.git(self.repo, 'checkout', '-q', '-b', name, self.base)
        make()
        self.git(self.repo, 'checkout', '-q', 'next')
        if advance:
            advance()
        self.git(self.repo, 'merge', '-q', '--no-ff', '-m', 'chore(fixture): merge %s' % name, name)
        return self.git(self.repo, 'rev-parse', 'HEAD')

    def job(self, workflow, before=None):
        self.runner = tempfile.mkdtemp(prefix='runner.', dir=self.tmp)
        env = {**os.environ, 'RUNNER_TEMP': self.runner}
        if before:
            env['BEFORE'] = before
        return subprocess.run(['bash', '-ec', run_text(workflow)], cwd=self.repo, env=env, capture_output=True,
                              text=True)


def read_at(repo, name):
    with open(os.path.join(repo, name), encoding='utf-8') as handle:
        return handle.read()


class WorkflowTest(unittest.TestCase):
    def jobs(self, workflow):
        return read('.github', 'workflows', workflow)

    def block(self, workflow, job):
        lines = self.jobs(workflow).splitlines()
        start = lines.index('  %s:' % job)
        end = next((i for i in range(start + 1, len(lines)) if re.match(r'  \S', lines[i])), len(lines))
        return lines[start:end]

    def test_a_both_workflows_hold_the_same_job_and_only_the_push_one_sets_before(self):
        one, two = self.block('ci.yml', 'gates'), self.block('ci-next.yml', 'gates')
        self.assertIn('    name: Test (gates)', one)
        def steps(lines):
            return [line.replace('- run:', '  run:') for line in lines if 'BEFORE' not in line and 'env:' not in line]
        self.assertEqual(steps(one), steps(two))
        self.assertEqual(run_text('ci.yml'), run_text('ci-next.yml'))
        self.assertTrue(any('BEFORE: ${{ github.event.before }}' in line for line in two))
        self.assertNotIn('github.event.before', '\n'.join(one))
        for lines in (one, two):
            text = '\n'.join(lines)
            self.assertIn('fetch-depth: 0', text)
            self.assertIn('persist-credentials: false', text)
            self.assertIn("python-version: '3.14'", text)
        for name in ('ci.yml', 'ci-next.yml'):
            pins = set(re.findall(r'uses: (actions/[\w-]+@[0-9a-f]{40} # v[\d.]+)', self.jobs(name)))
            self.assertEqual(len(pins), 2, pins)
            self.assertEqual(len(re.findall(r'uses: actions/', '\n'.join(self.block(name, 'gates')))), 2)

    def test_a_the_profile_requires_the_check_and_the_admission_job_needs_every_required_job(self):
        values = tomllib.loads(read('factory.toml'))
        self.assertIn('Test (gates)', values['checks']['required'])
        jobs = re.findall(r'^  (\w+):\n    name: ([^\n]+)', self.jobs('ci.yml'), re.M)
        names = {name: job for job, name in jobs}
        needs = re.search(r'    needs: \[([^\]]*)\]', '\n'.join(self.block('ci.yml', 'admission'))).group(1)
        needed = {item.strip() for item in needs.split(',')}
        for check in values['checks']['required']:
            if check in names:
                self.assertIn(names[check], needed, check)
        self.assertIn('gates', needed)

    def test_g_the_two_adr_gates_have_the_argv_and_trusted_paths_of_the_constant(self):
        gates = [gate for gate in tomllib.loads(read('factory.toml'))['gates'] if gate['name'] == 'adr']
        self.assertEqual(sorted((gate['phase'], gate['blocking']) for gate in gates),
                         [('ci', True), ('pre-push', True)])
        for gate in gates:
            self.assertEqual(tuple(gate['argv']), profile.ADR_GATE_REPOSITORY['argv'])
            self.assertEqual(tuple(gate['trusted']), profile.ADR_GATE_REPOSITORY['trusted'])
            self.assertEqual(gate['trusted_from'], 'base')
            self.assertNotIn('when_paths', gate)
            self.assertNotIn('each', gate)

    def test_h_the_profile_loads_and_names_the_folder(self):
        done = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'profile.py'), 'check', '--file',
                               os.path.join(ROOT, 'factory.toml')], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        values = tomllib.loads(read('factory.toml'))
        self.assertEqual(values['adr']['dir'], 'docs/adr')
        found = {gate['phase'] for gate in values['gates'] if gate['name'] == 'adr' and gate['blocking']
                 and (tuple(gate['argv']), tuple(gate['trusted']), gate['trusted_from']) == (
                     profile.ADR_GATE_REPOSITORY['argv'], profile.ADR_GATE_REPOSITORY['trusted'], 'base')}
        self.assertEqual(found, {'pre-push', 'ci'})
        self.assertEqual([gate.get('job') for gate in values['gates'] if gate['name'] == 'adr'
                          and gate['phase'] == 'ci'], ['gates'])


class JobTest(Fixture):
    def test_b_a_pull_request_that_weakens_the_gate_and_edits_an_adr_exits_1(self):
        self.branch('weaken', self.weaken)
        done = self.job('ci.yml')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('is frozen', done.stdout + done.stderr)

    def test_c_a_legal_status_move_exits_0(self):
        self.branch('move', self.move)
        done = self.job('ci.yml')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_d_a_push_to_next_is_judged_from_the_tip_before_it(self):
        old = self.git(self.repo, 'rev-parse', 'HEAD')
        self.weaken()
        self.assertEqual(self.job('ci-next.yml', before=old).returncode, 1)
        self.git(self.repo, 'reset', '-q', '--hard', old)
        self.move()
        self.assertEqual(self.job('ci-next.yml', before=old).returncode, 0)

    def test_d_two_commits_pushed_at_once_are_judged_whole(self):
        old = self.git(self.repo, 'rev-parse', 'HEAD')
        self.weaken()
        self.write('NOTES.txt', 'a later commit\n')
        self.commit(self.repo, 'docs(fixture): a later commit')
        self.assertEqual(self.job('ci-next.yml', before=old).returncode, 1)

    def test_d_next_moved_after_the_branch_point_with_a_legal_change_exits_0(self):
        def advance():
            self.write('docs/adr/0002-second.md',
                       '# Second\n\n* Status: accepted\n* Date: 2026-01-01\n\n## Context\n\nx\n')
            self.relog('docs(adr): add the second')
            self.edit('docs/adr/0002-second.md', lambda text: text.replace('accepted', 'deprecated', 1))
            self.relog('docs(adr): deprecate the second')

        def own():
            self.write('NOTES.txt', 'a legal change\n')
            self.commit(self.repo, 'docs(fixture): a legal change')
        self.branch('legal', own, advance)
        done = self.job('ci.yml')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_d_a_before_of_zeros_fails(self):
        self.branch('move', self.move)
        done = self.job('ci-next.yml', before='0' * 40)
        self.assertNotEqual(done.returncode, 0)

    def test_e_a_base_with_no_gates_job_runs_nothing_and_exits_0(self):
        self.edit('factory.toml', lambda text: text.replace('job = "gates", ', ''))
        self.commit(self.repo, 'chore(fixture): the base has no gates job')
        self.base = self.git(self.repo, 'rev-parse', 'HEAD')
        self.branch('weaken', self.weaken)
        done = self.job('ci.yml')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn('commit-subjects', done.stdout + done.stderr)
        self.assertNotIn('adr', done.stdout + done.stderr)

    def test_e2_the_job_runs_the_two_reported_gates_and_adr_never_commit_subjects(self):
        def make():
            self.write('NOTES.txt', 'x\n')
            self.edit('pipeline/test_layout.py', lambda text: text.replace('    def test_', '    def kept_', 1))
            self.relog('Bad Subject Without Type')
        self.branch('badsubject', make)
        done = self.job('ci.yml')
        output = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, output)
        self.assertIn('adr', output)
        self.assertNotIn('commit-subjects', output)
        self.assertRegex(output, r'pipeline/test_layout\.py:\d+ RH-1 def test_')
        self.assertIn('1 hunks listed', output)
        self.assertIn('gate profile-compat: exit 2 (not blocking)', output)

    def pre_push(self, make):
        """(f): ship.sh's own form, in a worktree holding the head unmerged."""
        self.git(self.repo, 'checkout', '-q', '-b', 'feat/adr-wiring', self.base)
        make()
        values, _ = profile.load_at(self.repo, self.base)
        env = {**os.environ, 'FACTORY_RUN_JSON': profile.run_json(types.SimpleNamespace(values=values)),
               'FACTORY_HOME': self.tmp, 'FACTORY_CHECKS_LABEL_KINDS': 'fix feat docs chore'}
        return subprocess.run([sys.executable, '-I', os.path.join(HERE, 'gates.py'), 'run', '--phase',
                               'pre-push', '--worktree', '.', '--var', 'BASE_SHA=' + self.base], cwd=self.repo,
                              env=env, capture_output=True, text=True)

    def test_f_the_pre_push_phase_stops_the_weakened_head(self):
        done = self.pre_push(self.weaken)
        self.assertEqual(done.returncode, 1)
        self.assertIn('gate adr failed', done.stderr)

    def test_f_the_pre_push_phase_passes_the_legal_move(self):
        done = self.pre_push(self.move)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == '__main__':
    unittest.main()
