"""The repository names itself and points at its working record: no file of the repository (tracked, or new and not
ignored) holds the old folder path or names the first project beyond the lines the owner allowed, the README and
the entry file name the tool and the profile, the earlier runner is retired, and the entry file is tracked, not
ignored, routes releasing to `make release` and states the release rules."""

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
        shared module alone, tracked, with nothing new beside it."""
        self.assertEqual(git('ls-files', '--', 'runner').split(), [b'runner/common.py'])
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
        self.assertLess(len(entry.splitlines()), 40)  # an entry file routes; it stays short


if __name__ == '__main__':
    unittest.main()
