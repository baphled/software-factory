"""pipeline/checks/prepush_reconcile.py with stub commands first on PATH: token sources and their reach, the
interpreter choice, the packet binding, exit codes, the follow-up command, and usage errors. Nothing project-specific."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'prepush_reconcile.py')
BASE, ID, TOKENS = 'a' * 40, 'GROUP-1/ITEM1.1', ('GH_TOKEN', 'GITHUB_TOKEN')
STUBS = {
    # python3 answers the import probe; the others record argv and environment in $LOG.
    'python3': '#!/bin/sh\ncase "$*" in "-c import fakemod") [ -z "${IMPORT_FAIL:-}" ]; exit $? ;; esac\nexit 0\n',
    'packet-tool': '#!/bin/sh\nprintf \'%s\\n\' "${RIG_PACKET-GROUP-1/ITEM1.1}"\n[ -z "${HELPER_FAIL:-}" ] || exit 3\n',
    'gate-tool': ('#!/bin/sh\n{ echo "GATE $*"; env; echo END; } >> "$LOG"\ncat > /dev/null\n'
                  '[ -z "${GATE_SAY:-}" ] || echo "$GATE_SAY"\n'
                  '[ -z "${GATE_EXIT:-}" ] || { echo "FAIL: target did not resolve" >&2; exit "$GATE_EXIT"; }\n'),
    'gate-kill': '#!/bin/sh\nkill -9 $$\n',
    'then-tool': '#!/bin/sh\n{ echo "THEN $*"; env; echo END; } >> "$LOG"\nexit "${THEN_EXIT:-0}"\n',
    'gh': '#!/bin/sh\n[ -z "${GH_FAIL:-}" ] || exit 1\necho "${GH_STUB_TOKEN:-stub-gh-token}"\n',
}
CMDS = ('--packet-cmd', json.dumps(['packet-tool', '{head}']),
        '--gate-cmd', json.dumps(['gate-tool', '--packet', '{packet}', '--candidate', '{head}']),
        '--then-cmd', json.dumps(['then-tool', 'BASE={base}', 'HEAD={head}']))


class Rig:
    def __init__(self, test):
        self.root = test.enterContext(tempfile.TemporaryDirectory(prefix='prepush.', dir='/tmp'))
        self.home, self.work, self.bin, self.log = (os.path.join(self.root, n) for n in ('home', 'work', 'bin', 'log'))
        for directory in (self.home, self.work, self.bin):
            os.mkdir(directory)
        self.install(self.bin, STUBS)
        self.git('init', '-q', '-b', 'topic')
        self.git('commit', '--allow-empty', '-qm', 'x')
        self.head = self.git('rev-parse', 'HEAD')

    @staticmethod
    def install(directory, stubs):
        for name, source in stubs.items():
            path = os.path.join(directory, name)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(source)
            os.chmod(path, 0o755)

    def git(self, *args):
        ident = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        done = subprocess.run(('git', '-c', 'commit.gpgsign=false') + args, check=True, capture_output=True, text=True,
                              cwd=self.work, env=dict(os.environ, **ident))
        return done.stdout.strip()

    def run(self, *args, **variables):
        """Run the check with no caller token and the stubs first on PATH; no args means the full command set."""
        env = {k: v for k, v in os.environ.items() if k not in TOKENS}
        env.update(PATH=self.bin + os.pathsep + os.environ['PATH'], HOME=self.home, LOG=self.log)
        env.update(variables)
        words = args or ('--base', BASE) + CMDS
        return subprocess.run([sys.executable, '-B', SCRIPT] + list(words), cwd=self.work, env=env,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def calls(self, kind):
        text = ''
        if os.path.exists(self.log):
            with open(self.log, encoding='utf-8') as handle:
                text = handle.read()
        found = []
        for block in filter(str.strip, text.split('\nEND\n')):
            first, *lines = block.splitlines()
            if first.startswith(kind + ' '):
                found.append((first[len(kind) + 1:], dict(l.split('=', 1) for l in lines if '=' in l)))
        return found

    def packets(self):
        return [argv.split('--packet ')[1].split(' ')[0] for argv, _ in self.calls('GATE')]


class PrepushReconcileTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(self)

    def test_a_passing_gate_runs_the_then_command_with_both_ids_and_exits_0(self):
        done = self.rig.run(GH_TOKEN='t0')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a for a, _ in self.rig.calls('GATE')], ['--packet %s --candidate %s' % (ID, self.rig.head)])
        self.assertEqual([a for a, _ in self.rig.calls('THEN')], ['BASE=%s HEAD=%s' % (BASE, self.rig.head)])

    def test_the_callers_other_variables_reach_the_then_command(self):
        self.rig.run(GH_TOKEN='t0', KEEP_ME='7')
        self.assertEqual(self.rig.calls('THEN')[0][1]['KEEP_ME'], '7')

    def test_each_token_source_reaches_the_gate_as_gh_token_and_never_output_or_then(self):
        cases = {'gh login': ({}, 'stub-gh-token'), 'GITHUB_TOKEN': ({'GITHUB_TOKEN': 'env-token'}, 'env-token'),
                 'GH_TOKEN': ({'GH_TOKEN': 'caller-token'}, 'caller-token')}
        for name, (variables, token) in cases.items():
            with self.subTest(name=name):
                if os.path.exists(self.rig.log):
                    os.unlink(self.rig.log)
                done = self.rig.run(**variables)
                self.assertEqual(done.returncode, 0, done.stderr)
                gate, = self.rig.calls('GATE')
                self.assertEqual((token in gate[0], gate[1].get('GH_TOKEN')), (False, token))
                self.assertNotIn(token, done.stdout + done.stderr)
                self.assertEqual([[k for k in env if k in TOKENS] for _, env in self.rig.calls('THEN')], [[]])

    def test_github_token_is_preferred_over_gh_token(self):
        self.rig.run(GITHUB_TOKEN='first', GH_TOKEN='second')
        self.assertEqual(self.rig.calls('GATE')[0][1]['GH_TOKEN'], 'first')

    def test_no_token_and_no_gh_login_exits_1_and_runs_nothing(self):
        done = self.rig.run(GH_FAIL='1')
        self.assertEqual((done.returncode, self.rig.calls('GATE')), (1, []))
        self.assertIn('no GITHUB_TOKEN, GH_TOKEN or gh login', done.stderr)

    def test_a_gate_exit_code_is_kept_and_the_then_command_is_skipped(self):
        done = self.rig.run(GH_TOKEN='t0', GATE_EXIT='7')
        self.assertEqual((done.returncode, self.rig.calls('THEN')), (7, []))
        self.assertIn('the gate stopped HEAD (%s), exit 7' % self.rig.head, done.stderr)

    def test_a_gate_that_prints_then_fails_keeps_both_outputs(self):
        done = self.rig.run(GH_TOKEN='t0', GATE_EXIT='2', GATE_SAY='gate says hello')
        self.assertIn('gate says hello', done.stdout)
        self.assertIn('FAIL: target did not resolve', done.stderr)

    def test_a_packet_that_is_not_one_id_binds_unbound(self):
        for packet in ('-rf/x', 'GROUP-1/A --config x', 'GROUP-1/A\nGROUP-1/B', '--x', 'A1;touch PWNED', '', 'no-slash'):
            with self.subTest(packet=packet):
                if os.path.exists(self.rig.log):
                    os.unlink(self.rig.log)
                done = self.rig.run(GH_TOKEN='t0', RIG_PACKET=packet)
                self.assertEqual((done.returncode, self.rig.packets()), (0, ['unbound']))
                self.assertEqual([f for _, _, fs in os.walk(self.rig.root) for f in fs if f == 'PWNED'], [])

    def test_a_failing_helper_binds_unbound_even_when_it_printed_a_valid_id(self):
        self.rig.run(GH_TOKEN='t0', HELPER_FAIL='1')
        self.assertEqual(self.rig.packets(), ['unbound'])

    def test_the_packet_pattern_is_the_callers_and_must_fully_match(self):
        words = ('--base', BASE, '--packet-pattern', r'GROUP-\d+/ITEM', '--packet-cmd', json.dumps(['packet-tool']),
                 '--gate-cmd', json.dumps(['gate-tool', '--packet', '{packet}']))
        self.rig.run(*words, GH_TOKEN='t0')
        self.assertEqual(self.rig.packets(), ['unbound'])

    def test_without_a_packet_command_the_packet_is_unbound_and_without_then_nothing_follows(self):
        done = self.rig.run('--base', BASE, '--gate-cmd', json.dumps(['gate-tool', '--packet', '{packet}']), GH_TOKEN='t0')
        self.assertEqual((done.returncode, self.rig.packets(), self.rig.calls('THEN')), (0, ['unbound'], []))

    def test_placeholders_are_replaced_per_word_without_splitting(self):
        words = ('--base', BASE, '--gate-cmd', json.dumps(['gate-tool', 'a b-{head}-{nope}']))
        self.rig.run(*words, GH_TOKEN='t0')
        self.assertEqual(self.rig.calls('GATE')[0][0], 'a b-%s-{nope}' % self.rig.head)

    def test_a_gate_a_signal_killed_gives_the_shell_status(self):
        done = self.rig.run('--base', BASE, '--gate-cmd', json.dumps(['gate-kill']), '--then-cmd', json.dumps(['then-tool']),
                            GH_TOKEN='t0')
        self.assertEqual((done.returncode, self.rig.calls('THEN')), (137, []))
        self.assertIn('exit 137', done.stderr)

    def test_a_venv_bin_outside_home_is_a_usage_error(self):
        for bad in ('/abs/bin', '../x', 'a/../x'):
            with self.subTest(bad=bad):
                done = self.rig.run('--base', BASE, '--needs', 'fakemod', '--venv-bin', bad, *CMDS, GH_TOKEN='t0')
                self.assertEqual((done.returncode, self.rig.calls('GATE')), (2, []))

    def test_a_missing_home_never_names_a_folder_of_the_checkout(self):
        venv = os.path.join(self.rig.work, '.v', 'bin')
        os.makedirs(venv)
        self.rig.install(venv, {'python3': STUBS['python3'].replace('[ -z "${IMPORT_FAIL:-}" ]; exit $?', 'exit 0')})
        env = {k: v for k, v in os.environ.items() if k not in TOKENS and k != 'HOME'}
        env.update(PATH=self.rig.bin + os.pathsep + os.environ['PATH'], LOG=self.rig.log, GH_TOKEN='t0', IMPORT_FAIL='1')
        done = subprocess.run([sys.executable, '-B', SCRIPT, '--base', BASE, '--needs', 'fakemod', '--venv-bin', '.v/bin', *CMDS],
                              cwd=self.rig.work, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual((done.returncode, self.rig.calls('GATE')), (1, []))

    def test_a_packet_with_trailing_whitespace_beyond_newlines_binds_unbound(self):
        done = self.rig.run(GH_TOKEN='t0', RIG_PACKET='GROUP-1/A \n')
        self.assertEqual(self.rig.packets(), ['unbound'])

    def test_stdin_is_closed_for_every_child(self):
        env = {k: v for k, v in os.environ.items() if k not in TOKENS}
        env.update(PATH=self.rig.bin + os.pathsep + os.environ['PATH'], HOME=self.rig.home, LOG=self.rig.log, GH_TOKEN='t0')
        held = subprocess.Popen([sys.executable, '-B', SCRIPT, '--base', BASE, *CMDS], cwd=self.rig.work, env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(held.kill)
        self.assertEqual(held.wait(timeout=30), 0)  # a gate that inherited the open pipe would block in `cat`

    def test_a_missing_needed_module_exits_1_and_runs_nothing(self):
        done = self.rig.run('--base', BASE, '--needs', 'fakemod', *CMDS, GH_TOKEN='t0', IMPORT_FAIL='1')
        self.assertEqual((done.returncode, self.rig.calls('GATE')), (1, []))
        self.assertIn('no python3 imports fakemod', done.stderr)

    def test_the_venv_is_used_for_gate_and_then_when_only_it_has_the_module(self):
        venv = os.path.join(self.rig.home, '.v', 'bin')
        os.makedirs(venv)
        self.rig.install(venv, {'python3': STUBS['python3'].replace('[ -z "${IMPORT_FAIL:-}" ]; exit $?', 'exit 0')})
        done = self.rig.run('--base', BASE, '--needs', 'fakemod', '--venv-bin', '.v/bin', *CMDS,
                            GH_TOKEN='t0', IMPORT_FAIL='1')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.rig.calls('GATE')[0][1]['PATH'].startswith(venv))
        self.assertTrue(self.rig.calls('THEN')[0][1]['PATH'].startswith(venv))

    def test_a_then_failure_code_is_the_checks(self):
        self.assertEqual(self.rig.run(GH_TOKEN='t0', THEN_EXIT='5').returncode, 5)

    def test_base_must_be_40_lower_case_hex(self):
        for bad in ('abc', 'A' * 40, '--x', 'a' * 41):
            with self.subTest(bad=bad):
                done = self.rig.run('--base=' + bad, *CMDS, GH_TOKEN='t0')
                self.assertEqual((done.returncode, self.rig.calls('GATE')), (2, []))

    def test_a_malformed_argv_is_a_usage_error(self):
        for bad in ('not json', '[]', '"gate-tool"', '[1]', '[""]'):
            with self.subTest(bad=bad):
                done = self.rig.run('--base', BASE, '--gate-cmd', bad, GH_TOKEN='t0')
                self.assertEqual(done.returncode, 2)
                self.assertIn('--gate-cmd must be a JSON list', done.stderr)

    def test_a_missing_gate_command_is_a_usage_error(self):
        self.assertEqual(self.rig.run('--base', BASE, GH_TOKEN='t0').returncode, 2)

    def test_a_command_that_is_not_found_is_a_clean_refusal(self):
        done = self.rig.run('--base', BASE, '--gate-cmd', json.dumps(['no-such-tool-xyz']), GH_TOKEN='t0')
        self.assertEqual(done.returncode, 1)
        self.assertIn('cannot be started', done.stderr)
        self.assertNotIn('Traceback', done.stderr)

    def test_a_then_command_that_is_not_found_is_a_clean_refusal(self):
        done = self.rig.run('--base', BASE, '--gate-cmd', json.dumps(['gate-tool']),
                            '--then-cmd', json.dumps(['no-such-tool-xyz']), GH_TOKEN='t0')
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (1, False))


if __name__ == '__main__':
    unittest.main()
