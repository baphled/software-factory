"""docs_precheck.py on a temporary project: the line limit, the citation grammar, the pull-request numbering and
the base's name are the profile's [docs] table; a table with a citation pattern of fewer than two groups checks
no citation and says so; a project without a profile gets no verdict."""
import contextlib
import io
import unittest

import docs_precheck
from test_profile_home import HelperTestCase, Project, set_key

CITATION = r'`((?:[\w./-]+/)?[\w-]+\.(?:go|py)):(\d+)(?:-(\d+))?`'  # an optional folder, the file, the line


def profile_text(text):
    text = set_key(text, 'docs', 'columns', 40)
    text = set_key(text, 'docs', 'citation', CITATION)
    text = set_key(text, 'docs', 'pr_number', r'(?:Merged in|in) #(\d+)')
    return set_key(text, 'docs', 'base_name', 'origin/trunk')


def rule(count):
    """A line of exactly count columns whose last column is a space, so the limit's rule (no whitespace after the
    limit's column means one long word) does not exempt it: the space sits at index count - 1."""
    head = 'a line of %d columns: ' % count
    return head + 'x' * (count - len(head) - 1) + ' '


class DocsPrecheckTest(HelperTestCase):
    def setUp(self):
        super().setUp()
        self.project = Project(profile_text)
        self.addCleanup(self.project.remove)
        self.project.put('pkg/a.py', 'one\ntwo\nthree\n')
        self.project.git('add', '-A')  # pkg/a.py is in the index, so ls-files finds it; it is no markdown

    def stage(self, relative, text):
        self.project.put(relative, text)
        self.project.git('add', '--', relative)

    def run_precheck(self, project=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = docs_precheck.main([(project or self.project).worktree, (project or self.project).head])
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_a_non_table_line_over_the_profiles_limit_fails_and_is_named(self):
        self.stage('docs/LONG.md', '# Long\n\n%s\n' % rule(45))
        code, out, _ = self.run_precheck()
        self.assertEqual(code, 1)
        self.assertEqual(out, ['docs_precheck FAILED: lines over 40 columns (MD013):',
                               '   docs/LONG.md: 45 cols: %s' % rule(45)])

    def test_table_rows_fenced_code_and_one_long_word_are_admitted(self):
        self.stage('docs/FINE.md', '# Fine\n\n| %s| x |\n\n```text\n%s\n```\n\n%s\n' % (
            rule(45), rule(45), 'https://example.invalid/' + 'y' * 50))
        code, out, _ = self.run_precheck()
        self.assertEqual((code, out), (0, ['docs_precheck ok (1 markdown files)']))

    def test_a_line_at_the_limit_is_admitted_and_one_over_is_not(self):
        self.stage('docs/EDGE.md', '# Edge\n\n%s\n' % rule(40).rstrip())
        self.assertEqual(self.run_precheck()[0], 0)
        self.stage('docs/EDGE.md', '# Edge\n\n%s\n' % rule(41))
        self.assertEqual(self.run_precheck()[0], 1)

    def test_citations_are_checked_with_the_profiles_grammar(self):
        self.stage('docs/CITE.md', '# Cite\n\nSee `pkg/a.py:999` and\n`pkg/none.go:3`;\n`pkg/a.py:2-3` is fine.\n')
        code, out, _ = self.run_precheck()
        self.assertEqual(code, 0)
        self.assertEqual(out, ['docs_precheck warning: docs/CITE.md: pkg/a.py:999 beyond the file (3 lines)',
                               'docs_precheck warning: docs/CITE.md: cited file not found: pkg/none.go',
                               'docs_precheck ok (1 markdown files)'])

    def test_a_pull_request_number_is_sought_on_the_base_under_the_profiles_name_for_it(self):
        self.stage('docs/PR.md', '# PR\n\nMerged in #1; in #7 it changed.\n\nMerged in #7 too.\n')
        code, out, _ = self.run_precheck()
        self.assertEqual(code, 0)
        self.assertEqual(out, ["docs_precheck warning: PR #7 is not on origin/trunk (fine for an open PR; check the "
                               "wording says 'in review')", 'docs_precheck ok (1 markdown files)'])

    def test_a_citation_pattern_with_fewer_than_two_groups_checks_no_citation_and_says_so(self):
        project = Project(lambda text: set_key(text, 'docs', 'citation', r'\.go:[0-9]+'))  # the blank fixture's own
        self.addCleanup(project.remove)
        project.put('docs/CITE.md', '# Cite\n\nSee `pkg/a.py:999` and pkg/none.go:3.\n')
        project.git('add', '--', 'docs/CITE.md')
        code, out, _ = self.run_precheck(project)
        self.assertEqual(code, 0)
        self.assertEqual(out, ['docs_precheck warning: docs.citation in the profile has fewer than 2 capturing groups; '
                               'file:line citations are not checked', 'docs_precheck ok (1 markdown files)'])

    def a_grammar_project(self, citation, pr_number, cited):
        """A second project whose citation grammar and pull request numbering are the test's, with one staged line."""
        project = Project(lambda text, c=citation, p=pr_number: set_key(
            set_key(profile_text(text), 'docs', 'citation', c), 'docs', 'pr_number', p))
        self.addCleanup(project.remove)
        project.put('pkg/a.py', 'one\ntwo\nthree\n')
        project.put('docs/CITE.md', '# Cite\n\n%s\n' % cited)
        project.git('add', '-A')
        return self.run_precheck(project)

    def test_a_citation_grammar_with_fewer_than_two_groups_checks_no_citation_and_says_so_once(self):
        code, out, _ = self.a_grammar_project(r'([\w-]+\.py):[0-9]+', r'(?:in|Merged in) #([0-9]+)',
                                             'See `pkg/a.py:999`; in #7 it came.')
        self.assertEqual(code, 0)
        self.assertEqual(out, ['docs_precheck warning: docs.citation in the profile has fewer than 2 capturing groups; '
                               'file:line citations are not checked',
                               "docs_precheck warning: PR #7 is not on origin/trunk (fine for an open PR; check the "
                               "wording says 'in review')", 'docs_precheck ok (1 markdown files)'])

    def test_a_citation_whose_line_is_no_number_is_no_citation(self):
        code, out, _ = self.a_grammar_project(CITATION, r'(?:in|Merged in) #([0-9]+)', 'See `pkg/a.py:x9`.')
        self.assertEqual((code, out), (0, ['docs_precheck ok (1 markdown files)']))

    def test_a_numbering_grammar_with_no_group_checks_no_number_and_says_so_once(self):
        code, out, _ = self.a_grammar_project(CITATION, r'(?:in|Merged in) #[0-9]+', 'In #7 it came; `pkg/a.py:2`.')
        self.assertEqual(code, 0)
        self.assertEqual(out, ['docs_precheck warning: docs.pr_number in the profile has no capturing group; pull '
                               'request numbers are not checked', 'docs_precheck ok (1 markdown files)'])

    def test_a_number_that_is_no_number_is_no_pull_request(self):
        code, out, _ = self.a_grammar_project(CITATION, r'(?:in|Merged in) #([a-z]+)', 'In #x it came.')
        self.assertEqual((code, out), (0, ['docs_precheck ok (1 markdown files)']))

    def test_no_staged_markdown_is_an_ok_verdict(self):
        code, out, _ = self.run_precheck()
        self.assertEqual((code, out), (0, ['docs_precheck ok (0 markdown files)']))

    def test_a_project_without_a_profile_gets_no_verdict_and_exits_four_naming_the_fix(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        code, out, err = self.run_precheck(project)
        self.assertEqual((code, out), (4, []))
        self.assertIn('has no factory.toml at %s' % project.head, err)
        self.assertIn("add one through the project's own review", err)


if __name__ == '__main__':
    unittest.main()
