"""profile.py and profile.sh on temporary repositories: the profile is read from the fetched commit and never from a
worktree, each refusal names what is wrong and exits 4, and the shell library evaluates only the loader's quoted
output. Every repository and home is temporary, every remote is a local folder and HOME is temporary, so nothing here
reaches GitHub or the real home."""
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from types import MappingProxyType
from unittest import mock

import profile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOADER = os.path.join(HERE, 'profile.py')
LIBRARY = os.path.join(HERE, 'profile.sh')
FIXTURE = os.path.join(HERE, 'testdata', 'blank-profile.toml')
EXAMPLE = os.path.join(HERE, 'testdata', 'example-profile.toml')
FIRST_PROJECT = 'flow' + 'state'  # the first project's name, built in two parts so this file never holds it
NEW_FILES = ('pipeline/profile.py', 'pipeline/profile.sh', 'pipeline/test_profile.py',
             'pipeline/testdata/blank-profile.toml')
# What no profile of this repository may name: the first project, the account that runs the tests (when the
# environment names one; an empty name is in every text), a home path, an evidence root another tool syncs.
# The account name is forbidden as a path part (/name/), not as a bare word: a CI account named `runner` would
# otherwise match the profile's own "runner has received a shutdown signal".
USER_NAME = os.environ.get('USER', '').lower()
NO_PROJECT = tuple(name for name in (FIRST_PROJECT, '/' + USER_NAME + '/' if USER_NAME else '',
                                     '/home/', 'dropbox') if name)
GIT = r'''#!/bin/bash
printf 'git %s\n' "$*" >> "$GIT_CALLS"
exec "$REAL_GIT" "$@"
'''
SOURCE_REF = 'refs/remotes/origin/trunk'
FAULTS = ('Could not resolve host', 'Temporary failure in name resolution', 'Connection timed out', 'Operation timed out',
          'Connection reset by peer', 'Network is unreachable', 'Failed to connect to')  # a fetch's network faults
DENIED = 'git@github.com: Permission denied (publickey).\nfatal: Could not read from remote repository.\n'
RACE = b"error: cannot lock ref 'refs/remotes/origin/trunk': is at 1111 but expected 2222"  # a fetch that lost the lock race
AGAIN = RACE.replace(b'1111', b'3333').replace(b'2222', b'4444')
FAULT = b'ssh: Could not resolve host github.com'
REFUSED_REFS = ('HEAD', 'refs/heads/trunk', 'v1', 'refs/tags/v1', 'origin/trunk', 'refs/remotes/origin',
                'refs/remotes/origin/', 'refs/remotes/origin/-x', 'refs/remotes/origin/a..b', '1234567', '',
                'refs/remotes/origin/trunk ', 'refs/remotes/origin/trunk^{commit}')


def fixture_text():
    with open(FIXTURE, encoding='utf-8') as handle:
        return handle.read()


def drop_line(text, prefix):
    """Remove the one fixture line that starts with prefix (its comment goes with it)."""
    lines = [line for line in text.splitlines(True) if not line.startswith(prefix)]
    assert len(lines) == len(text.splitlines(True)) - 1, prefix
    return ''.join(lines)


def git_env(home):
    """A hermetic git: no global or system config, no hooks, no signing, a fixed identity, a temporary HOME."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k != 'FACTORY_HOME'}
    env.update(HOME=home, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_COUNT='2',
               GIT_CONFIG_KEY_0='commit.gpgsign', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='core.hooksPath', GIT_CONFIG_VALUE_1='/dev/null',
               GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    return env


def write_exec(path, body):
    with open(path, 'w') as handle:
        handle.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class RepoTestCase(unittest.TestCase):
    """origin.git (bare) holds trunk with factory.toml; blank is a plain clone of it; bare.git is a bare clone with
    the linked worktree wt. A git wrapper on PATH logs every call the loader makes."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='profile-test.', dir='/tmp'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.calls = os.path.join(self.tmp, 'git-calls.log')
        self.user_home = os.path.join(self.tmp, 'home')  # HOME of every process run here
        os.mkdir(self.user_home)
        self.env = git_env(self.user_home)
        bindir = os.path.join(self.tmp, 'bin')
        os.mkdir(bindir)
        write_exec(os.path.join(bindir, 'git'), GIT)
        self.env.update(PATH=bindir + ':' + os.environ['PATH'], GIT_CALLS=self.calls, REAL_GIT=shutil.which('git'))
        self.origin = os.path.join(self.tmp, 'origin.git')
        self.seed = os.path.join(self.tmp, 'seed')
        self.blank = os.path.join(self.tmp, 'blank')
        self.bare = os.path.join(self.tmp, 'bare.git')
        self.wt = os.path.join(self.tmp, 'wt')
        self.git(self.tmp, 'init', '-q', '--bare', '-b', 'trunk', self.origin)
        self.git(self.tmp, 'init', '-q', '-b', 'trunk', 'seed')
        self.git(self.seed, 'remote', 'add', 'origin', self.origin)
        self.push(fixture_text())
        self.git(self.seed, 'tag', 'v1')
        self.git(self.tmp, 'clone', '-q', self.origin, 'blank')
        self.git(self.tmp, 'clone', '-q', '--bare', self.origin, 'bare.git')
        self.git(self.bare, 'config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/origin/*')
        self.git(self.bare, 'fetch', '-q', 'origin')
        self.git(self.bare, 'worktree', 'add', '-q', self.wt, 'trunk')
        self.tip = self.git(self.origin, 'rev-parse', 'refs/heads/trunk')

    def git(self, cwd, *args):
        """Run git through the test's hermetic environment; a non-zero exit raises."""
        command = ['git'] + (['-C', cwd] if cwd else []) + list(args)
        return subprocess.run(command, env=self.env, capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, message):
        self.git(self.seed, 'commit', '-q', '--allow-empty', '-m', message)

    def push(self, text, path='factory.toml'):
        """Put a profile (any bytes) at path in a new commit on seed's trunk and push it to origin."""
        target = os.path.join(self.seed, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w') as handle:
            handle.write(text)
        self.git(self.seed, 'add', '-A')
        self.commit('profile')
        self.git(self.seed, 'push', '-q', 'origin', 'trunk')
        self.tip = self.git(self.origin, 'rev-parse', 'refs/heads/trunk')
        return self.tip

    def make_home(self, home, ref=SOURCE_REF, path=None, gitignore=True):
        """Create (or reset) a home: mode 0700, a .gitignore holding * when asked, and source.toml."""
        os.makedirs(home, exist_ok=True)
        os.chmod(home, 0o700)
        star = os.path.join(home, '.gitignore')
        if gitignore:
            with open(star, 'w') as handle:
                handle.write('*\n')
        elif os.path.exists(star):
            os.unlink(star)
        self.write_source(home, ref, path)

    def write_source(self, home, ref, path=None, extra=''):
        lines = [] if ref is None else ['ref = %s' % json.dumps(ref)]
        if path is not None:
            lines.append('path = %s' % json.dumps(path))
        with open(os.path.join(home, 'source.toml'), 'w') as handle:
            handle.write('\n'.join(lines) + extra + '\n')

    def call_lines(self):
        with open(self.calls) as handle:
            return handle.read().splitlines()

    def clear_calls(self):
        open(self.calls, 'w').close()

    def unset_factory_home(self):
        """FACTORY_HOME unset for this test's own run; addCleanup restores the caller's value, so an in-process
        profile.load takes the default home and never one exported in the environment (git_env does the same for
        subprocesses)."""
        saved = os.environ.get('FACTORY_HOME')
        os.environ.pop('FACTORY_HOME', None)

        def restore():
            if saved is None:
                os.environ.pop('FACTORY_HOME', None)
            else:
                os.environ['FACTORY_HOME'] = saved
        self.addCleanup(restore)

    def loader(self, *args, home=None, worktree=None):
        """Run profile.py the way a script does; home sets FACTORY_HOME, worktree passes --worktree."""
        env = dict(self.env)
        if home is not None:
            env['FACTORY_HOME'] = home
        command = [sys.executable, '-I', LOADER, *args]
        if worktree is not None:
            command += ['--worktree', worktree]
        return subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)

    def shell(self, script, *args, home=None):
        env = dict(self.env)
        if home is not None:
            env['FACTORY_HOME'] = home
        return subprocess.run(['bash', '-c', script, 'bash', *args], env=env, capture_output=True, text=True,
                              timeout=60)

    def assertRefused(self, result, *words):
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.startswith('profile: '), result.stderr)
        for word in words:
            self.assertIn(word, result.stderr)


class LoadTest(RepoTestCase):
    """The profile read from the fetched commit of a plain checkout whose home is the default .factory."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.blank, '.factory')
        self.make_home(self.home)

    def load(self):
        return profile.load(self.blank, self.home)

    def loader(self, *args, home=None, worktree=None):
        return super().loader(*args, home=home, worktree=self.blank if worktree is None else worktree)

    def test_load_reads_the_profile_from_the_fetched_commit(self):
        loaded = self.load()
        self.assertEqual(loaded.commit, self.tip)
        self.assertEqual(loaded.sha256, hashlib.sha256(fixture_text().encode()).hexdigest())
        self.assertEqual((loaded.ref, loaded.path, loaded.home), (SOURCE_REF, 'factory.toml', self.home))
        self.assertEqual(loaded['name'], 'blank')
        self.assertEqual(loaded['repository.slug'], 'example/blank')
        self.assertEqual(loaded['checks.required'], ('unit',))
        self.assertEqual(loaded['commands.merge'], {})
        self.assertEqual(loaded['paths.keys'], '')  # the file says: the default
        self.assertEqual(loaded.keys, os.path.join(self.home, 'keys'))  # resolved, never empty

    def test_paths_with_a_tilde_resolve_under_the_home_of_the_process(self):
        with mock.patch.dict(os.environ, HOME=self.user_home):
            loaded = profile.load(self.blank, self.home)
        self.assertEqual(loaded['evidence.root'], os.path.join(self.user_home, 'factory', 'evidence'))
        self.assertEqual(loaded['paths.links'], os.path.join(self.user_home, '.cache', 'factory'))

    def test_the_loaded_profile_is_frozen(self):
        loaded = self.load()
        self.assertIsInstance(loaded.values, MappingProxyType)
        self.assertIsInstance(loaded['checks'], MappingProxyType)
        self.assertIsInstance(loaded['gates'], tuple)
        with self.assertRaises(TypeError):
            loaded['repository']['slug'] = 'other'
        with self.assertRaises(AttributeError):
            loaded.commit = 'other'

    def test_the_remote_branch_is_fetched_before_every_read(self):
        self.clear_calls()
        self.assertEqual(self.loader('check').returncode, 0)
        self.assertEqual(self.loader('env').returncode, 0)
        lines = self.call_lines()
        fetches = [i for i, line in enumerate(lines) if line.endswith(' fetch -q origin trunk')]
        resolves = [i for i, line in enumerate(lines) if ' rev-parse --verify ' in line]
        blobs = [i for i, line in enumerate(lines) if ' cat-file blob ' in line]
        self.assertEqual((len(fetches), len(resolves), len(blobs)), (2, 2, 2))
        self.assertLess(fetches[0], resolves[0])  # each read follows its own fetch
        self.assertLess(resolves[0], blobs[0])
        self.assertLess(blobs[0], fetches[1])
        self.assertLess(fetches[1], resolves[1])
        self.assertLess(resolves[1], blobs[1])
        common = os.path.join(self.blank, '.git')
        self.assertTrue(all(lines[i].startswith('git -C %s ' % common) for i in fetches), lines)

    def test_a_new_tip_on_the_remote_is_read_by_the_next_load(self):
        before = self.load().commit
        self.push(fixture_text().replace('name = "blank"', 'name = "blank2"'))
        loaded = self.load()
        self.assertNotEqual(loaded.commit, before)
        self.assertEqual((loaded.commit, loaded['name']), (self.tip, 'blank2'))

    def test_a_ref_moved_locally_is_put_back_by_the_fetch(self):
        self.push(fixture_text().replace('name = "blank"', 'name = "blank2"'))
        self.git(self.blank, 'fetch', '-q', 'origin')
        older = self.git(self.blank, 'rev-parse', SOURCE_REF + '^')
        self.git(self.blank, 'update-ref', SOURCE_REF, older)
        self.assertEqual(self.git(self.blank, 'rev-parse', SOURCE_REF), older)
        loaded = self.load()
        self.assertEqual(loaded.commit, self.tip)
        self.assertEqual(self.git(self.blank, 'rev-parse', SOURCE_REF), self.tip)
        self.assertEqual(loaded['name'], 'blank2')

    def failing(self, times, stderr):
        """Stand-in for profile.git: every fetch is counted in self.fetches; the first TIMES fail with STDERR, as git's,
        or raise STDERR when it is an exception (a fetch that cannot start). STDERR may also be a tuple of TIMES of
        those, one per failing fetch in order. Every other call runs for real."""
        real, self.fetches = profile.git, []

        def git(*args, **kwargs):
            if args[:1] == ('fetch',):
                self.fetches.append(args)
                if len(self.fetches) <= times:
                    one = stderr[len(self.fetches) - 1] if isinstance(stderr, tuple) else stderr
                    if isinstance(one, BaseException):
                        raise one
                    return subprocess.CompletedProcess(['git', *args], 128, b'', one)
            return real(*args, **kwargs)
        return git

    def test_a_fetch_network_fault_is_fetched_again_three_tries_at_most(self):
        """Two faults, for every fault text: the tip is read on the third fetch, after waits of 5 s then 20 s."""
        for text in FAULTS:
            with self.subTest(text=text), mock.patch.object(profile, 'git', self.failing(2, ('ssh: ' + text).encode())), \
                    mock.patch('time.sleep') as sleep:
                loaded = self.load()
            self.assertEqual((loaded.commit, len(self.fetches), [call.args for call in sleep.call_args_list]),
                             (self.tip, 3, [(5,), (20,)]))

    def test_three_fetch_faults_give_up_as_a_refusal_naming_the_ref_the_remote_and_the_fault(self):
        with mock.patch.object(profile, 'git', self.failing(3, b'ssh: Could not resolve host github.com\n'
                                                          b'fatal: Could not read from remote repository.')), \
                mock.patch('time.sleep') as sleep, self.assertRaises(profile.Refusal) as refused:
            self.load()
        self.assertEqual(str(refused.exception), 'fetch of refs/remotes/origin/trunk from origin failed in %s after 3 tries '
                         'on a network fault (ssh: Could not resolve host github.com): fatal: Could not read from remote '
                         'repository.; the profile was not read from the old ref; rerun the command'
                         % os.path.join(self.blank, '.git'))
        self.assertIs(type(refused.exception), profile.NetworkGaveUp)
        self.assertTrue(issubclass(profile.NetworkGaveUp, profile.Refusal))
        self.assertEqual((len(self.fetches), sleep.call_args_list, [line for line in self.call_lines() if ' cat-file ' in line]),
                         (3, [mock.call(5), mock.call(20)], []))

    def test_a_denial_or_no_fault_text_is_todays_refusal_after_one_fetch(self):
        """A denial text (with a fault text beside it too), empty stderr or bytes that are not text: one fetch, no wait."""
        fatal = 'fatal: Could not read from remote repository.'
        for stderr, last in ((DENIED.encode(), fatal), (b'Connection reset by peer\n' + DENIED.encode(), fatal), (b'', ''),
                             (b'\xff\xfe', '\ufffd\ufffd')):
            with self.subTest(stderr=stderr), mock.patch.object(profile, 'git', self.failing(1, stderr)), \
                    mock.patch('time.sleep') as sleep, self.assertRaises(profile.Refusal) as refused:
                self.load()
            self.assertIs(type(refused.exception), profile.Refusal)
            self.assertEqual(str(refused.exception), 'fetch of refs/remotes/origin/trunk from origin failed in %s: %s; '
                             'the profile was not read from the old ref' % (os.path.join(self.blank, '.git'), last))
            self.assertEqual((len(self.fetches), sleep.call_count), (1, 0))

    def test_a_fetch_that_cannot_start_is_the_os_error_after_one_call(self):
        """Only the fetch cannot start; every other git call runs: the fetch's own OSError comes out after that
        one fetch, with no wait and no refusal."""
        error = FileNotFoundError('git')
        with mock.patch.object(profile, 'git', self.failing(1, error)), mock.patch('time.sleep') as sleep, \
                self.assertRaises(OSError) as raised:
            self.load()
        self.assertIs(raised.exception, error)
        self.assertEqual((len(self.fetches), sleep.call_args_list), (1, []))

    def test_a_fetch_that_loses_the_lock_race_is_fetched_once_more_with_no_wait(self):
        with mock.patch.object(profile, 'git', self.failing(1, RACE)), mock.patch('time.sleep') as sleep:
            loaded = self.load()
        self.assertEqual((loaded.commit, len(self.fetches), sleep.call_count), (self.tip, 2, 0))

    def test_a_second_lost_race_or_another_lock_fault_is_todays_refusal_and_never_the_old_ref(self):
        lock = b"fatal: cannot lock ref 'refs/remotes/origin/trunk': Unable to create 'x.lock': File exists."
        for steps, fetches, last in (((RACE, AGAIN), 2, AGAIN.decode()), ((lock,), 1, lock.decode()),
                                     ((RACE + b'\n' + DENIED.encode(),), 1, 'fatal: Could not read from remote repository.'),
                                     ((b'fatal: is at 1111 but expected 2222',), 1, 'fatal: is at 1111 but expected 2222')):
            with self.subTest(steps=steps), mock.patch.object(profile, 'git', self.failing(len(steps), steps)), \
                    mock.patch('time.sleep') as sleep, self.assertRaises(profile.Refusal) as refused:
                self.clear_calls()
                self.load()
            self.assertIs(type(refused.exception), profile.Refusal)
            self.assertEqual(str(refused.exception), 'fetch of refs/remotes/origin/trunk from origin failed in %s: %s; '
                             'the profile was not read from the old ref' % (os.path.join(self.blank, '.git'), last))
            self.assertEqual((len(self.fetches), sleep.call_count, [x for x in self.call_lines() if ' cat-file ' in x]),
                             (fetches, 0, []))

    def test_the_lock_race_fetch_comes_on_top_of_the_three_network_tries(self):
        for steps, fetches, waits, result in (((FAULT, FAULT, RACE, AGAIN), 4, [5, 20], profile.Refusal),
                                              ((FAULT, FAULT, RACE, FAULT), 4, [5, 20], profile.NetworkGaveUp),
                                              ((RACE, FAULT, FAULT, FAULT), 4, [5, 20], profile.NetworkGaveUp),
                                              ((RACE, FAULT, AGAIN), 3, [5], profile.Refusal),
                                              ((FAULT, RACE), 3, [5], None)):
            with self.subTest(steps=steps), mock.patch.object(profile, 'git', self.failing(len(steps), steps)), \
                    mock.patch('time.sleep') as sleep:
                self.clear_calls()
                if result is None:
                    self.assertEqual(self.load().commit, self.tip)
                else:
                    with self.assertRaises(profile.Refusal) as refused:
                        self.load()
                    self.assertIs(type(refused.exception), result)
                    self.assertEqual([x for x in self.call_lines() if ' cat-file ' in x], [])
                    if result is profile.NetworkGaveUp:
                        self.assertIn('after 3 tries', str(refused.exception))
                self.assertEqual((len(self.fetches), [call.args[0] for call in sleep.call_args_list]), (fetches, waits))

    def test_an_extra_fetch_that_cannot_start_is_the_os_error_after_two_calls(self):
        error = FileNotFoundError('git')
        with mock.patch.object(profile, 'git', self.failing(2, (RACE, error))), mock.patch('time.sleep') as sleep, \
                self.assertRaises(OSError) as raised:
            self.load()
        self.assertIs(raised.exception, error)
        self.assertEqual((len(self.fetches), sleep.call_count), (2, 0))

    def test_a_failed_fetch_is_a_refusal_naming_the_ref_and_remote(self):
        self.git(self.blank, 'remote', 'set-url', 'origin', os.path.join(self.tmp, 'no-such-remote.git'))
        self.clear_calls()
        self.assertRefused(self.loader('check'), 'refs/remotes/origin/trunk', 'origin')
        self.assertEqual(sum(' fetch ' in line for line in self.call_lines()), 1)  # once: a missing path is a denial text
        self.assertFalse([line for line in self.call_lines() if ' cat-file ' in line])  # never the old ref

    def test_a_commit_id_ref_is_pinned_and_not_fetched(self):
        pinned = self.tip
        self.push(fixture_text().replace('name = "blank"', 'name = "blank2"'))
        self.write_source(self.home, pinned)
        loaded = self.load()
        self.assertEqual((loaded.commit, loaded['name'], loaded.ref), (pinned, 'blank', pinned))
        self.clear_calls()
        self.assertEqual(self.loader('check').returncode, 0)
        self.assertFalse([line for line in self.call_lines() if ' fetch ' in line])

    def test_a_ref_that_resolves_to_no_commit_is_a_refusal_naming_it(self):
        self.write_source(self.home, '0' * 39 + '1')
        self.assertRefused(self.loader('check'), '0' * 39 + '1', 'does not resolve')

    def test_the_path_key_names_the_profile_file(self):
        self.git(self.seed, 'rm', '-q', 'factory.toml')
        self.push(fixture_text(), path='config/factory.toml')
        self.write_source(self.home, SOURCE_REF, path='config/factory.toml')
        loaded = self.load()
        self.assertEqual((loaded.path, loaded.commit), ('config/factory.toml', self.tip))
        self.write_source(self.home, SOURCE_REF)
        self.assertRefused(self.loader('check'), 'has no factory.toml at')

    def test_the_worktree_copy_is_never_read(self):
        self.clear_calls()
        for other in (b'this is not toml [[[\x00',
                      fixture_text().replace('name = "blank"', 'name = "worktree"').encode()):
            with self.subTest(other=other[:20]):
                with open(os.path.join(self.blank, 'factory.toml'), 'wb') as handle:
                    handle.write(other)
                self.assertEqual(self.load()['name'], 'blank')  # the ref's values win
        os.unlink(os.path.join(self.blank, 'factory.toml'))
        loaded = self.load()
        self.assertEqual((loaded['name'], loaded.sha256),
                         ('blank', hashlib.sha256(fixture_text().encode()).hexdigest()))
        self.clear_calls()
        self.assertEqual(self.loader('check').returncode, 0)
        self.assertFalse([line for line in self.call_lines() if self.blank + '/factory.toml' in line])

    def test_the_worktree_copy_of_a_linked_worktree_is_never_read_either(self):
        with open(os.path.join(self.wt, 'factory.toml'), 'w') as handle:
            handle.write('name = "worktree"')
        home = os.path.join(self.bare, '.factory')
        self.make_home(home)
        loaded = profile.load(self.wt, home)
        self.assertEqual((loaded['name'], loaded.home), ('blank', home))

    def test_no_profile_at_the_ref_exits_four_naming_the_project_and_the_fix(self):
        self.git(self.seed, 'rm', '-q', 'factory.toml')
        self.commit('gone')
        self.git(self.seed, 'push', '-q', 'origin', 'trunk')
        tip = self.git(self.origin, 'rev-parse', 'trunk')
        self.assertRefused(self.loader('env'), 'blank has no factory.toml at %s' % tip, "project's own review",
                           'profile.py template')

    def test_a_directory_or_a_symlink_at_the_path_is_refused(self):
        self.git(self.seed, 'rm', '-q', 'factory.toml')
        os.mkdir(os.path.join(self.seed, 'factory.toml'))
        self.push('x', path='factory.toml/keep')
        self.assertRefused(self.loader('check'), 'blank has no regular file factory.toml at', '(a tree)')
        shutil.rmtree(os.path.join(self.seed, 'factory.toml'))
        os.symlink('name = "link"', os.path.join(self.seed, 'factory.toml'))
        self.git(self.seed, 'add', '-A')
        self.commit('link')
        self.git(self.seed, 'push', '-q', 'origin', 'trunk')
        self.assertRefused(self.loader('check'), 'no regular file factory.toml at', '(a symlink)')

    def test_a_profile_that_is_not_toml_is_refused_naming_the_path_and_the_commit(self):
        self.push('schema = [\n')
        self.assertRefused(self.loader('check'), 'factory.toml at %s is not valid TOML' % self.tip)

    def test_gates_and_commands_validate_and_reach_the_shell_as_arrays(self):
        gate = '''[[gates]]
name = "unit tests"
argv = ["make", "test"]
phase = "pre-push"
blocking = true
timeout = 600
when_paths = ["src/"]
output = "tail:4"
filter = "^(ok|FAIL)"
strip_colour = true
log = "unit.log"
on_timeout = "unit tests timed out (advisory)"
on_error = "unit tests errored (advisory)"
env = { FACTORY_X = "1" }
'''
        command = 'commit = { argv = ["git", "commit", "-F", "$FACTORY_MSG"], output = "quiet" }'
        self.push(fixture_text().replace('gates = []', gate).replace('commit = {}', command))
        loaded = self.load()
        self.assertEqual(loaded['gates'][0]['argv'], ('make', 'test'))
        self.assertEqual(loaded['gates'][0]['on_timeout'], 'unit tests timed out (advisory)')
        self.assertEqual(loaded['gates'][0]['env']['FACTORY_X'], '1')
        self.assertEqual(loaded['gates'][0]['filter'], '^(ok|FAIL)')
        self.assertEqual(loaded['commands']['commit']['output'], 'quiet')
        self.assertEqual(loaded['commands']['commit']['strip_colour'], False)
        self.assertEqual(loaded['commands']['merge'], {})
        result = self.loader('env')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("FACTORY_COMMANDS_COMMIT_ARGV=(git commit -F '$FACTORY_MSG')\n", result.stdout)
        self.assertIn('FACTORY_COMMANDS_COMMIT_OUTPUT=quiet\n', result.stdout)
        self.assertIn('FACTORY_COMMANDS_MERGE_ARGV=()\n', result.stdout)
        self.assertIn('FACTORY_CHECKS_REQUIRED=(unit)\n', result.stdout)
        self.assertIn('FACTORY_DOCS_COLUMNS=120\n', result.stdout)
        self.assertFalse([line for line in result.stdout.splitlines() if line.startswith('FACTORY_GATES')])

    def test_the_gates_and_commands_reach_gates_py_as_one_json_variable_and_the_interpreter_as_another(self):
        """gates.py reads the lists of tables from FACTORY_RUN_JSON (a shell array cannot be exported) and is run
        by FACTORY_PYTHON, the interpreter that read the profile."""
        gate = 'gates = [{ name = "u", argv = ["make", "$FACTORY_X"], phase = "precheck", blocking = false, ' \
               'env = { A = "b" } }]'
        command = 'merge = { argv = ["gh", "pr", "merge"], output = "tail:1" }'
        self.push(fixture_text().replace('gates = []', gate).replace('merge = {}', command))
        script = 'eval "$(python3 -I "$1" env --worktree "$2")" && printf "%s\\n%s" "$FACTORY_PYTHON" "$FACTORY_RUN_JSON"'
        result = self.shell(script, LOADER, self.blank, home=self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        python, _, text = result.stdout.partition('\n')
        found = json.loads(text)
        self.assertEqual((os.path.isabs(python), found['gates'][0]['argv'], found['gates'][0]['env'],
                          found['gates'][0]['phase'], found['commands']['merge']['output'],
                          found['commands']['commit']),
                         (True, ['make', '$FACTORY_X'], {'A': 'b'}, 'precheck', 'tail:1', {}))

    def test_the_interpreter_is_the_one_that_ran_the_loader(self):
        result = self.loader('env', worktree=self.blank, home=self.home)
        self.assertIn('FACTORY_PYTHON=%s\n' % shlex.quote(sys.executable), result.stdout)

    def test_gates_and_commands_too_large_for_one_environment_variable_are_refused(self):
        words = ', '.join('"%s"' % ('x' * 1000) for _ in range(130))
        gate = 'gates = [{ name = "u", argv = [%s], phase = "precheck", blocking = false }]' % words
        self.push(fixture_text().replace('gates = []', gate))
        self.assertRefused(self.loader('env', worktree=self.blank, home=self.home), 'FACTORY_RUN_JSON')

    def test_the_keys_a_full_profile_sets_beyond_the_blanks_reach_the_shell(self):
        self.push(fixture_text().replace('push = {}', 'push = { argv = ["git", "push", "$FACTORY_BRANCH"], output = "quiet" }'))
        result = self.loader('env')
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in ("FACTORY_EVIDENCE_PLAN_VALIDATOR=validate_plan.py\n", 'FACTORY_EVIDENCE_PLAN_INDEX=PLAN-INDEX.md\n',
                     "FACTORY_EVIDENCE_PACKETS_HEADING='## 9. '\n", "FACTORY_COMMANDS_PUSH_ARGV=(git push '$FACTORY_BRANCH')\n",
                     'FACTORY_COMMANDS_PUSH_OUTPUT=quiet\n', 'FACTORY_COMMANDS_RELEASE_DRY_RUN_ARGV=()\n',
                     'FACTORY_REVIEW_THINKING=high\n'):
            self.assertIn(line, result.stdout)

    def test_integers_reach_the_shell_as_numbers_not_booleans(self):
        self.push(fixture_text().replace('review_timeout = 1500', 'review_timeout = 1'))  # 1 is not true
        self.assertEqual(self.load()['review']['review_timeout'], 1)
        self.assertEqual(self.loader('env').stdout.count('FACTORY_REVIEW_REVIEW_TIMEOUT=1\n'), 1)

    def test_a_home_that_is_a_file_is_refused(self):
        shutil.rmtree(self.home)
        with open(self.home, 'w') as handle:
            handle.write('not a folder')
        self.assertRefused(self.loader('check'), 'not a folder')

    def test_keys_at_0755_are_refused_naming_the_folder_and_the_mode(self):
        keys = os.path.join(self.home, 'keys')
        os.mkdir(keys)
        os.chmod(keys, 0o755)
        self.assertRefused(self.loader('check'), keys, '0755', 'chmod 700')
        with self.assertRaisesRegex(profile.Refusal, 'chmod 700'):
            self.load()
        os.chmod(keys, 0o700)
        self.assertEqual(self.load().keys, keys)

    def test_a_missing_keys_folder_loads_and_check_says_so(self):
        self.assertEqual(self.load().keys, os.path.join(self.home, 'keys'))
        self.assertIn('keys: %s (missing)' % os.path.join(self.home, 'keys'), self.loader('check').stdout)

    def test_a_keys_file_instead_of_a_folder_is_refused(self):
        with open(os.path.join(self.home, 'keys'), 'w') as handle:
            handle.write('not a folder')
        self.assertRefused(self.loader('check'), 'keys', 'not a folder')

    def test_paths_keys_must_be_outside_every_worktree(self):
        inside = os.path.join(self.blank, 'keys')
        self.push(fixture_text().replace('keys = ""', 'keys = %s' % json.dumps(inside)))
        self.assertRefused(self.loader('check'), 'paths.keys', 'inside the worktree', self.blank)
        elsewhere = os.path.join(self.tmp, 'elsewhere', 'keys')
        os.makedirs(elsewhere)
        os.chmod(elsewhere, 0o700)
        self.push(fixture_text().replace('keys = ""', 'keys = %s' % json.dumps(elsewhere)))
        self.assertEqual(self.load().keys, elsewhere)
        os.chmod(elsewhere, 0o755)
        self.assertRefused(self.loader('check'), elsewhere, '0755')


class SourceTest(RepoTestCase):
    """source.toml: two keys, and the ref forms that are refused before any fetch."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.blank, '.factory')
        self.make_home(self.home)

    def test_head_branch_tag_and_relative_refs_are_refused(self):
        for ref in REFUSED_REFS:
            with self.subTest(ref=ref):
                self.write_source(self.home, ref)
                self.clear_calls()
                self.assertRefused(self.loader('env', worktree=self.blank), 'ref %r is refused' % ref, 'refs/remotes/<remote>/<branch>')
                self.assertFalse([line for line in self.call_lines() if ' fetch ' in line])

    def test_an_unknown_key_in_source_toml_is_refused(self):
        self.write_source(self.home, SOURCE_REF, extra='\nextra = 1')
        self.assertRefused(self.loader('env', worktree=self.blank), 'source.toml', "unknown key 'extra'")

    def test_a_missing_ref_in_source_toml_is_refused(self):
        self.write_source(self.home, None, path='factory.toml')
        self.assertRefused(self.loader('env', worktree=self.blank), 'source.toml', "missing key 'ref'")

    def test_a_wrong_type_in_source_toml_is_refused(self):
        with open(os.path.join(self.home, 'source.toml'), 'w') as handle:
            handle.write('ref = ["refs/remotes/origin/trunk"]\n')
        self.assertRefused(self.loader('env', worktree=self.blank), 'source.toml', 'ref')

    def test_source_toml_that_is_not_toml_is_refused(self):
        with open(os.path.join(self.home, 'source.toml'), 'w') as handle:
            handle.write('ref = [\n')
        self.assertRefused(self.loader('env', worktree=self.blank), 'source.toml is not valid TOML')

    def test_paths_leaving_the_repository_are_refused(self):
        for path in ('../x', '/x', 'a/../../b', './x', '', 'a/../b', 'a//b', 'a b.toml'):
            with self.subTest(path=path):
                self.write_source(self.home, SOURCE_REF, path=path)
                self.assertRefused(self.loader('env', worktree=self.blank), 'path %r is refused' % path)


class SchemaTest(RepoTestCase):
    """Every schema refusal names the key, from a file (--file) and from a ref alike."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, 'home', 'project', '.factory')
        self.make_home(self.home)

    def check_file(self, text):
        path = os.path.join(self.tmp, 'candidate.toml')
        with open(path, 'w') as handle:
            handle.write(text)
        return self.loader('check', '--file', path, home=self.home)

    def refused(self, text, *words):
        result = self.check_file(text)
        self.assertRefused(result, *words)
        return result

    def test_the_fixture_is_a_valid_profile(self):
        result = self.check_file(fixture_text())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(hashlib.sha256(fixture_text().encode()).hexdigest(), result.stdout)

    def test_an_unknown_key_is_refused_by_name(self):
        self.refused(fixture_text().replace('schema = "factory-profile-v1"', 'schema = "factory-profile-v1"\nextra = 1'),
                     "unknown key 'extra'")
        self.refused(fixture_text().replace('slug = "example/blank"', 'slug = "example/blank"\nextra = 1'),
                     "unknown key 'repository.extra'")
        gate = 'gates = [{ name = "x", argv = [], phase = "precheck", blocking = true, extra = 1 }]'
        self.refused(fixture_text().replace('gates = []', gate), "unknown key 'gates[0].extra'")

    def test_a_missing_key_is_refused_by_name(self):
        self.refused(drop_line(fixture_text(), 'slug = '), "missing key 'repository.slug'")
        self.refused(drop_line(fixture_text(), 'publisher = '), "missing key 'services.publisher'")
        self.refused(drop_line(fixture_text(), 'plan_validator = '), "missing key 'evidence.plan_validator'")

    def test_a_bad_dispatch_key_is_refused_by_name(self):
        self.refused(fixture_text() + '\n[dispatch]\nstall_minutes = "soon"\n', 'dispatch.stall_minutes')
        self.refused(fixture_text() + '\n[dispatch]\nretries = 0\n', 'dispatch.retries')

    def test_the_keys_a_full_profile_sets_beyond_the_blanks_are_required_and_typed(self):
        """plan_validator, plan_index and packets_heading (evidence); push and release_dry_run (commands); thinking,
        bot_reviewer and bot_intro (review): each is required, and a wrong type is refused naming it."""
        for prefix, key in (('plan_index = ', 'evidence.plan_index'), ('packets_heading = ', 'evidence.packets_heading'),
                            ('push = {}', 'commands.push'), ('release_dry_run = {}', 'commands.release_dry_run'),
                            ('thinking = ', 'review.thinking'), ('bot_reviewer = ', 'review.bot_reviewer'),
                            ('bot_intro = ', 'review.bot_intro')):
            with self.subTest(key=key):
                self.refused(drop_line(fixture_text(), prefix), "missing key '%s'" % key)
        self.refused(fixture_text().replace('thinking = "high"', 'thinking = 1'), 'review.thinking')
        self.refused(fixture_text().replace('push = {}', 'push = { output = "quiet" }'), 'commands.push.argv')
        self.refused(fixture_text().replace('release_dry_run = {}', 'release_dry_run = 1'), 'commands.release_dry_run')
        self.refused(fixture_text().replace('plan_validator = "validate_plan.py"', 'plan_validator = "../x"'),
                     'evidence.plan_validator')

    def test_every_error_is_named_not_only_the_first(self):
        text = drop_line(fixture_text(), 'slug = ').replace('schema = "factory-profile-v1"',
                                                            'schema = "factory-profile-v1"\nextra = 1')
        self.refused(text, "missing key 'repository.slug'", "unknown key 'extra'")

    def test_a_wrong_type_is_refused_naming_the_key(self):
        self.refused(fixture_text().replace('columns = 120', 'columns = "120"'), 'docs.columns')
        self.refused(fixture_text().replace('required = ["unit"]', 'required = "unit"'), 'checks.required')
        self.refused(fixture_text().replace('plan_reviewers = ["plan-reviewer", "QA-Engineer"]', 'plan_reviewers = [1]'),
                     'review.plan_reviewers')
        self.refused(fixture_text().replace('gates = []', 'gates = {}'), 'gates')
        self.refused(fixture_text().replace('review_timeout = 1500', 'review_timeout = true'), 'review.review_timeout')
        self.refused(fixture_text().replace('links = "~/.cache/factory"', 'links = 1'), 'paths.links')

    def source_text(self, **keys):
        """The fixture with the three optional work-model command keys set as given (a TOML list each)."""
        text = fixture_text()
        for key in ('packet_ids', 'load_packet', 'check_approval'):
            text = drop_line(text, key + ' = ')
        extra = ''.join('%s = %s\n' % (key, value) for key, value in keys.items())
        return text.replace('[source]\n', '[source]\n' + extra)

    def test_the_work_model_commands_are_optional_and_default_to_empty(self):
        result = self.check_file(self.source_text())
        self.assertEqual(result.returncode, 0, result.stderr)
        import tomllib
        values = profile.validate(tomllib.loads(self.source_text()), profile.SCHEMA)['source']
        self.assertEqual([values['packet_ids'], values['load_packet'], values['check_approval']], [(), (), ()])

    def test_the_three_work_model_commands_load_as_argv_tuples(self):
        import tomllib
        text = self.source_text(packet_ids='["scripts/w.py", "ids", "## 9."]', load_packet='["scripts/w.py", "load"]',
                                check_approval='["scripts/w.py", "check"]')
        self.assertEqual(self.check_file(text).returncode, 0)
        values = profile.validate(tomllib.loads(text), profile.SCHEMA)['source']
        self.assertEqual(values['packet_ids'], ('scripts/w.py', 'ids', '## 9.'))

    def test_a_work_model_command_whose_first_item_is_not_a_relative_python_file_is_refused(self):
        for bad in ('"scripts/w.py"', '[]', '[1]', '["/abs/w.py"]', '["../w.py"]', '["scripts/../w.py"]',
                    '["scripts/w.sh"]', '["./w.py"]', '[""]', '["scripts/w.py", 1]'):
            with self.subTest(value=bad):
                text = self.source_text(packet_ids=bad, load_packet='["w.py"]', check_approval='["w.py"]')
                result = self.refused(text, 'source.packet_ids')
                self.assertNotIn('unknown key', result.stderr)

    def test_a_work_model_argument_holding_a_nul_is_refused(self):
        text = self.source_text(packet_ids='["scripts/w.py", "a\\u0000b"]', load_packet='["w.py"]',
                                check_approval='["w.py"]')
        self.refused(text, 'source.packet_ids[1]', 'NUL')

    def test_a_profile_that_sets_some_work_model_commands_and_not_all_is_refused(self):
        text = self.source_text(packet_ids='["scripts/w.py"]')
        self.refused(text, 'source.packet_ids, source.load_packet and source.check_approval', 'all three or none')

    def test_the_work_model_commands_reach_the_shell_as_arrays(self):
        import tomllib
        values = profile.validate(tomllib.loads(self.source_text(
            packet_ids='["a.py", "x y"]', load_packet='["a.py"]', check_approval='["a.py"]')), profile.SCHEMA)
        lines = profile.assignments(profile.Profile(
            home='h', common='c', root='r', layout='l', ref='r', remote='o', branch='b', path='p', commit='x',
            sha256='y', keys='k', values=profile.freeze(values)))
        self.assertIn("FACTORY_SOURCE_PACKET_IDS=(a.py 'x y')", lines)

    def test_a_wrong_schema_is_refused(self):
        self.refused(fixture_text().replace('schema = "factory-profile-v1"', 'schema = "factory-profile-v2"'), 'schema')

    def test_an_unsafe_slug_or_branch_is_refused(self):
        for slug in ('example / blank', '--example/blank', 'example', 'example/', 'Example/../blank', 'a\\b/c'):
            with self.subTest(slug=slug):
                self.refused(fixture_text().replace('slug = "example/blank"', 'slug = %s' % json.dumps(slug)),
                             'repository.slug')
        for branch in ('-trunk', 'a..b', 'a b', 'trunk/', 'a.lock', 'trunk//x', 'a~b', 'a^b'):
            with self.subTest(branch=branch):
                self.refused(fixture_text().replace('integration_branch = "trunk"',
                                                    'integration_branch = %s' % json.dumps(branch)),
                             'repository.integration_branch')

    def test_a_path_leaving_its_root_is_refused(self):
        for value in ('"../elsewhere"', '"/absolute"', '"Metadata/../attempts"', '""'):
            with self.subTest(value=value):
                self.refused(fixture_text().replace('attempts = "Metadata/attempts"', 'attempts = %s' % value),
                             'evidence.attempts')
        self.refused(fixture_text().replace('tree = "blank"', 'tree = "/blank"'), 'evidence.tree')
        self.refused(fixture_text().replace('required_reads = []', 'required_reads = ["/../x"]'),
                     'evidence.required_reads')
        self.refused(fixture_text().replace('links = "~/.cache/factory"', 'links = "factory"'), 'paths.links')
        self.refused(fixture_text().replace('keys = ""', 'keys = "keys"'), 'paths.keys')

    def test_a_bad_regex_or_enum_is_refused(self):
        self.refused(fixture_text().replace("ref_pattern = 'local:/blank/.*\\.json$'", "ref_pattern = '('"),
                     'evidence.ref_pattern')
        gate = 'gates = [{ name = "x", argv = [], phase = "pre-mid", blocking = true, output = "middle" }]'
        self.refused(fixture_text().replace('gates = []', gate), 'gates[0].phase', 'gates[0].output')
        self.refused(fixture_text().replace('commit = {}', 'commit = { output = "quiet" }'), 'commands.commit.argv')
        self.refused(fixture_text().replace('records_env = "BLANK_ADMISSION_RECORDS"', 'records_env = "lower"'),
                     'commands.records_env')

    def test_the_same_refusal_comes_from_a_ref(self):
        self.push(drop_line(fixture_text(), 'slug = '))
        self.assertRefused(self.loader('check', worktree=self.blank, home=self.home), "missing key 'repository.slug'",
                           'factory.toml at')

    def test_a_worktree_that_is_not_a_git_directory_is_refused(self):
        nowhere = os.path.join(self.tmp, 'not-a-repository')
        self.assertRefused(self.loader('check', worktree=nowhere), nowhere, 'not a git worktree')


class HomeTest(RepoTestCase):
    """Where the home is, in both layouts, and how it stays out of the project's git."""

    def test_home_prints_the_default_home_of_a_plain_checkout(self):
        result = self.loader('home', worktree=self.blank)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, os.path.join(self.blank, '.factory')))

    def test_home_prints_the_default_home_of_a_bare_repository_with_worktrees(self):
        result = self.loader('home', worktree=self.wt)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, os.path.join(self.bare, '.factory')))

    def test_factory_home_wins_over_the_worktree_and_stands_alone(self):
        self.assertEqual(self.loader('home', worktree=self.blank, home=self.user_home).stdout.strip(), self.user_home)
        self.assertEqual(self.loader('home', home=self.user_home).stdout.strip(), self.user_home)

    def test_the_home_flag_wins_over_factory_home(self):
        other = os.path.join(self.tmp, 'other')
        result = self.loader('home', '--home', other, worktree=self.blank, home=self.user_home)
        self.assertEqual(result.stdout.strip(), os.path.realpath(other))

    def test_no_home_at_all_exits_four_naming_both_ways(self):
        self.assertRefused(self.loader('home'), '--worktree', 'FACTORY_HOME', 'install.sh --project')

    def test_no_home_exits_four_naming_the_fix(self):
        result = self.loader('env', worktree=self.blank)
        self.assertRefused(result, 'no home %s' % os.path.join(self.blank, '.factory'), 'install.sh --project',
                           self.blank)

    def test_no_source_toml_exits_four_naming_it(self):
        home = os.path.join(self.blank, '.factory')
        self.make_home(home)
        os.unlink(os.path.join(home, 'source.toml'))
        self.assertRefused(self.loader('check', worktree=self.blank), 'source.toml', 'refs/remotes/<remote>/<branch>')

    def test_a_plain_checkout_home_is_ignored_and_untracked(self):
        self.unset_factory_home()
        home = os.path.join(self.blank, '.factory')
        self.make_home(home)
        self.assertEqual(self.git(self.blank, 'status', '--porcelain'), '')
        loaded = profile.load(self.blank)
        self.assertEqual((loaded.home, loaded.commit), (home, self.tip))
        self.assertEqual(self.loader('check', worktree=self.blank).returncode, 0)

    def test_a_bare_repository_home_is_inside_no_worktree_and_holds_a_star(self):
        self.unset_factory_home()
        home = os.path.join(self.bare, '.factory')
        self.make_home(home)
        self.assertEqual(profile.load(self.wt).commit, self.tip)
        self.make_home(home, gitignore=False)
        with self.assertRaisesRegex(profile.Refusal, 'gitignore holding'):
            profile.load(self.wt)
        inside = os.path.join(self.wt, '.factory')
        self.make_home(inside)
        with self.assertRaisesRegex(profile.Refusal, 'inside the worktree'):
            profile.load(self.wt, inside)

    def test_an_unignored_home_is_refused_in_a_plain_checkout(self):
        self.unset_factory_home()
        home = os.path.join(self.blank, '.factory')
        self.make_home(home, gitignore=False)
        with self.assertRaisesRegex(profile.Refusal, 'not ignored'):
            profile.load(self.blank)
        with open(os.path.join(self.blank, '.git', 'info', 'exclude'), 'a') as handle:  # any ignore will do
            handle.write('/.factory\n')
        self.assertEqual(profile.load(self.blank).commit, self.tip)

    def test_a_tracked_home_is_refused(self):
        self.unset_factory_home()
        home = os.path.join(self.blank, '.factory')
        self.make_home(home)
        self.git(self.blank, 'add', '-f', '.factory/source.toml')
        self.git(self.blank, 'commit', '-q', '-m', 'oops')
        with self.assertRaisesRegex(profile.Refusal, r'tracked files \(\.factory/source\.toml\)'):
            profile.load(self.blank)

    def test_a_home_without_a_worktree_needs_a_repository_beside_it(self):
        lonely = os.path.join(self.tmp, 'lonely', '.factory')
        self.make_home(lonely)
        with self.assertRaisesRegex(profile.Refusal, '--worktree'):
            profile.load(None, lonely)
        home = os.path.join(self.bare, '.factory')
        self.make_home(home)
        self.assertEqual(profile.load(None, home).commit, self.tip)  # the services' case

    def test_a_home_path_holding_whitespace_or_a_colon_is_refused_naming_the_characters(self):
        """FACTORY_HOME and --home alike, with a worktree and without: the scripts pass the home as one word and put
        its venv on PATH, so a home whose path holds whitespace or ':' is refused by every command before anything in
        it is read."""
        for name, character in (('with space', ' '), ('with:colon', ':')):
            with self.subTest(home=name):
                home = os.path.join(self.tmp, 'homes', name)
                self.make_home(home)
                self.assertRefused(self.loader('home', worktree=self.blank, home=home), 'home %s' % home,
                                   'holds %r' % character, "neither whitespace nor ':'", 'FACTORY_HOME')
                for result in (self.loader('env', worktree=self.blank, home=home),
                               self.loader('home', '--home', home, worktree=self.blank),
                               self.loader('home', home=home)):
                    self.assertRefused(result, 'holds %r' % character)
                with self.assertRaisesRegex(profile.Refusal, re.escape('holds %r' % character)):
                    profile.home_path(self.blank, home)
                with self.assertRaisesRegex(profile.Refusal, re.escape('holds %r' % character)):
                    profile.locate(self.blank, home)

    def test_a_project_in_a_path_holding_a_space_is_refused_naming_its_default_home(self):
        """The default home takes the project's path: a checkout under a path with a space in it is refused, naming the
        home that would be made and the fix, and nothing is made."""
        self.unset_factory_home()
        spaced = os.path.join(self.tmp, 'with space')
        self.git(self.tmp, 'clone', '-q', self.origin, spaced)
        home = os.path.join(spaced, '.factory')
        self.assertRefused(self.loader('home', worktree=spaced), 'home %s' % home, "holds ' '", 'move the project')
        with self.assertRaisesRegex(profile.Refusal, re.escape("holds '")):
            profile.load(spaced)
        self.assertFalse(os.path.exists(home))

    def test_a_factory_home_of_another_repository_is_refused_naming_both_even_when_its_ref_resolves(self):
        """The bare clone's home, complete and with a ref that resolves in the plain clone as well (both hold origin's
        trunk), is refused from the plain clone's working folder: two repositories are two projects, and one's keys
        must not sign for the other. From its own worktree the same home loads."""
        home = os.path.join(self.bare, '.factory')
        self.make_home(home)
        for command in (self.loader('home', worktree=self.blank, home=home),
                        self.loader('env', worktree=self.blank, home=home)):
            self.assertRefused(command, 'home %s' % home, 'belongs to the repository %s' % self.bare,
                               "not to the working folder's (%s)" % self.blank, 'unset FACTORY_HOME')
        with self.assertRaisesRegex(profile.Refusal, 'belongs to the repository %s' % re.escape(self.bare)):
            profile.load(self.blank, home)
        self.assertEqual(profile.load(self.wt, home).commit, self.tip)
        self.assertEqual(self.loader('env', home=home).returncode, 0)  # a service: the home beside its own repository


class CliTest(RepoTestCase):
    """env, check, check --home-only, check --file and template."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, 'home', 'project', '.factory')
        self.make_home(self.home)
        self.sha = hashlib.sha256(fixture_text().encode()).hexdigest()

    def test_env_prints_the_commit_and_the_sha256_among_quoted_assignments(self):
        result = self.loader('env', worktree=self.blank, home=self.home)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        lines = result.stdout.splitlines()
        self.assertIn('FACTORY_PROFILE_COMMIT=%s' % self.tip, lines)
        self.assertIn('FACTORY_PROFILE_SHA256=%s' % self.sha, lines)
        self.assertIn('FACTORY_HOME=%s' % self.home, lines)
        self.assertIn('FACTORY_PATHS_KEYS=%s/keys' % self.home, lines)
        self.assertTrue(all(line.startswith('FACTORY_') and '=' in line for line in lines), lines[:3])
        names = [line.split('=', 1)[0] for line in lines]
        self.assertEqual(len(names), len(set(names)))

    def test_check_prints_the_commit_the_sha256_and_the_resolved_paths(self):
        result = self.loader('check', worktree=self.blank, home=self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        for word in (self.tip, self.sha, self.home, self.home + '/keys', self.user_home + '/factory/evidence',
                     'fetched'):
            self.assertIn(word, result.stdout)

    def test_check_home_only_reads_no_profile(self):
        self.git(self.seed, 'rm', '-q', 'factory.toml')
        self.commit('gone')
        self.git(self.seed, 'push', '-q', 'origin', 'trunk')
        self.clear_calls()
        result = self.loader('check', '--home-only', worktree=self.blank, home=self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.git(self.origin, 'rev-parse', 'trunk'), result.stdout)
        self.assertFalse([line for line in self.call_lines() if ' cat-file ' in line or ' ls-tree ' in line])
        os.mkdir(os.path.join(self.home, 'keys'))
        os.chmod(os.path.join(self.home, 'keys'), 0o755)
        self.assertRefused(self.loader('check', '--home-only', worktree=self.blank, home=self.home), 'keys', '0755')

    def test_check_home_only_still_refuses_a_branch_head_ref(self):
        self.write_source(self.home, 'refs/heads/trunk')
        self.assertRefused(self.loader('check', '--home-only', worktree=self.blank, home=self.home), 'refs/heads/trunk', 'refused')

    def test_check_file_needs_neither_home_nor_repository(self):
        result = self.loader('check', '--file', FIXTURE)
        self.assertEqual((result.returncode, result.stderr.strip()), (0, ''))
        self.assertIn(self.sha, result.stdout)
        bad = os.path.join(self.tmp, 'bad.toml')
        with open(bad, 'w') as handle:
            handle.write('schema = "nope"\n')
        self.assertRefused(self.loader('check', '--file', bad), 'schema')

    def test_template_prints_the_fixture_and_the_fixture_holds_no_project_name(self):
        result = self.loader('template')
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout, fixture_text())
        text = fixture_text().lower()
        for forbidden in NO_PROJECT:
            self.assertNotIn(forbidden, text)
        self.assertEqual(self.loader('check', '--file', FIXTURE).returncode, 0)

    def test_the_example_profile_is_valid_as_it_is_and_names_no_project(self):
        """The worked example the stub harness installs (pipeline/testdata/example-profile.toml, the profile of the
        fixture project of the pipeline/test_*_sh.py specs): the loader accepts the file as it is, and it names no
        real project, home path, sync folder or account, as the blank one names none."""
        result = self.loader('check', '--file', EXAMPLE)
        with open(EXAMPLE, 'rb') as handle:
            blob = handle.read()
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        self.assertEqual(result.stdout, '%s: valid factory-profile-v1 profile, sha256 %s\n'
                         % (EXAMPLE, hashlib.sha256(blob).hexdigest()))
        text = blob.decode('utf-8').lower()
        for forbidden in NO_PROJECT:
            self.assertNotIn(forbidden, text)

    def test_a_usage_error_exits_two(self):
        self.assertEqual(self.loader().returncode, 2)
        self.assertEqual(self.loader('check', '--file').returncode, 2)


class ShellTest(RepoTestCase):
    """profile.sh: factory_load WORKTREE evaluates only the loader's output."""

    home_env = 'FACTORY_HOME=$1; export FACTORY_HOME\n. "$2"\n'

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, 'home', 'project', '.factory')
        self.make_home(self.home)

    def test_factory_load_exports_the_profile_as_shell_variables(self):
        script = self.home_env + '''set -euo pipefail
factory_load "$3"
printf '%s|%s|%s|%s\\n' "$FACTORY_NAME" "$FACTORY_REPOSITORY_SLUG" "$FACTORY_PROFILE_COMMIT" "$FACTORY_HOME"
printf '%s;\\n' "${FACTORY_CHECKS_REQUIRED[@]}" "${FACTORY_REVIEW_PLAN_REVIEWERS[@]}"
'''
        result = self.shell(script, self.home, LIBRARY, self.blank)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        self.assertEqual(result.stdout, 'blank|example/blank|%s|%s\nunit;\nplan-reviewer;\nQA-Engineer;\n'
                         % (self.tip, self.home))

    def test_a_refusing_loader_stops_a_set_e_script_with_its_exit_code(self):
        script = self.home_env + '''set -euo pipefail
factory_load "$3"
echo "after load: $FACTORY_NAME"
'''
        result = self.shell(script, os.path.join(self.tmp, 'nowhere'), LIBRARY, self.blank)
        self.assertEqual(result.returncode, 4)
        self.assertIn('install.sh --project', result.stderr)
        self.assertNotIn('after load', result.stdout)

    def test_quotes_and_command_substitutions_round_trip_without_executing(self):
        marker = os.path.join(self.tmp, 'pwned')
        value = 'it\'s a "quote" $(touch %s) `id` ; \\ ; end\nline two' % marker
        self.push(fixture_text().replace('rules = "Read-only: change nothing in the worktree."',
                                         'rules = %s' % json.dumps(value)))
        script = self.home_env + '''set -euo pipefail
factory_load "$3"
printf '%s' "$FACTORY_REVIEW_RULES" > "$4"
'''
        out = os.path.join(self.tmp, 'value.txt')
        result = self.shell(script, self.home, LIBRARY, self.blank, out)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        with open(out) as handle:
            self.assertEqual(handle.read(), value)
        self.assertFalse(os.path.exists(marker))
        self.assertNotIn('uid=', result.stdout)

    def test_the_library_finds_the_loader_through_a_link(self):
        links = os.path.join(self.tmp, 'links')
        os.mkdir(links)
        for name in ('profile.sh', 'profile.py'):
            os.symlink(os.path.join(HERE, name), os.path.join(links, name))
        script = self.home_env + '''factory_load "$3"
echo "$FACTORY_NAME"
'''
        result = self.shell(script, self.home, os.path.join(links, 'profile.sh'), self.blank)
        self.assertEqual((result.returncode, result.stdout), (0, 'blank\n'), result.stderr)


class IcmKeysTest(unittest.TestCase):
    """The optional `icm` table: entry, stage_globs and headings are set together, or not at all."""

    def check(self, table):
        import tomllib
        data = tomllib.loads(fixture_text())
        data.pop('icm', None)  # the fixture is a full profile; each spec states the table itself
        if table is not None:
            data['icm'] = tomllib.loads(table)
        return profile.validate(data, profile.SCHEMA)

    def refused(self, table):
        with self.assertRaises(profile.Bad) as caught:
            self.check(table)
        return ' '.join(caught.exception.lines)

    def test_a_profile_without_the_table_has_empty_values(self):
        self.assertEqual(self.check(None)['icm'], {'entry': '', 'stage_globs': (), 'headings': (), 'indexes': (), 'skill_dir': '', 'entry_max_lines': 0, 'pointers': (), 'title_globs': (), 'stage_lines': (), 'step_max_bytes': 0, 'numbered': (), 'check_globs': ()})

    def test_an_empty_table_validates(self):
        self.assertEqual(self.check('')['icm'], {'entry': '', 'stage_globs': (), 'headings': (), 'indexes': (), 'skill_dir': '', 'entry_max_lines': 0, 'pointers': (), 'title_globs': (), 'stage_lines': (), 'step_max_bytes': 0, 'numbered': (), 'check_globs': ()})

    def test_a_full_table_validates(self):
        got = self.check('entry = "AGENTS.md"\nstage_globs = ["stages/*.md"]\nheadings = ["## Inputs", "### Check"]\n')
        self.assertEqual(got['icm'], {'entry': 'AGENTS.md', 'stage_globs': ('stages/*.md',),
                                      'headings': ('## Inputs', '### Check'), 'indexes': (), 'skill_dir': '', 'entry_max_lines': 0, 'pointers': (), 'title_globs': (), 'stage_lines': (), 'step_max_bytes': 0, 'numbered': (), 'check_globs': ()})

    def test_a_partial_table_is_refused_naming_all_three_keys(self):
        self.assertRegex(self.refused('entry = "AGENTS.md"\n'), r'icm\.entry, icm\.stage_globs and icm\.headings')

    def test_each_bad_value_is_refused_naming_its_key(self):
        good = 'entry = "A.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        bad = {'icm.headings': ('headings = ["Inputs"]', 'headings = ["#######  x"]', 'headings = ["##"]'),
               'icm.stage_globs': ('stage_globs = ["../x"]', 'stage_globs = ["-x"]'),
               'icm.entry': ('entry = "/etc/x.md"', 'entry = "../x.md"')}
        for key, lines in bad.items():
            for line in lines:
                with self.subTest(line=line):
                    self.assertIn(key, self.refused(re.sub(line.split(' =')[0] + ' = .*', lambda _: line, good)))

    def test_indexes_are_optional_and_a_bad_glob_is_refused(self):
        full = 'entry = "A.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        self.assertEqual((self.check(full)['icm']['indexes'], self.check(full + 'indexes = ["INDEX.md"]\n')['icm']['indexes']),
                         ((), ('INDEX.md',)))
        self.assertIn('icm.indexes', self.refused(full + 'indexes = ["../x"]\n'))

    def test_the_skill_folder_stands_alone_and_starts_with_a_dot(self):
        got = [self.check('skill_dir = "%s"\n' % name)['icm']['skill_dir'] for name in ('.agents/skills', '.claude/skills')]
        self.assertEqual(got, ['.agents/skills', '.claude/skills'])

    def test_a_skill_folder_that_is_not_a_dot_folder_or_is_unsafe_is_refused(self):
        for name in ('skills', '.git/hooks', '../x', '.agents/../x', '/etc/skills', '.a/*'):
            with self.subTest(name=name):
                self.assertIn('icm.skill_dir', self.refused('skill_dir = "%s"\n' % name))

    def test_the_entry_cap_and_pointers_are_extras_of_the_full_table(self):
        full = 'entry = "AGENTS.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        got = self.check(full + 'entry_max_lines = 60\npointers = ["CLAUDE.md", ".github/copilot-instructions.md"]\n')['icm']
        self.assertEqual((got['entry_max_lines'], got['pointers']), (60, ('CLAUDE.md', '.github/copilot-instructions.md')))

    def test_a_bad_cap_or_pointer_is_refused_naming_its_key(self):
        full = 'entry = "AGENTS.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        for key, line in (('icm.entry_max_lines', 'entry_max_lines = -1'), ('icm.entry_max_lines', 'entry_max_lines = "60"'),
                          ('icm.pointers', 'pointers = [""]'), ('icm.pointers', 'pointers = ["../x"]'),
                          ('icm.pointers', 'pointers = [".git/hooks/x"]')):
            with self.subTest(line=line):
                self.assertIn(key, self.refused(full + line + '\n'))

    def test_either_extra_without_the_full_table_is_refused(self):
        for table in ('entry_max_lines = 60\n', 'pointers = ["CLAUDE.md"]\n', 'entry = "A.md"\npointers = ["C.md"]\n',
                      'skill_dir = ".agents/skills"\nentry_max_lines = 60\n'):
            with self.subTest(table=table):
                self.assertIn('icm.', self.refused(table))

    def test_the_page_keys_are_extras_of_the_full_table(self):
        full = 'entry = "AGENTS.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        got = self.check(full + 'title_globs = ["s/*.md"]\nstage_lines = ["One job:", "Do NOT load"]\n')['icm']
        self.assertEqual((got['title_globs'], got['stage_lines']), (('s/*.md',), ('One job:', 'Do NOT load')))

    def test_a_bad_title_glob_or_stage_line_is_refused_naming_its_key(self):
        full = 'entry = "AGENTS.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        for key, line in (('icm.title_globs', 'title_globs = ["../x"]'), ('icm.title_globs', 'title_globs = [""]'),
                          ('icm.stage_lines', 'stage_lines = [""]'), ('icm.stage_lines', 'stage_lines = [" One job:"]'),
                          ('icm.stage_lines', 'stage_lines = ["One job: "]'), ('icm.stage_lines', 'stage_lines = ["a\\nb"]')):
            with self.subTest(line=line):
                self.assertIn(key, self.refused(full + line + '\n'))

    def test_either_page_key_without_the_full_table_is_refused(self):
        for table in ('title_globs = ["s/*.md"]\n', 'stage_lines = ["One job:"]\n', 'entry = "A.md"\ntitle_globs = ["s/*.md"]\n',
                      'skill_dir = ".agents/skills"\nstage_lines = ["One job:"]\n'):
            with self.subTest(table=table):
                self.assertIn('icm.', self.refused(table))

    def test_the_step_budget_is_an_extra_of_the_full_table_and_refuses_a_negative(self):
        full = 'entry = "AGENTS.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        self.assertEqual(self.check(full + 'step_max_bytes = 32000\n')['icm']['step_max_bytes'], 32000)
        for line in ('step_max_bytes = -1', 'step_max_bytes = "32000"', 'step_max_bytes = 1000000'):
            with self.subTest(line=line):
                self.assertIn('icm.step_max_bytes', self.refused(full + line + '\n'))
        self.assertIn('icm.step_max_bytes', self.refused('step_max_bytes = 32000\n'))

    def test_the_name_keys_are_extras_of_the_full_table(self):
        full = 'entry = "AGENTS.md"\nstage_globs = ["s/*.md"]\nheadings = ["## Inputs"]\n'
        got = self.check(full + 'numbered = ["s/*.md"]\ncheck_globs = ["runs/*/check.md"]\n')['icm']
        self.assertEqual((got['numbered'], got['check_globs']), (('s/*.md',), ('runs/*/check.md',)))
        for key, line in (('icm.numbered', 'numbered = ["../x"]'), ('icm.numbered', 'numbered = [""]'),
                          ('icm.check_globs', 'check_globs = ["-x"]'), ('icm.check_globs', 'check_globs = [3]')):
            with self.subTest(line=line):
                self.assertIn(key, self.refused(full + line + '\n'))
        for table in ('numbered = ["s/*.md"]\n', 'check_globs = ["a/*"]\n', 'skill_dir = ".agents/skills"\nnumbered = ["a/*"]\n'):
            with self.subTest(table=table):
                self.assertIn('icm.', self.refused(table))

    def test_an_unknown_key_is_refused(self):
        self.assertIn("unknown key 'icm.x'", self.refused('x = 1\n'))


class ReleaseKeysTest(unittest.TestCase):
    """The optional [release] table: `auto` (off, on-merge, daily or batch(1..99), matched whole) and
    `live_checkout` (an absolute path outside the evidence root and the release worktree, or empty). A profile that
    leaves the table out is unchanged."""

    def load(self, table=''):
        import tomllib
        return profile.validate(tomllib.loads(fixture_text() + table), profile.SCHEMA)

    def refusal(self, table):
        with self.assertRaises(profile.Bad) as raised:
            self.load(table)
        return '\n'.join(raised.exception.lines)

    def test_a_profile_without_the_table_gets_auto_off_and_no_live_checkout(self):
        self.assertEqual(self.load()['release'], {'auto': 'off', 'live_checkout': '', 'max_age_days': 14})

    def test_each_mode_loads(self):
        for mode in ('off', 'on-merge', 'daily', 'plan', 'batch(1)', 'batch(7)', 'batch(99)'):
            with self.subTest(mode=mode):
                self.assertEqual(self.load('\n[release]\nauto = "%s"\n' % mode)['release']['auto'], mode)

    def test_every_other_value_is_refused_naming_the_key_and_the_choices(self):
        for bad in ('"batch(0)"', '"batch(100)"', '"batch()"', '"batch(-1)"', '"batch(07)"', '"on"', '"weekly"',
                    '"ON-MERGE"', '"on-merge "', '" daily"', '"off\\n"', '"batch(5)x"', '"xbatch(5)"', '""', '"plan(3)"', '"Plan"', '"plan "',
                    '1', 'true', '["daily"]', '{ a = 1 }'):
            with self.subTest(value=bad):
                message = self.refusal('\n[release]\nauto = %s\n' % bad)
                self.assertIn('release.auto', message)
                self.assertIn('on-merge', message)

    def test_max_age_days_is_an_integer_from_1_to_365_and_defaults_to_14(self):
        for good in (1, 14, 365):
            self.assertEqual(self.load('\n[release]\nmax_age_days = %d\n' % good)['release']['max_age_days'], good)
        self.assertEqual(self.load('\n[release]\nauto = "daily"\nmax_age_days = 3\n')['release']['max_age_days'], 3)
        for bad in ('0', '366', 'true', '"7"', '7.5'):
            with self.subTest(value=bad):
                self.assertIn('release.max_age_days', self.refusal('\n[release]\nmax_age_days = %s\n' % bad))

    def test_an_unknown_release_key_is_refused_by_name(self):
        self.assertIn("unknown key 'release.every'", self.refusal('\n[release]\nevery = 1\n'))

    def test_live_checkout_is_an_absolute_path_or_empty(self):
        self.assertEqual(self.load('\n[release]\nlive_checkout = "/srv/live/project"\n')['release']['live_checkout'],
                         '/srv/live/project')
        self.assertEqual(self.load('\n[release]\nlive_checkout = ""\n')['release']['live_checkout'], '')
        for bad in ('"live/project"', '"../live"', '"/srv/../live"', '3'):
            with self.subTest(value=bad):
                self.assertIn('release.live_checkout', self.refusal('\n[release]\nlive_checkout = %s\n' % bad))

    def test_live_checkout_inside_or_equal_to_the_evidence_root_or_the_release_worktree_is_refused(self):
        values = self.load()
        for name, folder in (('evidence root', values['evidence']['root']),
                             ('release worktree', values['repository']['release_worktree'])):
            for path in (folder, folder + '/sub'):
                with self.subTest(folder=name, path=path):
                    message = self.refusal('\n[release]\nlive_checkout = "%s"\n' % path)
                    self.assertIn('release.live_checkout', message)
                    self.assertIn(name, message)

    def test_a_sibling_folder_with_the_same_prefix_is_not_inside(self):
        values = self.load()
        near = values['repository']['release_worktree'] + '-live'
        self.assertEqual(self.load('\n[release]\nlive_checkout = "%s"\n' % near)['release']['live_checkout'], near)


class MethodKeysTest(unittest.TestCase):
    """The optional [method] table: `name` switches the plan lint's method check on (no line: off), both caps (0 means
    no cap), the pitch field names and `applies_from` (empty, or a date). No method is named in the code."""

    def load(self, table=''):
        import tomllib
        return profile.validate(tomllib.loads(fixture_text() + table), profile.SCHEMA)

    def refusal(self, table):
        with self.assertRaises(profile.Bad) as raised:
            self.load(table)
        return '\n'.join(raised.exception.lines)

    def test_a_profile_without_the_table_names_no_method_and_gets_the_defaults(self):
        self.assertEqual(self.load()['method'], {'name': '', 'packets_max': 2, 'lines_max': 400,
                                                 'pitch_fields': (), 'applies_from': '', 'breaker_revisions': 0,
                                                 'wip_limit': 0})

    def test_each_key_loads(self):
        loaded = self.load('\n[method]\nname = "shaped-kanban"\npackets_max = 3\nlines_max = 0\npitch_fields = ["Why"]\n'
                           'applies_from = "2026-12-24"\n')['method']
        self.assertEqual(loaded, {'name': 'shaped-kanban', 'packets_max': 3, 'lines_max': 0, 'pitch_fields': ('Why',),
                                  'breaker_revisions': 0,  # its text does not set it
                                  'applies_from': '2026-12-24', 'wip_limit': 0})

    def test_an_empty_pitch_fields_loads_as_no_field(self):
        """`pitch_fields = []` loads, and is what no `pitch_fields` line gives: the lint asks for no pitch field."""
        loaded = self.load('\n[method]\nname = "scrum"\npitch_fields = []\n')['method']
        self.assertEqual(loaded, {**self.load()['method'], 'name': 'scrum'})

    def test_every_bad_value_is_refused_naming_its_key(self):
        for key, bad in (('name', '""'), ('name', '"shaped kanban"'), ('packets_max', '-1'),
                         ('packets_max', 'true'), ('packets_max', '1000000'), ('pitch_fields', '["Problem", "oracle"]'),
                         ('pitch_fields', '["Oracle.*"]'), ('lines_max', '1000000'), ('applies_from', '"2026-1-1"'),
                         ('applies_from', '"2026-12-32"')):
            with self.subTest(key=key, value=bad):
                self.assertIn('method.' + key, self.refusal('\n[method]\n%s = %s\n' % (key, bad)))

    def test_an_unknown_method_key_is_refused_by_name(self):
        self.assertIn("unknown key 'method.cadence'", self.refusal('\n[method]\ncadence = 1\n'))

    def test_the_name_and_the_pitch_fields_reach_the_shell_as_a_scalar_and_an_array(self):
        import tomllib
        for table, name in (('', "FACTORY_METHOD_NAME=''"), ('\n[method]\nname = "scrum"\n', 'FACTORY_METHOD_NAME=scrum')):
            lines = profile.assignments(profile.Profile(
                home='h', common='c', root='r', layout='l', ref='r', remote='o', branch='b', path='p', commit='x',
                sha256='y', keys='k', values=profile.freeze(self.load(table))))
            self.assertIn(name, lines)
            self.assertIn("FACTORY_METHOD_PITCH_FIELDS=()", lines)

    def test_no_wip_limit_line_gives_0_the_limit_off(self):
        self.assertEqual(self.load('\n[method]\nname = "scrum"\n')['method']['wip_limit'], 0)

    def test_a_wip_limit_line_loads(self):
        self.assertEqual(self.load('\n[method]\nname = "scrum"\nwip_limit = 3\n')['method']['wip_limit'], 3)

    def test_every_bad_wip_limit_is_refused_naming_the_key(self):
        """Not the unknown-key line: each refusal names the key and what it expected."""
        for bad in ('-1', 'true', '"3"', '1000000'):
            with self.subTest(value=bad):
                self.assertIn('method.wip_limit: expected', self.refusal('\n[method]\nwip_limit = %s\n' % bad))

    def test_the_wip_limit_reaches_the_shell(self):
        for table, line in (('', 'FACTORY_METHOD_WIP_LIMIT=0'),
                            ('\n[method]\nname = "scrum"\nwip_limit = 3\n', 'FACTORY_METHOD_WIP_LIMIT=3')):
            lines = profile.assignments(profile.Profile(
                home='h', common='c', root='r', layout='l', ref='r', remote='o', branch='b', path='p', commit='x',
                sha256='y', keys='k', values=profile.freeze(self.load(table))))
            self.assertIn(line, lines)


class BreakerKeyTest(unittest.TestCase):
    """`[method] breaker_revisions`: the circuit breaker's revision cap, a size as the method's caps (0, the default:
    no breaker; REQ-BX-01)."""

    KEY = 'method.breaker_revisions'

    def load(self, table=''):
        import tomllib
        return profile.validate(tomllib.loads(fixture_text() + table), profile.SCHEMA)['method']

    def lines(self, table):
        """The lines of the refusal a profile holding TABLE gets."""
        with self.assertRaises(profile.Bad) as raised:
            self.load(table)
        return raised.exception.lines

    def test_no_key_gives_0(self):
        self.assertEqual(self.load('\n[method]\nname = "shaped-kanban"\n').get('breaker_revisions'), 0)

    def test_2_loads_as_2(self):
        self.assertEqual(self.load('\n[method]\nbreaker_revisions = 2\n')['breaker_revisions'], 2)

    def test_a_negative_or_an_oversized_value_is_refused_with_the_size_line(self):
        for bad in ('-1', '1000000'):
            with self.subTest(value=bad):
                self.assertIn(self.KEY + ': expected 0 (no budget) or a positive integer of at most 999999',
                              self.lines('\n[method]\nbreaker_revisions = %s\n' % bad))

    def test_a_boolean_or_a_string_is_refused_naming_its_kind(self):
        for bad, kind in (('true', 'a boolean'), ('"2"', 'a string')):
            with self.subTest(value=bad):
                self.assertIn(self.KEY + ': expected an integer, got ' + kind,
                              self.lines('\n[method]\nbreaker_revisions = %s\n' % bad))


class EvidenceVaultTest(unittest.TestCase):
    """evidence.vault: optional, an absolute path (a leading ~ expanded) or empty, the default, which means
    evidence.root. It is the folder a person opens as a vault, so the plans folder's path inside it is what a
    Dataview query can name; the loader checks the shape alone."""

    def load(self, line=''):
        import tomllib
        text = fixture_text()
        if line:
            text = text.replace('plans = "Knowledge/Plans"', 'plans = "Knowledge/Plans"\n' + line, 1)
            assert line in text, line
        return profile.validate(tomllib.loads(text), profile.SCHEMA)

    def refusal(self, line):
        with self.assertRaises(profile.Bad) as raised:
            self.load(line)
        return '\n'.join(raised.exception.lines)

    def test_a_profile_without_the_key_has_an_empty_vault(self):
        self.assertEqual(self.load()['evidence']['vault'], '')

    def test_an_absolute_path_loads_and_a_leading_tilde_is_expanded(self):
        self.assertEqual(self.load('vault = "/srv/vault"')['evidence']['vault'], '/srv/vault')
        self.assertEqual(self.load('vault = "~/vault"')['evidence']['vault'],
                         os.path.join(os.path.expanduser('~'), 'vault'))
        self.assertEqual(self.load('vault = ""')['evidence']['vault'], '')

    def test_a_relative_path_a_dotted_path_or_another_type_is_refused_naming_the_key(self):
        for bad in ('vault = "vault"', 'vault = "../vault"', 'vault = "/srv/../vault"', 'vault = 3',
                    'vault = ["/srv/vault"]'):
            with self.subTest(line=bad):
                self.assertIn('evidence.vault', self.refusal(bad))


class EvidenceCheckKeyTest(unittest.TestCase):
    """docs.evidence_check: a boolean, off when the profile leaves it out."""

    def load(self, line=''):
        import tomllib
        text = fixture_text().replace('[docs]\n', '[docs]\n' + line, 1)
        return profile.validate(tomllib.loads(text), profile.SCHEMA)['docs']

    def test_it_defaults_to_off_and_takes_a_boolean(self):
        self.assertIs(self.load()['evidence_check'], False)
        self.assertIs(self.load('evidence_check = true\n')['evidence_check'], True)

    def test_a_value_that_is_not_a_boolean_is_refused_naming_the_key(self):
        for bad in ('"yes"', '1', '"true"', '[]'):
            with self.subTest(value=bad), self.assertRaises(profile.Bad) as raised:
                self.load('evidence_check = %s\n' % bad)
            self.assertIn('docs.evidence_check', '\n'.join(raised.exception.lines))


class EvidenceDeliveryKeysTest(unittest.TestCase):
    """evidence.deliveries ("work" or "store", default work) and evidence.log_max_bytes (positive integer, default
    65536): defaults when left out, bad values refused naming the key."""

    def load(self, line=''):
        import tomllib
        text = fixture_text()
        if line:
            text = text.replace('plans = "Knowledge/Plans"', 'plans = "Knowledge/Plans"\n' + line, 1)
            assert line in text, line
        return profile.validate(tomllib.loads(text), profile.SCHEMA)['evidence']

    def test_defaults_and_set_values(self):
        loaded = self.load()
        self.assertEqual((loaded['deliveries'], loaded['log_max_bytes']), ('work', 65536))
        loaded = self.load('deliveries = "store"\nlog_max_bytes = 10')
        self.assertEqual((loaded['deliveries'], loaded['log_max_bytes']), ('store', 10))

    def test_a_bad_value_is_refused_naming_the_key(self):
        for key, bad in (('deliveries', '"Store"'), ('deliveries', '"elsewhere"'), ('deliveries', '""'),
                         ('deliveries', 'true'), ('log_max_bytes', '0'), ('log_max_bytes', '-1'),
                         ('log_max_bytes', 'true'), ('log_max_bytes', '"5"'), ('log_max_bytes', '1.5')):
            with self.subTest(key=key, value=bad), self.assertRaises(profile.Bad) as raised:
                self.load('%s = %s' % (key, bad))
            self.assertIn('evidence.' + key, '\n'.join(raised.exception.lines))

    def test_jobs_defaults_to_empty_and_refuses_an_absolute_or_escaping_path(self):
        self.assertEqual(self.load()['jobs'], '')
        self.assertEqual(self.load('jobs = "Jobs/all"')['jobs'], 'Jobs/all')
        for bad in ('"/abs"', '"../out"', '"in/../out"', 'true'):
            with self.subTest(value=bad), self.assertRaises(profile.Bad) as raised:
                self.load('jobs = %s' % bad)
            self.assertIn('evidence.jobs', '\n'.join(raised.exception.lines))


class QueueKeysTest(unittest.TestCase):
    """The optional [queue] table and `evidence.queue_qualification`: defaults when left out, bad values refused."""

    def load(self, extra=''):
        import tomllib
        return profile.validate(tomllib.loads(fixture_text() + extra), profile.SCHEMA)

    def test_defaults_set_values_and_bad_values(self):
        loaded = self.load()
        self.assertEqual(loaded['queue'], {'speculative_depth': 0, 'head_timeout_minutes': 60})
        self.assertEqual(loaded['evidence']['queue_qualification'], 'Knowledge/Plans/QUEUE-QUALIFICATION.json')
        self.assertEqual(self.load('\n[queue]\nspeculative_depth = 2\nhead_timeout_minutes = 5\n')['queue'],
                         {'speculative_depth': 2, 'head_timeout_minutes': 5})
        for key, bad in (('speculative_depth', '-1'), ('speculative_depth', 'true'), ('head_timeout_minutes', '0')):
            with self.subTest(key=key, value=bad), self.assertRaises(profile.Bad) as raised:
                self.load('\n[queue]\n%s = %s\n' % (key, bad))
            self.assertIn('queue.' + key, '\n'.join(raised.exception.lines))


class DispatchKeysTest(unittest.TestCase):
    """The optional [dispatch] table (pipeline/dispatcher.py): defaults when left out, bad values refused."""

    def load(self, extra=''):
        import tomllib
        return profile.validate(tomllib.loads(fixture_text() + extra), profile.SCHEMA)

    def test_defaults_set_values_and_bad_values(self):
        self.assertEqual(self.load()['dispatch'], {'stall_minutes': 30, 'retries': 3, 'wait_minutes': 5, 'start': ()})
        self.assertEqual(self.load('\n[dispatch]\nstall_minutes = 5\nretries = 2\nwait_minutes = 9\n')['dispatch'],
                         {'stall_minutes': 5, 'retries': 2, 'wait_minutes': 9, 'start': ()})
        for key, bad in (('stall_minutes', '"soon"'), ('retries', '0'), ('wait_minutes', '-1'), ('retries', 'true')):
            with self.subTest(key=key, value=bad), self.assertRaises(profile.Bad) as raised:
                self.load('\n[dispatch]\n%s = %s\n' % (key, bad))
            self.assertIn('dispatch.' + key, '\n'.join(raised.exception.lines))

    def test_start_is_an_argv_of_strings_that_defaults_to_empty(self):
        self.assertEqual(self.load()['dispatch']['start'], ())
        self.assertEqual(self.load('\n[dispatch]\nstart = ["a", "$FACTORY_SLUG"]\n')['dispatch']['start'],
                         ('a', '$FACTORY_SLUG'))
        for bad in ('"x"', '[1]'):
            with self.subTest(value=bad), self.assertRaises(profile.Bad) as raised:
                self.load('\n[dispatch]\nstart = %s\n' % bad)
            self.assertIn('dispatch.start', '\n'.join(raised.exception.lines))


class SignersTest(unittest.TestCase):
    """review.signers: the agents allowed to sign; a list, default factory-signer, never a plan reviewer."""

    def load(self, setting=''):
        import tomllib
        text = fixture_text()
        if setting:
            text = text.replace('plan_reviewers = ', setting + '\nplan_reviewers = ', 1)
        return profile.validate(tomllib.loads(text), profile.SCHEMA)

    def refusal(self, setting):
        with self.assertRaises(profile.Bad) as raised:
            self.load(setting)
        return '\n'.join(raised.exception.lines)

    def test_a_profile_without_the_key_gets_factory_signer(self):
        self.assertEqual(self.load()['review']['signers'], ('factory-signer',))

    def test_a_set_list_is_kept(self):
        self.assertEqual(self.load('signers = ["a", "b"]')['review']['signers'], ('a', 'b'))

    def test_a_non_list_is_refused_naming_the_key(self):
        for setting in ('signers = "factory-signer"', 'signers = [1]', 'signers = 1'):
            self.assertIn('review.signers', self.refusal(setting))

    def test_a_signer_that_is_a_plan_reviewer_is_refused_naming_both_keys(self):
        message = self.refusal('signers = ["factory-signer", "QA-Engineer"]')
        for word in ('review.signers', 'review.plan_reviewers', 'QA-Engineer'):
            self.assertIn(word, message)


class TrackedTest(unittest.TestCase):
    def test_the_new_files_are_tracked_and_not_ignored(self):
        for path in NEW_FILES:
            tracked = subprocess.run(['git', '-C', ROOT, 'ls-files', '--error-unmatch', path], capture_output=True)
            ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', path]).returncode
            self.assertEqual((tracked.returncode, ignored), (0, 1), path)


class PlainNameSettingsTest(unittest.TestCase):
    """Every case of specs/plain-names/vectors.json, on the blank profile with `[checks]` keys set as the case says."""

    VECTORS = os.path.join(ROOT, 'specs', 'plain-names', 'vectors.json')

    def vectors(self):
        with open(self.VECTORS, encoding='utf-8') as handle:
            return json.load(handle)

    def read(self, checks):
        text = fixture_text()
        for key in checks:
            text = ''.join(line for line in text.splitlines(True) if not line.startswith(key + ' = '))
        text = text.replace('[checks]\n', '[checks]\n' + ''.join('%s = %s\n' % (key, json.dumps(value))
                                                                for key, value in checks.items()), 1)
        return profile.validate_profile(profile.parse(text.encode(), 'factory.toml', 'vector'), 'factory.toml', 'vector')

    def test_every_vector_loads_with_its_settings_or_is_refused_naming_the_key(self):
        found = self.vectors()
        self.assertGreater(len(found['cases']), 20)
        for case in found['cases']:
            with self.subTest(case=case['name']):
                self.assertEqual(sorted(case).count('name'), 1)
                if 'refused' in case:
                    with self.assertRaises(profile.Refusal) as caught:
                        self.read(case['checks'])
                    self.assertIn(case['refused'], str(caught.exception))
                else:
                    values = self.read(case['checks'])['checks']
                    for key, want in case['expect'].items():
                        self.assertEqual(values[key], want)
                        self.assertIs(type(values[key]), type(want))

    def test_the_defaults_of_the_vectors_are_the_schema_defaults(self):
        values = self.read({})['checks']
        for key, want in self.vectors()['defaults'].items():
            self.assertEqual((values[key], type(values[key])), (want, type(want)))
        self.assertEqual(values['label_kinds'], profile.DEFAULT_LABEL_KINDS)  # not a vector key: the schema default
        self.assertEqual(values['label_kinds'], 'feature feat fix docs refactor chore test research')

    def test_an_empty_kinds_value_is_refused_naming_the_fix(self):
        for value in ('', '   ', ' \t '):
            with self.subTest(value=value):
                with self.assertRaises(profile.Refusal) as caught:
                    self.read({'label_kinds': value})
                message = str(caught.exception)
                self.assertIn('checks.label_kinds', message)
                self.assertIn('delete the line to take the default', message)
                self.assertIn('plain_names = "off"', message)

    def test_a_kinds_value_that_is_not_text_is_refused(self):
        for value in (7, True, ['fix']):
            with self.subTest(value=value):
                with self.assertRaises(profile.Refusal) as caught:
                    self.read({'label_kinds': value})
                self.assertIn('checks.label_kinds', str(caught.exception))

    def test_kinds_set_by_the_project_and_the_off_switch_are_kept(self):
        values = self.read({'label_kinds': 'fix feature', 'plain_names': 'off'})['checks']
        self.assertEqual((values['label_kinds'], values['plain_names']), ('fix feature', 'off'))

    def test_no_vector_names_a_language(self):
        with open(self.VECTORS, encoding='utf-8') as handle:
            text = handle.read().lower()
        for word in ('python', 'golang', 'javascript', 'rust', 'java '):
            self.assertNotIn(word, text)

    def test_an_unreadable_profile_is_refused_not_read_as_defaults(self):
        for blob in (b'[checks\nplain_names = ', b'\xff\xfe'):
            with self.assertRaises(profile.Refusal):
                profile.validate_profile(profile.parse(blob, 'factory.toml', 'vector'), 'factory.toml', 'vector')

    def test_the_three_settings_reach_the_shell_as_text(self):
        values = self.read({'plain_names': 'off', 'bare_code_limit': 7, 'not_codes': 'MP3 H264'})
        lines = []

        class Loaded:
            home = common = root = ref = commit = sha256 = path = ''

        loaded = Loaded()
        loaded.values = profile.freeze(values)
        loaded.keys = ''
        lines = profile.assignments(loaded)
        for line in ("FACTORY_CHECKS_PLAIN_NAMES=off", "FACTORY_CHECKS_BARE_CODE_LIMIT=7",
                     "FACTORY_CHECKS_NOT_CODES='MP3 H264'"):
            self.assertIn(line, lines)


if __name__ == '__main__':
    unittest.main()
