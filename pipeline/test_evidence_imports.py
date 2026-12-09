"""pipeline/evidence_imports.py on small git repositories: it re-derives the import edges between a project's admission
modules at one commit, and fails on an edge that points to a later job of the design's order. Module names are the
design's (`admission_transport` is job 2, `reconcile_gate` job 6b); the files here are synthetic.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'evidence_imports.py')


class ImportsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='imports.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.tmp, text=True).strip()

    def repo(self, files):
        for path, text in files.items():
            target = os.path.join(self.tmp, path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'w', encoding='utf-8') as handle:
                handle.write(text)
        self.git('add', '-A')
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def run_script(self, commit, *extra):
        return subprocess.run([sys.executable, '-B', SCRIPT, '--repo', self.tmp, '--commit', commit, *extra],
                              capture_output=True, text=True)

    def test_an_import_of_an_earlier_job_passes(self):
        commit = self.repo({'scripts/admission_transport.py': 'X = 1\n',
                            'scripts/admission_budget.py': 'from scripts.admission_transport import X\n'})
        done = self.run_script(commit)
        self.assertEqual((done.returncode, 'back-edges 0' in done.stdout), (0, True))

    def test_a_planted_back_edge_fails_and_names_both_modules_and_jobs(self):
        commit = self.repo({'scripts/admission_transport.py': 'from scripts.reconcile_gate import decide\n',
                            'scripts/reconcile_gate.py': 'def decide(): pass\n'})
        done = self.run_script(commit)
        self.assertEqual((done.returncode, 'BAD admission_transport 2 imports reconcile_gate 6b' in done.stdout),
                         (1, True))

    def test_every_import_form_and_depth_is_read(self):
        for form in ('import scripts.reconcile_gate', 'from scripts import reconcile_gate',
                     'from . import reconcile_gate', 'from .reconcile_gate import decide',
                     'def late():\n    from scripts.reconcile_gate import decide'):
            with self.subTest(form=form):
                shutil.rmtree(os.path.join(self.tmp, 'scripts'), ignore_errors=True)
                commit = self.repo({'scripts/admission_transport.py': form + '\n',
                                    'scripts/reconcile_gate.py': 'def decide(): pass\n'})
                self.assertEqual(self.run_script(commit).returncode, 1)

    def test_a_back_edge_in_the_working_tree_only_is_not_read(self):
        commit = self.repo({'scripts/admission_transport.py': 'X = 1\n', 'scripts/reconcile_gate.py': 'Y = 1\n'})
        with open(os.path.join(self.tmp, 'scripts/admission_transport.py'), 'w') as handle:
            handle.write('import scripts.reconcile_gate\n')
        self.assertEqual(self.run_script(commit).returncode, 0)

    def test_the_edge_the_design_drops_does_not_fail_and_is_printed(self):
        commit = self.repo({'scripts/reconcile_runner.py': 'from scripts.admission_service import paired\n',
                            'scripts/admission_service.py': 'def paired(): pass\n'})
        done = self.run_script(commit)
        self.assertEqual((done.returncode, 'dropped reconcile_runner 7 imports admission_service 8c' in done.stdout),
                         (0, True))

    def test_a_module_the_order_does_not_place_is_listed_and_not_judged(self):
        commit = self.repo({'scripts/admission_transport.py': 'X = 1\n',
                            'scripts/reconcile_advisor.py': 'from scripts.admission_transport import X\n'})
        done = self.run_script(commit)
        self.assertEqual((done.returncode, 'unplaced reconcile_advisor' in done.stdout), (0, True))

    def test_a_module_outside_the_family_and_a_test_file_are_ignored(self):
        commit = self.repo({'scripts/admission_transport.py': 'X = 1\n',
                            'scripts/other.py': 'import scripts.admission_transport\n',
                            'scripts/tests/test_admission_transport.py': 'import scripts.reconcile_gate\n'})
        done = self.run_script(commit, '--figures')
        self.assertEqual((done.returncode, 'modules 1 lines 1' in done.stdout, 'test files 1 lines 1 def test 0'
                          in done.stdout), (0, True, True))

    def test_the_figures_count_modules_lines_test_files_and_test_definitions(self):
        commit = self.repo({'scripts/admission_transport.py': 'a\nb\n', 'scripts/status_issuer.py': 'c\n',
                            'scripts/tests/test_status_issuer.py': 'def test_a(): pass\ndef test_b(): pass\n'})
        done = self.run_script(commit, '--figures')
        self.assertEqual(done.stdout.splitlines()[:2], ['modules 2 lines 3', 'test files 1 lines 2 def test 2'])

    def test_a_commit_that_is_not_a_full_id_is_a_usage_error(self):
        self.repo({'scripts/admission_transport.py': 'X = 1\n'})
        self.assertEqual(self.run_script('HEAD').returncode, 2)

    def test_an_unknown_commit_fails_closed(self):
        self.repo({'scripts/admission_transport.py': 'X = 1\n'})
        self.assertEqual(self.run_script('0' * 40).returncode, 1)

    def test_a_module_that_does_not_parse_fails_closed(self):
        commit = self.repo({'scripts/admission_transport.py': 'def (:\n'})
        self.assertEqual(self.run_script(commit).returncode, 1)


if __name__ == '__main__':
    unittest.main()
