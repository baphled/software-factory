"""The repository names itself and points at its working record: no file of the repository (tracked, or new and not
ignored) holds the old folder path or names the first project beyond the lines the owner allowed, the README and
the entry file name the tool and the profile, the earlier runner is retired, and the entry file is tracked, not
ignored, routes releasing to `make release` and states the release rules."""

import fnmatch
import json
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# The first project's name, and the tool's own folder before it was renamed: built in two parts so this file never
# holds what it forbids.
FIRST_PROJECT = b'flow' + b'state'
OLD_FOLDER = b'Projects/' + FIRST_PROJECT + b'-admission'
# Where the first project may be named, and how many lines do: the one-time move of the folder the scripts were
# linked into before the tool was renamed (pipeline/install.sh), and the session store of the first project's own
# agent harness, a harness of three like Pi and OpenCode and named for the tool that writes the store.
ALLOWED = {b'pipeline/install.sh': 1, b'signers/session_observation.py': 12,
           b'signers/test_session_observation.py': 14}
# CHANGELOG.md is written by the release bot from the commit subjects of the history, which cannot be rewritten: its
# lines that name the first project quote commits made before the tool was renamed, and are never counted.
GENERATED = (b'CHANGELOG.md',)
TOOL = b'software-factory'
WORKSPACE = b'Dropbox/software-factory'
# The account that hosts this repository on the forge: the profile's (its slug's owner), read from factory.toml so
# that this file holds no account either.
SLUG_OWNER = re.compile(rb'^slug\s*=\s*"([^"/\s]+)/', re.M)
# An actor id in test data, as the observation writes it (user:<account>:<agent>) and as a record holds it
# (user.<account>.<agent>).
ACTOR = re.compile(rb'\buser[.:]([A-Za-z0-9_-]+)[.:]')
# The folders the tool's source lives in, each with the patterns of the files it holds (the .gitignore allowlist's
# own), and the files it ships at the root. Anything tracked beyond these is stray.
SOURCE = {'signers': ('*.py',), 'runner': ('*.py', 'requirements-admission.txt'), 'runner/admission': ('*.py',), 'runner/admission/review': ('*.py',), 'runner/admission/reconcile': ('*.py',), 'runner/admission/service': ('*.py',), 'pipeline': ('*.sh', '*.py'), 'pipeline/checks': ('*.py', 'plain_names_legacy.txt'),
          'pipeline/testdata': ('*.toml',), 'pipeline/testdata/merge-queue-pilot': ('*.json', '*.sh'), 'docs/adr': ('*.md',), 'stages': ('*.md',), 'workflow': ('*.md',), 'workflow/stages': ('*.md',), 'workflow/templates': ('*.md',), 'workflow/tools': ('*.sh', '*.py'), '_tools': ('*.py',), 'templates': ('*.md', '*.txt', '*.json', '*.yml'), 'templates/project': ('*.md', 'LICENSE', 'Makefile', 'gitignore', 'editorconfig'), 'templates/evidence': ('*.md',), 'templates/pi': ('*.md', '*.json'), 'templates/pi/agents': ('*.md',), 'templates/pi/extensions': ('*.ts', '*.mts'), 'templates/pi/commands': ('*.md',), '.github/workflows': ('*.yml',), '.github/actions/merge-admission-result': ('action.yml',), '.github': ('pull_request_template.md', 'lint-requirements.txt'), 'specs': ('*.md', '*.json')}
ROOT_FILES = ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'README.md', 'Makefile', 'factory.toml', 'admission-policy.json', '.releaserc.json', '.commitlintrc.json', 'package.json',
              'package-lock.json', '.gitignore', 'VERSION', 'CHANGELOG.md', 'app_manifest_flow.py')
# Generated and local files that stay ignored wherever they appear.
GENERATED_PARTS = ('__pycache__', 'node_modules')
# What may sit ignored at the root: the generated folders, the project's runtime home, and local agent and server
# leftovers. Anything else ignored at the root is a new folder or file the allowlist hides.
ROOT_LOCAL = GENERATED_PARTS + ('.factory', '.omo', 'server.log')
# A word of a table or a recipe that names a file: a path, or a bare name with one of the tool's extensions.
PATH_WORD = re.compile(r'^[A-Za-z0-9_./*-]+$')
EXTENSIONS = ('.py', '.sh', '.md', '.toml', '.json', '.yml', '.txt')


def account():
    """The forge account of this repository's own profile: the owner in its slug."""
    with open(os.path.join(ROOT, 'factory.toml'), 'rb') as handle:
        found = SLUG_OWNER.search(handle.read())
    if not found:
        raise AssertionError('factory.toml names no slug owner')
    return found.group(1)


def git(*args):
    """Run git in the repository and return its stdout bytes; a non-zero exit raises."""
    return subprocess.run(['git', '-C', ROOT] + list(args), capture_output=True, check=True).stdout


class LayoutTest(unittest.TestCase):
    def files(self):
        """Every file git lists: tracked, and new ones the allowlist does not ignore (the candidates to be added);
        a tracked path deleted from the working tree is not read."""
        for name in filter(None, git('ls-files', '-z', '--cached', '--others', '--exclude-standard').split(b'\0')):
            path = os.path.join(ROOT, name.decode())
            if os.path.isfile(path):
                with open(path, 'rb') as handle:
                    yield name, handle.read()

    def test_no_file_of_the_repository_holds_the_old_folder_path(self):
        holders = [name.decode() for name, blob in self.files() if OLD_FOLDER in blob]
        self.assertEqual(holders, [])

    def test_no_file_of_the_repository_names_the_first_project_beyond_the_allowed_lines(self):
        """Every file, read as bytes without regard to case: the lines that name the first project are the allowed
        ones, file by file and count by count. A project's identity is its factory.toml, never a file here."""
        found = {name: sum(1 for line in blob.lower().split(b'\n') if FIRST_PROJECT in line)
                 for name, blob in self.files() if FIRST_PROJECT in blob.lower() and name not in GENERATED}
        self.assertEqual(found, ALLOWED)

    def test_readme_and_entry_file_name_the_tool_its_record_and_the_profile(self):
        with open(os.path.join(ROOT, 'README.md'), 'rb') as handle:
            readme = handle.read()
        self.assertTrue(readme.startswith(b'# ' + TOOL))
        self.assertNotIn(b'release.sh', readme)  # the retired stub is gone: the release is the project's own tool
        for wanted in (b'factory.toml', b'~/.cache/software-factory', b'install.sh --project',
                       b'example-profile.toml'):
            self.assertIn(wanted, readme)
        with open(os.path.join(ROOT, 'AGENTS.md'), 'rb') as handle:
            entry = handle.read()
        self.assertTrue(entry.startswith(b'# Software factory'))
        self.assertIn(WORKSPACE, entry)
        self.assertIn(b'Any project can use it', entry)

    def test_no_spec_puts_the_profile_s_account_in_its_test_data(self):
        """An actor id in a spec's test data names a made-up account, never the one that hosts this repository: that
        account is the profile's alone, and the specs are any project's."""
        owner = account()
        named = sorted({(name.decode(), match.group(1).decode()) for name, blob in self.files()
                        if os.path.basename(name).startswith(b'test_')
                        for match in ACTOR.finditer(blob) if match.group(1) == owner})
        self.assertEqual(named, [])

    def test_the_earlier_runner_is_retired(self):
        """The admission runner and its watchdog are gone, and the README names neither: runner/ holds the signer's
        shared module, the publisher's hashed requirements and its package (runner/admission/), tracked, with
        nothing new beside them."""
        self.assertEqual([n for n in git('ls-files', '--', 'runner').split() if n.count(b'/') == 1],
                         [b'runner/common.py', b'runner/requirements-admission.txt'])
        self.assertEqual(git('ls-files', '--others', '--exclude-standard', '--', 'runner'), b'')
        with open(os.path.join(ROOT, 'README.md'), 'rb') as handle:
            readme = handle.read()
        for retired in (b'`admit`', b'`watchdog`', b'admit.py', b'watchdog.py'):
            self.assertNotIn(retired, readme)

    def test_entry_file_is_tracked_and_not_ignored(self):
        self.assertIn(b'AGENTS.md', git('ls-files', 'AGENTS.md').split())
        ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', 'AGENTS.md']).returncode
        self.assertEqual(ignored, 1)

    def test_the_entry_file_routes_releasing_and_states_the_release_rules(self):
        """Releasing is routed to `make release` in the task table, and the owner's rules are stated: changes reach the
        integration branch by pull request only; the changelog and the version file are never edited (the release bot
        writes them); nothing is tagged by hand; the release branch is never merged back."""
        with open(os.path.join(ROOT, 'AGENTS.md'), 'rb') as handle:
            entry = handle.read()
        row = re.search(rb'^\| Releasing \|.*`make release`.*\|$', entry, re.M)
        self.assertIsNotNone(row, 'no Releasing row routing to make release')
        lowered = entry.lower()
        for rule in (b'pull request', b'never edit `changelog.md` or `version`', b'never tag by hand',
                     b'never merge `main` into `next`'):
            self.assertIn(rule, lowered, rule)
        self.assertLess(len(entry.splitlines()), 46)  # an entry file routes; it stays short

    def test_the_other_agents_entry_files_are_one_line_pointers_to_the_entry_file(self):
        """CLAUDE.md and GEMINI.md each hold one import line of AGENTS.md and no second copy of it."""
        for name, line in (('CLAUDE.md', b'@AGENTS.md'), ('GEMINI.md', b'@./AGENTS.md')):
            with open(os.path.join(ROOT, name), 'rb') as handle:
                self.assertEqual(handle.read().strip(), line, name)

    def test_a_stage_s_check_is_its_exit_code_and_the_entry_file_says_why(self):
        """The deliberate break of the ICM rule that a check writes `check.md`: stated once, in the entry file."""
        with open(os.path.join(ROOT, 'AGENTS.md'), 'rb') as handle:
            entry = handle.read().lower()
        self.assertIn(b"a stage's check is its exit code and the line it prints", entry)
        self.assertIn(b'not a `check.md`', entry)

    def listed(self, *args):
        """Paths `git ls-files` prints for the arguments, as text."""
        return [name.decode() for name in git('ls-files', '-z', *args).split(b'\0') if name]

    def test_no_file_the_tool_needs_is_ignored_by_the_allowlist(self):
        """Every root file the tool ships is tracked or, when new, not ignored; a file in a source folder that the
        allowlist ignores (generated files apart) fails, naming the line to add. Local files elsewhere stay ignored
        and are not read."""
        tracked = set(self.listed('--cached'))
        missing = [name for name in ROOT_FILES if name not in tracked and (
            not os.path.isfile(os.path.join(ROOT, name)) or subprocess.run(
                ['git', '-C', ROOT, 'check-ignore', '-q', name]).returncode == 0)]
        self.assertEqual(missing, [], 'a root file is missing or ignored')
        ignored = self.listed('--others', '--ignored', '--exclude-standard', '--', *SOURCE)
        needed = ['{} is ignored: add `!{}` to .gitignore'.format(name, name.rsplit('/', 1)[0] + '/*')
                  for name in ignored if os.path.dirname(name) in SOURCE and not name.startswith('specs/')
                  and not any(part in GENERATED_PARTS for part in name.split('/')) and not name.endswith('.pyc')]
        # Under specs/ the allowlist ignores a spec on purpose when its name is credential-like: rename it.
        needed += ['{} is ignored by a credential-like name: remove or rename the file'.format(name)
                   for name in ignored if name.startswith('specs/') and name.endswith(('.md', '.json'))
                   and not any(part in GENERATED_PARTS for part in name.split('/'))]
        self.assertEqual(needed, [])

    def test_nothing_new_at_the_root_is_hidden_by_the_allowlist(self):
        """The allowlist ignores everything it does not name, so a new top-level folder or file is invisible to git
        until a line is added: any ignored root entry beyond the local ones fails, naming it."""
        # Root entries only: an ignored file inside a source folder is the spec above's.
        ignored = self.listed('--others', '--ignored', '--exclude-standard', '--directory')
        entries = {name.rstrip('/') for name in ignored if '/' not in name.rstrip('/')}
        self.assertEqual(sorted(entries - set(ROOT_LOCAL)), [], 'ignored at the root: add it to .gitignore and SOURCE')

    def test_every_path_the_entry_file_readme_and_makefile_name_exists(self):
        """Each file or folder named in AGENTS.md and README.md (their tables and links) and in the Makefile exists:
        by its path from the root, as a glob, or, for a bare name, as the name of a file the repository holds."""
        held = set(self.listed('--cached', '--others', '--exclude-standard'))
        names = {os.path.basename(name) for name in held}
        dead = []
        for source in ('AGENTS.md', 'README.md', 'Makefile'):
            with open(os.path.join(ROOT, source), encoding='utf-8') as handle:
                lines = [line for line in handle if source == 'Makefile' or line.startswith('|') or '](' in line]
            for word in {w.strip('`()[]|,;:\'"').rstrip('.') for line in lines for w in re.split(r'[\s`(]+', line)}:
                named = '/' in word or word.endswith(EXTENSIONS)
                if not PATH_WORD.match(word) or word.startswith(('-', '/', 'origin/')) or not named:
                    continue
                folder = word.endswith('/')
                found = (any(name == word.rstrip('/') or name.startswith(word) or fnmatch.fnmatch(name, word)
                             for name in held) if folder or '/' in word else
                         any(fnmatch.fnmatch(name, word) for name in names))
                if not found:
                    dead.append((source, word))
        self.assertEqual(sorted(dead), [])

    def test_no_stray_file_is_tracked(self):
        """A tracked file is a root file the tool ships or sits in a source folder under that folder's pattern: a
        log, a key or a scratch file committed by `git add -A` is stray."""
        # Only `specs` reads nested folders; every other entry matches its exact folder.
        stray = [name for name in self.listed('--cached') if name not in ROOT_FILES and not any(
            (os.path.dirname(name) == folder or (folder == 'specs' and name.startswith('specs/')))
            and any(fnmatch.fnmatch(os.path.basename(name), pat) for pat in pats)
            for folder, pats in SOURCE.items())]
        self.assertEqual(stray, [])

    def test_every_bundled_file_class_is_allowed_by_the_allowlist_and_source(self):
        """Each file the bundle manifest names, and one fixture per class the bundle may add under templates/pi, is
        not ignored by .gitignore and matches SOURCE by the rule of the stray-file spec: a class missing from either
        fails, naming the path."""
        with open(os.path.join(ROOT, 'templates/pi/bundle.json'), encoding='utf-8') as handle:
            manifest = json.load(handle)
        paths = ['templates/pi/' + entry['source'] for entry in manifest['files']]
        paths += ['templates/pi/' + name for name in (
            'bundle.json', 'agents/x.md', 'extensions/x.ts', 'extensions/x.test.mts', 'commands/x.md')]
        for path in paths:
            with self.subTest(path=path):
                ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', '--no-index', path]).returncode
                self.assertEqual(ignored, 1, path + ' is ignored: add it to .gitignore')
                self.assertTrue(any(
                    os.path.dirname(path) == folder and any(fnmatch.fnmatch(os.path.basename(path), pat) for pat in pats)
                    for folder, pats in SOURCE.items()), path + ' is not in SOURCE')

    def test_the_pinned_plan_list_is_allowed_by_name_and_no_other_text_file_of_the_checks_is(self):
        """`pipeline/checks/plain_names_legacy.txt` is not ignored and SOURCE names it; a stray text file in the same
        folder is still ignored by the allowlist and still outside SOURCE, so both stray-file specs would fail on it."""
        def allowed(path):
            return any(os.path.dirname(path) == folder and any(fnmatch.fnmatch(os.path.basename(path), pat)
                                                              for pat in pats) for folder, pats in SOURCE.items())

        def ignored(path):
            return subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', '--no-index', path]).returncode == 0

        listed = 'pipeline/checks/plain_names_legacy.txt'
        self.assertTrue(os.path.isfile(os.path.join(ROOT, listed)))
        self.assertEqual((ignored(listed), allowed(listed)), (False, True))
        self.assertEqual((ignored('pipeline/checks/other.txt'), allowed('pipeline/checks/other.txt')), (True, False))


if __name__ == '__main__':
    unittest.main()
