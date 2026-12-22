"""record_merge.py on a temporary project: one landed file per job, written once under a lock, never replaced."""
import contextlib
import fcntl
import io
import os
import resource
import subprocess
import sys
import unittest
from unittest import mock

import record_merge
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


if __name__ == '__main__':
    unittest.main()
