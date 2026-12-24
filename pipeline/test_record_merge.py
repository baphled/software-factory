"""record_merge.py on a temporary project: one landed file per job, written once under a lock, never replaced."""
import contextlib
import fcntl
import io
import json
import os
import pathlib
import resource
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import record_merge
from test_front_matter import helper_folder
from test_new_packet import Project as PacketProject, git_env
from test_next_packet import NEXT, PLAN
from test_profile_home import HelperTestCase, Project

A, B = 'ab' * 20, 'cd' * 20
SCRIPT = record_merge.__file__
JOB = '2026-12-21-fixture'


class LandedFileTest(HelperTestCase):
    def setUp(self):
        super().setUp()
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.jobs = os.path.join(self.project.tmp, 'jobs')
        self.folder = os.path.join(self.jobs, JOB)
        os.makedirs(self.folder)
        self.landed = os.path.join(self.folder, 'landed.md')

    def args(self, pr='7', commit=A, job=JOB, date='d', worktree=None):
        return ['--worktree', worktree or self.project.worktree, '--pr', pr, '--commit', commit, '--job', job,
                '--jobs', self.jobs] + (['--date', date] if date else [])

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = record_merge.main(list(argv))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def read(self):
        with open(self.landed, encoding='utf-8') as handle:
            return handle.read()

    def test_a_job_gets_the_template_s_lines_and_a_second_run_changes_no_byte(self):
        code, out, _ = self.run_main(*self.args(date='2026-12-20'))
        self.assertEqual((code, out), (0, 'landed %s pull request 7 %s\n' % (JOB, A)))
        lines = [line for line in self.read().splitlines() if line]
        self.assertEqual(lines[:6], ['# fixture: landed', 'Pull request: 7', 'Merge commit: ' + A,
                                     'Release (if one was cut): not recorded by the pipeline',
                                     'Installer result: not recorded by the pipeline', 'Date: 2026-12-20'])
        self.assertEqual(len(lines), 7)
        os.makedirs(os.path.join(self.jobs, 'plain'))
        self.run_main(*self.args(job='plain'))
        with open(os.path.join(self.jobs, 'plain', 'landed.md'), encoding='utf-8') as handle:
            self.assertEqual(handle.readline(), '# plain: landed\n')
        before = self.read()
        for commit in (A, A.upper()):
            self.assertEqual(self.run_main(*self.args(commit=commit))[:2], (0, 'unchanged %s\n' % self.landed))
        self.assertEqual((self.read(), os.listdir(self.folder)), (before, ['landed.md']))

    def test_the_date_is_the_commits_else_not_known_and_a_hung_git_is_ended(self):
        self.run_main(*self.args(commit=self.project.head, date=''))
        self.assertIn('Date: 20', self.read())
        real = subprocess.run
        for hang in (False, True):
            os.unlink(self.landed)
            slow = ['sh', '-c', 'exec sleep 5']
            with mock.patch.object(record_merge, 'GIT_WAIT', 0.2), mock.patch.object(
                    record_merge.subprocess, 'run', lambda c, **k: real(slow if hang and c[3] == 'show' else c, **k)):
                self.assertEqual(self.run_main(*self.args(date=''))[0], 0)
            self.assertIn('Date: not known\n', self.read())

    def test_another_pull_request_adds_one_line_a_repeat_none_and_a_hand_written_file_keeps_its_own(self):
        with open(self.landed, 'w', encoding='utf-8') as handle:
            handle.write('# mine\n\nPull request: 3')
        for _ in range(2):
            self.assertEqual(self.run_main(*self.args('8', B))[0], 0)
        self.assertEqual(self.read(), '# mine\n\nPull request: 3\nAlso merged: pull request 8 at %s\n' % B)

    def test_an_added_line_keeps_every_other_byte_of_a_file_with_crlf_lines(self):
        with open(self.landed, 'wb') as handle:
            handle.write(b'# mine\r\n\r\nPull request: 3\r\n')
        self.run_main(*self.args('8', B))
        with open(self.landed, 'rb') as handle:
            self.assertEqual(handle.read(), b'# mine\r\n\r\nPull request: 3\r\n'
                             b'Also merged: pull request 8 at ' + B.encode() + b'\n')

    def test_a_write_that_fails_while_the_temporary_file_is_filled_leaves_none(self):
        def no_room():
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))
        for old in (None, b'# mine\n'):
            if old:
                with open(self.landed, 'wb') as handle:
                    handle.write(old)
            full = subprocess.run([sys.executable, '-I', SCRIPT, *self.args(commit=A if old is None else B)],
                                  env=self.project.env(), capture_output=True, preexec_fn=no_room)
            self.assertEqual((full.returncode, sorted(os.listdir(self.folder))), (1, ['landed.md'] if old else []))

    def test_two_processes_together_leave_one_file_and_no_temporary_file(self):
        for calls in ([('7', A)] * 2, [('7', A), ('8', B)]):
            procs = [subprocess.Popen([sys.executable, '-I', SCRIPT, *self.args(pr, commit)], env=self.project.env(),
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for pr, commit in calls]
            self.assertEqual([proc.wait() for proc in procs], [0, 0])
            self.assertEqual((self.read().count(A), self.read().count(B), os.listdir(self.folder)),
                             (1, len(set(calls)) - 1, ['landed.md']))
            os.unlink(self.landed)

    def test_no_profile_is_exit_4_and_a_folder_that_is_absent_is_exit_2(self):
        bare = Project(with_profile=False)
        self.addCleanup(bare.remove)
        self.assertEqual(self.run_main(*self.args(worktree=bare.worktree))[0], 4)
        self.assertEqual(self.run_main(*self.args(job='absent'))[0], 2)
        self.assertEqual(self.run_main(*self.args()[:-2], '--jobs', self.project.tmp + '/none')[0], 2)

    def test_a_lock_held_elsewhere_is_exit_1_and_a_failed_write_leaves_nothing_and_can_be_retried(self):
        fd = os.open(self.folder, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with mock.patch.object(record_merge, 'LOCK_WAIT', 0.2):
            self.assertEqual(self.run_main(*self.args())[0], 1)
        os.close(fd)
        with mock.patch('os.link', side_effect=OSError('disk full')):
            self.assertEqual(self.run_main(*self.args())[0], 1)
        self.assertEqual(os.listdir(self.folder), [])
        self.assertEqual(self.run_main(*self.args())[0], 0)

    @unittest.skipIf(os.geteuid() == 0, 'root ignores a folder mode')
    def test_a_read_only_job_folder_is_exit_1_and_nothing_is_written(self):
        os.chmod(self.folder, 0o500)
        self.addCleanup(os.chmod, self.folder, 0o700)
        self.assertEqual(self.run_main(*self.args())[0], 1)
        self.assertEqual((os.listdir(self.folder), os.listdir(self.jobs)), ([], [JOB]))

    def test_bad_arguments_are_exit_2_and_a_symlink_is_exit_3_with_nothing_written(self):
        os.makedirs(os.path.join(self.jobs, 'a'))
        for argv in (self.args(job='a/b'), self.args(job=''), self.args(job='.'), self.args(job='..'),
               self.args(job='-x'),
               self.args(job='a\nb'), self.args(
                commit='abc'), self.args(commit='zz' * 20), self.args(pr='x'), self.args(date='a\x1bb')):
            self.assertEqual(self.run_main(*argv)[0], 2, argv)
        outside = os.path.join(self.project.tmp, 'outside')
        os.mkdir(outside)
        os.symlink(outside, os.path.join(self.jobs, 'link'))
        self.assertEqual(self.run_main(*self.args(job='link'))[0], 3)
        os.symlink(os.path.join(outside, 'real.md'), self.landed)
        self.assertEqual(self.run_main(*self.args())[0], 3)
        self.assertEqual((os.listdir(outside), os.listdir(self.folder)), ([], ['landed.md']))


class AttemptHalfTest(unittest.TestCase):
    """--slug: the delivery note, then the landed file of the job that names the packet (a project with a plan)."""

    def setUp(self):
        self.project = PacketProject()
        self.addCleanup(self.project.remove)
        plan = os.path.join(self.project.tmp, 'plan.md')
        pathlib.Path(plan).write_text(PLAN, encoding='utf-8')
        self.assertEqual(self.project.install(plan).returncode, 0)
        self.jobs = os.path.join(self.project.tmp, 'jobs')
        os.mkdir(self.jobs)
        self.env = git_env(self.project.user_home)
        self.env['FACTORY_HOME'] = self.project.home
        self.project.deliver('first-thing', 'PLAN-SF-001/WM1', with_delivery=False)
        self.attempt = os.path.join(self.project.evidence_dir('attempts'), 'first-thing')
        self.note = os.path.join(self.attempt, 'delivery.json')

    def job(self, name, title='# first-thing: PLAN-SF-001 packet WM1\n'):
        os.makedirs(os.path.join(self.jobs, name), exist_ok=True)
        pathlib.Path(self.jobs, name, 'decide.md').write_text(title, encoding='utf-8')
        return os.path.join(self.jobs, name, 'landed.md')

    def argv(self, slug='first-thing', script=SCRIPT):
        return [sys.executable, '-I', script, '--worktree', self.project.worktree, '--pr', '7', '--commit', A,
                '--slug', slug, '--jobs', self.jobs, '--date', 'd']

    def run_it(self, **kw):
        return subprocess.run(self.argv(**kw), env=self.env, capture_output=True, text=True)

    def listed(self):
        return subprocess.run([sys.executable, '-I', '-B', NEXT, '--worktree', self.project.worktree, '--jobs', self.jobs],
                              env=self.env, capture_output=True, text=True).stdout

    def test_one_call_writes_the_note_and_the_landed_file_and_a_second_run_changes_no_byte(self):
        landed = self.job('2026-12-21-other-name')
        self.assertIn('PLAN-SF-001/WM1', self.listed())
        run = self.run_it()
        self.assertEqual((run.returncode, run.stderr, run.stdout.count('\n')), (0, '', 2))
        self.assertTrue(run.stdout.startswith('delivery PLAN-SF-001/WM1 ' + A))
        before = [pathlib.Path(path).read_bytes() for path in (self.note, landed)]
        self.assertEqual(self.run_it().returncode, 0)
        self.assertEqual([pathlib.Path(path).read_bytes() for path in (self.note, landed)], before)
        self.assertNotIn('PLAN-SF-001/WM1', self.listed())

    def test_no_job_gives_the_note_alone_and_no_record_at_all_is_one_line(self):
        self.assertEqual((self.run_it().returncode, os.path.exists(self.note)), (0, True))
        run = self.run_it(slug='nothing')
        self.assertEqual((run.returncode, run.stdout), (0, 'no record: no packet record and no job for nothing\n'))

    def test_a_job_naming_several_packets_gets_no_landed_file(self):
        landed = self.job('both', '# both: PLAN-SF-001 packet WM1 and PLAN-SF-001 packet WM2\n')
        run = self.run_it()
        self.assertEqual((run.returncode, os.path.exists(landed), os.path.exists(self.note)), (0, False, True))
        self.assertIn('no record: both names several packets, no landed file written\n', run.stdout)

    def test_a_job_given_by_name_naming_several_packets_gets_no_landed_file_either(self):
        landed = self.job('both', '# both: PLAN-SF-001 packet WM1 and PLAN-SF-001 packet WM2\n')
        run = subprocess.run(self.argv() + ['--job', 'both'], env=self.env, capture_output=True, text=True)
        self.assertEqual((run.returncode, os.path.exists(landed), os.path.exists(self.note)), (0, False, True))
        self.assertIn('no record: both names several packets, no landed file written\n', run.stdout)

    def test_two_jobs_naming_the_packet_are_exit_3_naming_both_and_nothing_is_written(self):
        landed = [self.job('a'), self.job('b')]
        run = self.run_it()
        self.assertEqual((run.returncode, 'a, b' in run.stderr), (3, True))
        self.assertEqual([os.path.exists(path) for path in landed + [self.note]], [False] * 3)

    def test_a_refused_or_unreadable_note_is_exit_3_with_no_landed_file_and_a_later_run_recovers(self):
        landed = self.job('a')
        for text in ('{"commit": "%s"}' % B, '', '[1]', '{cut'):
            pathlib.Path(self.note).write_text(text, encoding='utf-8')
            run = self.run_it()
            self.assertEqual((run.returncode, os.path.exists(landed), pathlib.Path(self.note).read_text()), (3, False, text))
        self.assertIn('delivery.json', run.stderr)
        os.unlink(self.note)
        os.symlink(landed + '.x', landed)  # the note is written, then the landed file is refused
        self.assertEqual((self.run_it().returncode, os.path.exists(self.note)), (3, True))
        os.unlink(landed)
        self.assertEqual((self.run_it().returncode, os.path.isfile(landed)), (0, True))

    def test_the_folder_named_as_the_slug_is_the_job_unless_its_first_line_names_another_packet(self):
        self.project.deliver('plain', 'PLAN-SF-001/WM2', with_delivery=False)
        plain = self.job('2026-12-21-plain', '# plain: nothing here\n')
        self.assertEqual((self.run_it(slug='plain').returncode, os.path.isfile(plain)), (0, True))
        taken = self.job('first-thing', '# first-thing: PLAN-SF-001 packet WM3\n')
        self.assertEqual((self.run_it().returncode, os.path.exists(taken)), (0, False))

    def test_an_empty_or_absent_decide_or_a_name_below_its_first_line_matches_nothing(self):
        self.job('e', '')
        self.job('t', '# a title\nPLAN-SF-001 packet WM1\n')
        os.makedirs(os.path.join(self.jobs, 'n'))
        self.project.deliver('first-thing-2', 'PLAN-SF-001/WM1', with_delivery=False)  # never written
        self.assertEqual(self.run_it().returncode, 0)
        self.assertEqual([os.listdir(os.path.join(self.jobs, name)) for name in 'etn'], [['decide.md'], ['decide.md'], []])
        self.assertEqual(os.listdir(self.attempt + '-2'), ['packet.json'])

    def test_a_bad_slug_or_a_symlinked_attempt_folder_is_refused_before_any_write(self):
        for slug in ('a/b', '..', '-x', 'a\nb', ''):
            self.assertEqual(self.run_it(slug=slug).returncode, 2, slug)
        os.rename(self.attempt, self.attempt + '-real')
        os.symlink(self.attempt + '-real', self.attempt)
        self.assertEqual(self.run_it().returncode, 3)
        self.assertEqual(os.listdir(self.attempt + '-real'), ['packet.json'])

    def test_the_attempt_lock_is_taken_first_and_the_note_is_written_before_the_job_lock_is_asked_for(self):
        landed = self.job('a')
        for held, expect in ((self.attempt, (False, False)), (os.path.dirname(landed), (True, False))):
            fd = os.open(held, os.O_RDONLY)
            fcntl.flock(fd, fcntl.LOCK_EX)
            proc = subprocess.Popen(self.argv(), env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1)
            self.assertEqual((os.path.exists(self.note), os.path.exists(landed)), expect)
            os.close(fd)
            self.assertEqual((proc.wait(timeout=20), os.path.exists(self.note), os.path.exists(landed)), (0, True, True))
            os.unlink(self.note)
            os.unlink(landed)

    def check(self, title, job='a', **kw):
        argv = [sys.executable, '-I', SCRIPT, '--worktree', self.project.worktree, '--jobs', self.jobs,
                '--check-title=' + title]
        return subprocess.run(argv + (['--job', job] if job is not None else []), env=self.env, capture_output=True,
                               text=True, **kw)

    def test_the_title_mode_wants_the_named_packets_bracket_and_writes_nothing(self):
        self.job('a')
        self.job('many', '# m: PLAN-SF-001 packet WM1 and PLAN-SF-001 packet WM2\n')
        self.job('free', '# nothing named\n')
        before = sorted(os.listdir(self.jobs)), os.listdir(self.attempt)
        for title, job, code in (('feat: x', 'free', 0), ('x (PLAN-SF-001 WM1)', 'a', 0), ('x (plan-sf-001 wm1)', 'a', 0),
                                 ('feat: x', 'a', 3), ('x (PLAN-SF-001 WM2)', 'a', 3), ('x (PLAN-SF-001 WM1) y', 'a', 3),
                                 ('x (PLAN-SF-001 WM2)', 'many', 0), ('x (PLAN-SF-001 WM1)', 'many', 0),
                                 ('x (PLAN-SF-001 WM3)', 'many', 3), ('x\n(PLAN-SF-001 WM1)', 'a', 2), ('-x (PLAN-SF-001 WM1)', 'a', 2), ('x', None, 2)):
            run = self.check(title, job)
            self.assertEqual((run.returncode, run.stdout), (code, ''), (title, job, run.stderr))
        self.assertIn('(PLAN-SF-001 WM1)', self.check('feat: x').stderr)
        self.assertEqual((sorted(os.listdir(self.jobs)), os.listdir(self.attempt)), before)
        self.assertEqual(os.listdir(os.path.join(self.jobs, 'a')), ['decide.md'])


class LinkedWriterTest(unittest.TestCase):
    """The writer run through its link in a helper folder made as install.sh makes one: no checks/ beside the links."""

    setUp, job, argv, run_it = (AttemptHalfTest.setUp, AttemptHalfTest.job, AttemptHalfTest.argv,
                                AttemptHalfTest.run_it)

    def test_a_decide_md_that_opens_with_a_front_matter_block_still_gets_the_note_and_the_landed_file(self):
        landed = self.job('2026-12-21-other-name', '---\nstatus: open\n---\n# first-thing: PLAN-SF-001 packet WM1\n')
        with tempfile.TemporaryDirectory() as tmp:
            run = self.run_it(script=os.path.join(helper_folder(tmp), 'record_merge.py'))
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertTrue(run.stdout.startswith('delivery PLAN-SF-001/WM1 ' + A), run.stdout)
        self.assertTrue(os.path.isfile(self.note) and os.path.isfile(landed))


if __name__ == '__main__':
    unittest.main()
