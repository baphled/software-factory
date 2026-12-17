"""gates.py, the one runner of a profile's [[gates]] and [commands], on throwaway folders and no network.

`gates.py run --phase P --worktree W [--var NAME=VALUE...]` runs the gates of one phase; `gates.py command NAME
--worktree W [--var ...] [--capture FILE]` runs one of the commands. Both read the profile's gates and commands from
the FACTORY_RUN_JSON that profile.sh exports, expand $FACTORY_NAME in every argv word without a shell, and put a
gate's output through its fields (strip_colour, filter, output). What the specs fix:
  - the words of argv reach the program as written, one word each, whatever a value holds;
  - an unknown or unsafe name is a refusal (exit 4) before anything runs;
  - ship's phases stop at the first blocking failure (exit 1); precheck prints `== NAME`, runs every gate and says
    `FAILED (exit N)`;
  - timeout, on_timeout, on_error, log, when_paths and env behave as the profile's comments say.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

from test_hook_ci_phases import Stub, toml_gate

HERE = os.path.dirname(os.path.abspath(__file__))
GATES = os.path.join(HERE, 'gates.py')
FIELDS = {'blocking': True, 'timeout': 0, 'when_paths': [], 'env': {}, 'output': 'full', 'filter': '',
          'strip_colour': False, 'log': '', 'on_timeout': '', 'on_error': '', 'error_output': ''}


def gate(name, argv, phase='pre-push', **fields):
    return dict(FIELDS, name=name, argv=argv, phase=phase, **fields)


def command(argv, **fields):
    return dict({'output': 'full', 'filter': '', 'strip_colour': False, 'log': '', 'on_timeout': '',
                 'on_error': ''}, argv=argv, **fields)


def shell(script, *args):
    """A gate that is a fixed bash script, its arguments positional as the profile writes them."""
    return ['bash', '-c', script, *args]


class GatesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='gates-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.wt = os.path.join(self.tmp, 'wt')
        self.work = os.path.join(self.tmp, 'work')
        os.makedirs(self.wt)
        os.makedirs(self.work)

    def spec(self, gates=(), commands=None):
        return json.dumps({'gates': list(gates), 'commands': commands if commands is not None else {}})

    def gates(self, mode, *args, spec=None, env=None):
        full = {'PATH': os.defpath, 'HOME': self.tmp, 'LC_ALL': 'C.UTF-8', 'FACTORY_PATHS_WORK': self.work,
                'FACTORY_PATHS_TOOLS': '/opt/tools', 'FACTORY_REPOSITORY_REMOTE': 'origin',
                'FACTORY_RUN_JSON': spec if spec is not None else self.spec()}
        full.update(env or {})
        full = {key: value for key, value in full.items() if value is not None}
        return subprocess.run([sys.executable, '-I', GATES, mode, *args], env=full, capture_output=True, text=True,
                              timeout=60)

    def run_phase(self, gates, phase='pre-push', variables=(), env=None):
        args = ['--phase', phase, '--worktree', self.wt]
        for item in variables:
            args += ['--var', item]
        return self.gates('run', *args, spec=self.spec(gates), env=env)

    def one(self, item, **kwargs):
        return self.run_phase([item], **kwargs)

    def git(self, *args):
        return subprocess.run(['git', '-C', self.wt, '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def stub(self, name, body):
        """A program first on PATH: its folder, as the PATH a run is given."""
        folder = os.path.join(self.tmp, 'bin')
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, 'w') as handle:
            handle.write('#!/bin/sh\n' + body)
        os.chmod(path, 0o755)
        return {'PATH': folder + os.pathsep + os.defpath}


class ExpansionTest(GatesTest):
    def test_a_variable_is_expanded_into_one_word_without_a_shell(self):
        item = gate('probe', ['python3', '-c', 'import sys; print(repr(sys.argv[1:]))', 'a $FACTORY_VALUE b'])
        run = self.one(item, variables=['VALUE=x; touch pwned `id` $(id)'])
        self.assertEqual((run.returncode, run.stdout, os.path.exists(os.path.join(self.wt, 'pwned'))),
                         (0, "['a x; touch pwned `id` $(id) b']\n", False))

    def test_a_bash_gate_gets_its_arguments_positionally_as_the_profile_wrote_them(self):
        item = gate('lint', shell('echo "$0|$1|$FACTORY_BASE_SHA"', '$FACTORY_TOOLS/bin/lint', '$FACTORY_BASE_SHA'))
        run = self.one(item, variables=['BASE_SHA=abc'])
        self.assertEqual(run.stdout, '/opt/tools/bin/lint|abc|\n')  # the script text itself is left to bash

    def test_no_combined_c_form_of_a_shell_is_expanded(self):
        # Unquoted on purpose: were the runner to expand it, the script would read `echo q;touch pwn; ...`.
        for argv in (['bash', '-lc'], ['sh', '-ec'], ['bash', '-efc'], ['zsh', '-c'], ['env', 'bash', '-lc'],
                     ['/usr/bin/env', '-u', 'FOO', 'bash', '-o', 'pipefail', '-c'], ['env', 'FOO=1', 'sh', '-fc']):
            with self.subTest(argv=argv):
                if any(shutil.which(word) is None for word in argv if word in ('bash', 'sh', 'zsh')):
                    continue  # that shell is not installed here (GitHub's runner has no zsh)
                item = gate('inj', argv + ['echo $FACTORY_BRANCH; echo "$0"', 'p'])
                run = self.one(item, variables=['BRANCH=q;touch pwn'])
                self.assertEqual((run.stdout.splitlines()[-1:], os.path.exists(os.path.join(self.wt, 'pwn'))),
                                 (['p'], False))

    def test_a_value_that_holds_a_variable_name_is_not_expanded_again(self):
        item = gate('probe', ['echo', '$FACTORY_ONE'])
        run = self.one(item, variables=['ONE=$FACTORY_TWO', 'TWO=nope'])
        self.assertEqual(run.stdout, '$FACTORY_TWO\n')

    def test_an_unknown_variable_is_refused_before_anything_runs(self):
        run = self.run_phase([gate('first', ['touch', 'ran']), gate('second', ['echo', '$FACTORY_NOPE'])])
        self.assertEqual((run.returncode, os.path.exists(os.path.join(self.wt, 'ran'))), (4, False))

    def test_the_refusal_names_the_gate_and_the_variable(self):
        run = self.one(gate('second', ['echo', '$FACTORY_NOPE']))
        self.assertIn('gate second: FACTORY_NOPE is not bound', run.stderr)

    def test_the_tools_folder_is_bound_from_the_loaded_profile(self):
        run = self.one(gate('probe', ['echo', '$FACTORY_TOOLS|$FACTORY_REMOTE|$FACTORY_WORK']))
        self.assertEqual(run.stdout, '/opt/tools|origin|%s\n' % self.work)

    def test_a_variable_given_twice_is_refused(self):
        run = self.one(gate('probe', ['echo']), variables=['A=1', 'A=2'])
        self.assertEqual(run.returncode, 2)

    def test_a_variable_name_that_is_not_one_is_refused(self):
        run = self.one(gate('probe', ['echo']), variables=['bad name=1'])
        self.assertEqual(run.returncode, 2)

    def test_a_gate_env_table_is_expanded_and_set_for_that_gate_only(self):
        item = gate('probe', shell('echo "$MINE"; echo "${OTHER:-unset}"'), env={'MINE': 'v-$FACTORY_BASE_SHA'})
        run = self.run_phase([item, gate('next', shell('echo "${MINE:-unset}"'))], variables=['BASE_SHA=abc'])
        self.assertEqual(run.stdout, 'v-abc\nunset\nunset\n')

    def test_an_empty_argv_is_refused(self):
        self.assertEqual(self.one(gate('probe', [])).returncode, 4)

    def test_a_missing_run_spec_is_a_usage_error(self):
        run = self.gates('run', '--phase', 'pre-push', '--worktree', self.wt, env={'FACTORY_RUN_JSON': None})
        self.assertEqual((run.returncode, 'FACTORY_RUN_JSON' in run.stderr), (2, True))

    def test_a_missing_program_is_a_failure_with_bash_s_exit_status(self):
        run = self.one(gate('probe', ['no-such-program-here']))
        self.assertEqual((run.returncode, 'gate probe failed (exit 127)' in run.stderr), (1, True))


class RepositoryVariablesTest(GatesTest):
    """git exports GIT_DIR and GIT_PREFIX to a hook; a gate must not inherit them, or a test that runs git in its own
    temporary folder acts on the repository the hook runs for (2026-12-11: a fixture identity written into a real
    repository's config)."""

    LEAKED = {'GIT_DIR': '/elsewhere/.git', 'GIT_WORK_TREE': '/elsewhere', 'GIT_INDEX_FILE': '/elsewhere/index',
              'GIT_PREFIX': 'sub/', 'GIT_COMMON_DIR': '/elsewhere/.git', 'GIT_OBJECT_DIRECTORY': '/elsewhere/objects'}

    def test_a_gate_sees_none_of_git_s_repository_variables(self):
        run = self.one(gate('probe', shell('env | grep -E "^GIT_(DIR|WORK_TREE|INDEX_FILE|PREFIX|COMMON_DIR|'
                                           'OBJECT_DIRECTORY)=" || echo none')), env=self.LEAKED)
        self.assertEqual(run.stdout, 'none\n')

    def test_a_gate_still_finds_the_repository_from_its_folder(self):
        self.git('init', '-q')
        run = self.one(gate('probe', shell('git rev-parse --show-toplevel')), env=self.LEAKED)
        self.assertEqual(run.stdout.strip(), os.path.realpath(self.wt))

    def test_other_git_variables_are_kept(self):
        run = self.one(gate('probe', shell('echo "$GIT_SSH_COMMAND"')), env=dict(self.LEAKED, GIT_SSH_COMMAND='ssh -v'))
        self.assertEqual(run.stdout, 'ssh -v\n')


class MalformedSpecTest(GatesTest):
    """The spec comes from the environment: what the loader never writes is still no traceback."""

    def spec_run(self, text):
        return self.gates('run', '--phase', 'pre-push', '--worktree', self.wt, spec=text)

    def test_text_that_is_not_json_is_a_usage_error(self):
        self.assertEqual(self.spec_run('{not json').returncode, 2)

    def test_json_without_gates_and_commands_is_a_usage_error(self):
        self.assertEqual(self.spec_run('{"gates": 1}').returncode, 2)

    def test_a_gate_without_a_known_phase_is_a_usage_error(self):
        self.assertEqual(self.spec_run('{"gates": [{"name": "a", "phase": "later", "argv": ["true"]}], '
                                       '"commands": {}}').returncode, 2)

    def test_an_argv_that_is_not_a_list_of_strings_is_refused(self):
        self.assertEqual(self.one(dict(gate('a', ['true']), argv=['echo', 1])).returncode, 4)

    def test_an_output_form_the_schema_does_not_allow_is_refused(self):
        self.assertEqual(self.one(gate('a', ['true'], output='tail:x')).returncode, 4)

    def test_a_filter_that_is_not_a_regular_expression_is_refused_before_anything_runs(self):
        run = self.run_phase([gate('a', ['touch', 'ran']), gate('b', ['true'], filter='(')])
        self.assertEqual((run.returncode, os.path.exists(os.path.join(self.wt, 'ran'))), (4, False))

    def test_an_env_value_a_program_cannot_be_given_is_a_failure_not_a_traceback(self):
        run = self.one(gate('a', ['true'], env={'A': 'x\0y'}))
        self.assertEqual((run.returncode, 'Traceback' in run.stderr, 'exit 126' in run.stderr), (1, False, True))


class OutputTest(GatesTest):
    def lines(self, **fields):
        item = gate('probe', shell('printf "%s\\n" one two three four five six'), **fields)
        return self.one(item).stdout

    def test_full_prints_every_line(self):
        self.assertEqual(self.lines(), 'one\ntwo\nthree\nfour\nfive\nsix\n')

    def test_tail_prints_the_last_lines(self):
        self.assertEqual(self.lines(output='tail:2'), 'five\nsix\n')

    def test_head_prints_the_first_lines(self):
        self.assertEqual(self.lines(output='head:2'), 'one\ntwo\n')

    def test_quiet_prints_nothing(self):
        self.assertEqual(self.lines(output='quiet'), '')

    def test_the_filter_keeps_the_lines_that_match_before_tail_counts(self):
        self.assertEqual(self.lines(filter='^(t|s)', output='tail:2'), 'three\nsix\n')

    def test_the_filter_is_a_search_in_each_line_and_not_in_the_whole_text(self):
        self.assertEqual(self.lines(filter='^f'), 'four\nfive\n')

    def test_a_lookahead_filter_keeps_the_lines_a_negative_start_lets_through(self):
        pushes = shell('printf "%s\\n" "PASS ok" "ok x" " ! [rejected] a -> b" "error: failed" "OK ->"')
        item = gate('probe', pushes, filter='^(?!(?:PASS|OK|ok)).*(?:qualified|rejected|rror|->|FAIL)')
        self.assertEqual(self.one(item).stdout, ' ! [rejected] a -> b\nerror: failed\n')

    def test_colour_is_stripped_before_the_filter_looks(self):
        coloured = shell('printf "\\033[31ma.go:1\\033[0m: bad\\nplain\\n"')
        item = gate('probe', coloured, strip_colour=True, filter='^[a-z].*\\.go:[0-9]+')
        self.assertEqual(self.one(item).stdout, 'a.go:1: bad\n')

    def test_a_great_deal_of_output_is_reduced_to_the_lines_asked_for(self):
        item = gate('probe', shell('yes line | head -n 400000; echo last'), output='tail:2')
        self.assertEqual(self.one(item).stdout, 'line\nlast\n')

    def test_the_error_stream_is_part_of_the_output(self):
        self.assertEqual(self.one(gate('probe', shell('echo err >&2'))).stdout, 'err\n')

    def test_bytes_that_are_not_text_do_not_stop_the_gate(self):
        item = gate('probe', shell('printf "ok\\n\\xff\\xfe\\n"'), filter='^ok')
        run = self.one(item)
        self.assertEqual((run.returncode, run.stdout), (0, 'ok\n'))

    def test_the_output_of_a_failed_gate_is_printed_before_it_fails(self):
        run = self.one(gate('probe', shell('echo "x.go:1: bad"; exit 3'), output='tail:1'))
        self.assertEqual((run.returncode, run.stdout), (1, 'x.go:1: bad\n'))


class PhaseTest(GatesTest):
    def ran(self, name):
        return os.path.exists(os.path.join(self.wt, name))

    def test_only_the_gates_of_the_phase_run_in_the_order_written(self):
        run = self.run_phase([gate('a', ['echo', 'a']), gate('b', ['echo', 'b'], phase='precheck'),
                              gate('c', ['echo', 'c'], phase='pre-commit'), gate('d', ['echo', 'd'])])
        self.assertEqual(run.stdout, 'a\nd\n')

    def test_no_gate_for_the_phase_runs_nothing_and_succeeds(self):
        run = self.run_phase([gate('b', ['touch', 'ran'], phase='precheck')])
        self.assertEqual((run.returncode, run.stdout, self.ran('ran')), (0, '', False))

    def test_a_profile_with_no_gates_succeeds(self):
        run = self.gates('run', '--phase', 'precheck', '--worktree', self.wt, spec=self.spec())
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, '', ''))

    def test_a_blocking_failure_stops_the_phase_at_once(self):
        run = self.run_phase([gate('a', ['false']), gate('b', ['touch', 'ran'])])
        self.assertEqual((run.returncode, self.ran('ran')), (1, False))

    def test_the_failure_is_named_on_the_error_stream(self):
        run = self.run_phase([gate('docs', shell('exit 7'))])
        self.assertEqual((run.stdout, run.stderr), ('', 'gate docs failed (exit 7)\n'))

    def test_a_failure_that_does_not_block_is_reported_and_the_phase_goes_on(self):
        run = self.run_phase([gate('a', shell('exit 5'), blocking=False), gate('b', ['echo', 'b'])])
        self.assertEqual((run.returncode, run.stdout), (0, 'gate a: exit 5 (not blocking)\nb\n'))

    def test_precheck_prints_each_name_runs_every_gate_and_says_when_one_failed(self):
        run = self.run_phase([gate('code', ['echo', 'ok'], phase='precheck', output='tail:4'),
                              gate('test', shell('echo bad; exit 2'), phase='precheck'),
                              gate('lint', ['echo', '0 issues.'], phase='precheck')], phase='precheck')
        self.assertEqual((run.returncode, run.stdout),
                         (1, '== code\nok\n== test\nbad\nFAILED (exit 2)\n== lint\n0 issues.\n'))

    def test_precheck_says_nothing_extra_when_every_gate_passes(self):
        run = self.run_phase([gate('code', ['echo', 'ok'], phase='precheck')], phase='precheck')
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, '== code\nok\n', ''))

    def test_a_gate_that_is_reported_not_required_says_so_in_its_header(self):
        run = self.run_phase([gate('security', ['echo', 'New findings: 0'], phase='precheck', blocking=False)],
                             phase='precheck')
        self.assertEqual(run.stdout, '== security (reported, not required)\nNew findings: 0\n')

    def test_the_gates_run_in_the_worktree_given(self):
        run = self.one(gate('where', ['pwd']))
        self.assertEqual(os.path.realpath(run.stdout.strip()), os.path.realpath(self.wt))

    def test_a_gate_does_not_read_the_standard_input_of_the_caller(self):
        item = gate('read', shell('cat; echo done'))
        run = subprocess.run([sys.executable, '-I', GATES, 'run', '--phase', 'pre-push', '--worktree', self.wt],
                             input='from the caller', capture_output=True, text=True, timeout=30,
                             env={'PATH': os.defpath, 'FACTORY_PATHS_WORK': self.work,
                                  'FACTORY_RUN_JSON': self.spec([item])})
        self.assertEqual(run.stdout, 'done\n')

    def test_an_unknown_phase_is_a_usage_error(self):
        self.assertEqual(self.run_phase([], phase='post-merge').returncode, 2)


class TimeoutAndErrorTest(GatesTest):
    def test_a_gate_that_runs_out_of_time_says_what_the_profile_says_and_does_not_block_when_advisory(self):
        item = gate('slow', ['sleep', '5'], timeout=1, blocking=False, on_timeout='scan timed out (advisory)')
        run = self.one(item)
        self.assertEqual((run.returncode, run.stdout), (0, 'scan timed out (advisory)\n'))

    def test_a_blocking_gate_that_runs_out_of_time_fails(self):
        run = self.one(gate('slow', ['sleep', '5'], timeout=1))
        self.assertEqual((run.returncode, run.stderr), (1, 'gate slow timed out after 1 s\n'))

    def test_the_command_runs_under_the_timeout_program_with_the_seconds(self):
        env = self.stub('timeout', 'echo "timeout $*" > "%s/seen"\nshift\nexec "$@"\n' % self.tmp)
        self.one(gate('probe', ['echo', 'hi'], timeout=480), env=env)
        with open(os.path.join(self.tmp, 'seen')) as handle:
            self.assertEqual(handle.read(), 'timeout 480 echo hi\n')

    def test_a_gate_killed_by_the_timeout_program_with_exit_137_counts_as_timed_out(self):
        item = gate('slow', shell('exit 137'), timeout=5, blocking=False, on_timeout='timed out', on_error='errored')
        self.assertEqual(self.one(item).stdout, 'timed out\n')

    def test_a_137_without_a_timeout_is_an_error(self):
        item = gate('slow', shell('exit 137'), blocking=False, on_timeout='timed out', on_error='errored')
        self.assertEqual(self.one(item).stdout, 'errored\n')

    def test_a_failed_gate_with_an_error_output_shows_that_of_its_raw_output_not_the_filter(self):
        item = gate('scan', shell('echo "New findings: 2"; echo why1; echo why2; echo why3; exit 3'), blocking=False,
                    filter='^New findings', output='head:5', on_error='scan error {exit}', error_output='tail:2')
        self.assertEqual(self.one(item).stdout, 'scan error 3\nwhy2\nwhy3\n')

    def test_a_passing_gate_with_an_error_output_uses_its_filter_and_output(self):
        item = gate('scan', shell('echo "New findings: 2"; echo why1'), blocking=False,
                    filter='^New findings', output='head:5', error_output='tail:1')
        self.assertEqual(self.one(item).stdout, 'New findings: 2\n')

    def test_the_message_follows_a_full_output_as_a_shell_script_printed_it(self):
        item = gate('vuln', shell('echo "vuln: x"; exit 3'), blocking=False, on_error='vuln failed')
        self.assertEqual(self.one(item).stdout, 'vuln: x\nvuln failed\n')

    def test_an_error_gets_the_profile_s_message_with_the_exit_status_before_a_shaped_output(self):
        item = gate('scan', shell('echo "New findings: 2"; exit 3'), blocking=False, output='head:5',
                    on_error='scan error (exit {exit}; advisory, reported below)')
        run = self.one(item)
        self.assertEqual((run.returncode, run.stdout), (0, 'scan error (exit 3; advisory, reported below)\n'
                                                             'New findings: 2\n'))

    def test_a_message_holding_braces_and_percent_signs_is_printed_as_it_is(self):
        item = gate('scan', shell('exit 3'), blocking=False, on_error='100% {x} {exit}')
        self.assertEqual(self.one(item).stdout, '100% {x} 3\n')

    def test_a_signal_death_is_a_failure(self):
        run = self.one(gate('killed', shell('kill -9 $$')))
        self.assertEqual((run.returncode, 'exit 137' in run.stderr), (1, True))


class CaptureTest(GatesTest):
    def test_a_capture_file_that_cannot_be_written_is_a_refusal_not_a_traceback(self):
        spec = self.spec(commands={'push': command(['echo', 'hi'])})
        run = self.gates('command', 'push', '--worktree', self.wt, '--capture', '/nonexistent/dir/log', spec=spec)
        self.assertEqual((run.returncode, run.stderr.startswith('gates: cannot write /nonexistent/dir/log'),
                          'Traceback' in run.stderr), (4, True, False))


class LogTest(GatesTest):
    def test_the_output_goes_to_the_log_under_the_work_folder_and_the_filter_reads_it(self):
        item = gate('scan', shell('echo noise; echo "New findings: 0"'), log='$FACTORY_SLUG-scan.txt',
                    filter='^New findings', blocking=False)
        run = self.one(item, variables=['SLUG=packet-1'])
        with open(os.path.join(self.work, 'packet-1-scan.txt')) as handle:
            self.assertEqual((run.stdout, handle.read()), ('New findings: 0\n', 'noise\nNew findings: 0\n'))

    def test_a_slug_that_would_leave_the_work_folder_is_refused_and_nothing_runs(self):
        item = gate('scan', ['touch', 'ran'], log='$FACTORY_SLUG-scan.txt')
        run = self.one(item, variables=['SLUG=../x'])
        self.assertEqual((run.returncode, os.path.exists(os.path.join(self.wt, 'ran'))), (4, False))

    def test_a_log_name_with_a_slash_after_expansion_is_refused(self):
        run = self.one(gate('scan', ['echo'], log='a/$FACTORY_SLUG'), variables=['SLUG=b'])
        self.assertEqual(run.returncode, 4)

    def test_a_log_that_is_a_symbolic_link_is_not_written_through(self):
        target = os.path.join(self.tmp, 'elsewhere')
        os.symlink(target, os.path.join(self.work, 'scan.txt'))
        run = self.one(gate('scan', ['echo', 'x'], log='scan.txt'))
        self.assertEqual((run.returncode, os.path.exists(target)), (1, False))


class WhenPathsTest(GatesTest):
    def setUp(self):
        super().setUp()
        self.git('init', '-q')
        self.write('README.md', 'a\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'base')
        self.base = self.git('rev-parse', 'HEAD')

    def write(self, name, text):
        with open(os.path.join(self.wt, name), 'w') as handle:
            handle.write(text)

    def change(self, name):
        self.write(name, 'changed\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'change ' + name)

    def modules(self):
        item = gate('vuln', ['touch', 'ran'], when_paths=['go.mod', 'go.sum'])
        self.one(item, variables=['BASE_SHA=' + self.base])
        return os.path.exists(os.path.join(self.wt, 'ran'))

    def test_the_gate_is_skipped_when_none_of_its_paths_changed(self):
        self.change('other.txt')
        self.assertFalse(self.modules())

    def test_the_gate_runs_when_one_of_its_paths_changed(self):
        self.change('go.sum')
        self.assertTrue(self.modules())

    def test_a_path_must_match_whole_not_as_a_suffix_or_a_folder_part(self):
        self.change('sub-go.mod')
        self.assertFalse(self.modules())

    def test_the_gate_needs_the_base_to_compare_against(self):
        run = self.one(gate('vuln', ['touch', 'ran'], when_paths=['go.mod']))
        self.assertEqual(run.returncode, 2)

    def test_the_comparison_is_made_once_with_git_diff_raw_z_no_renames_base_head(self):
        real = shutil.which('git')
        env = self.stub('git', 'echo "git $*" >> "%s/seen"\nexec %s "$@"\n' % (self.tmp, real))
        env['PATH'] += os.pathsep + os.path.dirname(real)
        self.change('go.mod')
        gates = [gate('one', ['true'], when_paths=['go.mod']), gate('two', ['true'], when_paths=['go.sum'])]
        self.run_phase(gates, variables=['BASE_SHA=' + self.base], env=env)
        with open(os.path.join(self.tmp, 'seen')) as handle:
            self.assertEqual(handle.read(), 'git diff --raw -z --no-renames --no-ext-diff --ignore-submodules=none %s HEAD --\n' % self.base)

    def commit(self, message='change'):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)

    def runs(self, *paths, env=None):
        os.path.exists(os.path.join(self.wt, 'ran')) and os.remove(os.path.join(self.wt, 'ran'))
        self.one(gate('code', ['touch', 'ran'], when_paths=list(paths)), variables=['BASE_SHA=' + self.base], env=env)
        return os.path.exists(os.path.join(self.wt, 'ran'))

    def test_a_rename_lists_both_the_old_and_the_new_path(self):
        os.makedirs(os.path.join(self.wt, 'runner'))
        os.makedirs(os.path.join(self.wt, 'docs'))
        self.write('runner/x.py', 'print(1)\n' * 20)
        self.commit('code')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('mv', 'runner/x.py', 'docs/x.md')
        self.commit('rename into docs')
        self.assertTrue(self.runs('runner/x.py'))
        self.assertTrue(self.runs('docs/x.md'))

    def test_a_non_ascii_path_matches_as_written(self):
        self.write('caf\u00e9.py', 'x\n')
        self.commit()
        self.assertTrue(self.runs('caf\u00e9.py'))
        self.assertFalse(self.runs('other.py'))

    def test_a_deleted_path_is_listed(self):
        self.git('rm', '-q', 'README.md')
        self.commit()
        self.assertTrue(self.runs('README.md'))

    def test_an_exec_bit_change_is_listed(self):
        self.write('run.sh', 'true\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD')
        os.chmod(os.path.join(self.wt, 'run.sh'), 0o755)
        self.commit('chmod')
        self.assertTrue(self.runs('run.sh'))

    def test_a_file_turned_into_a_symlink_is_listed(self):
        self.write('link', 'a\n')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD')
        os.remove(os.path.join(self.wt, 'link'))
        os.symlink('README.md', os.path.join(self.wt, 'link'))
        self.commit('symlink')
        self.assertTrue(self.runs('link'))

    def test_a_path_git_cannot_be_read_as_text_runs_every_gate(self):
        with open(os.path.join(self.wt.encode(), b'bad\xff'), 'w') as handle:
            handle.write('x\n')
        self.commit()
        self.assertTrue(self.runs('unrelated'))

    def test_the_caller_s_repository_variables_do_not_redirect_the_comparison(self):
        self.change('other.txt')
        self.assertFalse(self.runs('go.mod', env={'GIT_DIR': os.path.join(self.tmp, 'nowhere')}))

    def gitlink(self, sha):
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,sub' % sha)
        self.git('commit', '-q', '-m', 'gitlink')

    def test_a_gitlink_change_is_listed_under_a_config_that_ignores_submodules(self):
        self.gitlink('1' * 40)
        self.base = self.git('rev-parse', 'HEAD')
        self.git('config', 'diff.ignoreSubmodules', 'all')
        self.gitlink('2' * 40)
        self.assertTrue(self.runs('sub'))

    def test_a_gitlink_change_is_listed_under_config_in_the_environment(self):
        self.gitlink('1' * 40)
        self.base = self.git('rev-parse', 'HEAD')
        self.gitlink('2' * 40)
        for env in ({'GIT_CONFIG_PARAMETERS': "'diff.ignoreSubmodules=all'"},
                    {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'diff.ignoreSubmodules',
                     'GIT_CONFIG_VALUE_0': 'all'}):
            self.assertTrue(self.runs('sub', env=env), env)

    def test_a_missing_git_runs_every_gate(self):
        self.change('other.txt')
        sys.path.insert(0, HERE)
        import gates
        self.assertIsNone(gates.listed(self.base, os.path.join(self.tmp, 'no-such-folder')))
        with unittest.mock.patch.dict(os.environ, {'PATH': os.path.join(self.tmp, 'empty')}):
            self.assertIsNone(gates.listed(self.base, self.wt))

    def test_a_base_that_looks_like_an_option_runs_every_gate(self):
        self.change('other.txt')
        sys.path.insert(0, HERE)
        import gates
        self.assertIsNone(gates.listed('--output=' + os.path.join(self.tmp, 'pwned'), self.wt))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'pwned')))

    def test_a_config_that_follows_renames_does_not_hide_the_old_path(self):
        os.makedirs(os.path.join(self.wt, 'docs'))
        self.write('x.py', 'print(1)\n' * 20)
        self.commit('code')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('config', 'diff.renames', 'copies')
        self.git('mv', 'x.py', 'docs/x.md')
        self.commit('rename')
        self.assertTrue(self.runs('x.py'))


class CommandTest(GatesTest):
    def command(self, name, commands, *args, env=None):
        return self.gates('command', name, '--worktree', self.wt, *args, spec=self.spec(commands=commands),
                          env=env)

    def test_a_command_runs_its_argv_with_its_variables_and_its_output_fields(self):
        script = shell('echo "lines, 1"; echo "$0 $1"; echo noise', '$FACTORY_MSG', '$FACTORY_RECORD')
        commands = {'commit': command(script, filter='lines,|m1', output='tail:4')}
        run = self.command('commit', commands, '--var', 'MSG=m1', '--var', 'RECORD=r1')
        self.assertEqual((run.returncode, run.stdout), (0, 'lines, 1\nm1 r1\n'))

    def test_a_command_exits_with_the_status_of_its_program(self):
        run = self.command('push', {'push': command(shell('echo rejected; exit 3'))})
        self.assertEqual((run.returncode, run.stdout), (3, 'rejected\n'))

    def test_the_whole_output_is_kept_in_the_capture_file_whatever_the_filter_prints(self):
        capture = os.path.join(self.tmp, 'push.log')
        commands = {'push': command(shell('echo a; echo b'), filter='^b')}
        run = self.command('push', commands, '--capture', capture)
        with open(capture) as handle:
            self.assertEqual((run.stdout, handle.read()), ('b\n', 'a\nb\n'))

    def test_the_push_env_table_is_set_for_the_push_only(self):
        commands = {'push': command(shell('echo "$HOOK_MAP"')), 'commit': command(shell('echo "${HOOK_MAP:-none}"')),
                    'push_env': {'HOOK_MAP': '$FACTORY_WORK/records.json'}}
        pushed = self.command('push', commands)
        committed = self.command('commit', commands)
        self.assertEqual((pushed.stdout, committed.stdout), ('%s/records.json\n' % self.work, 'none\n'))

    # ---- the built-in commit names the admission record in the profile's trailer ----------------------

    def repo(self):
        self.git('init', '-q')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('config', 'user.name', 'Synthetic Fixture')  # the commit gates.py makes has no -c identity
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('commit', '-q', '--allow-empty', '-m', 'base')

    def message(self, text):
        """A message file under the work folder, holding `text`; its path. A change is staged, as ship.sh stages one."""
        with open(os.path.join(self.wt, 'change.txt'), 'a') as handle:
            handle.write('x\n')
        self.git('add', 'change.txt')
        path = os.path.join(self.work, 'msg.txt')
        with open(path, 'w') as handle:
            handle.write(text)
        return path

    def commit_with(self, text, *variables):
        """The subject and trailer lines of the commit the built-in makes from a message file holding `text`."""
        self.repo()
        path = self.message(text)
        run = self.command('commit', {'commit': {}}, '--var', 'MSG=' + path, *variables)
        head = self.git('log', '-1', '--format=%B') if run.returncode in (0, 4) else ''
        return run, [line for line in head.split('\n') if line.strip()]

    TRAILER = ('--var', 'META_REF=local:/evidence/Metadata/attempts/x/admission.json', '--var', 'TRAILER=Project-Metadata')

    def test_the_built_in_commit_ends_with_the_trailer_and_the_reference(self):
        run, lines = self.commit_with('a subject\n\na body\n', *self.TRAILER)
        self.assertEqual((run.returncode, lines), (0, ['a subject', 'a body', 'Project-Metadata: local:/evidence/Metadata/attempts/x/admission.json']))

    def test_a_message_with_no_trailing_newline_gets_the_trailer_on_its_own_line(self):
        _run, lines = self.commit_with('a subject', *self.TRAILER)
        self.assertEqual(lines, ['a subject', 'Project-Metadata: local:/evidence/Metadata/attempts/x/admission.json'])

    def test_a_message_that_already_holds_a_valid_trailer_is_committed_unchanged(self):
        text = 'a subject\n\nProject-Metadata: local:/evidence/Metadata/attempts/y/admission.json\n'
        _run, lines = self.commit_with(text, *self.TRAILER)
        self.assertEqual(lines, ['a subject', 'Project-Metadata: local:/evidence/Metadata/attempts/y/admission.json'])

    def test_a_bare_trailer_line_and_a_mid_line_mention_are_followed_by_one_valid_trailer(self):
        for text, count in (('a subject\n\nProject-Metadata:\n', 1), ('a subject about Project-Metadata: x\n', 1)):
            with self.subTest(text=text):
                _run, lines = self.commit_with(text, *self.TRAILER)
                self.assertEqual(sum(line.startswith('Project-Metadata: ') for line in lines), count)

    def test_an_empty_trailer_or_an_unbound_reference_commits_the_message_unchanged(self):
        for variables in (('--var', 'META_REF=local:/evidence/a.json', '--var', 'TRAILER='),
                          ('--var', 'TRAILER=Project-Metadata')):
            with self.subTest(variables=variables):
                _run, lines = self.commit_with('a subject\n', *variables)
                self.assertEqual(lines, ['a subject'])

    def test_an_empty_reference_or_one_with_a_newline_is_refused_before_git_runs(self):
        for reference in ('', '   ', 'local:/evidence/a.json\nsecond: line'):
            with self.subTest(reference=reference):
                run, lines = self.commit_with('a subject\n', '--var', 'TRAILER=Project-Metadata', '--var', 'META_REF=' + reference)
                self.assertEqual((run.returncode, lines, 'Traceback' in run.stderr), (4, ['base'], False))

    def test_the_temporary_file_is_gone_after_a_failed_commit(self):
        self.repo()
        hooks = os.path.join(self.tmp, 'hooks')
        os.makedirs(hooks)
        with open(os.path.join(hooks, 'pre-commit'), 'w') as handle:
            handle.write('#!/bin/sh\nexit 1\n')
        os.chmod(os.path.join(hooks, 'pre-commit'), 0o755)
        self.git('config', 'core.hooksPath', hooks)
        path = self.message('a subject\n')
        run = self.command('commit', {'commit': {}}, '--var', 'MSG=' + path, *self.TRAILER)
        self.assertEqual((run.returncode != 0, self.git('log', '-1', '--format=%s'), sorted(os.listdir(self.work))),
                         (True, 'base', ['msg.txt']))

    def test_a_symlinked_message_file_is_read_through_its_link_and_its_copy_sits_beside_the_real_file(self):
        self.repo()
        real_dir = os.path.join(self.tmp, 'real')
        os.makedirs(real_dir)
        with open(os.path.join(real_dir, 'msg.txt'), 'w') as handle:
            handle.write('a subject\n')
        path = os.path.join(self.work, 'msg.txt')
        os.symlink(os.path.join(real_dir, 'msg.txt'), path)
        with open(os.path.join(self.wt, 'change.txt'), 'w') as handle:
            handle.write('x\n')
        self.git('add', 'change.txt')
        seen = os.path.join(self.tmp, 'where.txt')
        # a git wrapper on PATH that notes where the message copy it is given lives, then steps aside
        stub = self.stub('git', 'for word; do last="$word"; done; dirname "$last" > %s; exec /bin/git "$@"\n' % seen)
        run = self.command('commit', {'commit': {}}, '--var', 'MSG=' + path, *self.TRAILER, env=stub)
        lines = [line for line in self.git('log', '-1', '--format=%B').split('\n') if line.strip()]
        with open(seen) as handle:
            where = handle.read().strip()
        self.assertEqual((run.returncode, lines[-1], where, sorted(os.listdir(real_dir))),
                         (0, 'Project-Metadata: local:/evidence/Metadata/attempts/x/admission.json', real_dir, ['msg.txt']))

    def test_a_commit_msg_gate_sees_the_trailer_because_git_copies_the_message(self):
        self.repo()
        hooks = os.path.join(self.tmp, 'hooks')
        os.makedirs(hooks)
        seen = os.path.join(self.tmp, 'seen.txt')
        with open(os.path.join(hooks, 'commit-msg'), 'w') as handle:
            handle.write('#!/bin/sh\ncp "$1" %s\n' % seen)
        os.chmod(os.path.join(hooks, 'commit-msg'), 0o755)
        self.git('config', 'core.hooksPath', hooks)
        path = self.message('a subject\n')
        run = self.command('commit', {'commit': {}}, '--var', 'MSG=' + path, *self.TRAILER)
        with open(seen) as handle:
            self.assertEqual((run.returncode, 'Project-Metadata: local:' in handle.read()), (0, True))

    def test_an_empty_commit_command_is_the_built_in_commit_of_the_message_file(self):
        self.git('init', '-q')
        self.git('config', 'commit.gpgsign', 'false')
        with open(os.path.join(self.wt, 'a.txt'), 'w') as handle:
            handle.write('a\n')
        self.git('add', '-A')
        message = os.path.join(self.tmp, 'msg.txt')
        with open(message, 'w') as handle:
            handle.write('feat: a thing\n')
        env = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
               'GIT_COMMITTER_EMAIL': 't@t'}
        run = self.command('commit', {'commit': {}}, '--var', 'MSG=' + message, '--var', 'RECORD=x', env=env)
        self.assertEqual((run.returncode, self.git('log', '-1', '--format=%s')), (0, 'feat: a thing'))

    def test_an_empty_push_command_is_the_built_in_force_push_to_the_profile_s_remote(self):
        env = self.stub('git', 'echo "git $*"\n')
        run = self.command('push', {'push': {}}, '--var', 'BRANCH=feat/x', env=env)
        self.assertEqual(run.stdout, 'git push -f -u origin feat/x\n')

    def test_an_empty_merge_command_is_the_built_in_merge_of_the_pull_request(self):
        env = self.stub('gh', 'echo "gh $*"\n')
        run = self.command('merge', {'merge': {}}, '--var', 'PR=7', env=env)
        self.assertEqual(run.stdout, 'gh pr merge 7 --merge\n')

    def test_a_command_the_profile_does_not_have_is_a_usage_error(self):
        self.assertEqual(self.command('deploy', {}).returncode, 2)

    def test_a_command_with_a_log_writes_it_under_the_work_folder(self):
        commands = {'release': command(['echo', 'released'], log='release.log', output='tail:8')}
        run = self.command('release', commands)
        with open(os.path.join(self.work, 'release.log')) as handle:
            self.assertEqual((run.stdout, handle.read()), ('released\n', 'released\n'))


class PlainNameBindingTest(Stub):
    """`run --base` binds the plain-name settings from the base commit's profile, never from the worktree."""

    def adopt(self, gate_argv, **checks):
        text = self.profile(toml_gate('plain', gate_argv, 'pre-push', output='full'))
        text = text.replace('[checks]\n', '[checks]\n' + ''.join('%s = %s\n' % (key, json.dumps(value))
                                                               for key, value in checks.items()), 1)
        self.base = self.commit('chore(config): profile', text)

    def say(self, *names):
        return ['bash', '-c', 'echo "$@"', 'x'] + ['$FACTORY_CHECKS_' + name for name in names]

    def test_the_base_profile_s_on_wins_over_a_worktree_profile_that_says_off(self):
        self.adopt(self.say('PLAIN_NAMES'), plain_names='on')
        self.commit('chore(config): off', open(os.path.join(self.wt, 'factory.toml')).read().replace(
            'plain_names = "on"', 'plain_names = "off"'))
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, run.stdout.strip().splitlines()[-1]), (0, 'on'), run.stdout + run.stderr)

    def test_the_defaults_and_the_integer_as_text_are_bound(self):
        self.adopt(self.say('PLAIN_NAMES', 'BARE_CODE_LIMIT', 'NOT_CODES'))
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual((run.returncode, run.stdout.strip().splitlines()[-1]), (0, 'on 0'), run.stdout + run.stderr)
        self.adopt(self.say('BARE_CODE_LIMIT', 'NOT_CODES'), bare_code_limit=12, not_codes='MP3 H264')
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual(run.stdout.strip().splitlines()[-1], '12 MP3 H264', run.stdout)

    def test_a_gate_naming_a_variable_the_base_does_not_bind_is_refused_as_unbound(self):
        self.adopt(self.say('NO_SUCH_SETTING'))
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
        self.assertIn('FACTORY_CHECKS_NO_SUCH_SETTING', run.stderr)

    def test_a_base_profile_with_a_wrong_value_is_refused_not_defaulted(self):
        self.adopt(self.say('PLAIN_NAMES'), plain_names='maybe')
        run = self.run_gates('--phase', 'pre-push', '--base', self.base)
        self.assertEqual(run.returncode, 4, run.stdout + run.stderr)
        self.assertIn('checks.plain_names', run.stderr)


if __name__ == '__main__':
    unittest.main()
