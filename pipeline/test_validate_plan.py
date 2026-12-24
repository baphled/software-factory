"""validate_plan.py on literal plans: the module's ids equal the gate's, and each rule refuses what it guards."""
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import validate_plan  # noqa: E402
from test_plans_install import standard_plan  # noqa: E402
from runner.admission.reconcile.gate import PlanLayout  # noqa: E402

ID = r"PLAN-XX-[0-9]{3}"
HEADING = r"[A-Z][A-Z0-9]*[0-9]+[a-z]?(?:\.[0-9]+)?"
SECTION = r"(?ms)^## 9\. .*(?=^## 10\. )"
POLICY = {"plan": {"id": r"(?m)^id: (" + ID + r")$", "section": SECTION,
                   "heading": r"(?m)^### (" + HEADING + r") \u2014 "}}
BLOCK = '```json\n{"allowed_paths": ["a"], "protected_paths": [], "deliverables_new": [], "watched": [],' \
        ' "depends_on": %s}\n```\n'


def plan(first=BLOCK % "[]", second=BLOCK % '["X1"]', tail=None):
    """A plan of two packets, X1 then WM2b.1, with the given blocks, written to the standard."""
    return standard_plan("PLAN-XX-001", "r1", [("X1", "One", "none", first), ("WM2b.1", "Two", "X1", second)], tail)


FRONT = plan().split("## 9. ")[0]  # the front matter, title, summary and sections 1 to 8


def edit(text, old, new, count=1):
    """TEXT with OLD replaced by NEW; a target that is not there fails the spec, so no edit goes stale."""
    assert old in text, old
    return text.replace(old, new, count)


def field(text, label):
    """The first line of field LABEL, newline included."""
    return re.search(r"^- \*\*%s:\*\* .*\n" % label, text, re.M)[0]


class ValidatePlanTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: [setattr(validate_plan, n, None) for n in ("PLAN", "PACKET", "SECTION")])
        validate_plan.PLAN, validate_plan.PACKET, validate_plan.SECTION = ID, HEADING, SECTION

    def listed(self, text):
        """AS_WRITTEN holds the digest of TEXT's UTF-8 bytes, put back at the end of the spec."""
        self.addCleanup(setattr, validate_plan, "AS_WRITTEN", validate_plan.AS_WRITTEN)
        validate_plan.AS_WRITTEN = (hashlib.sha256(text.encode("utf-8")).hexdigest(),)

    def refused(self, text, fragment):
        with self.assertRaisesRegex(ValueError, fragment):
            validate_plan.check(text)

    def test_ids_equal_the_gates(self):
        text = plan()
        gate = PlanLayout.from_policy(POLICY).ids(text.encode("utf-8"))
        ours = ("PLAN-XX-001",) + tuple("PLAN-XX-001/" + name for name, _, _ in validate_plan.packets(text))
        self.assertEqual(gate, ours)

    def test_a_valid_plan_passes(self):
        self.assertIsNone(validate_plan.check(plan()))

    def test_a_heading_in_a_fence_is_refused(self):
        self.refused(plan(first="```\n### X9 \u2014 Hidden\n```\n" + BLOCK % "[]"), "inside a code fence")

    def test_a_plan_without_the_section_end_is_refused(self):
        self.refused(plan(tail=""), "found 0 times")

    def test_an_unknown_key_is_refused(self):
        self.refused(plan(first=BLOCK.replace('"watched": [],', '"watched": [], "extra": [],') % "[]"), "block keys")

    def test_a_later_dependency_is_refused(self):
        self.refused(plan(first=BLOCK % '["WM2b.1"]'), "not an earlier packet")

    def test_a_second_packet_section_is_refused(self):
        validate_plan.SECTION = r"(?ms)^## 9\. .*?(?=^## 10\. )"  # a non-greedy layout can match twice
        self.refused(plan(tail="## 10. Questions\n\n## 9. Again\n\n## 10. End\n"), "found 2 times")

    def test_a_heading_outside_the_section_is_refused(self):
        self.refused(plan(tail="## 10. Questions\n\n### X7 \u2014 Stray\n"), "outside the packet section")

    def test_a_list_over_the_limit_is_refused(self):
        self.refused(plan(first=BLOCK.replace('"watched": []', '"watched": %s' % str(["w"] * 33).replace("'", '"')) % "[]"),
                     "at most 32 strings")

    def test_a_packet_with_two_blocks_is_refused(self):
        self.refused(plan(first=BLOCK % "[]" + "\n" + BLOCK % "[]"), "2 json blocks")

    def test_the_constants_left_none_exit_1(self):
        validate_plan.PLAN = validate_plan.PACKET = validate_plan.SECTION = None
        with tempfile.NamedTemporaryFile("w", suffix=".md") as handle:
            handle.write(plan())
            handle.flush()
            run = subprocess.run([sys.executable, "-I", "-B", validate_plan.__file__, handle.name],
                                 capture_output=True, text=True, check=False)
        self.assertEqual((run.returncode, run.stderr.count("\n"), "not installed" in run.stderr), (1, 1, True))

    def command(self, text, values=None):
        """Run an installed copy of the validator as a command on TEXT; (exit status, stderr)."""
        with open(validate_plan.__file__, encoding="utf-8") as handle:
            source = handle.read()
        values = values or {"PLAN": ID, "PACKET": HEADING, "SECTION": SECTION}
        source = re.sub(r"^(PLAN|PACKET|SECTION) = None$", lambda m: "%s = %r" % (m[1], values[m[1]]), source,
                        flags=re.M)
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("validate.py", source), ("plan.md", text)):
                with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="") as handle:
                    handle.write(body)
            run = subprocess.run([sys.executable, "-I", "-B", os.path.join(tmp, "validate.py"),
                                  os.path.join(tmp, "plan.md")], capture_output=True, text=True, check=False)
        return run.returncode, run.stderr

    def test_the_command_exits_0_on_a_valid_plan(self):
        self.assertEqual(self.command(plan()), (0, ""))

    @staticmethod
    def first_group(pattern):
        """The inner text of the first capture group of PATTERN: from the first "(" that is not escaped and not
        "(?", to its balanced ")" (escapes skipped); the installer's rule."""
        depth, start, i = 0, None, 0
        while i < len(pattern):
            char = pattern[i]
            if char == "\\":
                i += 1
            elif char == "(":
                if start is None and pattern[i + 1:i + 2] != "?":
                    start = i + 1
                depth += start is not None
            elif char == ")" and start is not None:
                depth -= 1
                if depth == 0:
                    return pattern[start:i]
            i += 1
        raise AssertionError("no capture group")

    def test_constants_derived_from_the_policy_file_exit_0(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "admission-policy.json"), encoding="utf-8") as handle:
            table = json.load(handle)["plan"]
        values = {"PLAN": self.first_group(table["id"]), "PACKET": self.first_group(table["heading"]),
                  "SECTION": table["section"]}
        sample = re.sub(r"\[0-9\]\{3\}", "001", values["PLAN"])
        self.assertEqual(self.command(plan().replace("PLAN-XX-001", sample), values), (0, ""))

    def test_an_empty_title_heading_after_the_last_packet_is_refused(self):
        text = plan(tail="### X0 \u2014 \n## 10. Questions\n")
        self.assertEqual(self.command(text)[0], 1)
        number = text.split("\n").index("### X0 \u2014 ") + 1
        self.refused(text, "line %d: packet X0 has an empty or space-led title" % number)

    def test_a_space_led_title_is_refused(self):
        self.refused(plan(tail="### X0 \u2014  Two\n## 10. Questions\n"), "empty or space-led title")

    def test_a_crlf_copy_is_refused(self):
        text = plan().replace("\n", "\r\n")
        self.assertEqual(self.command(text)[0], 1)
        self.refused(text, "line 1: carriage return")

    def test_form_feeds_do_not_shift_the_section(self):
        title = "# PLAN-XX-001 \u2014 A fixture plan"
        text = edit(edit(plan(), title, title + "\x0c" * 6), "## 9. Delivery packets",
                    "### X0 \u2014 Early\n\n## 9. Delivery packets")
        self.refused(text, "packet X0 is outside the packet section")

    def test_a_deeply_nested_block_is_one_refusal(self):
        deep = "[" * 1000000 + "]" * 1000000  # the C scanner gives up near this depth
        self.refused(plan(first="```json\n" + deep + "\n```\n"), "nested too deeply")

    def test_an_unclosed_fence_names_the_file_line(self):
        # the fence closes only past the section end, so only the packet's slice leaves it open
        text = FRONT + "## 9. Delivery packets\n\n### X1 \u2014 One\n\n```json\n{}\n## 10. Questions\n```\n"
        self.refused(text, "line %d: code fence never closed" % (FRONT.count("\n") + 5))

    def test_a_repeated_key_is_refused_whichever_line_comes_first(self):
        self.refused(edit(plan(), "revision:", "id: other\nrevision:"), "key id is repeated")
        self.refused(edit(plan(), "id: PLAN-XX-001\n", "id: other\nid: PLAN-XX-001\n"), "front-matter id")  # kept first

    def test_front_matter_refusals(self):
        for text, fragment in ((plan().replace("---\n", "", 1), "no front matter"),
                               (plan().replace("id: PLAN-XX-001", "id: nope"), "front-matter id"),
                               (plan().replace("revision: r1", "revision: 1"), "front-matter revision"),
                               (plan().replace("status: draft", "status: "), "front-matter status")):
            with self.subTest(fragment=fragment):
                self.refused(text, fragment)

    def test_a_form_feed_is_not_a_line_end_in_the_front_matter(self):
        self.refused(edit(plan(), "adrs: none\n---", "adrs: none\x0c---"), "no front matter")

    def test_a_duplicate_id_is_refused(self):
        self.refused(plan().replace("### WM2b.1", "### X1"), "packet id X1 is used twice")

    def test_a_section_without_a_heading_is_refused(self):
        self.refused(FRONT + "## 9. Packets\n\ntext\n## 10. Questions\n", "holds no packet heading")

    def test_a_bad_json_block_is_refused(self):
        self.refused(plan(first="```json\n{oops\n```\n"), "packet X1 json block")

    def test_a_non_object_block_is_refused(self):
        self.refused(plan(first="```json\n[]\n```\n"), "block keys")

    def test_a_non_string_item_is_refused(self):
        self.refused(plan(first=BLOCK.replace('"watched": []', '"watched": [1]') % "[]"), "at most 32 strings")

    def refusals(self, cases):
        """Each (text, fragment) is refused naming its fault; the whole table must refuse, one case at a time."""
        for text, fragment in cases:
            with self.subTest(fragment=fragment):
                self.refused(text, fragment)

    def test_the_lists_are_the_standards(self):
        self.assertEqual(validate_plan.META,
                         "schema id revision status created author scope base supersedes adrs".split())
        self.assertEqual(validate_plan.SECTIONS, [
            "Objective", "Scope and exclusions", "Discovery and evidence", "Requirements", "Decisions and assumptions",
            "Architecture and contracts", "Quality and acceptance targets", "Dependencies and sequencing",
            "Delivery packets", "Verification and quality gates", "Risks and recovery", "Admission and closeout"])
        self.assertEqual(validate_plan.FIELDS, [
            "Kind", "Readiness", "Outcome", "Owner", "Requirements", "Dependencies", "Inputs", "Allowed paths", "Steps",
            "Contract and failure behaviour", "Test oracle", "Required checks", "Evidence", "Budget",
            "Stop and rollback"])
        self.assertEqual(validate_plan.ONE_LINE, ("Kind", "Readiness", "Requirements", "Dependencies", "Budget"))
        self.assertEqual(validate_plan.SCHEMA, "software-factory-plan-v2")

    def test_b_front_matter(self):
        text = plan()
        self.refusals([
            (edit(text, "scope: a fixture\n", ""), "key scope is missing"),
            (edit(text, "adrs: none\n", "adrs: none\nextra: x\n"), "unknown key extra"),
            (edit(text, "created: 2026-01-02\nauthor: a session\n", "author: a session\ncreated: 2026-01-02\n"),
             "keys are out of order"),
            (edit(text, "scope: a fixture\n", "scope: a fixture\nscope: again\n"), "key scope is repeated"),
            (edit(text, "scope: a fixture", "scope a fixture"), "not 'key: value'"),
            (edit(text, "software-factory-plan-v2", "some-other-plan-v1"), "schema"),
            (edit(text, "revision: r1", "revision: r0"), "revision r0"),
            (edit(text, "revision: r1", "revision: r01"), "revision r01"),
            (edit(text, "status: draft", "status: approved"), "status"),
            (edit(text, "created: 2026-01-02", "created: 2026-13-45"), "created"),
            (edit(text, "created: 2026-01-02", "created: 2026-1-2"), "created"),
            (edit(text, "base: abc1234", "base: TBD"), "base is a placeholder"),
            (edit(text, "adrs: none", "adrs: ADR-1"), "adrs"),
        ])
        for good in ("revision: r12", "status: review-candidate", "adrs: ADR-0001, ADR-0002"):
            old = re.search(r"^%s: .*\n" % good.split(":")[0], text, re.M)[0]
            self.assertIsNone(validate_plan.check(edit(text, old, good + "\n")))

    def test_c_title_and_d_summary(self):
        text = plan()
        title = "# PLAN-XX-001 \u2014 A fixture plan\n"
        self.refusals([
            (edit(text, title, ""), "0 titles"),
            (edit(text, title, title + "\n# Another\n"), "2 titles"),
            (edit(text, title, "# PLAN-XX-009 \u2014 A fixture plan\n"), "title is not"),
            (edit(text, "A summary of one line.\n", ""), "summary holds 0 lines"),
            (edit(text, "A summary of one line.\n", "".join("Line %d.\n" % n for n in range(41))), "summary holds 41"),
        ])
        for count in (1, 40):
            body = "".join("Line %d.\n\n" % n for n in range(count))
            self.assertIsNone(validate_plan.check(edit(text, "A summary of one line.\n", body)))

    def test_front_matter_values_are_one_line_yaml(self):
        text = plan()
        bad = lambda value: edit(text, "scope: a fixture", "scope: " + value)  # noqa: E731
        refused = ["a: b", "ends:", "has a #hash", '"never closed', "'never closed", '"closed" after', "'a' b",
                   "- x", "? x", ": x"] + list(",[]{}#&*!|>%@`")
        for value in refused:
            with self.subTest(value=value):
                self.refused(bad(value), "front-matter scope is not valid one-line YAML")
        for value in ['"a: b"', "'a: b'", '"say \\"hi\\""', "'it''s'", "-x", "?x", ":x", "a#b", "a:b"]:
            with self.subTest(value=value):
                self.assertIsNone(validate_plan.check(bad(value)))
        for char in "'\"":  # a quote opens a quoted value: judged by its closing, not as reserved
            self.assertIsNone(validate_plan.check(bad(char + "x" + char)))

    def test_a_listed_plan_with_a_bad_value_passes(self):
        text = edit(plan(), "scope: a fixture", "scope: a: b")
        self.refused(text, "scope")
        self.listed(text)
        self.assertIsNone(validate_plan.check(text))

    def test_the_kept_checks_run_before_the_value_rule(self):
        text = edit(edit(plan(), "scope: a fixture", "scope: a: b"), '"depends_on": ["X1"]', '"depends_on": ["X9"]')
        self.refused(text, "not an earlier packet")

    def test_l2_a_listed_plan_passes_check_called_directly(self):
        old = edit(plan(), "## 3. Discovery and evidence", "## 3. Findings")
        self.assertEqual(validate_plan.AS_WRITTEN, ())
        self.refused(old, "'## 3. Findings'")
        self.listed(old)
        self.assertIsNone(validate_plan.check(old))
        self.assertEqual([name for name, _, _ in validate_plan.packets(old)], ["X1", "WM2b.1"])
        self.refused(old + " ", "'## 3. Findings'")  # one byte more: judged by the standard again
        broken = edit(old, '"depends_on": ["X1"]', '"depends_on": ["X9"]')
        self.listed(broken)
        self.refused(broken, "not an earlier packet")  # the kept checks still run on a listed plan

    def test_e_sections(self):
        text = plan()
        swapped = edit(edit(edit(text, "## 2. Scope and exclusions", "## 2. @"), "## 3. Discovery and evidence",
                            "## 3. Scope and exclusions"), "## 2. @", "## 2. Discovery and evidence")
        self.refusals([
            (edit(text, "## 3. Discovery and evidence", "## 3. Findings"), "'## 3. Findings'.*'## 3. Discovery"),
            (edit(text, "## 5. Decisions and assumptions\n", ""), "'## 6. Architecture.*'## 5. Decisions"),
            (edit(text, "## 12. Admission and closeout\n", ""), "section 12 is missing"),
            (swapped, "'## 2. Discovery and evidence'.*'## 2. Scope"),
            (text + "## 13. Extra\n\nText.\n", "beyond the twelve"),
            (edit(text, "## 2. Scope and exclusions\n\nText.\n\n", "## 2. Scope and exclusions\n\n"),
             "section 2 is empty"),
            (edit(text, "## 9. Delivery packets", "```\n## 9. Fake\n```\n\n## 9. Delivery packets"), "not section 9"),
            (edit(text, "quality gates\n", "quality gates\n\n```\n## 10. X\n```\n"), "not section 9"),
        ])
        self.assertIsNone(validate_plan.check(edit(text, "## 2. Scope", "```\n## 3. Example\n```\n\n## 2. Scope")))

    def test_f_requirements(self):
        text, row = plan(), "| REQ-XX-01 | A behaviour | all |\n"
        self.refusals([
            (edit(text, row, "No rows.\n"), "no requirement row"),
            (edit(text, row, row + row), "requirement REQ-XX-01 is repeated"),
            (edit(text, row, row + "| REQ-XX-02 | Another | none |\n"), "REQ-XX-02 is named by no packet"),
            (edit(text, "- **Requirements:** REQ-XX-01", "- **Requirements:** REQ-XX-01, REQ-XX-09"), "REQ-XX-09"),
        ])

    def test_g_fields(self):
        text, owner, outcome = plan(), field(plan(), "Owner"), field(plan(), "Outcome")
        self.refusals([
            (edit(text, owner, ""), "field Owner is missing"),
            (edit(text, owner, owner + owner), "field Owner is repeated"),
            (edit(text, outcome + owner, owner + outcome), "out of order"),
            (edit(text, owner, owner.replace("Owner", "Boss")), "unknown field Boss"),
            (edit(text, field(text, "Steps"), "- **Steps:** TBD\n"), "Steps is a placeholder"),
            (edit(text, field(text, "Steps"), "- **Steps:**\n"), "Steps has no text"),
        ])
        self.assertIsNone(validate_plan.check(text))  # Dependencies: none
        for label in ("Kind", "Readiness", "Requirements", "Budget"):
            for extra in ("  more", "\n  more", "TBD", "A second sentence.", "- KA2"):
                with self.subTest(label=label, extra=extra):
                    line = field(text, label)
                    self.refused(edit(text, line, line + extra + "\n"), "packet X1: %s" % label)
        self.assertIsNone(validate_plan.check(edit(text, outcome, outcome + "  more\n")))

    def test_h_kind_readiness_budget(self):
        text, budget = plan(), field(plan(), "Budget")
        self.refusals([(edit(text, "Kind:** implementation", "Kind:** feature"), "Kind feature"),
                       (edit(text, "candidate: the fixture", "ready"), "Readiness"),
                       (edit(text, "1\u20132 agent-hours", "9\u20131 agent-hours"), "Budget range"),
                       (edit(text, "1\u20132 agent-hours", "0\u20132 agent-hours"), "Budget range"),
                       (edit(text, "1\u20132 agent-hours", "1-2 agent-hours"), "Budget is not"),
                       (edit(text, "; about 10 added lines", ";"), "Budget is not")])
        self.assertIsNone(validate_plan.check(edit(text, "candidate: the fixture", "blocked: the owner")))

    def test_i_dependencies(self):
        text, dependencies = plan(), field(plan(), "Dependencies")
        second = "- **Dependencies:** X1\n"
        self.refusals([
            (edit(text, dependencies, "- **Dependencies:** WM2b.1\n"), "WM2b.1, which is not an earlier"),
            (edit(text, dependencies, "- **Dependencies:** ZZ9\n"), "unknown dependency ZZ9"),
            (edit(text, dependencies, "- **Dependencies:** X1\n"), "X1, which is not an earlier"),
            (edit(text, second, "- **Dependencies:** none\n"), "depends_on names X1"),
        ] + [(edit(text, second, second + extra + "\n"), "packet WM2b.1: Dependencies")
             for extra in ("  X1", "X1, X2", "- X1", "  ZZ9", "  plain words", "\n  X1")])
        self.assertIsNone(validate_plan.check(edit(text, second, "- **Dependencies:** X1, PLAN-XX-002/X1\n")))

    def beside(self, label, items, depends_on="[]"):
        """The plan with the second packet's field LABEL set to ITEMS and its depends_on to DEPENDS_ON."""
        head, tail = plan(second=BLOCK % depends_on).split("### WM2b.1")
        return head + "### WM2b.1" + edit(tail, field(tail, label), "- **%s:** %s\n" % (label, items))

    def test_m_a_plain_name_beside_an_id_is_accepted(self):
        """Without the fix each of these is refused as an unknown id: the name and its bracket are judged whole."""
        for label, items, depends_on in (
                ("Dependencies", "the scheduler (X1)", '["X1"]'),
                ("Dependencies", "the scheduler (X1)", "[]"),  # a field id missing from depends_on passes, as bare does
                ("Dependencies", "X1", "[]"),
                ("Dependencies", "the other plan (PLAN-XX-002/X1)", "[]"),
                ("Dependencies", "X1, the other plan (PLAN-XX-002/X1)", '["X1"]'),
                ("Requirements", "the reader (REQ-XX-01)", "[]"),
                ("Requirements", "REQ-XX-01", "[]")):
            with self.subTest(label=label, items=items, depends_on=depends_on):
                self.assertIsNone(validate_plan.check(self.beside(label, items, depends_on)))

    def test_n_a_bracket_is_judged_by_its_id(self):
        """The id in the bracket is refused by the rule that refuses a bare id, and is named."""
        self.refusals([
            (self.beside("Dependencies", "the scheduler (X9)"), "unknown dependency X9"),
            (self.beside("Dependencies", "the scheduler (WM2b.1)"), "WM2b.1, which is not an earlier"),
            (self.beside("Dependencies", "the scheduler (none)"), "unknown dependency none"),
            (self.beside("Dependencies", "the other plan (PLAN-XX-002/X1)", '["X1"]'), "depends_on names X1"),
            (self.beside("Dependencies", "the scheduler (none)", '["X1"]'), "unknown dependency none"),
            (self.beside("Requirements", "the reader (REQ-XX-09)"), "Requirements names REQ-XX-09"),
        ])

    def test_o_an_item_without_a_trailing_bracket_is_judged_whole(self):
        """Today's refusals stay: the id must be in the trailing bracket, after a name with no comma or bracket; an item
        that is not that shape is one unknown id, and an id before a bracket is a name."""
        self.refusals([
            (self.beside("Dependencies", "X1 (the scheduler)"), "unknown dependency the scheduler$"),
            (self.beside("Dependencies", "a, b (X1)"), "unknown dependency a$"),
            (self.beside("Dependencies", "the reader, writer (X1)"), "unknown dependency the reader$"),
            (self.beside("Dependencies", "(X1)"), "unknown dependency \\(X1\\)"),
            (self.beside("Dependencies", "x (a (X1))"), "unknown dependency x \\(a \\(X1\\)\\)"),
            (self.beside("Dependencies", "x (a) (X1)"), "unknown dependency x \\(a\\) \\(X1\\)"),
            (self.beside("Dependencies", "the scheduler ()"), "unknown dependency the scheduler \\(\\)"),
            (self.beside("Dependencies", "the scheduler (X1) tail"), "unknown dependency the scheduler"),
            (self.beside("Requirements", "(REQ-XX-01)"), "Requirements names \\(REQ-XX-01\\)"),
            (self.beside("Requirements", "REQ-XX-01 (the reader)"), "Requirements names the reader,"),
            (self.beside("Requirements", "x (a (REQ-XX-01))"), "Requirements names x"),
        ])

    def test_p_a_blank_name_is_refused(self):
        self.refused(self.beside("Dependencies", "  (X1)"), "unknown dependency")

    def test_j_packet_text_and_block(self):
        text, opening = plan(), "What the packet changes.\n\n"
        stray = edit(text, "## 10. Verification", "### Stray heading\n\n## 10. Verification")
        moved = edit(plan(first=""), "- **Evidence:** Text.\n", BLOCK % "[]" + "- **Evidence:** Text.\n")
        self.refusals([(edit(text, opening, ""), "packet X1 opens with a field"),
                       (edit(text, opening, "```\nx\n```\n\n"), "packet X1 opens with a field"),
                       (moved, "block comes before the last field"),
                       (stray, "not a packet's")])

    def test_k_an_implementation_names_a_path(self):
        text = edit(plan(), "Allowed paths:** `a.py`", "Allowed paths:** the paths")
        self.refused(text, "packet X1: Allowed paths")
        self.assertIsNone(validate_plan.check(edit(text, "Kind:** implementation", "Kind:** research")))

    def test_no_project_name_in_the_source(self):
        with open(validate_plan.__file__, encoding="utf-8") as handle:
            self.assertNotIn("PLAN-" + "SF", handle.read())


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = validate_plan.TWO_LINES_FROM  # read from the module, so these cases hold for any date the author sets
EARLIER = (datetime.date.fromisoformat(DAY) - datetime.timedelta(days=1)).isoformat()
LATER = (datetime.date.fromisoformat(DAY) + datetime.timedelta(days=1)).isoformat()
ORACLE, CONTRACT = "- **Test oracle:** Text.\n", "- **Contract and failure behaviour:** Text.\n"
LINES = {ORACLE: "- **Test oracle:** Text. Edge cases: a plan that is a folder.\n",
         CONTRACT: "- **Contract and failure behaviour:** Text. Doc impact: one page.\n"}


def dated(text, created):
    """TEXT with its `created` moved to CREATED."""
    return edit(text, "created: 2026-01-02", "created: " + created)


def with_lines(text, count=2):
    """TEXT with the two lines in its packets' Test oracle and Contract and failure behaviour: COUNT packets."""
    for old, new in LINES.items():
        text = edit(text, old, new, count)
    return text


class TwoLinesTest(unittest.TestCase):
    """The two-line rule: a packet of Kind implementation in a plan created on or after TWO_LINES_FROM holds
    `Edge cases:` in its Test oracle and `Doc impact:` in its Contract and failure behaviour. `--cut-applies PLAN` is
    the plan-review turn's question whether a plan is that new; it reads the front matter's `created` alone."""

    def setUp(self):
        self.addCleanup(lambda: [setattr(validate_plan, n, None) for n in ("PLAN", "PACKET", "SECTION")])
        validate_plan.PLAN, validate_plan.PACKET, validate_plan.SECTION = ID, HEADING, SECTION

    def refused(self, text, fragment):
        with self.assertRaisesRegex(ValueError, fragment):
            validate_plan.check(text)

    def cut(self, plan, cwd=None):
        """`validate_plan.py --cut-applies PLAN` on this repository's validator: (exit status, stdout, stderr)."""
        run = subprocess.run([sys.executable, "-I", "-B", validate_plan.__file__, "--cut-applies", plan], cwd=cwd,
                             capture_output=True, text=True, check=False)
        return run.returncode, run.stdout, run.stderr

    def test_a_plan_created_before_the_cut_is_judged_as_today(self):
        for created in ("2026-01-02", EARLIER):
            with self.subTest(created=created):
                self.assertIsNone(validate_plan.check(dated(plan(), created)))
        self.refused(dated(plan(), DAY), "packet X1: Test oracle has no `Edge cases:`")  # the same plan from the cut on

    def test_a_new_plan_s_implementation_packets_need_the_two_lines(self):
        self.assertLess(EARLIER, DAY)
        for created in (DAY, LATER):
            with self.subTest(created=created):
                text = dated(plan(), created)
                self.refused(text, "packet X1: Test oracle has no `Edge cases:`")
                self.refused(edit(text, ORACLE, LINES[ORACLE]),
                             "packet X1: Contract and failure behaviour has no `Doc impact:`")
                self.refused(edit(edit(text, ORACLE, LINES[ORACLE], 1), CONTRACT, LINES[CONTRACT], 1),
                             "packet WM2b.1: Test oracle has no `Edge cases:`")  # the second packet, by name
                self.assertIsNone(validate_plan.check(with_lines(text)))

    def test_the_lines_may_run_on_to_the_next_line_of_the_field(self):
        text = edit(edit(dated(plan(), DAY), ORACLE, ORACLE + "  Edge cases: none yet.\n", 2), CONTRACT,
                    CONTRACT + "  Doc impact: none.\n", 2)
        self.assertIsNone(validate_plan.check(text))
        self.refused(dated(plan(), DAY), "packet X1: Test oracle has no `Edge cases:`")  # without them it is refused

    def test_the_lines_count_only_in_their_own_field_and_outside_a_code_span(self):
        text = dated(plan(), DAY)
        swapped = edit(edit(text, ORACLE, "- **Test oracle:** Text. Doc impact: the page.\n"),
                       CONTRACT, "- **Contract and failure behaviour:** Text. Edge cases: a folder.\n")
        self.refused(swapped, "packet X1: Test oracle has no `Edge cases:`")
        both = edit(text, ORACLE, LINES[ORACLE], 1)  # the first packet states its edge cases alone
        for start, old, line, fragment in (
                (text, ORACLE, "- **Test oracle:** Text, then `Edge cases:` as words.\n",
                 "packet X1: Test oracle has no `Edge cases:`"),
                (both, CONTRACT, "- **Contract and failure behaviour:** Text and `Doc impact:`.\n",
                 "packet X1: Contract and failure behaviour has no `Doc impact:`")):
            with self.subTest(fragment=fragment):
                self.refused(edit(start, old, line, 1), fragment)

    def test_a_packet_of_another_kind_needs_neither_line(self):
        research = edit(dated(plan(), DAY), "Kind:** implementation", "Kind:** research", 2)
        self.assertIsNone(validate_plan.check(research))
        mixed = edit(dated(plan(), DAY), "Kind:** implementation", "Kind:** research")  # the first packet only
        self.refused(mixed, "packet WM2b.1: Test oracle has no `Edge cases:`")
        head, tail = mixed.split("### WM2b.1")
        self.assertIsNone(validate_plan.check(head + "### WM2b.1" + with_lines(tail)))  # the second packet, alone

    def test_cut_applies_answers_no_before_the_cut_and_yes_from_it_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.md")
            for created, answer in ((EARLIER, "no"), (DAY, "yes"), (LATER, "yes")):
                with self.subTest(created=created):
                    with open(path, "w", encoding="utf-8", newline="") as handle:
                        handle.write(dated(plan(), created))
                    self.assertEqual(self.cut(path), (0, answer + "\n", ""))

    def test_cut_applies_on_a_created_that_cannot_be_read_exits_2_and_does_not_print_no(self):
        """So the turn lints the plan: an unreadable date never excuses the lint."""
        no_date = plan().replace("created: 2026-01-02", "created: soon")
        for label, text in (("not a date", no_date), ("no created", edit(plan(), "created: 2026-01-02\n", "")),
                            ("no front matter", plan().replace("---\n", "", 1))):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "plan.md")
                with open(path, "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
                code, out, err = self.cut(path)
                self.assertEqual((code, out, err.count("\n"), err.startswith("validate_plan: ")),
                                 (2, "", 1, True), err)
        with tempfile.TemporaryDirectory() as tmp:
            for path in (tmp, os.path.join(tmp, "none.md")):
                with self.subTest(path=path):
                    code, out, err = self.cut(path)
                    self.assertEqual((code, out, err.count("\n"), err.startswith("validate_plan: ")),
                                     (2, "", 1, True), err)

    def test_cut_applies_reads_a_path_that_starts_with_a_dash(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "-x.md"), "w", encoding="utf-8", newline="") as handle:
                handle.write(dated(plan(), DAY))
            self.assertEqual(self.cut("-x.md", cwd=tmp), (0, "yes\n", ""))

    def test_a_copy_whose_cut_date_is_no_date_does_not_load(self):
        with open(validate_plan.__file__, encoding="utf-8") as handle:
            source = handle.read()
        broken = re.sub(r'^(TWO_LINES_FROM = [^"\n]*)"[^"\n]*"(.*)$', r'\g<1>"2026-13-01"\g<2>', source, count=1,
                        flags=re.M)
        self.assertNotEqual(broken, source)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "validate.py")
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(broken)
            run = subprocess.run([sys.executable, "-I", "-B", path, "plan.md"], capture_output=True, text=True,
                                 check=False)
        self.assertEqual((run.returncode, run.stdout, "ValueError" in run.stderr), (1, "", True), run.stderr)

    def test_the_stage_page_gives_the_cut_date(self):
        with open(os.path.join(ROOT, "stages", "00-plan-approval.md"), encoding="utf-8") as handle:
            dates = re.findall(r"created\s+(?:on or after|before)\s+(\d{4}-\d{2}-\d{2})", handle.read())
        self.assertEqual(set(dates), {DAY})
        self.assertGreaterEqual(len(dates), 2)  # the two-line rule and the lint each name the date


if __name__ == "__main__":
    unittest.main()
