"""Specs for pipeline/checks/plan_labels.py: a plan, a job or attempt name and a branch are named with a kind word and a
plain description, never a bare code. The kind words are an argument (a profile key's value), so no spec below depends on
a word the check holds. Each spec runs the check as a command, on a plan written here; no home, no network."""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'plan_labels.py')
KINDS = 'fix feature feat research docs refactor chore test'
FIXTURES = os.path.join(HERE, '..', 'specs', 'plain-names', 'fixtures')
POLICY = os.path.join(HERE, '..', 'admission-policy.json')
WORKFLOW = os.path.join(HERE, '..', '.github', 'workflows', 'pr-body.yml')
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

    def revisions(self, *files):
        """A plans folder of other plans written here: each file is (name, revision line or None, packet id or None),
        all of the plan id PLAN-SF-902."""
        folder = os.path.join(self.tmp.name, 'plans')
        os.makedirs(folder, exist_ok=True)
        for name, revision, packet in files:
            head = 'id: PLAN-SF-902\n' + ('revision: %s\n' % revision if revision else '')
            heading = '### %s \u2014 fix-other-scheduler-pilot: its packet\n' % packet if packet else ''
            self.write(os.path.join('plans', name), '---\n%s---\n\n# PLAN-SF-902 \u2014 feature-other-demo-plan: '
                       'other\n\n## 9. Delivery packets\n\n%s\n## 10. Closing\n' % (head, heading))
        return folder

    def taken(self, *files):
        """The result of the packet id WM1 of a checked plan beside the plans FILES."""
        return self.check('packet-another-plan-uses.md', '--plans', self.revisions(*files))

    def test_a_packet_id_only_a_superseded_revision_holds_is_free_in_either_listing_order(self):
        for old, new in (('a-old.md', 'b-new.md'), ('b-old.md', 'a-new.md')):
            for superseded, newest in (('r1', 'r2'), ('r9', 'r10')):
                with self.subTest(old=old, superseded=superseded):
                    shutil.rmtree(os.path.join(self.tmp.name, 'plans'), ignore_errors=True)
                    code, out, err = self.taken((old, superseded, 'WM1'), (new, newest, None))
                    self.assertEqual((code, err, len(out.splitlines())), (0, '', 1))
                    self.assertEqual(sorted(os.listdir(os.path.join(self.tmp.name, 'plans'))), sorted((old, new)))

    def test_a_packet_id_the_newest_revision_holds_is_refused_with_its_plan_in_either_listing_order(self):
        for old, new in (('a-old.md', 'b-new.md'), ('b-old.md', 'a-new.md')):
            for superseded, newest in (('r1', 'r2'), ('r9', 'r10')):
                with self.subTest(old=old, newest=newest):
                    shutil.rmtree(os.path.join(self.tmp.name, 'plans'), ignore_errors=True)
                    code, out, err = self.taken((old, superseded, None), (new, newest, 'WM1'))
                    self.assertEqual((code, out), (1, ''), err)
                    self.assertIn('line 11: the packet WM1 is already a packet of PLAN-SF-902', err)

    def test_a_plans_folder_with_one_revision_is_read_as_before(self):
        self.assertEqual(self.taken(('only.md', 'r1', 'WM1'))[0], 1)
        self.assertEqual(self.taken(('only.md', 'r1', None))[0], 0)

    def test_a_file_with_no_revision_line_or_a_shared_highest_revision_still_claims_its_ids(self):
        for files in ((('a.md', None, 'WM1'), ('b.md', 'r2', None)), (('a.md', 'r2', None), ('b.md', None, 'WM1')),
                      (('a.md', 'r2', 'WM1'), ('b.md', 'r2', None)), (('a.md', 'r2', None), ('b.md', 'r2', 'WM1'))):
            with self.subTest(files=files):
                shutil.rmtree(os.path.join(self.tmp.name, 'plans'), ignore_errors=True)
                self.assertEqual(self.taken(*files)[0], 1)

    def test_a_revision_of_thousands_of_digits_ends_with_a_verdict_and_its_file_still_claims_its_ids(self):
        for files in ((('a.md', 'r1', None), ('b.md', 'r' + '9' * 4301, 'WM1')),
                      (('a.md', 'r' + '9' * 4301, 'WM1'), ('b.md', 'r2', None)),
                      (('a.md', 'r1', 'WM1'), ('b.md', 'r' + '9' * 4301, None))):
            with self.subTest(files=[(name, revision and revision[:3]) for name, revision, _ in files]):
                shutil.rmtree(os.path.join(self.tmp.name, 'plans'), ignore_errors=True)
                code, out, err = self.taken(*files)
                self.assertNotIn('Traceback', err)
                self.assertEqual((code, out), (1, ''), err)
                self.assertTrue(all(line.startswith('line ') for line in err.splitlines()), err)

    def test_a_superseded_file_that_is_not_utf8_is_exit_2_with_one_line(self):
        folder = self.revisions(('b-new.md', 'r2', None))
        with open(os.path.join(folder, 'a-old.md'), 'wb') as handle:
            handle.write(b'id: PLAN-SF-902\nrevision: r1\n\xff\xfe')
        code, out, err = self.check('packet-another-plan-uses.md', '--plans', folder)
        self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), err)

    def test_a_not_codes_word_is_a_packet_id_of_the_newest_revision_only(self):
        for word in ('WM1', 'wm1'):
            code, out, err = self.check('good-plan.md', '--not-codes', word, '--plans', self.revisions(
                ('a.md', 'r1', None), ('b.md', 'r2', 'WM1')))
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), err)
            self.assertIn('not-codes', err)
        shutil.rmtree(os.path.join(self.tmp.name, 'plans'))
        for word in ('WM1', 'wm1'):
            code, out, err = self.check('good-plan.md', '--not-codes', word, '--plans', self.revisions(
                ('a.md', 'r1', 'WM1'), ('b.md', 'r2', None)))
            self.assertEqual((code, err, len(out.splitlines())), (0, '', 1))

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


def text_check(mode, value, *extra, plain='on'):
    """The PR text check on one title, subject or body file, with the settings a script passes it."""
    return run('--kinds', KINDS, '--plain-names', plain, mode + '=' + value, *extra)


def body_file(case, text):
    """A body file holding TEXT in a folder of the test CASE (removed after it)."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    path = os.path.join(folder.name, 'body.md')
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(text)
    return path


class Text(unittest.TestCase):
    """The PR text check: a title, a commit subject or a body names work in plain words; a code sits only in a bracket."""

    def verdicts(self, mode, vectors, *extra):
        for text, want in vectors:
            code, out, err = text_check(mode, text, *extra)
            self.assertEqual(code, want, (text, err))
            if want:
                self.assertTrue(err.startswith('line 1: ') and out == '', (text, err))
            else:
                self.assertTrue(out.startswith('Plain labels OK: ') and err == '', (text, out, err))

    def test_a_title_names_work_in_plain_words_and_keeps_a_code_in_one_trailing_bracket(self):
        self.verdicts('--title', (
            ('PD3', 1), ('feat: PD3 M5a', 1), ('feat: ship the new checker PNC1', 1), ('feat: ship the new checker TSF1', 1),
            ('feat: the scheduler (PD3) and more', 1), ('feat: one (PD3) (M5a)', 1), ('feat(PD3): the scheduler pilot', 1),
            ('feat: PD3 (the scheduler)', 1), ('feat: scheduler', 1), ('feat(checks): ship the new checker', 0), ('feat: ship the new checker', 1),
            ('fix: read the sha256 (PD3)', 1), ('feat(checks): ship the new checker (PNC1)', 0),
            ('feat(next): parallel delivery scheduler (PLAN-SF-020 PD3)', 0),
            ('fix(checks): read utf8 and sha256 digests again (PLAN-SF-020 PD3)', 0),
            ('feat(checks): ship the new checker pnc1', 0), ('fix(checks)!: the scheduler stops early (plan-sf-020 pd3)', 0),
            ('two plain words (REQ-PN-04)', 1), ('chore(x): two plain words (REQ-PN-04)', 0), ('-x feat', 1), ('feat: two plain words\nand more', 1),
            ('feat: two plain words\r', 1)))

    def test_the_release_merge_subject_is_exempt_in_subject_mode_only(self):
        subject = "Merge branch 'next' into main for release"
        self.assertEqual((text_check('--subject', subject)[0], text_check('--title', subject)[0]), (0, 0))
        self.assertEqual(text_check('--subject', subject + ' PD3')[0], 1)

    def test_a_subject_is_checked_as_a_title_is_and_the_lower_case_policy_widens_not_codes_only(self):
        self.verdicts('--subject', (('feat(checks): ka2a', 1), ('feat(checks): the adr gate freezes an accepted decision ka2a', 1),
                                    ('feat(checks): the adr gate freezes an accepted decision (ka2a)', 0)))
        policy = os.path.join(FIXTURES, 'lower-case-policy.json')
        checker = os.path.join(HERE, 'checks', 'subject.py')
        lower = 'feat(checks): the adr gate freezes an accepted decision (ka2a)'
        for subject, plan_labels, subject_py in ((lower, 0, 0), (lower.replace('ka2a', 'KA2a'), 0, 1)):
            done = subprocess.run([sys.executable, '-I', '-B', checker, '--config', policy, '--header', subject],
                                  capture_output=True, text=True, check=False)
            self.assertEqual((text_check('--subject', subject, '--commit-policy', policy)[0], done.returncode),
                             (plan_labels, subject_py), subject)

    def test_a_not_codes_word_is_plain_text_in_its_exact_case_or_either_case_under_a_lower_case_policy(self):
        title = 'fix(checks): decode H264 streams again (PLAN-SF-020 PD3)'
        lower, upper = (os.path.join(FIXTURES, name) for name in ('lower-case-policy.json', 'upper-case-policy.json'))
        for words, policy, want in (('', None, 1), ('H264', None, 0), ('h264', None, 1), ('h264', upper, 1), ('h264', lower, 0)):
            extra = ('--not-codes', words) + (('--commit-policy', policy) if policy else ())
            self.assertEqual(text_check('--title', title, *extra)[0], want, (words, policy))
        self.verdicts('--title', (('feat(checks): handle e2e runs again', 1),), '--not-codes', '')
        self.verdicts('--title', (('feat(checks): handle e2e runs again', 0),), '--not-codes', 'e2e')

    def test_a_body_code_stands_only_in_a_bracket_after_plain_words(self):
        for text, want in (
                ('It runs python3 and checks sha256 and utf8 digests (PLAN-SF-020 PD3)\n', 0),
                ('It runs python3 with sha256 and utf8 (PLAN-SF-020 PD3)\n', 1), ('see PD3 here\n', 1),
                ('It runs e2e and i18n and a11y suites\n', 1), ('It checks SHA256 and UTF8 digests\n', 1),
                ('### PD3 \u2014 x\n', 0), ('### PD3 - x\n', 1), ('Run `PD3` now\n', 1),
                ('```\nPD3 M5a\n```\n', 0), ('```\nPD3\n', 1), ('---\nPD3\n---\n', 1), ('', 0),
                ('Packet: PLAN-SF-008/E1\n', 1), ('Packet: the scheduler pilot (PLAN-SF-008 E1)\n', 0),
                ('Packet: the scheduler pilot (PLAN-SF-008/E1)\n', 0), ('A plain line.\r\nPD3\r\n', 1),
                ('The scheduler pilot (PD3)\r\n', 0)):
            code, out, err = text_check('--body', body_file(self, text))
            self.assertEqual(code, want, (text, err))
        listed = text_check('--body', body_file(self, 'It runs e2e and i18n and a11y suites\n'), '--not-codes', 'e2e i18n a11y')
        self.assertEqual(listed[0], 0)

    def test_a_body_fixture_that_is_plain_passes_and_one_with_a_bare_code_names_its_line(self):
        self.assertEqual(text_check('--body', os.path.join(FIXTURES, 'pr-body-good.md'))[0], 0)
        code, out, err = text_check('--body', os.path.join(FIXTURES, 'pr-body-bare-code.md'))
        self.assertEqual((code, out, err.startswith('line 7: the code ')), (1, '', True))
        self.assertEqual(len(err.splitlines()), 2)  # the packet id and the ledger row are two codes, on line 7

    def test_the_switch_off_prints_one_line_and_exits_0(self):
        code, out, err = text_check('--title', 'PD3', plain='off')
        self.assertEqual((code, out, err), (0, 'Plain names: a reviewed profile turned the checks off '
                                               '(checks.plain_names = "off")\n', ''))

    def test_what_cannot_be_read_or_a_misuse_is_exit_2_with_one_line(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        binary = body_file(self, '')
        with open(binary, 'wb') as handle:
            handle.write(b'\xff\xfe plain words\n')
        policies = (os.path.join(folder.name, 'none.json'), os.path.join(FIXTURES, 'not-json-policy.json'),
                    os.path.join(FIXTURES, 'rules-not-object-policy.json'))
        oversize = body_file(self, 'plain words here\n' * 70000)
        for mode, extra in (('--body', ()), ('--title', ('--commit-policy', policies[0])),
                            ('--title', ('--commit-policy', policies[1])), ('--title', ('--commit-policy', policies[2])),
                            ('--title', ('--not-codes', 'a|b')), ('--title', ('--subject=a subject here',)),
                            ('--title', ('--bare-code-limit', '1')), ('--title', ('--policy', POLICY)),
                            ('--title', ('--plans', folder.name)), ('--title', ('--pinned', PINNED)),
                            ('--title', ('--worktree', folder.name))):
            value = os.path.join(folder.name, 'none.md') if mode == '--body' else 'a title of words'
            code, out, err = text_check(mode, value, *extra)
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), (mode, extra))
        for path in (binary, folder.name, oversize):
            code, out, err = text_check('--body', path)
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), path)
        for args in (('--kinds', KINDS, '--plain-names', 'on'), ('--kinds', KINDS, '--title=a title of words'),
                     ('--plain-names', 'on', '--title=a title of words'),
                     ('--kinds', KINDS, '--plain-names', 'on', '--title=a title of words', '--subject=a subject of words'),
                     ('--kinds', KINDS, '--plain-names', 'on', '--name', 'fix-demo-thing', '--commit-policy', 'x')):
            code, out, err = run(*args)
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), args)

    def test_the_gate_copy_of_the_check_runs_alone_and_never_reads_the_profile_for_a_text(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        alone = os.path.join(folder.name, 'plan_labels.py')
        shutil.copy(TOOL, alone)
        for title, want in (('feat(checks): two plain words (PD3)', 0), ('PD3', 1)):
            done = subprocess.run([sys.executable, '-I', '-B', alone, '--kinds', KINDS, '--plain-names', 'on',
                                   '--title=' + title], capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, want)


class ProfileRepo(unittest.TestCase):
    """A scratch repository whose commits hold a profile and a commit policy file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {'PATH': os.environ['PATH'], 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
        self.git('init', '-q', '-b', 'main')
        with open(os.path.join(HERE, 'testdata', 'example-profile.toml'), encoding='utf-8') as handle:
            self.example = handle.read()

    def git(self, *args):
        done = subprocess.run(['git', '-C', self.tmp.name, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c',
                               'commit.gpgsign=false', *args], env=self.env, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, policy='lower-case-policy.json', **settings):
        """A commit whose factory.toml is the example profile with SETTINGS under [checks], and the worktree's
        commit policy file (`.commitlintrc.json`) a copy of the fixture POLICY (none when POLICY is empty)."""
        text = self.example
        for key, value in settings.items():
            line = '%s = %s' % (key, json.dumps(value))
            text, count = re.subn(r'(?m)^%s = .*$' % key, lambda _: line, text, count=1)
            text = text if count else text.replace('[checks]\n', '[checks]\n' + line + '\n', 1)
        target = os.path.join(self.tmp.name, '.commitlintrc.json')
        if policy:
            shutil.copy(os.path.join(FIXTURES, policy), target)
        elif os.path.exists(target):
            os.remove(target)
        with open(os.path.join(self.tmp.name, 'factory.toml'), 'w', encoding='utf-8') as handle:
            handle.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', 'profile')
        return self.git('rev-parse', 'HEAD')

    def at(self, commit, text='PD3', *extra, mode='--title'):
        return run('--profile-at', commit, '--worktree', self.tmp.name, mode + '=' + text, *extra)


class ProfileAt(ProfileRepo):
    """--profile-at COMMIT --worktree DIR: the settings are the profile at that commit; no other source is read."""

    def test_the_base_profile_is_on_and_the_head_profile_off_so_a_bare_code_title_is_still_refused(self):
        base = self.commit()
        self.commit(plain_names='off')
        code, out, err = self.at(base)
        self.assertEqual((code, out, err.startswith('line 1: ')), (1, '', True))
        self.assertEqual(self.at(base, 'feat: two plain words (PD3)', mode='--subject')[0], 0)

    def test_a_base_profile_that_is_off_turns_the_check_off_and_says_so(self):
        code, out, err = self.at(self.commit(plain_names='off'))
        self.assertEqual((code, out.count('\n'), err), (0, 1, ''))
        self.assertIn('a reviewed profile turned', out)

    def test_not_codes_come_from_the_base_profile_and_the_commit_policy_from_the_worktree(self):
        title = 'fix(checks): decode H264 streams again (PLAN-SF-020 PD3)'
        self.assertEqual(self.at(self.commit(), title)[0], 1)
        self.assertEqual(self.at(self.commit(not_codes='H264'), title)[0], 0)
        self.assertEqual(self.at(self.commit(not_codes='h264'), title)[0], 0)  # the lower-case policy: either case
        self.assertEqual(self.at(self.commit(policy='upper-case-policy.json', not_codes='h264'), title)[0], 1)
        self.assertEqual(self.at(self.commit(policy='', not_codes='h264'), title)[0], 1)  # a missing file is skipped

    def test_a_profile_with_an_empty_label_kinds_is_refused_naming_the_fix(self):
        self.assertEqual(self.at(self.commit())[0], 1)
        code, out, err = self.at(self.commit(label_kinds=''))
        self.assertEqual((code, out), (2, ''))
        self.assertIn('delete the line to take the default', err)

    def test_what_cannot_be_read_is_exit_2_and_a_setting_beside_the_profile_is_refused(self):
        base = self.commit()
        here = ('--worktree', self.tmp.name)
        for args in (('--profile-at', '0' * 40, *here, '--title=PD3'), ('--profile-at', 'main', *here, '--title=PD3'),
                     ('--profile-at', base, '--title=PD3'), ('--profile-at', base, '--worktree', self.tmp.name + '/none', '--title=PD3'),
                     ('--profile-at', base, *here), ('--profile-at', base, *here, '--plan', 'x.md'),
                     ('--profile-at', base, *here, '--title=PD3', '--kinds', KINDS),
                     ('--profile-at', base, *here, '--title=PD3', '--plain-names', 'off'),
                     ('--profile-at', base, *here, '--title=PD3', '--not-codes', 'PD3'),
                     ('--profile-at', base, *here, '--title=PD3', '--commit-policy', 'x')):
            code, out, err = run(*args)
            self.assertEqual((code, out, len(err.splitlines())), (2, '', 1), args)
        self.commit(policy='not-json-policy.json')
        self.assertEqual(self.at(self.git('rev-parse', 'HEAD'))[0], 2)


def workflow_steps():
    """The steps of the PR body workflow, each as its text."""
    with open(WORKFLOW, encoding='utf-8') as handle:
        return re.split(r'(?m)^      - ', handle.read().split('\n    steps:\n', 1)[1])[1:]


def text_step():
    """The step that runs the PR text check: (its index, its text, its script)."""
    found = [(at, step) for at, step in enumerate(workflow_steps()) if 'plan_labels.py' in step]
    assert len(found) == 1, found
    return found[0][0], found[0][1], textwrap.dedent(found[0][1].split('run: |\n', 1)[1])


class CiStep(ProfileRepo):
    """The PR body workflow's text step, its commands run on a scratch repository: the base commit holds the check and
    a profile that is on, the head (the folder the step runs in) a copy that passes all and a profile that is off."""

    def setUp(self):
        super().setUp()
        for name in ('profile.py', os.path.join('checks', 'plan_labels.py')):
            target = os.path.join(self.tmp.name, 'pipeline', name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy(os.path.join(HERE, name), target)
        self.base = self.commit()
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = work.name
        self.git('clone', '-q', '--no-checkout', '.', os.path.join(self.work, 'base'))
        subprocess.run(['git', '-C', os.path.join(self.work, 'base'), 'checkout', '-q', '--detach', self.base],
                       env=self.env, check=True)
        os.makedirs(os.path.join(self.work, 'pipeline', 'checks'))
        with open(os.path.join(self.work, 'pipeline', 'checks', 'plan_labels.py'), 'w', encoding='utf-8') as handle:
            handle.write('import sys\nsys.exit(0)\n')
        with open(os.path.join(self.work, 'factory.toml'), 'w', encoding='utf-8') as handle:
            handle.write(self.example.replace('[checks]\n', '[checks]\nplain_names = "off"\n', 1))
        os.makedirs(os.path.join(self.work, 'bin'))
        os.symlink(sys.executable, os.path.join(self.work, 'bin', 'python3'))

    def go(self, title, body, script=None):
        """(exit code, stderr) of the step's SCRIPT under the env the workflow gives it, the way Actions runs it."""
        env = dict(self.env, TITLE=title, BASE_SHA=self.base, PATH=os.path.join(self.work, 'bin') + ':' + self.env['PATH'],
                   RUNNER_TEMP=os.path.dirname(body_file(self, body)))
        done = subprocess.run(['bash', '-e', '-c', script or text_step()[2]], cwd=self.work, env=env, capture_output=True,
                              text=True, check=False)
        return done.returncode, done.stderr

    def commands(self):
        return [line for line in text_step()[2].splitlines() if 'plan_labels.py' in line]

    def test_the_step_follows_the_body_step_takes_its_text_through_env_and_is_never_guarded(self):
        steps, (at, step, script) = workflow_steps(), text_step()
        first, second = steps[0], steps[1]
        self.assertEqual(first.splitlines()[0], second.splitlines()[0])  # the same pinned action line
        for line in ('path: base', 'ref: ${{ github.event.pull_request.base.sha }}', 'persist-credentials: false'):
            self.assertIn(line, second)
        self.assertGreater(at, next(n for n, s in enumerate(steps) if 'body.md' in s and 'pr_body.py' in s))
        self.assertIn('TITLE: ${{ github.event.pull_request.title }}', step)
        self.assertIn('BASE_SHA: ${{ github.event.pull_request.base.sha }}', step)
        self.assertNotIn('${{', script)
        with open(WORKFLOW, encoding='utf-8') as handle:
            self.assertIsNone(re.search(r'(?m)^\s*(- )?if:', handle.read()))

    def test_two_commands_run_the_base_copy_title_then_body_and_each_names_only_flags_the_base_lists(self):
        title, body = self.commands()
        self.assertEqual(len(self.commands()), 2)
        self.assertTrue(('--title=' in title) and ('--body=' in body) and not ('--body' in title or '--title' in body))
        helped = subprocess.run([sys.executable, '-I', '-B', os.path.join(self.work, 'base', 'pipeline', 'checks', 'plan_labels.py'),
                                 '--help'], capture_output=True, text=True, check=True).stdout
        for command in (title, body):
            self.assertTrue(command.startswith('python3 -I base/pipeline/checks/plan_labels.py '), command)
            for flag in re.findall(r'--[a-z][a-z-]*', command):
                self.assertIn(flag, helped, command)

    def test_the_base_copy_and_the_base_profile_decide_though_the_head_copy_passes_all_and_the_head_profile_is_off(self):
        self.assertEqual(self.go('PD3', 'Plain words here\n')[0], 1)
        self.assertEqual(self.go('feat: two plain words (PD3)', 'PD3\n')[0], 1)

    def test_a_good_title_and_body_pass_and_a_bad_one_is_refused_at_its_own_call_with_no_call_after(self):
        good, title = 'It runs python3 and checks sha256 digests\n', 'feat(next): parallel delivery scheduler (PLAN-SF-020 PD3)'
        self.assertEqual(self.go(title, good), (0, ''))
        code, err = self.go('feat: PD3 scheduler', 'fine\nPacket PD3 failed\n')
        self.assertEqual((code, err.startswith('line 1: '), 'line 2' in err), (1, True, False))  # the title call stops it
        code, err = self.go(title, 'fine\nPacket PD3 failed\n')
        self.assertEqual((code, err.startswith('line 2: ')), (1, True))

    def test_one_call_with_both_texts_is_exit_2_so_the_step_never_makes_one(self):
        both = 'python3 -I base/pipeline/checks/plan_labels.py --profile-at "$BASE_SHA" --worktree base "--title=$TITLE" "--body=$RUNNER_TEMP/body.md"'
        self.assertEqual(self.go('feat: two plain words (PD3)', 'fine\n', both)[0], 2)
        self.assertFalse(any('--title' in line and '--body' in line for line in text_step()[2].splitlines()))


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
