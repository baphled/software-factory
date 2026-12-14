"""pipeline/checks/adr.py: the ADR gate (an accepted decision is frozen) on real git repositories.

Each spec builds a temporary repository whose base commit holds eight ADRs (one per case the rules tell apart), makes
one change, commits it and runs the check as a program: exit 0 allowed, 1 a rule broken or the data unusable. The rules
and `adr.dir` come from the profile at --base; the ADRs come from commits, never the index. The letters are those of
PLAN-SF-002's KA2a and KA2b. Run as `python3 -B -m unittest discover -s pipeline -p 'test_check_adr.py'`.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LINKS = os.path.expanduser('~/Dropbox/software-factory/_tools/links.py')
LOG = '# Log\n\nthe header\n\n<!-- toc -->\n<!-- tocstop -->\n\nthe footer\n'
SCRIPT = os.path.join(HERE, 'checks', 'adr.py')
GATES = os.path.join(HERE, 'gates.py')
sys.path.insert(0, HERE)
import profile  # noqa: E402  (the factory's loader)

D = 'docs/adr/'
FILES = {'0001-first.md': 'accepted', '0002-second.md': 'accepted', '0003-third.md': 'proposed',
         '0004-fourth.md': 'rejected', '0005-fifth.md': 'deprecated', '0006-sixth.md': 'superseded by ADR-0002',
         '0007-seventh.md': 'superseded by ADR-0008', '0008-eighth.md': 'accepted'}


def text(status='accepted', title='Title', body='the body line', date='2026-01-01'):
    return '# %s\n\n* Status: %s\n* Date: %s\n\n## Context\n\n%s\n' % (title, status, date, body)


def toml_for(directory, gate=''):
    """The blank profile with `adr.dir` set (None: no [adr] table) and the gate table appended."""
    with open(os.path.join(HERE, 'testdata', 'blank-profile.toml'), encoding='utf-8') as handle:
        out = handle.read()
    out = re.sub(r'\[adr\][^\n]*\ndir = ""[^\n]*\n\n', '' if directory is None else '[adr]\ndir = "%s"\n\n' % directory, out)
    if directory and not gate:  # a profile that names a folder holds the gate (the profile rule); these specs call adr.py
        gate = '\n[[gates]]\nname = "adr"\nphase = "pre-push"\nblocking = true\nargv = %s\n' % json.dumps(
            profile.ADR_GATE_INSTALLED['argv'])
    return out.replace('gates = []', '') + gate if gate else out


class AdrTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='adr.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(self.root)
        self.git('init', '-q')
        for key, value in (('user.name', 'Synthetic Fixture'), ('user.email', 'fixture@example.invalid'),
                           ('commit.gpgsign', 'false')):
            self.git('config', key, value)
        self.write('factory.toml', toml_for('docs/adr'))
        self.write(D + 'template.md', '# Template\n')
        self.write(D + 'README.md', LOG)
        for name, status in FILES.items():
            self.write(D + name, text(status, title=name[5:-3]))
        self.base = self.commit('base')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

    def write(self, path, data):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as handle:
            handle.write(data if isinstance(data, bytes) else data.encode())

    def read(self, path):
        with open(os.path.join(self.root, path), encoding='utf-8') as handle:
            return handle.read()

    def commit(self, message='step', log=True):
        """Commit the working files; with `log`, then fold in the log `--write-log` writes for that commit (when it can)."""
        self.git('add', '-A')
        self.git('commit', '--allow-empty', '-qm', message)
        if log and self.write_log().returncode == 0:
            self.git('add', D + 'README.md')
            self.git('commit', '--amend', '--no-edit', '-q')
        return self.git('rev-parse', 'HEAD')

    def write_log(self, *extra):
        return subprocess.run([sys.executable, '-I', '-B', SCRIPT, '--write-log', '--worktree', self.root, *extra],
                              capture_output=True, text=True, timeout=60)

    def reset(self):
        self.git('reset', '-q', '--hard', self.base)
        self.git('clean', '-qfd')

    def run_check(self, base=None, *extra):
        return subprocess.run([sys.executable, '-I', '-B', SCRIPT, '--base', base or self.base, '--worktree', self.root,
                               *extra], capture_output=True, text=True, timeout=60)

    def verdict(self, done, needle=''):
        return (done.returncode, needle in done.stderr)

    def change(self, name, status=None, **kwargs):
        """Commit ADR `name` rewritten with a status (its own when None) and the text fields of `text`."""
        kwargs.setdefault('title', name[5:-3])
        self.write(D + name, text(FILES.get(name, 'accepted') if status is None else status, **kwargs))
        return self.commit()

    def passes(self, name, status=None, **kwargs):
        self.change(name, status, **kwargs)
        done = self.run_check()
        self.assertEqual((done.returncode, done.stderr), (0, ''), name)

    def fails(self, needle='', base=None):
        done = self.run_check(base)
        self.assertEqual(self.verdict(done, needle), (1, True), done.stderr)

    # (a) (b) (c) the freeze ------------------------------------------------------------------------------------
    def test_a_body_edit_of_an_accepted_adr_fails_naming_file_and_line(self):
        self.change('0001-first.md', body='another body line')
        self.fails('docs/adr/0001-first.md:8')

    def test_b_the_index_is_not_read_the_commit_is(self):
        self.change('0001-first.md', body='another body line')
        self.git('checkout', self.base, '--', D + '0001-first.md')  # the index and the file hold the base copy again
        done = self.run_check()
        self.assertEqual(self.verdict(done, '0001-first.md:8'), (1, True), done.stderr)

    def test_c_an_illegal_edit_staged_only_passes(self):
        self.change('0001-first.md', 'deprecated')
        self.write(D + '0002-second.md', text(body='staged only'))
        self.git('add', '-A')
        self.write(D + '0008-eighth.md', text(body='working file only'))
        self.assertEqual(self.run_check().returncode, 0)

    # (d) (e) (f) accepted may be deprecated or superseded ------------------------------------------------------
    def test_d_the_moves_of_an_accepted_adr(self):
        for status in ('deprecated', 'superseded by ADR-0002', 'superseded by [ADR-0002](0002-second.md)',
                       'Superseded By adr-0002 <!-- why -->', 'superseded by [ADR-0002](<./0002-second.md>)'):
            with self.subTest(status):
                self.passes('0001-first.md', status)
                self.reset()

    def test_d_an_accepted_adr_never_goes_back_to_proposed_or_rejected(self):
        for status in ('proposed', 'rejected'):
            with self.subTest(status):
                self.change('0001-first.md', status)
                self.fails("an accepted ADR becomes deprecated or superseded, not %r" % status)
                self.reset()

    def test_e_a_bad_superseder_fails(self):
        for status in ('superseded by ADR-0099', 'superseded by ADR-0001', 'superseded by ADR-0003',
                       'superseded by [ADR-0002](0004-fourth.md)', 'superseded by ADR-0004'):
            with self.subTest(status):
                self.change('0001-first.md', status)
                self.fails('0001-first.md')
                self.reset()

    def test_f_a_superseded_chain_is_extended_by_a_new_accepted_adr(self):
        self.write(D + '0009-ninth.md', text())
        self.change('0008-eighth.md', 'superseded by ADR-0009')
        self.assertEqual(self.run_check().returncode, 0)

    # (g) (h) (i) the other statuses ----------------------------------------------------------------------------
    def test_g_a_closed_adr_takes_no_change(self):
        for name in ('0004-fourth.md', '0005-fifth.md', '0006-sixth.md'):
            moves = ('accepted', 'proposed', 'deprecated', 'superseded by ADR-0001', 'superseded by [ADR-0001](0001-first.md)')
            for kwargs in tuple({'status': move} for move in moves) + ({'body': 'moved'}, {'date': '2026-02-02'},
                                                                         {'title': 'Another title'}):
                if kwargs.get('status') == FILES[name]:
                    continue  # written as what it already is: no change, so nothing to refuse
                with self.subTest(name, **kwargs):
                    self.change(name, kwargs.pop('status', None), **kwargs)
                    self.fails(name)
                    self.reset()

    def test_h_a_proposed_adr_is_open_until_accepted(self):
        for fields in ({'body': 'new'}, {'title': 'A new title'}, {'status': 'accepted'}, {'status': 'rejected'}):
            with self.subTest(fields):
                self.passes('0003-third.md', fields.pop('status', None), **fields)
                self.reset()
        self.passes('0003-third.md', 'accepted')
        self.base = self.git('rev-parse', 'HEAD')
        self.change('0003-third.md', 'accepted', body='again')
        self.fails('0003-third.md:8')
        self.change('0003-third.md', 'deprecated', body='again')
        self.fails('0003-third.md:8')

    def test_i_a_move_with_a_date_edit_and_every_deletion_or_rename_fail(self):
        self.change('0001-first.md', 'deprecated', date='2027-01-01')
        self.fails('0001-first.md:4')
        for name in FILES:
            for how in ('rm', 'mv'):
                with self.subTest(name, how=how):
                    self.reset()
                    self.git(how, D + name, *([D + 'renamed.md'] if how == 'mv' else []))
                    self.commit()
                    self.fails(name)

    # (j) new ADRs and the folder's contents --------------------------------------------------------------------
    def test_j_new_adrs(self):
        good = {'0010-a.md': text('proposed'), '0011-b.md': text('accepted'), '0012-c.md': text('rejected')}
        for name, data in good.items():
            self.write(D + name, data)
        self.commit()
        self.assertEqual(self.run_check().returncode, 0)
        self.reset()
        two = '# T\n\n* Status: accepted\n* Status: accepted\n\n## Context\n'
        for name, data, needle in (('0010-a.md', '# T\n\n## Context\n', 'no Status'), ('0010-a.md', two, 'more than one'),
                                   ('0010-a.md', text('maybe'), 'maybe'), ('0001-dup.md', text(), '0001'),
                                   ('0010-a.md', text('deprecated'), 'deprecated'),
                                   ('0010-a.md', text('superseded by ADR-0002'), 'superseded')):
            with self.subTest(name, needle=needle):
                self.write(D + name, data)
                self.commit()
                self.fails(needle)
                self.reset()

    def test_j_two_new_adrs_with_one_number_name_both(self):
        self.write(D + '0010-a.md', text())
        self.write(D + '0010-b.md', text())
        self.commit()
        self.fails('0010-a.md')
        self.assertIn('0010-b.md', self.run_check().stderr)

    def test_j_nothing_but_the_three_kinds_of_entry(self):
        for path in ('notes.md', 'sub/0010-a.md', 'sub'):
            with self.subTest(path):
                self.write(D + path, text())
                self.commit()
                self.fails('docs/adr/' + path.split('/')[0])
                self.reset()

    def test_j_a_new_log_line_that_cannot_fit_the_columns_fails(self):
        self.write(D + '0010-long.md', text(title='t' * 100))
        self.commit()
        self.fails('over docs.columns 120')
        self.reset()
        self.change('0003-third.md', title='t' * 100)  # a proposed title edit: its line is checked too
        self.fails('over docs.columns 120')

    # (k) line endings and the status forms ---------------------------------------------------------------------
    def test_k_line_endings_and_trailing_spaces_do_not_count(self):
        crlf = text('deprecated', title='first').replace('\n', ' \r\n')
        self.write(D + '0001-first.md', crlf)
        self.commit()
        self.assertEqual(self.run_check().returncode, 0)
        self.reset()
        self.write(D + '0002-second.md', text(title='second').replace('\n', '  \r\n'))
        self.commit()
        self.assertEqual(self.run_check().returncode, 0)

    def test_k_status_of_reads_the_forms(self):
        spec = importlib.util.spec_from_file_location('adr_check', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        body = '# T\n\n%s\n\n## Context\n'
        for line, want in (('- Status: Accepted', 'accepted'), ('* Status: accepted <!-- optional -->', 'accepted'),
                           ('* Status: superseded by [ADR-0002](0002-second.md)', 'superseded by ADR-0002'),
                           ('* Status: Superseded by adr-0002', 'superseded by ADR-0002'), ('Status: accepted', None),
                           ('* Status: accepted\n* Status: rejected', None)):
            self.assertEqual(module.status_of(body % line), want, line)
        self.assertIsNone(module.status_of('# T\n\n## Context\n* Status: accepted\n'))

    # (l) the decision log --------------------------------------------------------------------------------------
    def test_l_a_stale_log_fails_and_write_log_fixes_it_and_nothing_else(self):
        self.write(D + '0010-tenth.md', text('proposed', title='tenth'))
        self.commit(log=False)
        self.fails('docs/adr/README.md:14')
        self.assertIn('expected \'* [ADR-0010](0010-tenth.md) - tenth - [proposed]\'', self.run_check().stderr)
        self.assertEqual(self.write_log().returncode, 0)
        lines = self.read(D + 'README.md').split('\n')
        self.assertEqual((lines[:5], lines[-4:]), (LOG.split('\n')[:5], LOG.split('\n')[-4:]))
        self.assertEqual(lines[6:8], ['* [ADR-0002](0002-second.md) - second - [accepted]',
                                      '* [ADR-0003](0003-third.md) - third - [proposed]'])
        self.assertEqual(self.git('status', '--porcelain'), 'M docs/adr/README.md')
        self.commit(log=False)
        self.assertEqual(self.run_check().returncode, 0)
        self.assertEqual(self.write_log().returncode, 0)
        self.assertEqual(self.git('status', '--porcelain'), '')  # writing it again changes no byte

    def test_l_a_name_holding_a_bracket_is_written_in_angle_brackets_and_resolves(self):
        self.write(D + '0010-a).md', text('accepted', title='tenth'))
        self.commit()
        self.assertIn('* [ADR-0010](<0010-a).md>) - tenth - [accepted]', self.read(D + 'README.md'))
        self.assertEqual(self.run_check().returncode, 0)
        if os.path.exists(LINKS):
            shutil.copytree(os.path.join(self.root, 'docs'), os.path.join(self.tmp, 'tree', 'docs'))
            done = subprocess.run([sys.executable, '-I', '-B', LINKS, os.path.join(self.tmp, 'tree')],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_l_a_superseded_adr_is_logged_in_the_plain_form(self):
        self.change('0001-first.md', 'superseded by [ADR-0002](0002-second.md)')
        self.assertIn('* [ADR-0001](0001-first.md) - first - [superseded by ADR-0002]', self.read(D + 'README.md'))
        self.assertEqual(self.run_check().returncode, 0)

    def test_l_a_log_without_markers_or_none_is_refused_and_nothing_is_written(self):
        self.write(D + '0010-tenth.md', text())
        self.write(D + 'README.md', '# Log\n')
        self.commit(log=False)
        done = self.write_log()
        self.assertEqual((done.returncode, self.read(D + 'README.md')), (1, '# Log\n'))
        self.fails('docs/adr/README.md')
        os.remove(os.path.join(self.root, D + 'README.md'))
        self.assertEqual((self.write_log().returncode, os.path.exists(os.path.join(self.root, D + 'README.md'))), (1, False))

    def test_l_no_log_at_the_base_or_at_head_is_nothing_to_judge(self):
        kept = self.base
        self.git('rm', '-q', D + 'README.md')
        self.base = self.commit(log=False)
        self.write(D + '0010-tenth.md', text())
        self.commit(log=False)
        self.assertEqual(self.run_check().returncode, 0)
        self.base = kept
        self.reset()
        self.git('rm', '-q', D + 'README.md')
        self.commit(log=False)
        self.fails('docs/adr/README.md: deleted')

    # (q) the log's columns -------------------------------------------------------------------------------------
    def test_q_a_line_of_120_passes_121_fails_and_write_log_keeps_to_the_limit(self):
        line = '* [ADR-0010](0010-%s.md) - %s - [superseded by ADR-0000]'
        part = (120 - len(line % ('', ''))) // 2
        name, title = 't' * part, 't' * part
        self.assertEqual(len(line % (name, title)), 120)
        self.write(D + '0010-%s.md' % name, text(title=title))
        self.commit()
        self.assertEqual(self.run_check().returncode, 0, self.run_check().stderr)
        self.assertTrue(all(len(row) <= 120 for row in self.read(D + 'README.md').split('\n')))
        self.reset()
        self.write(D + '0010-%s.md' % name, text(title=title + 't'))
        self.commit()
        done = self.run_check()
        self.assertEqual(self.verdict(done, '121 columns, over docs.columns 120: use a shorter title or file name'), (1, True))
        self.write(D + '0010-%s.md' % name, text(title='t' * 130))
        self.commit(log=False)
        before = self.read(D + 'README.md')
        self.assertEqual((self.write_log().returncode, self.read(D + 'README.md')), (1, before))  # too long: nothing written

    def test_q_write_log_itself_keeps_exactly_to_the_limit(self):
        """--write-log has its own column guard: a line of exactly docs.columns is written; one more is refused."""
        # A superseded ADR's written line carries the longest status, so it is the one that can reach the limit.
        line = '* [ADR-0009](0009-%s.md) - %s - [superseded by ADR-0002]'
        part = (120 - len(line % ('', ''))) // 2
        self.assertEqual(len(line % ('t' * part, 't' * part)), 120)
        self.reset()
        self.write(D + '0009-%s.md' % ('t' * part), text('superseded by ADR-0002', title='t' * part))
        self.commit(log=False)  # committed with a stale log: only --write-log may fix it
        done = self.write_log()
        self.assertEqual(done.returncode, 0, done.stderr)
        row = [row for row in self.read(D + 'README.md').split('\n') if 'ADR-0009' in row][0]
        self.assertEqual(len(row), 120)
        self.reset()
        self.write(D + '0009-%s.md' % ('t' * (part + 1)), text('superseded by ADR-0002', title='t' * part))
        self.commit(log=False)
        before = self.read(D + 'README.md')
        done = self.write_log()
        self.assertEqual((done.returncode, self.read(D + 'README.md')), (1, before))
        self.assertIn('121 columns, over docs.columns 120', done.stderr)

    # (m) the profile is the base's -----------------------------------------------------------------------------
    def test_m_the_profile_is_the_bases(self):
        self.change('0001-first.md', body='another body line')
        for toml in (toml_for('elsewhere'), toml_for(None)):
            with self.subTest(toml[-60:]):
                self.write('factory.toml', toml)
                self.commit()
                self.fails('0001-first.md')

    # (n) links and submodules ----------------------------------------------------------------------------------
    def test_n_a_link_or_a_submodule_fails_at_head_and_at_the_base(self):
        orig, path = self.base, os.path.join(self.root, D + '0008-eighth.md')
        for mode in ('120000', '160000'):
            self.base = orig
            self.reset()
            self.git('rm', '-q', D + '0008-eighth.md')
            if mode == '120000':
                os.symlink('0001-first.md', path)
                self.git('add', '-A')
            else:
                self.git('update-index', '--add', '--cacheinfo', '160000,%s,%s' % (orig, D + '0008-eighth.md'))
            self.git('commit', '-qm', 'a %s entry' % mode)
            with self.subTest(mode, where='head'):
                self.fails('0008-eighth.md', orig)
            with self.subTest(mode, where='base'):
                self.base = self.git('rev-parse', 'HEAD')
                self.commit('nothing on top')
                self.fails('0008-eighth.md')

    def test_n_a_base_link_replaced_by_a_regular_file_still_fails(self):
        """The base mode is judged on its own: a link at the base does not become a legal ADR by being a file at HEAD."""
        orig, path = self.base, os.path.join(self.root, D + '0008-eighth.md')
        self.reset()
        self.git('rm', '-q', D + '0008-eighth.md')
        os.symlink('0001-first.md', path)
        self.git('add', '-A')
        linked = self.commit('a link at the base')
        os.remove(path)
        self.write(D + '0008-eighth.md', text(title='eighth'))
        self.git('add', '-A')
        self.commit('a regular file on top')
        self.base = linked
        self.fails('0008-eighth.md: not a regular file at the base')

    def test_j_the_column_rule_is_exact_at_the_limit(self):
        """A new ADR's log line of exactly docs.columns passes; one column more fails."""
        line = '* [ADR-0010](0010-%s.md) - %s - [superseded by ADR-NNNN]'   # the file name and the title both count
        per_part = (120 - len(line % ('', ''))) // 2
        name, title = 't' * per_part, 't' * per_part
        self.assertEqual(len(line % (name, title)), 120)
        self.write(D + '0010-%s.md' % name, text(title=title))
        self.commit()
        self.assertEqual(self.run_check().returncode, 0, self.run_check().stderr)
        self.reset()
        self.write(D + '0010-%s.md' % name, text(title=title + 't'))
        self.commit()
        self.fails('121 columns, over docs.columns 120')

    def test_k_a_missing_final_newline_is_not_an_edit(self):
        for name in ('0001-first.md', '0004-fourth.md'):  # an accepted and a closed one
            with self.subTest(name=name):
                self.reset()
                self.write(D + name, self.git('show', 'HEAD:' + D + name).rstrip('\n'))
                self.commit('final newline dropped')
                self.assertEqual(self.run_check().returncode, 0, self.run_check().stderr)

    # (o) the base ----------------------------------------------------------------------------------------------
    def test_o_no_adr_table_at_the_base(self):
        for toml in (toml_for(None), toml_for('')):
            with self.subTest(toml[-30:]):
                self.write('factory.toml', toml)
                base = self.commit()
                self.commit('on top')
                self.fails('adr', base)

    def test_o_head_behind_the_base_passes_and_a_diverged_head_fails(self):
        self.change('0001-first.md', body='edited')
        tip = self.git('rev-parse', 'HEAD')
        done = self.run_check(tip, '--head', self.base)
        self.assertEqual((done.returncode, 'nothing on top of the base' in done.stdout), (0, True), done.stderr)
        self.git('checkout', '-q', '-b', 'other', self.base)
        self.write('x.txt', 'x')
        self.commit()
        self.fails('rebase', tip)

    # (p) as a trusted gate -------------------------------------------------------------------------------------
    def test_p_the_trusted_gate_judges_head(self):
        gate = {'name': 'adr', 'phase': 'pre-push', 'blocking': True, **profile.ADR_GATE_REPOSITORY}
        os.makedirs(os.path.join(self.root, 'pipeline', 'checks'))
        for source in ('checks/adr.py', 'profile.py'):
            shutil.copy(os.path.join(HERE, source), os.path.join(self.root, 'pipeline', source))
        self.write('factory.toml', toml_for('docs/adr', '\n[[gates]]\n' + ''.join(
            '%s = %s\n' % (key, json.dumps(value)) for key, value in gate.items())))
        self.base = self.commit('the gate')

        def run():
            return subprocess.run([sys.executable, '-I', '-B', GATES, 'run', '--phase', 'pre-push', '--base', self.base],
                                  cwd=self.root, capture_output=True, text=True, timeout=60,
                                  env={'PATH': os.environ['PATH'], 'HOME': self.tmp})
        self.change('0001-first.md', body='another body line')
        done = run()
        self.assertEqual((done.returncode, '0001-first.md:8' in done.stdout + done.stderr), (1, True), done.stderr)
        self.reset()
        self.change('0001-first.md', 'superseded by ADR-0002')
        done = run()
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)

    # (t) the test profiles -------------------------------------------------------------------------------------
    def test_t_both_test_profiles_load_with_the_table(self):
        for name in ('blank-profile.toml', 'example-profile.toml'):
            path = os.path.join(HERE, 'testdata', name)
            with open(path, 'rb') as handle:
                data = tomllib.load(handle)
            self.assertEqual(profile.validate_profile(data, name, 'test')['adr']['dir'], '', name)
            self.assertEqual(data['adr'], {'dir': ''})
        self.assertEqual(profile.ADR_GATE_REPOSITORY['trusted'], ('pipeline/checks/adr.py', 'pipeline/profile.py'))
        self.assertNotIn('trusted', profile.ADR_GATE_INSTALLED)


if __name__ == '__main__':
    unittest.main()
