"""evidence_migrate.py: copy `SLUG-*` files into the store, prove each by sha256, with --delete remove proved ones."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import evidence_migrate
from test_hook_ci_phases import toml_gate

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'evidence_migrate.py')
TEMPLATE = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'profile.py'), 'template'], capture_output=True,
                          text=True, check=True).stdout
SLUG = 'job-one'
FILES = {SLUG + '-review.txt': b'one\n', SLUG + '-plan.md': b'two two\n', SLUG + '-diff.patch': b'\x00\xff three'}
KEPT = {SLUG + '-queue-msg.txt': b'msg', SLUG + '-gate.log': b'gate output', SLUG + '-rebase.out': b'r'}
OTHERS = {SLUG + '.num': b'7', SLUG + '.sid': b'sid', 'pr-7-attest.argv': b'argv'}
WORD = 'to' + 'ken'  # built in two parts: a name that looks like a credential

def slurp(path):
    with open(path, 'rb') as handle:
        return handle.read()

def write(path, data):
    with open(path, 'wb') as handle:
        handle.write(data)

sha = evidence_migrate.sha

class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='migrate ')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.work = os.path.join(self.top, 'work')
        self.root = os.path.join(self.top, 'evidence')
        os.makedirs(self.work), os.makedirs(os.path.join(self.root, 'blank'))
        self.profile()

    def profile(self, attempts='Metadata/attempts', mode='', cap=None, root=None):
        text = TEMPLATE.replace('root = "~/factory/evidence"', 'root = %s' % json.dumps(root or self.root), 1)
        extra = mode + ('log_max_bytes = %d\n' % cap if cap else '')
        text = text.replace('attempts = "Metadata/attempts"', 'attempts = "%s"\n%s' % (attempts, extra), 1)
        text = re.sub(r'(?m)^work = "[^"]*"', 'work = %s' % json.dumps(self.work), text, count=1)
        gate = toml_gate('g', ['true'], 'pre-push', log='$FACTORY_SLUG-gate.log')
        text = text.replace('gates = []', '', 1) + '\n' + gate
        write(os.path.join(self.top, 'factory.toml'), text.encode())
        return os.path.join(self.top, 'factory.toml')

    def put(self, files):
        for name, data in files.items():
            write(os.path.join(self.work, name), data)

    def run_tool(self, *args, toml=None):
        done = subprocess.run([sys.executable, '-I', TOOL, '--file', toml or self.profile(), *args], cwd=self.top,
                              capture_output=True, check=False)
        lines = [tuple(line.split(' ', 3)) for line in done.stdout.decode().splitlines()]
        return done.returncode, lines, done.stderr.decode()

    def store(self, attempts='Metadata/attempts'):
        return os.path.join(os.path.realpath(self.root), 'blank', attempts, SLUG, 'work')

    def listing(self, folder):
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def tree(self):
        return sorted(os.path.join(base, name) for base, _, names in os.walk(self.top) for name in names)

    def test_three_files_are_copied_with_the_sources_hash_and_a_second_run_says_same(self):
        self.put(FILES)
        code, lines, _ = self.run_tool(SLUG)
        owed = sorted(('copied', sha(d), str(len(d)), n) for n, d in FILES.items())
        self.assertEqual((code, sorted(lines)), (0, owed))
        self.assertEqual(self.listing(self.store()), sorted(FILES))
        for folder in (self.store(), self.work):
            self.assertEqual({n: slurp(os.path.join(folder, n)) for n in FILES}, FILES)
        stamps = lambda: [os.stat(os.path.join(self.store(), n)).st_mtime_ns for n in FILES]  # noqa: E731
        before = stamps()
        code, lines, _ = self.run_tool(SLUG)
        self.assertEqual((code, [line[0] for line in lines], stamps()), (0, ['same'] * 3, before))

    def test_delete_removes_the_three_sources_and_nothing_else_after_a_run_or_alone(self):
        for first in (True, False):
            with self.subTest(after_a_run=first):
                self.put({**FILES, **OTHERS, 'other-review.txt': b'x'})
                if first:
                    self.run_tool(SLUG)
                code, lines, _ = self.run_tool('--delete', SLUG)
                self.assertEqual((code, [line[0] for line in lines]), (0, ['copied' if not first else 'same'] * 3))
                self.assertEqual(self.listing(self.work), sorted([*OTHERS, 'other-review.txt']))
                self.assertEqual({n: slurp(os.path.join(self.store(), n)) for n in FILES}, FILES)
                self.setUp()

    def test_the_keep_list_and_a_gate_log_are_kept_on_both_paths_and_the_rest_is_untouched(self):
        self.put({**FILES, **KEPT, **OTHERS})
        for args in ((SLUG,), ('--delete', SLUG), ('--delete', SLUG)):
            code, lines, _ = self.run_tool(*args)
            self.assertEqual((code, sorted(line[3] for line in lines if line[0] == 'kept')), (0, sorted(KEPT)))
            self.assertEqual(self.listing(self.store()), sorted(FILES))
        self.assertEqual(self.listing(self.work), sorted([*KEPT, *OTHERS]))
        self.assertEqual({n: slurp(os.path.join(self.work, n)) for n in [*KEPT, *OTHERS]}, {**KEPT, **OTHERS})

    def test_the_folder_is_what_the_helper_prints_for_a_default_and_a_renamed_tree(self):
        for attempts in ('Metadata/attempts', 'runs/by-slug'):
            with self.subTest(attempts=attempts):
                self.put(FILES)
                self.run_tool(SLUG, toml=self.profile(attempts))
                out = evidence_migrate.folder_of(self.profile(attempts), SLUG)[1]
                self.assertEqual((out, self.listing(out)), (self.store(attempts), sorted(FILES)))

    def test_an_unusable_root_store_folder_or_slug_exits_2_before_any_copy_and_writes_nothing(self):
        absent = os.path.join(self.top, 'absent')
        outside = os.path.join(self.top, 'elsewhere')
        base = os.path.join(self.root, 'blank', 'Metadata', 'attempts')
        os.makedirs(outside), os.makedirs(base)
        os.symlink(outside, os.path.join(base, SLUG))  # a store folder that is a link out of the tree
        self.put(FILES)
        before = self.tree()
        cases = [(('--delete', SLUG), {}), (('--delete', SLUG), {'toml': self.profile(root=absent)})]
        cases += [(('--delete', '--', slug), {}) for slug in ('a/b', '..', '../x', '.', '', 'a b', '-x')]
        for args, kw in cases:
            with self.subTest(args=args):
                code, lines, err = self.run_tool(*args, **kw)
                self.assertEqual((code, lines, bool(err), self.tree()), (2, [], True, before))
        self.assertEqual((os.listdir(outside), os.path.exists(absent), self.listing(self.work)),
                         ([], False, sorted(FILES)))

    def test_a_longer_slugs_keep_files_and_a_name_with_a_newline_are_kept_and_a_missing_work_folder_exits_2(self):
        longer = {SLUG + '-more-queue-msg.txt': b'm', SLUG + '-more-gate.log': b'g', SLUG + '-more-rebase.out': b'r'}
        self.put({**FILES, **longer, SLUG + '-a\nforged': b'x'})
        for args in ((SLUG,), ('--delete', SLUG)):
            code, lines, _ = self.run_tool(*args)
            self.assertEqual((code, len(lines), sorted(line[3] for line in lines if line[0] == 'kept')),
                             (0, 7, sorted([*longer, SLUG + '-a?forged'])))
        self.assertEqual((self.listing(self.work), self.listing(self.store())),
                         (sorted([*longer, SLUG + '-a\nforged']), sorted(FILES)))
        shutil.rmtree(self.work)
        shutil.rmtree(os.path.dirname(self.store()))
        self.assertEqual((self.run_tool(SLUG)[0], os.path.isdir(self.store())), (2, False))

    def test_a_helper_that_fails_or_prints_nothing_exits_2_before_any_copy(self):
        self.put(FILES)
        tool = os.path.join(self.top, 'pipeline')
        shutil.copytree(HERE, tool, ignore=shutil.ignore_patterns('test_*', '__pycache__'))
        args = [sys.executable, '-I', os.path.join(tool, 'evidence_migrate.py'), '--file', self.profile(), SLUG]
        for body in ('exit 3', 'exit 0', 'echo relative/dir'):
            with self.subTest(body=body):
                write(os.path.join(tool, 'delivery_dir.sh'), ('#!/bin/bash\n' + body + '\n').encode())
                done = subprocess.run(args, capture_output=True, check=False)
                self.assertEqual((done.returncode, done.stdout), (2, b''))
        self.assertEqual(self.listing(os.path.join(self.root, 'blank')), [])

    def hooked(self, after_replace, *args):
        """The tool run in a process where os.replace runs AFTER_REPLACE (a statement on `real`'s result `r`)."""
        hook = ('import os, sys, runpy; real = os.replace\n'
                'def swap(*a):\n    r = real(*a)\n    %s\n    return r\n'
                'os.replace = swap; sys.argv = [%r, "--file", %r, *%r]; sys.path.insert(0, %r)\n'
                'runpy.run_path(%r, run_name="__main__")')
        code = hook % (after_replace, TOOL, self.profile(), list(args), HERE, TOOL)
        return subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, check=False)

    def test_a_store_that_turns_read_only_after_the_first_file_fails_the_rest_and_removes_nothing(self):
        self.put(FILES)
        self.addCleanup(lambda: os.path.isdir(self.store()) and os.chmod(self.store(), 0o700))
        done = self.hooked('os.chmod(os.path.dirname(a[1]), 0o500)', '--delete', SLUG)
        if os.access(self.store(), os.W_OK):
            self.skipTest('the user can write to a read-only folder')
        states = sorted(line.split()[0] for line in done.stdout.decode().splitlines())
        self.assertEqual((done.returncode, states), (1, ['copied', 'failed', 'failed']))
        self.assertEqual(self.listing(self.work), sorted(FILES))

    def test_a_differs_line_a_link_or_a_short_copy_at_a_store_name_blocks_every_removal_and_is_not_replaced(self):
        for kind in ('bytes', 'link', 'short'):
            with self.subTest(kind=kind):
                shutil.rmtree(self.store(), True)
                self.put(FILES)
                held = os.path.join(self.store(), SLUG + '-plan.md')
                if kind == 'short':  # a copy cut short after it was proved
                    self.run_tool(SLUG)
                    os.truncate(held, 3)
                else:
                    os.makedirs(self.store())
                    if kind == 'bytes':
                        write(held, b'other bytes')
                    else:
                        os.symlink(os.path.join(self.work, SLUG + '-plan.md'), held)
                code, lines, _ = self.run_tool('--delete', SLUG)
                owed = {n: 'differs' if 'plan' in n else 'same' if kind == 'short' else 'copied' for n in FILES}
                self.assertEqual((code, {line[3]: line[0] for line in lines}), (1, owed))
                self.assertEqual((self.listing(self.work), os.path.islink(held)), (sorted(FILES), kind == 'link'))
                self.assertEqual(kind == 'bytes' and slurp(held), kind == 'bytes' and b'other bytes')

    def test_the_store_copy_is_hashed_again_before_each_removal(self):
        self.put(FILES)
        self.run_tool(SLUG)
        real, hit = evidence_migrate.again, []
        def again(path, cap):
            if not hit and path.startswith(self.store()):  # the store copy changes after it was proved
                hit.append(path)
                write(path, slurp(path) + b'!')
            return real(path, cap)

        with mock.patch.object(evidence_migrate, 'again', again), mock.patch('sys.stdout'):
            code = evidence_migrate.main(['--file', self.profile(), '--delete', SLUG])
        self.assertEqual((code, len(hit), self.listing(self.work)),
                         (1, 1, [os.path.basename(hit[0])]))  # only the changed copy's source stays

    def test_a_longer_slugs_known_name_is_kept_and_the_slug_part_of_a_name_is_not_scanned(self):
        short, key = SLUG.split('-')[0], 'mon' + 'key'
        mine = {short + '-plan.md': b'p', short + '-three-more.md': b'unknown longer slug'}
        theirs = {SLUG + '-review.txt': b'one', short + '-two-plan.md': b'two', SLUG + '.num': b'7'}
        self.put({**mine, **theirs, key + '-plan.md': b'm'})
        folder = os.path.dirname(os.path.dirname(self.store()))
        os.makedirs(os.path.join(folder, short + '-two'))
        for args in ((short,), ('--delete', short)):
            code, lines, _ = self.run_tool(*args)
            self.assertEqual((code, sorted(line[3] for line in lines if line[0] == 'kept')), (0, sorted(theirs)))
        self.assertEqual((self.listing(os.path.join(folder, short, 'work')), self.listing(self.work)),
                         (sorted(mine), sorted([*theirs, key + '-plan.md'])))
        self.assertEqual(self.run_tool(key)[1][0][0], 'copied')

    def test_a_link_source_and_a_key_like_name_are_kept_and_never_followed(self):
        write(os.path.join(self.top, 'outside.txt'), b'private')
        os.symlink(os.path.join(self.top, 'outside.txt'), os.path.join(self.work, SLUG + '-link.txt'))
        self.put({SLUG + '-' + WORD + '.txt': b'secret', SLUG + '-id.pem': b'pem', SLUG + '-' + WORD.upper(): b's',
                  **FILES})
        code, lines, _ = self.run_tool('--delete', SLUG)
        names = ['-link.txt', '-' + WORD.upper(), '-' + WORD + '.txt', '-id.pem']
        self.assertEqual((code, sorted(line[3] for line in lines if line[0] == 'kept')),
                         (0, sorted(SLUG + n for n in names)))
        link = os.path.islink(os.path.join(self.work, SLUG + '-link.txt'))
        self.assertEqual((self.listing(self.store()), len(self.listing(self.work)), link), (sorted(FILES), 4, True))

    def test_a_file_over_the_cap_is_too_large_and_a_store_file_over_it_is_differs_read_only_to_the_cap(self):
        self.put({**FILES, SLUG + '-big.out': b'x' * 100})
        code, lines, _ = self.run_tool('--delete', SLUG, toml=self.profile(cap=64))
        self.assertEqual((code, [line[0] for line in lines if line[3] == SLUG + '-big.out']), (0, ['too-large']))
        self.assertEqual(self.listing(self.work), [SLUG + '-big.out'])
        self.assertEqual(self.listing(self.store()), sorted(FILES))
        self.setUp()
        self.put({SLUG + '-a.txt': b'small'})
        os.makedirs(self.store())
        write(os.path.join(self.store(), SLUG + '-a.txt'), b'small' + b' ' * 1000)
        code, lines, _ = self.run_tool(SLUG, toml=self.profile(cap=64))
        self.assertEqual((code, [line[0] for line in lines]), (1, ['differs']))

    def test_a_run_killed_after_the_first_rename_leaves_no_half_file(self):
        self.put(FILES)
        done = self.hooked('os._exit(9)', '--delete', SLUG)
        self.assertEqual((done.returncode, self.listing(self.work)), (9, sorted(FILES)))
        stored = self.listing(self.store())
        self.assertEqual((len(stored), set(stored) <= set(FILES)), (1, True))
        self.assertEqual(slurp(os.path.join(self.store(), stored[0])), FILES[stored[0]])

    def test_the_tool_holds_no_list_or_folder_rule_imports_no_signer_and_copies_by_temporary_file_and_rename(self):
        source = slurp(TOOL).decode()
        for text in ('queue-msg', 'rebase.out', '.sid', 'attest.argv', 'Metadata', '/work'):
            self.assertNotIn(text, source)
        self.assertTrue('os.replace' in source and 'mkstemp' in source)
        self.assertNotRegex(source, r'(?m)^(import|from) (attest|signers|signer)')
        self.assertLessEqual(max(len(line) for line in source.splitlines()), 120)

if __name__ == '__main__':
    unittest.main()
