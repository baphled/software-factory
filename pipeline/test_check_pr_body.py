"""pr_body.py: a pull request body must carry every heading of the template, each with text of its own, and no front
matter."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'checks', 'pr_body.py')
GOOD = '## What\nx\n\n## Why\ny\n\n## How it is checked\nz\n\n## Not in this change\nnothing\n'
BLOCK = '---\ntitle: t\n---\n'  # a leading front-matter block, then the body
SWAPPED = '## Why\ny\n\n## What\nx\n\n## How it is checked\nz\n\n## Not in this change\nnothing\n'
FRONT = 'front matter: the body starts with a front-matter block; the pull request body carries none'
ORDER = 'out of order: expected What, Why, How it is checked, Not in this change'
_SPEC = importlib.util.spec_from_file_location('front_matter', os.path.join(HERE, 'front_matter.py'))
front_matter = importlib.util.module_from_spec(_SPEC)  # the one reader, whose finding of a block the check equals
_SPEC.loader.exec_module(front_matter)


def check(path, *args, env=None, timeout=None):
    """The check run on PATH as a process, as open-pr.sh runs it."""
    return subprocess.run([sys.executable, '-I', CHECK, '--file', path, *args], capture_output=True, text=True, env=env,
                          timeout=timeout)


def run3(body, *args, env=None, timeout=None):
    """The exit code, stdout and stderr of the check on BODY."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'body.md')
        with open(path, 'w') as handle:
            handle.write(body)
        done = check(path, *args, env=env, timeout=timeout)
    return done.returncode, done.stdout, done.stderr


def run(body, *args, env=None):
    code, _, err = run3(body, *args, env=env)
    return code, err


def listing(folder):
    """Every file under FOLDER, by relative path and size: a run of the check leaves the list as it is."""
    return sorted((os.path.relpath(os.path.join(root, name), folder), os.path.getsize(os.path.join(root, name)))
                  for root, _, names in os.walk(folder) for name in names)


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


class FrontMatter(unittest.TestCase):
    """A body that starts with a front-matter block is refused, and only a body that does (PLAN-SF-033 FMD3)."""

    def test_a_body_starting_with_a_block_is_refused_with_one_line_naming_it(self):
        self.assertEqual(run(BLOCK + GOOD), (1, FRONT + '\n'))

    def test_a_block_with_a_blank_line_before_its_closing_line_or_empty_is_refused_the_same_way(self):
        self.assertEqual(run('---\ntitle: t\n\n---\n' + GOOD), (1, FRONT + '\n'))
        self.assertEqual(run('---\n---\n' + GOOD), (1, FRONT + '\n'))

    def test_a_leading_horizontal_rule_with_no_later_rule_line_is_accepted(self):
        self.assertEqual(run('---\n' + GOOD), (0, ''))

    def test_the_check_refuses_a_body_exactly_when_the_reader_finds_a_leading_block(self):
        """`split` reads each file as the check does (text mode, at most 1 MiB), so a lone carriage return, which text
        mode makes a newline, cannot make the two disagree. A body that is no block passes, or fails on a heading."""
        cases = (
            ('a block', BLOCK + GOOD, True),
            ('a blank line before the closing line', '---\ntitle: t\n\n---\n' + GOOD, True),
            ('an empty block', '---\n---\n' + GOOD, True),
            ('an empty block and no body', '---\n---', True),
            ('carriage returns and line feeds', '---\r\ntitle: t\r\n---\r\n' + GOOD, True),
            ('lone carriage returns', '---\ra: b\r---\r' + GOOD, True),
            ('a leading rule and a second one further down', '---\n' + GOOD + '---\n', True),
            ('a leading rule alone', '---\n' + GOOD, False),
            ('a rule line further down only', GOOD + '---\n', False),
            ('a first line that is no rule', 'x\n' + BLOCK + GOOD, False),
            ('a rule line with a trailing space', '--- \n' + GOOD, False),
            ('one line', '---', False),
            ('a closing line past 1 MiB', '---\n' + 'x' * (1 << 20) + '\n---\n' + GOOD, False),
            ('the template, filled', GOOD, False),
        )
        for name, body, block in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, 'body.md')
                with open(path, 'w') as handle:
                    handle.write(body)
                with open(path, encoding='utf-8') as handle:
                    text = handle.read(1 << 20)
                done = check(path)
                found = front_matter.split(text)[1] != text
                self.assertEqual(found, block)
                self.assertEqual((FRONT in done.stderr.splitlines(), done.returncode),
                                 (found, 1 if found or 'missing: ## What' in done.stderr else 0))

    def test_a_body_of_one_line_that_is_no_block_fails_on_its_headings_alone(self):
        code, err = run('---')
        self.assertEqual((code, err.count('missing: ## '), FRONT in err.splitlines()), (1, 4, False))

    def test_a_block_and_a_broken_heading_print_their_lines_the_block_first_and_nothing_is_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'body.md')
            with open(path, 'w') as handle:
                handle.write(BLOCK + SWAPPED)
            done = check(path)
            self.assertEqual((done.returncode, done.stderr.splitlines(), done.stdout), (1, [FRONT, ORDER], ''))

    def test_a_repeated_heading_and_headings_out_of_order_are_refused_as_on_the_base(self):
        twice = '## What\n\n## What\nx\n' + GOOD[len('## What\nx\n'):]
        self.assertEqual(run(twice), (1, 'duplicate: ## What\n'))
        self.assertEqual(run(SWAPPED), (1, ORDER + '\n'))

    def test_the_body_templates_carry_no_block_in_either_file(self):
        for parts in (('templates', 'body.md'), ('.github', 'pull_request_template.md')):
            with open(os.path.join(HERE, '..', *parts), encoding='utf-8') as handle:
                text = handle.read()
            self.assertEqual(front_matter.split(text)[1], text, parts)

    def test_it_starts_no_process(self):
        """PATH holds nothing, so a program the check started could not be found."""
        env = dict(os.environ, PATH='')
        self.assertEqual(run(BLOCK + GOOD, env=env), (1, FRONT + '\n'))
        self.assertEqual(run(GOOD, env=env), (0, ''))

    def test_it_writes_nothing(self):
        """A private copy of the tool, without a bytecode cache, and the body's folder: listed before and after."""
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(HERE, os.path.join(tmp, 'pipeline'), ignore=shutil.ignore_patterns('__pycache__'))
            path = os.path.join(tmp, 'body.md')
            with open(path, 'w') as handle:
                handle.write(BLOCK + GOOD)
            before = listing(tmp)
            copy = os.path.join(tmp, 'pipeline', 'checks', 'pr_body.py')
            self.assertEqual(subprocess.run([sys.executable, '-I', copy, '--file', path], capture_output=True).returncode, 1)
            self.assertEqual(listing(tmp), before)

    def test_control_characters_or_a_long_first_line_leave_the_verdict_to_the_heading_rules(self):
        for lead in ('\x00\x07\x1b[31m', 'x' * 200000):
            code, err = run(lead + '\n' + GOOD)
            self.assertEqual((code, 'Traceback' in err), (0, False), len(lead))
            self.assertEqual(run(lead + '\n' + SWAPPED), (1, ORDER + '\n'), len(lead))

    def test_a_body_with_control_characters_that_starts_with_a_block_is_still_refused(self):
        code, err = run('---\ntitle: \x00\x1b[31m\n---\n' + GOOD)
        self.assertEqual((code, err.splitlines(), 'Traceback' in err), (1, [FRONT], False))

    def test_a_missing_front_matter_reader_exits_two_naming_it(self):
        """The check alone in a folder: the reader beside which it lives is not there."""
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, 'checks'))
            copy, body = os.path.join(tmp, 'checks', 'pr_body.py'), os.path.join(tmp, 'body.md')
            shutil.copy(CHECK, copy)
            with open(body, 'w') as handle:
                handle.write(BLOCK + GOOD)
            done = subprocess.run([sys.executable, '-I', copy, '--file', body], capture_output=True, text=True)
            self.assertEqual((done.returncode, done.stderr.count('\n'), 'Traceback' in done.stderr), (2, 1, False))


SHA = '9a96502ffe91e73c82e8ad4a5b279209224e4790'
PASSED = (0, 'PASS: the pull request body follows the template\n', '')


def how(text):
    """GOOD with TEXT as its How it is checked section."""
    return GOOD.replace('\nz\n', '\n' + text + '\n')


def stale(name):
    return 'base: the body names the base commit %s, not %s\n' % (name, SHA)


class NamedBase(unittest.TestCase):
    """--base SHA: a body naming another base commit is refused (PLAN-SF-111 BASE1)."""

    def test_a_body_naming_another_base_commit_is_refused_with_one_fixed_line(self):
        body = how('The diff is against the base commit 1a9f5b5.')
        self.assertEqual(run3(body, '--base', SHA), (1, '', stale('1a9f5b5')))
        self.assertEqual(run3(body), PASSED)
        for bad in (SHA[:39], SHA.upper(), '', SHA + '\n'):
            self.assertEqual(run3(body, '--base', bad), (2, '', 'pr_body: --base must be 40 lower-case hex digits\n'), bad)

    def test_a_name_after_a_line_break_or_in_upper_case_is_a_name(self):
        for text in ('base commit\n  1a9f5b5', 'the base\n  commit 1a9f5b5', 'BASE  COMMIT WAS `1A9F5B5` here'):
            self.assertEqual(run3(how(text), '--base', SHA), (1, '', stale('1a9f5b5')), text)

    def test_a_name_is_one_line_however_often_or_in_whatever_case_it_is_mentioned(self):
        text = 'base commit %s, base commit 1a9f5b5, base commit 1A9F5B5' % SHA[:7]
        self.assertEqual(run3(how(text), '--base', SHA), (1, '', stale('1a9f5b5')))

    def test_distinct_names_give_a_line_each_in_the_order_of_first_mention(self):
        for names in (('7777777', '1a9f5b5', '7777777'), ('1a9f5b5', '7777777')):
            text = ' '.join('base commit ' + name for name in names)
            want = ''.join(stale(name) for name in dict.fromkeys(names))
            self.assertEqual(run3(how(text), '--base', SHA), (1, '', want), names)

    def test_the_base_lines_come_after_every_other_line(self):
        text = 'base commit 1a9f5b5'
        self.assertEqual(run3(BLOCK + SWAPPED.replace('\nz\n', '\n' + text + '\n'), '--base', SHA)[2],
                         FRONT + '\n' + ORDER + '\n' + stale('1a9f5b5'))
        self.assertEqual(run3(how(text).replace('\ny\n', '\n\n'), '--base', SHA)[2], 'empty: ## Why\n' + stale('1a9f5b5'))

    def test_the_commit_itself_or_a_prefix_of_it_or_no_name_passes(self):
        for text in ('base commit ' + SHA, 'base commit ' + SHA[:7].upper(), 'base commit is ' + SHA[:12], 'nothing named'):
            self.assertEqual(run3(how(text), '--base', SHA), PASSED, text)

    def test_what_is_no_name_passes(self):
        for text in ('base commit defaced', 'base commit1a9f5b5', 'base commit x1a9f5b5', 'base commit 1a9f5b5z',
                     'base commit ' + '1' * 41, 'base commit 1a9f5b', 'base commit, 1a9f5b5', 'x <!-- base commit 1a9f5b5 -->',
                     '1a9f5b5 base commit'):
            self.assertEqual(run3(how(text), '--base', SHA), PASSED, text)

    def test_half_a_megabyte_of_spaces_after_the_words_is_no_name_and_is_read_in_time(self):
        self.assertEqual(run3(how('base commit' + ' ' * 500000 + 'x'), '--base', SHA, timeout=30), PASSED)


if __name__ == '__main__':
    unittest.main()
