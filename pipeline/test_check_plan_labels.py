"""Specs for pipeline/checks/plan_labels.py: a plan, a job or attempt name and a branch are named with a kind word and a
plain description, never a bare code. The kind words are an argument (a profile key's value), so no spec below depends on
a word the check holds. Each spec runs the check as a command, on a plan written here; no home, no network."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'plan_labels.py')
KINDS = 'fix feature feat research docs refactor chore test'

PLAN = '''---
id: PLAN-XX-001
revision: r1
---

# PLAN-XX-001 \u2014 feature-demo-plan: a demonstration

Summary: E1 (`fix-demo-thing`) and E2 (`docs-demo-page`) are the packets.

## 4. Requirements

| REQ-DEMO-01 | feature-demo-row: a behaviour | E1 |

## 9. Delivery packets

### E1 \u2014 fix-demo-thing: the first packet

Text.

### E2 \u2014 docs-demo-page: the second packet

Text.
'''


def run(*args, cwd=None):
    done = subprocess.run([sys.executable, '-I', '-B', TOOL, *args], capture_output=True, text=True, cwd=cwd,
                          check=False)
    return done.returncode, done.stdout, done.stderr


class Plan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, text, kinds=KINDS):
        path = os.path.join(self.tmp.name, 'plan.md')
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        return run('--kinds', kinds, '--plan', path)

    def refused(self, text, *words):
        code, out, err = self.check(text)
        self.assertEqual((code, out), (1, ''), err)
        for word in words:
            self.assertIn(word, err)
        self.assertTrue(all(line.startswith('line ') for line in err.splitlines()), err)
        return err

    def test_a_labelled_plan_passes_with_one_line(self):
        code, out, err = self.check(PLAN)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(len(out.splitlines()), 1)

    def test_heading_without_a_label_is_refused(self):
        self.refused(PLAN.replace('### E1 \u2014 fix-demo-thing: the first packet',
                                  '### E1 \u2014 Close the open findings'), 'line 16')

    def test_title_without_a_label_is_refused(self):
        self.refused(PLAN.replace('feature-demo-plan: a demonstration', 'A demonstration'), 'line 6')

    def test_row_without_a_label_is_refused(self):
        self.refused(PLAN.replace('feature-demo-row: a behaviour', 'a behaviour'), 'REQ-DEMO-01')

    def test_grammar_one_word_after_the_kind_is_refused(self):
        self.refused(PLAN.replace('fix-demo-thing:', 'fix-polish:'), 'line 16')

    def test_grammar_needs_two_words_of_letters_only(self):
        self.refused(PLAN.replace('fix-demo-thing:', 'fix-a1-b2:'), 'line 16')

    def test_grammar_a_kind_that_is_not_listed_is_refused(self):
        self.refused(PLAN.replace('fix-demo-thing:', 'hotfix-demo-thing:'), 'line 16')

    def test_grammar_uppercase_or_underscore_is_refused(self):
        self.refused(PLAN.replace('fix-demo-thing:', 'fix-Demo_thing:'), 'line 16')

    def test_first_mention_without_its_label_is_refused(self):
        text = PLAN.replace('Summary: E1 (`fix-demo-thing`) and', 'Summary: E1 and')
        self.refused(text, 'E1', 'line 8')

    def test_first_mention_of_a_requirement_is_checked(self):
        text = PLAN.replace('Summary:', 'Summary: REQ-DEMO-01 first.')
        self.refused(text, 'REQ-DEMO-01', 'line 8')

    def test_first_mention_of_the_plan_id_is_checked(self):
        text = PLAN.replace('---\n\n# PLAN', '---\nSee PLAN-XX-001.\n# PLAN')
        self.refused(text, 'PLAN-XX-001', 'line 5')

    def test_later_mention_needs_no_label(self):
        self.assertEqual(self.check(PLAN.replace('Text.\n\n###', 'Text about E1 only.\n\n###', 1))[0], 0)

    def test_front_matter_is_not_a_mention(self):
        text = PLAN.replace('revision: r1', 'revision: r1\nnote: E1 here')
        self.assertEqual(self.check(text)[0], 0)

    def test_front_matter_only_mention_does_not_count_as_first(self):
        text = PLAN.replace('Summary: E1 (`fix-demo-thing`) and', 'Summary: E1 (`fix-demo-thing`)').replace(
            'revision: r1', 'revision: r1\nnote: E2 here')
        self.assertEqual(self.check(text)[0], 0)

    def test_fenced_heading_is_not_a_heading(self):
        fenced = PLAN + '\n```\n### E3 \u2014 Close the open findings\n```\n'
        self.assertEqual(self.check(fenced)[0], 0)

    def test_fenced_label_does_not_stand_for_a_real_heading(self):
        text = PLAN.replace('### E1 \u2014 fix-demo-thing: the first packet',
                            '### E1 \u2014 Close it\n\n```\n### E1 \u2014 fix-demo-thing: x\n```')
        self.refused(text, 'E1')

    def test_fenced_mention_is_not_a_first_mention(self):
        text = PLAN.replace('Summary: E1 (`fix-demo-thing`) and', '```\nE1\n```\nSummary: E1 (`fix-demo-thing`) and')
        self.assertEqual(self.check(text)[0], 0)

    def test_unclosed_fence_is_a_fault(self):
        self.refused(PLAN + '\n```\n', 'fence')

    def test_carriage_return_is_a_fault_never_a_pass(self):
        code, out, err = self.check(PLAN.replace('\n', '\r\n'))
        self.assertEqual((code, out), (1, ''))
        self.assertIn('carriage return', err)

    def test_every_fault_is_one_line_and_runs_are_the_same(self):
        text = PLAN.replace('feature-demo-plan:', 'Plan:').replace('fix-demo-thing:', 'Fix:')
        first, second = self.check(text), self.check(text)
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first[2].splitlines()), 2)

    def test_no_title_is_a_fault(self):
        self.refused(PLAN.replace('# PLAN-XX-001 \u2014 feature-demo-plan: a demonstration', 'No title here'))

    def test_unreadable_plan_is_exit_2_with_one_line(self):
        code, out, err = run('--kinds', KINDS, '--plan', os.path.join(self.tmp.name, 'missing.md'))
        self.assertEqual((code, out, len(err.splitlines())), (2, '', 1))

    def test_a_plan_that_is_not_utf8_is_exit_2(self):
        path = os.path.join(self.tmp.name, 'bad.md')
        with open(path, 'wb') as handle:
            handle.write(b'# \xff\xfe')
        self.assertEqual(run('--kinds', KINDS, '--plan', path)[0], 2)

    def test_kind_words_come_from_the_argument(self):
        text = PLAN.replace('feature-demo-plan', 'zap-demo-plan').replace('fix-demo-thing', 'zap-demo-thing').replace(
            'feature-demo-row', 'zap-demo-row').replace('docs-demo-page', 'zap-demo-page')
        self.assertEqual(self.check(text, 'zap')[0], 0)
        self.assertEqual(self.check(text)[0], 1)


class Kinds(unittest.TestCase):
    def test_malformed_kinds_are_exit_2(self):
        for kinds in ('', '   ', 'fix|.*', 'Fix', 'fix-it', '.*', 'a\tb'):
            code, out, err = run('--kinds', kinds, '--name', 'fix-demo-thing')
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), repr(kinds))

    def test_a_missing_kinds_option_is_exit_2(self):
        self.assertEqual(run('--name', 'fix-demo-thing')[0], 2)


class Name(unittest.TestCase):
    def name(self, value):
        return run('--kinds', KINDS, '--name', value)

    def test_a_label_and_a_dated_label_pass(self):
        for value in ('feature-plain-labels', '2026-12-15-feature-plain-labels-check', 'research-two-word'):
            code, out, err = self.name(value)
            self.assertEqual((code, err, len(out.splitlines())), (0, '', 1), value)

    def test_codes_and_loose_names_are_refused(self):
        for value in ('F1', 'fix-polish', 'factory-polish', '2026-12-15-factory-polish', 'fix-demo-thing\n',
                      'fix-demo-thing/x', '2026-12-15', 'fix--demo-thing', 'fix-demo-thing-', '2026-12-1-fix-demo-thing'):
            code, out, err = self.name(value)
            self.assertEqual((code, out, len(err.splitlines())), (1, '', 1), repr(value))
            self.assertTrue(err.startswith('line 1: '), err)

    def test_a_nul_in_a_name_is_refused(self):
        spec = importlib.util.spec_from_file_location('plan_labels', TOOL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        kinds = module.parse_kinds(KINDS)
        self.assertEqual(len(module.check_name('fix-demo\x00-thing', kinds)), 1)
        self.assertEqual(len(module.check_branch('fix/demo\x00-thing', kinds)), 1)


class Branch(unittest.TestCase):
    def branch(self, value):
        return run('--kinds', KINDS, '--branch', value)

    def test_kind_slash_description_passes(self):
        for value in ('feat/plain-labels-check', 'chore/plain-labels-opt-in', 'fix/two-words'):
            self.assertEqual(self.branch(value)[0], 0, value)

    def test_refused_branches(self):
        for value in ('feat/polish', 'feat/a/b-c', 'plain-labels-check', 'main', 'next', 'hotfix/two-words',
                      'feat/', '/feat/two-words', 'feat/two-words/', 'feat-two-words'):
            code, out, err = self.branch(value)
            self.assertEqual((code, out, len(err.splitlines())), (1, '', 1), value)


class Current(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {'PATH': os.environ['PATH'], 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}

    def git(self, *args):
        subprocess.run(['git', '-C', self.tmp.name, *args], env=self.env, capture_output=True, check=True)

    def repo(self, branch):
        self.git('init', '-q', '-b', branch)
        self.git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', 'commit', '-q',
                 '--allow-empty', '-m', 'one')

    def test_current_branch_passes_and_fails(self):
        self.repo('feat/plain-labels-check')
        self.assertEqual(run('--kinds', KINDS, '--current', '--worktree', self.tmp.name)[0], 0)
        self.git('checkout', '-q', '-b', 'feat/polish')
        code, out, err = run('--kinds', KINDS, '--current', '--worktree', self.tmp.name)
        self.assertEqual((code, out, len(err.splitlines())), (1, '', 1))

    def test_current_in_the_working_folder(self):
        self.repo('feat/plain-labels-check')
        self.assertEqual(run('--kinds', KINDS, '--current', cwd=self.tmp.name)[0], 0)

    def test_detached_head_is_exit_2(self):
        self.repo('feat/plain-labels-check')
        self.git('checkout', '-q', '--detach')
        code, out, err = run('--kinds', KINDS, '--current', '--worktree', self.tmp.name)
        self.assertEqual((code, out, len(err.splitlines())), (2, '', 1))

    def test_missing_worktree_is_exit_2(self):
        code, out, err = run('--kinds', KINDS, '--current', '--worktree', os.path.join(self.tmp.name, 'none'))
        self.assertEqual((code, out, len(err.splitlines())), (2, '', 1))

    def test_worktree_without_current_is_exit_2(self):
        self.assertEqual(run('--kinds', KINDS, '--name', 'fix-demo-thing', '--worktree', self.tmp.name)[0], 2)


class Usage(unittest.TestCase):
    def test_no_option_or_two_is_exit_2(self):
        self.assertEqual(run('--kinds', KINDS)[0], 2)
        self.assertEqual(run('--kinds', KINDS, '--name', 'fix-demo-thing', '--branch', 'fix/demo-thing')[0], 2)

    def test_the_check_holds_no_kind_word_and_names_no_project(self):
        with open(TOOL, encoding='utf-8') as handle:
            source = handle.read()
        for word in ('fix', 'feature', 'research', 'docs', 'refactor', 'chore'):
            for quote in ("'", '"'):
                self.assertNotIn(quote + word + quote, source)
        self.assertNotIn('flow' + 'state', source.lower())


if __name__ == '__main__':
    unittest.main()
