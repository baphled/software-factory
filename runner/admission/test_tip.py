"""Specs for runner/admission/tip.py: the validators, the git children's environment, the discovery ceiling, the https-only
allow-list, the 120 s limit, pending on a failed or slow fetch, reads by commit id only, and the blob bounds.
The remote is an example host that a stub `git` first on PATH maps onto a local bare repository, so the https check and
the pinned environment are the real ones."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from runner.admission import tip as admission_tip
from runner.admission.metadata import AdmissionPending

REAL_GIT = shutil.which('git')
URL = 'https://git.example.test/example/project.git'
PINNED = {'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1',
          'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': 'https'}
CONFIG = '{"name": "example"}'
SIGN = ('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')


def git(*args):
    return subprocess.run([REAL_GIT, '-c', 'commit.gpgsign=false', *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def stub(root, body=''):
    """A `git` wrapper first on PATH: it appends `[args, cwd, environment]` to root/log, maps the example URL onto
    root/remote.git (allowing `file` for that one call), runs `body`, then execs the real git."""
    bindir = root / 'bin'
    bindir.mkdir(exist_ok=True)
    script = bindir / 'git'
    script.write_text('#!' + sys.executable + '\nimport json, os, sys\nargs = sys.argv[1:]\n'
                      'with open(%r, "a") as log:\n    log.write(json.dumps([args, os.getcwd(), dict(os.environ)]) + "\\n")\n'
                      % (str(root / 'log'),) + body
                      + '\nif %r in args:\n    args = [%r if a == %r else a for a in args]\n    os.environ["GIT_ALLOW_PROTOCOL"] = "file"\n'
                      % (URL, 'file://' + str(root / 'remote.git'), URL)
                      + 'os.execv(%r, [%r] + args)\n' % (REAL_GIT, REAL_GIT))
    script.chmod(0o755)
    return mock.patch.dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ['PATH'])


def calls(root):
    """Every logged stub call, each `[args, cwd, environment]`."""
    return [json.loads(line) for line in (root / 'log').read_text().splitlines()] if (root / 'log').exists() else []


class World(unittest.TestCase):
    """A local bare repository `remote.git` holding `next` (a config, a module, a symlink, an oversized file, an
    executable) and a second branch `other` at another commit."""
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.remote = self.root / 'remote.git'
        git('init', '-q', '--bare', self.remote)
        work = self.root / 'work'
        git('init', '-q', work)
        for name, text in (('profile.toml', CONFIG), ('src/a.py', 'VALUE = 1\n'), ('big.json', 'x' * (admission_tip.CONFIG_LIMIT + 1))):
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text)
        (work / 'src/link.py').symlink_to('a.py')
        git('-C', work, 'add', '-A')
        git('-C', work, *SIGN)
        git('-C', work, 'push', '-q', str(self.remote), 'HEAD:refs/heads/next')
        git('-C', work, *SIGN, '--allow-empty')
        git('-C', work, 'push', '-q', str(self.remote), 'HEAD:refs/heads/other')
        self.tip = git('--git-dir', str(self.remote), 'rev-parse', 'refs/heads/next')
        self.run_root = self.root / 'run'
        self.run_root.mkdir()


class Validators(unittest.TestCase):
    def test_only_a_plain_https_url_is_accepted(self):
        for url in ('https://example.test/a.git', 'https://example.test:8443/o/r.git'):
            with self.subTest(url=url):
                self.assertTrue(admission_tip.valid_url(url))
        for url in ('file:///srv/x.git', '/srv/x.git', 'git@example.test:o/r.git', 'ssh://h/x', 'http://h/x', 'x', 'origin',
                    '-oProxyCommand=x', 'ext::sh -c x', '--upload-pack=touch x', 'https://h/x\ny', 'https://h/x y',
                    'https://user:pass@h/x', 'https://h/x\x00', '', None, 7):
            with self.subTest(url=url):
                self.assertFalse(admission_tip.valid_url(url))

    def test_branch_names_are_conservative(self):
        for name in ('next', 'release/1.0', 'a-b'):
            self.assertTrue(admission_tip.valid_branch(name), name)
        for name in ('--x', 'a..b', 'a b', 'x.lock', '', None, 'x/', 'a//b', '.x', 'x.'):
            self.assertFalse(admission_tip.valid_branch(name), name)

    def test_the_limit_is_120_seconds_and_the_only_transport_is_https(self):
        self.assertEqual((admission_tip.TIMEOUT, admission_tip.PROTOCOLS), (120, 'https'))


class Resolve(World):
    def test_resolves_the_live_tip_pinned_without_the_callers_variables(self):
        """The stub dumps its context: the one ls-remote call for exactly refs/heads/next, no inherited GIT_* variable or
        token, the pinned configuration, the https allow-list, and an empty cwd, now removed, whose parent was the ceiling."""
        caller = dict(GIT_DIR='/x', GIT_SSH_COMMAND='touch PWNED', GIT_CONFIG_COUNT='9', GH_TOKEN='ghp_x', GITHUB_TOKEN='ghp_y')
        with stub(self.root), mock.patch.dict(os.environ, caller):
            self.assertEqual(admission_tip.resolve_tip(URL, 'next'), self.tip)
        [[args, cwd, env]] = calls(self.root)
        self.assertEqual(args, ['ls-remote', '--', URL, 'refs/heads/next'])
        self.assertEqual({k: v for k, v in env.items() if k.startswith('GIT_')}, dict(PINNED, GIT_CEILING_DIRECTORIES=str(Path(cwd).parent)))
        self.assertEqual(({'GH_TOKEN', 'GITHUB_TOKEN'} & set(env), Path(cwd).parent, Path(cwd).exists()), (set(), Path(tempfile.gettempdir()), False))
        self.assertFalse((self.root / 'PWNED').exists())

    def test_a_url_that_is_not_https_is_refused_before_git_runs(self):
        with stub(self.root):
            for url in ('file://' + str(self.remote), 'ext::sh -c touch%20PWNED', 'fd::3', 'ssh://h/x.git'):
                with self.subTest(url=url), self.assertRaises(admission_tip.TipError):
                    admission_tip.resolve_tip(url, 'next')
        self.assertEqual(calls(self.root), [])

    def test_a_non_https_url_that_got_past_the_check_is_still_refused_by_git(self):
        with mock.patch.object(admission_tip, 'valid_url', lambda url: True):
            for url in ('ext::sh -c touch%20PWNED', 'fd::3', 'file://' + str(self.remote)):
                with self.subTest(url=url), self.assertRaises(admission_tip.TipError):
                    admission_tip.resolve_tip(url, 'next')
        self.assertFalse((self.root / 'PWNED').exists())

    def test_a_repository_around_the_temporary_directory_cannot_rewrite_the_remote(self):
        """A checkout whose .git/config rewrites the real URL to another remote never takes part, even with the temporary
        directory inside it: the ceiling stops discovery. Without the ceiling the rewrite is seen (the control)."""
        evil = self.root / 'evil.git'
        git('init', '-q', '--bare', evil)
        other = self.root / 'other'
        git('init', '-q', other)
        git('-C', other, *SIGN, '--allow-empty')
        git('-C', other, 'push', '-q', str(evil), 'HEAD:refs/heads/next')
        rewritten = git('--git-dir', str(evil), 'rev-parse', 'refs/heads/next')
        checkout = self.root / 'checkout'
        git('init', '-q', checkout)
        git('-C', checkout, 'config', 'url.file://' + str(evil) + '.insteadOf', 'file://' + str(self.remote))
        inside = checkout / 'tmp'
        inside.mkdir()
        original = admission_tip.pinned_env

        def unceiling(ceiling, token=None):
            return {k: v for k, v in original(ceiling, token).items() if k != 'GIT_CEILING_DIRECTORIES'}
        with stub(self.root), mock.patch.object(tempfile, 'tempdir', str(inside)):
            self.assertEqual(admission_tip.resolve_tip(URL, 'next'), self.tip)
        with stub(self.root), mock.patch.object(tempfile, 'tempdir', str(inside)), mock.patch.object(admission_tip, 'pinned_env', unceiling):
            self.assertEqual(admission_tip.resolve_tip(URL, 'next'), rewritten)

    def test_the_read_token_is_in_the_environment_only(self):
        with stub(self.root):
            admission_tip.resolve_tip(URL, 'next', token='tok-123')
        [[args, _, env]] = calls(self.root)
        self.assertEqual((env['GIT_CONFIG_KEY_0'], 'tok-123' in json.dumps(args), 'tok-123' in env['GIT_CONFIG_VALUE_0']),
                         ('http.extraheader', False, False))  # encoded in the header, not in the clear

    def test_no_token_sets_no_header(self):
        with stub(self.root):
            admission_tip.resolve_tip(URL, 'next')
        self.assertNotIn('GIT_CONFIG_COUNT', calls(self.root)[0][2])


class Fetch(World):
    def test_fetches_only_the_one_branch_by_https_and_returns_the_pinned_tip(self):
        with stub(self.root):
            tip, bare = admission_tip.fetch_or_pending(URL, 'next', self.run_root, token='tok')
        self.assertEqual((tip, git('--git-dir', bare, 'rev-parse', '--verify', 'FETCH_HEAD')), (self.tip, self.tip))
        fetches = [args for args, _, _ in calls(self.root) if 'fetch' in args]
        self.assertEqual(fetches, [[f'--git-dir={bare}', 'fetch', '--quiet', '--no-tags', '--', URL, 'refs/heads/next']])

    def test_a_failed_fetch_is_pending(self):
        with stub(self.root, 'if "fetch" in args:\n    sys.exit(128)\n'), self.assertRaises(AdmissionPending) as held:
            admission_tip.fetch_or_pending(URL, 'next', self.run_root)
        self.assertIn('tip unavailable', str(held.exception))

    def test_an_unreachable_remote_is_pending(self):
        with stub(self.root, 'sys.exit(128)\n'), self.assertRaises(AdmissionPending):
            admission_tip.fetch_or_pending(URL, 'next', self.run_root)

    def test_a_fetch_that_outlasts_the_limit_is_pending_and_the_limit_is_passed_to_git_runs(self):
        with stub(self.root, 'import time\nif "fetch" in args:\n    time.sleep(30)\n'), self.assertRaises(AdmissionPending):
            admission_tip.fetch_or_pending(URL, 'next', self.run_root, timeout=1)

    def test_the_default_limit_reaches_every_git_call(self):
        with mock.patch.object(subprocess, 'run', side_effect=subprocess.TimeoutExpired('git', 120)) as run, \
                self.assertRaises(AdmissionPending):
            admission_tip.fetch_or_pending(URL, 'next', self.run_root)
        self.assertEqual(run.call_args.kwargs['timeout'], 120)

    def test_a_tip_that_moves_between_resolution_and_fetch_is_pending(self):
        moved = 'if "fetch" in args:\n    args = [a.replace("refs/heads/next", "refs/heads/other") for a in args]\n'
        with stub(self.root, moved), self.assertRaises(AdmissionPending):
            admission_tip.fetch_or_pending(URL, 'next', self.run_root)

    def test_a_malformed_ls_remote_answer_is_pending(self):
        with stub(self.root, 'if "ls-remote" in args:\n    print("zzz\\trefs/heads/next")\n    sys.exit(0)\n'), \
                self.assertRaises(AdmissionPending):
            admission_tip.fetch_or_pending(URL, 'next', self.run_root)

    def test_an_invalid_url_or_branch_is_not_pending_but_refused(self):
        for url, branch in (('file:///x', 'next'), (URL, '--x')):
            with self.subTest(url=url), self.assertRaises(admission_tip.TipError):
                admission_tip.fetch_tip(url, branch, self.tip, self.run_root)

    def test_the_fetch_leaves_no_scratch_directory_behind(self):
        with stub(self.root):
            admission_tip.fetch_or_pending(URL, 'next', self.run_root)
        self.assertEqual(os.listdir(self.run_root), ['tip.git'])


class Blobs(World):
    def fetched(self):
        with stub(self.root):
            return admission_tip.fetch_or_pending(URL, 'next', self.run_root)[1]

    def test_reads_regular_blobs_by_commit_id(self):
        bare = self.fetched()
        self.assertEqual(admission_tip.tip_blobs(bare, self.run_root, self.tip, ['profile.toml', 'src/a.py']),
                         {'profile.toml': CONFIG.encode(), 'src/a.py': b'VALUE = 1\n'})

    def test_a_ref_or_abbreviation_is_never_read_and_git_never_runs(self):
        bare = self.fetched()
        before = len(calls(self.root))
        with stub(self.root):
            for name in ('FETCH_HEAD', 'refs/heads/next', 'next', 'HEAD', self.tip[:12], self.tip.upper(), '', None, self.tip + '\n'):
                with self.subTest(name=name), self.assertRaisesRegex(admission_tip.TipError, '40-hex commit id'):
                    admission_tip.tip_blobs(bare, self.run_root, name, ['profile.toml'])
        self.assertEqual(len(calls(self.root)), before)

    def test_a_ref_is_never_the_fetch_target_either(self):
        with self.assertRaisesRegex(admission_tip.TipError, '40-hex commit id'):
            admission_tip.fetch_tip(URL, 'next', 'refs/heads/next', self.run_root)

    def test_every_read_names_the_commit_id_in_the_git_arguments(self):
        bare = self.fetched()
        with stub(self.root):
            admission_tip.tip_blobs(bare, self.run_root, self.tip, ['profile.toml'])
        listing = [args for args, _, _ in calls(self.root) if 'ls-tree' in args]
        self.assertEqual(listing, [[f'--git-dir={bare}', 'ls-tree', '-rzl', self.tip, '--', 'profile.toml']])

    def test_refuses_missing_symlinked_or_oversized_entries_before_reading_them(self):
        """Each entry is bounded before it is read: the stub records no cat-file for the refused entries."""
        bare = self.fetched()
        rows = ((['src/none.py'], 'lacks files: src/none.py'), (['src/link.py'], 'not a regular bounded blob'),
                (['big.json'], 'not a regular bounded blob'))
        with stub(self.root):
            for paths, reason in rows:
                with self.subTest(paths=paths), self.assertRaises(admission_tip.TipError) as refused:
                    admission_tip.tip_blobs(bare, self.run_root, self.tip, paths)
                self.assertIn(reason, str(refused.exception))
        self.assertFalse(any('cat-file' in args for args, _, _ in calls(self.root)))

    def test_a_path_that_looks_like_an_option_is_a_path(self):
        bare = self.fetched()
        with self.assertRaisesRegex(admission_tip.TipError, 'lacks files: --stat'):
            admission_tip.tip_blobs(bare, self.run_root, self.tip, ['--stat'])


if __name__ == '__main__':
    unittest.main()
