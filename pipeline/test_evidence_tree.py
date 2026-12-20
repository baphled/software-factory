"""evidence_tree.py makes a project's tree in the evidence store and lists what it lacks (PLAN-SF-002 KA3, (e) to (o)).

Every spec runs on a temporary evidence root whose path holds a space and, where a commit is read, on a temporary
repository. Two rules keep this file still while the tool grows: no spec calls new-project.sh, and the templates a spec
expects are the tool's own map (`evidence_tree.TEMPLATES`), never a list written here.
"""
import contextlib
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

import evidence_tree
import profile
from test_hook_ci_phases import Stub, toml_gate

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'evidence_tree.py')
SHIPPED = os.path.join(os.path.dirname(HERE), 'templates', 'evidence')
KEYS = {'research': 'Knowledge/Research', 'notes': 'Knowledge/Notes', 'reports': 'Reports'}
ALWAYS = {'attempts': 'Metadata/attempts', 'plans': 'Knowledge/Plans'}  # the blank profile's own
GATE = ['python3', '-I', '$FACTORY_PIPELINE/evidence_tree.py', '--check', '--worktree', '.', '--base', '$FACTORY_BASE_SHA']
STORE = '~/' + 'Dropbox'  # built in two parts: this file never holds what it forbids
TEMPLATE = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'profile.py'), 'template'], capture_output=True,
                          text=True, check=True).stdout


def text(root, gates='', **keys):
    """`profile.py template`'s output with `evidence.root` set, the folder keys given and any gate tables appended."""
    out = TEMPLATE.replace('root = "~/factory/evidence"', 'root = %s' % json.dumps(root), 1)
    for key, value in keys.items():
        out, count = re.subn(r'(?m)^%s = ""' % key, lambda _: '%s = %s' % (key, json.dumps(value)), out)
        assert count == 1, key
    return out.replace('gates = []', '', 1) + '\n' + gates if gates else out


def tree(root):
    """Every folder and file under root, relative to it."""
    return sorted(os.path.relpath(os.path.join(base, name), root)
                  for base, folders, files in os.walk(root) for name in folders + files)


def owed(*keys):
    """What a made tree holds under the root for the blank profile with these folder keys set: each folder, its
    parents, and each template of the tool's own map whose folder is one of them."""
    placed = {'': '', **ALWAYS, **{key: KEYS[key] for key in keys}}
    paths = {os.path.join('blank', *rel.split('/')[:depth]) for rel in placed.values() for depth in range(rel.count('/') + 2)}
    paths |= {os.path.join('blank', placed[key], name) for name, key in evidence_tree.TEMPLATES.items() if key in placed}
    return sorted({path.rstrip('/') for path in paths})


class Tree(Stub):
    def setUp(self):
        super().setUp()
        self.fresh()

    def fresh(self):
        """A new, empty evidence root (its path holds a space)."""
        self.root = tempfile.mkdtemp(prefix='evidence store.', dir=self.tmp)
        self.top = os.path.join(self.root, 'blank')

    def values(self, **keys):
        return profile.validate(tomllib.loads(text(self.root, **keys)), profile.SCHEMA)

    def saved(self, **keys):
        with open(self.root + '.toml', 'w', encoding='utf-8') as handle:
            handle.write(text(self.root, **keys))
        return self.root + '.toml'

    def main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            return evidence_tree.main(list(args)), out.getvalue()

    def tool(self, *args, cwd=None, script=TOOL):
        return subprocess.run([sys.executable, '-I', '-B', script, *args], cwd=cwd or self.tmp, env=self.env,
                              capture_output=True, text=True, timeout=60)

    def link(self):
        """A link to the tool in another folder, as install.sh makes one."""
        os.makedirs(os.path.join(self.tmp, 'links'), exist_ok=True)
        os.symlink(TOOL, os.path.join(self.tmp, 'links', 'evidence_tree.py'))
        return os.path.join(self.tmp, 'links', 'evidence_tree.py')

    def test_e_the_three_keys_are_optional_empty_by_default_and_stay_inside_the_tree(self):
        without = tomllib.loads(re.sub(r'(?m)^(research|notes|reports) = .*\n', '', text(self.root)))
        self.assertFalse(set(KEYS) & set(without['evidence']))
        loaded = profile.validate(without, profile.SCHEMA)['evidence']
        self.assertEqual([loaded[key] for key in KEYS], ['', '', ''])
        for name in ('blank-profile.toml', 'example-profile.toml'):
            with open(os.path.join(HERE, 'testdata', name), 'rb') as handle:
                held = tomllib.load(handle)['evidence']
            self.assertEqual([held[key] for key in KEYS], ['', '', ''], name)
        for key in KEYS:
            for bad in ('/abs', '../out', 'in/../out'):
                with self.subTest(key=key, bad=bad), self.assertRaises(profile.Bad) as refused:
                    self.values(**{key: bad})
                self.assertIn('evidence.' + key, str(refused.exception))

    def test_f_a_run_makes_exactly_the_folders_whose_keys_are_set_and_each_template_of_the_map(self):
        for keys in ((), ('research',), tuple(KEYS)):
            with self.subTest(keys=keys):
                self.fresh()
                made = evidence_tree.make(self.values(**{key: KEYS[key] for key in keys}))
                self.assertEqual(tree(self.root), owed(*keys))
                self.assertLessEqual({os.path.relpath(path, self.root) for path in made}, set(owed(*keys)))
                for path in made:
                    if os.path.isfile(path):
                        with open(path, 'rb') as copy, open(os.path.join(
                                evidence_tree.TEMPLATE_DIR, os.path.basename(path)), 'rb') as source:
                            self.assertEqual(copy.read(), source.read(), path)

    def test_g_a_second_run_changes_nothing_and_an_edited_template_keeps_its_bytes(self):
        values = self.values(**KEYS)
        files = [path for path in evidence_tree.make(values) if os.path.isfile(path)]
        self.assertTrue(files)
        for path in files:
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write('the project edited this\n')
        before = tree(self.root)
        self.assertEqual((evidence_tree.make(values), evidence_tree.missing(values), tree(self.root)), ([], [], before))
        for path in files:
            with open(path, encoding='utf-8') as handle:
                self.assertEqual(handle.read(), 'the project edited this\n', path)

    def test_h_check_names_a_missing_folder_and_template_prints_the_fix_and_creates_nothing(self):
        path = self.saved(**KEYS)
        gone = [made for made in evidence_tree.make(self.values(**KEYS)) if os.path.isfile(made)]
        for made in gone:
            os.remove(made)
        shutil.rmtree(os.path.join(self.top, 'Reports'))
        before = tree(self.root)
        code, out = self.main('--file', path, '--check')
        self.assertEqual((code, tree(self.root)), (1, before), out)
        self.assertEqual(sorted(line[len('missing: '):] for line in out.splitlines() if line.startswith('missing: ')),
                         sorted(gone + [os.path.join(self.top, 'Reports')]))
        self.assertEqual(sum(line.startswith('fix: ') for line in out.splitlines()), 1, out)
        self.assertEqual((self.main('--file', path)[0], self.main('--file', path, '--check')[0]), (0, 0))
        self.assertEqual(tree(self.root), owed(*KEYS))

    def test_f2_one_more_template_in_the_map_and_f_g_and_h_still_hold(self):
        folder = os.path.join(self.tmp, 'templates')
        shutil.copytree(evidence_tree.TEMPLATE_DIR, folder)
        with open(os.path.join(folder, 'ONE-MORE.md'), 'w', encoding='utf-8') as handle:
            handle.write('one more template\n')
        with mock.patch.object(evidence_tree, 'TEMPLATE_DIR', folder), \
                mock.patch.dict(evidence_tree.TEMPLATES, {'ONE-MORE.md': 'research'}):
            for spec in (self.test_f_a_run_makes_exactly_the_folders_whose_keys_are_set_and_each_template_of_the_map,
                         self.test_g_a_second_run_changes_nothing_and_an_edited_template_keeps_its_bytes,
                         self.test_h_check_names_a_missing_folder_and_template_prints_the_fix_and_creates_nothing):
                self.fresh()
                spec()
            self.assertIn('blank/Knowledge/Research/ONE-MORE.md', tree(self.root))  # the map in force was the patched one

    def test_h2_the_printed_fix_runs_as_printed_from_another_folder(self):
        base = self.commit('chore: profile', text(self.root))  # the template's output: only evidence.root differs
        spaced = os.path.join(self.tmp, 'a project')
        self.git('worktree', 'add', '-q', '--detach', spaced)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, '.cache', 'factory')))  # paths.links: nothing is linked
        link = self.link()
        for form, named in ((['--worktree', '.', '--base', base], spaced),
                            (['--file', 'factory.toml'], os.path.join(spaced, 'factory.toml'))):
            with self.subTest(form=form[0]):
                shutil.rmtree(self.top, ignore_errors=True)
                check = self.tool(*form, '--check', cwd=spaced, script=link)
                self.assertEqual((check.returncode, tree(self.root)), (1, []), check.stderr)
                words = shlex.split([line for line in check.stdout.splitlines() if line.startswith('fix: ')][0][5:])
                self.assertEqual(words, ['python3', '-I', os.path.realpath(TOOL), form[0], named] + form[2:])
                made = subprocess.run(words, cwd=self.bin, env=self.env, capture_output=True, text=True, timeout=60)
                self.assertEqual((made.returncode, tree(self.root)), (0, owed()), made.stderr)
                self.assertEqual(self.tool(*form, '--check', cwd=spaced, script=link).returncode, 0)

    def test_i_a_missing_root_is_refused_and_nothing_is_made(self):
        os.rmdir(self.root)
        beside = sorted(os.listdir(self.tmp))
        for check in ([], ['--check']):
            done = self.tool('--file', self.saved(), *check)
            self.assertEqual((done.returncode, done.stdout), (2, ''), done.stderr)
            self.assertIn(self.root, done.stderr)
        for call in (evidence_tree.make, evidence_tree.missing):
            with self.assertRaises(OSError):
                call(self.values())
        self.assertEqual(sorted(set(os.listdir(self.tmp)) - {os.path.basename(self.root) + '.toml'}), beside)

    def test_j_file_works_with_no_repository_and_no_home(self):
        elsewhere = tempfile.mkdtemp(dir=self.tmp)  # no repository, and an environment that names no home
        done = subprocess.run([sys.executable, '-I', '-B', TOOL, '--file', self.saved(reports='Reports')], cwd=elsewhere,
                              env={'PATH': '/nonexistent', 'HOME': elsewhere}, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, tree(self.root), os.listdir(elsewhere)), (0, owed('reports'), []), done.stderr)

    def test_k_worktree_and_base_read_the_profile_at_that_commit(self):
        base = self.commit('chore: profile', text(self.root, research='Knowledge/Research'))
        self.commit('chore: another profile', text(self.root, reports='Reports'))
        done = self.tool('--worktree', self.wt, '--base', base)
        self.assertEqual((done.returncode, tree(self.root)), (0, owed('research')), done.stderr)

    def test_k2_worktree_alone_reads_the_profile_at_head_not_the_working_file(self):
        self.commit('chore: profile', text(self.root, reports='Reports'))
        with open(os.path.join(self.wt, 'factory.toml'), 'w', encoding='utf-8') as handle:
            handle.write(text(self.root, notes='Knowledge/Notes'))  # uncommitted
        done = self.tool('--worktree', self.wt)
        self.assertEqual((done.returncode, tree(self.root)), (0, owed('reports')), done.stderr)

    def test_l_a_folder_that_links_out_of_the_tree_is_refused_and_nothing_is_written(self):
        for linked in ('blank', 'blank/Knowledge'):
            with self.subTest(linked=linked):
                self.fresh()
                outside = tempfile.mkdtemp(dir=self.tmp)
                os.makedirs(os.path.dirname(os.path.join(self.root, linked)), exist_ok=True)
                os.symlink(outside, os.path.join(self.root, linked))
                before = tree(self.root)
                for check in ([], ['--check']):
                    done = self.tool('--file', self.saved(**KEYS), *check)
                    self.assertEqual((done.returncode, done.stdout), (2, ''), done.stderr)
                for call in (evidence_tree.make, evidence_tree.missing):
                    with self.assertRaises(OSError):
                        call(self.values(**KEYS))
                self.assertEqual((os.listdir(outside), tree(self.root)), ([], before))

    def test_m_a_run_through_a_link_copies_the_templates_beside_the_real_file(self):
        self.assertEqual(evidence_tree.TEMPLATE_DIR, SHIPPED)
        done = self.tool('--file', self.saved(), script=self.link())
        self.assertEqual((done.returncode, tree(self.root)), (0, owed()), done.stderr)
        with open(os.path.join(self.top, 'README.md'), 'rb') as copy, open(os.path.join(SHIPPED, 'README.md'), 'rb') as source:
            self.assertEqual(copy.read(), source.read())

    def test_n_the_reported_gate_prints_what_is_missing_and_the_fix_and_stops_nothing(self):
        gate = toml_gate('evidence-tree', GATE, 'pre-push', blocking=False)
        base = self.commit('chore: profile', text(self.root, gates=gate, reports='Reports'))
        evidence_tree.make(self.values(reports='Reports'))
        os.rmdir(os.path.join(self.top, 'Reports'))
        run = self.run_gates('--phase', 'pre-push', '--base', base)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('missing: %s\n' % os.path.join(self.top, 'Reports'), run.stdout)
        self.assertIn('fix: python3 -I %s --worktree' % shlex.quote(os.path.realpath(TOOL)), run.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.top, 'Reports')))

    def test_o_no_template_of_the_tree_names_a_synced_folder(self):
        names = sorted(os.listdir(SHIPPED))
        self.assertIn('README.md', names)
        for name in names:
            with open(os.path.join(SHIPPED, name), encoding='utf-8') as handle:
                self.assertNotIn(STORE, handle.read(), name)

class StoreCheck(Tree):
    """ESS8: with `docs.evidence_check` on, --check runs checks/evidence_docs.py after its own lines."""

    def keyed(self, on=True, **keys):
        """A saved profile with the key set, a made tree and a page in the notes folder that breaks the rules."""
        path = self.saved(notes='Knowledge/Notes', **keys)
        with open(path, encoding='utf-8') as handle:
            body = handle.read()
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(body.replace('columns = 120', 'columns = 120\nevidence_check = %s' % str(on).lower(), 1))
        evidence_tree.make(self.values(notes='Knowledge/Notes', **keys))
        self.page = os.path.join(self.top, 'Knowledge', 'Notes', 'bad.md')
        with open(self.page, 'w', encoding='utf-8') as handle:
            handle.write('no front matter\n')
        return path

    def test_p_key_on_a_bad_page_gives_its_fault_line_and_exit_1_and_nothing_is_written(self):
        path = self.keyed()
        before = (tree(self.root), pathlib.Path(self.page).read_bytes())
        done = self.tool('--file', path, '--check')
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertTrue([line for line in done.stdout.splitlines() if line.startswith(self.page + ':')], done.stdout)
        self.assertNotIn('fix: ', done.stdout)
        self.assertEqual((tree(self.root), pathlib.Path(self.page).read_bytes()), before)

    def test_q_the_missing_file_lines_and_the_fix_come_before_the_page_faults(self):
        path = self.keyed()
        gone = os.path.join(self.top, 'NOTE-TEMPLATE.md')
        os.remove(gone)
        lines = self.tool('--file', path, '--check').stdout.splitlines()
        marks = {name: [n for n, line in enumerate(lines) if line.startswith(name)]
                 for name in ('missing: ', 'fix: ', self.page + ':')}
        self.assertEqual(lines[marks['missing: '][0]], 'missing: ' + gone)
        self.assertTrue(max(marks['missing: ']) < marks['fix: '][0] < marks[self.page + ':'][0], lines)

    def test_r_the_worktree_form_reads_the_profile_at_the_commit(self):
        path = self.keyed()
        with open(path, encoding='utf-8') as handle:
            base = self.commit('chore: profile', handle.read())
        done = self.tool('--worktree', self.wt, '--base', base, '--check')
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(self.page + ':', done.stdout)

    def test_s_key_off_prints_what_it_did_before_the_key_existed(self):
        path = self.keyed(on=False)
        code, out = self.main('--file', path, '--check')
        self.assertEqual((code, out), (0, 'complete: %s\n' % self.top))

    def test_t_a_store_check_that_cannot_run_is_said_so_and_is_not_clean(self):
        path = self.keyed()
        stub = os.path.join(self.tmp, 'stub.py')
        with open(stub, 'w', encoding='utf-8') as handle:
            handle.write('import sys\nprint("no tree", file=sys.stderr)\nsys.exit(2)\n')
        with mock.patch.object(evidence_tree, 'STORE_CHECK', stub):
            code, out = self.main('--file', path, '--check')
        self.assertEqual(code, 2, out)
        self.assertIn('store check cannot run: no tree', out.splitlines())


if __name__ == '__main__':
    unittest.main()
