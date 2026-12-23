"""pipeline/checks/research.py: the research gate (G1 front matter, G2 evidence resolves at the note's base, G4 every
question answered, G6 a cited note is pinned and final) on real git repositories and a real folder for the store.

Each spec builds a temporary repository (its profile names the store folder and `evidence.research`), commits two
source files, writes notes into the store and runs the check as a program: exit 0 passes, 1 a rule broken, 2 the check
cannot start or the store folder is a link out of the tree. Run as
`python3 -B -m unittest discover -s pipeline -p 'test_check_research.py'`.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'research.py')
sys.path.insert(0, HERE)
import evidence_tree  # noqa: E402
import profile  # noqa: E402

SPEC = importlib.util.spec_from_file_location('research_check', SCRIPT)
research = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(research)
with open(os.path.join(HERE, 'testdata', 'blank-profile.toml'), encoding='utf-8') as _handle:
    BLANK = _handle.read()
REL = 'Knowledge/Research'
SOURCE = ''.join('line %d\n' % n for n in range(1, 11))  # alpha.txt: ten lines


def note(base, status='final', front=None, findings=None, questions=None, extra='', ran='ran it', inferred='guessed'):
    """A research note; `front` replaces fields of the front matter (None drops one), the sections replace the defaults."""
    fields = {'id': 'RES-1', 'question': 'What is slow?', 'decision': 'whether to queue', 'base': base,
              'author': 'a researcher', 'created': '2026-12-15', 'status': status}
    fields.update(front or {})
    head = ''.join('%s: %s\n' % (key, value) for key, value in fields.items() if value is not None)
    if findings is None:
        findings = '### F1 it is slow\nThe loop is long.\nEvidence: `alpha.txt:3-4`\n'
    if questions is None:
        questions = '| id | question | answer |\n|---|---|---|\n| Q1 | what is slow? | the loop (F1) |\n'
    return '---\n%s---\n# RES-1\n\n## Findings\n\n%s\n## Questions\n\n%s\n## Ran\n\n%s\n\n## Inferred\n\n%s\n%s' % (
        head, findings, questions, ran, inferred, extra)


class ResearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='research.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        self.store = os.path.join(self.tmp, 'store')
        self.folder = os.path.join(self.store, 'blank', REL)
        os.makedirs(self.root)
        self.git('init', '-q')
        for key, value in (('user.name', 'Synthetic Fixture'), ('user.email', 'fixture@example.invalid'),
                           ('commit.gpgsign', 'false')):
            self.git('config', key, value)
        self.write('factory.toml', self.profile())
        self.write('alpha.txt', SOURCE)
        self.base = self.commit('base')

    def profile(self, research=REL):
        out = BLANK.replace('root = "~/factory/evidence"', 'root = %s' % json.dumps(self.store), 1)
        return out.replace('research = ""', 'research = %s' % json.dumps(research), 1)

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def write(self, path, data):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w', encoding='utf-8') as handle:
            handle.write(data)

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def put(self, name, text):
        os.makedirs(self.folder, exist_ok=True)
        with open(os.path.join(self.folder, name), 'w', encoding='utf-8') as handle:
            handle.write(text)
        return os.path.join(self.folder, name)

    def run_check(self, *args):
        return subprocess.run([sys.executable, '-I', '-B', SCRIPT, *args], capture_output=True, text=True, cwd='/tmp',
                              env={'PATH': os.environ['PATH'], 'HOME': self.tmp, 'LC_ALL': 'C.UTF-8'})

    def gate(self, base=None):
        return self.run_check('--base', base or self.base, '--worktree', self.root)

    def fails(self, text, *words, name='n.md'):
        self.put(name, text)
        done = self.gate()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for word in words:
            self.assertIn(word, done.stderr)
        return done


class Store(ResearchTest):
    def test_no_research_folder_passes_and_says_so(self):
        done = self.gate()
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)
        self.assertIn('no research folder', done.stdout)

    def test_a_profile_with_no_research_key_passes(self):
        self.write('factory.toml', self.profile(''))
        done = self.gate(self.commit('profile'))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_good_final_note_passes(self):
        self.put('n.md', note(self.base))
        done = self.gate()
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)
        self.assertEqual(json.loads(done.stdout.splitlines()[0]), {'notes': 1})

    def test_the_folder_is_read_from_the_profile_at_the_base_not_the_candidate(self):
        self.put('n.md', note(self.base, front={'question': None}))
        self.write('factory.toml', self.profile('Elsewhere'))
        self.commit('move the folder')
        done = self.run_check('--base', self.base, '--worktree', self.root)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('n.md', done.stderr)

    def test_a_research_folder_that_links_out_of_the_tree_is_exit_two(self):
        outside = os.path.join(self.tmp, 'outside')
        os.makedirs(outside)
        os.makedirs(os.path.dirname(self.folder))
        os.symlink(outside, self.folder)
        self.assertEqual(self.gate().returncode, 2)

    def test_a_note_that_is_a_link_fails(self):
        os.makedirs(self.folder)
        os.symlink('/etc/passwd', os.path.join(self.folder, 'n.md'))
        self.assertEqual(self.gate().returncode, 1)

    def test_a_note_that_links_to_a_valid_note_inside_the_store_fails(self):
        os.makedirs(os.path.join(self.store, 'blank', 'Elsewhere'))
        real = os.path.join(self.store, 'blank', 'Elsewhere', 'real.md')
        with open(real, 'w', encoding='utf-8') as handle:
            handle.write(note(self.base))
        os.makedirs(self.folder)
        os.symlink(real, os.path.join(self.folder, 'n.md'))
        done = self.gate()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('n.md: not a regular file', done.stderr)

    def test_readme_and_templates_are_not_notes(self):
        self.put('README.md', 'no front matter\n')
        self.put('research-template.md', 'no front matter\n')
        self.assertEqual(self.gate().returncode, 0)

    def test_a_short_base_is_exit_one(self):
        self.assertEqual(self.gate('abc').returncode, 1)

    def test_file_mode_checks_one_note(self):
        path = self.put('n.md', note(self.base))
        self.assertEqual(self.run_check('--file', path, '--worktree', self.root).returncode, 0)
        bad = self.put('b.md', note(self.base, front={'status': 'weird'}))
        self.assertEqual(self.run_check('--file', bad, '--worktree', self.root).returncode, 1)


class G1(ResearchTest):
    def test_each_missing_field_fails_naming_it(self):
        for key in ('id', 'question', 'decision', 'base', 'author', 'created', 'status'):
            with self.subTest(key=key):
                self.fails(note(self.base, front={key: None}), key)

    def test_an_empty_or_placeholder_field_fails(self):
        self.fails(note(self.base, front={'question': ''}), 'question')
        self.fails(note(self.base, front={'decision': 'TBD'}), 'decision')

    def test_a_base_that_is_not_forty_hex_fails(self):
        self.fails(note(self.base, front={'base': self.base[:12]}), 'base')

    def test_a_base_that_is_not_a_commit_here_fails(self):
        self.fails(note(self.base, front={'base': '0' * 40}), 'base')

    def test_a_status_other_than_draft_or_final_fails(self):
        self.fails(note(self.base, front={'status': 'review'}), 'status')

    def test_a_bad_date_fails(self):
        self.fails(note(self.base, front={'created': '15/12/2026'}), 'created')

    def test_no_front_matter_fails(self):
        self.fails('# just prose\n', 'front matter')

    def test_a_final_note_needs_ran_and_inferred_sections(self):
        self.fails(note(self.base).replace('## Inferred', '## Other'), 'Inferred')
        self.fails(note(self.base).replace('## Ran', '## Other'), 'Ran')

    def test_a_draft_needs_only_its_front_matter(self):
        self.put('n.md', '---\n%s---\nnotes so far, TBD\n' % ''.join(
            '%s: %s\n' % kv for kv in (('id', 'R'), ('question', 'q'), ('decision', 'd'), ('base', self.base),
                                       ('author', 'a'), ('created', '2026-12-15'), ('status', 'draft'))))
        self.assertEqual(self.gate().returncode, 0)


class G2(ResearchTest):
    def test_a_line_past_the_end_of_the_file_fails(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `alpha.txt:11`\n'), 'alpha.txt:11')

    def test_a_range_past_the_end_fails(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `alpha.txt:9-11`\n'), 'alpha.txt:9-11')

    def test_a_file_that_does_not_exist_at_the_base_fails(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `missing.txt:1`\n'), 'missing.txt:1')

    def test_line_zero_and_a_backwards_range_fail(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `alpha.txt:0`\n'), 'alpha.txt:0')
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `alpha.txt:5-3`\n'), 'alpha.txt:5-3')

    def test_the_ref_resolves_at_the_base_not_at_a_later_commit(self):
        self.write('later.txt', 'one\n')
        self.commit('later')
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `later.txt:1`\n'), 'later.txt:1')

    def test_a_path_that_leaves_the_tree_fails(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `../etc/passwd:1`\n'), '../etc/passwd:1')

    def test_a_ref_to_a_symlink_or_a_submodule_at_the_base_fails(self):
        os.symlink('alpha.txt', os.path.join(self.root, 'link.txt'))
        self.git('add', 'link.txt')
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,sub' % self.base)  # `add -A` would drop it
        self.git('commit', '-q', '-m', 'a link and a submodule')
        base = self.git('rev-parse', 'HEAD')
        for ref in ('link.txt:1', 'sub:1'):
            with self.subTest(ref=ref):
                self.put('n.md', note(base, findings='### F1\nx\nEvidence: `%s`\n' % ref))
                done = self.gate(base)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn('not a regular file', done.stderr)

    def test_a_path_that_is_not_plain_is_refused_before_git_is_asked(self):
        os.makedirs(os.path.join(self.root, 'd'))
        self.write('d/x.txt', 'x\n')
        base = self.commit('a folder')
        for path in ('./alpha.txt', 'd/../alpha.txt', 'd//x.txt', '/alpha.txt', 'd/./x.txt', 'd/x.txt/'):
            with self.subTest(path=path):
                self.assertIn('not plain', research.resolve(self.root, base, path, 1, 1) or '')
        self.assertIsNone(research.resolve(self.root, base, 'd/x.txt', 1, 1))

    def test_several_refs_on_one_line_are_each_resolved(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: `alpha.txt:1`, `alpha.txt:99`\n'), 'alpha.txt:99')
        self.put('ok.md', note(self.base, findings='### F1\nx\nEvidence: `alpha.txt:1`, `alpha.txt:10`\n'))
        self.assertEqual(self.gate().returncode, 1)  # n.md from the failing case is still there
        os.remove(os.path.join(self.folder, 'n.md'))
        self.assertEqual(self.gate().returncode, 0)

    def test_a_pr_or_issue_number_is_evidence(self):
        for line in ('PR #123', 'issue #4', '#77'):
            with self.subTest(line=line):
                self.put('n.md', note(self.base, findings='### F1\nx\nEvidence: %s\n' % line))
                self.assertEqual(self.gate().returncode, 0, line)

    def test_a_command_with_its_output_in_a_fence_is_evidence(self):
        block = '### F1\nx\nEvidence: command\n```\n$ wc -l alpha.txt\n10 alpha.txt\n```\n'
        self.put('n.md', note(self.base, findings=block))
        self.assertEqual(self.gate().returncode, 0)

    def test_a_command_with_no_output_fails(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: command\n```\n$ wc -l alpha.txt\n```\n'), 'command')
        self.fails(note(self.base, findings='### F1\nx\nEvidence: command\nbut no fence\n'), 'command')

    def test_a_finding_with_no_evidence_fails(self):
        self.fails(note(self.base, findings='### F1 bare claim\nIt is slow.\n'), 'F1')

    def test_evidence_of_no_allowed_kind_fails(self):
        self.fails(note(self.base, findings='### F1\nx\nEvidence: I read it somewhere\n'), 'F1')

    def test_no_findings_at_all_fails(self):
        self.fails(note(self.base, findings='nothing here\n'), 'Findings')

    def test_a_ref_inside_a_fence_in_a_finding_is_not_scanned_as_a_finding(self):
        block = '### F1\nx\nEvidence: command\n```\n$ echo Evidence: nothing\nEvidence: nothing\n```\n'
        self.put('n.md', note(self.base, findings=block))
        self.assertEqual(self.gate().returncode, 0)


class G4(ResearchTest):
    def table(self, *rows):
        return '| id | question | answer |\n|---|---|---|\n' + ''.join('| %s | q | %s |\n' % row for row in rows)

    def test_an_unanswered_question_with_a_reason_passes(self):
        self.put('n.md', note(self.base, questions=self.table(('Q1', 'yes'), ('Q2', 'unanswered: needs a second repo'))))
        self.assertEqual(self.gate().returncode, 0)

    def test_an_empty_answer_fails_naming_the_question(self):
        self.fails(note(self.base, questions=self.table(('Q1', 'yes'), ('Q2', ''))), 'Q2')

    def test_unanswered_with_no_reason_fails(self):
        self.fails(note(self.base, questions=self.table(('Q1', 'unanswered:'))), 'Q1')

    def test_a_placeholder_answer_fails(self):
        for word in ('TBD', 'todo', 'n/a', 'unknown', 'none'):
            with self.subTest(word=word):
                self.fails(note(self.base, questions=self.table(('Q1', word))), 'Q1')

    def test_tbd_or_todo_anywhere_in_a_final_note_fails(self):
        self.fails(note(self.base, inferred='TODO check this'), 'TODO')
        self.fails(note(self.base, extra='\nand TBD later\n'), 'TBD')

    def test_a_final_note_with_no_questions_table_fails(self):
        self.fails(note(self.base, questions='no table\n'), 'Questions')

    def test_two_rows_with_one_id_fail(self):
        self.fails(note(self.base, questions=self.table(('Q1', 'a'), ('Q1', 'b'))), 'Q1')


class FixRound(ResearchTest):
    def table(self, *rows):
        return '| id | question | answer |\n|---|---|---|\n' + ''.join('| %s | q | %s |\n' % row for row in rows)

    def test_an_unclosed_fence_fails(self):
        self.fails(note(self.base, extra='\n```\nnever closed\n'), 'fence')

    def test_an_unclosed_command_fence_cannot_hide_a_later_bare_finding(self):
        block = '### F1\nx\nEvidence: command\n```\n$ wc -l alpha.txt\n10 alpha.txt\n### F2 bare\nclaim\n'
        self.fails(note(self.base, findings=block), 'fence')

    def test_an_unclosed_fence_cannot_hide_a_later_todo(self):
        self.fails(note(self.base, inferred='ok\n```\nTODO later\n'), 'fence')

    def test_a_fence_closes_with_its_own_kind(self):
        self.fails(note(self.base, extra='\n```\ncode\n~~~\nTODO\n'), 'fence')
        self.put('n.md', note(self.base, extra='\n~~~\n```\n~~~\n\n```\n~~~\n```\n'))
        self.assertEqual(self.gate().returncode, 0)

    def test_a_command_block_does_not_close_on_the_other_kind(self):
        block = '### F1\nx\nEvidence: command\n```\n$ echo hi\n~~~\n```\n'
        self.put('n.md', note(self.base, findings=block))
        self.assertEqual(self.gate().returncode, 0)

    def test_crlf_notes_pass_and_name_no_missing_table(self):
        self.put('n.md', note(self.base).replace('\n', '\r\n'))
        done = self.gate()
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertEqual(research.note_problems(self.root, note(self.base).replace('\n', '\r\n')), [])

    def test_a_bom_before_the_front_matter_is_read(self):
        self.assertEqual(research.note_problems(self.root, '\ufeff' + note(self.base)), [])

    def test_a_repeated_front_matter_key_fails(self):
        text = note(self.base).replace('status: final\n', 'status: final\nstatus: draft\n', 1)
        self.fails(text, 'status', 'twice')

    def test_placeholder_words_are_found_in_any_case(self):
        self.fails(note(self.base, inferred='tbd check'), 'tbd')
        self.fails(note(self.base, inferred='Todo check'), 'Todo')

    def test_a_front_matter_value_holding_a_placeholder_word_fails(self):
        self.fails(note(self.base, front={'decision': 'TBD later'}), 'decision')
        self.fails(note(self.base, front={'question': 'TODO: write'}), 'question')

    def test_an_answer_of_only_punctuation_or_a_dotted_placeholder_fails(self):
        for word in ('?', '-', '.', 'tbd.', 'n/a.'):
            with self.subTest(word=word):
                self.fails(note(self.base, questions=self.table(('Q1', word))), 'Q1')

    def test_a_second_table_is_not_read_as_answers(self):
        two = self.table(('Q1', 'yes')) + '\n| id | question | answer |\n|---|---|---|\n| Q1 | again | b |\n'
        self.fails(note(self.base, questions=self.table(('Q1', '')) .replace('| Q1 | q |  |\n', '| Q1 | q |  |\n') +
                        '\n| id | question | answer |\n|---|---|---|\n| Q2 | q | yes |\n'), 'Q1')
        self.put('n.md', note(self.base, questions=two))
        self.assertEqual(self.gate().returncode, 0)

    def test_fenced_rows_are_not_answers(self):
        fenced = '```\n| id | question | answer |\n|---|---|---|\n| Q9 | q | yes |\n```\n'
        self.fails(note(self.base, questions=fenced), 'Questions')

    def test_the_todo_message_names_the_file_line(self):
        text = note(self.base, inferred='TODO check this')
        want = text.split('\n').index('TODO check this') + 1
        self.fails(text, 'line %d: placeholder TODO' % want)


class G6(ResearchTest):
    def cite(self, name='n.md', text=None, digest=True, suffix=''):
        path = self.put(name, text if text is not None else note(self.base))
        with open(path, 'rb') as handle:
            sha = hashlib.sha256(handle.read()).hexdigest()
        line = 'See %s/%s%s' % (REL, name, ' sha256:' + sha if digest else '') + suffix
        self.review(name, sha)
        return line

    def review(self, name, sha, verdict='ACCEPT', reviewer='another agent'):
        folder = os.path.join(self.store, 'blank', 'Metadata', 'attempts', name[:-len('.md')])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, 'research-review.md')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('%s\nreviewer: %s\nread sha256:%s\n' % (verdict, reviewer, sha))
        return path

    def problems(self, text):
        return research.cite_problems(text, REL, os.path.join(self.store, 'blank'), 'Metadata/attempts')

    def test_a_pinned_final_note_passes(self):
        self.assertEqual(self.problems(self.cite()), [])

    def test_a_cite_with_no_sha256_fails(self):
        self.assertEqual(len(self.problems(self.cite(digest=False))), 1)

    def test_a_cite_whose_digest_no_longer_matches_fails(self):
        line = self.cite()
        self.put('n.md', note(self.base, inferred='edited after the pin'))
        self.assertIn('sha256', self.problems(line)[0])

    def test_a_draft_note_fails(self):
        line = self.cite(text=note(self.base, status='draft'))
        self.assertIn('final', self.problems(line)[0])

    def test_a_missing_note_fails(self):
        line = 'See %s/gone.md sha256:%s' % (REL, '0' * 64)
        self.assertIn('gone.md', self.problems(line)[0])

    def test_a_cite_that_climbs_out_of_the_folder_fails(self):
        line = 'See %s/../../x.md sha256:%s' % (REL, '0' * 64)
        self.assertTrue(self.problems(line))

    def test_a_cite_of_a_link_to_a_final_note_in_the_folder_fails(self):
        line = self.cite()
        os.symlink('n.md', os.path.join(self.folder, 'l.md'))
        self.assertIn('not a regular file', self.problems(line.replace('/n.md', '/l.md'))[0])

    def test_text_with_no_research_cite_has_no_problems(self):
        self.assertEqual(self.problems('nothing to see\n'), [])

    def test_the_cli_checks_a_plan_file(self):
        plan = os.path.join(self.tmp, 'plan.md')
        with open(plan, 'w', encoding='utf-8') as handle:
            handle.write(self.cite(digest=False))
        done = self.run_check('--cites', plan, '--base', self.base, '--worktree', self.root)
        self.assertEqual(done.returncode, 1, done.stdout)
        with open(plan, 'w', encoding='utf-8') as handle:
            handle.write(self.cite())
        done = self.run_check('--cites', plan, '--base', self.base, '--worktree', self.root)
        self.assertEqual(done.returncode, 0, done.stderr)


class MeasuredNumbers(ResearchTest):
    def test_a_figure_with_no_source_fails_wherever_it_is_not_evidenced_or_inferred(self):
        for text in (note(self.base).replace('# RES-1\n', '# RES-1\n\nIt takes 40 seconds.\n'),
                     note(self.base, ran='it took 40s'),
                     note(self.base, extra='\n## Summary\n\n- 40% is waiting\n'),
                     note(self.base, questions='| id | question | answer |\n|---|---|---|\n| Q1 | how long? | 40 seconds |\n'),
                     note(self.base, questions='| id | question | answer |\n|---|---|---|\n| Q1 | how long? | 40 s (F9) |\n')):
            self.fails(text, 'how it was measured')

    def test_a_figure_that_names_its_source_passes(self):
        self.put('n.md', note(self.base, ran='`wc -l alpha.txt` printed\n10 lines', inferred='maybe 40 seconds',
                              questions='| id | question | answer |\n|---|---|---|\n| Q1 | how long? | 40 s (F1) |\n'))
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_ids_dates_references_and_fences_are_not_figures(self):
        self.put('n.md', note(self.base, ran='Read RES-2026-12-15-x on 2026-12-15, Q1, G2 and PLAN-SF-020.\n\n~~~\n40\n~~~'))
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_only_an_f_number_heading_under_findings_is_an_id(self):
        evidence = '\nEvidence: `alpha.txt:3-4`\n'
        for text in (note(self.base, findings='### The queue is slow' + evidence, extra='\n## Summary\n\nThe wait took 40 s.\n'),
                     note(self.base, extra='\n## Summary\n\n### F9 elsewhere\n\nF9 took 40 s.\n')):
            self.fails(text, 'how it was measured')
        self.put('n.md', note(self.base, findings='### F1: it is slow' + evidence, extra='\n## Summary\n\nF1 took 40 s.\n'))
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_findings_are_exempt_and_an_issue_number_is_a_source(self):
        self.put('n.md', note(self.base, findings='### F1 slow\nIt took 40 s.\n\nEvidence: `alpha.txt:3-4`\n',
                              ran='see #12: 40 s'))
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_figure_that_starts_with_a_point_counts(self):
        self.fails(note(self.base, ran='it took .5 seconds'), 'how it was measured')

    def test_only_hashes_then_a_space_make_a_heading(self):
        self.fails(note(self.base, ran='#hashtag runs took 40 seconds'), 'how it was measured')
        self.put('n.md', note(self.base, ran='It took 40 s, as said in\n#226, on the same day.'))
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_an_empty_note_and_empty_ran_or_inferred_fail(self):
        self.fails('', 'no front matter')
        self.fails(note(self.base, ran=''), '## Ran is empty')
        self.fails(note(self.base, inferred=''), '## Inferred is empty')


class IndependentReview(ResearchTest):
    cite, review, problems = G6.cite, G6.review, G6.problems

    def test_a_cited_note_needs_a_review(self):
        line = self.cite()
        os.remove(self.review('n.md', '0' * 64))
        self.assertIn('research-review.md', self.problems(line)[0])

    def test_a_review_that_does_not_accept_these_bytes_from_another_agent_fails(self):
        line = self.cite()
        sha = line.rsplit(':', 1)[1]
        for args, word in (((sha, 'REQUEST_CHANGES'), 'ACCEPT'), ((('0' * 64),), 'sha256'),
                           ((sha, 'ACCEPT', 'a researcher'), 'author'), ((sha, 'ACCEPT', ''), 'reviewer')):
            self.review('n.md', *args)
            self.assertIn(word, self.problems(line)[0], args)

    def test_a_linked_review_fails(self):
        line = self.cite()
        path = self.review('n.md', line.rsplit(':', 1)[1])
        os.rename(path, path + '.real')
        os.symlink(path + '.real', path)
        self.assertIn('research-review.md', self.problems(line)[0])


class NoteLocation(ResearchTest):
    def test_a_note_in_the_repository_fails_committed_or_not(self):
        self.write('docs/RES-2026-12-15-x.md', 'anything\n')
        self.write('docs/shape.md', note(self.base))
        for committed in (False, True):
            if committed:
                self.commit('notes')
            done = self.gate()
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn('docs/RES-2026-12-15-x.md', done.stderr)
            self.assertIn('docs/shape.md', done.stderr)

    def test_templates_and_other_pages_pass(self):
        self.write('templates/research-template.md', note(self.base))
        self.write('docs/page.md', '---\nid: ADR-1\nstatus: accepted\n---\ntext\n')
        done = self.gate()
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_store_inside_the_worktree_is_not_the_repository(self):
        self.store = os.path.join(self.root, 'store')
        self.write('factory.toml', self.profile())
        base = self.commit('store inside')
        self.write('store/blank/%s/RES-1.md' % REL, note(base))
        done = self.gate(base)
        self.assertEqual(done.returncode, 0, done.stderr)


class Template(unittest.TestCase):
    def test_the_research_template_is_in_the_map_and_shipped(self):
        self.assertEqual(evidence_tree.TEMPLATES.get('research-template.md'), 'research')
        path = os.path.join(evidence_tree.TEMPLATE_DIR, 'research-template.md')
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        fields = re.findall(r'(?m)^(\w+):', text.split('---')[1])
        self.assertEqual(fields, ['id', 'question', 'decision', 'base', 'author', 'created', 'status'])
        for heading in ('## Findings', '## Questions', '## Ran', '## Inferred'):
            self.assertIn(heading, text)
        self.assertIn('Evidence:', text)

    def test_the_readme_lists_the_gate(self):
        with open(os.path.join(evidence_tree.TEMPLATE_DIR, 'README.md'), encoding='utf-8') as handle:
            self.assertIn('checks/research.py', handle.read())


if __name__ == '__main__':
    unittest.main()
