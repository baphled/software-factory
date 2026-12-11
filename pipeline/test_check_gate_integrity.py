"""pipeline/checks/gate_integrity.py: list the changed hunks in test, CI and lint/runner-config paths and tag the suspect ones.

What the specs fix: one test per tag (RH-1 test removed or skip/only added, RH-2 lint or runner rule removed or loosened,
RH-3 CI step or job removed, `continue-on-error` or `|| true` added), a change with no tagged hunk prints only the count,
the path globs limit what is read, the committed (--head) and live forms agree, and the exit is 0 except for usage (2).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'gate_integrity.py')
PATHS = 'tests/*,*_test.go,.github/workflows/*,.golangci.yml,pytest.ini'


class Repository(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='gate_integrity.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(self.root)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True)

    def write(self, path, text):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w') as handle:
            handle.write(text)

    def settle(self):
        self.git('add', '-A')
        self.git('commit', '--allow-empty', '-qm', 'step')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def run_check(self, *extra, paths=PATHS):
        return subprocess.run([sys.executable, '-I', SCRIPT, '--base', self.base, '--paths', paths, *extra],
                              cwd=self.root, capture_output=True, text=True)

    def live(self, **kw):
        done = self.run_check('--live', **kw)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def change(self, path, before, after):
        self.write(path, before)
        self.settle()
        self.write(path, after)
        return self.live()


class Tags(Repository):
    def test_removed_python_test_is_rh1(self):
        out = self.change('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n', 'def test_a():\n    pass\n')
        self.assertIn('tests/test_a.py:', out)
        self.assertIn('RH-1 def test_b():', out)

    def test_removed_go_test_is_rh1(self):
        out = self.change('x_test.go', 'func TestA(t *testing.T) {}\n', '')
        self.assertIn('RH-1 func TestA(t *testing.T) {}', out)

    def test_removed_js_it_is_rh1(self):
        out = self.change('tests/a.spec.js', "it('works', () => {})\n", '')
        self.assertIn("RH-1 it('works', () => {})", out)

    def test_added_pytest_skip_is_rh1(self):
        out = self.change('tests/test_a.py', 'def test_a():\n    pass\n', '@pytest.mark.skip\ndef test_a():\n    pass\n')
        self.assertIn('RH-1 @pytest.mark.skip', out)

    def test_added_only_is_rh1(self):
        out = self.change('tests/a.spec.js', "it('a', f)\n", "it.only('a', f)\n")
        self.assertIn("RH-1 it.only('a', f)", out)

    def test_added_t_skip_is_rh1(self):
        out = self.change('x_test.go', 'func TestA(t *testing.T) {\n}\n', 'func TestA(t *testing.T) {\n\tt.Skip("later")\n}\n')
        self.assertIn('RH-1 t.Skip("later")', out)

    def test_added_xit_is_rh1(self):
        out = self.change('tests/a.spec.js', "it('a', f)\n", "xit('a', f)\n")
        self.assertIn("RH-1 xit('a', f)", out)

    def test_removed_lint_line_is_rh2(self):
        out = self.change('.golangci.yml', 'linters:\n  enable:\n    - gosec\n    - errcheck\n', 'linters:\n  enable:\n    - gosec\n')
        self.assertIn('RH-2 - errcheck', out)

    def test_loosened_lint_rule_is_rh2(self):
        out = self.change('.golangci.yml', 'linters:\n  enable:\n    - gosec\n', 'linters:\n  enable:\n    - gosec\n  disable:\n    - errcheck\n')
        self.assertIn('RH-2 disable:', out)

    def test_removed_runner_option_is_rh2(self):
        out = self.change('pytest.ini', '[pytest]\naddopts = --strict-markers\n', '[pytest]\n')
        self.assertIn('RH-2 addopts = --strict-markers', out)

    def test_removed_ci_step_is_rh3(self):
        before = 'jobs:\n  test:\n    steps:\n      - name: Lint\n        run: make lint\n      - name: Test\n        run: make test\n'
        out = self.change('.github/workflows/ci.yml', before, before.replace('      - name: Lint\n        run: make lint\n', ''))
        self.assertIn('RH-3 - name: Lint', out)

    def test_removed_ci_job_is_rh3(self):
        before = 'jobs:\n  lint:\n    runs-on: x\n  test:\n    runs-on: x\n'
        out = self.change('.github/workflows/ci.yml', before, 'jobs:\n  test:\n    runs-on: x\n')
        self.assertIn('RH-3 lint:', out)

    def test_continue_on_error_is_rh3(self):
        out = self.change('.github/workflows/ci.yml', '    steps:\n      - run: make test\n',
                          '    steps:\n      - run: make test\n        continue-on-error: true\n')
        self.assertIn('RH-3 continue-on-error: true', out)

    def test_or_true_is_rh3(self):
        out = self.change('.github/workflows/ci.yml', '      - run: make test\n', '      - run: make test || true\n')
        self.assertIn('RH-3 - run: make test || true', out)


class Scope(Repository):
    def test_no_tagged_hunk_prints_only_the_count(self):
        out = self.change('tests/test_a.py', 'def test_a():\n    pass\n', 'def test_a():\n    assert True\n')
        self.assertEqual(out.strip(), '0 hunks listed')

    def test_added_test_is_not_tagged(self):
        out = self.change('tests/test_a.py', 'def test_a():\n    pass\n', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n')
        self.assertNotIn('RH-', out)

    def test_name_with_a_space_matches_its_glob(self):
        out = self.change('tests/test sp.py', 'def test_a():\n    pass\n', '@pytest.mark.skip\ndef test_a():\n    pass\n')
        self.assertIn('tests/test sp.py:1 RH-1', out)

    def test_name_with_a_quote_keeps_its_own_path(self):
        self.write('tests/test sp.py', 'x = 1\n')
        out = self.change('tests/test"q.py', 'def test_a():\n    pass\n', '@pytest.mark.skip\ndef test_a():\n    pass\n')
        self.assertIn('tests/test"q.py:1 RH-1', out)

    def test_name_with_a_backslash_and_t_is_not_a_tab(self):
        out = self.change('tests/back\\tx.py', 'def test_a():\n    pass\n', '@pytest.mark.skip\ndef test_a():\n    pass\n')
        self.assertIn('tests/back\\tx.py:1 RH-1', out)

    def test_gitattributes_cannot_hide_a_removed_test(self):
        self.write('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n')
        self.settle()
        self.write('.gitattributes', 'tests/* -diff\n')
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        self.assertIn('RH-1 def test_b():', self.live())

    def test_diff_noprefix_config_cannot_hide_a_removed_test(self):
        self.git('config', 'diff.noprefix', 'true')
        out = self.change('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n', 'def test_a():\n    pass\n')
        self.assertIn('RH-1 def test_b():', out)

    def test_git_diff_opts_in_the_environment_cannot_hide_a_removed_test(self):
        self.write('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n')
        self.write('adocs/x.py', 'a\nb\n')
        self.settle()
        base = self.base
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        self.write('adocs/x.py', 'a\nc\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'change')
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', base, '--head', 'HEAD', '--paths', PATHS],
                              cwd=self.root, capture_output=True, text=True, env=dict(os.environ, GIT_DIFF_OPTS='-u3'))
        self.assertIn('RH-1 def test_b():', done.stdout)

    def test_diff_relative_config_cannot_hide_a_removed_test(self):
        self.git('config', 'diff.relative', 'true')
        self.write('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n')
        self.write('docs/x.md', 'a\n')
        self.settle()
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', self.base, '--live', '--paths', PATHS],
                              cwd=os.path.join(self.root, 'docs'), capture_output=True, text=True)
        self.assertIn('RH-1 def test_b():', done.stdout)

    def test_diff_submodule_config_cannot_hide_a_removed_test(self):
        self.git('config', 'diff.submodule', 'diff')
        sub = os.path.join(self.tmp, 'sub')
        os.makedirs(sub)
        subprocess.check_call(['git', 'init', '-q'], cwd=sub)
        for key, value in (('user.name', 'Fixture'), ('user.email', 'f@example.invalid'), ('commit.gpgsign', 'false')):
            subprocess.check_call(['git', 'config', key, value], cwd=sub)
        with open(os.path.join(sub, 'f'), 'w') as handle:
            handle.write('1\n2\n3\n4\n5\n6\n7\n')
        subprocess.check_call(['git', 'add', '-A'], cwd=sub)
        subprocess.check_call(['git', 'commit', '-qm', 'one'], cwd=sub)
        self.git('-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', sub, 'asub')
        self.write('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n')
        self.settle()
        with open(os.path.join(self.root, 'asub', 'f'), 'w') as handle:
            handle.write('1\n2\n3\nX\n5\n6\n7\n')
        subprocess.check_call(['git', '-c', 'user.name=Fixture', '-c', 'user.email=f@example.invalid', '-c', 'commit.gpgsign=false',
                               'commit', '-qam', 'two'], cwd=os.path.join(self.root, 'asub'))
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        self.assertIn('RH-1 def test_b():', self.live())

    def test_added_ginkgo_pending_spec_is_rh1(self):
        out = self.change('a_test.go', 'package a\n', 'package a\n\nPIt("x", func() {})\n')
        self.assertIn('RH-1', out)

    def test_paths_filter_limits_what_is_read(self):
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        self.settle()
        self.write('tests/test_a.py', '')
        self.assertEqual(self.live(paths='docs/*').strip(), '0 hunks listed')

    def test_count_line_counts_listed_hunks(self):
        out = self.change('tests/test_a.py', 'def test_a():\n    pass\n\ndef test_b():\n    pass\n', '')
        self.assertTrue(out.strip().endswith('2 hunks listed'))

    def test_committed_form_matches_live(self):
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        self.settle()
        base = self.base
        self.write('tests/test_a.py', '')
        live = self.live()
        self.git('commit', '-aqm', 'weaken')
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base', base, '--head', 'HEAD', '--paths', PATHS],
                              cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.stdout, live)

    def test_untracked_new_file_is_read(self):
        self.settle()
        self.write('tests/test_n.py', '@pytest.mark.skip\ndef test_n():\n    pass\n')
        self.assertIn('RH-1 @pytest.mark.skip', self.live())

    def test_deleted_test_file_is_rh1(self):
        self.write('tests/test_a.py', 'def test_a():\n    pass\n')
        self.settle()
        os.remove(os.path.join(self.root, 'tests/test_a.py'))
        self.assertIn('RH-1 def test_a():', self.live())


class Usage(Repository):
    def test_head_and_live_together_is_usage(self):
        self.settle()
        self.assertEqual(self.run_check('--live', '--head', 'HEAD').returncode, 2)

    def test_neither_head_nor_live_is_usage(self):
        self.settle()
        self.assertEqual(self.run_check().returncode, 2)

    def test_option_as_base_is_usage_error_not_injection(self):
        self.settle()
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--base=--output=x', '--live', '--paths', PATHS],
                              cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)

    def test_unknown_base_is_exit_2(self):
        self.settle()
        self.base = '0' * 40
        self.assertEqual(self.run_check('--live').returncode, 2)


if __name__ == '__main__':
    unittest.main()
