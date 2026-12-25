"""Specs for the plan template in templates/evidence/: it follows the validator's own lists (META, SECTIONS, FIELDS),
passes the strict validator and the label check once its id is filled in (so it states the two lines its sample packet
needs, created on the cut date), is refused while the id holds a brace, and is copied to the top of a tree. The review,
note and record templates are held to their own shapes below. The validator is this repository's, rendered with the
policy's grammar."""
import io
import ast
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import evidence_tree  # noqa: E402
import plans_install  # noqa: E402
import validate_plan  # noqa: E402
from checks import evidence_docs, plan_labels, plan_method  # noqa: E402

ROOT = os.path.dirname(HERE)
POLICY_PATH = os.path.join(ROOT, 'admission-policy.json')
SHIPPED = os.path.join(ROOT, 'templates', 'evidence')
TEMPLATE = os.path.join(SHIPPED, 'PLAN-TEMPLATE.md')
NEW = ('PLAN-REVIEW-TEMPLATE.md', 'DEVILS-ADVOCATE-TEMPLATE.md', 'NOTE-TEMPLATE.md', 'RECORDS.md')
BANNED = ('flow' + 'state', 'anthro' + 'pic', 'open' + 'ai', 'cla' + 'ude', 'gem' + 'ini', 'co' + 'pilot')
# The five records the page is pinned to: record -> (writer module, function, the signer adds `attestation`).
PINNED = {
    'packet.json': ('new_packet', 'make', False),
    'plan-approval.json': ('plan_approval', 'build_receipt', True),
    'agent-review-*.json': ('attest', 'cmd_review', True),
    'review-execution-*.json': ('attest', 'cmd_execution', True),
    'delivery.json': ('record_delivery', 'note', False),
}
# Listed on the page, not pinned to a writer here: named so that none is skipped silently.
UNPINNED = ('queue-entry.json', 'activation record', 'timing.md', 'landed.md')
KINDS = plan_labels.parse_kinds('feature fix chore')
RULES_PAGE = os.path.join(SHIPPED, 'documentation-rules.md')
RULE_KINDS = ['Front matter', 'Status words', 'Dates', 'File names', 'Width', 'Links', 'Plain names', 'Store first']
# Job status words belong to a workspace's job tools: built from fragments so this file names none whole.
JOB_WORDS = ('op' + 'en', 'clai' + 'med', 'land' + 'ed', 'aband' + 'oned')


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def judged(text):
    """(exit status, stderr) of the validator rendered with the policy's grammar, run on TEXT."""
    with open(POLICY_PATH, encoding='utf-8') as handle:
        policy = json.load(handle)['plan']
    plan_id, packet = plans_install.grammar(policy)
    validator = plans_install.rendered(read(os.path.join(HERE, 'validate_plan.py')), plan_id, packet, policy['section'])
    return plans_install.passes(validator.encode('utf-8'), text.encode('utf-8'))


class PlanTemplate(unittest.TestCase):
    def setUp(self):
        self.raw = read(TEMPLATE)

    def test_a_its_keys_sections_and_fields_are_the_validators_lists_in_order(self):
        lines = self.raw.split('\n')
        front = lines[1:lines.index('---', 1)]
        self.assertEqual([line.split(': ', 1)[0] for line in front], validate_plan.META)
        self.assertEqual(re.findall(r'^## [0-9]+\. (.*)$', self.raw, re.M), validate_plan.SECTIONS)
        self.assertEqual(re.findall(r'^- \*\*([^*]+):\*\*', self.raw, re.M), validate_plan.FIELDS)
        self.assertEqual(self.raw.count('### AB1 \u2014 '), 1)

    def test_a2_the_pitch_holds_seven_filled_fields_in_section_1_and_passes_the_check_under_any_fields(self):
        """`### Pitch` holds plan 55's five and the owner's five as seven fields in plan 058's order, each with text.
        A plan made from the template passes the method check under either five and when no field is named."""
        section = self.raw.split('\n## 1. Objective\n')[1].split('\n## 2. ')[0]
        self.assertIn('\n### Pitch\n', section)
        found = re.findall(r'^- \*\*(.+?)\.\*\* (.+)$', section.split('\n### Pitch\n')[1], re.M)
        self.assertEqual([name for name, _ in found], ['Problem', 'Appetite', 'Paths and turns', 'Solution sketch',
                                                       'Rabbit holes', 'Oracle', 'No-gos'])
        self.assertTrue(all(text.strip() for _, text in found), found)
        with open(POLICY_PATH, encoding='utf-8') as handle:
            policy = json.load(handle)['plan']
        grammar = tuple(plans_install.grammar(policy)) + (policy['section'],)
        filled = self.raw.replace('{plan id}', 'PLAN-SF-001')
        for fields in (('Problem', 'Appetite', 'Paths and turns', 'Oracle', 'No-gos'),
                       ('Problem', 'Appetite', 'Solution sketch', 'Rabbit holes', 'No-gos'), ()):
            method = {'name': 'shaped-kanban', 'packets_max': 2, 'lines_max': 400, 'pitch_fields': fields,
                      'applies_from': '2026-01-02'}  # on or before `created`: a missing pitch would be a fault
            with self.subTest(fields=fields):
                self.assertEqual(plan_method.check(filled, method, grammar), [])

    def test_b_with_a_real_id_the_validator_and_the_label_check_accept_it(self):
        filled = self.raw.replace('{plan id}', 'PLAN-SF-001')
        self.assertEqual(judged(filled), (0, ''))
        policy = os.path.join(ROOT, 'admission-policy.json')
        self.assertEqual(plan_labels.check_plan_bytes(filled.encode('utf-8'), KINDS, policy), [])

    def test_b2_the_template_is_created_on_the_cut_date_and_its_sample_packet_states_the_two_lines(self):
        """The two-line rule and the template agree: the validator reads TWO_LINES_FROM as the first day a plan must
        state `Edge cases:` and `Doc impact:`, and the template is created on that day with both lines in place."""
        self.assertEqual(re.findall(r'^created: (\S+)$', self.raw, re.M), [validate_plan.TWO_LINES_FROM])
        for name, label in (('Test oracle', 'Edge cases:'), ('Contract and failure behaviour', 'Doc impact:')):
            with self.subTest(field=name):
                field = re.search(r'^- \*\*%s:\*\*(.*(?:\n  .*)*)' % name, self.raw, re.M)[0]  # its next lines too
                self.assertIn(label, re.sub(r'`[^`]*`', '', field))
                filled = read(TEMPLATE).replace('{plan id}', 'PLAN-SF-001').replace(label, 'Notes:')
                status, message = judged(filled)
                self.assertEqual((status, 'packet AB1' in message, label in message), (1, True, True), message)

    def test_c_the_raw_template_is_refused_because_its_id_holds_a_brace(self):
        self.assertIn('id: {plan id}\n', self.raw)
        status, message = judged(self.raw)
        self.assertEqual(status, 1)
        self.assertTrue(message.strip())

    def test_d_it_names_no_project_and_no_model_provider(self):
        for name in sorted(os.listdir(SHIPPED)):
            text = read(os.path.join(SHIPPED, name)).lower()
            self.assertEqual([word for word in BANNED if word in text], [], name)


def writer_keys(module, function, signed):
    """The string keys of the first dict literal in function FUNCTION of the writer's source file (read, not imported:
    a signer module needs a factory home to import; a file that cannot be read or a function that is gone fails the
    spec), plus `attestation` for a record its signer seals."""
    found = [os.path.join(root, module + '.py') for root in (HERE, os.path.join(ROOT, 'signers'))
             if os.path.isfile(os.path.join(root, module + '.py'))]
    if not found:
        raise OSError('no writer source named %s.py' % module)
    path = found[0]
    tree = ast.parse(read(path))
    node = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == function)
    literal = next(node for node in ast.walk(node) if isinstance(node, ast.Dict))
    keys = {key.value for key in literal.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)}
    return keys | {'attestation'} if signed else keys


def page_records():
    """{record name: set of keys} from RECORDS.md: a `## name` heading, then a table whose rows start with `key`."""
    found, name = {}, None
    for line in read(os.path.join(SHIPPED, 'RECORDS.md')).split('\n'):
        if line.startswith('## '):
            name = line[3:].strip().strip('`')
            found[name] = set()
        elif name and re.match(r'^\| `[a-z0-9_]+` \|', line):
            found[name].add(line.split('`')[1])
    return found


def drift(page, writer):
    return sorted(page ^ writer)


class OtherTemplates(unittest.TestCase):
    def test_h_each_review_template_starts_with_a_verdict_and_ends_in_a_findings_table(self):
        for name in ('PLAN-REVIEW-TEMPLATE.md', 'DEVILS-ADVOCATE-TEMPLATE.md'):
            lines = read(os.path.join(SHIPPED, name)).rstrip('\n').split('\n')
            self.assertTrue(lines[0].startswith('verdict:'), name)
            self.assertTrue(lines[-1].startswith('| '), name)
            self.assertIn('| Finding |', '\n'.join(lines[-4:]), name)
            self.assertRegex(lines[-2], r'^\|[ :|-]+\|$', name)

    def test_h2_the_plan_review_template_uses_the_verdict_and_severity_words_of_the_reviewer_and_the_signer(self):
        template = read(os.path.join(SHIPPED, 'PLAN-REVIEW-TEMPLATE.md'))
        reviewer = read(os.path.join(ROOT, 'templates', 'pi', 'agents', 'factory-plan-reviewer.md'))
        signer = read(os.path.join(ROOT, 'signers', 'plan_approval.py'))
        self.assertEqual(template.split('\n')[0], 'verdict: ACCEPT or REVISE')
        for word in ('VERDICT: ACCEPT', 'VERDICT: REVISE'):
            self.assertIn(word, reviewer)
        self.assertIn('"VERDICT: ACCEPT"', signer)
        self.assertIn('P0 to P2', signer)
        self.assertIn('`P0` to `P3`', template)
        self.assertEqual([word for word in ('APPROVE', 'REQUEST-CHANGES', 'blocker') if word in template], [])

    def test_i_the_note_template_has_its_two_keys_and_its_headings(self):
        lines = read(os.path.join(SHIPPED, 'NOTE-TEMPLATE.md')).split('\n')
        self.assertEqual(lines[0], '---')
        front = lines[1:lines.index('---', 1)]
        self.assertEqual([line.split(': ', 1)[0] for line in front], ['status', 'created'])
        for line in front:
            value = line.split(': ', 1)[1]
            self.assertTrue(value and ': ' not in value and ' #' not in value, line)
        self.assertEqual([line for line in lines if line.startswith('## ')], ['## Context', '## Notes'])

    def test_j_the_page_lists_the_pinned_records_first_then_the_unpinned_ones(self):
        self.assertEqual(list(PINNED), ['packet.json', 'plan-approval.json', 'agent-review-*.json',
                                        'review-execution-*.json', 'delivery.json'])
        self.assertEqual(list(page_records())[:len(PINNED)], list(PINNED))
        self.assertEqual(sorted(list(page_records())[len(PINNED):]),
                         sorted(UNPINNED))

    def test_k_for_each_pinned_record_the_page_keys_equal_the_writers_keys(self):
        page = page_records()
        for record, (module, function, signed) in PINNED.items():
            self.assertEqual(drift(page[record], writer_keys(module, function, signed)), [], record)

    def test_l_a_key_added_to_a_writer_and_not_to_the_page_is_seen(self):
        keys = writer_keys('record_delivery', 'note', False)
        self.assertEqual(drift(keys, keys | {'extra'}), ['extra'])

    def test_m_a_writer_that_cannot_be_read_fails_and_does_not_skip(self):
        with self.assertRaises(OSError):
            writer_keys('no_such_writer_module', 'note', False)


def table_rows(text, heading):
    """The cells of each body row of the first table after the `## HEADING` line."""
    lines = text.split('\n')
    rows = []
    for line in lines[lines.index('## ' + heading) + 1:]:
        if line.startswith('|'):
            rows.append([cell.strip() for cell in line.strip('|').split('|')])
        elif rows:
            break
    return rows[2:]


def dead_links(text, folder):
    """Relative link targets in TEXT that name no file in FOLDER."""
    targets = re.findall(r'\]\(([^)#]+)(?:#[^)]*)?\)', text)
    return [target for target in targets if not os.path.exists(os.path.join(folder, target))]


def job_words_in(text):
    return [word for word in JOB_WORDS if '`' + word + '`' in text]


def long_lines(text):
    """Lines over 120 columns that are not table rows or fenced."""
    found, fenced = [], False
    for line in text.split('\n'):
        fenced ^= line.startswith('```')
        if not fenced and not line.startswith('|') and len(line) > 120:
            found.append(line)
    return found


class RulesPage(unittest.TestCase):
    def setUp(self):
        self.page = read(RULES_PAGE)

    def test_n_one_row_per_rule_kind(self):
        self.assertEqual([row[0] for row in table_rows(self.page, 'The rules')], RULE_KINDS)
        for row in table_rows(self.page, 'The rules'):
            self.assertEqual(len(row), 3, row)
            self.assertTrue(row[2], row)

    def test_o_the_kinds_table_has_the_seven_rows_and_the_two_keys(self):
        rows = table_rows(self.page, 'The kinds')
        self.assertEqual([row[0] for row in rows], ['plan', 'research note', 'note', 'report', 'job file',
                                                    'delivery work file', 'skipped'])
        self.assertIn('`evidence.notes`', rows[2][1])
        self.assertIn('only when that key is set', rows[2][1])
        self.assertIn('`evidence.reports`', rows[3][1])
        self.assertIn('only when that key is set', rows[3][1])

    def test_o2_the_page_claims_only_the_checks_that_exist(self):
        rules = table_rows(self.page, 'The rules')
        by_name = {row[0]: row[2] for row in rules}
        self.assertIn('plan_labels.py --name', by_name['File names'])
        self.assertIn('plan validator', by_name['Dates'])
        self.assertIn('the store check (`evidence_docs.py`, shown as notices by precheck)', by_name['Front matter'])
        self.assertIn('the store check', by_name['Links'])  # a relative link that resolves; the wikilink half is not
        self.assertIn('no check yet', by_name['Links'])  # the check reads no wikilink, so that half has no check
        self.assertNotIn('What the check asks', self.page)
        self.assertNotIn('Note, report: no check yet', self.page)
        self.assertIn('The store check reads each folder whose key is set', self.page.replace('\n', ' '))
        scope = self.page.split('## Scope\n')[1].split('\n## ')[0]  # the pages a structure run reads are named there
        for name in ('RECORDS.md', 'AGENTS.md', 'CONTEXT.md'):
            self.assertIn(name, scope)
        for path in ('pipeline/checks/plan_labels.py', 'pipeline/checks/research.py', 'pipeline/validate_plan.py'):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, path)), path)

    def test_p_the_plan_words_are_the_two_the_validator_accepts(self):
        status = dict((row[0], row[1]) for row in table_rows(self.page, 'Status words'))
        words = re.findall(r'`([^`]+)`', status['plan'])
        self.assertEqual(words, ['draft', 'review-candidate'])
        filled = read(TEMPLATE).replace('{plan id}', 'PLAN-SF-001')
        for word in words:
            self.assertEqual(judged(filled.replace('status: draft\n', 'status: %s\n' % word)), (0, ''), word)
        for other in ('final', 'open', 'approved'):
            status, message = judged(filled.replace('status: draft\n', 'status: %s\n' % other))
            self.assertEqual(status, 1, other)
            self.assertIn('status', message)

    def test_q_the_other_kinds_use_draft_and_final(self):
        rows = dict((row[0], row[1]) for row in table_rows(self.page, 'Status words'))
        for kind in ('research note', 'note', 'report'):
            self.assertEqual(re.findall(r'`([^`]+)`', rows[kind]), ['draft', 'final'], kind)

    def test_r_no_line_outside_a_table_is_over_120_columns(self):
        self.assertEqual(long_lines(self.page), [])
        self.assertEqual(long_lines('x' * 121 + '\n| ' + 'y' * 130 + ' |'), ['x' * 121])

    def test_s_every_link_resolves_and_a_dead_one_is_seen(self):
        self.assertEqual(dead_links(self.page, SHIPPED), [])
        self.assertEqual(dead_links('see [a](no-such-page.md) and [b](README.md#top)', SHIPPED), ['no-such-page.md'])

    def test_t_it_names_no_job_status_word_and_a_planted_one_is_seen(self):
        self.assertEqual(job_words_in(self.page), [])
        self.assertEqual(job_words_in('a job is `' + JOB_WORDS[2] + '`'), [JOB_WORDS[2]])

    def test_u_the_readme_links_to_it(self):
        self.assertIn('](documentation-rules.md)', read(os.path.join(SHIPPED, 'README.md')))

    def test_v_the_shipped_lists_are_read_by_the_store_check(self):
        values = {'evidence': {'root': ROOT, 'tree': 'templates/evidence', 'attempts': 'Metadata/attempts'},
                  'docs': {'columns': 120}}
        check = evidence_docs.Check(values, ROOT, None)
        lists = check.read_lists()
        self.assertEqual([heading for heading, globs in lists.items() if globs], list(evidence_docs.LIST_HEADINGS))
        self.assertIn('pr-body.md', lists['Job folder files'])
        self.assertIn('bug.md', lists['Job folder files'])  # the structure tests' clean store holds it: it is listed
        self.assertEqual(check.found, [])


class InTheTree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='evidence-templates-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.values = {'evidence': {'root': self.tmp, 'tree': 'proj', 'attempts': 'a', 'plans': 'p', 'research': '',
                                    'notes': '', 'reports': ''}}
        self.top = os.path.join(self.tmp, 'proj')

    def test_e_a_made_tree_holds_the_template_at_its_top(self):
        self.assertEqual(evidence_tree.TEMPLATES.get('PLAN-TEMPLATE.md'), '')
        evidence_tree.make(self.values)
        self.assertEqual(read(os.path.join(self.top, 'PLAN-TEMPLATE.md')), read(TEMPLATE))
        self.assertFalse(os.path.exists(os.path.join(self.top, 'p', 'PLAN-TEMPLATE.md')))

    def test_e2_a_made_tree_holds_the_four_new_files_at_its_top(self):
        evidence_tree.make(self.values)
        for name in NEW:
            self.assertEqual(evidence_tree.TEMPLATES.get(name), '')
            self.assertEqual(read(os.path.join(self.top, name)), read(os.path.join(SHIPPED, name)))

    def test_e3_a_made_tree_holds_the_rules_page_and_an_edited_copy_is_kept(self):
        self.assertEqual(evidence_tree.TEMPLATES.get('documentation-rules.md'), '')
        os.makedirs(self.top)
        mine = os.path.join(self.top, 'documentation-rules.md')
        evidence_tree.make(self.values)
        self.assertEqual(read(mine), read(RULES_PAGE))
        with open(mine, 'w', encoding='utf-8') as handle:
            handle.write('my own\n')
        evidence_tree.make(self.values)
        self.assertEqual(read(mine), 'my own\n')

    def test_f_a_copy_the_project_edited_is_left_alone(self):
        os.makedirs(self.top)
        mine = os.path.join(self.top, 'PLAN-TEMPLATE.md')
        with open(mine, 'w', encoding='utf-8') as handle:
            handle.write('my own\n')
        evidence_tree.make(self.values)
        self.assertEqual(read(mine), 'my own\n')

    def test_g_a_missing_template_is_one_error_line_and_no_half_made_tree(self):
        empty = os.path.join(self.tmp, 'empty')
        os.makedirs(empty)
        profile_file = os.path.join(self.tmp, 'factory.toml')
        before = sorted(os.listdir(self.tmp))
        errors = io.StringIO()
        with mock.patch.object(evidence_tree, 'TEMPLATE_DIR', empty), mock.patch.object(
                evidence_tree, 'read', return_value=self.values), contextlib.redirect_stderr(errors):
            status = evidence_tree.main(['--file', profile_file])
        self.assertEqual(status, 2)
        self.assertEqual(len(errors.getvalue().strip().split('\n')), 1)
        self.assertEqual(sorted(os.listdir(self.tmp)), before)


if __name__ == '__main__':
    unittest.main()
