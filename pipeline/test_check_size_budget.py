"""pipeline/checks/size_budget.py: the profile's size budget on real git repositories.

The budget and the exclusion rule are read from the profile at the base commit, so a change cannot loosen them. What
the specs fix: only added lines are counted, a moved test file (a path matching `checks.size_moved_tests`) is
not, a new test elsewhere is, a rename counts as its additions, a change at the limit passes and one over fails, and the
check cannot be made (never a pass) with no budget, a base that is no ancestor, a binary file or a profile the loader
refuses.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'size_budget.py')
EXAMPLE = os.path.join(HERE, 'testdata', 'example-profile.toml')


def profile_text(budget=600, moved='["tests/moved/test_*.py"]', kinds=None):
    with open(EXAMPLE, encoding='utf-8') as handle:
        text = handle.read()
    text = text.replace('size_budget = 600', 'size_budget = %d' % budget)
    if kinds:
        text = text.replace('# size_budget_kinds = { feat = 1200 }', 'size_budget_kinds = %s  #' % kinds)
    return text.replace('size_moved_tests = ["tests/moved/test_*.py"]', 'size_moved_tests = %s' % moved)


class SizeBudgetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='sizebudget.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(self.root)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def write(self, path, data):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as handle:
            handle.write(data if isinstance(data, bytes) else data.encode())

    def commit(self, message='step'):
        self.git('add', '-A')
        self.git('commit', '--allow-empty', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def start(self, **profile_args):
        self.write('factory.toml', profile_text(**profile_args))
        return self.commit('base')

    def run_check(self, base, head=None, *extra):
        head = head or self.commit('change')
        done = subprocess.run([sys.executable, '-B', SCRIPT, '--base', base, '--head', head, '--worktree', self.root,
                               *extra], capture_output=True, text=True)
        return done

    def kind_check(self, lines, branch=None, title=None, **profile_args):
        """Exit code and limit of a change of `lines` added lines under the kinds table { feat = 1200 }."""
        shutil.rmtree(self.root)  # a fresh repository per call
        os.makedirs(self.root)
        for args in (('init', '-q'), ('config', 'user.name', 'Synthetic Fixture'),
                     ('config', 'user.email', 'fixture@example.invalid'), ('config', 'commit.gpgsign', 'false')):
            self.git(*args)
        base = self.start(kinds='{ feat = 1200 }', **profile_args)
        self.write('a.txt', 'x\n' * lines)
        extra = (['--branch', branch] if branch else []) + (['--title', title] if title else [])
        done = self.run_check(base, None, *extra)
        return done.returncode, self.numbers(done)['limit'] if done.stdout else None

    def numbers(self, done):
        return json.loads(done.stdout)

    def test_only_added_lines_are_counted(self):
        self.write('a.txt', 'x\n' * 10)
        base = self.start(budget=100)
        self.write('a.txt', 'y\n' * 7)  # 10 deleted (free), 7 added
        done = self.run_check(base)
        self.assertEqual((done.returncode, self.numbers(done)['changed']), (0, 7))

    def test_a_change_at_the_limit_passes_and_one_line_over_fails(self):
        base = self.start(budget=5)
        self.write('a.txt', 'x\n' * 5)
        self.assertEqual(self.run_check(base).returncode, 0)
        self.write('a.txt', 'x\n' * 6)
        self.assertEqual(self.run_check(base).returncode, 1)

    def test_a_moved_test_file_with_deletions_excludes_only_its_added_lines(self):
        self.write('tests/moved/test_big.py', 'x\n' * 30)
        base = self.start(budget=100)
        self.write('tests/moved/test_big.py', 'y\n' * 7)  # 30 deleted (free), 7 added
        done = self.run_check(base)
        self.assertEqual((self.numbers(done)['changed'], self.numbers(done)['excluded']), (0, 7))

    def test_a_moved_test_file_is_not_counted(self):
        base = self.start(budget=10)
        self.write('tests/moved/test_big.py', 'x = 1\n' * 500)
        self.write('a.txt', 'x\n' * 3)
        done = self.run_check(base)
        self.assertEqual((done.returncode, self.numbers(done)['changed'], self.numbers(done)['excluded'],
                          self.numbers(done)['excluded_paths']), (0, 3, 500, ['tests/moved/test_big.py']))

    def test_a_new_test_in_a_file_the_rule_does_not_match_is_counted(self):
        base = self.start(budget=10)
        self.write('tests/new/test_new.py', 'x = 1\n' * 50)
        done = self.run_check(base)
        self.assertEqual((done.returncode, self.numbers(done)['changed']), (1, 50))

    def test_a_rename_counts_only_its_additions(self):
        self.write('old.txt', 'x\n' * 20)
        base = self.start(budget=100)
        self.git('mv', 'old.txt', 'new.txt')
        done = self.run_check(base)
        self.assertEqual(self.numbers(done)['changed'], 20)

    def test_the_budget_is_read_from_the_base_so_the_change_cannot_loosen_it(self):
        base = self.start(budget=5)
        self.write('factory.toml', profile_text(budget=999999))
        self.write('a.txt', 'x\n' * 50)
        self.assertEqual(self.run_check(base).returncode, 1)

    def test_the_exclusion_rule_is_read_from_the_base(self):
        base = self.start(budget=5, moved='[]')
        self.write('factory.toml', profile_text(budget=5, moved='["*"]'))
        self.write('a.txt', 'x\n' * 50)
        self.assertEqual(self.run_check(base).returncode, 1)

    def test_no_budget_set_is_not_a_pass(self):
        base = self.start(budget=0)
        self.write('a.txt', 'x\n')
        done = self.run_check(base)
        self.assertEqual((done.returncode, 'no budget is set' in done.stderr, done.stdout), (1, True, ''))

    def test_a_base_that_is_not_an_ancestor_is_refused(self):
        base = self.start()
        self.git('checkout', '-q', '-b', 'other')
        self.write('b.txt', 'x\n')
        other = self.commit('other')
        self.git('checkout', '-q', '-')
        self.write('a.txt', 'x\n')
        done = self.run_check(other, self.commit('main side'))
        self.assertEqual((done.returncode, 'not an ancestor' in done.stderr), (1, True))
        self.assertTrue(base)

    def test_a_binary_file_is_refused(self):
        base = self.start()
        self.write('blob.bin', b'\0\1\2\3')
        done = self.run_check(base)
        self.assertEqual((done.returncode, 'binary' in done.stderr), (1, True))

    def test_a_profile_the_loader_refuses_is_refused(self):
        self.write('factory.toml', 'schema = "factory-profile-v1"\n')
        base = self.commit('bad profile')
        self.write('a.txt', 'x\n')
        done = self.run_check(base)
        self.assertEqual((done.returncode, 'profile at the base' in done.stderr), (1, True))

    def test_a_short_commit_id_is_a_usage_failure_not_a_pass(self):
        base = self.start()
        done = self.run_check(base[:10], base)
        self.assertEqual((done.returncode, '40-hex' in done.stderr), (1, True))

    def test_a_feat_branch_with_a_feat_title_may_add_1200_lines_and_not_1201(self):
        self.assertEqual(self.kind_check(1200, 'feat/x', 'feat(a): b'), (0, 1200))
        self.assertEqual(self.kind_check(1201, 'feat/x', 'feat: b'), (1, 1200))

    def test_a_fix_branch_or_a_fix_title_stays_at_the_flat_limit(self):
        self.assertEqual(self.kind_check(601, 'fix/x', 'fix: b'), (1, 600))
        self.assertEqual(self.kind_check(601, 'fix/x', 'feat: b'), (1, 600))
        self.assertEqual(self.kind_check(601, 'feat/x', 'fix: b'), (1, 600))
        self.assertEqual(self.kind_check(600, 'feat/x', 'fix: b'), (0, 600))

    def test_without_a_branch_or_a_title_the_flat_limit_applies(self):
        self.assertEqual(self.kind_check(601), (1, 600))
        self.assertEqual(self.kind_check(601, branch='feat/x'), (1, 600))
        self.assertEqual(self.kind_check(601, title='feat: b'), (1, 600))

    def test_a_kind_without_a_title_type_in_the_table_is_the_flat_limit(self):
        self.assertEqual(self.kind_check(601, 'docs/x', 'docs: b'), (1, 600))

    def test_the_key_absent_behaves_as_before(self):
        base = self.start()
        self.write('a.txt', 'x\n' * 601)
        done = self.run_check(base, None, '--branch', 'feat/x', '--title', 'feat: b')
        self.assertEqual((done.returncode, self.numbers(done)['limit']), (1, 600))

    def test_the_kinds_table_is_read_from_the_base_not_the_head(self):
        base = self.start()
        self.write('factory.toml', profile_text(kinds='{ feat = 1200 }'))
        self.write('a.txt', 'x\n' * 601)
        done = self.run_check(base, None, '--branch', 'feat/x', '--title', 'feat: b')
        self.assertEqual((done.returncode, self.numbers(done)['limit']), (1, 600))


if __name__ == '__main__':
    unittest.main()
