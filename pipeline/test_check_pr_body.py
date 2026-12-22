"""pr_body.py: a pull request body must carry every heading of the template, each with text of its own."""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'checks', 'pr_body.py')
GOOD = '## What\nx\n\n## Why\ny\n\n## How it is checked\nz\n\n## Not in this change\nnothing\n'
BLOCK = 'front matter: the body starts with a front-matter block'
_SPEC = importlib.util.spec_from_file_location('pr_body_front_matter', os.path.join(HERE, 'front_matter.py'))
front_matter = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(front_matter)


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

    def test_a_body_starting_with_a_block_is_refused_with_one_line_naming_it(self):
        for block in ('---\ntags: [job]\n---\n', '---\ntags: [job]\n\n---\n', '---\n---\n',
                      '---\r\nk: v\r\n---\r\n'):
            with self.subTest(block):
                self.assertEqual(run(block + GOOD), (1, BLOCK + '\n'))

    def test_a_horizontal_rule_with_no_second_one_is_not_a_block(self):
        self.assertEqual(run('---\n' + GOOD), (0, ''))

    def test_it_refuses_exactly_the_bodies_split_finds_a_block_in(self):
        for body in (GOOD, '---\n' + GOOD, '---\n' + GOOD + '---\n', '---\nk: v\n---\n' + GOOD, '\n---\n---\n' + GOOD,
                     ' ---\n---\n' + GOOD, '--- \n---\n' + GOOD, '<!-- c -->\n---\n---\n' + GOOD, '---\r---\r' + GOOD,
                     '---', 'one line'):
            with self.subTest(body[:20]):
                text = body.replace('\r\n', '\n').replace('\r', '\n')  # as text mode reads it
                self.assertEqual(BLOCK in run(body)[1], front_matter.split(text)[1] != text)

    def test_the_block_line_comes_first_with_the_other_faults_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'body.md')
            with open(path, 'w') as handle:
                handle.write('---\nk: v\n---\n## Why\ny\n')
            done = subprocess.run([sys.executable, '-I', CHECK, '--file', path], capture_output=True, text=True)
            self.assertEqual(os.listdir(tmp), ['body.md'])
        self.assertEqual((done.returncode, done.stdout, done.stderr.splitlines()), (1, '', [
            BLOCK, 'missing: ## What', 'missing: ## How it is checked', 'missing: ## Not in this change']))

    def test_control_characters_and_long_lines_are_left_to_the_other_rules(self):
        odd = '\x00\x1b\x7f ' + 'x' * 100000 + '\n'
        self.assertEqual(run(odd + GOOD), (0, ''))
        self.assertEqual(run(odd), run('plain\n'))
        for block in ('---\nk: \x00\x1b\n---\n', '---\nk: ' + '1' * 5000 + '\n---\n'):
            self.assertEqual(run(block + GOOD), (1, BLOCK + '\n'))


if __name__ == '__main__':
    unittest.main()
