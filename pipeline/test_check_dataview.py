"""pipeline/checks/dataview.py: the rows of a Dataview query on a fixture git repository of notes and an INDEX.md.

Each spec runs the real script. The subset is TABLE and LIST, one FROM folder, WHERE of = and != and bare fields, SORT
and LIMIT in the order written; anything else is exit 1 naming the clause. Run with `python3 -B -m unittest test_check_dataview`.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'dataview.py')
NOTES = {
    'notes/a.md': '---\nstatus: open\nowner: me\nn: 3\ntags: [x, y]\n---\n# A\n',
    'notes/b.md': '---\nstatus: done\nowner: you\nn: 10.0\n---\n# B\n',
    'notes/d.md': '# D has no front matter\n',
    'notes/e.md': '---\ntitle: "a: b # c"\nstatus: open\nowner: me\nn: 0\n---\n',
    'notes/f.md': '---\nmeta:\n  a: 1\nstatus: open\n---\n',
    'notes/g.md': '---\nowner: a|b\n---\n',
    'notes/sub/c.md': '---\nstatus: open\nowner: you\ntags:\n  - p\n  - q\n---\n',
}
PATHS = sorted(NOTES)
BS = chr(92)  # a backslash, spelled once: markdown escapes are built from it, never hand-counted

class DataviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='dv.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(self.root)
        for args in (['init', '-q'], ['config', 'user.name', 'Synthetic Fixture'],
                     ['config', 'user.email', 'fixture@example.invalid'], ['config', 'commit.gpgsign', 'false']):
            subprocess.check_call(['git', *args], cwd=self.root)
        for name, text in NOTES.items():
            self.write(name, text)

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def write(self, path, data):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as handle:
            handle.write(data if isinstance(data, bytes) else data.encode())

    def run_dv(self, query=None, page='INDEX.md', text=None, add=True, script=SCRIPT, root=None, cwd=None, fmt=None):
        if query is not None or text is not None:
            self.write(page, text if text is not None else '# Index\n\n```dataview\n%s\n```\n' % query)
        if add:
            self.git('add', '-A', '-f')
        argv = [sys.executable, '-I', '-B', script, '--worktree', root or self.root, '--file', page]
        return subprocess.run(argv + (['--format', fmt] if fmt else []), capture_output=True, text=True, timeout=60, cwd=cwd)

    def result(self, query, **kwargs):
        done = self.run_dv(query, **kwargs)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (0, False), done.stderr)
        return json.loads(done.stdout)

    def rows(self, query):
        return self.result(query)[0]['rows']

    def refused(self, done, text=''):
        return (done.returncode, done.stdout, text in done.stderr, 'Traceback' in done.stderr)

    # ---- TABLE and LIST ----------------------------------------------------------------------------

    def test_a_table_prints_the_file_column_then_the_fields_in_path_order(self):
        got = self.result('TABLE status, owner\nFROM "notes"')
        self.assertEqual((got[0]['columns'], [row[0] for row in got[0]['rows']], got[0]['rows'][0]),
                         (['File', 'status', 'owner'], PATHS, ['notes/a.md', 'open', 'me']))

    def test_without_id_drops_the_file_column_and_as_renames_a_column(self):
        got = self.result('TABLE WITHOUT ID status AS "State", owner\nFROM "notes"')
        self.assertEqual((got[0]['columns'], got[0]['rows'][0]), (['State', 'owner'], ['open', 'me']))

    def test_a_missing_field_is_null_and_a_list_and_a_nested_map_have_their_values(self):
        got = self.rows('TABLE WITHOUT ID tags, meta\nFROM "notes"')
        self.assertEqual((got[0], got[2], got[4], got[6]), ([['x', 'y'], None], [None, None], [None, None], [['p', 'q'], None]))

    def test_a_list_lists_the_paths_or_the_field(self):
        self.assertEqual((self.rows('LIST\nFROM "notes"'), self.rows('LIST status FROM "notes" LIMIT 2')),
                         ([[p] for p in PATHS], [['open'], ['done']]))

    def test_file_fields_are_the_name_the_path_the_folder_and_the_link(self):
        got = self.result('TABLE WITHOUT ID file.name, file.path, file.folder, file.link\nFROM "notes"')[0]['rows'][-1]
        self.assertEqual(got, ['c', 'notes/sub/c.md', 'notes/sub', 'notes/sub/c.md'])

    def test_keywords_in_any_case_and_clauses_on_one_line_or_several(self):
        a = self.rows('table status from "notes" where status = "open" sort status desc limit 1')
        b = self.rows('TABLE status\nFROM "notes"\nWHERE status = "open"\nSORT status DESC\nLIMIT 1')
        self.assertEqual((a, a == b), ([['notes/a.md', 'open']], True))

    def test_a_label_holding_from_and_an_escaped_quote_does_not_end_the_select(self):
        got = self.result('TABLE status AS "x, FROM \\"y\\"", owner FROM "notes" LIMIT 1')[0]
        self.assertEqual((got['columns'], got['rows']), (['File', 'x, FROM "y"', 'owner'], [['notes/a.md', 'open', 'me']]))

    # ---- WHERE, SORT, LIMIT ----------------------------------------------------------------------

    def where(self, condition):
        return [row[0] for row in self.rows('LIST\nFROM "notes"\nWHERE %s' % condition)]

    def test_where_equals_not_equals_bare_and_negated(self):
        self.assertEqual((self.where('status = "done"'), self.where('owner != "me"'), self.where('!owner')),
                         (['notes/b.md'], ['notes/b.md', 'notes/d.md', 'notes/f.md', 'notes/g.md', 'notes/sub/c.md'],
                          ['notes/d.md', 'notes/f.md']))  # `!=` is the negation of `=`: a missing field differs

    def test_a_number_equals_a_number_whatever_its_spelling_and_never_a_string_and_a_bare_field_is_not_zero(self):
        self.assertEqual((self.where('n = 10'), self.where('n = 3.0'), self.where('n = "3"'), self.where('n')),
                         (['notes/b.md'], ['notes/a.md'], [], ['notes/a.md', 'notes/b.md']))

    def test_a_quoted_value_with_a_colon_a_hash_and_an_equals_is_one_literal(self):
        self.assertEqual(self.where('title = "a: b # c"'), ['notes/e.md'])

    def test_and_binds_tighter_than_or(self):
        self.assertEqual(self.where('status = "done" OR status = "open" AND owner = "me"'), ['notes/a.md', 'notes/b.md', 'notes/e.md'])

    def test_sort_by_two_keys_with_nulls_last_ascending_and_first_descending(self):
        by_two = [row[0] for row in self.rows('LIST FROM "notes" SORT status ASC, owner DESC')]
        by_n = [row[0] for row in self.rows('LIST FROM "notes" SORT n DESC')]
        self.assertEqual((by_two, by_n), (
            ['notes/b.md', 'notes/f.md', 'notes/sub/c.md', 'notes/a.md', 'notes/e.md', 'notes/d.md', 'notes/g.md'],
            ['notes/d.md', 'notes/f.md', 'notes/g.md', 'notes/sub/c.md', 'notes/b.md', 'notes/a.md', 'notes/e.md']))

    def test_ties_keep_path_order_and_limit_cuts_after_sorting(self):
        got = self.rows('LIST FROM "notes" WHERE status = "open" SORT status')
        self.assertEqual(([row[0] for row in got], self.rows('LIST FROM "notes" LIMIT 0'),
                          len(self.rows('LIST FROM "notes" LIMIT 3'))), (['notes/a.md', 'notes/e.md', 'notes/f.md', 'notes/sub/c.md'], [], 3))

    def test_two_blocks_print_two_results_in_order(self):
        got = self.result(None, text='# I\n\n```dataview\nLIST\nFROM "notes" LIMIT 1\n```\n\n```dataview\nTABLE status\nFROM "notes" LIMIT 1\n```\n')
        self.assertEqual([r['columns'] for r in got], [['File'], ['File', 'status']])

    # ---- found by the checker: digits, dashes, clause order, front-matter forms, whitespace ---------------

    def only(self, files, query):
        """The rows of `query` over `files` ({name: front matter body}) alone in a folder `t`."""
        for name, body in files.items():
            self.write('t/%s.md' % name, '---\n%s\n---\n' % body)
        return self.rows(query)

    def test_a_digit_run_longer_than_the_integer_limit_never_crashes_and_the_json_stays_valid(self):
        digits = '9' * 5000
        self.write('t/a.md', '---\nn: %s\nf: %s.5\n---\n' % (digits, '9' * 400))
        for query in ('TABLE n, f FROM "t"', 'LIST FROM "t" WHERE n = %s' % digits, 'LIST FROM "t" LIMIT %s' % digits):
            with self.subTest(query=query[:30]):
                done = self.run_dv(query)
                self.assertEqual(('Traceback' in done.stderr, done.returncode in (0, 1), 'Infinity' in done.stdout), (False, True, False))

    def test_a_key_with_a_dash_is_a_field_not_a_keyword(self):
        self.assertEqual(self.only({'a': 'from-date: 2024-01-05\nsort-key: 2'}, 'TABLE WITHOUT ID from-date, sort-key FROM "t"'),
                         [['2024-01-05', 2]])

    def test_the_clauses_run_in_the_order_they_are_written(self):
        files = {'a': 'v: 3', 'b': 'v: 1', 'c': 'v: 2'}
        first = [row[0] for row in self.only(files, 'LIST FROM "t" LIMIT 2 SORT v')]
        second = [row[0] for row in self.rows('LIST FROM "t" SORT v LIMIT 2')]
        third = [row[0] for row in self.rows('LIST FROM "t" WHERE v = 1 OR v = 2 SORT v DESC LIMIT 1')]
        self.assertEqual((first, second, third), (['t/b.md', 't/a.md'], ['t/b.md', 't/c.md'], ['t/c.md']))

    def test_front_matter_forms_the_checker_found_misread(self):
        files = {'a': 'due: # TODO\nitems: [a, b] # c\nesc: "a\\"b"\nsq: \'it\'\'s\'\nq: ["x, y", \'z, w\', v]\nlit: |\n  text\n  more\nfold: >-\n  folded\nflow: {a: 1}\nk1:\n  # comment\n  - a\n  - b\nk3:\n  - c\n  # mid\n\n  - d\nafter: ok'}
        got = self.only(files, 'TABLE WITHOUT ID due, items, esc, sq, q, lit, fold, flow, k1, k3, after FROM "t"')
        self.assertEqual(got, [[None, ['a', 'b'], 'a"b', "it's", ['x, y', 'z, w', 'v'], None, None, None, ['a', 'b'], ['c', 'd'], 'ok']])

    def test_a_long_run_of_whitespace_in_the_query_is_read_in_linear_time(self):
        space, started = ' ' * 150000, time.monotonic()
        for query in ('TABLE status' + space + 'AS "x"\nFROM "notes"', 'LIST FROM "notes" WHERE status' + space + '= "open"',
                      'LIST FROM "notes" WHERE status = "open"' + space + 'OR status = "done"', 'LIST' + '\n' * 150000 + 'FROM "notes"'):
            self.assertEqual(self.run_dv(query).returncode, 0)
        self.assertLess(time.monotonic() - started, 20)

    def test_spaces_inside_a_quoted_string_are_kept(self):
        self.write('t/a.md', '---\ntitle: "a   b"\n---\n')
        self.assertEqual(self.rows('LIST FROM "t" WHERE title = "a   b"'), [['t/a.md']])

    # ---- what is outside the subset -----------------------------------------------------------------

    def test_each_clause_outside_the_subset_exits_1_naming_it_with_empty_stdout(self):
        cases = {'GROUP BY': 'TABLE status\nFROM "notes"\nGROUP BY status', 'FLATTEN': 'TABLE status\nFROM "notes"\nFLATTEN tags',
                 'TASK': 'TASK\nFROM "notes"', 'CALENDAR': 'CALENDAR file.ctime\nFROM "notes"', 'tag': 'LIST\nFROM #tag',
                 'OR': 'LIST\nFROM "a" OR "b"', 'FROM': 'LIST', 'LIMIT': 'LIST\nFROM "notes"\nLIMIT x',
                 'duplicate LIMIT': 'LIST\nFROM "notes"\nLIMIT 1\nLIMIT 2', 'duplicate SORT': 'LIST\nFROM "notes"\nSORT a\nSORT b',
                 'WITHOUT ID': 'LIST WITHOUT ID\nFROM "notes"', 'signed': 'LIST\nFROM "notes"\nWHERE n = -1',
                 'function': 'LIST\nFROM "notes"\nWHERE length(tags) = 2', 'operator': 'LIST\nFROM "notes"\nWHERE n > 1',
                 'sum': 'TABLE a + b\nFROM "notes"', 'second select': 'TABLE a\nTABLE b\nFROM "notes"',
                 'parenthesis': 'LIST\nFROM "notes"\nWHERE (n = 1)', 'two FROM': 'LIST\nFROM "notes"\nFROM "notes"'}
        for name, query in cases.items():
            with self.subTest(name=name):
                done = self.run_dv(query)
                self.assertEqual((done.returncode, done.stdout, 'Traceback' in done.stderr, 'unsupported' in done.stderr.lower()),
                                 (1, '', False, True), done.stderr)

    def test_a_folder_that_leaves_the_root_or_holds_no_tracked_page_exits_1(self):
        for folder in ('../x', 'nowhere', '/etc', 'notes/../..'):
            with self.subTest(folder=folder):
                self.assertEqual(self.refused(self.run_dv('LIST\nFROM "%s"' % folder))[:2], (1, ''))

    # ---- the page, the index and the failure modes -----------------------------------------------------

    def test_a_page_that_is_untracked_has_no_block_or_is_unmerged_or_a_link_exits_1(self):
        self.write('INDEX.md', '# I\n\n```dataview\nLIST\nFROM "notes"\n```\n')
        untracked = self.run_dv(page='INDEX.md', add=False)
        self.write('NOBLOCK.md', '# I\n\nnothing\n')
        noblock = self.run_dv(page='NOBLOCK.md')
        os.symlink('NOBLOCK.md', os.path.join(self.root, 'LINK.md'))
        linked = self.run_dv(page='LINK.md')
        self.assertEqual([self.refused(d)[:1] + self.refused(d)[3:] for d in (untracked, noblock, linked)], [(1, False)] * 3)

    def test_a_bad_worktree_is_refused_before_a_bad_page(self):
        done = self.run_dv(page='nope.md', root=os.path.join(self.tmp, 'nowhere'))
        self.assertEqual((done.returncode, 'not a directory' in done.stderr), (2, True))

    def tracked_index(self, query='LIST\nFROM "notes"'):
        self.write('INDEX.md', '# I\n\n```dataview\n%s\n```\n' % query)
        self.git('add', '-A', '-f')

    def test_a_page_on_disk_but_not_in_the_index_is_not_a_row_and_a_deleted_tracked_page_still_is(self):
        self.write('notes/loose.md', '---\nstatus: open\n---\n')
        self.write('notes/zzz.md', '---\nstatus: open\n---\n')
        self.tracked_index()
        self.git('reset', '-q', 'notes/loose.md')
        os.remove(os.path.join(self.root, 'notes', 'zzz.md'))
        got = [row[0] for row in json.loads(self.run_dv(add=False).stdout)[0]['rows']]
        self.assertEqual(('notes/loose.md' in got, 'notes/zzz.md' in got), (False, True))

    def test_a_linked_or_gitlinked_page_is_not_a_row_source(self):
        os.symlink('a.md', os.path.join(self.root, 'notes', 'link.md'))
        self.tracked_index()
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,notes/mod.md' % self.git('hash-object', '-w', 'notes/a.md'))
        got = [row[0] for row in json.loads(self.run_dv(add=False).stdout)[0]['rows']]
        self.assertEqual(('notes/link.md' in got, 'notes/mod.md' in got, len(got)), (False, False, len(PATHS)))

    def test_non_utf8_content_and_a_non_utf8_path_never_crash_either_format(self):
        self.write('notes/bad.md', b'---\nstatus: \xff\xfe\n---\n')
        fd = os.open(os.path.join(os.fsencode(self.root), b'notes', b'\xff.md'), os.O_CREAT | os.O_WRONLY)
        os.write(fd, b'---\nstatus: open\n---\n')
        os.close(fd)
        done = self.run_dv('TABLE status\nFROM "notes"')
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (0, False), done.stderr)

    def test_a_one_megabyte_line_in_the_block_and_five_thousand_pages_are_read_in_time(self):
        for number in range(5000):
            self.write('many/p%05d.md' % number, '---\nn: %d\n---\n' % number)
        started = time.monotonic()
        done = self.run_dv('TABLE n AS "' + 'x' * 1000000 + '"\nFROM "many"\nSORT n DESC\nLIMIT 2')
        self.assertEqual((done.returncode, json.loads(done.stdout)[0]['rows'][0][1:], time.monotonic() - started < 20), (0, [4999], True))

    def test_a_failed_git_call_is_exit_1_without_a_traceback(self):
        self.write('INDEX.md', '# I\n\n```dataview\nLIST\nFROM "notes"\n```\n')
        self.git('add', '-A', '-f')
        with open(os.path.join(self.root, '.git', 'index'), 'wb') as handle:
            handle.write(b'not an index')
        self.assertEqual(self.refused(self.run_dv(add=False))[0::3], (1, False))

    def test_a_lone_copy_of_the_script_cannot_start_and_exits_2_without_a_traceback(self):
        lone = os.path.join(self.tmp, 'lone', 'dataview.py')
        os.makedirs(os.path.dirname(lone))
        shutil.copy(SCRIPT, lone)
        done = self.run_dv('LIST\nFROM "notes"', script=lone)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr, 'icm.py' in done.stderr), (2, False, True))

    def test_a_folder_of_pages_over_the_byte_limit_is_refused_before_any_page_is_read(self):
        sys.path.insert(0, os.path.join(HERE, 'checks'))
        import dataview
        self.addCleanup(sys.path.remove, os.path.join(HERE, 'checks'))
        self.run_dv('LIST\nFROM "notes"')
        old, dataview.MAX_BYTES = dataview.MAX_BYTES, 100
        self.addCleanup(setattr, dataview, 'MAX_BYTES', old)
        with self.assertRaises(dataview.icm.Cannot) as caught:
            dataview.evaluate(self.root, 'INDEX.md')
        self.assertIn('over the', str(caught.exception))

    def test_an_unclosed_quote_and_fifty_thousand_escaped_quotes_are_read_in_linear_time(self):
        started = time.monotonic()
        done = self.run_dv('TABLE status AS "x' + '\\"' * 50000 + '\nFROM "notes"')
        self.assertEqual((done.returncode in (0, 1), 'Traceback' in done.stderr, time.monotonic() - started < 10), (True, False, True))

    def md(self, query, files=None, raw=False):
        """The markdown output of `query` (a string, or a list of blocks) over `files` under `t/`: text, or raw bytes."""
        for name, body in (files or {}).items():
            self.write('t/%s.md' % name, body if raw else '---\n%s\n---\n' % body)
        blocks = query if isinstance(query, list) else [query]
        self.write('INDEX.md', '# I\n\n' + ''.join('```dataview\n%s\n```\n\n' % block for block in blocks))
        self.git('add', '-A', '-f')
        done = subprocess.run([sys.executable, '-I', '-B', SCRIPT, '--worktree', self.root, '--file', 'INDEX.md', '--format', 'md'],
                              capture_output=True, timeout=60)
        self.assertEqual((done.returncode, b'Traceback' in done.stderr), (0, False), done.stderr)
        return done.stdout if raw else done.stdout.decode()

    def test_a_table_and_a_list_with_and_without_a_field_print_as_markdown_tables(self):
        self.assertEqual(self.md('TABLE status FROM "notes" LIMIT 2'),
                         '| File | status |\n| --- | --- |\n| notes/a.md | open |\n| notes/b.md | done |\n')
        self.assertEqual(self.md('LIST status FROM "notes" LIMIT 1'), '| status |\n| --- |\n| open |\n')
        self.assertEqual(self.md('LIST FROM "notes" LIMIT 1'), '| File |\n| --- |\n| notes/a.md |\n')

    def test_cells_escape_backslashes_then_pipes_and_turn_a_newline_into_a_space(self):
        files = {'a': 'pipe: "a|b"\nboth: "a\\\\|b"\nline: "x\\ny"\nback: "a\\\\b"',
                 'b': 'v: [x, y]\nflag: true\nmissing: null', 'c': 'k: " spaced "', 'd': 'v: [1, "a, b"]'}

        def row(name, fields):
            return self.md('TABLE WITHOUT ID %s FROM "t" WHERE file.name = "%s"' % (fields, name), files).splitlines()[2]
        # a pipe, a backslash then a pipe, a newline, a backslash: each as markdown escapes it
        self.assertEqual(row('a', 'pipe, both, line, back'), '| a' + BS + '|b | a' + 3 * BS + '|b | x y | a' + 2 * BS + 'b |')
        self.assertEqual(row('b', 'v, flag, missing'), '| x, y | true |  |')
        self.assertEqual(row('c', 'k'), '|  spaced  |')  # YAML strips the quotes; the edge spaces stay
        self.assertEqual(row('d', 'v'), '| 1, a, b |')
        self.write('t/m.md', '---\nv: [true, false, null, x]\n---\n')
        self.assertEqual(row('m', 'v'), '| true, false, , x |')  # list items get the same mapping as cells

    def test_a_label_holding_a_pipe_zero_columns_and_zero_rows(self):
        self.assertEqual((self.md('TABLE status AS "a|b" FROM "notes" LIMIT 1').splitlines()[0],
                          self.md('TABLE WITHOUT ID FROM "notes"'), self.md('TABLE status FROM "notes" WHERE status = "no"')),
                         ('| File | a' + BS + '|b |', '|  |\n| --- |\n', '| File | status |\n| --- | --- |\n'))

    def test_two_blocks_are_separated_by_one_blank_line(self):
        self.assertEqual(self.md(['LIST FROM "notes" LIMIT 1', 'TABLE status FROM "notes" LIMIT 1']).count('\n\n'), 1)

    def test_a_non_utf8_path_name_never_raises_in_markdown(self):
        fd = os.open(os.path.join(os.fsencode(self.root), b'notes', b'\xff.md'), os.O_CREAT | os.O_WRONLY)
        os.write(fd, b'---\nstatus: open\n---\n')
        os.close(fd)
        rows = self.md('TABLE status FROM "notes"', raw=True).splitlines()
        self.assertIn(rb'| notes/\udcff.md | open |', rows)  # the name git reports as a surrogate escape, escaped once more

    def test_markdown_output_is_built_before_it_is_written_and_the_format_is_checked(self):
        late = self.run_dv(None, text='# I\n\n```dataview\nLIST FROM "notes"\n```\n\n```dataview\nLIST FROM "notes" GROUP BY status\n```\n', fmt='md')
        bad = self.run_dv('LIST FROM "notes"', fmt='table')
        self.assertEqual((late.returncode, late.stdout, 'Traceback' in late.stderr, bad.returncode, 'Traceback' in bad.stderr),
                         (1, '', False, 2, False))

    def test_the_run_changes_neither_the_status_nor_the_index(self):
        self.run_dv('LIST\nFROM "notes"')
        before = (self.git('status', '--porcelain'), self.git('ls-files', '-s'))
        self.run_dv(add=False)
        self.assertEqual((self.git('status', '--porcelain'), self.git('ls-files', '-s')), before)


if __name__ == '__main__':
    unittest.main()
