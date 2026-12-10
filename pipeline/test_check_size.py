"""pipeline/checks/size.py: bound the complete committed review diff, or the working tree against a base.

Ported from the behaviour of the first project's checker (its specs, translated, on real git repositories). The limits
are given, never defaulted or read from the environment (the project's budget is its data: checks.budgets, selected by
budget.py). What the specs fix: every changed path counts (renames count their additions, empty files, gitlinks,
unusual names), added lines are counted (removed lines are free) whatever the path or attributes say, binary and minified content
counts by bytes, a blob over 1 MiB fails closed, a base that is not an ancestor or not a commit fails closed, and a
base given as an option cannot inject one.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'size.py')
LINES, FILES = 50, 10


class Repository(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='size.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(self.root)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('commit', '--allow-empty', '-qm', 'fixture base')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True)

    def write(self, path, data):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as handle:
            handle.write(data if isinstance(data, bytes) else data.encode())

    def settle(self):
        """Commit what is written and make it the new base."""
        self.git('add', '-A')
        self.git('commit', '--allow-empty', '-qm', 'fixture step')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def measure(self, *extra, base=None, lines=LINES, files=FILES, cwd=None):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', self.base if base is None else base, '--max-lines', str(lines),
                               '--max-files', str(files), *extra], cwd=cwd or self.root, capture_output=True, text=True)
        return done

    def check(self, expected, *, stage=True, base=None, **limits):
        if stage:
            self.git('add', '-A')
        self.git('commit', '--allow-empty', '-qm', 'fixture candidate')
        done = self.measure('--head', self.git('rev-parse', 'HEAD').strip(), base=base, **limits)
        self.assertEqual(done.returncode, expected, done.stdout + done.stderr)
        return done


class Committed(Repository):
    def test_the_exact_line_boundary_passes(self):
        self.write('source.go', 'line\n' * LINES)
        self.check(0)

    def test_one_line_over_fails_and_says_what_was_counted(self):
        self.write('source.go', 'line\n' * (LINES + 1))
        done = self.check(1)
        self.assertEqual(json.loads(done.stdout), {
            'totals': {'files': 1, 'changed_lines': LINES + 1, 'changed_bytes': 5 * (LINES + 1)},
            'limits': {'files': FILES, 'changed_lines': LINES, 'changed_bytes': 131072},
            'exceeded': ['changed_lines']})
        self.assertEqual(done.stderr, 'Split into one bounded behaviour with its tests per PR.\n')

    def test_the_exact_file_boundary_passes_and_an_empty_file_still_counts(self):
        for number in range(FILES):
            self.write(str(number), '')
        self.check(0)
        self.write('one-more', '')
        self.check(1)

    def test_only_additions_count_in_a_replacement(self):
        self.write('source.go', 'old\n' * (LINES // 2 + 1))
        self.settle()
        self.write('source.go', 'new\n' * (LINES // 2 + 1))
        self.check(0)

    def test_a_pure_deletion_is_free_above_the_limit(self):
        self.write('doomed.go', 'line\n' * (LINES + 1))
        self.settle()
        os.unlink(os.path.join(self.root, 'doomed.go'))
        self.check(0)

    def test_a_deletion_at_the_boundary_passes(self):
        self.write('doomed.go', 'line\n' * LINES)
        self.settle()
        os.unlink(os.path.join(self.root, 'doomed.go'))
        self.check(0)

    def test_tests_docs_lockfiles_and_attributes_cannot_hide_lines(self):
        for path in ('unit_test.go', 'guide.md', 'go.sum', 'deps.lock'):
            self.write(path, 'line\n' * (LINES // 4 + 1))
        self.write('.gitattributes', '* -diff\n')
        self.check(1)

    def test_a_rename_counts_only_its_additions(self):
        self.write('before.go', 'line\n' * (LINES // 2 + 1))
        self.settle()
        os.rename(os.path.join(self.root, 'before.go'), os.path.join(self.root, 'after.go'))
        self.check(0)

    def test_a_replaced_binary_counts_only_its_new_bytes(self):
        self.write('fixture.bin', b'\0' * 65536)
        self.settle()
        self.write('fixture.bin', b'\0\1' * 32768)
        done = self.measure('--live', base='HEAD')
        self.assertEqual(json.loads(done.stdout.splitlines()[0])['totals']['changed_bytes'], 65536)

    def test_binary_content_counts_by_bytes_at_the_boundary(self):
        self.write('fixture.bin', b'\0' * 131072)
        self.check(0)
        self.write('fixture.bin', b'\0' * 131073)
        self.check(1)

    def test_minified_text_cannot_hide_behind_one_line(self):
        self.write('minified.js', b'x' * 131073)
        self.check(1)

    def test_a_blob_over_one_mebibyte_fails_closed(self):
        self.write('one-line.txt', b'x' * 1048577)
        self.check(1)

    def test_a_base_that_is_not_an_ancestor_requires_a_refresh(self):
        self.git('checkout', '-qb', 'other')
        self.git('commit', '--allow-empty', '-qm', 'fixture alternate target')
        other = self.git('rev-parse', 'HEAD').strip()
        self.git('checkout', '-q', '--detach', self.base)
        done = self.check(1, base=other)
        self.assertIn('Base is not an ancestor', done.stderr)

    def test_a_gitlink_cannot_be_hidden_as_zero_lines(self):
        self.git('update-index', '--add', '--cacheinfo', '160000', self.base, 'submodule')
        self.check(1, stage=False)

    def test_a_candidate_submodule_ignore_setting_cannot_hide_a_gitlink(self):
        self.write('.gitmodules', '[submodule "nested"]\n path = nested\n ignore = all\n')
        self.git('add', '.gitmodules')
        self.git('update-index', '--add', '--cacheinfo', '160000', self.base, 'nested')
        self.check(1, stage=False)

    def test_a_local_submodule_ignore_setting_cannot_hide_a_gitlink(self):
        self.git('config', 'diff.ignoreSubmodules', 'all')
        self.git('update-index', '--add', '--cacheinfo', '160000', self.base, 'nested')
        self.check(1, stage=False)

    def test_an_unusual_file_name_is_not_ignored(self):
        self.write('space and\nnewline.go', 'line\n' * (LINES + 1))
        self.check(1)

    def test_an_unresolved_base_fails_closed(self):
        self.check(1, base='f' * 40)

    def test_a_base_that_is_not_a_full_commit_id_is_refused(self):
        for base in ('HEAD', self.base[:12], self.base.upper(), ''):
            self.assertEqual(self.measure('--head', self.base, base=base).returncode, 1, base)

    def test_a_base_given_as_an_option_is_a_usage_error(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', '--all', '--head', self.base, '--max-lines', '5',
                               '--max-files', '5'], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)

    def test_the_head_is_required_unless_live(self):
        self.assertEqual(self.measure().returncode, 2)

    def test_the_limits_are_required_and_must_be_positive_integers_of_six_digits_at_most(self):
        for args in ([], ['--max-lines', '5'], ['--max-files', '5']):
            done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', self.base, '--head', self.base, *args],
                                  cwd=self.root, capture_output=True, text=True)
            self.assertEqual(done.returncode, 2, args)
        for bad in ('0', '-1', '01', '1000000', 'x', ''):
            self.assertEqual(self.measure('--head', self.base, lines=bad).returncode, 2, bad)

    def test_the_environment_cannot_change_the_limits(self):
        self.write('source.go', 'line\n' * (LINES + 1))
        self.git('add', '-A')
        self.git('commit', '-qm', 'fixture candidate')
        env = dict(os.environ, MAX_LINES='999999', PR_MAX_LINES='999999', DEMO_PR_MAX_LINES='999999')
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', self.base, '--head',
                               self.git('rev-parse', 'HEAD').strip(), '--max-lines', str(LINES), '--max-files',
                               str(FILES)], cwd=self.root, env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)

    def test_no_repository_fails_closed_with_the_reason(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', self.base, '--head', self.base,
                               '--max-lines', '5', '--max-files', '5'], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stderr.startswith('PR size check failed: '), done.stderr)


class Live(Repository):
    def test_staged_unstaged_and_untracked_changes_are_counted_against_the_base(self):
        self.write('staged.txt', 'a\n' * 3)
        self.git('add', 'staged.txt')
        self.write('tracked.txt', 'x\n')
        self.settle()
        self.write('tracked.txt', 'y\n')            # unstaged: one removed (free), one added
        self.write('untracked.txt', 'u\n' * 2)      # untracked
        done = self.measure('--live', base='HEAD')
        self.assertEqual(done.returncode, 0, done.stderr)
        first, second = done.stdout.splitlines()
        self.assertEqual(json.loads(first)['totals'], {'files': 2, 'changed_lines': 3, 'changed_bytes': 6})
        self.assertEqual(second, '3/50 lines, 2/10 files \u2014 OK')

    def test_a_working_tree_over_the_limit_exits_one_saying_by_how_much(self):
        self.write('big.txt', 'line\n' * (LINES + 3))
        done = self.measure('--live', base='HEAD')
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout.splitlines()[1],
                         '%d/50 lines, 1/10 files \u2014 OVER by 3 lines \u2014 split before committing further'
                         % (LINES + 3))
        self.assertEqual(done.stderr, 'Split into one bounded behaviour with its tests per PR.\n')

    def test_live_accepts_a_ref_and_measures_from_a_subfolder_as_from_the_top(self):
        self.write('sub/a.txt', 'a\n' * 4)
        self.write('b.txt', 'b\n' * 5)
        done = self.measure('--live', base='HEAD', cwd=os.path.join(self.root, 'sub'))
        self.assertEqual(json.loads(done.stdout.splitlines()[0])['totals']['changed_lines'], 9)

    def test_live_does_not_change_the_index_or_the_working_tree(self):
        self.write('new.txt', 'a\n')
        before = self.git('status', '--porcelain=v1')
        self.measure('--live', base='HEAD')
        self.assertEqual(self.git('status', '--porcelain=v1'), before)

    def test_a_ref_that_does_not_resolve_fails_closed(self):
        done = self.measure('--live', base='no-such-ref')
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stderr.startswith('PR size check failed: '))

    def test_a_base_that_starts_with_a_dash_is_refused_not_passed_to_git(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base=--all', '--live', '--max-lines', '5',
                               '--max-files', '5'], cwd=self.root, capture_output=True, text=True)
        self.assertEqual((done.returncode, 'not a ref' in done.stderr), (1, True), done.stderr)

    def test_head_and_live_together_are_a_usage_error(self):
        self.assertEqual(self.measure('--live', '--head', self.base).returncode, 2)


if __name__ == '__main__':
    unittest.main()
