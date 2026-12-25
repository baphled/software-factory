"""pipeline/checks/evidence_docs.py: the pages of a project's evidence store against the documentation rules.

Every case builds a store in a temporary folder, the profile text included, and runs the check as a program: exit 0 clean,
1 faults (one `path:line: fault` line each), 2 unavailable (an unreadable profile or no evidence root). Nothing outside the
temporary folder is read but the repository's `factory.toml` (StructureTest, case 14). Run as
`PYTHONPATH=pipeline python3 -B -m unittest pipeline.test_evidence_docs`.
"""
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'evidence_docs.py')
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'checks'))
import profile  # noqa: E402
import research  # noqa: E402

with open(os.path.join(HERE, 'testdata', 'blank-profile.toml'), encoding='utf-8') as _handle:
    BLANK = _handle.read()
PLAN_FRONT = ('schema: software-factory-plan-v2\nid: PLAN-X-001\nrevision: r1\nstatus: draft\ncreated: 2026-12-01\n'
              'author: a person\nscope: the scope\nbase: abc\nsupersedes: none\nadrs: none\n')
LONG = 'word ' * 30  # 150 columns, with spaces


def plan(**changes):
    fields = dict(line.split(': ', 1) for line in PLAN_FRONT.splitlines())
    fields.update(changes)
    return '---\n' + ''.join('%s: %s\n' % item for item in fields.items()) + '---\n\n# PLAN-X-001 \u2014 a plan\n'


def page(status='draft', created='2026-12-01', body='A line.\n'):
    return '---\nstatus: %s\ncreated: %s\n---\n\n%s' % (status, created, body)


NO_FRONT = 'no front matter: start with a --- block holding status and created'
LISTS = ('### Job folder files\n\n- `decide.md`\n- `pr-body.md`\n- `bug.md`\n- `plan-*`\n',
         '### Script-written pages\n\n- `Knowledge/Decisions/register.md`\n- `Knowledge/Notes/register.md`\n')


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = os.path.realpath(self.temp.name)
        self.tree = os.path.join(self.tmp, 'evidence', 't')
        self.jobs = os.path.join(self.tmp, 'jobs')
        self.plans = os.path.join(self.tree, 'Knowledge', 'Plans')
        os.makedirs(self.plans)

    def toml(self, on=True, notes='', reports='', research_folder='Knowledge/Research', root=None, jobs=''):
        text = BLANK
        for key, value in (('root', root or os.path.join(self.tmp, 'evidence')), ('tree', 't'), ('notes', notes),
                           ('reports', reports), ('research', research_folder)):
            text = re.sub(r'(?m)^%s = .*$' % key, lambda _m: '%s = "%s"' % (key, value), text, count=1)
        text = text.replace('plans = ', 'jobs = "%s"\nplans = ' % jobs, 1)
        text = text.replace('columns = 120', 'columns = 120\nevidence_check = %s' % ('true' if on else 'false'))
        path = os.path.join(self.tmp, 'factory.toml')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return path

    def put(self, folder, name, text, mode='w'):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)  # a name may hold its folders
        with open(path, mode, **({} if 'b' in mode else {'encoding': 'utf-8'})) as handle:
            handle.write(text)
        return path

    def run_check(self, *args, **keys):
        path = self.toml(**keys)
        done = subprocess.run([sys.executable, '-I', '-B', SCRIPT, '--file', path, *args], capture_output=True,
                              text=True, check=False)
        return done.returncode, done.stdout.splitlines(), done.stderr.splitlines()

    def faults(self, *args, **keys):
        code, out, _ = self.run_check('--jobs', self.jobs, *args, **keys)
        return code, out

    def snapshot(self):
        found = {}
        for folder, _dirs, names in os.walk(self.tmp):
            for name in names:
                with open(os.path.join(folder, name), 'rb') as handle:
                    found[os.path.join(folder, name)] = hashlib.sha256(handle.read()).hexdigest()
        return found


class KindsTest(Case):
    def test_a_clean_store_exits_0_and_prints_no_fault(self):
        self.put(self.plans, 'PLAN-X-001-r1-a.md', plan())
        self.put(os.path.join(self.tree, 'Knowledge', 'Notes'), 'a-note.md', page('final'))
        self.put(os.path.join(self.tree, 'Knowledge', 'Reports'), 'a-report.md', page())
        self.put(os.path.join(self.jobs, '2026-12-20-x'), 'decide.md', 'Chosen on 2026-12-20.\n')
        self.assertEqual(self.faults(notes='Knowledge/Notes', reports='Knowledge/Reports'), (0, []))

    def test_the_jobs_key_stands_in_for_the_option_and_the_option_wins(self):
        self.put(os.path.join(self.tmp, 'evidence', 'J', 'a-job'), 'decide.md', LONG + '\n')
        self.put(os.path.join(self.jobs, 'b-job'), 'decide.md', 'Short.\n')
        code, out, _ = self.run_check(jobs='J')
        self.assertEqual((code, len(out)), (1, 1), out)
        self.assertIn('a-job/decide.md:1: line is', out[0])
        self.assertEqual(self.run_check(jobs='')[:2], (0, ['evidence_docs: no --jobs folder named: job files were not read']))
        self.assertEqual(self.run_check('--jobs', self.jobs, jobs='J')[:2], (0, []))

    def test_a_jobs_key_that_resolves_outside_the_root_is_unavailable(self):
        outside = os.path.join(self.tmp, 'elsewhere')
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.tmp, 'evidence', 'J'))
        code, out, err = self.run_check(jobs='J')
        self.assertEqual((code, out), (2, []))
        self.assertIn('evidence.jobs leaves the evidence root', err[0])

    def test_the_key_off_prints_one_line_and_reads_nothing(self):
        self.put(self.plans, 'PLAN-X-001-r1-a.md', plan(scope='a: b'))
        code, out, _ = self.run_check('--jobs', self.jobs, on=False)
        self.assertEqual((code, len(out)), (0, 1))

    def test_a_job_file_needs_no_front_matter_but_keeps_the_width(self):
        folder = os.path.join(self.jobs, '2026-12-20-x')
        self.put(folder, 'decide.md', 'No front matter.\n')
        path = self.put(folder, 'change.md', 'Short.\n' + LONG + '\n')
        code, out = self.faults()
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(path + ':2: '), out)

    def test_without_jobs_one_line_says_they_are_not_read(self):
        self.put(os.path.join(self.jobs, '2026-12-20-x'), 'decide.md', LONG + '\n')
        code, out, _ = self.run_check()
        self.assertEqual(code, 0)
        self.assertEqual(len(out), 1)
        self.assertIn('--jobs', out[0])

    def test_a_job_file_with_a_bad_date_or_name_is_one_line_each(self):
        folder = os.path.join(self.jobs, '2026-12-20-x')
        bad_date = self.put(folder, 'decide.md', 'ok\nDue 2026-13-40.\n')
        bad_name = self.put(folder, 'Bad_Name.md', 'fine\n')
        code, out = self.faults()
        self.assertEqual(code, 1)
        self.assertEqual(sorted(line.split(': ')[0] for line in out), sorted([bad_date + ':2', bad_name + ':1']))

    def test_a_note_with_status_open_is_one_line(self):
        path = self.put(os.path.join(self.tree, 'Notes'), 'a-note.md', page('open'))
        code, out = self.faults(notes='Notes')
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(path + ':2: '), out)

    def test_a_note_without_its_keys_or_front_matter_is_a_fault(self):
        folder = os.path.join(self.tree, 'Notes')
        self.put(folder, 'a.md', 'no front matter\n')
        self.put(folder, 'b.md', '---\nstatus: draft\n---\n')
        code, out = self.faults(notes='Notes')
        self.assertEqual((code, len(out)), (1, 2))

    def test_a_report_follows_the_note_rule(self):
        self.put(os.path.join(self.tree, 'Reports'), 'a-report.md', page('open'))
        self.assertEqual(self.faults(reports='Reports')[0], 1)

    def test_a_plan_with_an_unquoted_colon_in_scope_is_one_line_and_other_faults_none(self):
        path = self.put(self.plans, 'PLAN-X-001-r1-a.md', plan(scope='to do: this'))
        self.put(self.plans, 'PLAN-X-002-r1-b.md', plan(revision='r0', status='odd'))
        code, out = self.faults()
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith(path + ':8: '), out)

    def test_a_research_note_gets_the_lines_the_research_check_gives(self):
        text = '---\nid: RES-1\nstatus: draft\n---\nbody\n'
        path = self.put(os.path.join(self.tree, 'Knowledge', 'Research'), 'a-note.md', text)
        want = research.note_problems(self.tmp, text)
        self.assertTrue(want)
        code, out = self.faults()
        self.assertEqual(code, 1)
        self.assertEqual(sorted(line.split(': ', 1)[1] for line in out), sorted(want))
        self.assertTrue(all(line.startswith(path + ':') for line in out))

    def test_skipped_pages_give_no_line(self):
        bad = 'no front matter\n' + LONG + '\n'
        self.put(self.plans, 'PLAN-INDEX.md', bad)
        self.put(self.plans, 'PLAN-TEMPLATE.md', bad)
        self.put(self.plans, 'PLAN-X-001-r1-a.json', bad)
        notes = os.path.join(self.tree, 'Notes')
        self.put(notes, 'NOTE-TEMPLATE.md', bad)
        self.put(notes, 'a.json', bad)
        self.put(notes, 'a.txt', bad)
        self.put(os.path.join(self.jobs, '2026-12-20-x'), 'a.json', bad)
        self.assertEqual(self.faults(notes='Notes'), (0, []))

    def test_the_delivery_work_folder_is_skipped_whole(self):
        work = os.path.join(self.tree, 'Metadata', 'attempts', 'slug', 'work')
        self.put(work, 'Upper_Name.md', 'no front matter\n' + LONG + '\n')
        self.assertEqual(self.faults(notes='Metadata/attempts/slug/work'), (0, []))

    def test_notes_and_reports_are_read_only_from_the_folders_their_keys_name(self):
        self.put(os.path.join(self.tree, 'Knowledge', 'Notes'), 'a-note.md', page('open'))
        self.put(os.path.join(self.tree, 'Knowledge', 'Reports'), 'a-report.md', page('open'))
        self.assertEqual(self.faults(), (0, []))
        path = self.put(os.path.join(self.tree, 'Other'), 'a-note.md', page('open'))
        code, out = self.faults(notes='Other')
        self.assertEqual((code, len(out)), (1, 1))
        self.assertTrue(out[0].startswith(path + ':'), out)


class NegativeTest(Case):
    def test_no_evidence_root_exits_2_with_one_line(self):
        code, out, err = self.run_check(root=os.path.join(self.tmp, 'absent'))
        self.assertEqual((code, out, len(err)), (2, [], 1))

    def test_an_unreadable_profile_exits_2(self):
        path = self.put(self.tmp, 'bad.toml', '[evidence\n')
        done = subprocess.run([sys.executable, '-I', '-B', SCRIPT, '--file', path], capture_output=True, text=True,
                              check=False)
        self.assertEqual((done.returncode, len(done.stderr.splitlines())), (2, 1))

    def test_an_undecodable_page_is_a_fault_and_later_pages_are_still_read(self):
        folder = os.path.join(self.tree, 'Notes')
        first = self.put(folder, 'a.md', b'---\n\xff\xfe\n---\n', mode='wb')
        second = self.put(folder, 'b.md', page('open'))
        code, out = self.faults(notes='Notes')
        self.assertEqual(code, 1)
        self.assertEqual([line.split(':')[0] for line in out], [first, second])

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root reads every folder')
    def test_an_unreadable_folder_is_a_fault_and_later_folders_are_still_read(self):
        shut = os.path.join(self.tree, 'Notes')
        os.makedirs(shut)
        self.put(os.path.join(self.tree, 'Reports'), 'a.md', page('open'))
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, stat.S_IRWXU)
        code, out = self.faults(notes='Notes', reports='Reports')
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[0].startswith(shut + ':'), out)

    def test_a_link_out_of_the_store_is_a_fault_and_is_not_followed(self):
        outside = self.put(self.tmp, 'outside.md', LONG + '\n')
        folder = os.path.join(self.tree, 'Notes')
        self.put(folder, 'a.md', page(body='See [it](../../../outside.md).\n'))
        os.symlink(outside, os.path.join(folder, 'b.md'))
        code, out = self.faults(notes='Notes')
        self.assertEqual((code, len(out)), (1, 1))
        self.assertIn('outside', out[0])
        self.assertTrue(out[0].startswith(os.path.join(folder, 'a.md') + ':6: '), out)

    def test_a_relative_link_that_resolves_is_clean_and_one_that_does_not_is_a_fault(self):
        folder = os.path.join(self.tree, 'Notes')
        self.put(folder, 'b.md', page())
        self.put(folder, 'a.md', page(body='[ok](b.md#top) [web](https://x.example/a) [gone](c.md)\n'))
        code, out = self.faults(notes='Notes')
        self.assertEqual((code, len(out)), (1, 1))
        self.assertIn('c.md', out[0])

    def test_a_plan_the_validator_holds_as_written_is_skipped_on_every_path(self):
        text = plan(scope='to do: this')
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
        self.put(self.plans, 'validate_plan.py', 'PLAN = None\nAS_WRITTEN = (%r,)\n' % digest)
        self.put(self.plans, 'PLAN-X-001-r1-a.md', text)
        self.assertEqual(self.faults(), (0, []))
        self.assertEqual(self.run_check()[:1], (0,))

    def test_the_store_is_the_same_after_the_run(self):
        self.put(self.plans, 'PLAN-X-001-r1-a.md', plan(scope='to do: this'))
        self.put(os.path.join(self.tree, 'Notes'), 'a.md', page('open'))
        self.put(os.path.join(self.jobs, '2026-12-20-x'), 'decide.md', LONG + '\n')
        self.toml(notes='Notes')
        before = self.snapshot()
        self.assertEqual(self.faults(notes='Notes')[0], 1)
        self.assertEqual(self.snapshot(), before)


class StructureTest(Case):
    def store(self, lists=LISTS):
        """A clean store for a structure run: the rules page with both lists, a record with its heading on the records
        page, a job folder of listed names (`pr-body.md`, `bug.md` too) and a root page that names the tree."""
        self.put(self.tree, 'documentation-rules.md', ''.join(lists))
        self.put(self.tree, 'Metadata/attempts/a-slug/admission.json', '{}\n')
        self.put(self.tree, 'RECORDS.md', '# Records\n\n## admission.json\n')
        self.job = os.path.join(self.jobs, '2026-12-20-a')
        for name in ('decide.md', 'pr-body.md', 'bug.md'):
            self.put(self.job, name, 'Chosen on 2026-12-20.\n')
        self.put(os.path.join(self.tmp, 'evidence'), 'AGENTS.md', 'The tree is `t/`.\n')

    def seen(self, status, *lines, args=('--structure',), **keys):
        """The run exits `status` and prints the line of each (path, fault), or (path, number, fault), in that order."""
        want = [line if len(line) == 3 else (line[0], 1, line[1]) for line in lines]
        code, out, err = self.run_check('--jobs', self.jobs, *args, **keys)
        self.assertEqual((code, out), (status, ['%s:%d: %s' % line for line in want]), err)

    def test_an_unlisted_job_file_is_one_line(self):
        self.store()
        self.seen(0)  # a clean store: `pr-body.md` and `bug.md` are listed, so neither is a line
        stray = self.put(self.job, 'a-plan.md', 'Short.\n')  # a glob takes a whole name
        old = self.put(self.job, 'old-bug.md', 'Short.\n')  # the whole name only: `bug.md` is listed, this is not it
        unlisted = 'job file is not in the job folder list'
        self.seen(1, (stray, unlisted), (old, unlisted))

    def test_a_job_folder_without_decide_md_is_one_line(self):
        self.store()
        job = os.path.join(self.jobs, '2026-12-21-b')
        self.put(job, 'plan-a.md', 'Short.\n')  # a listed name does not stand in for decide.md
        self.seen(1, (job, 'job folder holds no decide.md'))

    def test_an_empty_job_folder_still_holds_no_decide_md(self):
        self.store()
        empty = os.path.join(self.jobs, '2026-12-21-b')
        os.makedirs(empty)  # listed to nothing, not a failed listing: the folder is still judged
        self.seen(1, (empty, 'job folder holds no decide.md'))

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root reads every folder')
    def test_an_unreadable_job_folder_gives_its_cannot_read_line_alone(self):
        self.store()
        shut = os.path.join(self.jobs, '2026-12-21-shut')
        self.put(shut, 'decide.md', 'Short.\n')
        os.chmod(shut, 0)  # a failed listing is not an empty one: decide.md is not reported missing
        self.addCleanup(os.chmod, shut, stat.S_IRWXU)
        self.seen(1, (shut, 'cannot read the folder: Permission denied'))

    def test_a_folder_or_link_in_a_job_folder_is_one_line(self):
        self.store()
        folder = os.path.dirname(self.put(self.job, 'notes/plan-a.md', LONG + '\n'))  # a folder: its page is not read
        link = os.path.join(self.job, 'link')
        os.symlink(self.tmp, link)  # a link to a folder is never followed
        self.seen(1, (link, 'job folder holds a link'), (folder, 'job folder holds a folder'))

    def test_a_finished_job_folder_is_skipped(self):
        self.store()
        done = os.path.join(self.jobs, '2026-12-19-done')  # finished: its folder and unlisted names are not judged
        for name, text in (('landed.md', ''), ('nested/x.md', ''), ('stray.md', LONG + '\n')):
            self.put(done, name, text)
        self.seen(1, (os.path.join(done, 'stray.md'), 'line is 150 columns, over 120'))  # its pages keep the rule

    def test_only_context_md_sits_at_the_jobs_top(self):
        self.store()
        context = self.put(self.jobs, 'CONTEXT.md', '# Jobs\n')
        brief = self.put(self.jobs, 'BUILD-BRIEF.md', '# Brief\n')
        old = os.path.join(self.jobs, 'old-job')
        os.symlink(os.path.join(self.jobs, '2026-12-20-a'), old)  # a link is never a job folder
        fault = "the jobs folder's top holds only CONTEXT.md and job folders"
        self.seen(1, (brief, fault), (old, fault))  # a plain CONTEXT.md is the jobs top's own page
        os.remove(context)
        os.symlink(brief, context)  # a linked one is not: sorted order puts it between the brief and old-job
        self.seen(1, (brief, fault), (context, fault), (old, fault))

    def test_missing_lists_give_one_line_each(self):
        self.store(LISTS[:1])  # both lists are read every time: a missing one is a line though no rule needs it
        rules = os.path.join(self.tree, 'documentation-rules.md')
        self.seen(1, (rules, 'the rules page has no ### Script-written pages list'))
        self.put(self.tree, 'documentation-rules.md', b'\xff', mode='wb')  # a page it cannot decode: one line
        self.seen(1, (rules, 'cannot decode the page: it is not UTF-8'))
        self.put(self.job, 'stray.md', '')  # with no job folder list only the name test stops
        folder = os.path.dirname(self.put(self.job, 'nested/x.md', ''))
        self.store(LISTS[1:])
        self.seen(1, (rules, 'the rules page has no ### Job folder files list'), (folder, 'job folder holds a folder'))

    def test_a_plans_folder_whose_parent_leaves_the_tree_is_one_line(self):
        self.store()
        outside = os.path.join(self.tmp, 'outside')
        self.put(os.path.join(outside, 'Epics'), 'a-epic.md', '# An epic\n')
        os.makedirs(os.path.join(outside, 'Plans'))
        os.rmdir(self.plans)
        os.symlink(os.path.join(outside, 'Plans'), self.plans)  # the plans folder by a link: its parent is outside
        self.seen(1, (self.plans, "the plans folder's parent leaves the tree (a link out of it)"))

    def test_a_knowledge_page_needs_status_and_created(self):
        self.store()
        folder = os.path.join(self.tree, 'Knowledge', 'Epics')
        bare = self.put(folder, 'a-epic.md', '# An epic\n')
        unclosed = self.put(folder, 'b-epic.md', '---\nstatus: proposed\n\n# Never closed\n')
        keyless = self.put(folder, 'c-epic.md', '---\nstatus: proposed\n---\n')
        soon = self.put(folder, 'd-epic.md', '---\nstatus: proposed\ncreated: soon\n---\n')
        self.put(folder, 'e-epic.md', '---\nstatus: proposed\ncreated: 2026-12-01\nextra: yes\n---\n')  # any word
        self.seen(1, (bare, NO_FRONT), (unclosed, NO_FRONT), (keyless, 'front matter: created is missing or empty'),
                  (soon, 3, "front matter: created 'soon' is not a YYYY-MM-DD date"))

    def test_context_and_index_are_skipped_with_the_option(self):
        self.store()
        for name in ('Notes', 'Reports', 'Epics'):
            self.put(self.tree, 'Knowledge/%s/CONTEXT.md' % name, 'no front matter\n')
        self.put(self.tree, 'Knowledge/Reports/INDEX.md', 'no front matter\n')
        self.put(self.tree, 'Knowledge/Notes/a-note.md', page('final'))
        self.seen(0, notes='Knowledge/Notes', reports='Knowledge/Reports')

    def test_a_record_needs_a_heading_and_wildcards_match(self):
        self.store()
        first = self.put(self.tree, 'Metadata/attempts/a-slug/seal.json', '{}\n')
        dry = self.put(self.tree, 'Metadata/attempts/b-slug/dry-run-put.json', '{}\n')
        self.put(self.tree, 'Metadata/attempts/b-slug/seal.json', '{}\n')
        self.put(self.tree, 'Metadata/attempts/b-slug/work/x.json', '{}\n')  # work/ holds no record
        self.put(self.tree, 'Metadata/attempts/c-slug/agent-review-1f0e200.json', '{}\n')
        page = '### seal.json\n\n## admission.json\n\n## agent-review-*.json\n'  # a level-3 heading names nothing
        self.put(self.tree, 'RECORDS.md', '# Records\n\n' + page)
        self.seen(1, (dry, 'no ## heading of the records page ends in dry-run-put.json (1 file)'),
                  (first, 'no ## heading of the records page ends in seal.json (2 files)'))

    def test_a_bad_records_page_is_one_line(self):
        self.store()
        top, records = os.path.join(self.tmp, 'evidence'), os.path.join(self.tree, 'RECORDS.md')
        epic = self.put(self.tree, 'Knowledge/Epics/a-epic.md', '# An epic\n')
        archive = os.path.dirname(self.put(top, 'z-archive/x.md', ''))  # a fault for the rule after records
        before, after = (epic, NO_FRONT), (archive, 'top folder is named by no root page')
        self.put(self.tree, 'RECORDS.md', b'\xff', mode='wb')  # undecodable: one line; the rule stops, the rest run
        self.seen(1, before, (records, 'cannot decode the page: it is not UTF-8'), after)
        os.remove(records)
        self.seen(1, before, (records, 'cannot read the page: No such file or directory'), after)

    def test_a_linked_rules_records_or_root_page_is_one_line_and_not_read(self):
        self.store()
        elsewhere = os.path.join(self.tmp, 'elsewhere')
        os.makedirs(elsewhere)
        rules, records = os.path.join(self.tree, 'documentation-rules.md'), os.path.join(self.tree, 'RECORDS.md')
        agents = os.path.join(self.tmp, 'evidence', 'AGENTS.md')
        for page, moved in ((rules, os.path.join(elsewhere, 'documentation-rules.md')),
                            (records, os.path.join(self.tree, 'Metadata', 'records-page.md')),  # inside the tree
                            (agents, os.path.join(elsewhere, 'AGENTS.md'))):
            os.rename(page, moved)
            os.symlink(moved, page)  # each is linked back, and read by no rule
        fault = 'the page is a link: a link is never followed'
        self.seen(1, (rules, fault), (records, fault), (agents, fault))

    def test_an_unnamed_top_folder_is_one_line(self):
        self.store()
        top = os.path.join(self.tmp, 'evidence')
        self.put(top, 'AGENTS.md', 'The tree is `t/`; `widgets` holds the dashboards.\n')
        self.put(top, 'CONTEXT.md', 'See [the schedules](./schedules/README.md).\n')
        for name in ('_history', 'archive', 'schedules', 'widgets', '.obsidian'):
            os.makedirs(os.path.join(top, name))
        fault = 'top folder is named by no root page'
        self.seen(1, (os.path.join(top, '_history'), fault), (os.path.join(top, 'archive'), fault))

    def test_an_empty_store_gives_one_line(self):
        top, rules = os.path.join(self.tmp, 'evidence'), self.put(self.tree, 'documentation-rules.md', ''.join(LISTS))
        no_page = "no root page at the store's top: AGENTS.md or CONTEXT.md"
        self.seen(1, (top, no_page))  # the empty store holds only the rules page, both lists on it
        os.remove(rules)  # a wholly empty tree: both lists and the root page, none skipped
        self.seen(1, (rules, 'the rules page has no ### Job folder files list'),
                  (rules, 'the rules page has no ### Script-written pages list'), (top, no_page))

    def test_a_script_written_page_is_not_judged(self):
        self.store()
        other = self.put(self.tree, 'Knowledge/Decisions/other.md', '# No keys\n')
        self.put(self.tree, 'Knowledge/Decisions/register.md', '# Appended by a script\n')
        self.put(self.tree, 'Knowledge/Notes/register.md', 'no front matter\n')  # listed: no note rule either
        self.seen(1, (other, NO_FRONT), notes='Knowledge/Notes')

    def test_the_factory_profile_sets_its_notes_folder(self):
        with open(os.path.join(os.path.dirname(HERE), 'factory.toml'), 'rb') as handle:  # the read outside the folder
            values = profile.validate(profile.parse(handle.read(), 'factory.toml', 'the file'), profile.SCHEMA)
        self.assertEqual(values['evidence']['notes'], 'Knowledge/Notes')

    def test_without_the_option_the_output_is_the_bases(self):
        self.store()
        notes = os.path.join(self.tree, 'Knowledge', 'Notes')
        context = self.put(notes, 'CONTEXT.md', 'no front matter\n')  # its lines stay: the skip is behind the option
        note = self.put(notes, 'a-note.md', page('open'))
        self.put(self.tree, 'Knowledge/Epics/a-epic.md', '# An epic\n')
        stray = self.put(self.job, 'stray.md', 'Short.\n' + LONG + '\n')
        self.put(os.path.join(self.tmp, 'evidence'), 'z-archive/x.md', '')  # neither gives a line without the option
        self.seen(1, (context, 1, 'file name is not lowercase words joined by hyphens, then .md'), (context, NO_FRONT),
                  (note, 2, "front matter: status 'open' is not draft or final"),
                  (stray, 2, 'line is 150 columns, over 120'), args=(), notes='Knowledge/Notes')

    def test_a_structure_run_writes_nothing(self):
        self.store()
        self.put(self.job, 'stray.md', 'no front matter\n')
        self.toml()  # the profile the run writes again is there before the snapshot
        before = self.snapshot()
        self.faults('--structure')  # no exit is asked: the base refuses the option, and the guard is green there
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
