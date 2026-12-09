"""pipeline/checks/budget.py: select a pull request's review budget from a trusted policy file by change kind.

Ported from the behaviour of the first project's selector (its specs, translated); the names it held are the project's
data here: the policy's key prefix (`checks.budget_prefix`) and the title-type to branch-prefix map
(`checks.change_kinds`). Neither a label nor a candidate file can change the budget; every doubt fails closed.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from checks import budget

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'budget.py')
KINDS = 'feat=feature fix=fix chore=chore docs=docs refactor=refactor test=test perf=perf revert=revert'
PREFIX = 'EXAMPLE_PR_MAX'
POLICY = '''EXAMPLE_PR_MAX_LINES=600
EXAMPLE_PR_MAX_LINES_FEAT=1200
EXAMPLE_PR_MAX_LINES_FIX=800
EXAMPLE_PR_MAX_LINES_REFACTOR=900
'''
FILES_POLICY = '''EXAMPLE_PR_MAX_LINES=600
EXAMPLE_PR_MAX_LINES_FEAT=1200
EXAMPLE_PR_MAX_FILES=10
EXAMPLE_PR_MAX_FILES_FEAT=15
'''


def lines(policy, title, branch=None):
    return budget.select(policy, PREFIX + '_LINES', KINDS, title, branch)


def files(policy, title, branch=None):
    return budget.select(policy, PREFIX + '_FILES', KINDS, title, branch)


class Selection(unittest.TestCase):
    def test_a_feature_receives_the_larger_budget(self):
        self.assertEqual(lines(POLICY, 'feat(app): streaming loop', 'feature/stream'), 1200)

    def test_a_fix_has_its_own_budget(self):
        self.assertEqual(lines(POLICY, 'fix(store): replay text', 'fix/replay'), 800)

    def test_a_kind_without_an_override_uses_the_default(self):
        self.assertEqual(lines(POLICY, 'chore(ci): tidy guard', 'chore/ci'), 600)

    def test_a_title_and_branch_that_disagree_cannot_claim_the_larger_budget(self):
        with self.assertRaisesRegex(budget.ClassificationError, 'disagree'):
            lines(POLICY, 'feat(app): larger budget', 'chore/ci')

    def test_an_unrecognised_type_fails_closed(self):
        for title in ('feature: bad', 'v1.2.3 release aggregate', 'Feat: x', 'feat:x', 'feat(App): x', 'feat: ', ''):
            with self.assertRaisesRegex(budget.ClassificationError, 'Conventional', msg=title):
                lines(POLICY, title, 'feature/ci')

    def test_a_type_the_project_did_not_map_fails_closed(self):
        with self.assertRaisesRegex(budget.ClassificationError, 'Conventional'):
            lines(POLICY, 'style: spacing', 'style/x')

    def test_a_breaking_marker_and_a_scope_with_digits_and_hyphens_classify(self):
        self.assertEqual(lines(POLICY, 'feat(ci-2)!: wide', 'feature/w'), 1200)

    def test_a_push_without_a_branch_uses_the_commit_type_alone(self):
        self.assertEqual(lines(POLICY, 'feat(app): squash merged'), 1200)

    def test_an_empty_branch_is_a_branch_that_disagrees(self):
        with self.assertRaisesRegex(budget.ClassificationError, 'disagree'):
            lines(POLICY, 'fix: x', '')

    def test_only_the_first_segment_of_the_branch_is_its_kind(self):
        self.assertEqual(lines(POLICY, 'fix: x', 'fix/a/b'), 800)
        with self.assertRaisesRegex(budget.ClassificationError, 'disagree'):
            lines(POLICY, 'fix: x', 'fixes/a')

    def test_an_invalid_budget_fails_closed(self):
        for bad in ('unlimited', '0', '-1', '01', '1000000', '', ' 5', '１２'):
            with self.assertRaisesRegex(ValueError, 'Invalid', msg=repr(bad)):
                lines(POLICY.replace('=1200', '=' + bad), 'feat(app): t', 'feature/t')

    def test_the_largest_accepted_budget_is_999999(self):
        self.assertEqual(lines(POLICY.replace('=1200', '=999999'), 'feat(app): t', 'feature/t'), 999999)

    def test_a_missing_budget_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            files(POLICY, 'feat(app): wider paths', 'feature/wide')

    def test_a_duplicate_key_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            lines(POLICY + 'EXAMPLE_PR_MAX_LINES=99999\n', 'fix: test', 'fix/test')

    def test_a_malformed_line_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'Malformed'):
            files('EXAMPLE_PR_MAX_FILES\n', 'feat(app): wider paths', 'feature/wide')

    def test_comments_and_blank_lines_are_ignored_and_values_are_taken_as_written(self):
        self.assertEqual(lines('# a\n\n  EXAMPLE_PR_MAX_LINES=7  \n', 'fix: x', 'fix/x'), 7)

    def test_a_key_with_spaces_around_the_equals_is_not_the_key(self):
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            lines('EXAMPLE_PR_MAX_LINES = 7\n', 'fix: x', 'fix/x')

    def test_the_files_budget_is_selected_with_the_same_rules(self):
        self.assertEqual(files(FILES_POLICY, 'feat(app): serve skeleton', 'feature/serve'), 15)
        self.assertEqual(files(FILES_POLICY, 'fix(store): replay text', 'fix/replay'), 10)
        with self.assertRaisesRegex(budget.ClassificationError, 'disagree'):
            files(FILES_POLICY, 'feat(app): wider paths', 'chore/ci')

    def test_the_lines_and_files_budgets_are_independent(self):
        self.assertEqual(lines(FILES_POLICY, 'feat(app): serve skeleton', 'feature/serve'), 1200)
        self.assertEqual(files(FILES_POLICY, 'feat(app): serve skeleton', 'feature/serve'), 15)


class Kinds(unittest.TestCase):
    def test_the_map_is_read_in_order(self):
        self.assertEqual(budget.parse_kinds('feat=feature fix=fix'), {'feat': 'feature', 'fix': 'fix'})

    def test_a_map_that_is_empty_or_malformed_is_refused(self):
        for bad in ('', ' ', 'feat', 'feat=', '=feature', 'Feat=feature', 'feat=Feature', 'feat=a=b', 'feat=a feat=b',
                    'fe1=x', 'feat=a/b'):
            with self.assertRaises(ValueError, msg=bad):
                budget.parse_kinds(bad)


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='budget.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.policy = os.path.join(self.tmp, 'budgets')

    def run_check(self, *args, policy=POLICY, cwd=None):
        if policy is not None:
            with open(self.policy, 'w', encoding='utf-8') as handle:
                handle.write(policy)
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--policy', self.policy, '--prefix', PREFIX,
                               '--kinds', KINDS, *args], capture_output=True, text=True, cwd=cwd or self.tmp)
        return done.returncode, done.stdout, done.stderr

    def test_a_selection_prints_the_number_and_exits_zero(self):
        self.assertEqual(self.run_check('--title', 'fix(store): replay text', '--branch', 'fix/replay'),
                         (0, '800\n', ''))

    def test_files_selects_the_changed_path_budget(self):
        self.assertEqual(self.run_check('--title', 'feat(app): serve', '--branch', 'feature/serve', '--files',
                                        policy=FILES_POLICY), (0, '15\n', ''))

    def test_an_unclassifiable_subject_exits_two(self):
        code, out, err = self.run_check('--title', 'v1.2.3 release aggregate')
        self.assertEqual((code, out, err), (2, '', 'PR review budget blocked: Conventional change type is required\n'))

    def test_a_title_and_branch_that_disagree_exit_two(self):
        self.assertEqual(self.run_check('--title', 'feat: x', '--branch', 'chore/ci')[0], 2)

    def test_a_malformed_policy_exits_one(self):
        self.assertEqual(self.run_check('--title', 'feat: x', policy='EXAMPLE_PR_MAX_LINES\n')[0], 1)

    def test_a_missing_policy_file_exits_one(self):
        self.assertEqual(self.run_check('--title', 'feat: x', policy=None)[0], 1)

    def test_a_policy_over_one_mebibyte_exits_one_unread(self):
        code, _, err = self.run_check('--title', 'feat: x', policy='# ' + 'x' * (1 << 20) + '\n' + POLICY)
        self.assertEqual((code, 'larger than' in err), (1, True))

    def test_a_policy_that_is_not_utf8_exits_one(self):
        with open(self.policy, 'wb') as handle:
            handle.write(b'EXAMPLE_PR_MAX_LINES=\xff\n')
        self.assertEqual(self.run_check('--title', 'feat: x', policy=None)[0], 1)

    def test_a_map_or_prefix_that_is_empty_or_malformed_exits_one(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--policy', self.policy, '--prefix', '', '--kinds', KINDS,
                               '--title', 'fix: x'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--policy', self.policy, '--prefix', 'a b', '--kinds', KINDS,
                               '--title', 'fix: x'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--policy', self.policy, '--prefix', PREFIX, '--kinds', '',
                               '--title', 'fix: x'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)

    def test_the_policy_can_be_read_from_a_commit_so_the_change_cannot_loosen_it(self):
        repo = os.path.join(self.tmp, 'repo')
        for args in (['init', '-q', repo], ['-C', repo, 'config', 'user.name', 't'],
                     ['-C', repo, 'config', 'user.email', 't@t'], ['-C', repo, 'config', 'commit.gpgsign', 'false']):
            subprocess.run(['git', *args], check=True, capture_output=True)
        with open(os.path.join(repo, 'budgets'), 'w', encoding='utf-8') as handle:
            handle.write(POLICY)
        subprocess.run(['git', '-C', repo, 'add', '-A'], check=True)
        subprocess.run(['git', '-C', repo, 'commit', '-qm', 'x'], check=True, capture_output=True)
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], check=True, capture_output=True,
                             text=True).stdout.strip()
        with open(os.path.join(repo, 'budgets'), 'w', encoding='utf-8') as handle:
            handle.write(POLICY.replace('=800', '=999999'))
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--policy', 'budgets', '--at', sha, '--prefix', PREFIX,
                               '--kinds', KINDS, '--title', 'fix: x', '--branch', 'fix/x'], capture_output=True,
                              text=True, cwd=repo)
        self.assertEqual((done.returncode, done.stdout), (0, '800\n'))

    def test_at_takes_only_a_full_commit_id(self):
        self.assertEqual(self.run_check('--title', 'fix: x', '--at=--output=x', policy=POLICY)[0], 1)

    def test_title_and_policy_are_required(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--prefix', PREFIX, '--kinds', KINDS],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)


if __name__ == '__main__':
    unittest.main()
