"""install_hooks.py: write a project's git hooks, which call gates.py for their phase, and nothing else.

  install_hooks.py WORKTREE --tip refs/remotes/<remote>/<branch> [--hooks-dir DIR] [--force]

Three stubs (commit-msg, pre-commit, pre-push) in the hooks folder (default `<git common dir>/factory-hooks`, never
tracked) and `core.hooksPath` in the repository's own config. Idempotent; it writes nothing else; an existing hook
that is not its own, a link, or a `core.hooksPath` that names another folder is refused without --force, and
--force keeps no copy. The specs end on a scratch project whose hook fires the runner: a bad commit message and a
failing pre-push gate are blocked.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from test_hook_ci_phases import Stub, recorder, toml_gate

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, 'install_hooks.py')
NAMES = ('commit-msg', 'pre-commit', 'pre-push')
TIP = 'refs/remotes/origin/trunk'


class InstallTest(Stub):
    def setUp(self):
        super().setUp()
        self.base = self.commit('chore(config): profile', self.profile(
            toml_gate('subject', ['sh', '-c', 'grep -q "^feat" "$0"', '$FACTORY_MSGFILE'], 'commit-msg'),
            toml_gate('no-wip', ['sh', '-c', 'test ! -e "$0/wip"', '$FACTORY_TOOLS'], 'pre-commit'),
            toml_gate('refuse-push', ['sh', '-c', 'test -e "$0"', os.path.join(self.tmp, 'push-ok')], 'pre-push')))
        self.remote = os.path.join(self.tmp, 'remote.git')
        self.git('init', '-q', '--bare', '-b', 'trunk', self.remote, cwd=self.tmp)
        self.git('remote', 'set-url', 'origin', self.remote)
        self.git('push', '-q', 'origin', 'trunk')
        self.git('fetch', '-q', 'origin')
        self.hooks = os.path.join(self.wt, '.git', 'factory-hooks')

    def install(self, *args, tip=TIP):
        return subprocess.run([sys.executable, '-I', INSTALL, self.wt, '--tip', tip, *args], env=self.env,
                              capture_output=True, text=True, timeout=60)

    def snapshot(self, folder):
        found = {}
        for root, folders, files in os.walk(folder):
            for name in files + folders:
                path = os.path.join(root, name)
                if os.path.islink(path):
                    found[path] = os.readlink(path)
                elif os.path.isfile(path):
                    with open(path, 'rb') as handle:
                        found[path] = (handle.read(), os.stat(path).st_mode, os.stat(path).st_mtime_ns)
        return found

    def config(self):
        return self.git('config', '--local', '--list')

    def hooks_path(self):
        done = subprocess.run(['git', 'config', '--local', 'core.hooksPath'], cwd=self.wt, env=self.env,
                              capture_output=True, text=True)
        return done.stdout.strip()


class WriteTest(InstallTest):
    def test_it_writes_the_three_stubs_executable_and_points_core_hooks_path_at_them(self):
        run = self.install()
        modes = [stat.S_IMODE(os.stat(os.path.join(self.hooks, name)).st_mode) for name in NAMES]
        self.assertEqual((run.returncode, sorted(os.listdir(self.hooks)), modes, self.hooks_path()),
                         (0, list(NAMES), [0o755] * 3, self.hooks), run.stderr)

    def test_a_stub_calls_the_runner_for_its_phase_with_the_resolved_tip_and_holds_nothing_else(self):
        self.install()
        with open(os.path.join(self.hooks, 'commit-msg'), encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn("--phase commit-msg", text)
        self.assertIn('--msgfile "$1"', text)
        self.assertIn(os.path.join(HERE, 'gates.py'), text)
        self.assertIn('exec ', text)
        self.assertNotIn('eval', text)

    def test_the_second_run_changes_nothing_and_says_so(self):
        self.install()
        before, config = self.snapshot(self.hooks), self.config()
        run = self.install()
        self.assertEqual((run.returncode, self.snapshot(self.hooks), self.config(), len([l for l in run.stdout.splitlines() if l.startswith('ok')])),
                         (0, before, config, 4), run.stdout)

    def test_it_writes_only_the_hooks_folder_and_the_repository_config(self):
        outside = self.snapshot(self.tmp)
        tracked = self.snapshot(os.path.join(self.wt, '.git'))
        config_before = self.config().splitlines()
        self.install()
        changed = {path for path, value in self.snapshot(self.tmp).items() if outside.get(path) != value}
        allowed = (self.hooks, os.path.join(self.wt, '.git', 'config'))
        stray = [path for path in changed if not path.startswith(allowed)
                 and not path.startswith(os.path.join(self.wt, '.git', 'config.lock'))]
        self.assertEqual((stray, self.git('status', '--porcelain'),
                          sorted(set(self.config().splitlines()) - set(config_before))),
                         ([], '', ['core.hookspath=' + self.hooks]))
        del tracked

    def test_a_hooks_dir_inside_the_worktree_is_written_there_and_only_there(self):
        run = self.install('--hooks-dir', '.githooks')
        folder = os.path.join(self.wt, '.githooks')
        self.assertEqual((run.returncode, sorted(os.listdir(folder)), self.hooks_path()), (0, list(NAMES), folder))

    def test_a_hooks_dir_that_leaves_the_worktree_or_is_odd_is_refused_and_nothing_is_written(self):
        for folder in ('../out', '/tmp/elsewhere', '.githooks/../..', 'a b', '.git/hooks/../..'):
            with self.subTest(folder=folder):
                run = self.install('--hooks-dir', folder)
                self.assertEqual((run.returncode, self.hooks_path(), os.path.exists(self.hooks)), (2, '', False))

    def test_a_tip_that_is_not_a_remote_branch_ref_is_refused_and_nothing_is_written(self):
        for tip in ('trunk', 'HEAD', "refs/remotes/origin/x';touch pwned;'", 'refs/heads/trunk', 'refs/remotes/o/-x',
                    'refs/remotes/origin/a b', 'refs/remotes/origin/a\nb', ''):
            with self.subTest(tip=tip):
                run = self.install(tip=tip)
                self.assertEqual((run.returncode, self.hooks_path(), os.path.exists(self.hooks),
                                  os.path.exists(os.path.join(self.wt, 'pwned'))), (2, '', False, False))


    def test_a_branch_name_with_shell_syntax_is_quoted_in_the_stub_and_never_run(self):
        tip = "refs/remotes/origin/q';touch${IFS}pwned;'$(touch${IFS}pwned2)"
        run = self.install(tip=tip)
        hook = os.path.join(self.hooks, 'pre-push')
        ran = subprocess.run(['sh', hook], cwd=self.wt, env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((run.returncode, ran.returncode != 0, os.path.exists(os.path.join(self.wt, 'pwned')),
                          os.path.exists(os.path.join(self.wt, 'pwned2'))), (0, True, False, False), ran.stderr)


class RefuseTest(InstallTest):
    def test_a_hook_that_is_not_its_own_is_refused_and_left_as_it_is(self):
        os.makedirs(self.hooks)
        foreign = os.path.join(self.hooks, 'pre-push')
        with open(foreign, 'w') as handle:
            handle.write('#!/bin/sh\nexit 0\n')
        before = self.snapshot(self.hooks)
        run = self.install()
        self.assertEqual((run.returncode, self.snapshot(self.hooks), self.hooks_path(), 'pre-push' in run.stderr),
                         (1, before, '', True), run.stderr)

    def test_force_replaces_it_and_keeps_no_copy(self):
        os.makedirs(self.hooks)
        with open(os.path.join(self.hooks, 'pre-push'), 'w') as handle:
            handle.write('#!/bin/sh\nexit 0\n')
        run = self.install('--force')
        listing = sorted(os.listdir(self.hooks))
        with open(os.path.join(self.hooks, 'pre-push'), encoding='utf-8') as handle:
            text = handle.read()
        self.assertEqual((run.returncode, listing, '--phase pre-push' in text), (0, list(NAMES), True), run.stderr)
        self.assertEqual([name for name in os.listdir(self.tmp) if 'bak' in name or 'orig' in name], [])

    def test_its_own_older_stub_is_updated_without_force(self):
        self.install()
        path = os.path.join(self.hooks, 'pre-commit')
        with open(path) as handle:
            text = handle.read()
        with open(path, 'w') as handle:
            handle.write(text.replace('--phase pre-commit', '--phase pre-commit --old'))
        run = self.install()
        with open(path) as handle:
            self.assertEqual((run.returncode, '--old' in handle.read()), (0, False), run.stderr)

    def test_a_hook_that_is_a_link_is_refused_and_never_written_through(self):
        os.makedirs(self.hooks)
        target = os.path.join(self.tmp, 'precious')
        with open(target, 'w') as handle:
            handle.write('keep\n')
        os.symlink(target, os.path.join(self.hooks, 'commit-msg'))
        run = self.install()
        with open(target) as handle:
            self.assertEqual((run.returncode, handle.read()), (1, 'keep\n'), run.stderr)
        forced = self.install('--force')
        with open(target) as handle:
            self.assertEqual((forced.returncode, handle.read(), os.path.islink(os.path.join(self.hooks, 'commit-msg'))),
                             (0, 'keep\n', False), forced.stderr)

    def test_a_core_hooks_path_naming_another_folder_is_refused_without_force(self):
        self.git('config', 'core.hooksPath', '/somewhere/else')
        run = self.install()
        self.assertEqual((run.returncode, self.hooks_path(), os.path.exists(self.hooks)), (1, '/somewhere/else', False))
        forced = self.install('--force')
        self.assertEqual((forced.returncode, self.hooks_path()), (0, self.hooks))

    def test_a_foreign_hook_stops_the_whole_run_before_anything_is_written(self):
        os.makedirs(self.hooks)
        with open(os.path.join(self.hooks, 'pre-push'), 'w') as handle:
            handle.write('#!/bin/sh\n')
        self.install()
        self.assertEqual(sorted(os.listdir(self.hooks)), ['pre-push'])

    def test_a_worktree_that_is_not_a_repository_is_refused(self):
        run = subprocess.run([sys.executable, '-I', INSTALL, self.tmp, '--tip', TIP], env=self.env,
                             capture_output=True, text=True)
        self.assertEqual((run.returncode, os.path.exists(os.path.join(self.tmp, 'factory-hooks'))), (1, False))


class HooksFireTest(InstallTest):
    """A scratch project whose installed hooks fire the factory."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.install().returncode, 0)
        self.git('config', 'commit.gpgsign', 'false')

    def test_a_commit_message_the_profile_rejects_is_blocked_and_a_good_one_goes_through(self):
        with open(os.path.join(self.wt, 'f'), 'a') as handle:
            handle.write('x\n')
        self.git('add', '-A')
        bad = subprocess.run(['git', 'commit', '-q', '-m', 'whatever'], cwd=self.wt, env=self.env,
                             capture_output=True, text=True)
        before = self.git('rev-parse', 'HEAD')
        good = subprocess.run(['git', 'commit', '-q', '-m', 'feat(x): fine'], cwd=self.wt, env=self.env,
                              capture_output=True, text=True)
        self.assertEqual((bad.returncode != 0, 'gate subject failed' in bad.stderr, good.returncode,
                          self.git('rev-parse', 'HEAD') != before), (True, True, 0, True), bad.stderr + good.stderr)

    def test_a_pre_commit_gate_blocks_a_commit(self):
        tools = os.path.join(self.tmp, '.cache', 'factory')
        os.makedirs(tools)
        open(os.path.join(tools, 'wip'), 'w').close()
        with open(os.path.join(self.wt, 'f'), 'a') as handle:
            handle.write('x\n')
        self.git('add', '-A')
        run = subprocess.run(['git', 'commit', '-q', '-m', 'feat(x): fine'], cwd=self.wt, env=self.env,
                             capture_output=True, text=True)
        self.assertEqual((run.returncode != 0, 'gate no-wip failed' in run.stderr), (True, True), run.stderr)

    def test_a_failing_pre_push_gate_stops_the_push_and_a_passing_one_lets_it_go(self):
        self.commit('feat(x): one')
        stopped = subprocess.run(['git', 'push', '-q', 'origin', 'HEAD:refs/heads/topic'], cwd=self.wt, env=self.env,
                                 capture_output=True, text=True)
        remote_has = subprocess.run(['git', '-C', self.remote, 'rev-parse', '--verify', '-q', 'refs/heads/topic'],
                                    capture_output=True).returncode == 0
        open(os.path.join(self.tmp, 'push-ok'), 'w').close()
        sent = subprocess.run(['git', 'push', '-q', 'origin', 'HEAD:refs/heads/topic'], cwd=self.wt, env=self.env,
                              capture_output=True, text=True)
        self.assertEqual((stopped.returncode != 0, 'gate refuse-push failed' in stopped.stderr, remote_has,
                          sent.returncode), (True, True, False, 0), stopped.stderr + sent.stderr)

    def test_a_hook_whose_tip_does_not_resolve_stops_the_commit(self):
        self.git('update-ref', '-d', TIP)
        with open(os.path.join(self.wt, 'f'), 'a') as handle:
            handle.write('x\n')
        self.git('add', '-A')
        run = subprocess.run(['git', 'commit', '-q', '-m', 'feat(x): fine'], cwd=self.wt, env=self.env,
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)

    def test_the_hook_reads_the_committed_tip_not_the_working_tree_profile(self):
        with open(os.path.join(self.wt, 'factory.toml'), 'w') as handle:
            handle.write(self.profile())  # a working-tree copy with no gates must not switch the gates off
        self.git('add', '-A')
        run = subprocess.run(['git', 'commit', '-q', '-m', 'whatever'], cwd=self.wt, env=self.env,
                             capture_output=True, text=True)
        self.assertEqual((run.returncode != 0, 'gate subject failed' in run.stderr), (True, True), run.stderr)


if __name__ == '__main__':
    unittest.main()
