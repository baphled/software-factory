"""The links checker (`_tools/links.py`, copied from the ICM skill, MIT) finds no broken link or input path in this
repository, and skips a `$VAR` placeholder the way it skips a `{placeholder}`, while still reporting a real break."""

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKER = os.path.join(ROOT, '_tools', 'links.py')


def load_module():
    """Import _tools/links.py by path, as the gate will; the stdout it writes while importing is returned too."""
    spec = importlib.util.spec_from_file_location('links_under_test', CHECKER)
    module = importlib.util.module_from_spec(spec)
    out = io.StringIO()
    out.reconfigure = lambda **kwargs: out.write('reconfigure %r' % kwargs)  # an import must not touch the stream
    with contextlib.redirect_stdout(out):
        spec.loader.exec_module(module)
    return module, out.getvalue()


def make_tree(root, files, links=()):
    """Write files (path -> text) and symlinks (path -> target) under root; return the tracked set of the files."""
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, path)) or root, exist_ok=True)
        with open(os.path.join(root, path), 'w', encoding='utf-8') as handle:
            handle.write(text)
    for path, target in links:
        os.symlink(target, os.path.join(root, path))
    return set(files) | {path for path, _ in links}


def run(root):
    """Run the checker on a tree in isolated mode; return (exit code, output lines)."""
    done = subprocess.run([sys.executable, '-I', CHECKER, root], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout.splitlines()


class LinksTest(unittest.TestCase):
    def test_the_repository_has_no_broken_link_or_input_path(self):
        code, lines = run(ROOT)
        self.assertEqual((code, lines[:-1]), (0, []))

    def test_a_dollar_variable_in_a_link_or_an_input_is_skipped_and_a_real_break_is_not(self):
        with tempfile.TemporaryDirectory() as tree:
            with open(os.path.join(tree, 'page.md'), 'w', encoding='utf-8') as handle:
                handle.write('# Page\n\nSee [work]($W/body.md) and [gone](missing.md).\n\n## Inputs\n'
                             '- Reference: `$W/$K.sid`\n- Reference: `nowhere/file.md`\n')
            code, lines = run(tree)
        self.assertEqual((code, lines[:-1]), (1, ['page.md: missing.md', 'page.md: input `nowhere/file.md`']))


class ScanTest(unittest.TestCase):
    def tracked_scan(self, files, tracked=None, links=(), outside=()):
        """Scan a tree in tracked mode (tracked defaults to every file written); `outside` files sit beside the root."""
        with tempfile.TemporaryDirectory() as top:
            root = os.path.join(top, 'root')
            os.mkdir(root)
            for name in outside:
                make_tree(top, {name: 'x\n'})
            every = make_tree(root, files, links)
            module, _ = load_module()
            return module.scan(root, tracked=every if tracked is None else tracked)

    def test_importing_the_module_writes_nothing(self):
        self.assertEqual(load_module()[1], '')

    def test_scan_gives_the_broken_list_the_command_line_prints(self):
        text = '# Page\n\nSee [gone](missing.md).\n\n## Inputs\n- Reference: `nowhere/file.md`\n'
        with tempfile.TemporaryDirectory() as tree:
            make_tree(tree, {'page.md': text})
            got = load_module()[0].scan(tree)
        self.assertEqual(got.broken, ['page.md: missing.md', 'page.md: input `nowhere/file.md`'])

    def test_an_existing_untracked_target_is_not_tracked(self):
        got = self.tracked_scan({'a.md': '[b](b.md)\n', 'b.md': '# b\n'}, tracked={'a.md'})
        self.assertEqual(got.broken, ['a.md: b.md (not tracked)'])

    def test_a_target_outside_the_root_is_broken_whether_it_exists_or_not(self):
        for target in ('../outside.md', '/etc/hosts', '..%2Foutside.md'):
            with self.subTest(target=target):
                got = self.tracked_scan({'a.md': '[x](%s)\n' % target}, outside=('outside.md',))
                self.assertEqual(got.broken, ['a.md: %s (leaves the root)' % target])

    def test_a_tracked_symlink_to_a_file_outside_leaves_the_root(self):
        got = self.tracked_scan({'a.md': '[x](link.md)\n'}, links=[('link.md', '../outside.md')], outside=('outside.md',))
        self.assertEqual(got.broken, ['a.md: link.md (leaves the root)'])

    def test_an_import_of_a_home_or_absolute_path_leaves_the_root(self):
        got = self.tracked_scan({'a.md': '@/etc/x.md\n@~/x.md\n'})
        self.assertEqual(got.broken, ['a.md: /etc/x.md (leaves the root)', 'a.md: ~/x.md (leaves the root)'])

    def test_an_input_path_outside_the_root_leaves_the_root(self):
        got = self.tracked_scan({'a.md': '## Inputs\n- Working: `../x.md`\n'}, outside=('x.md',))
        self.assertEqual(got.broken, ['a.md: input `../x.md` (leaves the root)'])

    def test_a_non_reference_input_passes_only_when_its_folder_holds_a_tracked_file(self):
        page = '## Inputs\n- Working: `jobs/new.md`\n'
        self.assertEqual(self.tracked_scan({'a.md': page, 'jobs/old.md': '# o\n'}).broken, [])
        self.assertEqual(self.tracked_scan({'a.md': page}).broken, ['a.md: input `jobs/new.md`'])

    def test_edges_hold_a_link_and_an_import(self):
        got = self.tracked_scan({'a.md': '[b](b.md)\n', 'b.md': '@AGENTS.md\n', 'AGENTS.md': '# a\n'})
        self.assertEqual(sorted(set(got.edges)), [('a.md', 'b.md'), ('b.md', 'AGENTS.md')])

    def test_tracked_mode_skips_archives_and_dot_folders(self):
        bad = '[x](missing.md)\n'
        got = self.tracked_scan({'_archive/x.md': bad, '.github/x.md': bad, 'ok.md': '# ok\n'})
        self.assertEqual((got.files, got.broken), (['ok.md'], []))


if __name__ == '__main__':
    unittest.main()
