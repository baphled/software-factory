"""pipeline/checks/icm.py: the documentation-tree gate on fixture git repositories.

One fixture (an entry page, a context page, two stage pages, all headings) is built once per spec; each spec breaks
one rule or one way the check cannot be made. The rules come from the profile at --base; the pages come from the
index (`git ls-files`); every exit is 0 (pass), 1 (a rule broken or the data unusable, never a pass) or 2 (cannot
start). Run each spec as `python3 -B -m unittest discover -s pipeline -p 'test_check_icm.py'`.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FACTORY = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, 'checks', 'icm.py')
EXAMPLE = os.path.join(HERE, 'testdata', 'example-profile.toml')
ICM = '[icm]\nentry = "AGENTS.md"\nstage_globs = ["stages/*.md"]\nheadings = ["## Inputs", "## Check"]\n\n'
STAGE = '# Stage\n\n## Inputs\n\n## Process\n\n## Check\n'


def profile_text(icm=ICM):
    with open(EXAMPLE, encoding='utf-8') as handle:
        text = handle.read()
    return re.sub(r'\[icm\].*?\n\n(?=\[services\])', lambda _: icm, text, flags=re.S)


class IcmTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='icm.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, 'repo')
        os.makedirs(self.root)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.write('factory.toml', profile_text())
        self.write('AGENTS.md', '# Entry\n\n[context](CONTEXT.md)\n')
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n')
        self.write('stages/01-a.md', STAGE)
        self.write('stages/02-b.md', STAGE)
        self.base = self.commit('base')

    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *args], cwd=cwd or self.root, text=True).strip()

    def write(self, path, data):
        target = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as handle:
            handle.write(data if isinstance(data, bytes) else data.encode())

    def commit(self, message='step'):
        self.git('add', '-A')
        self.git('commit', '--allow-empty', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def run_check(self, base=None, worktree=None, add=True, script=SCRIPT, cwd=None, env=None, args=None):
        if add:
            self.git('add', '-A')
        argv = [sys.executable, '-I', '-B', script] + (args if args is not None else [
            '--base', base or self.base, '--worktree', worktree or self.root])
        return subprocess.run(argv, capture_output=True, text=True, cwd=cwd, env=env, timeout=60)

    def failed(self, done, text=''):
        """(exit 1, the reason is on stderr, the rules were evaluated: one JSON line on stdout)."""
        return (done.returncode, text in done.stderr, bool(done.stdout.strip()))

    def unusable(self, done, text=''):
        """(exit 1, the reason is on stderr, stdout empty): the data cannot be used."""
        return (done.returncode, text in done.stderr, done.stdout)

    def refused(self, done, text=''):
        return (done.returncode, text in done.stderr, 'Traceback' in done.stderr)

    def with_profile(self, icm):
        self.write('factory.toml', profile_text(icm))
        self.base = self.commit('profile')

    # ---- pass, entry, links --------------------------------------------------------------------

    def test_a_clean_tree_passes_and_prints_the_counts(self):
        done = self.run_check()
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {
            'pages': 4, 'stage_pages': 2, 'checked': 3, 'broken': [], 'missing_headings': [], 'unreachable': []}))

    def test_a_missing_entry_fails(self):
        self.git('rm', '-q', 'AGENTS.md')
        self.assertEqual(self.failed(self.run_check(), 'AGENTS.md'), (1, True, True))

    def test_an_entry_on_disk_but_untracked_fails(self):
        self.git('rm', '-q', '--cached', 'AGENTS.md')
        self.assertEqual(self.failed(self.run_check(add=False), 'AGENTS.md'), (1, True, True))

    def test_a_broken_link_names_the_page_and_target(self):
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](gone.md)\n')
        self.assertEqual(self.failed(self.run_check(), 'CONTEXT.md: gone.md'), (1, True, True))

    def test_a_link_to_an_existing_untracked_file_is_not_tracked(self):
        self.write('later.md', '# Later\n')
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](later.md)\n')
        self.assertEqual(self.failed(self.run_check(add=False), 'later.md (not tracked)'), (1, True, True))

    # ---- security inputs ----------------------------------------------------------------------

    def test_a_target_outside_the_root_fails_each_way(self):
        with open(os.path.join(self.tmp, 'outside.md'), 'w', encoding='utf-8') as handle:
            handle.write('# Outside\n')
        os.symlink(os.path.join(self.tmp, 'outside.md'), os.path.join(self.root, 'linked.md'))
        for name, target in (('dots', '../outside.md'), ('absolute', '/etc/hosts'), ('encoded', '..%2Foutside.md'),
                             ('symlink', 'linked.md')):
            with self.subTest(name):
                self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](%s)\n' % target)
                done = self.run_check()
                self.assertEqual(self.failed(done, '(leaves the root)'), (1, True, True))

    def test_a_tracked_md_symlink_pointing_outside_leaves_the_root(self):
        with open(os.path.join(self.tmp, 'outside.md'), 'w', encoding='utf-8') as handle:
            handle.write('# Outside\n\n[gone](nowhere.md)\n')
        os.symlink(os.path.join(self.tmp, 'outside.md'), os.path.join(self.root, 'linked.md'))
        done = self.run_check()
        self.assertEqual((self.failed(done, 'linked.md (leaves the root)'), 'nowhere.md' in done.stderr),
                         ((1, True, True), False))

    def test_an_import_or_input_outside_the_root_fails(self):
        for name, line in (('absolute', '@/etc/x.md'), ('home', '@~/x.md'), ('input', '- `../outside.md`')):
            with self.subTest(name):
                self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n\n## Inputs\n\n%s\n'
                           % line)
                self.assertEqual(self.failed(self.run_check(), '(leaves the root)'), (1, True, True))

    def test_a_page_named_like_a_git_option_is_read(self):
        self.write('-x.md', '# Dash\n')
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](-x.md)\n')
        self.assertEqual(self.run_check().returncode, 0)

    # ---- inputs --------------------------------------------------------------------------------

    def test_a_missing_reference_input_fails(self):
        self.write('stages/02-b.md', '# Stage\n\n## Inputs\n\n- `refs/none.md` (reference)\n\n## Check\n')
        self.assertEqual(self.failed(self.run_check(), 'refs/none.md'), (1, True, True))

    def test_an_input_in_a_folder_holding_a_tracked_file_passes(self):
        self.write('out/made.txt', 'x')
        self.write('stages/02-b.md', '# Stage\n\n## Inputs\n\n- `out/later.md`\n\n## Check\n')
        self.assertEqual(self.run_check().returncode, 0)

    # ---- headings (D9) -------------------------------------------------------------------------

    def test_a_stage_page_missing_a_heading_names_page_and_heading(self):
        self.write('stages/02-b.md', '# Stage\n\n## Inputs\n')
        done = self.run_check()
        self.assertEqual((self.failed(done, 'stages/02-b.md: ## Check'),
                          json.loads(done.stdout)['missing_headings']), ((1, True, True), ['stages/02-b.md: ## Check']))

    def test_a_heading_only_inside_a_fence_is_missing(self):
        self.write('stages/02-b.md', '# Stage\n\n## Inputs\n\n```\n## Check\n```\n')
        self.assertEqual(self.failed(self.run_check(), '## Check'), (1, True, True))

    def test_crlf_and_trailing_spaces_still_match(self):
        self.write('stages/01-a.md', '# Stage\r\n\r\n## Inputs\r\n\r\n## Check\r\n')
        self.write('stages/02-b.md', '# Stage\n\n## Inputs \t\n\n## Check   \n')
        self.assertEqual(self.run_check().returncode, 0)

    def test_a_leading_space_or_another_level_does_not_match(self):
        for name, text in (('space', '# S\n\n## Inputs\n\n ## Check\n'), ('level', '# S\n\n## Inputs\n\n### Check\n')):
            with self.subTest(name):
                self.write('stages/02-b.md', text)
                self.assertEqual(self.failed(self.run_check(), '## Check'), (1, True, True))

    # ---- reachability (D5) ---------------------------------------------------------------------

    def test_a_stage_page_nothing_links_is_unreachable(self):
        self.write('stages/03-c.md', STAGE)
        done = self.run_check()
        self.assertEqual((self.failed(done, 'stages/03-c.md'), json.loads(done.stdout)['unreachable']),
                         ((1, True, True), ['stages/03-c.md']))

    def test_a_stage_page_reached_through_another_page_passes(self):
        self.write('stages/03-c.md', STAGE)
        self.write('mid.md', '# Mid\n\n[c](stages/03-c.md)\n')
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[m](mid.md)\n')
        self.assertEqual(self.run_check().returncode, 0)

    def test_a_cycle_that_never_reaches_the_stage_page_ends_and_fails(self):
        self.write('stages/03-c.md', STAGE)
        self.write('x.md', '# X\n\n[y](y.md)\n')
        self.write('y.md', '# Y\n\n[x](x.md)\n')
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](x.md)\n')
        self.assertEqual(self.failed(self.run_check(), 'stages/03-c.md'), (1, True, True))

    # ---- skip set (D8) -------------------------------------------------------------------------

    def test_a_broken_link_in_a_skipped_folder_is_not_reported(self):
        self.write('_archive/old.md', '# Old\n\n[gone](nowhere.md)\n')
        self.assertEqual(self.run_check().returncode, 0)

    def test_a_stage_glob_matching_inside_a_skipped_folder_fails(self):
        self.with_profile(ICM.replace('["stages/*.md"]', '["stages/*.md", "_archive/*.md"]'))
        self.write('_archive/old.md', STAGE)
        self.assertEqual(self.failed(self.run_check(), '_archive/old.md'), (1, True, True))

    # ---- the index -----------------------------------------------------------------------------

    def test_a_staged_stage_page_passes_and_an_unstaged_one_is_not_tracked(self):
        self.write('stages/03-c.md', STAGE)
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[c](stages/03-c.md)\n')
        self.git('add', 'stages/03-c.md', 'CONTEXT.md')
        staged = self.run_check(add=False).returncode
        self.git('reset', '-q', 'stages/03-c.md')
        self.assertEqual((staged, self.failed(self.run_check(add=False), 'stages/03-c.md (not tracked)')),
                         (0, (1, True, True)))

    # ---- data unusable: exit 1, stdout empty ---------------------------------------------------

    def test_no_icm_table_or_an_empty_one_is_not_a_pass(self):
        for name, icm in (('none', ''), ('empty', '[icm]\n\n')):
            with self.subTest(name):
                self.with_profile(icm)
                self.assertEqual(self.unusable(self.run_check(), 'icm'), (1, True, ''))

    def test_a_glob_matching_nothing_is_not_a_pass(self):
        self.with_profile(ICM.replace('["stages/*.md"]', '["stages/*.md", "nope/*.md"]'))
        self.assertEqual(self.unusable(self.run_check(), 'nope/*.md'), (1, True, ''))

    def test_a_profile_the_loader_refuses_is_not_a_pass(self):
        self.with_profile('[icm]\nentry = "AGENTS.md"\n\n')
        self.assertEqual(self.unusable(self.run_check(), 'icm'), (1, True, ''))

    def test_a_tracked_page_missing_from_the_worktree_is_not_a_pass(self):
        os.remove(os.path.join(self.root, 'stages', '02-b.md'))
        self.assertEqual(self.unusable(self.run_check(add=False), '02-b.md'), (1, True, ''))

    # ---- the rules come from the base ----------------------------------------------------------

    def test_a_head_that_drops_a_heading_and_the_profile_key_still_fails(self):
        self.write('factory.toml', profile_text(ICM.replace(', "## Check"', '')))
        self.write('stages/02-b.md', '# Stage\n\n## Inputs\n')
        self.assertEqual(self.failed(self.run_check(), '## Check'), (1, True, True))

    # ---- commits -------------------------------------------------------------------------------

    def test_a_short_unknown_or_unrelated_base_is_not_a_pass(self):
        self.git('checkout', '-q', '-b', 'other', self.git('rev-list', '--max-parents=0', 'HEAD'))
        self.write('other.txt', 'x')
        other = self.commit('other')
        self.git('checkout', '-q', '-')
        for name, base in (('short', self.base[:12]), ('unknown', '0' * 40), ('not an ancestor', other)):
            with self.subTest(name):
                self.assertEqual(self.unusable(self.run_check(base=base), ''), (1, True, ''))

    # ---- cannot start: exit 2 ------------------------------------------------------------------

    def test_no_base_is_a_usage_error(self):
        self.assertEqual(self.refused(self.run_check(args=['--worktree', self.root]), '--base'), (2, True, False))

    def test_a_worktree_that_is_not_a_directory_or_not_git_cannot_start(self):
        plain = os.path.join(self.tmp, 'plain')
        os.makedirs(plain)
        for name, path in (('missing', os.path.join(self.tmp, 'nothing')), ('not git', plain)):
            with self.subTest(name):
                self.assertEqual(self.refused(self.run_check(worktree=path), 'worktree'), (2, True, False))

    def test_a_subfolder_of_a_worktree_cannot_start(self):
        done = self.run_check(worktree=os.path.join(self.root, 'stages'))
        self.assertEqual(self.refused(done, 'top level'), (2, True, False))

    def test_the_worktree_is_checked_before_the_base(self):
        done = self.run_check(base='abc', worktree=os.path.join(self.tmp, 'nothing'))
        self.assertEqual(self.refused(done, 'worktree'), (2, True, False))

    def test_git_missing_from_the_path_cannot_start(self):
        empty = os.path.join(self.tmp, 'empty')
        os.makedirs(empty)
        done = self.run_check(env={'PATH': empty})
        self.assertEqual(self.refused(done, 'git'), (2, True, False))

    def copy_gate(self, links=True):
        gate = os.path.join(self.tmp, 'gate')
        for source in ('pipeline/checks/icm.py', 'pipeline/profile.py') + (('_tools/links.py',) if links else ()):
            os.makedirs(os.path.dirname(os.path.join(gate, source)), exist_ok=True)
            shutil.copy(os.path.join(FACTORY, source), os.path.join(gate, source))
        return gate

    def test_links_missing_beside_the_gate_cannot_start(self):
        gate = self.copy_gate(links=False)
        done = self.run_check(script=os.path.join(gate, 'pipeline', 'checks', 'icm.py'))
        self.assertEqual(self.refused(done, 'links.py'), (2, True, False))

    # ---- trusted gate, no state ----------------------------------------------------------------

    def test_a_trusted_run_with_git_dir_set_elsewhere_judges_the_fixture(self):
        other = os.path.join(self.tmp, 'other')
        os.makedirs(other)
        subprocess.check_call(['git', 'init', '-q'], cwd=other)
        env = dict(os.environ, GIT_DIR=os.path.join(other, '.git'), GIT_WORK_TREE=other)
        gate = self.copy_gate()
        results = []
        for broken in (False, True):
            if broken:
                self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](gone.md)\n')
            results.append(self.run_check(script='pipeline/checks/icm.py', cwd=gate, env=env).returncode)
        self.assertEqual(results, [0, 1])

    def test_a_run_changes_neither_the_status_nor_the_index(self):
        self.write('CONTEXT.md', '# Context\n\n[a](stages/01-a.md)\n[b](stages/02-b.md)\n[x](gone.md)\n')
        self.git('add', '-A')
        self.write('loose.md', '# Loose\n')
        before = (self.git('status', '--porcelain'), self.git('ls-files', '-s'))
        self.run_check(add=False)
        self.assertEqual((self.git('status', '--porcelain'), self.git('ls-files', '-s')), before)

    # ---- index pages that must be Dataview queries ------------------------------------------------

    INDEXED = ICM.replace('\n\n', '\nindexes = ["INDEX.md"]\n\n')
    QUERY = '# Index\n\n```dataview\nTABLE status, file.name, owner AS "Who"\nFROM "stages"\n```\n'

    def with_index(self, index=QUERY, icm=INDEXED):
        for name in ('01-a', '02-b'):
            self.write('stages/%s.md' % name, '---\nstatus: ok\nowner: me\n---\n' + STAGE)
        self.write('AGENTS.md', '# Entry\n\n[context](CONTEXT.md)\n[i](INDEX.md)\n')
        self.write('INDEX.md', index)
        self.with_profile(icm)

    def index_problem(self, text):
        done = self.run_check()
        return (done.returncode, text in done.stderr, bool(done.stdout.strip()))

    def test_a_dataview_index_passes_and_reports_no_index_problem(self):
        self.with_index()
        done = self.run_check()
        self.assertEqual((done.returncode, json.loads(done.stdout)['index_problems']), (0, []))

    def test_a_tree_without_indexes_has_no_index_key_change(self):
        self.assertEqual(sorted(json.loads(self.run_check().stdout)), [
            'broken', 'checked', 'missing_headings', 'pages', 'stage_pages', 'unreachable'])

    def test_a_hand_kept_table_fails(self):
        self.with_index(self.QUERY + '\n| Plan | Status |\n|---|---|\n')
        self.assertEqual(self.index_problem('hand-kept table'), (1, True, True))

    def test_a_table_inside_a_fence_is_not_hand_kept(self):
        self.with_index(self.QUERY + '\n```\n| a | b |\n```\n')
        self.assertEqual(self.run_check().returncode, 0)

    def test_an_index_without_a_dataview_block_fails(self):
        self.with_index('# Index\n\nplans live in stages/\n')
        self.assertEqual(self.index_problem('no dataview block'), (1, True, True))

    def test_a_query_without_from_fails(self):
        self.with_index('# Index\n\n```dataview\nTABLE status\n```\n')
        self.assertEqual(self.index_problem('FROM'), (1, True, True))

    def test_a_from_folder_that_holds_no_tracked_page_fails(self):
        self.with_index(self.QUERY.replace('"stages"', '"nowhere"'))
        self.assertEqual(self.index_problem('nowhere'), (1, True, True))

    def test_a_from_folder_outside_the_root_fails(self):
        self.with_index(self.QUERY.replace('"stages"', '"../stages"'))
        self.assertEqual(self.index_problem('leaves the root'), (1, True, True))

    def test_a_field_no_page_has_fails(self):
        self.with_index(self.QUERY.replace('status,', 'status, revision,'))
        self.assertEqual(self.index_problem('revision'), (1, True, True))

    def test_file_fields_are_not_checked_against_front_matter(self):
        self.with_index(self.QUERY.replace('owner AS "Who"', 'file.link, file.folder'))
        self.assertEqual(self.run_check().returncode, 0)

    def test_a_block_with_a_different_language_does_not_count(self):
        self.with_index('# Index\n\n```dataviewjs\nFROM "stages"\n```\n')
        self.assertEqual(self.index_problem('no dataview block'), (1, True, True))

    def test_a_block_inside_another_fence_or_a_comment_does_not_count(self):
        for wrapped in ('````\n' + self.QUERY + '````\n', '~~~\n```dataview\nFROM "stages"\n```\n~~~\n',
                        '<!--\n```dataview\nFROM "stages"\n```\n-->\n'):
            with self.subTest(wrapped=wrapped[:8]):
                self.with_index('# Index\n\n' + wrapped)
                self.assertEqual(self.index_problem('no dataview block'), (1, True, True))

    def test_a_block_that_is_never_closed_does_not_count(self):
        self.with_index('# Index\n\n```dataview\nTABLE status\nFROM "stages"\n')
        self.assertEqual(self.index_problem('no dataview block'), (1, True, True))

    def test_a_select_on_the_lines_after_the_keyword_is_checked(self):
        self.with_index('# Index\n\n```dataview\nTABLE\n  revision\nFROM "stages"\n```\n')
        self.assertEqual(self.index_problem('revision'), (1, True, True))

    def test_a_select_with_from_on_the_same_line_is_checked(self):
        self.with_index('# Index\n\n```dataview\nTABLE revision FROM "stages"\n```\n')
        self.assertEqual(self.index_problem('revision'), (1, True, True))

    def test_a_from_or_comma_inside_a_label_does_not_end_the_select(self):
        self.with_index('# Index\n\n```dataview\nTABLE status AS "x, From y", revision\nFROM "stages"\n```\n')
        self.assertEqual(self.index_problem('revision'), (1, True, True))

    def test_an_escaped_quote_does_not_end_a_label(self):
        self.with_index('# Index\n\n```dataview\nTABLE status AS "a \\"from\\" b", revision\nFROM "stages"\n```\n')
        self.assertEqual(self.index_problem('revision'), (1, True, True))

    def test_a_label_naming_from_does_not_hide_the_real_folder(self):
        self.with_index('# Index\n\n```dataview\nTABLE status AS "FROM "\nFROM "stages"\n```\n')
        self.assertEqual(self.run_check().returncode, 0)

    def test_a_huge_blank_select_is_read_in_linear_time(self):
        self.with_index('# Index\n\n```dataview\nTABLE a\n' + '  \n' * 200000 + 'FROM "stages"\n```\n')
        started = time.monotonic()
        self.run_check()
        self.assertLess(time.monotonic() - started, 10)

    def test_indexes_without_the_other_keys_cannot_be_checked(self):
        self.with_index(icm='[icm]\nindexes = ["INDEX.md"]\n\n')
        self.assertEqual(self.unusable(self.run_check(), 'icm table'), (1, True, ''))

    def test_an_index_glob_matching_nothing_cannot_be_checked(self):
        self.with_index(icm=self.INDEXED.replace('INDEX.md', 'NOPE.md'))
        self.assertEqual(self.unusable(self.run_check(), 'NOPE.md'), (1, True, ''))

    # ---- the icm-architect skill must be a tracked dependency of the project ---------------------

    SKILL_KEY = 'skill_dir = ".agents/skills"\n'
    SKILL_ONLY = '[icm]\n' + SKILL_KEY + '\n'
    SKILL_PATH = '.agents/skills/icm-architect/SKILL.md'
    SKILL = '---\nname: icm-architect\ndescription: x\n---\n# ICM\n'

    def with_skill(self, text=SKILL, icm=None, add=True):
        if text is not None:
            self.write(self.SKILL_PATH, text)
        self.with_profile(icm if icm is not None else ICM.replace('\n\n', '\n' + self.SKILL_KEY + '\n', 1))
        if add:
            self.git('add', '-A', '-f')

    def skill_problem(self, text=''):
        done = self.run_check(add=False)
        problems = json.loads(done.stdout)['skill_problems'] if done.stdout.strip() else None
        return (done.returncode, text in ' '.join(problems or []) or text in done.stderr)

    def test_a_tracked_skill_with_the_right_name_passes(self):
        self.with_skill()
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, json.loads(done.stdout)['skill_problems']), (0, []))

    def test_a_tree_without_the_key_prints_no_skill_key(self):
        self.assertNotIn('skill_problems', json.loads(self.run_check().stdout))

    def test_a_missing_skill_fails_naming_the_path(self):
        self.with_skill(text=None)
        self.assertEqual(self.skill_problem(self.SKILL_PATH), (1, True))

    def test_a_skill_on_disk_but_not_staged_fails(self):
        self.with_skill(add=False)
        self.git('rm', '-q', '--cached', '-f', '--ignore-unmatch', self.SKILL_PATH)
        self.assertEqual(self.skill_problem('not tracked'), (1, True))

    def test_another_name_fails(self):
        self.with_skill(self.SKILL.replace('icm-architect', 'other'))
        self.assertEqual(self.skill_problem('name is not icm-architect'), (1, True))

    def test_no_front_matter_fails(self):
        self.with_skill('# ICM\n')
        self.assertEqual(self.skill_problem('name is not icm-architect'), (1, True))

    def test_a_quoted_name_crlf_and_a_bom_pass(self):
        for text in (self.SKILL.replace('icm-architect', '"icm-architect"'), self.SKILL.replace('\n', '\r\n'),
                     '\ufeff' + self.SKILL):
            with self.subTest(text=text[:14]):
                self.with_skill(text)
                self.assertEqual(self.run_check(add=False).returncode, 0)

    def test_a_skill_that_is_a_symbolic_link_fails(self):
        self.with_skill(text=None)
        target = os.path.join(self.root, self.SKILL_PATH)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        os.symlink('/etc/hostname', target)
        self.git('add', '-A', '-f')
        self.assertEqual(self.skill_problem('not a regular tracked file'), (1, True))

    def test_a_folder_named_skill_md_is_not_the_skill(self):
        self.with_skill(text=None)
        self.write(self.SKILL_PATH + '/SKILL.md', self.SKILL)
        self.write(self.SKILL_PATH + '/x.md', self.SKILL)
        self.git('add', '-A', '-f')
        self.assertEqual(self.skill_problem('not tracked'), (1, True))

    def test_a_git_call_that_fails_is_exit_1_without_a_traceback(self):
        self.with_skill()
        with open(os.path.join(self.root, '.git', 'index'), 'wb') as handle:
            handle.write(b'not an index')
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (1, False))

    def test_a_skill_folder_that_is_a_gitlink_fails(self):
        self.with_skill(text=None)
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,.agents/skills/icm-architect' % self.base)
        self.assertEqual(self.skill_problem()[0], 1)

    def test_a_skill_dir_that_is_a_tracked_symbolic_link_fails(self):
        self.with_skill(text=None)
        os.symlink('/etc', os.path.join(self.root, '.agents'))
        self.git('add', '-A', '-f')
        self.assertEqual(self.skill_problem()[0], 1)

    def test_an_unmerged_skill_fails(self):
        self.with_skill()
        blob = self.git('rev-parse', ':' + self.SKILL_PATH)
        self.git('update-index', '--force-remove', self.SKILL_PATH)
        subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                       input='100644 %s 2\t%s\n' % (blob, self.SKILL_PATH))
        self.assertEqual(self.skill_problem('unmerged'), (1, True))

    def test_a_table_with_only_the_skill_key_runs_the_skill_rule_alone(self):
        self.with_skill(icm=self.SKILL_ONLY)
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {'skill_problems': []}))

    def test_a_skill_only_table_with_no_skill_fails(self):
        self.with_skill(text=None, icm=self.SKILL_ONLY)
        self.assertEqual(self.skill_problem(self.SKILL_PATH), (1, True))

    def test_the_skill_key_with_one_or_two_of_the_other_three_cannot_be_checked(self):
        for icm in ('[icm]\nentry = "AGENTS.md"\n' + self.SKILL_KEY + '\n',
                    '[icm]\nentry = "AGENTS.md"\nstage_globs = ["stages/*.md"]\n' + self.SKILL_KEY + '\n'):
            with self.subTest(icm=icm[:30]):
                self.with_skill(icm=icm)
                self.assertEqual(self.unusable(self.run_check(add=False))[0::2], (1, ''))

    def test_the_key_is_read_at_the_base_not_at_the_head(self):
        self.with_skill(text=None)
        self.base = self.commit('key set, no skill')
        self.write('factory.toml', profile_text())
        self.assertEqual(self.run_check(base=self.base).returncode, 1)


    # ---- the entry file's size and its pointer files ----------------------------------------------

    def with_entry(self, cap=None, pointers=None, files=None):
        """Set entry_max_lines and pointers in the profile, write `files` ({path: text}), and stage everything."""
        extra = ('entry_max_lines = %d\n' % cap if cap is not None else '') + (
            'pointers = [%s]\n' % ', '.join('"%s"' % name for name in pointers) if pointers is not None else '')
        for name, text in (files or {}).items():
            self.write(name, text)
        self.with_profile(ICM.replace('\n\n', '\n' + extra + '\n', 1))
        self.git('add', '-A', '-f')

    def entry_problem(self, text=''):
        done = self.run_check(add=False)
        problems = json.loads(done.stdout).get('entry_problems') if done.stdout.strip() else None
        return (done.returncode, text in ' '.join(problems or []) or text in done.stderr)

    def test_an_entry_at_the_cap_passes_and_one_line_over_fails_naming_both_numbers(self):
        self.with_entry(cap=3, files={'AGENTS.md': '# Entry\n\n[context](CONTEXT.md)\n'})
        at = self.run_check(add=False)
        self.with_entry(cap=3, files={'AGENTS.md': '# Entry\n\n[context](CONTEXT.md)\nx\n'})
        self.assertEqual((at.returncode, self.entry_problem('4 lines, over icm.entry_max_lines 3')), (0, (1, True)))

    def test_a_cap_of_zero_or_no_key_checks_nothing_and_adds_no_key(self):
        self.with_entry(cap=0, files={'AGENTS.md': '# Entry\n' + 'x\n' * 500 + '[c](CONTEXT.md)\n'})
        self.assertEqual((self.run_check(add=False).returncode, 'entry_problems' in json.loads(self.run_check().stdout)),
                         (0, False))

    def entry_problems_of(self, text, cap):
        self.with_entry(cap=cap, files={'AGENTS.md': text})
        return json.loads(self.run_check(add=False).stdout)['entry_problems']

    def test_the_count_is_the_lines_not_the_terminators(self):
        counts = {'a\nb': 2, 'a\nb\n': 2, 'a\r\nb\r\n': 2, '': 0, '\n': 1, 'a\n\nb\n': 3, '---\nx: y\n---\n': 3}
        for text, lines in counts.items():
            with self.subTest(text=repr(text)):
                self.assertEqual((self.entry_problems_of(text, max(lines, 1)), bool(self.entry_problems_of(text, lines - 1))
                                  if lines > 1 else False), ([], lines > 1))

    def test_an_entry_that_is_a_symbolic_link_a_gitlink_or_unmerged_fails_under_a_cap(self):
        for kind in ('link', 'gitlink', 'unmerged'):
            with self.subTest(kind=kind):
                self.with_entry(cap=60)
                self.git('rm', '-q', '--cached', '-f', 'AGENTS.md')
                if kind == 'link':
                    os.remove(os.path.join(self.root, 'AGENTS.md'))
                    os.symlink('CONTEXT.md', os.path.join(self.root, 'AGENTS.md'))
                    self.git('add', '-f', 'AGENTS.md')
                elif kind == 'gitlink':
                    self.git('update-index', '--add', '--cacheinfo', '160000,%s,AGENTS.md' % self.base)
                else:
                    blob = self.git('hash-object', '-w', 'CONTEXT.md')
                    subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                                   input='100644 %s 2\tAGENTS.md\n' % blob)
                self.assertEqual(self.entry_problem('AGENTS.md')[0], 1)
                self.git('reset', '-q', '--hard')

    def test_an_untracked_entry_is_reported_once_by_the_existing_rule(self):
        self.with_entry(cap=60)
        self.git('rm', '-q', '--cached', '-f', 'AGENTS.md')
        self.assertEqual(json.loads(self.run_check(add=False).stdout)['entry_problems'], [])

    def test_pointers_naming_the_entry_pass(self):
        for text in ('@AGENTS.md\n', '@./AGENTS.md\n', 'Read AGENTS.md first.\n', '`AGENTS.md`\n', '@AGENTS.md,\n',
                     'AGENTS.md.\n', 'see (AGENTS.md)\n', '(AGENTS.md)\n', '\ufeff@AGENTS.md\n', '@AGENTS.md\r\n', '\n@AGENTS.md\n\n'):
            with self.subTest(text=repr(text)):
                self.with_entry(pointers=['CLAUDE.md'], files={'CLAUDE.md': text})
                self.assertEqual(self.entry_problem(), (0, True))

    def test_pointers_that_do_not_name_the_entry_as_one_line_fail(self):
        for text in ('@README.md\n', '@docs/AGENTS.md\n', '@../AGENTS.md\n', 'AGENTS.md.bak\n', 'NOT-AGENTS.md\n',
                     '@agents.md\n', '@AGENTS.md\n@AGENTS.md\n', '@AGENTS.md\nand more\n', '', '\n\n', '\xff\xfe',
                     '# Entry\n\n[context](CONTEXT.md)\n'):
            with self.subTest(text=repr(text)):
                self.with_entry(pointers=['CLAUDE.md'], files={'CLAUDE.md': text})
                self.assertEqual(self.entry_problem('CLAUDE.md'), (1, True))

    def test_a_pointer_that_is_not_a_tracked_regular_file_fails(self):
        for kind in ('missing', 'untracked', 'link', 'gitlink', 'unmerged'):
            with self.subTest(kind=kind):
                self.with_entry(pointers=['CLAUDE.md'], files={'CLAUDE.md': '@AGENTS.md\n'})
                if kind != 'missing':
                    self.git('rm', '-q', '--cached', '-f', 'CLAUDE.md')
                if kind in ('missing', 'link'):
                    os.remove(os.path.join(self.root, 'CLAUDE.md'))
                if kind == 'link':
                    os.symlink('AGENTS.md', os.path.join(self.root, 'CLAUDE.md'))
                    self.git('add', '-f', 'CLAUDE.md')
                if kind == 'gitlink':
                    self.git('update-index', '--add', '--cacheinfo', '160000,%s,CLAUDE.md' % self.base)
                if kind == 'unmerged':
                    blob = self.git('hash-object', '-w', 'AGENTS.md')
                    subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                                   input='100644 %s 2\tCLAUDE.md\n' % blob)
                self.assertEqual(self.entry_problem('CLAUDE.md')[0], 1)
                self.git('reset', '-q', '--hard')

    def test_the_entry_itself_and_a_duplicate_are_not_pointers(self):
        self.with_entry(pointers=['AGENTS.md', 'CLAUDE.md', 'CLAUDE.md'], files={'CLAUDE.md': '@AGENTS.md\n'})
        problems = json.loads(self.run_check(add=False).stdout)['entry_problems']
        self.assertEqual(sorted(p.split(':')[0] for p in problems), ['AGENTS.md', 'CLAUDE.md'])

    def test_the_entry_keys_are_read_at_the_base_not_at_the_head(self):
        self.with_entry(cap=1)
        self.base = self.commit('cap set')
        self.write('factory.toml', profile_text())
        self.assertEqual(self.run_check(base=self.base).returncode, 1)

    def test_a_failed_git_call_under_the_entry_rules_is_exit_1_without_a_traceback(self):
        self.with_entry(cap=60)
        with open(os.path.join(self.root, '.git', 'index'), 'wb') as handle:
            handle.write(b'not an index')
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (1, False))

    def test_the_entry_keys_without_the_full_table_cannot_be_checked(self):
        for icm in ('[icm]\nentry_max_lines = 60\n\n', '[icm]\npointers = ["CLAUDE.md"]\n\n',
                    '[icm]\nskill_dir = ".agents/skills"\npointers = ["CLAUDE.md"]\n\n'):
            with self.subTest(icm=icm[:30]):
                self.with_profile(icm)
                self.assertEqual(self.unusable(self.run_check())[0::2], (1, ''))

    # ---- page titles and stage lines --------------------------------------------------------------

    def with_pages(self, titles=None, lines=None, files=None, add=True):
        """Set title_globs and stage_lines in the profile, write `files` ({path: text or bytes}), stage everything."""
        extra = ('title_globs = [%s]\n' % ', '.join('"%s"' % g for g in titles) if titles is not None else '') + (
            'stage_lines = [%s]\n' % ', '.join('"%s"' % x for x in lines) if lines is not None else '')
        for name, text in (files or {}).items():
            self.write(name, text)
        self.with_profile(ICM.replace('\n\n', '\n' + extra + '\n', 1))
        if add:
            self.git('add', '-A', '-f')

    def page_problem(self, text=''):
        done = self.run_check(add=False)
        problems = json.loads(done.stdout).get('page_problems') if done.stdout.strip() else None
        return (done.returncode, text in ' '.join(problems or []) or text in done.stderr, 'Traceback' in done.stderr)

    def title_of(self, text):
        self.with_pages(titles=['notes/*.md'], files={'notes/x.md': text})
        return self.page_problem('first line is not a # heading')

    def test_a_page_that_starts_with_a_heading_passes(self):
        for text in ('# T\n', '\n\n# T\n', '\ufeff# T\n', '# T\r\n', '---\ntitle: x\n---\n# T\n', '---\nid: x\n---\n\n# T\n'):
            with self.subTest(text=repr(text)):
                self.assertEqual(self.title_of(text), (0, False, False))

    def test_a_page_that_does_not_start_with_a_heading_fails(self):
        for text in ('## T\n', '#T\n', '#!x\n', '# \n', '#\tT\n', ' # T\n', 'prose\n# T\n', '```\n# T\n```\n',
                     'Title\n=====\n', '<!-- c -->\n# T\n', '---\ntitle: T\n---\n', '', '\n\n',
                     '---\ntitle: T\n---\nprose\n', b'\xff\xfe'):
            with self.subTest(text=repr(text)):
                self.assertEqual(self.title_of(text), (1, True, False))

    def test_a_page_that_is_a_link_or_a_gitlink_or_unmerged_is_a_problem(self):
        for kind in ('link', 'gitlink', 'unmerged'):
            with self.subTest(kind=kind):
                self.with_pages(titles=['notes/*.md'], files={'notes/x.md': '# T\n', 'notes/y.md': '# U\n'})
                self.git('rm', '-q', '--cached', '-f', 'notes/y.md')
                if kind == 'link':
                    os.remove(os.path.join(self.root, 'notes', 'y.md'))
                    os.symlink('x.md', os.path.join(self.root, 'notes', 'y.md'))
                    self.git('add', '-f', 'notes/y.md')
                elif kind == 'gitlink':
                    self.git('update-index', '--add', '--cacheinfo', '160000,%s,notes/y.md' % self.base)
                else:
                    blob = self.git('hash-object', '-w', 'notes/x.md')
                    subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                                   input='100644 %s 2\tnotes/y.md\n' % blob)
                self.assertEqual(self.page_problem('notes/y.md')[:2], (1, True))
                self.git('reset', '-q', '--hard')

    def test_a_title_glob_that_matches_no_page_cannot_be_checked(self):
        self.with_pages(titles=['nowhere/*.md'])
        self.assertEqual(self.unusable(self.run_check(add=False), 'nowhere')[0::2], (1, ''))

    def test_a_title_page_deleted_from_the_worktree_is_exit_1_without_a_traceback(self):
        self.with_pages(titles=['notes/*.md'], files={'notes/x.md': '# T\n'})
        os.remove(os.path.join(self.root, 'notes', 'x.md'))
        self.assertEqual(self.page_problem()[0::2], (1, False))

    STAGE_LINES = '# Stage\n\nOne job: x.\n\n## Inputs\n\nDo NOT load: y.\n\n## Process\n\n## Check\n'

    def stage_pages(self, text):
        self.with_pages(lines=['One job:', 'Do NOT load'], files={'stages/01-a.md': text, 'stages/02-b.md': self.STAGE_LINES})

    def test_a_stage_page_holding_every_line_prefix_passes(self):
        self.stage_pages(self.STAGE_LINES)
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, json.loads(done.stdout)['page_problems']), (0, []))

    def test_a_stage_page_missing_a_prefix_fails_naming_it(self):
        self.stage_pages(self.STAGE_LINES.replace('One job:', 'The job:'))
        self.assertEqual(self.page_problem('stages/01-a.md: no line starting "One job:"')[:2], (1, True))

    def test_a_prefix_inside_a_fence_does_not_count_and_an_indented_one_does(self):
        self.stage_pages(self.STAGE_LINES.replace('One job: x.', '```\nOne job: x.\n```'))
        fenced = self.page_problem('One job:')
        self.stage_pages(self.STAGE_LINES.replace('One job: x.', '   One job: x.'))
        self.assertEqual((fenced[:2], self.page_problem()[0]), ((1, True), 0))

    def test_a_stage_page_that_is_not_a_regular_file_is_a_problem(self):
        self.stage_pages(self.STAGE_LINES)
        self.git('rm', '-q', '--cached', '-f', 'stages/01-a.md')
        os.remove(os.path.join(self.root, 'stages', '01-a.md'))
        os.symlink('02-b.md', os.path.join(self.root, 'stages', '01-a.md'))
        self.git('add', '-f', 'stages/01-a.md')
        self.assertEqual(self.page_problem('stages/01-a.md')[:2], (1, True))

    def test_the_page_keys_are_read_at_the_base_not_at_the_head(self):
        self.with_pages(titles=['notes/*.md'], files={'notes/x.md': 'prose\n'})
        self.base = self.commit('keys set')
        self.write('factory.toml', profile_text())
        self.assertEqual(self.run_check(base=self.base).returncode, 1)

    def test_a_tree_without_the_page_keys_prints_no_page_key(self):
        self.assertNotIn('page_problems', json.loads(self.run_check().stdout))

    def test_a_failed_git_call_under_the_page_rules_is_exit_1_without_a_traceback(self):
        self.with_pages(titles=['notes/*.md'], files={'notes/x.md': '# T\n'})
        with open(os.path.join(self.root, '.git', 'index'), 'wb') as handle:
            handle.write(b'not an index')
        self.assertEqual(self.page_problem()[0::2], (1, False))

    def test_the_page_keys_without_the_full_table_cannot_be_checked(self):
        for icm in ('[icm]\ntitle_globs = ["*.md"]\n\n', '[icm]\nstage_lines = ["One job:"]\n\n',
                    '[icm]\nskill_dir = ".agents/skills"\ntitle_globs = ["*.md"]\n\n'):
            with self.subTest(icm=icm[:30]):
                self.with_profile(icm)
                self.assertEqual(self.unusable(self.run_check())[0::2], (1, ''))

    # ---- the step budget --------------------------------------------------------------------------

    def with_budget(self, cap, files):
        """Set step_max_bytes, write `files` ({path: text or bytes}), stage everything; the stage pages are 01 and 02."""
        for name, text in files.items():
            self.write(name, text)
        self.with_profile(ICM.replace('\n\n', '\nstep_max_bytes = %d\n\n' % cap, 1))
        self.git('add', '-A', '-f')

    def budget_of(self, page_text, inputs=None, cap=900000, other_page='# Stage\n\n## Inputs\n\n## Process\n\n## Check\n'):
        """The budget_problems of the fixture with stages/01-a.md holding `page_text`; `inputs` are extra files."""
        files = dict(inputs or {})
        files['stages/01-a.md'] = page_text
        files['stages/02-b.md'] = other_page
        self.with_budget(cap, files)
        return json.loads(self.run_check(add=False).stdout)['budget_problems']

    def page(self, bullets, tail=''):
        return '# Stage\n\n## Inputs\n\n' + bullets + '\n\n## Process\n\n## Check\n' + tail

    def step(self, page_text, inputs=None):
        """The exact step size the fixture should give stages/01-a.md: entry + page + each distinct input, in bytes."""
        entry = open(os.path.join(self.root, 'AGENTS.md'), 'rb').read()
        return len(entry) + len(page_text.encode()) + sum(len(v if isinstance(v, bytes) else v.encode()) for v in (inputs or {}).values())

    def test_a_step_at_the_cap_passes_and_one_byte_over_fails_naming_both_numbers(self):
        page = self.page('- Working: `../data/a.txt`')
        inputs = {'data/a.txt': 'x' * 500}
        total = self.step(page, inputs)
        at = self.budget_of(page, inputs, cap=total)
        over = self.budget_of(page, inputs, cap=total - 1)
        self.assertEqual((at, over), ([], ['stages/01-a.md: %d bytes (entry, page, inputs), over icm.step_max_bytes %d'
                                           % (total, total - 1)]))

    def test_the_entry_and_a_file_named_twice_or_through_its_folder_count_once(self):
        page = self.page('- `../data/a.txt`\n- `../data/a.txt`\n- `../data/`\n- `../AGENTS.md`')
        inputs = {'data/a.txt': 'x' * 300}
        self.assertEqual(self.budget_of(page, inputs, cap=self.step(page, inputs)), [])

    def test_a_folder_input_counts_every_file_below_it(self):
        page = self.page('- `../data/`')
        inputs = {'data/a.txt': 'x' * 100, 'data/sub/b.txt': 'y' * 200}
        self.assertEqual(self.budget_of(page, inputs, cap=self.step(page, inputs)), [])
        self.assertEqual(len(self.budget_of(page, inputs, cap=self.step(page, inputs) - 1)), 1)

    def test_a_path_on_a_continuation_line_counts_and_one_on_a_do_not_load_line_does_not(self):
        page = self.page('- Working (this run):\n  `../data/a.txt` and more\n\nDo NOT load: `../data/big.txt`.')
        inputs = {'data/a.txt': 'x' * 100, 'data/big.txt': 'z' * 5000}
        self.assertEqual(self.budget_of(page, inputs, cap=self.step(page, {'data/a.txt': inputs['data/a.txt']})), [])

    def test_an_input_that_is_missing_untracked_a_link_or_outside_the_root_adds_nothing(self):
        page = self.page('- `../data/missing.txt`\n- `../data/loose.txt`\n- `../data/link.txt`\n- `../../outside.txt`\n- `/etc/hostname`')
        os.makedirs(os.path.join(self.root, 'data'), exist_ok=True)
        os.symlink('/etc/hostname', os.path.join(self.root, 'data', 'link.txt'))
        self.with_budget(self.step(page), {'stages/01-a.md': page})
        self.write('data/loose.txt', 'q' * 400)  # written after staging: untracked
        self.assertEqual(json.loads(self.run_check(add=False).stdout)['budget_problems'], [])

    def test_a_bullet_without_backticks_and_a_prose_path_add_nothing(self):
        page = self.page('- Working: ../data/a.txt\nThe file ../data/a.txt is nice.')
        self.assertEqual(self.budget_of(page, {'data/a.txt': 'x' * 900}, cap=self.step(page)), [])

    def test_a_root_relative_path_resolves_when_the_page_relative_one_does_not_and_never_twice(self):
        page = self.page('- `data/a.txt`\n- `stages/data/a.txt`')
        inputs = {'data/a.txt': 'r' * 100, 'stages/data/a.txt': 's' * 300}
        self.assertEqual(self.budget_of(page, inputs, cap=self.step(page, inputs)), [])

    def test_a_dot_input_counts_the_whole_repository(self):
        page = self.page('- `./`')
        got = self.budget_of(page, {'data/a.txt': 'x' * 2000}, cap=1500)
        self.assertEqual(len(got), 1)

    def test_a_path_that_becomes_the_root_after_the_page_folder_counts_the_whole_repository(self):
        for path in ('../', 'x/../../'):  # a bare .. is not a path to links.looks_like_path
            with self.subTest(path=path):
                page = self.page('- `%s`' % path)
                self.assertEqual(len(self.budget_of(page, {'data/a.txt': 'x' * 2000}, cap=1500)), 1)

    def test_the_page_folder_wins_when_both_resolutions_exist(self):
        page = self.page('- `data/a.txt`')
        inputs = {'data/a.txt': 'r' * 100, 'stages/data/a.txt': 's' * 300}
        wanted = self.step(page, {'stages/data/a.txt': inputs['stages/data/a.txt']})
        self.assertEqual((self.budget_of(page, inputs, cap=wanted), len(self.budget_of(page, inputs, cap=wanted - 1))), ([], 1))

    def test_a_gitlink_an_unmerged_file_and_a_linked_folder_add_nothing(self):
        page = self.page('- `../mod`\n- `../data/u.txt`\n- `../linked/`')
        self.with_budget(self.step(page), {'stages/01-a.md': page, 'data/u.txt': 'u' * 500})
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,mod' % self.base)
        blob = self.git('hash-object', '-w', 'data/u.txt')
        self.git('rm', '-q', '--cached', '-f', 'data/u.txt')
        subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                       input='100644 %s 2\tdata/u.txt\n' % blob)
        os.symlink('data', os.path.join(self.root, 'linked'))
        self.git('add', '-f', 'linked')
        self.assertEqual(json.loads(self.run_check(add=False).stdout)['budget_problems'], [])

    def test_a_stage_page_that_is_a_symbolic_link_cannot_be_sized(self):
        self.with_budget(1000, {'stages/02-b.md': '# Stage\n\n## Inputs\n\n## Process\n\n## Check\n'})
        self.git('rm', '-q', '--cached', '-f', 'stages/01-a.md')
        os.remove(os.path.join(self.root, 'stages', '01-a.md'))
        os.symlink('02-b.md', os.path.join(self.root, 'stages', '01-a.md'))
        self.git('add', '-f', 'stages/01-a.md')
        got = json.loads(self.run_check(add=False).stdout)['budget_problems']
        self.assertEqual(got, ['stages/01-a.md: not a regular tracked file (cannot size its step)'])

    def test_a_cap_of_zero_checks_nothing_and_adds_no_key(self):
        self.with_budget(0, {'data/a.txt': 'x' * 5000})
        self.assertNotIn('budget_problems', json.loads(self.run_check(add=False).stdout))

    def test_a_five_megabyte_non_utf8_input_is_sized_in_bytes_without_hanging(self):
        page = self.page('- `../data/big.bin`')
        started = time.monotonic()
        got = self.budget_of(page, {'data/big.bin': b'\xff' * 5000000}, cap=900000)
        self.assertEqual((len(got), int(got[0].split(': ')[1].split()[0]) > 5000000, time.monotonic() - started < 20),
                         (1, True, True))

    def test_the_sizes_are_the_worktree_s_even_when_git_dir_points_elsewhere(self):
        other = os.path.join(self.tmp, 'other')
        os.makedirs(other)
        subprocess.check_call(['git', 'init', '-q'], cwd=other)
        page = self.page('- `../data/a.txt`')
        self.with_budget(900000, {'stages/01-a.md': page, 'data/a.txt': 'x' * 700})
        env = dict(os.environ, GIT_DIR=os.path.join(other, '.git'), GIT_WORK_TREE=other)
        self.assertEqual(json.loads(self.run_check(add=False, env=env).stdout)['budget_problems'], [])

    def test_the_budget_is_read_at_the_base_and_an_over_budget_step_exits_1_with_its_line_on_stderr(self):
        self.with_budget(10, {})
        self.base = self.commit('cap 10')
        self.write('factory.toml', profile_text())
        done = self.run_check(base=self.base)
        self.assertEqual((done.returncode, 'over icm.step_max_bytes 10' in done.stderr), (1, True))

    def test_a_failed_git_call_under_the_budget_is_exit_1_without_a_traceback(self):
        self.with_budget(100000, {})
        with open(os.path.join(self.root, '.git', 'index'), 'wb') as handle:
            handle.write(b'not an index')
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (1, False))

    def test_the_budget_key_without_the_full_table_cannot_be_checked(self):
        for icm in ('[icm]\nstep_max_bytes = 100\n\n', '[icm]\nskill_dir = ".agents/skills"\nstep_max_bytes = 100\n\n'):
            with self.subTest(icm=icm[:30]):
                self.with_profile(icm)
                self.assertEqual(self.unusable(self.run_check())[0::2], (1, ''))

    # ---- numbered stages and check verdicts -------------------------------------------------------

    def with_names(self, numbered=None, check_globs=None, files=None, add=True):
        """Set numbered and check_globs in the profile, write `files` ({path: text or bytes}), stage everything."""
        extra = ('numbered = [%s]\n' % ', '.join('"%s"' % g for g in numbered) if numbered is not None else '') + (
            'check_globs = [%s]\n' % ', '.join('"%s"' % g for g in check_globs) if check_globs is not None else '')
        for name, text in (files or {}).items():
            self.write(name, text)
        self.with_profile(ICM.replace('\n\n', '\n' + extra + '\n', 1))
        if add:
            self.git('add', '-A', '-f')

    def name_problems_of(self, folder, name, glob=None, numbered_glob=None):
        self.with_names(numbered=[numbered_glob or folder + '/*.md'], files={'%s/%s' % (folder, name): '# x\n'})
        done = self.run_check(add=False)
        return json.loads(done.stdout)['name_problems'] if done.stdout.strip() else None

    def test_numbered_file_names_pass_and_the_others_fail(self):
        for index, (name, ok) in enumerate((('01_a.md', 1), ('00-x.md', 1), ('100_a.md', 1), ('1_a.md', 0), ('a01.md', 0),
                                           ('01a.md', 0), ('01.md', 0), ('01.x.md', 0), ('\u0661_a.md', 0))):
            with self.subTest(name=name):
                got = self.name_problems_of('d%d' % index, name)
                self.assertEqual(got, [] if ok else ['d%d/%s: expected a numbered name such as 01_name' % (index, name)])

    def test_a_glob_with_a_folder_wildcard_tests_the_folder_and_reports_it_once(self):
        self.with_names(numbered=['runs/*/CONTEXT.md'], files={
            'runs/01_research/CONTEXT.md': '# x\n', 'runs/research/CONTEXT.md': '# x\n', 'runs/research/more/CONTEXT.md': '# x\n'})
        self.assertEqual(json.loads(self.run_check(add=False).stdout)['name_problems'],
                         ['runs/research: expected a numbered name such as 01_name'])

    def test_a_glob_with_no_wildcard_tests_its_last_component_and_one_starting_with_a_wildcard_the_top_name(self):
        self.with_names(numbered=['top/plain.md', '*/01_x.md'], files={'top/plain.md': '# x\n', 'a/01_x.md': '# x\n'})
        self.assertEqual(sorted(p.split(':')[0] for p in json.loads(self.run_check(add=False).stdout)['name_problems']),
                         ['a', 'top/plain.md'])

    def test_a_skipped_folder_is_not_tested(self):
        self.with_names(numbered=['items/*.md'], files={'items/01_a.md': '# x\n', 'items/_archive/zzz.md': '# x\n',
                                                         'items/.hidden/zzz.md': '# x\n'})
        self.assertEqual(json.loads(self.run_check(add=False).stdout)['name_problems'], [])

    def test_a_numbered_glob_that_matches_nothing_cannot_be_checked(self):
        self.with_names(numbered=['nowhere/*.md'])
        self.assertEqual(self.unusable(self.run_check(add=False), 'nowhere')[0::2], (1, ''))

    def verdict_of(self, index, text):
        self.with_names(check_globs=['r%d/*/check.md' % index], files={'r%d/01/check.md' % index: text})
        done = self.run_check(add=False)
        return (done.returncode, json.loads(done.stdout)['verdict_problems'] if done.stdout.strip() else None,
                'Traceback' in done.stderr)

    def test_a_first_line_of_pass_or_fail_with_a_reason_passes(self):
        for index, text in enumerate(('pass', 'pass\n', 'pass\r\n', '\ufeffpass\n', 'fail: why', 'fail: why\nmore\n',
                                      'pass\n' + 'x' * 1000000)):
            with self.subTest(text=repr(text[:20])):
                self.assertEqual(self.verdict_of(index, text), (0, [], False))

    def test_any_other_first_line_fails_naming_the_file(self):
        for index, text in enumerate(('Pass\n', 'pass.\n', 'fail\n', 'fail:\n', 'fail:   \n', 'fail:why\n', 'FAIL: x\n',
                                      'pass \n', ' pass\n', '', '\n', '# Check\n', b'\xff\xfe')):
            with self.subTest(text=repr(text)):
                got = self.verdict_of(index, text)
                self.assertEqual((got[0], got[1], got[2]),
                                 (1, ['r%d/01/check.md: the first line is not pass or fail: <why>' % index], False))

    def test_a_verdict_file_that_is_a_link_or_unmerged_is_a_problem(self):
        for kind in ('link', 'unmerged'):
            with self.subTest(kind=kind):
                self.with_names(check_globs=['v/*/check.md'], files={'v/01/check.md': 'pass\n', 'v/02/check.md': 'pass\n'})
                self.git('rm', '-q', '--cached', '-f', 'v/02/check.md')
                if kind == 'link':
                    os.remove(os.path.join(self.root, 'v', '02', 'check.md'))
                    os.symlink('../01/check.md', os.path.join(self.root, 'v', '02', 'check.md'))
                    self.git('add', '-f', 'v/02/check.md')
                else:
                    blob = self.git('hash-object', '-w', 'v/01/check.md')
                    subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                                   input='100644 %s 2\tv/02/check.md\n' % blob)
                self.assertEqual(json.loads(self.run_check(add=False).stdout)['verdict_problems'],
                                 ['v/02/check.md: not a regular tracked file' if kind == 'link' else 'v/02/check.md: the entry is unmerged'])
                self.git('reset', '-q', '--hard')

    def test_a_check_glob_that_matches_nothing_is_not_an_error_yet_prints_the_key(self):
        self.with_names(check_globs=['runs/*/check.md'])
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, json.loads(done.stdout)['verdict_problems']), (0, []))

    def test_the_name_keys_print_only_when_set_and_each_alone(self):
        self.with_names(numbered=['stages/*.md'])
        only_names = json.loads(self.run_check(add=False).stdout)
        self.with_names(check_globs=['nothing/*'])
        only_verdicts = json.loads(self.run_check(add=False).stdout)
        self.assertEqual(('name_problems' in only_names, 'verdict_problems' in only_names,
                          'name_problems' in only_verdicts, 'verdict_problems' in only_verdicts), (True, False, False, True))

    def test_the_name_keys_are_read_at_the_base_and_main_exits_1_with_the_line_on_stderr(self):
        self.with_names(numbered=['bad/*.md'], files={'bad/x.md': '# x\n'})
        self.base = self.commit('keys set')
        self.write('factory.toml', profile_text())
        done = self.run_check(base=self.base)
        self.assertEqual((done.returncode, 'bad/x.md: expected a numbered name' in done.stderr), (1, True))

    def test_a_failed_git_call_under_the_name_rules_is_exit_1_without_a_traceback(self):
        self.with_names(check_globs=['r/*/check.md'], files={'r/01/check.md': 'pass\n'})
        with open(os.path.join(self.root, '.git', 'index'), 'wb') as handle:
            handle.write(b'not an index')
        done = self.run_check(add=False)
        self.assertEqual((done.returncode, 'Traceback' in done.stderr), (1, False))

    def test_the_name_keys_without_the_full_table_cannot_be_checked(self):
        for icm in ('[icm]\nnumbered = ["a/*.md"]\n\n', '[icm]\ncheck_globs = ["a/*.md"]\n\n',
                    '[icm]\nskill_dir = ".agents/skills"\nnumbered = ["a/*.md"]\n\n'):
            with self.subTest(icm=icm[:30]):
                self.with_profile(icm)
                self.assertEqual(self.unusable(self.run_check())[0::2], (1, ''))

    # ---- an index must be readable as rows (dataview.py) ----------------------------------------

    def index_lines(self, query):
        self.with_index('# Index\n\n```dataview\n%s\n```\n' % query)
        done = self.run_check()
        return (done.returncode, json.loads(done.stdout)['index_problems'] if done.stdout.strip() else None, 'Traceback' in done.stderr)

    def test_an_index_outside_the_evaluator_s_subset_fails_naming_the_clause(self):
        for clause, query in (('GROUP BY', 'TABLE status\nFROM "stages"\nGROUP BY status'), ('FLATTEN', 'TABLE status\nFROM "stages"\nFLATTEN status'),
                              ('WHERE length(status) = 2', 'TABLE status\nFROM "stages"\nWHERE length(status) = 2')):
            with self.subTest(clause=clause):
                self.assertEqual(self.index_lines(query), (1, ['INDEX.md: cannot be read outside Obsidian: %s' % clause], False))

    def test_an_index_with_a_rule_problem_is_reported_once_not_twice(self):
        got = self.index_lines('TABLE revision\nFROM "stages"')
        self.assertEqual((got[0], len(got[1]), 'revision' in got[1][0]), (1, 1, True))

    def test_an_index_page_that_is_unmerged_or_a_link_is_a_listed_problem_with_its_json_line(self):
        for kind in ('link', 'unmerged'):
            with self.subTest(kind=kind):
                self.with_index()
                self.git('add', '-A', '-f')
                if kind == 'link':
                    os.rename(os.path.join(self.root, 'INDEX.md'), os.path.join(self.root, 'REAL.md'))
                    os.symlink('REAL.md', os.path.join(self.root, 'INDEX.md'))
                    self.git('add', '-A', '-f')
                else:
                    blob = self.git('rev-parse', ':INDEX.md')
                    self.git('update-index', '--force-remove', 'INDEX.md')
                    subprocess.run(['git', 'update-index', '--index-info'], cwd=self.root, text=True, check=True,
                                   input='100644 %s 2\tINDEX.md\n' % blob)
                done = self.run_check(add=False)
                self.assertEqual((done.returncode, 'INDEX.md' in ' '.join(json.loads(done.stdout)['index_problems']), 'Traceback' in done.stderr),
                                 (1, True, False))
                self.git('reset', '-q', '--hard')

    def test_the_evaluator_is_not_loaded_without_indexes_and_a_missing_or_broken_one_is_exit_1(self):
        self.with_index(icm=ICM)
        gate = self.copy_gate()
        script = os.path.join(gate, 'pipeline', 'checks', 'icm.py')
        without = self.run_check(script=script)
        self.with_index()
        missing = self.run_check(script=script)
        with open(os.path.join(gate, 'pipeline', 'checks', 'dataview.py'), 'w') as handle:
            handle.write('raise RuntimeError("boom")\n')
        broken = self.run_check(script=script)
        self.assertEqual([(d.returncode, d.stdout == '', 'Traceback' in d.stderr) for d in (without, missing, broken)],
                         [(0, False, False), (1, True, False), (1, True, False)])

    def test_an_unclosed_quote_followed_by_fifty_thousand_escaped_quotes_is_read_in_linear_time(self):
        started = time.monotonic()
        got = self.index_lines('TABLE status AS "x' + '\\"' * 50000 + '\nFROM "stages"')
        self.assertEqual((got[2], time.monotonic() - started < 10), (False, True))

    def test_a_field_with_an_unclosed_label_is_now_checked(self):
        got = self.index_lines('TABLE revision AS "label\nFROM "stages"')
        self.assertEqual((got[0], any('revision' in line for line in got[1] or [])), (1, True))


class FactoryAdoptionTest(unittest.TestCase):
    """The factory's own tree, with its own factory.toml [icm] table and gate, is the model project."""

    @classmethod
    def setUpClass(cls):
        sys.path[:0] = [HERE, os.path.join(HERE, 'checks')]
        import icm
        import profile
        cls.icm, cls.profile = icm, profile
        with open(os.path.join(FACTORY, 'factory.toml'), 'rb') as handle:
            cls.values = profile.validate_profile(tomllib.loads(handle.read().decode('utf-8')), 'factory.toml', 'worktree')

    def test_the_icm_table_is_the_four_headings_over_both_stage_folders(self):
        table = self.values['icm']
        self.assertEqual((table['entry'], list(table['stage_globs']), list(table['headings'])), (
            'AGENTS.md', ['stages/*.md', 'workflow/stages/*.md'], ['## Inputs', '## Process', '## Outputs', '## Check']))

    def test_the_entry_is_capped_at_sixty_lines_and_the_other_agents_files_point_at_it(self):
        table = self.values['icm']
        self.assertEqual((table['entry_max_lines'], list(table['pointers'])), (60, ['CLAUDE.md', 'GEMINI.md']))

    def test_the_icm_gate_lists_the_evaluator_as_trusted_and_has_a_timeout(self):
        gate = {gate['name']: gate for gate in self.values['gates']}['icm']
        self.assertEqual(('pipeline/checks/dataview.py' in gate['trusted'], gate['timeout']), (True, 120))

    def test_the_factorys_own_entry_and_pointers_pass_their_rules(self):
        self.assertEqual(self.icm.check(FACTORY, self.values['icm'])['entry_problems'], [])

    def test_the_stage_pages_are_numbered_and_the_factory_keeps_its_break_of_invariant_6(self):
        table = self.values['icm']
        self.assertEqual((list(table['numbered']), list(table['check_globs'])), (['stages/*.md', 'workflow/stages/*.md'], []))
        self.assertEqual(self.icm.check(FACTORY, table)['name_problems'], [])

    def test_the_factory_sets_no_budget_and_one_stage_page_is_over_upstream_s_32000_bytes(self):
        """The recorded gap (stages/00-project-contract.md, 'Known gaps'): a cap tuned to pass is not a budget, so the
        factory sets none. When this page is split, this spec fails: set `step_max_bytes = 32000` and drop it."""
        self.assertEqual(self.values['icm']['step_max_bytes'], 0)
        over = self.icm.check(FACTORY, dict(self.values['icm'], step_max_bytes=32000))['budget_problems']
        self.assertEqual(sorted(line.split(':')[0] for line in over), ['stages/00-project-contract.md'])
        attest = self.icm.check(FACTORY, dict(self.values['icm'], step_max_bytes=1))['budget_problems']
        size = [int(line.split(': ')[1].split()[0]) for line in attest if line.startswith('stages/05-attest.md:')][0]
        self.assertLess(size, 25000)

    def test_the_pages_start_with_a_heading_and_every_stage_page_holds_the_two_lines(self):
        table = self.values['icm']
        self.assertEqual((list(table['title_globs']), list(table['stage_lines'])), (
            ['stages/*.md', 'workflow/CONTEXT.md', 'workflow/stages/*.md'], ['One job:', 'Do NOT load']))
        self.assertEqual(self.icm.check(FACTORY, table)['page_problems'], [])

    def test_the_factorys_own_tree_passes_its_own_rules(self):
        result = self.icm.check(FACTORY, self.values['icm'])
        self.assertEqual((result['broken'], result['missing_headings'], result['unreachable']), ([], [], []))

    def test_the_icm_gate_is_advisory_and_runs_trusted_from_the_base(self):
        gates = {gate['name']: gate for gate in self.values['gates']}
        gate = gates['icm']
        self.assertEqual((gate['phase'], gate['blocking'], list(gate['argv']), list(gate['trusted']), gate['trusted_from']), (
            'precheck', False, ['python3', '-I', 'pipeline/checks/icm.py', '--base', '$FACTORY_BASE_SHA',
                                '--worktree', '$FACTORY_CANDIDATE'],
            ['pipeline/checks/icm.py', 'pipeline/checks/dataview.py', 'pipeline/profile.py', '_tools/links.py'], 'base'))


if __name__ == '__main__':
    unittest.main()
