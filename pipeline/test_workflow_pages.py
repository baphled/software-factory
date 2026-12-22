"""The job workflow pages (`workflow/`: CONTEXT.md, the five stage pages, the four templates) are in the repository,
carry the ICM headings the stage pages need, reach every stage from CONTEXT.md, name no repository path that is
missing, and each start with its front-matter block. Paths in the workspace folder (`jobs/`, `_meta/`, its scripts)
are the pages' stated exceptions."""

import importlib.util
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FLOW = os.path.join(ROOT, 'workflow')
STAGES = ('01-decide.md', '02-change.md', '03-check.md', '04-land.md', '05-canary.md')
TEMPLATES = ('decide.md', 'change.md', 'check.md', 'landed.md')
HEADINGS = ('## Inputs', '## Process', '## Outputs', '## Check')
# What the pages name that lives in the workspace folder (~/Dropbox/software-factory), not in this repository: the
# job folders, its notes and plan, its scripts, and the job files each stage reads or writes.
WORKSPACE = re.compile(r'^(jobs/|_meta/|PLAN\.md$|AGENTS\.md$|_tools/(status|claim|start-job|finish-job|land-pr)\.)')
JOB_FILES = ('decide.md', 'change.md', 'check.md', 'landed.md')
LINK = re.compile(r'\[[^\]]*\]\(([^)\s#]+)(?:#[^)]*)?\)')
TICK = re.compile(r'`([^`\s]+)`')
PLACEHOLDER = re.compile(r'[{}<>*?|$]')


def pages():
    """Every page of workflow/ as a relative path."""
    found = []
    for folder, _, names in os.walk(FLOW):
        found += [os.path.relpath(os.path.join(folder, n), FLOW) for n in names if n.endswith('.md')]
    return sorted(found)


def read(rel):
    with open(os.path.join(FLOW, rel), encoding='utf-8') as handle:
        return handle.read()


def outside_fences(text):
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith('```'):
            fenced = not fenced
        elif not fenced:
            yield line


def exists_from(page, target):
    here = os.path.dirname(os.path.join(FLOW, page))
    return os.path.exists(os.path.join(here, target)) or os.path.exists(os.path.join(ROOT, target))


def names_a_repo_file(token):
    """A backticked word that is a file path of this repository (not a workspace path, a placeholder or a command)."""
    return (bool(re.search(r'\.\w{1,5}$', token)) and not PLACEHOLDER.search(token) and not token.startswith('~')
            and not WORKSPACE.match(token) and token not in JOB_FILES)


_SPEC = importlib.util.spec_from_file_location('front_matter', os.path.join(HERE, 'front_matter.py'))
front_matter = importlib.util.module_from_spec(_SPEC)  # the one reader of a document's front matter
_SPEC.loader.exec_module(front_matter)
# The templates' front matter (PLAN-SF-033 FMD3): each job-document template starts with a block that holds the keys
# every note of its kind has, and never one that depends on the job. `tags` is the one-element list the migration tool
# writes (`pipeline/migrate_job_front_matter.py`). A template's body is the base's (commit 5115781, as literals here,
# never read from git): its first line, and the decide template's line 9, which the block moves down, not aside.
KEYS = {'decide.md': ('tags', 'job', 'kind', 'title', 'created'), 'change.md': ('tags', 'job', 'kind', 'created'),
        'check.md': ('tags', 'job', 'kind', 'created'), 'landed.md': ('tags', 'job', 'kind', 'created')}
TAG = {'decide.md': 'job', 'change.md': 'job-record', 'check.md': 'job-record', 'landed.md': 'job-record'}
FIRST = {'decide.md': '# <YYYY-MM-DD>-<kind>-<description>: what changes and why',
         'change.md': '# <job name>: what was changed', 'check.md': 'pass', 'landed.md': '# <job name>: landed'}
DECIDE_LINE_9 = ('How it is checked: a backticked command, an exit code, or a backticked file with its first line or a '
                 'literal it must hold')
CHECK_SENTENCE = ('The first line of the body, after the front matter block, is `pass` or `fail: <why>`; nothing else '
                  'may come first in the body.')
CHECK_KEPT = ('One line per point of decide.md follows, each with its evidence. Written by an agent that did not make '
              'the change.')


class WorkflowPagesTest(unittest.TestCase):
    def test_context_page_exists(self):
        self.assertTrue(os.path.isfile(os.path.join(FLOW, 'CONTEXT.md')))

    def test_every_stage_page_exists(self):
        self.assertEqual([n for n in STAGES if not os.path.isfile(os.path.join(FLOW, 'stages', n))], [])

    def test_every_template_exists(self):
        self.assertEqual([n for n in TEMPLATES if not os.path.isfile(os.path.join(FLOW, 'templates', n))], [])

    def test_every_stage_page_has_the_icm_headings(self):
        missing = [(n, h) for n in STAGES for h in HEADINGS
                   if h not in read(os.path.join('stages', n)).splitlines()]
        self.assertEqual(missing, [])

    def test_every_stage_page_states_its_one_job_and_what_not_to_load(self):
        bad = [n for n in STAGES if 'One job:' not in read(os.path.join('stages', n))
               or 'Do NOT load:' not in read(os.path.join('stages', n))]
        self.assertEqual(bad, [])

    def test_context_page_links_every_stage_page(self):
        text = read('CONTEXT.md')
        self.assertEqual([n for n in STAGES if 'stages/' + n not in text], [])

    def test_context_page_says_the_workspace_scripts_run_from_the_workspace_folder(self):
        self.assertIn('workspace folder `~/Dropbox/software-factory`', read('CONTEXT.md'))

    def test_every_relative_link_resolves(self):
        broken = [(p, m) for p in pages() for line in outside_fences(read(p)) for m in LINK.findall(line)
                  if not re.match(r'^[a-z]+:', m) and not exists_from(p, m)]
        self.assertEqual(broken, [])

    def test_every_backticked_repository_file_exists(self):
        missing = [(p, t) for p in pages() for line in outside_fences(read(p)) for t in TICK.findall(line)
                   if names_a_repo_file(t) and not exists_from(p, t)]
        self.assertEqual(missing, [])

    def test_no_page_still_points_at_the_workspace_copies(self):
        old = [p for p in pages() if '_templates/' in read(p) or '../../../Projects' in read(p)]
        self.assertEqual(old, [])

    def test_the_iterative_local_runs_are_make_fast_and_the_full_run_is_once_in_change(self):
        change, check, land = (read(os.path.join('stages', n)) for n in ('02-change.md', '03-check.md', '04-land.md'))
        for text in (change, check, land):
            self.assertIn('`make fast`', text)
        self.assertIn('`ALL=1 make fast`', change)
        self.assertIn('`make check` (the README\'s three commands) once', change)
        self.assertIn('After a fix, run `make fast`, then the full `make check` again.', change)
        self.assertIn('the one full `make check` passes after the last edit', change)
        self.assertIn("`Test (pipeline)` is the full gate", land)
        for text in (check, land):
            self.assertNotIn('both test commands', text.lower().split('## outputs')[0])

    def test_what_the_pages_say_make_fast_skips_is_what_the_runner_skips(self):
        with open(os.path.join(ROOT, 'pipeline', 'run_tests.py'), encoding='utf-8') as handle:
            runner = handle.read()
        self.assertIn("DIFFERENTIAL = 'test_check_differential.py'", runner)
        self.assertIn("CHECKS = 'pipeline/checks/'", runner)
        self.assertIn("'pipeline/profile.py'", runner)
        with open(os.path.join(ROOT, 'Makefile'), encoding='utf-8') as handle:
            self.assertIn('--all', handle.read())

    def test_the_decide_page_lists_the_owner_only_kinds_and_reserved_acts_the_check_holds(self):
        spec = importlib.util.spec_from_file_location(
            'owner_decision', os.path.join(HERE, 'checks', 'owner_decision.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = read(os.path.join('stages', '01-decide.md')).replace('\n', ' ')
        kinds = re.findall(r'Owner-only kinds: (.*?)  ', text)
        acts = re.findall(r'Owner-reserved acts: (.*?)  ', text)
        self.assertEqual((len(kinds), len(acts)), (1, 1))
        self.assertEqual(tuple(k.strip() for k in kinds[0].split(',')), module.KINDS)
        self.assertEqual(tuple(a.strip() for a in acts[0].split(';')), module.RESERVED)

    def test_the_decide_pages_stop_only_for_owner_only_decisions(self):
        self.assertIn('Owner-only:', read(os.path.join('templates', 'decide.md')) + read('CONTEXT.md'))
        self.assertNotIn('ask, and stop', read(os.path.join('stages', '01-decide.md')))


class TemplateFrontMatter(unittest.TestCase):
    """Each job-document template starts with a front-matter block, and its body is the base's (PLAN-SF-033 FMD3)."""

    def keys(self, name):
        """The keys of the template's leading block, in file order."""
        return front_matter.split(read(os.path.join('templates', name)))[0]

    def test_each_template_starts_with_a_block_holding_exactly_its_keys_in_order(self):
        for name in TEMPLATES:
            self.assertEqual(tuple(self.keys(name)), KEYS[name], name)

    def test_no_template_holds_a_key_that_depends_on_the_job(self):
        for name in TEMPLATES:
            self.assertFalse({'plan', 'packet', 'commit'} & set(self.keys(name)), name)

    def test_the_kind_is_the_template_s_own_and_the_tags_are_the_migration_tool_s(self):
        for name in TEMPLATES:
            lines = read(os.path.join('templates', name)).splitlines()
            self.assertEqual((self.keys(name)['kind'], self.keys(name)['tags']), (name[:-3], [TAG[name]]), name)
            self.assertIn('tags: [%s]' % TAG[name], lines, name)

    def test_the_first_body_line_of_each_template_is_the_base_s(self):
        for name in TEMPLATES:
            self.assertEqual(front_matter.first_line(read(os.path.join('templates', name))), FIRST[name], name)

    def test_line_9_of_the_decide_template_keeps_its_words_and_moves_down_by_the_block(self):
        lines = read(os.path.join('templates', 'decide.md')).splitlines()
        self.assertEqual(front_matter.split('\n'.join(lines) + '\n')[1].splitlines()[8], DECIDE_LINE_9)
        self.assertEqual(lines.index(DECIDE_LINE_9), lines.index('---', 1) + 9)

    def test_the_check_template_keeps_pass_first_and_its_comment_names_the_first_line_of_the_body(self):
        comment = ' '.join(read(os.path.join('templates', 'check.md')).split())
        self.assertIn(CHECK_SENTENCE, comment)
        self.assertIn(CHECK_KEPT, comment)
        for name in TEMPLATES:
            self.assertNotIn('The first line is `pass`', ' '.join(read(os.path.join('templates', name)).split()), name)

    def test_the_reading_of_a_block_holds_for_an_empty_body_and_for_one_that_opens_with_a_heading(self):
        for body in ('', '# A heading\n'):
            text = '---\nkind: decide\n---\n' + body
            keys, first = front_matter.split(text)[0], front_matter.first_line(text)
            self.assertEqual((list(keys), first), (['kind'], body.rstrip('\n')))

if __name__ == '__main__':
    unittest.main()
