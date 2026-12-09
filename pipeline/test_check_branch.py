"""pipeline/checks/branch.py: a branch name against the pattern a project names (`checks.branch_pattern`).

The name must match the whole pattern (`re.fullmatch`, ASCII classes), so a trailing line break or a Unicode digit
cannot slip through an anchor; an empty or invalid pattern, no name, or a detached HEAD is exit 2, never a pass.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from checks import branch

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'branch.py')
PATTERN = r'^(feature|fix|chore)/[a-z0-9]+(-[a-z0-9]+)*(-[0-9]{8})?$'


class Matching(unittest.TestCase):
    def test_a_conforming_name_matches(self):
        for name in ('feature/session-engine', 'fix/a', 'chore/ci-gates-20261028', 'fix/x1-y2-z3'):
            self.assertTrue(branch.conforms(PATTERN, name), name)

    def test_a_name_that_breaks_the_convention_does_not_match(self):
        for name in ('', 'main', 'patch-1', 'Feature/x', 'feature/Session', 'feature/a_b', 'feature_a/b',
                     'feature/a--b', 'feature/-a', 'feature/a-', 'feature/a/b', 'other/x', ' fix/a', 'fix/a '):
            self.assertFalse(branch.conforms(PATTERN, name), repr(name))

    def test_a_trailing_line_break_is_part_of_the_name(self):
        self.assertFalse(branch.conforms(PATTERN, 'fix/a\n'))

    def test_a_unicode_digit_is_not_a_digit_of_the_pattern(self):
        self.assertFalse(branch.conforms(r'^fix/a-\d{2}$', 'fix/a-\u0661\u0662'))
        self.assertTrue(branch.conforms(r'^fix/a-\d{2}$', 'fix/a-12'))

    def test_a_pattern_without_anchors_still_covers_the_whole_name(self):
        self.assertFalse(branch.conforms('fix/[a-z]+', 'xx-fix/a'))
        self.assertFalse(branch.conforms('fix/[a-z]+', 'fix/a-b'))
        self.assertTrue(branch.conforms('fix/[a-z]+', 'fix/ab'))

    def test_a_pattern_that_does_not_compile_is_refused(self):
        with self.assertRaises(ValueError):
            branch.conforms('(', 'x')


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='branch.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)

    def run_check(self, *args, cwd=None):
        done = subprocess.run([sys.executable, '-I', SCRIPT, *args], capture_output=True, text=True,
                              cwd=cwd or self.tmp)
        return done.returncode, done.stdout, done.stderr

    def test_a_conforming_branch_exits_zero_and_says_so(self):
        self.assertEqual(self.run_check('--pattern', PATTERN, '--branch', 'fix/a'), (0, 'Branch name OK: fix/a\n', ''))

    def test_a_branch_that_does_not_conform_exits_one_naming_the_pattern(self):
        self.assertEqual(self.run_check('--pattern', PATTERN, '--branch', 'Fix/A'),
                         (1, '', "Branch 'Fix/A' does not match the project's branch pattern %s\n" % PATTERN))

    def test_a_name_that_starts_with_a_dash_is_a_name_not_an_option(self):
        self.assertEqual(self.run_check('--pattern', PATTERN, '--branch=-fix')[0], 1)

    def test_an_empty_name_does_not_conform(self):
        self.assertEqual(self.run_check('--pattern', PATTERN, '--branch=')[0], 1)

    def test_an_empty_pattern_is_exit_two(self):
        self.assertEqual(self.run_check('--pattern', '', '--branch', 'fix/a')[0], 2)

    def test_a_pattern_that_does_not_compile_is_exit_two(self):
        self.assertEqual(self.run_check('--pattern', '(', '--branch', 'fix/a')[0], 2)

    def test_a_name_and_current_together_or_neither_is_exit_two(self):
        self.assertEqual(self.run_check('--pattern', PATTERN, '--branch', 'a', '--current')[0], 2)
        self.assertEqual(self.run_check('--pattern', PATTERN)[0], 2)

    def test_current_reads_the_checked_out_branch(self):
        subprocess.run(['git', 'init', '-q', '-b', 'fix/here', self.tmp], check=True)
        self.assertEqual(self.run_check('--pattern', PATTERN, '--current'), (0, 'Branch name OK: fix/here\n', ''))

    def test_current_on_a_detached_head_or_outside_a_repository_is_exit_two(self):
        self.assertEqual(self.run_check('--pattern', PATTERN, '--current')[0], 2)
        subprocess.run(['git', 'init', '-q', '-b', 'fix/here', self.tmp], check=True)
        subprocess.run(['git', '-C', self.tmp, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false',
                        'commit', '-q', '--allow-empty', '-m', 'x'], check=True)
        subprocess.run(['git', '-C', self.tmp, 'checkout', '-q', '--detach'], check=True)
        self.assertEqual(self.run_check('--pattern', PATTERN, '--current')[0], 2)


if __name__ == '__main__':
    unittest.main()
