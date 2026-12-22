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
import front_matter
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


class JobsPage(Tree):
    """The jobs page: `evidence.jobs` names a folder under the root; the tool writes CONTEXT.md there between markers."""

    def setUp(self):
        super().setUp()
        self.jobs = os.path.join(self.root, 'jobs')
        self.page = os.path.join(self.jobs, 'CONTEXT.md')

    def keyed(self, jobs='jobs'):
        body = text(self.root).replace('plans = ', 'jobs = %s\nplans = ' % json.dumps(jobs), 1)
        with open(self.root + '.toml', 'w', encoding='utf-8') as handle:
            handle.write(body)
        return self.root + '.toml', profile.validate(tomllib.loads(body), profile.SCHEMA)

    def job(self, name, decide='A line.\n', *files):
        folder = os.path.join(self.jobs, name)
        os.makedirs(folder, exist_ok=True)
        for file, body in ((('decide.md', decide),) if decide is not None else ()) + tuple((f, 'x') for f in files):
            mode = 'wb' if isinstance(body, bytes) else 'w'
            with open(os.path.join(folder, file), mode) as handle:
                handle.write(body)

    def read(self):
        return pathlib.Path(self.page).read_text(encoding='utf-8')

    def test_three_job_folders_give_three_sorted_rows_and_a_second_run_changes_nothing(self):
        path, values = self.keyed()
        self.job('b-two', 'Second | choice\n', 'notes.md')
        self.job('c-three', 'Third\n', 'a.md', 'z.md')
        self.job('a-one', 'First\n')
        code, out = self.main('--file', path)
        self.assertEqual((code, out.count('made: ' + self.page)), (0, 1), out)
        rows = [line for line in self.read().splitlines() if line.startswith('| ') and 'decide' not in line[:9]]
        self.assertEqual([row.split(' | ')[0] for row in rows[2:]], ['| a-one', '| b-two', '| c-three'])
        self.assertIn('| b-two | Second \\| choice | notes.md |', rows)
        self.assertIn('| c-three | Third | z.md |', rows)
        before = tree(self.root), self.read()
        self.assertEqual((evidence_tree.make(values), (tree(self.root), self.read())), ([], before))

    def test_a_new_folder_makes_check_report_the_page_stale_and_a_missing_page_is_missing(self):
        path, _ = self.keyed()
        self.job('a-one')
        self.assertIn('missing: ' + self.page, self.main('--file', path, '--check')[1])
        self.assertFalse(os.path.exists(self.page))
        self.main('--file', path)
        code, out = self.main('--file', path, '--check')
        self.assertNotIn(self.page, out)
        self.job('b-two')
        code, out = self.main('--file', path, '--check')
        self.assertEqual(code, 1)
        self.assertIn('stale: ' + self.page, out)
        self.assertIn('fix: ', out)

    def test_an_empty_key_makes_no_page(self):
        path, _ = self.keyed('')
        self.job('a-one')
        self.main('--file', path)
        self.assertFalse(os.path.exists(self.page))

    def test_text_outside_the_markers_is_kept(self):
        path, _ = self.keyed()
        self.job('a-one')
        self.main('--file', path)
        mine = 'My heading\n\n' + self.read() + '\nMy footer\n'
        pathlib.Path(self.page).write_text(mine, encoding='utf-8')
        self.job('b-two')
        self.main('--file', path)
        now = self.read()
        self.assertTrue(now.startswith('My heading\n') and now.endswith('\nMy footer\n') and '| b-two |' in now, now)

    def test_bytes_outside_the_markers_are_kept_exactly(self):
        path, _ = self.keyed()
        self.job('a-one')
        self.main('--file', path)
        mine = b'Head \xe9\n' + pathlib.Path(self.page).read_bytes() + b'Foot \xff\n'
        pathlib.Path(self.page).write_bytes(mine)
        self.job('b-two')
        self.main('--file', path)
        now = pathlib.Path(self.page).read_bytes()
        self.assertTrue(now.startswith(b'Head \xe9\n') and now.endswith(b'Foot \xff\n') and b'| b-two |' in now, now)

    def test_a_decide_file_that_is_a_link_is_not_followed(self):
        path, _ = self.keyed()
        outside = os.path.join(self.tmp, 'secret.md')
        pathlib.Path(outside).write_text('SECRET FIRST LINE\n', encoding='utf-8')
        self.job('a-one', None)
        os.symlink(outside, os.path.join(self.jobs, 'a-one', 'decide.md'))
        self.main('--file', path)
        self.assertNotIn('SECRET', self.read())

    def test_a_jobs_folder_that_links_out_of_the_root_is_refused_and_nothing_is_written(self):
        path, _ = self.keyed()
        outside = os.path.join(self.tmp, 'outside')
        os.makedirs(os.path.join(outside, 'a-one'))
        os.symlink(outside, self.jobs)
        code, out = self.main('--file', path)
        self.assertEqual(code, 2, out)
        self.assertEqual((os.listdir(outside), os.path.exists(self.top)), (['a-one'], False))

    def test_a_page_without_markers_is_not_replaced_and_a_notice_says_so(self):
        path, _ = self.keyed()
        self.job('a-one')
        pathlib.Path(self.page).write_text('my own page\n', encoding='utf-8')
        for args in ((), ('--check',)):
            code, out = self.main('--file', path, *args)
            self.assertEqual(code, 0, out)
            self.assertIn('notice: ' + self.page, out)
            self.assertEqual(self.read(), 'my own page\n')

    def test_a_folder_with_no_decide_or_an_undecodable_one_gets_a_row_and_the_later_rows_follow(self):
        path, _ = self.keyed()
        self.job('a-none', None, 'f.md')
        self.job('b-bad', b'\xff\xfe\n')
        self.job('c-fine', 'Fine\n')
        self.assertEqual(self.main('--file', path)[0], 0)
        now = self.read()
        self.assertIn('| a-none | no decide.md | f.md |', now)
        self.assertRegex(now, r'\| b-bad \| decide.md cannot be decoded \|')
        self.assertIn('| c-fine | Fine | decide.md |', now)

    def cell(self, decide):
        """The decision cell of the page's row for a job whose decide note is DECIDE, and the whole row."""
        path, _ = self.keyed()
        self.job('a-one', decide)
        self.assertEqual(self.main('--file', path)[0], 0)
        rows = [line for line in self.read().splitlines() if line.startswith('| a-one ')]
        self.assertEqual(len(rows), 1, rows)
        cells = rows[0].split(' | ')
        return cells[1], rows[0]

    def test_a_note_with_front_matter_gives_the_first_non_blank_line_of_its_body_stripped(self):
        """Red on the base, whose row for a block is `---`."""
        for name, decide, want in (
                ('block', '---\nk: v\n---\nTitle\n', 'Title'),
                ('crlf', '---\r\nk: v\r\n---\r\n  Title  \r\n', 'Title'),
                ('block then blank lines', '---\nk: v\n---\n\n\n  Body line  \nmore\n', 'Body line'),
                ('only a block', '---\nk: v\n---\n', ''),
                ('a block whose value holds a bar', '---\nt: PLAN-SF-001 packet WM1 | x\n---\nPlain\n', 'Plain'),
                ('a bar in the body', '---\nk: v\n---\nA | B\n', 'A \\| B')):
            with self.subTest(name):
                self.fresh()
                self.jobs = os.path.join(self.root, 'jobs')
                self.page = os.path.join(self.jobs, 'CONTEXT.md')
                cell, row = self.cell(decide)
                self.assertEqual(cell, want, row)
                self.assertEqual(row.count(' | '), 2, row)
                self.assertNotIn('packet WM1', row)

    def test_a_note_with_no_block_is_read_as_before(self):
        for name, decide, want in (
                ('blank first line', '\n\n  Second  \nthird\n', 'Second'),
                ('padded first line', '   Padded   \nnext\n', 'Padded'),
                ('dashes mid-body', 'Title\n---\nbody\n---\n', 'Title'),
                ('dashes first, no closing line', '---\nTitle\n', '---'),
                ('empty', '', '')):
            with self.subTest(name):
                self.fresh()
                self.jobs = os.path.join(self.root, 'jobs')
                self.page = os.path.join(self.jobs, 'CONTEXT.md')
                self.assertEqual(self.cell(decide)[0], want, name)

    def test_a_note_whose_later_byte_does_not_decode_gets_the_undecodable_row(self):
        path, _ = self.keyed()
        self.job('a-one', b'---\nk: v\n---\nTitle\n\xff')
        self.main('--file', path)
        self.assertIn('| a-one | decide.md cannot be decoded |', self.read())

    def test_a_reader_that_cannot_load_exits_2_writes_no_page_and_a_note_with_no_block_never_needs_it(self):
        path, _ = self.keyed()
        real = front_matter.importlib.util.spec_from_file_location

        def refuse_reader(name, *args, **kwargs):
            if name == 'front_matter_dataview':
                raise OSError('gone')
            return real(name, *args, **kwargs)

        def run(*args):
            err = io.StringIO()
            with mock.patch.object(front_matter, '_READER', []), \
                    mock.patch.object(front_matter.importlib.util, 'spec_from_file_location', side_effect=refuse_reader), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(err):
                return evidence_tree.main(list(args)), out.getvalue(), err.getvalue()
        self.job('a-one', 'Plain\n')
        for args in ((), ('--check',)):
            code, out, err = run('--file', path, *args)
            self.assertEqual((code, err), (0, ''), out)
        self.job('b-two', '---\nk: v\n---\nTitle\n')
        pathlib.Path(self.page).unlink(missing_ok=True)
        for args in ((), ('--check',)):
            code, out, err = run('--file', path, *args)
            self.assertEqual((code, len(err.splitlines())), (2, 1), (out, err))
            self.assertIn('Dataview reader cannot be loaded', err)
            self.assertFalse(os.path.exists(self.page))

    def stderr_of(self, *args):
        """(exit code, stdout, stderr) of evidence_tree.main(ARGS)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return evidence_tree.main(list(args)), out.getvalue(), err.getvalue()

    def test_a_reader_that_fails_on_its_own_import_still_exits_2_with_one_line_of_stderr(self):
        """The reader prints its own line and exits 2: both scripts fold that text into their one line."""
        path, _ = self.keyed()
        self.job('a-one', '---\nk: v\n---\nTitle\n')
        with mock.patch.object(front_matter, '_READER', []), mock.patch.dict(sys.modules, {'icm': None}):
            for args in ((), ('--check',)):
                code, out, err = self.stderr_of('--file', path, *args)
                self.assertEqual((code, len(err.splitlines())), (2, 1), (out, err))
                self.assertTrue(err.startswith('evidence-tree: '), err)
                self.assertIn('Dataview reader cannot be loaded', err)
                self.assertIn('dataview cannot start', err)
        self.assertFalse(os.path.exists(self.page))

    def test_a_refusal_with_several_faults_prints_one_per_line_as_it_did_before(self):
        path = self.root + '.toml'
        body = text(self.root, research='/absolute', notes='../out')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(body)
        with self.assertRaises(profile.Refusal) as refusal:
            profile.validate_profile(profile.parse(body.encode(), path, path), path, path)
        self.assertGreater(len(str(refusal.exception).splitlines()), 2)
        for args in ((), ('--check',)):
            code, out, err = self.stderr_of('--file', path, *args)
            self.assertEqual((code, out, err), (2, '', 'evidence-tree: %s\n' % refusal.exception))

    def test_a_dotted_name_or_control_character_in_the_first_line_is_kept_with_or_without_a_block(self):
        for name, decide, want in (
                ('dots', '[a](../b.md) ..\n', '[a](../b.md) ..'),
                ('control', 'A\x07B \x01\n', 'A\x07B \x01'),
                ('dots behind a block', '---\nk: v\n---\n../x..\n', '../x..'),
                ('control behind a block', '---\nk: v\n---\nA\x7fB\n', 'A\x7fB')):
            with self.subTest(name):
                self.fresh()
                self.jobs = os.path.join(self.root, 'jobs')
                self.page = os.path.join(self.jobs, 'CONTEXT.md')
                self.assertEqual(self.cell(decide)[0], want, name)
        self.fresh()
        self.jobs = os.path.join(self.root, 'jobs')
        self.page = os.path.join(self.jobs, 'CONTEXT.md')
        path, _ = self.keyed()
        self.job('a..b', 'Plain\n')
        self.assertEqual(self.main('--file', path)[0], 0)
        self.assertIn('| a..b | Plain | decide.md |', self.read())

    def test_a_note_with_no_block_and_crlf_line_ends_is_read_as_before(self):
        self.assertEqual(self.cell('  Title  \r\nnext\r\n')[0], 'Title')

    def test_the_page_is_written_through_a_temporary_file_and_a_rename(self):
        path, values = self.keyed()
        self.job('a-one')
        evidence_tree.make(values)
        old = self.read()
        self.job('b-two')
        with mock.patch.object(evidence_tree.os, 'replace', side_effect=OSError('killed')), \
                self.assertRaises(OSError):
            evidence_tree.make(values)
        self.assertEqual((self.read(), sorted(os.listdir(self.jobs))), (old, sorted(['CONTEXT.md', 'a-one', 'b-two'])))
        with mock.patch.object(evidence_tree.os, 'replace', wraps=os.replace) as renamed:
            evidence_tree.make(values)
        self.assertEqual(renamed.call_args[0][1], self.page)
        self.assertIn('| b-two |', self.read())


if __name__ == '__main__':
    unittest.main()
