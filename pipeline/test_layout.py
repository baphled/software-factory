"""The repository names itself and points at its working record: no tracked file holds the old folder path, the
README and the entry file name the tool, and the entry file is tracked and not ignored."""

import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OLD_FOLDER = b'Projects/' + b'flowstate-admission'  # built in two parts so this file never holds the string it forbids
TOOL = b'software-factory'
WORKSPACE = b'Dropbox/software-factory'


def git(*args):
    """Run git in the repository and return its stdout bytes; a non-zero exit raises."""
    return subprocess.run(['git', '-C', ROOT] + list(args), capture_output=True, check=True).stdout


class LayoutTest(unittest.TestCase):
    def test_no_tracked_file_holds_the_old_folder_path(self):
        holders = []
        for name in filter(None, git('ls-files', '-z').split(b'\0')):
            path = os.path.join(ROOT, name.decode())
            if os.path.isfile(path):
                with open(path, 'rb') as handle:
                    if OLD_FOLDER in handle.read():
                        holders.append(name.decode())
        self.assertEqual(holders, [])

    def test_readme_and_entry_file_name_the_tool_and_its_record(self):
        with open(os.path.join(ROOT, 'README.md'), 'rb') as handle:
            self.assertTrue(handle.readline().startswith(b'# ' + TOOL))
        with open(os.path.join(ROOT, 'AGENTS.md'), 'rb') as handle:
            entry = handle.read()
        self.assertTrue(entry.startswith(b'# Software factory'))
        self.assertIn(WORKSPACE, entry)

    def test_entry_file_is_tracked_and_not_ignored(self):
        self.assertIn(b'AGENTS.md', git('ls-files', 'AGENTS.md').split())
        ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', 'AGENTS.md']).returncode
        self.assertEqual(ignored, 1)


if __name__ == '__main__':
    unittest.main()
