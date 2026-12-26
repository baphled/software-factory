"""decision_register.py on a temporary project: one line an entry, the next id, once, a lock, flags, the gate's run."""
import contextlib, fcntl, importlib, io, os, shutil, time, unittest
from pathlib import Path
from unittest.mock import patch

from test_ask_gate import ANSWERED, DATED, DIRECTIONS, GOOD, NOW, Ask, write

ENTRY = ('date: 2026-12-24\narea: pipeline\nscope: local\ndecision: the gate folds a line\nfollows: rule 4\n'
         'source: jobs/x/decide.md\noverrulable: yes\n')
FOLDER, FLAG, WROTE = 'blank/Knowledge/Decisions', 'ADR candidate: ', 'register: wrote DEC-20261224-%s'
Q = 'question: which way?\n'
named = lambda lines, start: [line for line in lines if line.startswith(start)]
flag = lambda *pairs: sorted(FLAG + 'DEC-20261224-%s: %s' % pair for pair in pairs)


def row(id_, area='pipeline', scope='local', decision='the gate folds a line', follows='rule 4',
        source='jobs/x/decide.md', overrulable='yes', by='none', question='none'):  # ENTRY's line, fields changed
    return ('- DEC-%s | date: 2026-12-24 | area: %s | scope: %s | decision: %s | follows: %s | source: %s | '
            'overrulable: %s | superseded by: %s | question: %s' % (id_, area, scope, decision, follows, source,
                                                                    overrulable, by, question))


class Store(Ask):
    def setUp(self):
        super().setUp()
        self.register = os.path.join(self.store, FOLDER, 'register.md')
        os.makedirs(os.path.dirname(self.register))

    def call(self, text, ask=False):  # (code, stdout lines, stderr) of an append of TEXT, or with ASK of the gate's run
        if ask:
            return self.ask(text)
        mod, out, err = importlib.import_module('decision_register'), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod.main(['append', write(os.path.join(self.project.worktree, 'e.txt'), text)])
        return code, out.getvalue().splitlines(), err.getvalue()

    def read(self):  # the register's (entry lines, sorted flag lines)
        lines = Path(self.register).read_text().splitlines() if os.path.exists(self.register) else []
        return named(lines, '- DEC-'), sorted(named(lines, FLAG))

    def holds(self, text, code, *lines, ask=False, after=None):  # the run exits CODE, says each of LINES, and the
        got, out, err = self.call(text, ask)  # register then holds AFTER (its entry lines, its sorted flag lines)
        self.assertEqual((got, all(l in out or l in err for l in lines), after is None or self.read()),
                         (code, True, after is None or after))


class AppendTest(Store):
    def test_a_malformed_entry_is_refused_and_nothing_is_written(self):
        for old, new in (('scope: local', 'scope: global'), ('area: pipeline', 'area:'), ('yes', 'maybe'),
                         ('2026-12-24', '24 Dec'), ('follows: rule 4\n', ''), ('the gate folds a line', '\x07\x08'),
                         ('jobs/x/decide.md', '../x.md'), ('jobs/x/decide.md', '/x.md'),
                         ('yes\n', 'yes\narea: pipeline\n'), ('yes\n', 'yes\nextra: x\n'),
                         ('yes\n', 'yes\nquestion:\n'), ('yes\n', 'yes\nquestion: \t \x07\n')):
            with self.subTest(new=new):
                self.holds(ENTRY.replace(old, new), 1)
        self.assertEqual(os.path.exists(self.register), False)

    def test_an_entry_is_one_line_with_the_next_id_once_and_supersedes_by_a_new_line(self):
        first, one = ENTRY + Q, row('20261224-001', question='which way?')
        second = first.replace('jobs/x/decide.md', 'pr:303').replace('the gate folds a line', 'a | b\x07c')
        self.assertEqual(os.path.exists(self.register), False)
        self.holds(first, 0, WROTE % '001')  # the missing register.md is made
        self.holds(first, 0, 'register: kept DEC-20261224-001', after=([one], []))  # the same source and question: once
        self.holds(second, 0, WROTE % '002')  # the same question from a new source: the old entry is closed
        self.assertEqual(Path(self.register).read_text(), '\n'.join([one,  # the earlier bytes kept; `|` and a control
            row('20261224-002', decision='a / b c', source='pr:303', question='which way?'),  # character cleaned
            row('20261224-001', by='DEC-20261224-002', question='which way?'),
            FLAG + 'DEC-20261224-001: overruled']) + '\n')  # the old id, flagged once it is superseded

    def test_cannot_run_exits_2(self):
        reg, junk, last = self.register, '- DEC-20261224-01 | junk\n', row('20261224-999', source='old') + '\n'
        causes = ((lambda: write(reg, junk), 'DEC-20261224-01'),  # a malformed line, named
                  (lambda: write(reg, last), ''),  # a day's 1000th id
                  (lambda: (os.remove(reg), os.mkdir(reg)), ''),  # an unreadable register
                  (lambda: shutil.rmtree(os.path.dirname(reg)), ''))  # no Decisions folder
        for n, (break_it, said) in enumerate(causes):
            with self.subTest(cause=n):
                break_it()  # each cause replaces the register's whole state: no fresh store a cause
                self.holds(ENTRY, 2, *filter(None, (said,)))
        os.makedirs(os.path.dirname(reg))  # the last cause removed the folder
        bare = row('20261224-001', source='old')  # a last line with no new line, another source's entry
        write(reg, bare)
        self.holds(ENTRY, 2, 'last line has no new line', after=([bare], []))  # refused: nothing glued onto it
        write(reg, bare + '\n')
        self.holds(ENTRY, 0, WROTE % '002', after=([bare, row('20261224-002')], []))  # then appended: the lock is free

    def test_a_held_lock_refuses_with_register_busy(self):
        self.holds(ENTRY, 0, WROTE % '001')
        one = Path(self.register).read_bytes()
        with open(self.register) as held, patch.object(time, 'sleep'):  # no pause between the tries
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)  # held elsewhere: another descriptor conflicts
            self.holds(ENTRY.replace('jobs/x/', 'jobs/y/'), 2, 'register: busy')
        self.assertEqual(Path(self.register).read_bytes(), one)  # nothing written


class CandidateTest(Store):
    def test_flags_are_written_once_per_id_and_reason(self):
        first, one = ENTRY.replace('scope: local', 'scope: architecture'), row('20261224-001', scope='architecture')
        second = first.replace('area: pipeline', 'area: cli').replace('jobs/x/', 'jobs/y/')
        two = row('20261224-002', area='cli', scope='architecture', source='jobs/y/decide.md')
        third = ENTRY.replace('jobs/x/', 'jobs/z/').replace('rule 4', 'rule 9') + Q
        three = row('20261224-003', follows='rule 9', source='jobs/z/decide.md', question='which way?')
        recurred = flag(('001', 'architecture'), ('002', 'architecture'), ('001', 'recurs'), ('002', 'recurs'))
        for text, id_, entries, flags in ((first, '001', [one], flag(('001', 'architecture'))),
                                          (second, '002', [one, two], recurred),  # another area: both recur
                                          (third, '003', [one, two, three], recurred)):  # another follows: none
            with self.subTest(id_=id_):
                self.holds(text, 0, WROTE % id_, after=(entries, flags))
        overruled = FLAG + 'DEC-20261224-003: overruled'
        four = three.replace('003', '004').replace('jobs/z/', 'jobs/w/')
        self.holds(third.replace('jobs/z/', 'jobs/w/'), 0, WROTE % '004', overruled, after=(
            [one, two, three, four, three.replace('by: none', 'by: DEC-20261224-004')], sorted(recurred + [overruled])))
        self.assertEqual(os.listdir(os.path.join(self.project.worktree, 'docs')), ['RULES.md'])


class GateTest(Store):
    def test_an_answered_question_writes_one_entry_and_a_failing_register_keeps_the_outcome(self):
        answer = row('20261224-001', decision='The gate will fold a record line.', source=DIRECTIONS, overrulable='no',
                     follows='owner direction: Decisions (2026)', question='does a widget fold a record line')
        wrote, skipped = WROTE % '001', 'register: skipped, no Decisions folder'
        kept = wrote.replace('wrote', 'kept')
        for body, text, told, after in (('', GOOD, None, ([], [])), (DATED, GOOD + 'kind: secret\n', None, ([], [])),
                                        (DATED, GOOD, wrote, ([answer], [])), (DATED, GOOD, kept, ([answer], []))):
            write(os.path.join(self.store, DIRECTIONS), body)
            with patch.object(time, 'gmtime', return_value=NOW):  # the run's UTC day
                code, out, _ = self.call(text, ask=True)
            self.assertEqual((code, named(out, 'register:'), self.read()), (0, [told] * bool(told), after))
        self.assertIn(ANSWERED[1] + '\n' + wrote + '\n', Path(self.record).read_text())  # printed, and appended
        shutil.rmtree(os.path.dirname(self.register))
        self.holds(GOOD, 0, skipped, ask=True)  # no Decisions folder: skipped, exit 0
        os.makedirs(os.path.dirname(self.register))
        reg, gate, appends, told = self.register, importlib.import_module('ask_gate'), [], [wrote, kept, skipped]

        def failing(file, mode='r', *args, **kwargs):  # the second append to asked.md raises: the register line's
            appends.append(str(file).endswith('asked.md') and 'a' in mode)
            if appends[-1] and sum(appends) > 1:
                raise OSError('locked')
            return io.open(file, mode, *args, **kwargs)
        wt = self.project.worktree

        def stands(path):  # the cause: REGISTER points at PATH, whatever the gate makes of it
            return lambda stack: stack.enter_context(patch.object(gate, 'REGISTER', path))
        causes = ((lambda stack: write(reg, '- DEC-x | junk\n'), 'not written'),  # a malformed register
                  (stands('x'), 'not written'),  # absent
                  (stands(write(os.path.join(wt, 'no_add.py'), 'X = 1\n')), 'not written'),  # no `add`
                  (stands(write(os.path.join(wt, 'nd.py'), 'import nope_xyz\n')), 'not written'),  # a failed import
                  (stands(write(os.path.join(wt, 'raises.py'), 'X = Y\n')), 'not written'),  # raises as it loads
                  (lambda stack: (os.remove(reg), stack.enter_context(patch('builtins.open', failing))), ''))
        for break_it, line in causes:
            with self.subTest(line=line), contextlib.ExitStack() as stack:  # each cause's patch ends with its row
                break_it(stack)
                code, out, _ = self.call(GOOD, ask=True)
                new = named(out, 'register: not written:')  # such a line is appended too; a failed append: none
                record = Path(self.record).read_text()
                self.assertEqual((code, ANSWERED[1] in out, bool(named(out, 'register: ' + line))), (2, True, True))
                self.assertEqual((record.endswith(ANSWERED[1] + '\n' + ''.join(l + '\n' for l in new)),
                                  named(record.splitlines(), 'register:')), (True, told + new))  # the entry stands
                told += new
        self.assertEqual(sum(appends), 2)  # the third cause reached its second append
