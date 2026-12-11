"""pipeline/skill.py: the icm-architect skill the factory carries, written into a project and checked there.

`install` writes `<icm.skill_dir>/icm-architect/` in a project's worktree from the factory's copy; `check` compares
the project's index with that copy. The source is verified against `pipeline/icm-architect.lock` before either.
Fixtures are git repositories under /tmp; a "factory" fixture is a copy of the script, the loader, the lock and the
skill, so the source can be damaged without touching this checkout. Run as
`python3 -B -m unittest discover -s pipeline -p 'test_skill.py'`.
"""
import filecmp
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FACTORY = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, 'skill.py')
SOURCE = os.path.join(FACTORY, '.agents', 'skills', 'icm-architect')
EXAMPLE = os.path.join(HERE, 'testdata', 'example-profile.toml')
KEY = 'skill_dir = ".agents/skills"'


def load():
    spec = importlib.util.spec_from_file_location('skill_under_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SkillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='skill.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.addCleanup(subprocess.run, ['chmod', '-R', 'u+rwx', self.tmp])  # runs first: a spec locks a folder
        self.root = self.repo('project')
        with open(EXAMPLE, encoding='utf-8') as handle:
            self.profile = handle.read()
        self.write('factory.toml', self.profile)
        self.base = self.commit('base')
        self.copy = os.path.join(self.root, '.agents', 'skills', 'icm-architect')

    def repo(self, name):
        root = os.path.join(self.tmp, name)
        os.makedirs(root)
        for args in (['init', '-q'], ['config', 'user.name', 'Synthetic Fixture'],
                     ['config', 'user.email', 'fixture@example.invalid'], ['config', 'commit.gpgsign', 'false']):
            subprocess.check_call(['git', *args], cwd=root)
        return root

    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.root, text=True).strip()

    def write(self, path, data, root=None):
        target = os.path.join(root or self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w', encoding='utf-8') as handle:
            handle.write(data)

    def commit(self, message='step', cwd=None):
        self.git('add', '-A', '-f', cwd=cwd)
        self.git('commit', '--allow-empty', '-qm', message, cwd=cwd)
        return self.git('rev-parse', 'HEAD', cwd=cwd)

    def run_skill(self, *args, script=SCRIPT):
        return subprocess.run([sys.executable, '-I', '-B', script, *args], capture_output=True, text=True, timeout=60)

    def install(self, script=SCRIPT, root=None):
        return self.run_skill('install', '--worktree', root or self.root, script=script)

    def check(self, base=None, root=None, script=SCRIPT, add=True):
        if add:
            self.git('add', '-A', '-f')
        return self.run_skill('check', '--base', base or self.base, '--worktree', root or self.root, script=script)

    def installed(self):
        self.install()
        return self.check()

    def problems(self, done):
        return (done.returncode, json.loads(done.stdout)['problems'])

    def factory(self):
        """A private factory: the script, the loader, the lock and the skill, committed; returns its skill.py."""
        root = self.repo('factory')
        for name in ('pipeline/skill.py', 'pipeline/profile.py', 'pipeline/icm-architect.lock'):
            os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
            shutil.copy(os.path.join(FACTORY, name), os.path.join(root, name))
        shutil.copytree(SOURCE, os.path.join(root, '.agents', 'skills', 'icm-architect'),
                        ignore=shutil.ignore_patterns('__pycache__'))
        self.commit('factory', cwd=root)
        return root, os.path.join(root, 'pipeline', 'skill.py')

    # ---- the source and its lock -----------------------------------------------------------------

    def test_the_lock_matches_the_folder_and_names_the_upstream_commit(self):
        module = load()
        with open(module.LOCK, encoding='utf-8') as handle:
            url, commit, digest = handle.read().split()
        self.assertEqual((url, len(commit), module.digest(module.tracked_source())),
                         ('https://github.com/RinDig/icm-architect', 40, digest))

    def test_every_source_file_is_a_plain_file_of_mode_644(self):
        self.assertEqual({mode for mode, _name in load().tracked_source()}, {'100644'})

    def test_a_source_with_a_changed_byte_stops_both_commands(self):
        root, script = self.factory()
        self.write('.agents/skills/icm-architect/SKILL.md', 'edited\n', root=root)
        got = (self.install(script=script), self.check(script=script))
        self.assertEqual([(d.returncode, 'lock' in d.stderr, d.stdout) for d in got], [(2, True, '')] * 2)

    def test_a_source_with_an_untracked_extra_stops_both_commands(self):
        root, script = self.factory()
        self.write('.agents/skills/icm-architect/scripts/__pycache__/x.pyc', 'x', root=root)
        got = (self.install(script=script), self.check(script=script))
        self.assertEqual([(d.returncode, 'x.pyc' in d.stderr) for d in got], [(2, True)] * 2)

    def test_a_lock_that_is_not_text_stops_the_command_without_a_traceback(self):
        root, script = self.factory()
        with open(os.path.join(root, 'pipeline', 'icm-architect.lock'), 'wb') as handle:
            handle.write(b'\xff')
        done = self.install(script=script)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (2, False))

    def test_a_private_factory_with_a_clean_source_installs(self):
        _root, script = self.factory()
        self.assertEqual(self.install(script=script).returncode, 0)

    # ---- install ---------------------------------------------------------------------------------

    def test_install_writes_every_file_of_the_source(self):
        done = self.install()
        same = [name for _mode, name in load().tracked_source()
                if filecmp.cmp(os.path.join(self.copy, name), os.path.join(SOURCE, name), shallow=False)]
        self.assertEqual((done.returncode, len(same), done.stdout.count('written ')), (0, 25, 25))

    def test_a_second_install_prints_only_ok(self):
        self.install()
        done = self.install()
        self.assertEqual({line.split()[0] for line in done.stdout.splitlines()}, {'ok'})

    def test_install_removes_a_file_the_source_lacks(self):
        self.install()
        self.write('.agents/skills/icm-architect/old/stale.md', 'stale\n')
        done = self.install()
        self.assertEqual(('removed old/stale.md' in done.stdout, os.path.exists(os.path.join(self.copy, 'old'))),
                         (True, False))

    def test_install_does_not_stage_anything(self):
        self.install()
        self.assertEqual(self.git('diff', '--cached', '--name-only'), '')

    def test_install_through_a_link_to_the_script_finds_the_source(self):
        link = os.path.join(self.tmp, 'cache', 'skill.py')
        os.makedirs(os.path.dirname(link))
        os.symlink(SCRIPT, link)
        self.assertEqual(self.install(script=link).returncode, 0)

    def refused(self, done, outside):
        return (done.returncode, done.stdout, sorted(os.listdir(outside)))

    def test_install_refuses_a_target_that_is_a_link(self):
        outside = os.path.join(self.tmp, 'outside')
        os.makedirs(outside)
        os.makedirs(os.path.dirname(self.copy))
        os.symlink(outside, self.copy)
        self.assertEqual(self.refused(self.install(), outside), (1, '', []))

    def test_install_refuses_a_parent_that_is_a_link(self):
        outside = os.path.join(self.tmp, 'outside')
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.root, '.agents'))
        self.assertEqual(self.refused(self.install(), outside), (1, '', []))

    def test_install_refuses_a_link_below_the_target_and_removes_nothing_outside(self):
        outside = os.path.join(self.tmp, 'outside')
        os.makedirs(outside)
        self.write('keep.md', 'keep\n', root=outside)
        self.install()
        shutil.rmtree(os.path.join(self.copy, 'references'))
        os.symlink(outside, os.path.join(self.copy, 'references'))
        self.assertEqual(self.refused(self.install(), outside), (1, '', ['keep.md']))

    def test_install_without_the_key_is_refused(self):
        self.write('factory.toml', self.profile.replace(KEY, 'skill_dir = ""'))
        done = self.install()
        self.assertEqual((done.returncode, 'icm.skill_dir' in done.stderr, os.path.exists(self.copy)), (1, True, False))

    def test_install_with_an_invalid_profile_is_refused(self):
        self.write('factory.toml', self.profile.replace(KEY, 'skill_dir = "../out"'))
        done = self.install()
        self.assertEqual((done.returncode, 'Traceback' in done.stderr, os.path.exists(self.copy)), (1, False, False))

    def test_a_write_error_part_way_exits_1_leaves_no_temporary_file_and_the_next_run_finishes(self):
        self.install()
        folder = os.path.join(self.copy, 'references')
        os.remove(os.path.join(folder, 'core.md'))
        os.chmod(folder, 0o500)
        failed = self.install()
        left = sorted(os.listdir(folder))
        os.chmod(folder, 0o700)
        again = self.install()
        self.assertEqual((failed.returncode, [n for n in left if n.startswith('.')], 'core.md' in left,
                          again.returncode, 'written references/core.md' in again.stdout), (1, [], False, 0, True))

    # ---- check -----------------------------------------------------------------------------------

    def test_check_passes_on_an_installed_and_staged_copy(self):
        self.assertEqual(self.problems(self.installed()), (0, []))

    def test_check_reports_the_number_of_files(self):
        self.assertEqual(json.loads(self.installed().stdout)['files'], 25)

    def test_check_fails_on_a_missing_file(self):
        self.install()
        os.remove(os.path.join(self.copy, 'LICENSE'))
        self.assertEqual(self.problems(self.check()), (1, ['LICENSE: missing']))

    def test_check_fails_on_a_changed_byte(self):
        self.install()
        self.write('.agents/skills/icm-architect/SKILL.md', 'mine\n')
        self.assertEqual(self.problems(self.check()), (1, ['SKILL.md: differs']))

    def test_check_fails_on_a_changed_mode(self):
        self.install()
        self.git('add', '-A', '-f')
        self.git('update-index', '--chmod=+x', '.agents/skills/icm-architect/scripts/links.py')
        self.assertEqual(self.problems(self.check(add=False)), (1, ['scripts/links.py: mode 100755, not 100644']))

    def test_check_fails_on_an_extra_tracked_file(self):
        self.install()
        self.write('.agents/skills/icm-architect/mine.md', 'mine\n')
        self.assertEqual(self.problems(self.check()), (1, ['mine.md: not in the skill']))

    def test_check_fails_on_an_unmerged_entry(self):
        self.install()
        self.git('add', '-A', '-f')
        entry = self.git('ls-files', '-s', '.agents/skills/icm-architect/LICENSE').split()
        self.git('update-index', '--force-remove', '.agents/skills/icm-architect/LICENSE')
        subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                       input='%s %s 2\t.agents/skills/icm-architect/LICENSE\n' % (entry[0], entry[1]))
        self.assertEqual(self.problems(self.check(add=False)), (1, ['LICENSE: unmerged']))

    def test_check_reads_the_index_not_the_folder(self):
        self.install()
        done = self.check(add=False)
        self.assertEqual((done.returncode, len(json.loads(done.stdout)['problems'])), (1, 25))

    def test_a_project_tracking_a_lock_of_its_own_is_still_judged_by_the_factory_s_source(self):
        self.install()
        self.write('.agents/skills/icm-architect/SKILL.md', 'tampered\n')
        self.write('pipeline/icm-architect.lock', 'https://example.invalid\n%s\n%s\n' % ('0' * 40, '0' * 64))
        self.assertEqual(self.problems(self.check())[0], 1)

    def test_check_without_the_key_at_the_base_cannot_be_made(self):
        self.write('factory.toml', self.profile.replace(KEY, 'skill_dir = ""'))
        base = self.commit('no key')
        done = self.check(base=base)
        self.assertEqual((done.returncode, 'icm.skill_dir' in done.stderr, done.stdout), (1, True, ''))

    def test_check_with_a_base_that_is_not_a_commit_cannot_be_made(self):
        done = self.check(base='0' * 40)
        self.assertEqual((done.returncode, done.stdout, 'Traceback' in done.stderr), (1, '', False))

    def test_a_bad_worktree_is_refused_before_a_bad_base(self):
        done = self.check(base='x', root=os.path.join(self.tmp, 'nowhere'))
        self.assertEqual((done.returncode, 'not a directory' in done.stderr), (2, True))

    def test_a_folder_below_the_top_level_is_refused(self):
        os.makedirs(os.path.join(self.root, 'sub'))
        self.assertEqual(self.check(root=os.path.join(self.root, 'sub')).returncode, 2)

    def test_check_writes_nothing(self):
        self.install()
        self.git('add', '-A', '-f')
        before = (self.git('status', '--porcelain'), self.git('ls-files', '-s'))
        self.check(add=False)
        self.assertEqual((self.git('status', '--porcelain'), self.git('ls-files', '-s')), before)

    def test_no_command_is_a_usage_error(self):
        self.assertEqual(self.run_skill().returncode, 2)


if __name__ == '__main__':
    unittest.main()
