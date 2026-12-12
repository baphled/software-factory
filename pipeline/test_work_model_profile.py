"""This repository's [source] work-model commands (factory.toml): all three name the checkout's workmodel.py, the
packet-ids one runs as the signer runs it and lists a plan's ids, and the references the records and the plan carry
pass the profile's reference grammar and the admission reader's read roots. The profile is the repository's own
factory.toml, loaded and validated like pipeline/test_admission_self.py loads it."""
import json
import os
import re
import subprocess
import sys
import tomllib
import unittest

import profile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from runner.admission.dropbox import _components, checked_roots  # noqa: E402
from runner.admission.metadata import AdmissionError  # noqa: E402
from runner.admission.reconcile.records import RecordGrammar  # noqa: E402

PLAN = b'id: PLAN-SF-001\n## 9. Packets\n### P1 \xe2\x80\x94 one\n## 10. End\n'


def own_values():
    """The repository's profile values, validated against the schema."""
    with open(os.path.join(ROOT, 'factory.toml'), 'rb') as handle:
        return profile.validate(tomllib.load(handle), profile.SCHEMA)


class OwnWorkModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.values = own_values()

    def command(self, key):
        return self.values['source'][key]

    # (a) The three commands are set, each first item a relative .py regular file under the repository root.
    def test_a_the_three_work_model_commands_are_set_and_name_a_file_of_this_checkout(self):
        commands = [self.command(key) for key in ('packet_ids', 'load_packet', 'check_approval')]
        self.assertTrue(all(commands))  # all three or none: the signer refuses a half-set profile
        for command, verb in zip(commands, ('ids', 'load', 'check')):
            first = command[0]
            self.assertEqual(command[1:], (verb,))
            self.assertTrue(first.endswith('.py'), first)
            self.assertFalse(os.path.isabs(first) or '..' in first.split('/'), first)
            self.assertTrue(os.path.isfile(os.path.join(ROOT, first)), first)

    # (b) The packet-ids command, run as the signer runs it (run_command: -I -B, the checkout as working directory,
    # an environment of PATH and LC_ALL alone, the plan bytes on stdin), lists the plan's ids.
    def test_b_the_packet_ids_command_run_as_the_signer_runs_it_lists_the_plan_s_ids(self):
        argv = self.command('packet_ids')
        environment = {'PATH': os.environ.get('PATH', ''), 'LC_ALL': 'C.UTF-8'}
        run = subprocess.run([sys.executable, '-I', '-B', os.path.join(ROOT, argv[0]), *argv[1:]],
                             input=PLAN, capture_output=True, cwd=ROOT, env=environment, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr.decode('utf-8', 'replace'))
        self.assertEqual(json.loads(run.stdout), {'packet_ids': ['PLAN-SF-001', 'PLAN-SF-001/P1']})

    # (c) The references the delivery writes and the gate reads fit the profile: an attempt reference and a record
    # under Metadata (as build_record.py builds them) fullmatch evidence.ref_pattern, and every reference's path —
    # the plan reference's included — passes the reader's read roots. The plan reference's own shape is the record
    # grammar's, not ref_pattern's: the gate reads plan_ref through read_bytes, which never applies ref_pattern.
    def test_c_the_attempt_record_and_plan_references_pass_the_pattern_and_the_read_roots(self):
        evidence = self.values['evidence']
        pattern = re.compile(evidence['ref_pattern'])
        prefixes = checked_roots(evidence['read_roots'])
        attempt = '%s/%s/wm4/admission.json' % (evidence['ref_prefix'], evidence['attempts'])
        record = '%s/%s' % (evidence['ref_prefix'], evidence['active'])
        plan = '%s/%s/PLAN-WM4.md' % (evidence['ref_prefix'], evidence['plans'])
        self.assertTrue(pattern.fullmatch(attempt), attempt)
        self.assertTrue(pattern.fullmatch(record), record)
        self.assertTrue(RecordGrammar.from_values(self.values).plan.fullmatch(plan), plan)
        for reference in (attempt, record, plan):
            _components(reference.partition(':')[2], prefixes)  # a path outside the roots raises

    # (d) The old `local:/software-factory/...` prefix matches neither the pattern nor the read roots.
    def test_d_the_old_reference_prefix_matches_neither_the_pattern_nor_the_read_roots(self):
        pattern = re.compile(self.values['evidence']['ref_pattern'])
        prefixes = checked_roots(self.values['evidence']['read_roots'])
        old = 'local:/software-factory/Metadata/attempts/wm4/admission.json'
        self.assertIsNone(pattern.fullmatch(old), old)
        with self.assertRaisesRegex(AdmissionError, 'not a readable evidence path'):
            _components(old.partition(':')[2], prefixes)


    # (e) WM7: the policy holds the plan-approval public key, 64 hex digits. `bytes.fromhex("")` accepts the empty
    # string, so an unset key would make the gate verify approvals against a zero-length key instead of refusing.
    def test_e_the_policy_names_the_plan_approval_public_key_as_64_hex_digits(self):
        with open(os.path.join(ROOT, self.values['admission']['policy']), encoding='utf-8') as handle:
            key = json.load(handle).get('plan_approval_public_key')
        self.assertRegex(key if isinstance(key, str) else '', r'\A[0-9a-f]{64}\Z')
        self.assertEqual(len(bytes.fromhex(key)), 32)


if __name__ == '__main__':
    unittest.main()
