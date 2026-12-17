"""The job workflow pages (`workflow/`: CONTEXT.md, the five stage pages, the four templates) are in the repository,
carry the ICM headings the stage pages need, reach every stage from CONTEXT.md, and name no repository path that is
missing. Paths in the workspace folder (`jobs/`, `_meta/`, its scripts) are the pages' stated exceptions."""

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

if __name__ == '__main__':
    unittest.main()
