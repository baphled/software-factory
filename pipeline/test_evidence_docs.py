"""pipeline/checks/evidence_docs.py: the pages of a project's evidence store against the documentation rules.

Every case builds a store in a temporary folder, the profile text included, and runs the check as a program: exit 0 clean,
1 faults (one `path:line: fault` line each), 2 unavailable (an unreadable profile or no evidence root). Nothing outside the
temporary folder is read. Run as `PYTHONPATH=pipeline python3 -B -m unittest pipeline.test_evidence_docs`.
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


if __name__ == '__main__':
    unittest.main()
