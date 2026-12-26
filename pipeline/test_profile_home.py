"""A temporary project for the specs of the Python helpers: its profile committed, its home installed, its evidence
tree built under one temporary folder.

The profile is a temporary copy of pipeline/testdata/blank-profile.toml (the fixture itself is never edited) whose
evidence root is that folder, so every path a helper reads is removed afterwards. `set_key` rewrites one key of one
table in the text; `values_of` validates the text as the loader does. `Project` is a plain checkout with the
profile and one more file committed, and the home beside them as `install.sh --project` leaves it: mode 0700, a
.gitignore holding `*`, a source.toml naming the commit (pinned, so nothing is fetched). `Project.load()` is the
loader's own read, with the home given, so FACTORY_HOME in the environment cannot send it elsewhere.

A helper's own main() gives the loader no home, so `HelperTestCase`, the base of those specs, unsets FACTORY_HOME for
each test's run and restores the caller's value afterwards: the project is read from the home installed beside it,
never from one exported in the environment.

Nothing here reaches GitHub, the network, a real home or this repository's files.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

import profile

HERE = os.path.dirname(os.path.abspath(__file__))
BLANK = os.path.join(HERE, 'testdata', 'blank-profile.toml')
PROFILE = 'factory.toml'


def blank_text():
    with open(BLANK, encoding='utf-8') as handle:
        return handle.read()


def set_key(text, table, key, value):
    """The text with `key = ...` of `[table]` replaced by the value written as a TOML literal (JSON is one); the
    table's line may carry a trailing `#` comment. No such table: ValueError; no such key: KeyError."""
    lines = text.split('\n')
    start = [line.split('#')[0].strip() for line in lines].index('[%s]' % table)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('[')), len(lines))
    for i in range(start + 1, end):
        found = re.match(r'^%s\s*=\s*(.*?)(\s{2,}#.*)?$' % re.escape(key), lines[i])
        if found:
            lines[i] = '%s = %s%s' % (key, json.dumps(value), found.group(2) or '')
            return '\n'.join(lines)
    raise KeyError('%s.%s is not one line of the blank profile' % (table, key))


def values_of(text):
    """The validated, frozen values of a profile's text, as the loader returns them."""
    return profile.freeze(profile.validate_profile(profile.parse(text.encode('utf-8'), PROFILE, PROFILE),
                                                   PROFILE, PROFILE))


def git_env(home):
    """A hermetic git: no global or system config, so no signing and no hooks of this workstation."""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_') and key != 'FACTORY_HOME'}
    env.update(HOME=home, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
    return env


class Project:
    """A plain checkout whose profile is committed and whose home is installed, under one temporary folder."""

    def __init__(self, change=None, with_profile=True):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='factory-project.'))
        self.text = set_key(blank_text(), 'evidence', 'root', self.tmp)
        if change:
            self.text = change(self.text)
        self.worktree = os.path.join(self.tmp, 'project')
        os.mkdir(self.worktree)
        self.git('init', '-q', '-b', 'main')
        self.put('README.md', '# A temporary project\n')
        self.put('docs/RULES.md', '# Rules\n\nA short rule.\n')
        if with_profile:
            self.put(PROFILE, self.text)
        self.git('add', '-A')
        self.git('-c', 'commit.gpgsign=false', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m',
                 'one (#1)')
        self.head = self.git('rev-parse', 'HEAD')
        self.values = values_of(self.text)
        self.home = os.path.join(self.worktree, '.factory')
        os.mkdir(self.home, 0o700)
        self.put('.factory/.gitignore', '*\n', absolute=False)
        self.put('.factory/source.toml', 'ref = "%s"\n' % self.head, absolute=False)

    def remove(self):
        shutil.rmtree(self.tmp, True)

    def env(self):
        return git_env(self.tmp)

    def git(self, *args):
        return subprocess.run(['git', '-C', self.worktree, *args], env=self.env(), check=True, capture_output=True
                              ).stdout.decode().strip()

    def put(self, relative, text, absolute=True):
        """Write one file under the worktree and return its path; git does not run."""
        path = os.path.join(self.worktree, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return path if absolute else relative

    def commit(self, message):
        self.git('add', '-A')
        self.git('-c', 'commit.gpgsign=false', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m',
                 message)
        return self.git('rev-parse', 'HEAD')

    def load(self):
        """The loader's read of this project: the profile from the reviewed commit, the home given."""
        return profile.load(self.worktree, self.home)

    def evidence_path(self, under_tree):
        """A path under the profile's tree: the evidence root, the tree, then the relative path."""
        return os.path.join(self.values['evidence']['root'], self.values['evidence']['tree'], under_tree)

    def read_path(self, read):
        """The file a required read names (a path under the root, written with a leading slash)."""
        return self.values['evidence']['root'] + read

    def seal_pack(self, *files):
        """A sealed pack under the evidence root: the files, the manifest naming each one, and the seal naming the
        manifest, with the names the profile gives them."""
        evidence = self.values['evidence']
        pack = self.evidence_path(evidence['pack'])
        for relative in files:
            path = os.path.join(pack, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('# %s\n\nFixture text.\n' % relative)
        rows = []
        for here, _dirs, names in sorted(os.walk(pack)):
            for name in sorted(names):
                relative = os.path.relpath(os.path.join(here, name), pack)
                if relative != evidence['pack_manifest'] and not name.endswith(tuple(evidence['pack_exempt'])):
                    with open(os.path.join(here, name), 'rb') as handle:
                        rows.append('%s  %s' % (sha256_of(handle.read()), relative))
        manifest = '\n'.join(['# manifest', ''] + rows) + '\n'
        with open(os.path.join(pack, evidence['pack_manifest']), 'w', encoding='utf-8') as handle:
            handle.write(manifest)
        self.activate(hashlib.sha256(manifest.encode('utf-8')).hexdigest())
        return manifest

    def activate(self, digest):
        """The seal, wherever the profile keeps it, naming the pack manifest's digest."""
        path = self.evidence_path(self.values['evidence']['active'])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'docs_pack_manifest_sha256': digest}, handle)


def sha256_of(raw):
    return hashlib.sha256(raw).hexdigest()


class HelperTestCase(unittest.TestCase):
    """The base of a spec that runs a helper's main() in this process: the helper's own profile.load(WORKTREE) takes no
    home, so FACTORY_HOME is unset for each test's run; addCleanup restores the caller's value, so the loader takes the
    default home (<checkout root>/.factory) of the temporary project and never one exported in the environment (git_env
    does the same for subprocesses)."""

    def setUp(self):
        saved = os.environ.pop('FACTORY_HOME', None)

        def restore():
            if saved is None:
                os.environ.pop('FACTORY_HOME', None)
            else:
                os.environ['FACTORY_HOME'] = saved
        self.addCleanup(restore)


class ProjectTest(unittest.TestCase):
    """The fixture itself: what the helpers' specs rely on."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)

    def test_the_profile_is_committed_and_the_home_is_installed_as_the_loader_demands(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.project.home).st_mode), 0o700)
        self.assertEqual(self.project.git('status', '--porcelain'), '')
        self.assertEqual(self.project.git('ls-files', '--', '.factory'), '')
        self.assertEqual(self.project.git('ls-files', '--', PROFILE), PROFILE)
        with open(os.path.join(self.project.home, '.gitignore'), encoding='utf-8') as handle:
            self.assertEqual(handle.read(), '*\n')

    def test_the_loader_reads_the_profile_from_the_pinned_commit_without_a_fetch(self):
        loaded = self.project.load()
        self.assertEqual(loaded.commit, self.project.head)
        self.assertEqual(loaded['evidence.root'], self.project.tmp)
        self.assertEqual(loaded['evidence.tree'], 'blank')
        self.assertEqual(loaded.ref, self.project.head)
        self.assertEqual(loaded.values['evidence'], self.project.values['evidence'])

    def test_set_key_rewrites_one_key_and_keeps_the_rest_of_the_line(self):
        text = set_key(blank_text(), 'evidence', 'required_reads', ['/blank/Dev/A.md'])
        line = next(line for line in text.split('\n') if line.startswith('required_reads ='))
        self.assertRegex(line, r'^required_reads = \["/blank/Dev/A.md"\]\s+# paths under root \(leading slash\) read '
                             'before every record, as the record carries them$')
        self.assertEqual(values_of(text)['evidence']['required_reads'], ('/blank/Dev/A.md',))
        self.assertEqual(values_of(text)['records']['delivery_type'], 'blank-packet-delivery-v1')
        with self.assertRaises(KeyError):
            set_key(text, 'evidence', 'nosuchkey', 1)

    def test_set_key_finds_a_table_whose_line_carries_a_comment(self):
        before, after = blank_text().split('\n'), set_key(blank_text(), 'adr', 'dir', 'docs/adr').split('\n')
        adr = next(n for n, line in enumerate(before) if line.startswith('[adr]'))
        self.assertEqual((len(after), [n for n, (old, new) in enumerate(zip(before, after)) if old != new]), (len(before), [adr + 1]))
        self.assertRegex(after[adr + 1], r'^dir = "docs/adr"\s+# a folder of the repository \(relative path\); empty means none$')
        with self.assertRaises(ValueError):  # a table missing
            set_key(blank_text(), 'nosuch', 'k', 1)
        with self.assertRaises(KeyError):  # a key missing
            set_key(blank_text(), 'adr', 'nosuchkey', 1)

    def test_a_project_without_a_profile_is_refused_by_the_loader_naming_the_fix(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        with self.assertRaises(profile.Refusal) as raised:
            project.load()
        self.assertIn('has no %s at %s' % (PROFILE, project.head), str(raised.exception))
        self.assertIn('add one through the project\'s own review', str(raised.exception))

    def test_a_missing_home_names_the_install_command_and_not_the_variable_it_would_have_us_set(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        shutil.rmtree(project.home)
        with self.assertRaises(profile.Refusal) as raised: project.load()
        self.assertIn('no home %s: run install.sh --project PROJECT' % project.home, str(raised.exception))


class HelperBaseTest(unittest.TestCase):
    """The base itself, on which the helpers' specs rely: an exported FACTORY_HOME is unset for the test and restored
    after it, and none exported stays none."""

    def test_an_exported_home_is_unset_for_the_test_and_restored_after_it(self):
        class Probe(HelperTestCase):
            def test_probe(self):
                self.assertIsNone(os.environ.get('FACTORY_HOME'))  # not assertNotIn: its message prints the environment
        for exported in ('/nowhere/.factory', None):
            with self.subTest(exported=exported), mock.patch.dict(os.environ):
                os.environ.pop('FACTORY_HOME', None)
                if exported:
                    os.environ['FACTORY_HOME'] = exported
                result = unittest.TestResult()
                Probe('test_probe').run(result)
                self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
                self.assertEqual(os.environ.get('FACTORY_HOME'), exported)


if __name__ == '__main__':
    unittest.main()
