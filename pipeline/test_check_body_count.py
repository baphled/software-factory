"""body_count.py: a pull request body must name no count of new or changed cases other than the one given."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'checks', 'body_count.py')
BAD_RED = 'body_count: --red must be a count in ASCII digits\n'
REQUIRED = 'body_count.py: error: the following arguments are required: '


def red(named, wanted):
    return 'red: the body names %s new or changed cases, not %s\n' % (named, wanted)


def passed(wanted):
    return 'PASS: the body names no count of new or changed cases other than %s\n' % wanted


class BodyCount(unittest.TestCase):
    """The check run as a process with `python3 -I`, as pr_body.py's spec does; NO_COLOR keeps argparse plain."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def run3(self, *args, timeout=None):
        env = dict(os.environ, NO_COLOR='1')
        done = subprocess.run([sys.executable, '-I', CHECK, *args], capture_output=True, text=True, env=env,
                              timeout=timeout)
        return done.returncode, done.stdout, done.stderr

    def body(self, text):
        path = os.path.join(self.folder, 'body.md')
        with open(path, 'wb') as handle:
            handle.write(text if isinstance(text, bytes) else text.encode('utf-8'))
        return path

    def check(self, text, wanted, timeout=None):
        return self.run3('--file', self.body(text), '--red', wanted, timeout=timeout)

    def test_a_body_naming_another_count_in_any_form_is_refused_with_one_line(self):
        for text in ('3 new or changed cases', '3  New Or Changed Cases', '3 new or\nchanged cases',
                     '(3 new or changed cases)', '<!-- x --> 3 new or changed cases <!-- y -->',
                     '<!-- open 3 new or changed cases', 'a --> 3 new or changed cases'):
            with self.subTest(text=text):
                self.assertEqual(self.check(text, '2', timeout=10), (1, '', red('3', '2')))

    def test_a_body_naming_no_other_count_passes_whatever_its_zeros_or_comments(self):
        for text, wanted in (('', '2'), ('2 new or changed cases', '2'), ('002 new or changed cases', '2'),
                             ('no count here', '2'), ('<!-- 5 new or changed cases -->', '2'),
                             ('<!--> 3 new or changed cases -->', '2'),
                             ('000 new or changed cases', '0'), ('7 new or changed cases', '07'),
                             ('2 new or changed cases', '002')):
            with self.subTest(text=text, wanted=wanted):
                self.assertEqual(self.check(text, wanted), (0, passed(wanted), ''))

    def test_each_distinct_count_is_one_line_by_value_in_order_of_first_mention(self):
        text = '5 new or changed cases, 3 new or changed cases, 05 new or changed cases, 2 new or changed cases, ' \
               '3 new or changed cases'
        self.assertEqual(self.check(text, '2'), (1, '', red('5', '2') + red('3', '2')))

    def test_a_missing_option_is_exit_2_with_argparses_usage_and_its_last_line(self):
        for args, missing in ((('--file', self.body('')), '--red'), (('--red', '2'), '--file')):
            with self.subTest(missing=missing):
                code, out, err = self.run3(*args)
                self.assertEqual((code, out), (2, ''))
                self.assertTrue(err.startswith('usage: body_count.py'))
                self.assertEqual(err.splitlines()[-1], REQUIRED + missing)

    def test_a_body_that_cannot_be_read_is_exit_2_with_one_line(self):
        folder = os.path.join(self.folder, 'folder')
        os.mkdir(folder)
        for path in (os.path.join(self.folder, 'none.md'), folder, self.body(b'\xff')):
            with self.subTest(path=path):
                code, out, err = self.run3('--file', path, '--red', '2')
                self.assertEqual((code, out), (2, ''))
                self.assertTrue(err.startswith('body_count: cannot read %s: ' % path) and len(err.splitlines()) == 1)
                self.assertEqual(err.count(path), 1)

    def test_a_red_that_is_not_ascii_digits_is_exit_2_before_the_body_is_read(self):
        for wanted in ('', '-1', '1.5', 'x', ' 2', '2 ', '\u0663'):
            with self.subTest(wanted=wanted):
                self.assertEqual(self.check('', wanted), (2, '', BAD_RED))
        self.assertEqual(self.run3('--file', os.path.join(self.folder, 'none.md'), '--red', 'x'), (2, '', BAD_RED))

    def test_a_count_is_not_found_where_none_is_written(self):
        for text in ('x3 new or changed cases', 'x12 new or changed cases', '_3 new or changed cases',
                     '\u00e93 new or changed cases', '1,3 new or changed cases', '3.5 new or changed cases',
                     '3new or changed cases', '3 new cases', '3 new or changed case', '3 new or changed casesx',
                     '3 new or changed cases_', '\u0663 new or changed cases'):
            with self.subTest(text=text):
                self.assertEqual(self.check(text, '9'), (0, passed('9'), ''))

    def test_a_huge_body_is_read_in_bounded_time_and_a_huge_count_is_not_a_traceback(self):
        rows = (('1' * 1000000, 0, passed('2'), ''), ('<!--' * 262144, 0, passed('2'), ''),
                ('9' * 4400 + ' new or changed cases', 1, '', red('9' * 4400, '2')),
                (' ' * 1048576 + '3 new or changed cases', 0, passed('2'), ''))
        for text, code, out, err in rows:
            with self.subTest(size=len(text)):
                self.assertEqual(self.check(text, '2', timeout=30), (code, out, err))


if __name__ == '__main__':
    unittest.main()
