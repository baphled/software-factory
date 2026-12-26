"""Specs for pipeline/checks/owner_decision.py: each runs the check as a command on files written here, or calls
its list check; no home, no network."""
import os
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'owner_decision.py')
AT = '2026-12-17, session 01abc'
Q = 'Owner decision: which?\n'
DAY, OWNER = '2026-12-26', 'next: ask: owner'
ANSWERED = ('match: 2/2 Notes/rules.md\nanswer: Notes/rules.md\nnext: answered: Notes/rules.md\n'
            'register: wrote DEC-20261227-001')
ENTRY = '\n## ask 2026-12-27T10:00Z\nquestion: %s\nkind: none\nkeywords: gate fold\narea: pipeline\nscope: local\n%s\n'
NO_ENTRY = 'no ask-gate entry for this question: run pipeline/ask_gate.py first'
QUOTED = "the ask gate answered this question: quote its answer as the Owner's answer: line, do not ask"
ONE = 'a decision holds exactly one of a Default: and an Owner-only: line'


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
        self.mod = types.SimpleNamespace(**runpy.run_path(TOOL))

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


class Asked(unittest.TestCase):
    """The ask gate, enforced: a job folder dated after DAY is judged by the asked.md beside its decide.md."""

    def job(self, folder='2026-12-27-job', question='which?', lines='Default: a\nAssumed: a, %s\n' % AT, asked=None):
        """A job folder FOLDER in its own temporary tree: decide.md (its decision on line 3, then LINES) and, unless
        ASKED is none, asked.md beside it (the record's text, or its bytes). The decide.md."""
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / folder / 'decide.md'
        path.parent.mkdir()
        path.write_text('# Job\n\nOwner decision: %s\n' % question + lines)
        if asked is not None:
            (path.parent / 'asked.md').write_bytes(asked.encode() if isinstance(asked, str) else asked)
        return path

    def holds(self, code, *faults, flags=(), **files):  # the check on a job (FILES: job's arguments): its exit code,
        path = self.job(**files)  # and stderr as sorted lines, each a (line number, message) naming the decide.md
        got, said = run(path, *flags)
        self.assertEqual((got, sorted(said.splitlines())),
                         (code, sorted('%s: line %d: %s' % (path, n, m) for n, m in faults)))

    def test_a_judged_decision_with_no_entry_is_refused(self):
        for asked, flags in [(a, f) for a in (None, '') for f in ((), ('--proceeding',))]:  # no asked.md; an empty one
            with self.subTest(asked=asked, flags=flags):
                self.holds(1, (3, NO_ENTRY), flags=flags, asked=asked)
        self.holds(1, (3, NO_ENTRY), (5, NO_ENTRY), lines='Default: a\nOwner decision: and this?\nDefault: a\n')
        path = self.job()
        run(path)
        self.assertEqual([p.name for p in path.parent.iterdir()], ['decide.md'])  # the refusal writes nothing

    def test_an_ask_owner_entry_for_the_same_question_passes(self):
        question = 'which *.[a-z]  (or ../../x)?'  # a like path or pattern: text, never run or opened
        for flags in ((), ('--proceeding',)):  # spacing differs; the entry's question is folded over two lines
            self.holds(0, question=question, flags=flags, asked=ENTRY % ('which *.[a-z]\n  (or ../../x)?', OWNER))

    def test_an_answered_only_entry_is_refused_unless_the_decision_holds_an_answer(self):
        asked = ENTRY % ('which?', ANSWERED)
        for flags in ((), ('--proceeding',), ('--asked',)):
            self.holds(1, (3, QUOTED), asked=asked, flags=flags)
            self.holds(0, asked=asked, flags=flags, lines="Default: a\nOwner's answer: yes, 2026-12-27\n")
        for record in (asked + ENTRY % ('which?', OWNER), ENTRY % ('which?', OWNER) + asked):  # any ask entry passes
            self.holds(0, asked=record)
        for other in ('is axb ready?', 'IS A.B READY?'):  # a like question is not the question: compared as text
            self.holds(1, (3, NO_ENTRY), question='is a.b ready?', asked=ENTRY % (other, ANSWERED))

    def test_an_unreadable_asked_md_exits_2(self):
        as_folder = self.job(lines='')  # a decision with a fault of its own, beside asked.md that is a folder
        (as_folder.parent / 'asked.md').mkdir()
        as_bytes = self.job('2026-12-27-bytes', lines='', asked=b'\xff\xfe')  # and bytes that are not UTF-8
        for path in (as_folder, as_bytes):
            for flags in ((), ('--asked',)):
                with self.subTest(path=path.parent.name, flags=flags):
                    got, said = run(path, *flags)
                    self.assertEqual((got, len(said.splitlines()), ': line ' in said), (2, 1, False))  # no fault first
                    self.assertRegex(said, r'\Aowner_decision\.py: cannot read .*asked\.md')

    def test_the_asked_flag_reports_only_ask_gate_faults_and_the_page_names_it(self):
        for flags, others in (((), 1), (('--proceeding',), 1), (('--asked',), 0)):  # --asked: the ask fault only
            self.holds(1, *[(3, ONE)] * others, (3, NO_ENTRY), flags=flags, lines='')
        self.holds(0, flags=('--asked',), folder=DAY + '-job', lines='')  # a folder dated DAY: not judged
        page, check = Path(HERE, '..', 'workflow', 'stages', '01-decide.md').read_text().split('## Check')
        for word in ('pipeline/ask_gate.py', '--asked', 'jobs/<date>-<name>/asked.md'):
            self.assertIn(word, page + check)
        self.assertIn('the job at hand', check)  # one old job never blocks another job's check

    def test_the_cut_over_day_and_older_or_undated_folders_are_not_judged(self):
        module = runpy.run_path(TOOL)
        self.assertEqual(module['ASK_FROM'], DAY)  # the commit's day: the docstring and the page's Check name it too
        page = Path(HERE, '..', 'workflow', 'stages', '01-decide.md').read_text().split('## Check')
        self.assertEqual((DAY in module['__doc__'], DAY in page[1]), (True, True))
        jobs = (dict(folder=DAY + '-job'), dict(folder='2026-12-25-job'), dict(folder='tmp'),  # the cut-over day,
                dict(question='none', lines='', asked=b'\xff\xfe'))  # the day before, undated; none reads no asked.md
        for job, flags in [(j, f) for j in jobs for f in ((), ('--proceeding',))]:
            with self.subTest(job=job, flags=flags):
                self.holds(0, flags=flags, **job)


if __name__ == '__main__':
    unittest.main()
