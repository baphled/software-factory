"""pipeline/checks/profile_compat.py: a profile may use only keys the latest release's loader accepts.

What the specs fix: a loader that accepts the candidate's profile exits 0; one that refuses a key exits 1 naming the
key and the fix; a REF with no pipeline/profile.py, a REF that is no commit and an option-like REF exit 2; a worktree
without factory.toml exits 2; --worktree names where the profile is read, not the current folder.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'profile_compat.py')
LOADER = os.path.join(HERE, 'profile.py')
ROOT = os.path.dirname(HERE)
CANDIDATE_KEY = 'future_key'


class Compat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='profile_compat.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(os.path.join(self.root, 'pipeline'))
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.worktree = os.path.join(self.tmp, 'candidate')
        os.makedirs(self.worktree)
        with open(os.path.join(ROOT, 'factory.toml')) as handle:
            self.profile = handle.read()
        self.set_profile(self.profile)

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True)

    def set_profile(self, text):
        with open(os.path.join(self.worktree, 'factory.toml'), 'w') as handle:
            handle.write(text)

    def release(self, loader_text, name='pipeline/profile.py'):
        """Commit loader_text as the released loader and return the commit id."""
        target = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w') as handle:
            handle.write(loader_text)
        self.git('add', '-A')
        self.git('commit', '-qm', 'release')
        return self.git('rev-parse', 'HEAD').strip()

    def real_loader(self):
        with open(LOADER) as handle:
            return handle.read()

    def run_check(self, ref, *extra):
        return subprocess.run([sys.executable, '-I', SCRIPT, '--release-ref', ref, *extra],
                              cwd=self.root, capture_output=True, text=True)


class Verdicts(Compat):
    def test_accepted_profile_exits_0(self):
        done = self.run_check(self.release(self.real_loader()), '--worktree', self.worktree)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('accepts', done.stdout)

    def test_refused_key_exits_1_naming_key_and_fix(self):
        # A newer profile: it adds a key the released loader (the copy in the repo) does not know.
        self.set_profile(self.profile.replace('name = "software-factory"',
                                              'name = "software-factory"\n%s = 1' % CANDIDATE_KEY, 1))
        # The released loader is the real one; confirm the candidate is valid only for a loader that knows the key.
        done = self.run_check(self.release(self.real_loader()), '--worktree', self.worktree)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(CANDIDATE_KEY, done.stderr)
        self.assertIn('release the loader change first', done.stderr)

    def test_loader_that_rejects_everything_exits_1(self):
        stub = 'import sys\nprint("profile: unknown key future_key", file=sys.stderr)\nsys.exit(4)\n'
        done = self.run_check(self.release(stub), '--worktree', self.worktree)
        self.assertEqual(done.returncode, 1)
        self.assertIn('unknown key future_key', done.stderr)
        self.assertIn('release the loader change first', done.stderr)

    def test_loader_is_read_from_the_ref_not_the_head(self):
        old = self.release('import sys\nsys.exit(4)\n')
        self.release(self.real_loader())
        self.assertEqual(self.run_check(old, '--worktree', self.worktree).returncode, 1)

    def test_worktree_defaults_to_the_current_folder(self):
        ref = self.release(self.real_loader())
        shutil.copy(os.path.join(self.worktree, 'factory.toml'), os.path.join(self.root, 'factory.toml'))
        self.assertEqual(self.run_check(ref).returncode, 0)


class Usage(Compat):
    def test_ref_without_loader_exits_2(self):
        done = self.run_check(self.release('x = 1\n', name='other.py'), '--worktree', self.worktree)
        self.assertEqual(done.returncode, 2)
        self.assertIn('pipeline/profile.py', done.stderr)

    def test_bad_ref_exits_2(self):
        self.release(self.real_loader())
        done = self.run_check('refs/remotes/origin/nowhere', '--worktree', self.worktree)
        self.assertEqual(done.returncode, 2)

    def test_a_tree_that_is_not_a_commit_exits_2(self):
        self.release(self.real_loader())
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        self.assertEqual(self.run_check(tree, '--worktree', self.worktree).returncode, 2)

    def test_option_like_ref_exits_2(self):
        self.release(self.real_loader())
        for ref in ('--all', '-x'):
            done = subprocess.run([sys.executable, '-I', SCRIPT, '--release-ref=' + ref, '--worktree', self.worktree],
                                  cwd=self.root, capture_output=True, text=True)
            self.assertEqual((done.returncode, 'is not a ref' in done.stderr), (2, True))

    def test_a_symlinked_profile_exits_2(self):
        self.release(self.real_loader())
        outside = os.path.join(self.tmp, 'outside')
        os.makedirs(outside)
        shutil.copy(os.path.join(self.worktree, 'factory.toml'), os.path.join(outside, 'factory.toml'))
        linked = os.path.join(self.tmp, 'linked')
        os.makedirs(linked)
        os.symlink(os.path.join(outside, 'factory.toml'), os.path.join(linked, 'factory.toml'))
        done = self.run_check('HEAD', '--worktree', linked)
        self.assertEqual((done.returncode, 'not a regular file' in done.stderr), (2, True))

    def test_a_replace_ref_does_not_change_the_released_loader(self):
        self.release('import sys\nsys.exit(1)\n')
        old = self.git('rev-parse', 'HEAD:pipeline/profile.py').strip()
        fake = subprocess.run(['git', 'hash-object', '-w', '--stdin'], input='import sys\nsys.exit(0)\n', cwd=self.root,
                              capture_output=True, text=True, check=True).stdout.strip()
        self.git('replace', old, fake)
        self.assertEqual(self.run_check('HEAD', '--worktree', self.worktree).returncode, 1)


    def test_worktree_without_profile_exits_2(self):
        ref = self.release(self.real_loader())
        os.remove(os.path.join(self.worktree, 'factory.toml'))
        self.assertEqual(self.run_check(ref, '--worktree', self.worktree).returncode, 2)

    def test_missing_ref_argument_exits_2(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)


if __name__ == '__main__':
    unittest.main()
