"""The exit codes of the four generic checks, as `stages/00-project-contract.md` ("The generic checks") states them.

A key left empty is never a pass: subject and branch exit 2; budget and size exit 1. Budget's exit 2 means it cannot
classify the change, and size's exit 2 is a usage error. Each spec runs the command as a gate would.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, 'checks')
KINDS = 'feat=feature fix=fix'


def run(name, *args):
    return subprocess.run([sys.executable, '-I', os.path.join(CHECKS, name), *args], capture_output=True, text=True,
                          cwd='/tmp').returncode


class EmptyKey(unittest.TestCase):
    def test_subject_with_an_empty_policy_path_is_exit_two(self):
        self.assertEqual(run('subject.py', '--config', '', '--header', 'feat: x'), 2)

    def test_branch_with_an_empty_pattern_is_exit_two(self):
        self.assertEqual(run('branch.py', '--pattern', '', '--branch', 'x'), 2)

    def test_budget_with_an_empty_policy_path_is_exit_one(self):
        self.assertEqual(run('budget.py', '--policy', '', '--prefix', 'X_PR_MAX', '--kinds', KINDS, '--title', 'feat: x'), 1)

    def test_budget_with_an_empty_prefix_is_exit_one(self):
        self.assertEqual(run('budget.py', '--policy', 'p', '--prefix', '', '--kinds', KINDS, '--title', 'feat: x'), 1)

    def test_budget_with_empty_kinds_is_exit_one(self):
        self.assertEqual(run('budget.py', '--policy', 'p', '--prefix', 'X_PR_MAX', '--kinds', '', '--title', 'feat: x'), 1)

    def test_size_with_an_empty_limit_is_exit_two_as_a_usage_error(self):
        self.assertEqual(run('size.py', '--base', 'b', '--head', 'h', '--max-lines', '', '--max-files', '3'), 2)


class OtherCodes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='exits.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.policy = os.path.join(self.tmp, 'budgets')
        with open(self.policy, 'w', encoding='utf-8') as handle:
            handle.write('X_PR_MAX_LINES=100\n')

    def budget(self, title, branch=None):
        extra = ['--branch', branch] if branch else []
        return run('budget.py', '--policy', self.policy, '--prefix', 'X_PR_MAX', '--kinds', KINDS, '--title', title, *extra)

    def test_budget_that_finds_a_limit_is_exit_zero(self):
        self.assertEqual(self.budget('feat: x'), 0)

    def test_budget_with_no_conventional_type_cannot_classify_and_is_exit_two(self):
        self.assertEqual(self.budget('just words'), 2)

    def test_budget_with_a_title_and_branch_that_disagree_is_exit_two(self):
        self.assertEqual(self.budget('feat: x', 'fix/y'), 2)

    def test_budget_with_an_unreadable_policy_is_exit_one(self):
        self.assertEqual(run('budget.py', '--policy', self.tmp + '/none', '--prefix', 'X_PR_MAX', '--kinds', KINDS,
                             '--title', 'feat: x'), 1)

    def test_size_with_head_and_live_together_is_exit_two(self):
        self.assertEqual(run('size.py', '--base', 'b', '--head', 'h', '--live', '--max-lines', '1', '--max-files', '1'), 2)

    def test_size_that_cannot_measure_is_exit_one(self):
        self.assertEqual(run('size.py', '--base', 'b', '--head', 'h', '--max-lines', '1', '--max-files', '1'), 1)
