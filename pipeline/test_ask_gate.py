"""ask_gate.py on a temporary project: the store is searched before an owner question, and each run is recorded."""
import contextlib, importlib, io, json, os, shutil, stat, subprocess, sys, time, unittest
from pathlib import Path
from unittest.mock import patch

import profile
from checks.owner_decision import KINDS
from test_profile_home import HelperTestCase, Project

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ask_gate.py')
JOB, OTHER = '2026-12-24-ask', '2026-12-20-other'  # the asking job's folder, and another job's
QUESTION = 'question: %s\njob: %s\nkeywords: gate fold\narea: pipeline\nscope: local\n'
GOOD = QUESTION % ('does a widget fold a record line', JOB)  # no owner word, no reserved act
LONG = ('fold widget ' * 25)[:-1] + 'x'  # 300 characters: the most a question may hold
DATED = '# Owner directions\n## Decisions (2026)\n- The gate will fold a record line.\n'  # a page that answers
OWNER = "owner-only: %s, always the owner's (pipeline/checks/owner_decision.py)"
NOW = time.struct_time((2026, 12, 24, 23, 59, 0, 3, 358, 0))  # the patched UTC clock: 2026-12-24T23:59Z
NAMED = ('match:', 'answer:', 'owner-only:', 'next:')  # the lines a case names, never a whole stdout
OUTCOME, ASKS = NAMED[1:], ['next: ask: owner']  # without the matches; what an unanswered question prints
DIRECTIONS, DECISION, NOTES = '_meta/owner-directions.md', 'jobs/%s/decide.md', 'blank/Knowledge/Notes/'
ANSWERED = ['answer: ' + DIRECTIONS, 'next: answered: ' + DIRECTIONS]


with_jobs = lambda text: text.replace('[evidence]\n', '[evidence]\njobs = "jobs"\n', 1)  # a key set_key cannot add


def adr_gate(text):  # factory.toml's `adr` gate, name too (GATE requires one), around ADR_GATE_REPOSITORY's words
    gate = 'gates = [{ argv = %s, trusted_from = %s, trusted = %s, name = "adr", phase = "pre-push", blocking = true }]'
    gate %= tuple(json.dumps(profile.ADR_GATE_REPOSITORY[k]) for k in ('argv', 'trusted_from', 'trusted'))
    # the [adr] line's comment hides it from set_key, so the dir line is rewritten here
    return with_jobs(text).replace('gates = []', gate, 1).replace('\ndir = ""', '\ndir = "docs/adr"', 1)


def write(path, text):  # bytes too: a page or a question file that is not UTF-8
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
    return path


class Ask(HelperTestCase):
    def setUp(self, change=with_jobs):  # a case that needs another store calls it again
        super().setUp()
        self.enterContext(patch.dict(os.environ))  # FACTORY_PLAN_HOME removed: the store is the profile's own
        os.environ.pop('FACTORY_PLAN_HOME', None)
        self.project = Project(change)
        self.addCleanup(self.project.remove)
        self.addCleanup(os.chdir, os.getcwd())
        self.store, self.record = self.project.tmp, os.path.join(self.project.tmp, 'jobs', JOB, 'asked.md')
        [os.makedirs(os.path.join(self.store, f)) for f in ('blank/Knowledge/Plans', os.path.dirname(self.record))]
        os.chdir(self.project.worktree)

    def ask(self, text=GOOD, gate=None):  # (exit code, stdout lines, stderr); None: no question file
        gate = gate or importlib.import_module('ask_gate')  # absent on the base: each case fails on its own
        path = os.path.join(self.project.worktree, 'q.txt')  # not .md: the checkout is inside the store, and read
        if text is not None:
            write(path, text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = gate.main([path])
        return code, out.getvalue().splitlines(), err.getvalue()

    def search(self, pages, expected, text=GOOD, named=NAMED):  # pages written, then exactly these named lines
        [write(os.path.join(self.store, path), body) for path, body in pages.items()]
        code, out, _ = self.ask(text)
        self.assertEqual((code, [line for line in out if line.startswith(named)]), (0, expected))


class AnswerTest(Ask):
    def test_a_dated_owner_direction_answers_and_an_undated_one_does_not(self):
        for page, lines in ((DATED, ANSWERED), (DATED.replace(' (2026)', ''), ASKS),  # undated: no year
                            (DATED.replace('gate will', 'gate will\n  '), ANSWERED),  # its indented lines count
                            (DATED.replace('will fold', 'is'), ASKS)):  # a term missing
            with self.subTest(page=page):
                self.search({DIRECTIONS: page}, lines, named=OUTCOME)

    def test_another_jobs_answered_decision_answers_and_the_asking_jobs_own_never_does(self):
        decision, answer = 'Owner decision: may the gate fold a record line?\n', "Owner's answer: yes, always\n"
        for job, block, lines in ((OTHER, decision + answer, ['answer: ', 'next: answered: ']),
                                  (OTHER, decision + "Owner's answer: \n", []),  # an empty answer covers nothing
                                  (OTHER, decision + 'Owner-only: scope\nOwner decision: none\n' + answer, []),
                                  (JOB, decision + answer, [])):  # the asking job's own decision never covers
            self.setUp()  # a fresh store a variant; a block ends at the next decision line, answered or not
            self.search({DECISION % job: block}, ['match: 2/2 ' + DECISION % job]
                        + [line + DECISION % job for line in lines] + ASKS * (not lines))

    def test_a_note_adr_or_register_page_is_listed_but_never_answers(self):
        self.setUp(adr_gate)  # the gate holds its name, so values_of passed _adr_rule
        self.project.put('docs/adr/0001-fold.md', DATED)
        paths = ['docs/adr/0001-fold.md', 'blank/Knowledge/Decisions/register.md', 'blank/Knowledge/Notes/n.md',
                 'blank/Knowledge/Intake/i.md']  # Intake: made here; the store holds none
        self.search(dict.fromkeys(paths[1:], DATED), ['match: 2/2 %s' % path for path in paths] + ASKS)

    def test_the_first_answer_in_source_order_is_the_answer(self):
        self.search({DIRECTIONS: DATED, DECISION % OTHER: "Owner decision: x\nOwner's answer: the gate can fold.\n"},
                    [ANSWERED[0], 'answer: ' + DECISION % OTHER, ANSWERED[1]], named=OUTCOME)


class ClassTest(Ask):
    def test_a_declared_kind_asks_the_owner_even_when_answered(self):
        for kind in KINDS + ('security', 'gate', 'release', 'irreversible'):
            self.search({DIRECTIONS: DATED}, [OWNER % ('kind ' + kind)] + ASKS, GOOD + 'kind: %s\n' % kind, OUTCOME)

    def test_owner_only_reasons_print_in_a_fixed_order(self):
        for question, kind, reason in (('does branch protection gate the secret fold?', 'secret', 'kind secret'),
                                       ('does branch protection gate the fold?', '', 'word gate'),  # word before act
                                       ('may the project list gain branch protection?', '', 'act branch protection'),
                                       ('does the gateway fold a record line?', '', None)):  # gateway is no word
            self.search({DIRECTIONS: DATED}, ANSWERED if reason is None else [OWNER % reason] + ASKS,
                        QUESTION % (question, JOB) + 'kind: %s\n' % kind * bool(kind), OUTCOME)


class GrammarTest(Ask):
    def test_a_malformed_question_file_exits_1_and_writes_nothing(self):
        lines = GOOD.splitlines(True)  # the question, job, area and scope lines: each once removed, a key absent
        bad = [GOOD.replace(line, '', 1) for line in lines[:2] + lines[3:]]
        bad += [GOOD + extra for extra in ('extra: x\n', 'area: pipeline\n', 'kind: whatever\n', 'option: 1\n' * 10)]
        bad += [GOOD.replace(*change) for change in (
            ('gate fold', 'gate'), ('gate fold', 'one two three four five six seven eight nine'),  # one, nine terms
            ('gate fold', 'gate with'), ('gate fold', 'gate a/b'),  # a stop word, a bad term
            ('fold', 'fold\x07', 1), ('scope: local', 'scope: global'), (JOB, '2026-12-24-a..b'))]  # a control char
        full = (GOOD + '#').ljust(16383, 'x') + '\n'  # 16384 bytes: the most; one byte more is refused
        bad += [GOOD.replace('record', 'r\xe9cord').encode('latin-1'), full[:-1] + 'x\n', QUESTION % (LONG + 'y', JOB)]
        for text, count in [(text, 1) for text in bad] + [(GOOD.replace(lines[3], '').replace(lines[4], ''), 2)]:
            with self.subTest(text=text[:40]):
                code, out, err = self.ask(text)
                self.assertEqual((code, out, len(err.splitlines())), (1, [], count))
        self.assertFalse(os.path.exists(self.record))
        os.makedirs(os.path.join(self.store, 'jobs', '2026-12-24-a.b'))
        for text in (full, GOOD.replace('gate fold', 'gate fold one two three four five six'), QUESTION % (LONG, JOB),
                     GOOD.replace(JOB, '2026-12-24-a.b'), GOOD.replace('gate fold', 'ADR-0006 fold')):
            self.assertEqual(self.ask(text)[0], 0)  # 16384 bytes, 2 and 8 terms, 300 characters, a job with `.`, an ADR

    def test_cannot_run_exits_2_with_nothing_on_stdout(self):
        gate = importlib.import_module('ask_gate')
        for step, text, break_it in (('an absent file', None, lambda: None),
                ('a missing job folder', GOOD, lambda: os.rmdir(os.path.dirname(self.record))),
                ('a missing plans parent', GOOD, lambda: shutil.rmtree(os.path.join(self.store, 'blank'))),
                ('a profile that fails', GOOD, lambda: shutil.rmtree(self.project.home)),
                ('a project with no jobs line', GOOD, lambda: self.setUp(lambda text: text)),
                ('a failed append', GOOD, lambda: os.makedirs(self.record)),  # the record is written before stdout
                ('an unloadable check', GOOD, lambda: self.enterContext(patch.object(gate, 'OWNER_DECISION', 'x')))):
            with self.subTest(step=step):
                self.setUp()  # a fresh store a step: one cause each
                break_it()
                code, out, err = self.ask(text, gate)
                self.assertEqual((code, out, len(err.splitlines())), (2, [], 1))


class RecordTest(Ask):
    def test_each_run_appends_one_entry_and_keeps_the_earlier_bytes(self):
        self.assertFalse(os.path.exists(self.record))
        entry = ['', '## ask 2026-12-24T23:59Z', 'question: does a widget fold a record line', 'kind: none',
                 'keywords: gate fold', 'area: pipeline', 'scope: local'] + ASKS + ['empty: gate', 'empty: fold']
        later = entry[:3] + ['kind: secret'] + entry[4:7] + ['option: one', OWNER % 'kind secret'] + entry[7:]
        with patch.object(time, 'gmtime', return_value=NOW):
            self.ask()
            self.ask(GOOD + 'kind: secret\noption: one\n')
        text = Path(self.record).read_text()  # each entry: one blank line first, kept as one empty line by the fold
        self.assertEqual(text, '\n'.join(entry) + '\n' + '\n'.join(later) + '\n')  # the earlier bytes kept
        self.ask(QUESTION % (LONG, JOB))
        later = Path(self.record).read_text()[len(text):]
        self.assertEqual((max(map(len, later.splitlines())) <= 120, '\n  ' in later), (True, True))  # folded, 2 spaces

    def test_the_file_runs_as_a_command(self):
        self.assertEqual((stat.S_IMODE(os.stat(SCRIPT).st_mode), Path(SCRIPT).read_bytes()[:2]), (0o755, b'#!'))
        run = subprocess.run([sys.executable, '-I', SCRIPT, write(os.path.join(self.project.worktree, 'q.txt'), GOOD)],
                             env=self.project.env(), capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stderr, [l for l in run.stdout.splitlines() if l.startswith('next:')]),
                         (0, '', ASKS))


class SearchTest(Ask):
    def test_matches_print_by_group_then_count_then_path_and_stop_at_twenty(self):
        self.search({}, ASKS)  # the plans folder alone: no folder beside it, so no match
        paths = ['blank/Knowledge/%s' % end for end in (
            'ADRs/x.md', 'Decisions/x.md', 'Notes/x.md', 'Epics/x.md', 'CONTEXT.md', 'Intake/x.md')]  # each read once
        self.search(dict.fromkeys(paths, DATED), ['match: 2/2 %s' % path for path in paths] + ASKS)
        self.setUp()  # a fresh store
        for n in reversed(range(21)):  # written in reverse: the print order is not the listing order
            write(os.path.join(self.store, NOTES, 'n%02d.md' % n), 'gate fold\n')
        write(os.path.join(self.store, NOTES, 'a.md'), 'gate\n')  # one term: after every page holding both
        self.assertEqual(self.ask()[1][:21],
                         ['match: 2/2 ' + NOTES + 'n%02d.md' % n for n in range(20)] + ['match: 2 more'])
        [os.remove(os.path.join(self.store, NOTES, n)) for n in ('a.md', 'n20.md')]
        self.assertEqual(self.ask()[1][19:], ['match: 2/2 ' + NOTES + 'n19.md'] + ASKS)  # twenty: no more line

    def test_whole_words_ids_and_adr_numbers_match_and_parts_and_other_files_do_not(self):
        self.search({NOTES + 'gates.md': 'gates galore\n', NOTES + 'digit.md': 'REQ-X1-023 XREQ-X1-02\n'}, ASKS)
        for path in (NOTES + 'gate.pdf', 'blank/Knowledge/Plans/PLAN-XY-12-r1-gate.md', 'jobs/%s/timing.md' % JOB):
            write(os.path.join(self.store, path), 'gate\n')  # a PDF, a plan, a job's other file: never read
        write(os.path.join(self.store, 'blank/Knowledge/ADRs/0006-x.md'), '# untitled\n')  # held by its name
        held = dict(zip((NOTES + 'both.md', NOTES + 'id.md', NOTES + 'odd.md', 'jobs/BUILD-BRIEF.md'),
                        ('gate ADR-0006\n', 'REQ-X1-02 here\n', b'caf\xe9 gate\n', 'gate\n')))
        self.search(held, ['match: 1/3 blank/Knowledge/ADRs/0006-x.md', 'match: 2/3 ' + NOTES + 'both.md'] + [
            'match: 1/3 %s' % p for p in (NOTES + 'id.md', NOTES + 'odd.md', 'jobs/BUILD-BRIEF.md')
        ] + ASKS, GOOD.replace('gate fold', 'gate REQ-X1-02 ADR-0006'))
