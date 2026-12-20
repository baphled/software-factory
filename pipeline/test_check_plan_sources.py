"""Specs for pipeline/checks/plan_sources.py: each vector of specs/plan-sources/ runs the check as a command on files
written here; no home, no network."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'plan_sources.py')
CASES = json.loads(pathlib.Path(HERE, '..', 'specs', 'plan-sources', 'vectors.json').read_text())['cases']


def run(*args):
    done = subprocess.run([sys.executable, '-I', '-B', TOOL, *args], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


class Vectors(unittest.TestCase):
    def test_every_vector(self):
        self.assertEqual(len(CASES), 10)
        for case in CASES:
            with self.subTest(case['name']), tempfile.TemporaryDirectory() as tmp:
                plan = os.path.join(tmp, 'PLAN-SF-099-r1-x.md')
                with open(plan, 'wb') as handle:
                    handle.write(('\n'.join(case['plan']) + '\n').encode())
                args = ['--plan', plan, '--jobs', os.path.join(tmp, 'jobs')]
                for name in case.get('jobs', []):
                    os.makedirs(os.path.join(tmp, 'jobs', name))
                for name in case.get('outside', []):
                    os.makedirs(os.path.join(tmp, name))
                if 'ledger' in case or 'ledger_bytes' in case:
                    ledger = os.path.join(tmp, 'ledger.md')
                    with open(ledger, 'wb') as handle:
                        handle.write(bytes.fromhex(case['ledger_bytes']) if 'ledger_bytes' in case
                                     else ('\n'.join(case['ledger']) + '\n').encode())
                    args += ['--ledger', ledger]
                if case.get('legacy'):
                    args += ['--legacy', hashlib.sha256(pathlib.Path(plan).read_bytes()).hexdigest()]
                code, out = run(*args)
                self.assertEqual(code, case['exit'], out)
                for text in case.get('has', []):
                    self.assertIn(text, out)
                for text in case.get('not', []):
                    self.assertNotIn(text, out)

    def test_another_files_digest_does_not_pass_a_legacy_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = os.path.join(tmp, 'PLAN-SF-099-r1-x.md')
            pathlib.Path(plan).write_text('| ID | Requirement | Packets |\n|---|---|---|\n')
            code, out = run('--plan', plan, '--legacy', '0' * 64)
        self.assertEqual((code, 'no Sources column' in out), (1, True), out)

    def test_a_missing_plan_exits_2(self):
        code, out = run('--plan', os.path.join(HERE, 'no-such-plan.md'))
        self.assertEqual(code, 2, out)


if __name__ == '__main__':
    unittest.main()
