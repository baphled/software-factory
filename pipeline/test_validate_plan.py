"""validate_plan.py on literal plans: the module's ids equal the gate's, and each rule refuses what it guards."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import validate_plan  # noqa: E402
from runner.admission.reconcile.gate import PlanLayout  # noqa: E402

ID = r"PLAN-XX-[0-9]{3}"
HEADING = r"[A-Z][A-Z0-9]*[0-9]+[a-z]?(?:\.[0-9]+)?"
SECTION = r"(?ms)^## 9\. .*(?=^## 10\. )"
POLICY = {"plan": {"id": r"(?m)^id: (" + ID + r")$", "section": SECTION,
                   "heading": r"(?m)^### (" + HEADING + r") \u2014 "}}
BLOCK = '```json\n{"allowed_paths": ["a"], "protected_paths": [], "deliverables_new": [], "watched": [],' \
        ' "depends_on": %s}\n```\n'
FRONT = "---\nid: PLAN-XX-001\nrevision: r1\nstatus: draft\n---\n\n# Plan\n\n"


def plan(first=BLOCK % "[]", second=BLOCK % '["X1"]', tail="## 10. Questions\n"):
    """A plan of two packets, X1 then WM2b.1, with the given blocks."""
    one, two = "### X1 \u2014 One\n\n", "### WM2b.1 \u2014 Two\n\n"
    return FRONT + "## 9. Packets\n\n" + one + first + "\n" + two + second + "\n" + tail


class ValidatePlanTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: [setattr(validate_plan, n, None) for n in ("PLAN", "PACKET", "SECTION")])
        validate_plan.PLAN, validate_plan.PACKET, validate_plan.SECTION = ID, HEADING, SECTION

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
        self.refused(text, "line 23: packet X0 has an empty or space-led title")

    def test_a_space_led_title_is_refused(self):
        self.refused(plan(tail="### X0 \u2014  Two\n## 10. Questions\n"), "empty or space-led title")

    def test_a_crlf_copy_is_refused(self):
        text = plan().replace("\n", "\r\n")
        self.assertEqual(self.command(text)[0], 1)
        self.refused(text, "line 1: carriage return")

    def test_form_feeds_do_not_shift_the_section(self):
        text = plan().replace("# Plan\n", "# Plan" + "\x0c" * 6 + "\n").replace(
            "## 9. Packets", "### X0 \u2014 Early\n\n## 9. Packets")
        self.refused(text, "packet X0 is outside the packet section")

    def test_a_deeply_nested_block_is_one_refusal(self):
        deep = "[" * 1000000 + "]" * 1000000  # the C scanner gives up near this depth
        self.refused(plan(first="```json\n" + deep + "\n```\n"), "nested too deeply")

    def test_an_unclosed_fence_names_the_file_line(self):
        # the fence closes only past the section end, so only the packet's slice leaves it open
        text = FRONT + "## 9. Packets\n\n### X1 \u2014 One\n\n```json\n{}\n## 10. Questions\n```\n"
        self.refused(text, "line 13: code fence never closed")

    def test_the_first_id_line_wins(self):
        text = plan().replace("revision:", "id: other\nrevision:")
        self.assertIsNone(validate_plan.check(text))
        self.refused(plan().replace("id: PLAN-XX-001\n", "id: other\nid: PLAN-XX-001\n"), "front-matter id")

    def test_front_matter_refusals(self):
        for text, fragment in ((plan().replace("---\n", "", 1), "no front matter"),
                               (plan().replace("id: PLAN-XX-001", "id: nope"), "front-matter id"),
                               (plan().replace("revision: r1", "revision: 1"), "front-matter revision"),
                               (plan().replace("status: draft", "status: "), "front-matter status")):
            with self.subTest(fragment=fragment):
                self.refused(text, fragment)

    def test_a_form_feed_is_not_a_line_end_in_the_front_matter(self):
        self.refused(plan().replace("status: draft\n---", "status: draft\x0c---"), "no front matter")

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

    def test_no_project_name_in_the_source(self):
        with open(validate_plan.__file__, encoding="utf-8") as handle:
            self.assertNotIn("PLAN-" + "SF", handle.read())


if __name__ == "__main__":
    unittest.main()
