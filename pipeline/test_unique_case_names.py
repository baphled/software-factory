"""A class of a top-level pipeline/test_*.py defines each of its cases once: Python keeps the last def of a name, so a
repeat hides the first case and the spec's count does not show it. It reads files and runs no other process."""
import ast
import collections
import glob
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def repeats(path, source):
    """FILE: CLASS.CASE for each case name (a def that starts with test) that a class body defines twice."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef):
            names = collections.Counter(item.name for item in node.body
                                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                                        and item.name.startswith('test'))
            found += ['%s: %s.%s' % (os.path.basename(path), node.name, name) for name, n in names.items() if n > 1]
    return sorted(found)


class CaseNames(unittest.TestCase):
    def test_no_class_of_a_pipeline_spec_defines_a_case_twice(self):
        for source, want in (('class A:\n def test_x(self): pass\n def test_x(self): pass\n', ['t.py: A.test_x']),
                             ('class A:\n class B:\n  def test_x(self): pass\n  def test_x(self): pass\n',
                              ['t.py: B.test_x']),
                             ('class A:\n def helper(self): pass\n def helper(self): pass\n', []),
                             ('class A:\n def test_x(self): pass\nclass B:\n def test_x(self): pass\n', [])):
            with self.subTest(source=source):
                self.assertEqual(repeats('t.py', source), want)
        specs = sorted(glob.glob(os.path.join(HERE, 'test_*.py')))
        self.assertIn(os.path.join(HERE, 'test_check_metadata.py'), specs)
        found = []
        for path in specs:
            with open(path, encoding='utf-8') as handle:
                found += repeats(path, handle.read())
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
