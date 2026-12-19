"""Specs for pipeline/checks/plan_labels.py: a plan, a job or attempt name and a branch are named with a kind word and a
plain description, never a bare code. The kind words are an argument (a profile key's value), so no spec below depends on
a word the check holds. Each spec runs the check as a command, on a plan written here; no home, no network."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'plan_labels.py')
KINDS = 'fix feature feat research docs refactor chore test'
FIXTURES = os.path.join(HERE, '..', 'specs', 'plain-names', 'fixtures')
POLICY = os.path.join(HERE, '..', 'admission-policy.json')
PINNED = os.path.join(HERE, 'checks', 'plain_names_legacy.txt')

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


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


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
        # A plan of the pinned list keeps the first-mention rule: these specs are that rule's, so the list holds the plan.
        pinned = os.path.join(self.tmp.name, 'pinned.txt')
        with open(pinned, 'w', encoding='utf-8') as handle:
            handle.write(digest(text) + '\n')
        return run('--kinds', kinds, '--plan', path, '--plain-names', 'on', '--policy', POLICY, '--pinned', pinned)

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


def fixture(name):
    return os.path.join(FIXTURES, name)


class Folder(unittest.TestCase):
    """Fixture plans run through the check; no plan of the pinned list unless a spec pins it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.none_pinned = self.write('none-pinned.txt', '')

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return path

    def plans(self, *names):
        folder = os.path.join(self.tmp.name, 'plans')
        os.makedirs(folder, exist_ok=True)
        for name in names:
            shutil.copy(fixture(name), folder)
        return folder

    def check(self, name, *extra, pinned=None):
        plan = name if os.path.isabs(name) else fixture(name)
        return run('--kinds', KINDS, '--plan', plan, '--plain-names', 'on', '--policy', POLICY,
                   '--pinned', pinned or self.none_pinned, *extra)

    def refused(self, name, *lines_and_words, extra=()):
        code, out, err = self.check(name, *extra)
        self.assertEqual((code, out), (1, ''), err)
        self.assertTrue(all(line.startswith('line ') for line in err.splitlines()), err)
        for wanted in lines_and_words:
            self.assertIn(wanted, err)
        return err



class FullRule(Folder):
    """A plan outside the pinned list is read in full: every mention, table row and field, one fixture per fault."""

    def test_the_good_plan_passes_with_one_line_and_beside_a_plan_of_its_own_id(self):
        for extra in ((), ('--plans', self.plans('good-plan.md', 'other-plan.md'))):
            code, out, err = self.check('good-plan.md', *extra)
            self.assertEqual((code, err, len(out.splitlines())), (0, '', 1))

    def test_a_later_bare_mention_of_an_own_code_is_refused(self):
        self.refused('later-bare-mention.md', 'line 20: ', 'PD1')

    def test_a_table_row_whose_packet_cell_is_a_bare_code_is_refused(self):
        self.refused('table-bare-packet.md', 'line 20: ', 'PD1')

    def test_a_bare_code_in_readiness_test_oracle_and_dependencies_is_refused(self):
        self.refused('readiness-bare-code.md', 'line 13: ', 'PD2')
        self.refused('test-oracle-bare-code.md', 'line 16: ', 'PD2')
        self.refused('dependencies-bare-code.md', 'line 15: ', 'PD2')

    def test_a_comma_inside_a_plain_name_of_dependencies_is_named_as_a_comma(self):
        err = self.refused('dependencies-comma-in-name.md', 'line 15: ', 'comma')
        self.assertIn('the reader', err)

    def test_a_bare_foreign_code_and_a_bare_ledger_row_are_refused(self):
        self.refused('foreign-codes.md', 'line 20: ', 'M5a', 'line 21: ', 'P-T-030')

    def test_a_label_part_that_is_a_code_is_refused(self):
        self.refused('label-with-code-parts.md', 'line 11: ', 'g3')
        self.refused('label-playbooks-code.md', 'line 11: ', 'pb1')

    def test_a_packet_id_another_plan_already_uses_is_refused(self):
        err = self.refused('packet-another-plan-uses.md', 'line 11: ', 'WM1', 'PLAN-SF-902',
                           extra=('--plans', self.plans('other-plan.md')))
        self.assertEqual(err.count('WM1'), 1, err)

    def test_the_limit_of_bare_mentions_is_the_most_that_passes(self):
        self.refused('one-bare-mention.md', 'PD2')
        self.assertEqual(self.check('one-bare-mention.md', '--bare-code-limit', '1')[0], 0)
        self.refused('two-bare-mentions.md', 'PD2', 'M5a', extra=('--bare-code-limit', '1'))
        self.assertEqual(self.check('two-bare-mentions.md', '--bare-code-limit', '2')[0], 0)

    def test_a_not_codes_word_is_plain_text_and_only_a_word(self):
        self.refused('prose-h264.md', 'line 20: ', 'H264')
        self.assertEqual(self.check('prose-h264.md', '--not-codes', 'SHA256 H264')[0], 0)
        self.refused('prose-h264.md', 'H264', extra=('--not-codes', 'h264'))  # the exact case

    def test_a_lower_case_subject_policy_matches_not_codes_in_either_case(self):
        lower, upper = (fixture(name + '-policy.json') for name in ('lower-case', 'upper-case'))
        self.assertEqual(self.check('prose-h264.md', '--not-codes', 'h264', '--commit-policy', lower)[0], 0)
        self.refused('prose-h264.md', 'H264', extra=('--not-codes', 'h264', '--commit-policy', upper))

    def test_a_not_codes_word_that_is_a_packet_id_of_a_plan_is_refused_by_name(self):
        folder = self.plans('other-plan.md')
        for word, extra in (('WM1', ('--plans', folder)), ('wm1', ('--plans', folder)), ('PD1', ())):
            code, out, err = self.check('good-plan.md', '--not-codes', word, *extra)
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), err)
            self.assertIn('not-codes', err)
        self.assertEqual(self.check('good-plan.md', '--not-codes', 'WM2', '--plans', folder)[0], 0)

    def test_an_unreadable_input_is_exit_2_with_one_line(self):
        missing = os.path.join(self.tmp.name, 'missing')
        for extra in (('--plans', missing), ('--policy', missing), ('--policy', fixture('not-json-policy.json')),
                      ('--policy', fixture('upper-case-policy.json')), ('--pinned', missing),
                      ('--pinned', self.write('bad.txt', 'not-a-digest\n')), ('--bare-code-limit', '1001'),
                      ('--bare-code-limit', '-1'), ('--not-codes', 'a;b'), ('--commit-policy', missing),
                      ('--commit-policy', fixture('not-json-policy.json')),
                      ('--commit-policy', fixture('rules-not-object-policy.json'))):
            code, out, err = run('--kinds', KINDS, '--plan', fixture('good-plan.md'), '--plain-names', 'on',
                                 '--policy', POLICY, '--pinned', self.none_pinned, *extra)
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), (extra, err))

    def test_the_full_rule_needs_its_settings_given(self):
        base = ('--kinds', KINDS, '--plan', fixture('good-plan.md'))
        self.assertEqual(run(*base)[0], 2)  # no --plain-names: nothing is read as a default
        self.assertEqual(run(*base, '--plain-names', 'on')[0], 2)  # no --policy: no code shapes

    def test_off_prints_one_line_and_exits_0_on_a_coded_plan(self):
        code, out, err = run('--kinds', KINDS, '--plan', fixture('later-bare-mention.md'), '--plain-names', 'off')
        self.assertEqual((code, err, len(out.splitlines())), (0, '', 1))
        self.assertIn('turned', out)


class Pinned(Folder):
    """A plan whose sha256 is in the pinned list keeps the first-mention rule, and no receipt is read."""

    def legacy(self, suffix=''):
        """The later-bare-mention plan with its first mention labelled, as an approved plan of the old rule has it."""
        with open(fixture('later-bare-mention.md'), encoding='utf-8') as handle:
            text = handle.read().replace('the scheduler pilot (PD1)', 'PD1 (fix-demo-scheduler-pilot)') + suffix
        return self.write('legacy.md', text), digest(text)

    def test_a_pinned_plan_with_later_bare_mentions_passes_the_first_mention_rule(self):
        path, found = self.legacy()
        self.assertEqual(self.check(path, pinned=self.write('pinned.txt', found + '\n'))[0], 0)
        self.refused(path, 'PD1')  # the same bytes, not pinned: the full rule

    def test_the_first_mention_rule_still_refuses_an_unlabelled_first_mention(self):
        with open(fixture('later-bare-mention.md'), encoding='utf-8') as handle:
            text = handle.read()
        path = self.write('unlabelled.md', text)
        self.assertEqual(self.check(path, pinned=self.write('pinned.txt', digest(text) + '\n'))[0], 1)

    def test_the_same_plan_edited_by_one_byte_gets_the_full_rule(self):
        _, found = self.legacy()
        path, _ = self.legacy('\n')  # rewrites legacy.md with one byte more
        code, out, err = self.check(path, pinned=self.write('pinned.txt', found + '\n'))
        self.assertEqual((code, out), (1, ''), err)
        self.assertIn('PD1', err)

    def test_a_receipt_beside_a_plan_changes_nothing(self):
        _, other = self.legacy('\n')
        path, found = self.legacy()
        pinned = self.write('pinned.txt', other + '\n')  # a pinned digest of other bytes
        receipts = {'forged': {'plan_sha256': found, 'signature': 'AAAA'}, 'unsigned': {'plan_sha256': found},
                    'other bytes': {'plan_sha256': other, 'signature': 'AAAA'}}
        for name, receipt in receipts.items():
            self.write('receipt.json', json.dumps(receipt))
            code, out, err = self.check(path, pinned=pinned)
            self.assertEqual((code, out), (1, ''), (name, err))

    def test_the_pinned_list_holds_only_values_of_its_copy_and_can_only_shrink(self):
        with open(PINNED, encoding='utf-8') as handle:
            listed = handle.read().split()
        with open(fixture('pinned-list-copy.json'), encoding='utf-8') as handle:
            copy = json.load(handle)

        def strays(values):
            return [value for value in values if value not in copy]

        self.assertEqual((len(copy), len(set(copy)), strays(listed)), (138, 138, []))
        self.assertTrue(all(len(value) == 64 and set(value) <= set('0123456789abcdef') for value in listed))
        self.assertEqual(strays(listed + ['0' * 64]), ['0' * 64])  # a value added to the list fails this spec
        self.assertEqual(strays(listed[:-1]), [])  # a value dropped from it passes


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
