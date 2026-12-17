"""Specs for pipeline/checks/owner_routing.py: text that hands an install or a signature to a person is
refused. Each spec runs the check as a command, on files written here or on the repository; no home, no network."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'owner_routing.py')


def run(*args):
    done = subprocess.run([sys.executable, '-I', '-B', TOOL, *args], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout, done.stderr


class Vectors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        return run('--file', path)

    def test_refused_sentences(self):
        for text in ('The owner runs the installer.\n',
                     'Run by the OWNER (agents never run it).\n',
                     'The owner signs approval.\n',
                     'A plan is judged as written when the owner names it with --as-written.\n',
                     'The owner gives the go-ahead.\n',
                     'Agents never sign approval.\n',
                     'Only the owner runs `plans_install.py`.\n',
                     'The owner signs the plan.\n',
                     'owner runs plans_install.py.\n',
                     'The owner signs nothing but runs the installer.\n',
                     'The owner never reads it but signs approval.\n',
                     'With no turn open the plan approval waits on the owner.\n',
                     'The owner never runs the installer until he signs the plan approval.\n',
                     'The owner never runs the tool agents never run.\n',
                     'The owner never signs because agents never sign.\n',
                     'The owner never signs the plan yet runs the installer.\n',
                     'No signature except the plan approval waits on the owner.\n',
                     'No agent runs so the installer waits on the owner.\n',
                     'No turn opens but the installer waits on the owner.\n',
                     'The owner does not sign approval and does not run the installer.\n'):
            with self.subTest(text=text):
                code, _, err = self.check('page.md', text)
                self.assertEqual(code, 1)
                self.assertIn('page.md:1:', err)

    def test_kept_sentences(self):
        for text in ('The key is readable by its owner only.\n',
                     'Making a signing key is the owner\'s.\n',
                     'The owner\'s words win.\n',
                     'Owner only: generating or rotating a signing key.\n',
                     'REPO is owner/name on the forge, passed to attest.sh.\n',
                     'An agent runs the installer in a signer turn.\n',
                     'The owner reads the report.\n',
                     'Agents never edit the live checkout.\n',
                     'The owner signs nothing.\n',
                     'The owner never runs `plans_install.py`.\n',
                     'The owner does not sign approval.\n',
                     'No signature waits on the owner.\n',
                     'The owner doesn\u2019t sign approval.\n',
                     'The owner need not run the installer.\n',
                     'The owner must not sign.\n',
                     'Nothing waits for the owner.\n',
                     'The owner will not install it, then agents do.\n'):
            with self.subTest(text=text):
                code, out, err = self.check('page.md', text)
                self.assertEqual((code, err), (0, ''))
                self.assertIn('OK', out)

    def test_sentences_split_and_lines_counted(self):
        code, _, err = self.check('page.md', 'The owner reads this.\n\nThe owner\nsigns it.\n')
        self.assertEqual(code, 1)
        self.assertEqual(err.count('page.md:'), 1)
        self.assertIn('page.md:3:', err)

    def test_python_files_are_read_by_docstring_only(self):
        code, _, err = self.check('mod.py', '"""Module."""\n\ndef f():\n    """The owner signs it."""\n\n'
                                  'X = "The owner signs it."\n# the owner signs it\n')
        self.assertEqual(code, 1)
        self.assertEqual(err.count('mod.py:'), 1)
        self.assertIn('mod.py:4:', err)

    def test_shell_files_are_read_by_leading_comment_only(self):
        code, _, err = self.check('run.sh', '#!/bin/bash\n# The owner signs it.\nset -e\n# the owner signs it\n')
        self.assertEqual(code, 1)
        self.assertIn('run.sh:2:', err)
        self.assertEqual(self.check('ok.sh', '#!/bin/bash\nset -e\n# the owner signs it\n')[0], 0)

    def test_unreadable_file_exits_two(self):
        code, _, err = run('--file', os.path.join(self.tmp.name, 'missing.md'))
        self.assertEqual(code, 2)
        self.assertIn('missing.md', err)

    def test_unparsable_python_exits_two(self):
        self.assertEqual(self.check('bad.py', 'def (:\n')[0], 2)


class Repository(unittest.TestCase):
    def test_the_repository_routes_nothing_to_the_owner(self):
        code, out, err = run()
        self.assertEqual((code, err), (0, ''))
        self.assertIn('OK', out)


if __name__ == '__main__':
    unittest.main()
