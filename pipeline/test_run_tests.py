"""run_tests.py: the local, parallel runner of the suites the README names. It never replaces the README commands
(`make check` runs those; ci.yml, ci-next.yml and release.yml run this with --all); it picks which pipeline spec files
run and runs each in its own process."""
import io
import os
import subprocess
import sys
import tempfile
import unittest

import run_tests

DIFF = 'test_check_differential.py'
HERE = os.path.dirname(os.path.abspath(__file__))


class Select(unittest.TestCase):
    FILES = ['test_a.py', DIFF, 'test_b.py']

    def test_the_differential_spec_is_left_out_by_default(self):
        self.assertEqual(run_tests.select(self.FILES, changed=['README.md'], everything=False), ['test_a.py', 'test_b.py'])

    def test_a_change_under_pipeline_checks_brings_it_back(self):
        self.assertEqual(run_tests.select(self.FILES, changed=['pipeline/checks/size.py'], everything=False), self.FILES)

    def test_a_path_that_only_looks_like_checks_does_not(self):
        self.assertNotIn(DIFF, run_tests.select(self.FILES, changed=['pipeline/checks_notes.md', 'x/pipeline/checks/a.py'],
                                                everything=False))

    def test_all_brings_it_back(self):
        self.assertEqual(run_tests.select(self.FILES, changed=[], everything=True), self.FILES)

    def test_an_unknown_change_set_runs_everything(self):
        self.assertEqual(run_tests.select(self.FILES, changed=None, everything=False), self.FILES)


class Dependencies(unittest.TestCase):
    """Everything test_check_differential.py imports or reads brings it back, not only pipeline/checks/."""
    def test_each_dependency_brings_it_back(self):
        for path in ('pipeline/checks/size.py', 'pipeline/profile.py', 'pipeline/test_check_scan_compare.py',
                     'pipeline/test_check_size.py', 'pipeline/' + DIFF):
            with self.subTest(path=path):
                self.assertIn(DIFF, run_tests.select(['test_a.py', DIFF], changed=[path], everything=False))

    def test_an_unrelated_spec_does_not(self):
        self.assertNotIn(DIFF, run_tests.select(['test_a.py', DIFF], changed=['pipeline/test_run_tests.py'],
                                                everything=False))


class ChangedPaths(unittest.TestCase):
    def repo(self):
        folder = tempfile.mkdtemp(prefix='run_tests.')
        self.addCleanup(subprocess.run, ['rm', '-rf', folder])
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        def git(*argv):
            subprocess.run(['git', '-C', folder, '-c', 'user.name=t', '-c', 'user.email=t@t', *argv], check=True,
                           capture_output=True, env=env)
        git('init', '-q')
        git('commit', '-q', '--allow-empty', '-m', 'base')
        return folder, git

    def test_a_non_ascii_path_is_reported_as_it_is(self):
        folder, git = self.repo()
        os.makedirs(os.path.join(folder, 'pipeline', 'checks'))
        name = 'pipeline/checks/caf\u00e9.py'
        for path in (name, 'pipeline/caf\u00e9 new.py'):
            with open(os.path.join(folder, path), 'w', encoding='utf-8') as handle:
                handle.write('x = 1\n')
        self.assertIn(name, run_tests.changed_paths('HEAD', root=folder))
        git('add', '-A')
        self.assertIn(name, run_tests.changed_paths('HEAD', root=folder))
        git('commit', '-q', '-m', 'c')
        self.assertIn(name, run_tests.changed_paths('HEAD~1', root=folder))

    def test_git_variables_of_a_calling_hook_are_ignored(self):
        folder, git = self.repo()
        os.environ['GIT_DIR'] = os.path.join(os.path.dirname(folder), 'nowhere')
        self.addCleanup(os.environ.pop, 'GIT_DIR')
        self.assertEqual(run_tests.changed_paths('HEAD', root=folder), [])


class Run(unittest.TestCase):
    def suite(self, body):
        folder = tempfile.mkdtemp(prefix='run_tests.')
        self.addCleanup(subprocess.run, ['rm', '-rf', folder])
        for name, text in body.items():
            with open(os.path.join(folder, name), 'w') as handle:
                handle.write(text)
        return folder

    GOOD = 'import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n'
    BAD = 'import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail("boom")\n'

    def run_files(self, folder, files, jobs, out):
        return run_tests.run_tasks([(name, [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', folder, '-p', name],
                                     folder) for name in files], jobs, out)

    def test_all_files_pass_exit_zero(self):
        folder = self.suite({'test_a.py': self.GOOD, 'test_b.py': self.GOOD})
        self.assertEqual(self.run_files(folder, ['test_a.py', 'test_b.py'], jobs=2, out=io.StringIO()), 0)

    def test_one_failing_file_fails_the_run_and_is_named(self):
        folder = self.suite({'test_a.py': self.GOOD, 'test_b.py': self.BAD})
        out = io.StringIO()
        code = self.run_files(folder, ['test_a.py', 'test_b.py'], jobs=2, out=out)
        text = out.getvalue()
        self.assertEqual(code, 1)
        self.assertIn('FAILED test_b.py', text)
        self.assertIn('boom', text)
        self.assertNotIn('FAILED test_a.py', text)

    def test_a_file_that_runs_no_test_fails(self):
        folder = self.suite({'test_a.py': 'x = 1\n'})
        self.assertEqual(self.run_files(folder, ['test_a.py'], jobs=1, out=io.StringIO()), 1)

    def test_a_task_that_outlives_its_timeout_fails_the_run_and_is_named(self):
        out = io.StringIO()
        code = run_tests.run_tasks([('slow', [sys.executable, '-c', 'import time; time.sleep(30)'], HERE),
                                    ('quick', [sys.executable, '-c', 'pass'], HERE)], 2, out, timeout=1)
        self.assertEqual(code, 1)
        self.assertIn('FAILED slow', out.getvalue())
        self.assertIn('timed out', out.getvalue())
        self.assertNotIn('FAILED quick', out.getvalue())

    def test_the_command_line_runs_this_repositorys_signers_suite(self):
        done = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'run_tests.py'), '--only', 'signers'],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_all_runs_every_pipeline_spec_file_signers_and_admission(self):
        seen = []
        real = run_tests.run_tasks
        run_tests.run_tasks = lambda tasks, *rest: seen.extend(tasks) or 0
        self.addCleanup(setattr, run_tests, 'run_tasks', real)
        self.assertEqual(run_tests.main(['--all']), 0)
        labels = {label for label, _, _ in seen}
        specs = {'pipeline/' + name for name in os.listdir(HERE) if name.startswith('test_') and name.endswith('.py')}
        tools = {'workflow/tools/' + name for name in os.listdir(os.path.join(HERE, '..', 'workflow', 'tools'))
                 if name.startswith('test_') and name.endswith('.py')}
        self.assertEqual(labels, specs | tools | {'signers', 'runner/admission'})

    def test_all_runs_each_workflow_tools_spec(self):
        seen = []
        real = run_tests.run_tasks
        run_tests.run_tasks = lambda tasks, *rest: seen.extend(tasks) or 0
        self.addCleanup(setattr, run_tests, 'run_tasks', real)
        self.assertEqual(run_tests.main(['--all', '--only', 'pipeline']), 0)
        self.assertIn('workflow/tools/test_status.py', {label for label, _, _ in seen})


if __name__ == '__main__':
    unittest.main()
