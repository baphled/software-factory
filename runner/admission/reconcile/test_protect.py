import unittest
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.paths import Work, WorkExceeded, is_pattern
from runner.admission.reconcile.protect import effective_globs, minimum, protects

PROFILE, POLICY = "factory.toml", "rules/policy.json"
MINIMUM = (PROFILE, POLICY, ".github/**", ".githooks/**")
PROTECTED = ("factory.toml", "Factory.TOML", "rules/policy.json", ".github", ".github/workflows/ci.yml",
             ".GITHOOKS/pre-push", ".githooks/pre-commit")
FREE = ("docs/x.md", "rules/other.json", "factory.toml.bak", ".githubx/a", "scripts/x.py", "sub/factory.toml")


class MinimumTest(unittest.TestCase):
    def test_the_minimum_is_the_profile_the_policy_and_the_two_folders_and_is_grammatical(self):
        self.assertEqual(minimum(PROFILE, POLICY), MINIMUM)
        self.assertTrue(all(map(is_pattern, MINIMUM)))

    def test_a_project_without_a_policy_gets_the_other_three(self):
        self.assertEqual(minimum(PROFILE), (PROFILE, ".github/**", ".githooks/**"))

    def test_a_policy_that_is_the_profile_file_is_listed_once(self):
        self.assertEqual(minimum(PROFILE, PROFILE), (PROFILE, ".github/**", ".githooks/**"))

    def test_a_file_that_is_not_a_literal_path_is_refused(self):
        for bad in ("", "../x", "a/*", "/abs", "a b", None, 5):
            with self.subTest(bad=bad), self.assertRaisesRegex(ReconcileError, "literal"):
                minimum(bad, POLICY)
        with self.assertRaisesRegex(ReconcileError, "literal"):
            minimum(PROFILE, "../policy.json")

    def test_the_minimum_names_no_project(self):
        self.assertFalse(any("reconcile" in entry or "scripts" in entry for entry in minimum("p.toml", "q.json")))


class EffectiveGlobsTest(unittest.TestCase):
    def test_additions_follow_the_minimum_without_duplicates(self):
        for configured, tail in (([], ()), (list(MINIMUM), ()), (["docs/**", ".github/**", "docs/**"], ("docs/**",))):
            with self.subTest(configured=configured):
                self.assertEqual(effective_globs(configured, PROFILE, POLICY), MINIMUM + tail)

    def test_a_planted_policy_that_lists_fewer_entries_still_gets_the_whole_minimum(self):
        for planted in ([], ["docs/**"], [".github/**"], ["factory.toml", "docs/**"]):
            with self.subTest(planted=planted):
                self.assertTrue(set(MINIMUM) <= set(effective_globs(planted, PROFILE, POLICY)))

    def test_a_planted_policy_that_exempts_a_minimum_entry_is_refused(self):
        for entry in MINIMUM:
            for planted in (["!" + entry], ["docs/**", "!" + entry]):
                with self.subTest(planted=planted), self.assertRaisesRegex(ReconcileError, "exempt"):
                    effective_globs(planted, PROFILE, POLICY)

    def test_an_ungrammatical_or_non_list_configuration_is_refused(self):
        for configured in ("rules/**", None, 7, ["rules/**", "../x"], ["a b"], ["/abs"], [5], [None]):
            with self.subTest(configured=configured), self.assertRaises(ReconcileError):
                effective_globs(configured, PROFILE, POLICY)
        with self.assertRaisesRegex(ReconcileError, "grammar"):
            effective_globs(["docs/**", "a b", 5], PROFILE, POLICY)

    def test_the_policy_file_stays_protected_even_when_the_policy_omits_it(self):
        self.assertTrue(protects(effective_globs([], PROFILE, POLICY), POLICY))


class ProtectsTest(unittest.TestCase):
    def test_minimum_protects_case_folded_and_wildcards_stay_inside_a_segment(self):
        self.assertEqual([protects(MINIMUM, path) for path in PROTECTED], [True] * len(PROTECTED))
        self.assertEqual([protects(MINIMUM, path) for path in FREE], [False] * len(FREE))
        globs = effective_globs(["docs/**"], PROFILE, POLICY)
        self.assertEqual([protects(globs, path) for path in ("docs/guide.md", "docs/guide", "../factory.toml")],
                         [True, True, False])

    def test_a_spent_work_budget_raises_instead_of_answering(self):
        self.assertRaises(WorkExceeded, protects, MINIMUM, "factory.toml", Work(1))


if __name__ == "__main__":
    unittest.main()
