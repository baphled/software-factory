"""Specs for the plan template in templates/evidence/: it follows the validator's own lists (META, SECTIONS, FIELDS),
passes the strict validator and the label check once its id is filled in, is refused while the id holds a brace, and
is copied to the top of a tree. The validator is this repository's, rendered with the policy's grammar."""
import io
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
from checks import plan_labels  # noqa: E402

ROOT = os.path.dirname(HERE)
POLICY_PATH = os.path.join(ROOT, 'admission-policy.json')
TEMPLATE = os.path.join(ROOT, 'templates', 'evidence', 'PLAN-TEMPLATE.md')
KINDS = plan_labels.parse_kinds('feature fix chore')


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

    def test_b_with_a_real_id_the_validator_and_the_label_check_accept_it(self):
        filled = self.raw.replace('{plan id}', 'PLAN-SF-001')
        self.assertEqual(judged(filled), (0, ''))
        policy = os.path.join(ROOT, 'admission-policy.json')
        self.assertEqual(plan_labels.check_plan_bytes(filled.encode('utf-8'), KINDS, policy), [])

    def test_c_the_raw_template_is_refused_because_its_id_holds_a_brace(self):
        self.assertIn('id: {plan id}\n', self.raw)
        status, message = judged(self.raw)
        self.assertEqual(status, 1)
        self.assertTrue(message.strip())

    def test_d_it_names_no_project_and_no_model_provider(self):
        banned = ('flow' + 'state', 'anthro' + 'pic', 'open' + 'ai', 'cla' + 'ude', 'gem' + 'ini', 'co' + 'pilot')
        self.assertEqual([word for word in banned if word in self.raw.lower()], [])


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
