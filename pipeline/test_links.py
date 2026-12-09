"""The links checker (`_tools/links.py`, copied from the ICM skill, MIT) finds no broken link or input path in this
repository, and skips a `$VAR` placeholder the way it skips a `{placeholder}`, while still reporting a real break."""

import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKER = os.path.join(ROOT, '_tools', 'links.py')


def run(root):
    """Run the checker on a tree in isolated mode; return (exit code, output lines)."""
    done = subprocess.run([sys.executable, '-I', CHECKER, root], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout.splitlines()


class LinksTest(unittest.TestCase):
    def test_the_repository_has_no_broken_link_or_input_path(self):
        code, lines = run(ROOT)
        self.assertEqual((code, lines[:-1]), (0, []))

    def test_a_dollar_variable_in_a_link_or_an_input_is_skipped_and_a_real_break_is_not(self):
        with tempfile.TemporaryDirectory() as tree:
            with open(os.path.join(tree, 'page.md'), 'w', encoding='utf-8') as handle:
                handle.write('# Page\n\nSee [work]($W/body.md) and [gone](missing.md).\n\n## Inputs\n'
                             '- Reference: `$W/$K.sid`\n- Reference: `nowhere/file.md`\n')
            code, lines = run(tree)
        self.assertEqual((code, lines[:-1]), (1, ['page.md: missing.md', 'page.md: input `nowhere/file.md`']))


if __name__ == '__main__':
    unittest.main()
