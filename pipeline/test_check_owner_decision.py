"""Specs for pipeline/checks/owner_decision.py: each runs the check as a command on files written here, or calls
its list check; no home, no network."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'owner_decision.py')
AT = '2026-12-17, session 01abc'
Q = 'Owner decision: which?\n'


def run(*args):
    done = subprocess.run([sys.executable, '-I', '-B', TOOL, *args], capture_output=True, text=True, check=False)
    return done.returncode, done.stderr


class Vectors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, text, *flags):
        path = os.path.join(self.tmp.name, 'decide.md')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return run(path, *flags)

    def test_passes(self):
        for text in ("Owner decision: none\n\nOwner's answer:\n", Q + 'Default: a\n', Q + 'Owner-only: secret\n',
                     Q + 'Owner-only: owner-reserved\n'):
            with self.subTest(text=text):
                self.assertEqual(self.check(text), (0, ''))

    def test_faults_name_their_line(self):
        for text, line in ((Q + "Owner's answer:\n", 1), (Q + 'Default: a\nOwner-only: secret\n', 1),
                           (Q + 'Owner-only: convenience\n', 2), (Q + 'Default:\n', 2),
                           (Q + 'Default: a\nOwner decision: two?\n', 3)):
            with self.subTest(text=text):
                code, err = self.check(text)
                self.assertEqual(code, 1)
                self.assertIn('line %d:' % line, err)

    def test_proceeding_needs_assumed_or_an_answer_on_a_default(self):
        self.assertEqual(self.check(Q + 'Default: a\n')[0], 0)
        self.assertEqual(self.check(Q + 'Default: a\n', '--proceeding')[0], 1)
        for text in (Q + 'Default: a\nAssumed: a, %s\n' % AT, Q + "Default: a\nOwner's answer: b, 2026-12-18\n"):
            self.assertEqual(self.check(text, '--proceeding')[0], 0)

    def test_a_malformed_assumed_line_is_refused(self):
        for line in ('Assumed: a', 'Assumed: a, yesterday, session 1', 'Assumed: a, 2026-12-17'):
            with self.subTest(line=line):
                code, err = self.check(Q + 'Default: a\n%s\n' % line)
                self.assertEqual(code, 1)
                self.assertIn('line 3:', err)

    def test_an_owner_only_decision_stops_until_answered(self):
        text = Q + 'Owner-only: owner-reserved\n'
        self.assertEqual(self.check(text, '--proceeding')[0], 1)
        self.assertEqual(self.check(text + "Owner's answer: yes, 2026-12-18\n", '--proceeding')[0], 0)

    def test_two_decisions_the_second_answered(self):
        text = (Q + 'Default: a\nAssumed: a, %s\n\n' % AT + 'Owner decision: two?\nOwner-only: scope\n'
                "Owner's answer: no, 2026-12-18\n")
        self.assertEqual(self.check(text, '--proceeding'), (0, ''))

    def test_an_unreadable_file_exits_2_and_the_template_passes(self):
        self.assertEqual(run(os.path.join(self.tmp.name, 'none.md'))[0], 2)
        template = os.path.join(os.path.dirname(HERE), 'workflow', 'templates', 'decide.md')
        self.assertEqual(run(template, '--proceeding'), (0, ''))


class Lists(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('owner_decision', TOOL)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_the_lists_as_shipped_are_sound(self):
        self.assertEqual(self.mod.list_faults(self.mod.KINDS, self.mod.RESERVED), [])

    def test_kinds_lacking_a_kind_fail(self):
        for kind in self.mod.KINDS:
            self.assertTrue(self.mod.list_faults(tuple(k for k in self.mod.KINDS if k != kind), self.mod.RESERVED))

    def test_reserved_lacking_a_required_act_fails(self):
        for need in ('App creation', 'branch protection', 'project list', 'size exception', 'policy pin',
                     'generating or rotating a key', 'release.auto', 'release.live_checkout'):
            kept = tuple(a for a in self.mod.RESERVED if need not in a)
            self.assertNotEqual(kept, self.mod.RESERVED)
            self.assertTrue(self.mod.list_faults(self.mod.KINDS, kept), need)

    def test_reserved_holding_a_signing_act_fails(self):
        for act in ('signing a record', 'using the key'):
            self.assertTrue(self.mod.list_faults(self.mod.KINDS, self.mod.RESERVED + (act,)), act)


if __name__ == '__main__':
    unittest.main()
