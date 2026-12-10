"""gates.py run --phase P [--job J] [--msgfile F] --base SHA: the entry a project's git hooks and CI jobs call.

No `.factory` home, no FACTORY_RUN_JSON and no network: the profile is read from the commit SHA names (the
integration tip, never the working tree, never the change under review), through profile.py's own schema. Specs run
on a stub project: a temporary git repository whose factory.toml holds gates for each phase, and stub tools that
write what reached them to a log. What they fix:
  - a phase runs the profile's gates of that phase, in order, and nothing else (a ci job: that job's gates);
  - a failing blocking gate stops the run with exit 1; the message file and the commit's id and subject reach a
    gate as $FACTORY_MSGFILE, $FACTORY_COMMIT and $FACTORY_SUBJECT (`each = "commit"`: once per commit of BASE..HEAD);
  - the run fails closed: an unknown phase or job, a profile that is missing, invalid or not at that commit, a
    base that is not a commit id, a missing tool: none of these is a pass.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GATES = os.path.join(HERE, 'gates.py')
BLANK = os.path.join(HERE, 'testdata', 'blank-profile.toml')
RECORD = ['sh', '-c', 'echo "$0${1:+ $1}${2:+ $2}" >> "$GATE_LOG"']


def toml_gate(name, argv, phase, **fields):
    lines = ['[[gates]]', 'name = %s' % json.dumps(name), 'argv = %s' % json.dumps(argv),
             'phase = %s' % json.dumps(phase), 'blocking = %s' % json.dumps(fields.pop('blocking', True))]
    lines += ['%s = %s' % (key, json.dumps(value)) for key, value in fields.items()]
    return '\n'.join(lines) + '\n'


def recorder(name, phase, *words, **fields):
    return toml_gate(name, RECORD[:-1] + [RECORD[-1], name, *words], phase, **fields)


class Stub(unittest.TestCase):
    """A project: a repository with a remote, a profile committed as `self.base`, a home-less environment."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='hook-ci.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.wt = os.path.join(self.tmp, 'wt')
        self.log = os.path.join(self.tmp, 'gate.log')
        self.bin = os.path.join(self.tmp, 'bin')
        os.makedirs(self.bin)
        self.env = {'PATH': self.bin + os.pathsep + os.defpath + os.pathsep + os.path.dirname(shutil.which('git')),
                    'HOME': self.tmp, 'GATE_LOG': self.log, 'LC_ALL': 'C.UTF-8',
                    'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null'}
        self.git('init', '-q', '-b', 'trunk', self.wt, cwd=self.tmp)
        self.git('config', 'user.name', 't')
        self.git('config', 'user.email', 't@t')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('remote', 'add', 'origin', '/nonexistent/unreachable')  # no network: nothing may fetch

    def git(self, *args, cwd=None):
        done = subprocess.run(['git', *args], cwd=cwd or self.wt, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def profile(self, *gates):
        with open(BLANK, encoding='utf-8') as handle:
            text = handle.read().replace('gates = []', '', 1)
        return text + '\n' + ''.join(gates)

    def commit(self, subject, profile=None, name='factory.toml'):
        if profile is not None:
            with open(os.path.join(self.wt, name), 'w', encoding='utf-8') as handle:
                handle.write(profile)
        else:
            with open(os.path.join(self.wt, 'f'), 'a', encoding='utf-8') as handle:
                handle.write(subject + '\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', subject)
        return self.git('rev-parse', 'HEAD')

    def run_gates(self, *args, env=None, cwd=None):
        full = dict(self.env, **(env or {}))
        return subprocess.run([sys.executable, '-I', GATES, 'run', *args], cwd=cwd or self.wt, env=full,
                              capture_output=True, text=True, timeout=60)

    def logged(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding='utf-8') as handle:
            return handle.read().splitlines()


class PhaseTest(Stub):
    def setUp(self):
        super().setUp()
        self.base = self.commit('chore(config): profile', self.profile(
            recorder('pc', 'pre-commit'), recorder('cm', 'commit-msg'), recorder('pp1', 'pre-push'),
            recorder('pp2', 'pre-push'), recorder('pre', 'precheck'), recorder('lint', 'ci', job='lint'),
            recorder('unit', 'ci', job='unit'), recorder('lint2', 'ci', job='lint')))
        self.message = os.path.join(self.tmp, 'MSG')
        with open(self.message, 'w') as handle:
            handle.write('feat(x): a change\n')

    def phase(self, phase, *more):
        extra = ['--msgfile', self.message] if phase == 'commit-msg' else []
        return self.run_gates('--phase', phase, '--base', self.base, *extra, *more)

    def test_each_phase_runs_the_profile_s_gates_of_that_phase_and_nothing_else(self):
        for phase, names in (('pre-commit', ['pc']), ('commit-msg', ['cm']), ('pre-push', ['pp1', 'pp2']),
                             ('precheck', ['pre']), ('ci', ['lint', 'unit', 'lint2'])):
            with self.subTest(phase=phase):
                if os.path.exists(self.log):
                    os.remove(self.log)
                run = self.phase(phase)
                self.assertEqual((run.returncode, [line.split()[0] for line in self.logged()]), (0, names),
                                 run.stderr)

    def test_a_ci_job_runs_only_its_own_gates(self):
        run = self.phase('ci', '--job', 'lint')
        self.assertEqual((run.returncode, self.logged()), (0, ['lint', 'lint2']))

    def test_a_phase_the_profile_has_no_gate_for_runs_nothing_and_passes(self):
        self.base = self.commit('chore(config): fewer', self.profile(recorder('pp', 'pre-push')))
        run = self.phase('commit-msg')
        self.assertEqual((run.returncode, self.logged()), (0, []))

    def test_a_failing_blocking_gate_stops_the_run_with_a_non_zero_exit_and_names_it(self):
        self.base = self.commit('chore(config): failing', self.profile(
            toml_gate('bad', ['sh', '-c', 'exit 3'], 'pre-push'), recorder('after', 'pre-push')))
        run = self.phase('pre-push')
        self.assertEqual((run.returncode, self.logged(), 'gate bad failed (exit 3)' in run.stderr),
                         (1, [], True), run.stderr)

    def test_a_failing_gate_that_does_not_block_is_reported_and_the_run_goes_on(self):
        self.base = self.commit('chore(config): advisory', self.profile(
            toml_gate('soft', ['sh', '-c', 'exit 3'], 'pre-push', blocking=False), recorder('after', 'pre-push')))
        run = self.phase('pre-push')
        self.assertEqual((run.returncode, self.logged()), (0, ['after']))

    def test_the_message_file_reaches_the_gate_as_an_absolute_path(self):
        self.base = self.commit('chore(config): msg', self.profile(toml_gate(
            'subject', ['sh', '-c', 'echo "$0"; head -1 "$0"', '$FACTORY_MSGFILE'], 'commit-msg')))
        run = self.run_gates('--phase', 'commit-msg', '--base', self.base, '--msgfile', '../MSG', cwd=self.wt)
        self.assertEqual(run.stdout.splitlines(), [os.path.join(self.tmp, 'MSG'), 'feat(x): a change'])

    def test_a_commit_msg_gate_that_rejects_the_message_blocks_with_exit_1(self):
        self.base = self.commit('chore(config): msg', self.profile(toml_gate(
            'subject', ['sh', '-c', 'grep -q "^feat" "$0"', '$FACTORY_MSGFILE'], 'commit-msg')))
        with open(self.message, 'w') as handle:
            handle.write('whatever\n')
        run = self.phase('commit-msg')
        self.assertEqual((run.returncode, 'gate subject failed (exit 1)' in run.stderr), (1, True))

    def test_commit_msg_needs_a_message_file_and_no_other_phase_takes_one(self):
        missing = self.run_gates('--phase', 'commit-msg', '--base', self.base)
        extra = self.run_gates('--phase', 'pre-push', '--base', self.base, '--msgfile', self.message)
        nofile = self.run_gates('--phase', 'commit-msg', '--base', self.base, '--msgfile', self.message + '.x')
        self.assertEqual((missing.returncode, extra.returncode, nofile.returncode, self.logged()), (2, 2, 2, []))

    def test_the_gate_cannot_name_the_message_file_outside_the_commit_msg_phase(self):
        self.base = self.commit('chore(config): msg', self.profile(toml_gate(
            'wrong', ['echo', '$FACTORY_MSGFILE'], 'pre-push')))
        run = self.phase('pre-push')
        self.assertEqual((run.returncode, 'FACTORY_MSGFILE is not bound' in run.stderr), (4, True))

    def test_a_job_is_only_for_ci_and_an_unknown_job_is_refused(self):
        other = self.phase('pre-push', '--job', 'lint')
        unknown = self.phase('ci', '--job', 'nope')
        self.assertEqual((other.returncode, unknown.returncode, self.logged()), (2, 2, []))
        self.assertIn('no ci gate with job nope', unknown.stderr)


class CommitGateTest(Stub):
    def setUp(self):
        super().setUp()
        self.record = toml_gate('subject', ['sh', '-c', 'echo "$0|$1" >> "$GATE_LOG"; case "$1" in bad*) exit 1;; esac',
                                            '$FACTORY_COMMIT', '$FACTORY_SUBJECT'], 'pre-push', each='commit')
        self.base = self.commit('chore(config): profile', self.profile(self.record))

    def test_the_gate_runs_once_per_commit_of_the_range_in_order_with_its_id_and_subject(self):
        first = self.commit('feat(a): one')
        second = self.commit('fix(b): two; `touch pwned` $(id)')
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, self.logged(), os.path.exists(os.path.join(self.wt, 'pwned'))),
                         (0, ['%s|feat(a): one' % first, '%s|fix(b): two; `touch pwned` $(id)' % second], False))

    def test_a_commit_the_gate_rejects_blocks_and_is_named(self):
        self.commit('feat(a): one')
        bad = self.commit('bad subject')
        self.commit('feat(c): three')
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, len(self.logged()), bad[:12] in run.stderr), (1, 2, True), run.stderr)

    def test_no_commit_in_the_range_means_the_gate_has_nothing_to_check(self):
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, self.logged()), (0, []))

    def test_a_per_commit_gate_is_not_for_commit_msg_or_pre_commit(self):
        for phase in ('commit-msg', 'pre-commit'):
            with self.subTest(phase=phase):
                self.base = self.commit('chore(config): bad ' + phase, self.profile(
                    toml_gate('x', ['true'], phase, each='commit')))
                message = os.path.join(self.tmp, 'MSG')
                with open(message, 'w') as handle:
                    handle.write('feat(x): y\n')
                run = self.run_gates('--phase', phase, '--base', self.base, *(
                    ['--msgfile', message] if phase == 'commit-msg' else []))
                self.assertEqual(run.returncode, 4, run.stderr)

    def test_the_commit_variables_are_not_bound_for_a_gate_that_is_not_per_commit(self):
        self.base = self.commit('chore(config): once', self.profile(toml_gate('x', ['echo', '$FACTORY_COMMIT'],
                                                                                 'pre-push')))
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, 'FACTORY_COMMIT is not bound' in run.stderr), (4, True))

    def test_the_range_is_listed_before_any_gate_runs_a_refusal_runs_none(self):
        self.commit('feat(a): one')
        self.base_bad = self.commit('chore(config): refuse', self.profile(
            recorder('first', 'pre-push'), toml_gate('x', ['echo', '$FACTORY_NOPE'], 'pre-push', each='commit')))
        run = self.run_gates('--phase', 'pre-push', '--base', self.base_bad)
        self.assertEqual((run.returncode, self.logged()), (4, []))


class ProfileSourceTest(Stub):
    """Where the profile comes from: the commit named, through the schema, home-less and offline."""

    def test_the_profile_is_the_commit_named_never_the_working_tree_nor_a_later_commit(self):
        self.base = self.commit('chore(config): profile', self.profile(recorder('good', 'pre-push')))
        self.commit('chore(config): later', self.profile(recorder('later', 'pre-push')))
        with open(os.path.join(self.wt, 'factory.toml'), 'w') as handle:
            handle.write(self.profile(recorder('edited', 'pre-push')))
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, self.logged()), (0, ['good']))

    def test_no_home_no_run_json_and_no_network_are_needed(self):
        self.base = self.commit('chore(config): profile', self.profile(recorder('good', 'ci')))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, '.factory')))
        run = self.run_gates('--phase', 'ci', '--base', self.base)
        self.assertEqual((run.returncode, self.logged()), (0, ['good']))  # origin is unreachable: nothing fetched

    def test_the_tool_s_paths_are_bound_from_that_profile(self):
        self.base = self.commit('chore(config): profile', self.profile(
            toml_gate('p', ['echo', '$FACTORY_TOOLS|$FACTORY_REMOTE|$FACTORY_BASE_SHA'], 'ci')))
        run = self.run_gates('--phase', 'ci', '--base', self.base)
        self.assertEqual(run.stdout, '%s/.cache/factory|origin|%s\n' % (self.tmp, self.base))

    def test_an_unknown_phase_is_refused(self):
        self.base = self.commit('chore(config): profile', self.profile(recorder('good', 'pre-push')))
        run = self.run_gates('--phase', 'post-merge', '--base', self.base)
        self.assertEqual((run.returncode, self.logged()), (2, []))

    def test_a_base_that_is_not_a_commit_id_is_refused(self):
        self.commit('chore(config): profile', self.profile(recorder('good', 'pre-push')))
        for base in ('HEAD', 'trunk', 'refs/heads/trunk', '--help', self.git('rev-parse', 'HEAD')[:12], 'F' * 40):
            with self.subTest(base=base):
                run = self.run_gates('--phase', 'pre-push', '--base', base)
                self.assertEqual((run.returncode, self.logged()), (2, []))

    def test_a_base_that_is_not_in_the_repository_is_refused(self):
        run = self.run_gates('--phase', 'pre-push', '--base', 'a' * 40)
        self.assertEqual((run.returncode, self.logged()), (4, []))

    def test_an_empty_base_job_or_msgfile_is_never_read_as_not_given(self):
        base = self.commit('chore(config): profile', self.profile(recorder('good', 'ci', job='a')))
        env = {'FACTORY_RUN_JSON': json.dumps({'gates': [], 'commands': {}})}
        for args, extra in ((['--phase', 'ci', '--base', ''], env), (['--phase', 'ci', '--base', base, '--job', ''], None),
                            (['--phase', 'pre-push', '--base', base, '--msgfile', ''], None),
                            (['--phase', 'pre-push', '--base', base, '--worktree', ''], None)):
            with self.subTest(args=args):
                self.assertEqual((self.run_gates(*args, env=extra).returncode, self.logged()), (2, []))

    def test_a_commit_with_no_profile_is_refused_not_passed(self):
        base = self.commit('chore(config): nothing')
        run = self.run_gates('--phase', 'pre-push', '--base', base)
        self.assertEqual((run.returncode, 'has no factory.toml' in run.stderr), (4, True), run.stderr)

    def test_a_profile_that_is_not_valid_is_refused_and_nothing_runs(self):
        for text in ('this is = not [ toml', self.profile(recorder('a', 'pre-push')).replace('schema = "factory-profile-v1"',
                                                                                          'schema = "other"'),
                     self.profile(toml_gate('a', ['true'], 'deploy')),
                     self.profile(toml_gate('a', ['true'], 'pre-push', job='x'))):
            with self.subTest(text=text[:40]):
                base = self.commit('chore(config): invalid', text)
                run = self.run_gates('--phase', 'pre-push', '--base', base)
                self.assertEqual((run.returncode, self.logged()), (4, []), run.stderr)

    def test_the_commits_profile_wins_over_an_inherited_run_profile(self):
        base = self.commit('chore(config): profile', self.profile(recorder('good', 'pre-push')))
        run = self.run_gates('--phase', 'pre-push', '--base', base,
                             env={'FACTORY_RUN_JSON': json.dumps({'gates': [], 'commands': {}})})
        self.assertEqual((run.returncode, self.logged()), (0, ['good']), run.stderr)

    def test_a_garbage_inherited_run_profile_is_never_read_with_a_base(self):
        base = self.commit('chore(config): profile', self.profile(recorder('good', 'pre-push')))
        run = self.run_gates('--phase', 'pre-push', '--base', base, env={'FACTORY_RUN_JSON': 'not json'})
        self.assertEqual((run.returncode, self.logged()), (0, ['good']), run.stderr)

    def test_a_gate_never_sees_the_inherited_run_profile(self):
        probe = [sys.executable, '-c', 'import os, sys; sys.exit(7 if "FACTORY_RUN_JSON" in os.environ else 0)']
        base = self.commit('chore(config): profile', self.profile(toml_gate('probe', probe, 'pre-push')))
        run = self.run_gates('--phase', 'pre-push', '--base', base, env={'FACTORY_RUN_JSON': '{}'})
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_an_invalid_base_with_an_inherited_run_profile_is_still_refused(self):
        run = self.run_gates('--phase', 'pre-push', '--base', 'HEAD', env={'FACTORY_RUN_JSON': '{}'})
        self.assertEqual((run.returncode, self.logged()), (2, []))

    def test_no_base_and_no_run_profile_is_still_refused(self):
        run = self.run_gates('--phase', 'pre-push')
        self.assertEqual((run.returncode, self.logged()), (2, []))

    def test_a_gate_is_never_skipped_because_its_tool_is_missing(self):
        base = self.commit('chore(config): profile', self.profile(
            toml_gate('lint', ['no-such-linter-here', '--all'], 'ci'), recorder('after', 'ci')))
        run = self.run_gates('--phase', 'ci', '--base', base)
        self.assertEqual((run.returncode, self.logged(), 'gate lint failed (exit 127)' in run.stderr),
                         (1, [], True), run.stderr)

    def test_a_per_commit_gate_with_a_missing_tool_fails_on_the_first_commit(self):
        base = self.commit('chore(config): profile', self.profile(
            toml_gate('lint', ['no-such-linter-here'], 'pre-push', each='commit')))
        self.commit('feat(a): one')
        run = self.run_gates('--phase', 'pre-push', '--base', base)
        self.assertEqual((run.returncode, 'gate lint failed (exit 127)' in run.stderr), (1, True), run.stderr)

    def test_the_precheck_phase_still_runs_every_gate_and_reports_each(self):
        base = self.commit('chore(config): profile', self.profile(
            toml_gate('one', ['sh', '-c', 'echo bad; exit 2'], 'precheck'), recorder('two', 'precheck')))
        run = self.run_gates('--phase', 'precheck', '--base', base)
        self.assertEqual((run.returncode, run.stdout, self.logged()), (1, '== one\nbad\nFAILED (exit 2)\n== two\n',
                                                                      ['two']))


class ShapeTest(unittest.TestCase):
    """The schema: `job` and `each`, in profile.py (the contract page names them; test_project_contract)."""

    def check(self, *gates):
        with tempfile.TemporaryDirectory(prefix='hook-ci.', dir='/tmp') as folder:
            path = os.path.join(folder, 'factory.toml')
            with open(BLANK, encoding='utf-8') as handle:
                text = handle.read().replace('gates = []', '', 1)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(text + '\n' + ''.join(gates))
            return subprocess.run([sys.executable, '-I', os.path.join(HERE, 'profile.py'), 'check', '--file', path],
                                  capture_output=True, text=True)

    def test_a_ci_gate_may_name_a_job_and_a_pre_push_gate_may_be_per_commit(self):
        run = self.check(toml_gate('a', ['true'], 'ci', job='lint-1'), toml_gate('b', ['true'], 'ci', each='commit'),
                         toml_gate('c', ['true'], 'pre-push', each='commit'), toml_gate('d', ['true'], 'commit-msg'))
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_a_job_outside_ci_or_a_bad_job_or_a_bad_kind_is_refused(self):
        for gates in ((toml_gate('a', ['true'], 'pre-push', job='lint'),), (toml_gate('a', ['true'], 'ci', job='a b'),),
                      (toml_gate('a', ['true'], 'ci', each='file'),), (toml_gate('a', ['true'], 'commit-msg', each='commit'),),
                      (toml_gate('a', ['true'], 'pre-commit', each='commit'),)):
            with self.subTest(gate=gates[0].splitlines()[1:]):
                self.assertEqual(self.check(*gates).returncode, 4)


if __name__ == '__main__':
    unittest.main()
