"""The factory's ADR folder (PLAN-SF-002 KA1): the template is n-vyro's MADR 3.0.0 file with four edits, the log lists the
decisions exactly, the folder is tracked and allowed, and no file names the store's path."""
import hashlib
import os
import re
import unittest

import test_layout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, 'docs', 'adr')
TEMPLATE, LOG = os.path.join(FOLDER, 'template.md'), os.path.join(FOLDER, 'README.md')
# The store's path, built in two parts so this file never holds what it forbids.
STORE = b'~/' + b'Dropbox'
TOC, TOCSTOP = '<!-- toc -->', '<!-- tocstop -->'


def read(name):
    with open(os.path.join(FOLDER, name), encoding='utf-8') as handle:
        return handle.read()


def link_targets(text):
    """Every markdown link target, inside a comment or not."""
    return re.findall(r'\]\(([^)\s]+)\)', text)


def decisions():
    return sorted(name for name in os.listdir(FOLDER) if re.fullmatch(r'\d{4}-[a-z0-9-]+\.md', name))


class AdrDocs(unittest.TestCase):
    def test_a_the_template_is_the_n_vyro_file_with_the_four_edits(self):
        text = read('template.md')
        self.assertIn('[YYYY-MM-DD when the decision was made]', text)
        undone = text.replace('{NNNN-title}.md', '0005-example.md').replace(
            'accepted | proposed | deprecated | superseded by', 'accepted | deprecated | superseded by').replace(
            ' | rejected]', ']').replace('when the decision was made', 'when the decision was last updated')
        self.assertEqual(hashlib.sha256(' '.join(undone.split()).encode('utf-8')).hexdigest(),
                         '533f87f246a568a41b2da3344403a0276ed56f5b62cea26fcee3e7ce96618cbd')
        self.assertNotEqual(text, undone)  # the shipped text is not the n-vyro file

    def test_b_every_relative_link_target_in_the_template_is_a_placeholder(self):
        for target in link_targets(read('template.md')):
            if '://' in target or target.startswith('#'):
                continue
            with self.subTest(target=target):
                self.assertIn('{', target)

    def test_c_the_log_lists_exactly_the_decisions_and_the_first_is_accepted(self):
        text = read('README.md')
        block = text.split(TOC, 1)[1].split(TOCSTOP, 1)[0]
        listed = re.findall(r'^\* \[ADR-(\d{4})\]\(<?([0-9a-z-]+\.md)>?\) - (.+) - \[([a-z ]+)\]$', block, re.M)
        names = decisions()
        self.assertEqual([name for _, name, _, _ in listed], names)
        for number, name, heading, status in listed:
            first = read(name).splitlines()[0]
            with self.subTest(name=name):
                self.assertEqual(number, name[:4])
                self.assertEqual(heading.lstrip('# ').strip(), first.lstrip('# ').strip())
                self.assertRegex(read(name), r'(?im)^\*? ?Status: ' + re.escape(status) + r'\s*(<!--.*-->)?\s*$')
        self.assertEqual(dict((name, status) for _, name, _, status in listed)['0001-where-project-records-live.md'],
                         'accepted')
        line = next(l for l in block.splitlines() if 'ADR-0001' in l)
        self.assertLessEqual(len(line.replace('[accepted]', '[superseded by ADR-NNNN]')), 120)

    def test_d_the_layout_specs_pass_with_the_folder_and_need_its_source_entry(self):
        self.assertEqual(test_layout.SOURCE.get('docs/adr'), ('*.md',))
        import subprocess, sys, tempfile, shutil
        copy = tempfile.mkdtemp()
        try:
            tree = os.path.join(copy, 'r')
            subprocess.run(['git', 'clone', '-q', '--no-hardlinks', ROOT, tree], check=True,
                           capture_output=True)
            for rel in ('AGENTS.md', '.gitignore', 'pipeline/test_layout.py', 'stages'):  # the work not yet committed
                src, dst = os.path.join(ROOT, rel), os.path.join(tree, rel)
                shutil.copytree(src, dst, dirs_exist_ok=True) if os.path.isdir(src) else shutil.copy(src, dst)
            shutil.copytree(FOLDER, os.path.join(tree, 'docs', 'adr'), dirs_exist_ok=True)
            subprocess.run(['git', '-C', tree, 'add', '-A'], check=True)  # the new folder, as it will be committed
            run = lambda *a: subprocess.run([sys.executable, '-B', '-m', 'unittest', *a], cwd=tree, capture_output=True, text=True)
            self.assertEqual(run('discover', '-s', 'pipeline', '-p', 'test_layout.py').returncode, 0)
            path = os.path.join(tree, 'pipeline', 'test_layout.py')
            with open(path) as handle:
                text = handle.read()
            with open(path, 'w') as handle:  # the entry alone removed, as the plan's mutant is
                handle.write(text.replace("'docs/adr': ('*.md', ), ", '').replace("'docs/adr': ('*.md',), ", ''))
            self.assertNotEqual(run('discover', '-s', 'pipeline', '-p', 'test_layout.py').returncode, 0)
        finally:
            shutil.rmtree(copy)

    def test_e_no_file_names_the_store_s_path(self):
        for name in sorted(os.listdir(FOLDER)):
            with self.subTest(name=name):
                with open(os.path.join(FOLDER, name), 'rb') as handle:
                    self.assertNotIn(STORE, handle.read())

    def test_f_adr_0001_names_the_gate_that_enforces_the_freeze(self):
        text = ' '.join(read('0001-where-project-records-live.md').split())
        self.assertIn("runs where a change is shipped and again in CI's `Test (gates)` job", text)
        self.assertIn('that CI job is the only control', text)
        self.assertNotIn('a push skips it', text)
        self.assertNotIn('the code review is the control', text)


if __name__ == '__main__':
    unittest.main()
