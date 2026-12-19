"""pr_body.py: a pull request body must carry every heading of the template, each with text of its own."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'checks', 'pr_body.py')
GOOD = '## What\nx\n\n## Why\ny\n\n## How it is checked\nz\n\n## Not in this change\nnothing\n'


def run(body, *args):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'body.md')
        with open(path, 'w') as handle:
            handle.write(body)
        done = subprocess.run([sys.executable, '-I', CHECK, '--file', path, *args], capture_output=True, text=True)
    return done.returncode, done.stderr


class PrBody(unittest.TestCase):
    def test_a_body_with_every_heading_and_text_passes(self):
        self.assertEqual(run(GOOD)[0], 0)

    def test_a_one_line_body_fails_naming_each_missing_heading(self):
        code, err = run('Job x; check.md: pass.')
        self.assertEqual(code, 1)
        for heading in ('What', 'Why', 'How it is checked', 'Not in this change'):
            self.assertIn('missing: ## ' + heading, err)

    def test_a_heading_holding_only_a_comment_or_nothing_fails(self):
        code, err = run(GOOD.replace('\ny\n', '\n<!-- explain -->\n'))
        self.assertEqual((code, 'empty: ## Why' in err), (1, True))

    def test_headings_out_of_order_fail(self):
        self.assertEqual(run('## Why\ny\n\n## What\nx\n\n## How it is checked\nz\n\n## Not in this change\nn\n')[0], 1)

    def test_a_repeated_heading_fails(self):
        self.assertEqual(run('## What\n\n## What\nx\n' + GOOD[len('## What\nx\n'):])[0], 1)

    def test_the_unfilled_template_fails(self):
        with open(os.path.join(HERE, '..', '.github', 'pull_request_template.md')) as handle:
            self.assertEqual(run(handle.read())[0], 1)

    def test_both_body_templates_share_headings_and_ask_for_the_plain_title(self):
        def read(*parts):
            with open(os.path.join(HERE, '..', *parts)) as handle:
                return handle.read()
        texts = [read('templates', 'body.md'), read('.github', 'pull_request_template.md')]
        headings = [re.findall(r'^## .*$', text, re.M) for text in texts]
        self.assertEqual(headings[0], headings[1])
        for text in texts:
            self.assertIn('plain title, with its code in a trailing bracket', ' '.join(text.split()))
        msg = ' '.join(read('templates', 'msg.txt').split())
        self.assertTrue(msg.startswith('type(scope): '))
        self.assertIn('names the work in plain words, with a code only as a trailing bracket', msg)

    def test_the_headings_come_from_a_template_when_one_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 't.md')
            with open(path, 'w') as handle:
                handle.write('## Summary\n\n## Evidence\n')
            self.assertEqual(run('## Summary\na\n\n## Evidence\nb\n', '--template', path)[0], 0)
            self.assertEqual(run(GOOD, '--template', path)[0], 1)

    def test_an_unreadable_file_or_a_template_without_headings_is_exit_two(self):
        done = subprocess.run([sys.executable, '-I', CHECK, '--file', '/nonexistent'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 't.md')
            open(path, 'w').close()
            self.assertEqual(run(GOOD, '--template', path)[0], 2)


if __name__ == '__main__':
    unittest.main()
