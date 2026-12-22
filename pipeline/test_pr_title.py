"""Specs for pr_title.py, the PR title builder (the plain-names plan, section 5): the type from the label's kind word,
the heading's words or else the label's, nothing cut, the case and fit as sent. The policies are the fixtures under
specs/plain-names/fixtures/ or inline."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import pr_title  # noqa: E402

FIXTURES = os.path.join(ROOT, "specs", "plain-names", "fixtures")
FIRST_MAP = "feat=feature fix=fix chore=chore docs=docs refactor=refactor test=test perf=perf revert=revert"
FACTORY = "feat=feat fix=fix chore=chore docs=docs refactor=refactor test=test"
PACKET = "PLAN-SF-020/PD3"


def policy(name):
    return pr_title.load_rules(os.path.join(FIXTURES, name))


def inline(rules):
    """The rules of a policy that names only RULES (the others take the defaults)."""
    return pr_title.rules_of({**pr_title.subject().DEFAULT_CONFIG, **rules})


class Lookup(unittest.TestCase):
    def kind(self, text, label, rules=None):
        return pr_title.type_for(label, pr_title.change_kinds(text), rules or pr_title.rules_of(None))

    def test_under_the_first_project_map_the_labels_give_their_types(self):
        for kind, expected in (("feature", "feat"), ("feat", "feat"), ("research", "docs"), ("docs", "docs"),
                               ("fix", "fix")):
            with self.subTest(kind=kind):
                self.assertEqual(self.kind(FIRST_MAP, kind), expected)

    def test_under_the_factory_map_feature_gives_feat_by_the_fallback(self):
        self.assertEqual(self.kind(FACTORY, "feature"), "feat")
        self.assertEqual(self.kind(FACTORY, "feat"), "feat")

    def test_a_kind_no_step_covers_is_refused_naming_it(self):
        with self.assertRaises(pr_title.TitleError) as caught:
            self.kind(FIRST_MAP, "spike")
        self.assertIn("spike", str(caught.exception))

    def test_a_type_the_policy_does_not_allow_is_refused_naming_the_type(self):
        rules = inline({"type-enum": [2, "always", ["feat", "fix"]]})
        with self.assertRaises(pr_title.TitleError) as caught:
            self.kind(FIRST_MAP, "research", rules)
        self.assertIn("docs", str(caught.exception))

    def test_a_type_the_policy_lists_is_taken_by_the_third_step(self):
        rules = inline({"type-enum": [2, "always", ["feat", "perf"]]})
        self.assertEqual(self.kind("", "perf", rules), "perf")
        with self.assertRaises(pr_title.TitleError):
            self.kind("", "fix", rules)

    def test_the_change_kinds_text_is_read_by_the_budget_check(self):
        self.assertEqual(pr_title.change_kinds(""), {})
        with self.assertRaises(ValueError):
            pr_title.change_kinds("feat")


class Build(unittest.TestCase):
    def test_the_lower_case_policy_lower_cases_the_words_and_the_bracket(self):
        rules = policy("lower-case-policy.json")
        built = pr_title.build("feature-parallel-delivery-scheduler: Parallel Delivery Scheduler", PACKET,
                               pr_title.change_kinds(FIRST_MAP), rules)
        self.assertEqual(built, "feat: parallel delivery scheduler (plan-sf-020 pd3)")
        done = subprocess.run([sys.executable, "-B", os.path.join(HERE, "checks", "subject.py"), "--config",
                               os.path.join(FIXTURES, "lower-case-policy.json"), "--header", built],
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_no_policy_keeps_the_case_of_the_words_and_the_codes(self):
        built = pr_title.build("feature-x-y: Parallel Delivery Scheduler", PACKET, {}, pr_title.rules_of(None))
        self.assertEqual(built, "feat: Parallel Delivery Scheduler (PLAN-SF-020 PD3)")

    def test_a_policy_file_without_rules_is_the_default_policy(self):
        rules = pr_title.rules_of(pr_title.subject().DEFAULT_CONFIG)
        self.assertEqual(pr_title.build("fix-x-y: The Fix", PACKET, {}, rules), "fix: the fix (plan-sf-020 pd3)")

    def test_a_heading_with_no_colon_is_all_words(self):
        built = pr_title.build("fix-x-y", PACKET, {}, pr_title.rules_of(None))
        self.assertEqual(built, "fix: fix-x-y (PLAN-SF-020 PD3)")


class Length(unittest.TestCase):
    RULES = policy("lower-case-policy.json")  # the whole title 100 columns, the text after `: ` 72
    LONG = "word " * 18  # 89 columns once stripped

    def test_a_heading_that_does_not_fit_is_built_from_the_label_words(self):
        title = "feature-parallel-delivery-scheduler: " + self.LONG.strip()
        built = pr_title.build(title, PACKET, {}, self.RULES)
        self.assertEqual(built, "feat: parallel delivery scheduler (plan-sf-020 pd3)")

    def test_nothing_is_cut_when_neither_fits(self):
        title = "feature-" + "-".join(["word"] * 20) + ": " + self.LONG.strip()
        with self.assertRaises(pr_title.TitleError) as caught:
            pr_title.build(title, PACKET, {}, self.RULES)
        self.assertIn("--title", str(caught.exception))
        self.assertIsNone(pr_title.fit(title, PACKET, self.RULES, "feat"))

    def test_the_subject_limit_counts_the_text_after_the_type(self):
        bracket = len(" (plan-sf-020 pd3)")
        fits, over = "a" * (72 - bracket), "a" * (73 - bracket)
        self.assertEqual(pr_title.fit(fits, PACKET, self.RULES, "feat"), fits + " (plan-sf-020 pd3)")
        self.assertIsNone(pr_title.fit(over, PACKET, self.RULES, "feat"))

    def test_no_policy_measures_the_whole_title_at_72_columns_with_the_longest_default_type(self):
        rules = pr_title.rules_of(None)
        self.assertEqual(pr_title.longest_type(rules), "refactor")
        words = "a" * (72 - len("refactor: ") - len(" (PLAN-SF-020 PD3)"))
        self.assertIsNotNone(pr_title.fit(words, PACKET, rules, "refactor"))
        self.assertIsNone(pr_title.fit(words + "a", PACKET, rules, "refactor"))
        self.assertIsNotNone(pr_title.fit(words + "a", PACKET, rules, "fix"))

    def test_the_fit_is_measured_after_lower_casing(self):
        # U+0130 lower-cases to two characters: this text is 72 columns before lower-casing and 73 after it.
        bracket = " (plan-sf-020 pd3)"
        words = "\u0130" + "a" * (72 - len(bracket) - 1)
        self.assertEqual(len(words + bracket), 72)
        self.assertEqual(len((words + bracket).lower()), 73)
        self.assertIsNone(pr_title.fit(words, PACKET, self.RULES, "feat"))
        # the same text under a policy that keeps the case is as long as it looks, and fits
        kept = inline({"subject-case": [0, "always", "lower-case"]})
        self.assertIsNotNone(pr_title.fit(words, PACKET, kept, "feat"))


class Plain(unittest.TestCase):
    def test_every_control_character_becomes_a_space_and_nothing_else_changes(self):
        self.assertEqual(pr_title.plain("a\tb\nc\rd\x1be\x7ff g"), "a b c d e f g")

    def test_plain_turns_a_lone_surrogate_into_a_space_so_the_text_can_be_printed(self):
        self.assertEqual(pr_title.plain("a\ud800b\udfffc"), "a b c")
        pr_title.plain("a\ud800b").encode("utf-8")

    def test_advice_is_none_when_the_title_fits_and_one_line_when_it_does_not(self):
        self.assertIsNone(pr_title.advice("", "First packet", PACKET))
        said = pr_title.advice("", "w" * 80, PACKET)
        self.assertTrue(said.startswith("the PR needs open-pr.sh --title TEXT: "))
        self.assertEqual(said.count("\n"), 0)


class Policy(unittest.TestCase):
    def test_no_policy_path_is_no_policy(self):
        self.assertEqual(pr_title.load_rules(""), pr_title.rules_of(None))

    def test_the_bad_policies_are_refused(self):
        for name in ("not-json-policy.json", "rules-not-object-policy.json", "upper-case-policy.json",
                     "missing-policy.json"):
            with self.subTest(name=name), self.assertRaises(pr_title.subject().PolicyError):
                policy(name)


class Scope(unittest.TestCase):
    RECORD = {"packet_id": PACKET, "title": "feature-parallel-delivery-scheduler: parallel delivery scheduler"}

    def test_the_scope_is_the_one_every_commit_shares(self):
        self.assertEqual(pr_title.scope_of(["feat(next): a", "fix(next): b", "Merge branch 'x'"]), "next")
        self.assertEqual(pr_title.scope_of(["feat(next): a", "fix(release): b"]), "")
        self.assertEqual(pr_title.scope_of(["feat(next): a", "fix: b"]), "next")  # a subject with no scope is skipped
        self.assertEqual(pr_title.scope_of(["feat: a"]), "")
        self.assertEqual(pr_title.scope_of([]), "")

    def test_a_given_scope_goes_in_the_title_and_an_empty_one_is_refused(self):
        title = pr_title.title_of(self.RECORD, FACTORY, "", "next")
        self.assertTrue(title.startswith("feat(next): parallel delivery scheduler"), title)
        self.assertTrue(pr_title.title_of(self.RECORD, FACTORY, "").startswith("feat: "))
        with self.assertRaises(pr_title.TitleError):
            pr_title.title_of(self.RECORD, FACTORY, "", "")

    def test_the_scope_counts_toward_the_header_limit(self):
        rules = pr_title.Rules(("feat",), True, 20, None, False)
        label, words = "feature-x", "ab"
        self.assertIsNotNone(pr_title.build(label + ": " + words, "P/1", {}, rules))
        with self.assertRaises(pr_title.TitleError):
            pr_title.build(label + ": " + words, "P/1", {}, rules, "a-long-scope")


class Command(unittest.TestCase):
    """pr_title.py RECORD as open-pr.sh calls it: the title on stdout and exit 0, or one line on stderr and exit 1."""

    def run_main(self, record, *options):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "packet.json")
            if record is not None:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(record if isinstance(record, str) else json.dumps(record))
            return subprocess.run([sys.executable, "-I", os.path.join(HERE, "pr_title.py"), *options, path],
                                  capture_output=True, text=True, check=False)

    def refused(self, record, words):
        run = self.run_main(record, "--kinds", FACTORY)
        self.assertEqual((run.returncode, run.stdout), (1, ""), run.stderr)
        self.assertIn(words, run.stderr)
        self.assertEqual(run.stderr.count("\n"), 1, run.stderr)

    def test_a_record_builds_its_title_from_the_plain_title_and_the_packet_id(self):
        run = self.run_main({"packet_id": PACKET, "title": "feature-a-change: a plain change"}, "--kinds", FACTORY)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, "feat: a plain change (PLAN-SF-020 PD3)\n", ""))

    def test_a_record_that_cannot_be_read_is_refused(self):
        self.refused(None, "absent, unreadable")
        self.refused("not json", "absent, unreadable")
        self.refused("[1]", "absent, unreadable")
        self.refused(" " * (64 * 1024 + 1), "absent, unreadable")

    def test_a_title_or_packet_id_that_is_missing_or_not_text_is_refused(self):
        for title, packet_id, words in ((None, PACKET, "title"), (7, PACKET, "title"), ("", PACKET, "title"),
                                        ("A title", None, "packet_id"), ("A title", ["x"], "packet_id")):
            with self.subTest(title=title, packet_id=packet_id):
                record = {key: value for key, value in (("title", title), ("packet_id", packet_id))
                          if value is not None}
                self.refused(record, words)

    def test_a_packet_id_with_a_control_character_is_refused(self):
        for character in ("\n", "\x1b", "\x7f"):
            with self.subTest(character=repr(character)):
                self.refused({"packet_id": "P" + character + "1", "title": "A title"}, "packet_id")

    def test_a_title_with_a_control_character_is_refused(self):
        for character in ("\n", "\x1b", "\x7f"):
            with self.subTest(character=repr(character)):
                self.refused({"packet_id": PACKET, "title": "feature-x: a" + character + "b"}, "title")

    def test_a_built_title_with_a_control_character_is_refused(self):
        """build() makes every control character a space, so only a changed builder can return one: the check stays."""
        built = pr_title.build
        try:
            pr_title.build = lambda *args: "feat: bad\x1b title"
            with self.assertRaises(pr_title.TitleError):
                pr_title.title_of({"packet_id": PACKET, "title": "A title"}, FACTORY, "")
        finally:
            pr_title.build = built

    def test_a_title_no_rule_lets_it_build_is_refused(self):
        self.refused({"packet_id": PACKET, "title": "feature-" + "w" * 80 + ": " + "v" * 80}, "fit")

    def test_a_call_with_no_record_or_an_unknown_option_is_a_usage_error(self):
        for argv in ([], ["--kinds"], ["--bogus", "x"], ["a", "b"]):
            with self.subTest(argv=argv):
                run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "pr_title.py"), *argv],
                                     capture_output=True, text=True, check=False)
                self.assertEqual((run.returncode, run.stdout), (2, ""))
                self.assertIn("usage", run.stderr)


if __name__ == "__main__":
    unittest.main()
