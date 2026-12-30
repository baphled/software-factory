"""merge_behind.py: the verdict on a head behind next (git alone) and the trial of next plus the head."""
import contextlib
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import unittest.mock

import merge_behind as mb

HERE = os.path.dirname(os.path.abspath(__file__))
BLANK = pathlib.Path(HERE, 'testdata', 'blank-profile.toml').read_text()
SCRIPT = os.path.join(HERE, 'merge_behind.py')


def gate(script, job='merge-trial', blocking='true'):
    """A [[gates]] entry of the ci phase that runs ``sh -c script``."""
    return '{ name = "g", argv = ["sh", "-c", "%s"], phase = "ci", job = "%s", blocking = %s }' % (script, job, blocking)


def profile(*gates):
    return BLANK.replace('gates = []', 'gates = [%s]' % ', '.join(gates), 1)


def running(script):
    return lambda tree: ['sh', '-c', script]


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.repo = os.path.join(self.dir.name, 'repo')
        os.mkdir(self.repo)
        self.git('init', '-q', '-b', 'main')
        self.count = 0

    def git(self, *argv):
        ran = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@localhost', '-c', 'commit.gpgsign=false', *argv],
                             cwd=self.repo, capture_output=True, text=True, check=True)
        return ran.stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = pathlib.Path(self.repo, name)
            if text is None:
                path.unlink()
                with contextlib.suppress(OSError):
                    path.parent.rmdir()  # a folder left empty goes, so a file may take its name
            else:
                if path.is_dir():
                    shutil.rmtree(path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', 'c')
        return self.git('rev-parse', 'HEAD')

    def scenario(self, base, nxt, head):
        """(B, T, H): the base, then next's change on main and the head's change on a branch, both from B."""
        self.count += 1
        b = self.commit(base)
        self.git('checkout', '-q', '-b', 'head%d' % self.count)
        h = self.commit(head)
        self.git('checkout', '-q', 'main')
        return b, self.commit(nxt), h

    def call(self, command, directory, **values):
        out = io.StringIO()
        code = mb.main([command, '--worktree=' + (directory or self.repo)] + ['--%s=%s' % kv for kv in values.items()], out=out,
                       **({'gate': self.gate} if getattr(self, 'gate', None) else {}))
        return code, out.getvalue().splitlines()


class VerdictTest(RepoTest):
    def verdict(self, b, h, t, directory=None):
        """The verdict; a verdict on this repository changes no ref and no file."""
        before = (self.git('for-each-ref'), self.git('status', '--porcelain'))
        result = self.call('verdict', directory, base=b, head=h, tip=t)
        self.assertEqual((self.git('for-each-ref'), self.git('status', '--porcelain')), before)
        return result

    def test_next_moved_only_in_other_files_may_merge(self):
        b, t, h = self.scenario({'a.txt': '1', 'b.txt': '1', 'c.txt': '1'}, {'a.txt': '2', 'b.txt': '2'}, {'c.txt': '2'})
        self.assertEqual(self.verdict(b, h, t), (0, ['may-merge: next moved in 2 files, none of the 1 this change touches']))
        ran = subprocess.run([sys.executable, '-I', SCRIPT, 'verdict', '--worktree', self.repo, '--base', b, '--head', h, '--tip', t],
                             capture_output=True, text=True)
        self.assertEqual((ran.returncode, ran.stderr), (0, ''))
        self.assertEqual(ran.stdout.strip(), 'may-merge: next moved in 2 files, none of the 1 this change touches')

    def test_a_file_both_change_is_named_and_rebases(self):
        b, t, h = self.scenario({'a.txt': '1', 'b.txt': '1'}, {'a.txt': '2', 'b.txt': '2'}, {'a.txt': '3'})
        self.assertEqual(self.verdict(b, h, t), (1, ['rebase: 1 shared: a.txt']))

    def test_a_rename_counts_both_names(self):
        for nxt, head in (({'x.txt': None, 'y.txt': 'text'}, {'x.txt': 'edited'}), ({'p.txt': 'edited'}, {'p.txt': None, 'q.txt': 'text'})):
            with self.subTest(next=list(nxt)):
                b, t, h = self.scenario({'x.txt': 'text', 'p.txt': 'text'}, nxt, head)
                code, lines = self.verdict(b, h, t)
                self.assertEqual((code, len(lines)), (1, 1))
                self.assertRegex(lines[0], r'^rebase: 1 shared: [xp]\.txt$')

    def test_a_file_and_a_folder_of_the_same_name_rebase(self):
        for base, nxt, head, name in (({'a.txt': '1'}, {'d': 'file'}, {'d/x': 'x'}, 'd'),
                                      ({'d/a': '1'}, {'d/a': None, 'd': 'file'}, {'d/b': 'b'}, 'd'),
                                      ({'a.txt': '1'}, {'d/e/x': 'x'}, {'d': 'file'}, 'd'),
                                      ({'a.txt': '1'}, {'d/x': 'x'}, {'d/y': 'y'}, None)):
            with self.subTest(next=list(nxt), head=list(head)):
                self.setUp()  # a repository of its own: the names of one case would stay in the next
                b, t, h = self.scenario(base, nxt, head)
                code, lines = self.verdict(b, h, t)
                self.assertEqual((code, lines[0].split(':')[0]), (0, 'may-merge') if name is None else (1, 'rebase'))
                if name:
                    self.assertEqual(lines, ['rebase: 1 shared: ' + name])

    def test_a_base_next_does_not_hold_is_refused(self):
        root = self.commit({'a.txt': '1'})
        self.git('checkout', '-q', '-b', 'side')
        b, h = self.commit({'a.txt': '2'}), self.commit({'a.txt': '3'})
        self.git('checkout', '-q', 'main')
        t = self.commit({'a.txt': '4'})  # the paths are shared, yet no path verdict may print
        self.assertNotEqual(root, b)
        self.assertEqual(self.verdict(b, h, t), (3, ['refused: base %s is not an ancestor of next %s' % (b, t)]))

    def test_a_base_the_head_does_not_hold_is_refused(self):
        root = self.commit({'a.txt': '1'})
        self.git('checkout', '-q', '-b', 'old')
        h = self.commit({'a.txt': '3'})
        self.git('checkout', '-q', 'main')
        b = self.commit({'a.txt': '2'})
        t = self.commit({'a.txt': '4'})
        self.assertNotEqual(root, b)
        self.assertEqual(self.verdict(b, h, t), (3, ['refused: base %s is not an ancestor of the head %s' % (b, h)]))

    def test_a_base_on_the_tip_is_current(self):
        b = self.commit({'a.txt': '1'})
        self.git('checkout', '-q', '-b', 'head')
        h = self.commit({'a.txt': '2'})
        self.assertEqual(self.verdict(b, h, b), (0, ['current']))

    def test_bad_input_cannot_run(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'b.txt': '1'}, {'c.txt': '1'})
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        for bad in ('abc123', t[:12], t.upper(), '-' + t[1:], '0' * 40, t + '\n'):
            for slot in range(3):
                values = [b, h, t]
                values[slot] = bad
                with self.subTest(bad=bad, slot=slot):
                    code, lines = self.verdict(*values)
                    self.assertEqual((code, len(lines)), (2, 1))
                    self.assertTrue(lines[0].startswith('cannot run: '), lines)
        for directory in (plain.name, os.path.join(plain.name, 'absent')):
            with self.subTest(directory=directory):
                code, lines = self.verdict(b, h, t, directory)
                self.assertEqual((code, len(lines)), (2, 1))
                self.assertTrue(lines[0].startswith('cannot run: '), lines)

    def test_a_missing_git_cannot_run(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'b.txt': '1'}, {'c.txt': '1'})
        with unittest.mock.patch.dict(os.environ, {'PATH': ''}):
            code, lines = self.call('verdict', None, base=b, head=h, tip=t)
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertTrue(lines[0].startswith('cannot run: '), lines)

    def test_names_with_spaces_and_newlines_are_read_whole(self):
        base = {'x\ny': '1', 'x': '1', 'y': '1', 'p q': '1', 'p': '1', 'a b\nc': '1'}
        b, t, h = self.scenario(base, {'x\ny': '2', 'p q': '2'}, {'x': '2', 'y': '2', 'p': '2'})
        self.assertEqual(self.verdict(b, h, t), (0, ['may-merge: next moved in 2 files, none of the 3 this change touches']))
        b, t, h = self.scenario(base, {'a b\nc': '2'}, {'a b\nc': '3'})
        self.assertEqual(self.verdict(b, h, t), (1, ['rebase: 1 shared: a b\\nc']))

    def test_a_change_with_no_files_may_merge(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'a.txt': '2'}, {})
        self.assertEqual(self.verdict(b, h, t), (0, ['may-merge: next moved in 1 files, none of the 0 this change touches']))

    def test_a_tip_moved_without_a_file_change_may_merge(self):
        b, t, h = self.scenario({'a.txt': '1'}, {}, {'a.txt': '2'})
        self.assertEqual(self.verdict(b, h, t), (0, ['may-merge: next moved in 0 files, none of the 1 this change touches']))

    def test_six_shared_names_print_five_and_and_1_more(self):
        names = ['f%d.txt' % i for i in range(6)]
        b, t, h = self.scenario(dict.fromkeys(names, '1'), dict.fromkeys(names, '2'), dict.fromkeys(names, '3'))
        self.assertEqual(self.verdict(b, h, t), (1, ['rebase: 6 shared: f0.txt, f1.txt, f2.txt, f3.txt, f4.txt and 1 more']))

    def test_a_base_equal_to_the_head_is_refused_as_no_change(self):
        b, t, _ = self.scenario({'a.txt': '1'}, {'a.txt': '2'}, {})
        self.assertEqual(self.verdict(b, b, t), (3, ['refused: the head %s is the base: no change' % b]))
        self.assertEqual(self.verdict(t, t, t), (3, ['refused: the head %s is the base: no change' % t]))

    def test_a_file_both_add_is_shared(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'new.txt': 'one'}, {'new.txt': 'two', 'other.txt': 'x'})
        self.assertEqual(self.verdict(b, h, t), (1, ['rebase: 1 shared: new.txt']))

    def test_the_verdict_runs_only_git_merge_base_and_git_diff(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'a.txt': '2'}, {'b.txt': '1'})
        real, seen = subprocess.run, []

        def spy(argv, *a, **k):
            seen.append((argv, k.get('shell')))
            return real(argv, *a, **k)
        with unittest.mock.patch.object(subprocess, 'run', spy):
            self.call('verdict', None, base=b, head=h, tip=t)
        self.assertEqual([(a[0], a[1], shell) for a, shell in seen], [('git', 'merge-base', None)] * 2 + [('git', 'diff', None)] * 2)

    def test_a_git_that_fails_cannot_run_and_never_says_may_merge(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'b.txt': '1'}, {'c.txt': '1'})
        real = subprocess.run
        for command in ('merge-base', 'diff'):
            def failing(argv, *a, **k):
                if argv[:2] == ['git', command]:
                    text = k.get('text')
                    return subprocess.CompletedProcess(argv, 128, '' if text else b'', 'fatal: broken' if text else b'fatal: broken')
                return real(argv, *a, **k)
            with self.subTest(command), unittest.mock.patch.object(subprocess, 'run', failing):
                code, lines = self.call('verdict', None, base=b, head=h, tip=t)
                self.assertEqual((code, len(lines)), (2, 1))
                self.assertTrue(lines[0].startswith('cannot run: '), lines)

    def test_the_script_exits_with_the_code_and_prints_no_traceback(self):
        b, t, h = self.scenario({'a.txt': '1'}, {'a.txt': '2'}, {'a.txt': '3'})
        for args, want in (([b, h, t], 1), ([t, h, t], 3), ([b, h, 'bad'], 2)):
            ran = subprocess.run([sys.executable, '-I', SCRIPT, 'verdict', '--worktree', self.repo, '--base', args[0], '--head', args[1],
                                  '--tip', args[2]], capture_output=True, text=True)
            self.assertEqual((ran.returncode, ran.stderr, len(ran.stdout.splitlines())), (want, '', 1))
        ran = subprocess.run([sys.executable, '-I', SCRIPT, 'verdict'], capture_output=True, text=True)
        self.assertEqual((ran.returncode, ran.stdout), (2, ''))

    def test_a_name_that_is_not_utf8_is_read_whole_and_printed_escaped(self):
        odd = os.fsdecode(b'caf\xff.txt')
        b, t, h = self.scenario({odd: '1', 'a.txt': '1'}, {odd: '2'}, {odd: '3'})
        self.assertEqual(self.verdict(b, h, t), (1, ['rebase: 1 shared: caf\\udcff.txt']))


class TrialTest(RepoTest):
    def trial(self, h, t, gate=None, directory=None):
        self.gate = gate
        return self.call('trial', directory, head=h, tip=t)

    def left_over(self):
        return self.git('worktree', 'list').splitlines(), self.git('branch', '--list', 'queue-speculate-*')

    def test_changes_in_different_files_that_fail_together_do_not_pass(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        gate = running('test -f a.txt && test -f b.txt && { echo both files; exit 1; }; exit 0')
        self.assertEqual(self.trial(h, t, gate), (1, ['trial failed: both files']))

    def test_changes_that_pass_together_pass(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        self.assertEqual(self.trial(h, t, running('test -f a.txt && test -f b.txt')), (0, ['trial passed: %s plus %s' % (t, h)]))

    def test_a_conflict_fails_without_running_the_gate(self):
        b, t, h = self.scenario({'c.txt': '0'}, {'c.txt': '1'}, {'c.txt': '2'})
        marker = os.path.join(self.dir.name, 'ran')
        code, lines = self.trial(h, t, running('touch ' + marker))
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertTrue(lines[0].startswith('trial failed: merging %s' % h), lines)
        self.assertFalse(os.path.exists(marker))

    def test_no_trial_gate_cannot_run(self):
        for text in (BLANK, profile(gate('exit 1', job='other')), 'schema = "nope"\n'):
            with self.subTest(profile=text[:60]):
                b, t, h = self.scenario({'factory.toml': text}, {'a.txt': 'a'}, {'b.txt': 'b'})
                code, lines = self.trial(h, t)
                self.assertEqual((code, len(lines)), (2, 1))
                self.assertTrue(lines[0].startswith('cannot run: '), lines)

    def test_the_default_argv_runs_the_trial_job_at_the_tip(self):
        self.assertEqual(mb.trial_gate('a' * 40)('/tree'), [sys.executable, '-I', os.path.join(HERE, 'gates.py'), 'run', '--phase', 'ci',
                                                            '--job', 'merge-trial', '--base', 'a' * 40, '--worktree', '/tree'])
        text = profile(gate('test -f h.txt'), gate('exit 1', job='other'))
        for head, want in (({'h.txt': 'h'}, 0), ({'o.txt': 'o'}, 1)):
            with self.subTest(head=list(head)):
                b, t, h = self.scenario({'factory.toml': text}, {'a.txt': 'a'}, head)
                self.assertEqual(self.trial(h, t)[0], want)

    def test_a_non_blocking_gate_failing_alone_passes(self):
        b, t, h = self.scenario({'factory.toml': profile(gate('exit 1', blocking='false'))}, {'a.txt': 'a'}, {'b.txt': 'b'})
        self.assertEqual(self.trial(h, t), (0, ['trial passed: %s plus %s' % (t, h)]))

    def test_the_scratch_worktree_and_branch_are_removed(self):
        b, t, h = self.scenario({'c.txt': '0'}, {'c.txt': '1'}, {'d.txt': '2'})
        _, conflicting, other = self.scenario({'c.txt': '0'}, {'c.txt': '1'}, {'c.txt': '2'})
        real = subprocess.run

        def slow(argv, *a, **k):
            if argv[0] == 'sleep':
                raise subprocess.TimeoutExpired(argv, 1)
            return real(argv, *a, **k)
        for name, tip, head, gate, want in (('pass', t, h, running('true'), 0), ('fail', t, h, running('exit 1'), 1),
                                            ('conflict', conflicting, other, running('true'), 1), ('unknown head', t, '1' * 40, None, 2)):
            with self.subTest(name):
                self.assertEqual(self.trial(head, tip, gate)[0], want)
                self.assertEqual(self.left_over(), ([self.git('worktree', 'list').splitlines()[0]], ''))
        with self.subTest('time-out'), unittest.mock.patch.object(subprocess, 'run', slow):
            self.assertEqual(self.trial(h, t, lambda tree: ['sleep', '9'])[0], 1)
            self.assertEqual(self.left_over(), ([self.git('worktree', 'list').splitlines()[0]], ''))

    def test_a_gate_out_of_time_fails(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        real = subprocess.run

        def slow(argv, *a, **k):
            if argv[0] == 'sleep':
                raise subprocess.TimeoutExpired(argv, 1)
            return real(argv, *a, **k)
        with unittest.mock.patch.object(subprocess, 'run', slow):
            self.assertEqual(self.trial(h, t, lambda tree: ['sleep', '9']), (1, ['trial failed: the gates ran out of time']))

    def test_a_gate_printing_what_is_not_text_cannot_run(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        code, lines = self.trial(h, t, running("printf '\\377'; exit 1"))
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertTrue(lines[0].startswith('cannot run: '), lines)
        self.assertEqual(self.left_over(), ([self.git('worktree', 'list').splitlines()[0]], ''))

    def test_a_head_holding_the_tip_still_runs_the_gate(self):
        t = self.commit({'a.txt': 'a'})
        self.git('checkout', '-q', '-b', 'head')
        h = self.commit({'b.txt': 'b'})
        marker = os.path.join(self.dir.name, 'ran')
        self.assertEqual(self.trial(h, t, running('touch ' + marker))[0], 0)
        self.assertTrue(os.path.exists(marker))

    def test_bad_input_and_a_missing_git_cannot_run(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        for head, tip in (('abc123', t), (h[:12], t), (h, t[:12]), (h, t.upper()), ('-' + h[1:], t), (h, '-' + t[1:]), ('0' * 40, t), (h, '0' * 40)):
            with self.subTest(head=head, tip=tip):
                code, lines = self.trial(head, tip, running('true'))
                self.assertEqual((code, len(lines)), (2, 1))
                self.assertTrue(lines[0].startswith('cannot run: '), lines)
        with unittest.mock.patch.dict(os.environ, {'PATH': ''}):
            code, lines = self.trial(h, t, running('true'))
        self.assertEqual((code, len(lines)), (2, 1))

    def test_a_trial_leaves_the_refs_and_the_checkout_as_they_were(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        before = (self.git('for-each-ref'), self.git('status', '--porcelain'), self.git('rev-parse', 'HEAD'))
        for script, want in (('true', 0), ('exit 1', 1)):
            self.assertEqual(self.trial(h, t, running(script))[0], want)
            self.assertEqual((self.git('for-each-ref'), self.git('status', '--porcelain'), self.git('rev-parse', 'HEAD')), before)

    def test_the_trial_gate_runs_in_the_tree_of_the_tip_plus_the_head(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        seen = []
        self.assertEqual(self.trial(h, t, lambda tree: seen.append(tree) or ['sh', '-c', 'git rev-parse HEAD^1 HEAD^2 > ' + os.path.join(self.dir.name, 'parents')])[0], 0)
        self.assertEqual(pathlib.Path(self.dir.name, 'parents').read_text().split(), [t, h])
        self.assertNotEqual(seen[0], self.repo)

    def test_a_directory_that_is_no_repository_cannot_run(self):
        b, t, h = self.scenario({'x': '1'}, {'a.txt': 'a'}, {'b.txt': 'b'})
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        for directory in (plain.name, os.path.join(plain.name, 'absent')):
            with self.subTest(directory=directory):
                code, lines = self.trial(h, t, running('true'), directory)
                self.assertEqual((code, len(lines)), (2, 1))
                self.assertTrue(lines[0].startswith('cannot run: '), lines)

    def test_this_profile_names_one_blocking_trial_gate(self):
        with open(os.path.join(os.path.dirname(HERE), 'factory.toml'), 'rb') as handle:
            gates = tomllib.load(handle)['gates']
        self.assertEqual([g for g in gates if g.get('job') == 'merge-trial'],
                         [{'name': 'merge-trial', 'argv': ['make', 'fast', 'ALL=1'], 'phase': 'ci', 'job': 'merge-trial',
                           'blocking': True, 'timeout': 1800}])
        self.assertEqual(gates[-1]['name'], 'merge-trial')


if __name__ == '__main__':
    unittest.main()
