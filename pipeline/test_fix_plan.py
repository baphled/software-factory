"""pipeline/fix_plan.py FIELDS [WORKTREE] on a scratch project (the `Project` helper of test_plans_install.py): a whole
set of bug fields prints a plan that plan_lint.main passes from the evidence tree beside its job folder, with the
block, the phrases, the route and the oracle the fields give it. Every fault is one stderr line per fault with
nothing on stdout: exit 1 for the fields, exit 2 for a fields file, profile, policy, template or `git` that cannot be
read. No run writes a file or runs the fields' command. The script is imported when a case runs it, so its absence is
the spec's red."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import evidence_tree  # noqa: E402
import plan_lint  # noqa: E402
import validate_plan  # noqa: E402
from test_plans_install import POLICY, Project, git_env  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "fix_plan.py")
TEMPLATE = os.path.join(evidence_tree.TEMPLATE_DIR, "FIX-PLAN-TEMPLATE.md")
JOB = "2026-12-24-bug-fix-plan"
PRESENT = ["pipeline/fix.py", "pipeline/test_fix.py"]  # in the scratch worktree: no new deliverable
ABSENT = "pipeline/helper.py"  # not in it: the one new deliverable
PHRASES = ("A promise is written down on the base", "The factory breaks it today",
           "The fix restores the promise and changes none", "it takes a full plan")
ROUTE = ("plan lint", "whole-plan review", "packet review", "signed install")
# No value holds a code (a packet, plan or requirement id): the label check reads the printed plan.
GOOD = {"plan": "PLAN-SF-052", "packet": "BL1", "label": "feature-bug-fix-plan", "job": JOB,
        "title": "a script fills a short fix-plan template from a bug's fields",
        "finding": "bl1-block-keys", "base": "7005baa" + "0" * 33,
        "promise_path": "pipeline/new_packet.py", "promise_words": "the packet's json text with five keys",
        "fails": "a block of four keys is written", "bounds": "the block only; no verb, option or profile key",
        "command": "python3 -I pipeline/new_packet.py .", "exit": 1,
        "spec": PRESENT[1], "case": "test_the_block_holds_five_keys", "negatives": "four keys are refused",
        "paths": PRESENT + [ABSENT], "lines": 120}


def script():
    """The module of pipeline/fix_plan.py, imported when a case runs it."""
    import fix_plan
    return fix_plan


def read(path):
    with open(path, "rb") as handle:
        return handle.read()


def block(text):
    """The json block of the one packet of a plan TEXT."""
    return json.loads(re.search(r"```json\n(.*?)\n```", text, re.S)[1])


def section(text, number):
    """The text of section NUMBER of a plan TEXT, from under its heading to the next one."""
    return re.split(r"(?m)^## [0-9]+\. .*$", text)[number].strip("\n")


def prose(text):
    """The lines of a plan TEXT the script may wrap: outside every fence, and no table row."""
    kept, fenced = [], False
    for line in text.split("\n"):
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and not line.startswith("|"):
            kept.append(line)
    return kept


class FixPlan(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        for path in PRESENT:
            self.project.put(path, "pass\n")
        self.plans = os.path.join(self.project.tmp, "evidence", "Knowledge", "Plans")
        os.makedirs(self.plans)
        os.makedirs(os.path.join(self.project.tmp, "jobs", JOB))  # the sources check reads the job folder here

    def env(self):
        """A hermetic environment for `git`: the scratch home, no global or system config, no FACTORY_ variable."""
        return {key: value for key, value in git_env(self.project.user_home).items() if not key.startswith("FACTORY_")}

    def file(self, fields, name="fields.json"):
        """A fields file beside the scratch project holding FIELDS (a dict or bytes); its path."""
        path = os.path.join(self.project.tmp, name)
        with open(path, "wb") as handle:
            handle.write(fields if isinstance(fields, bytes) else json.dumps(fields).encode("utf-8"))
        return path

    def command(self, path):
        """(exit, stdout, stderr) of the script as it is run: `python3 -I -B pipeline/fix_plan.py PATH WORKTREE`."""
        done = subprocess.run([sys.executable, "-I", "-B", SCRIPT, path, self.project.worktree], env=self.env(),
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, timeout=60)
        return done.returncode, done.stdout, done.stderr

    def called(self, main, argv):
        """(exit, stdout, stderr) of MAIN(ARGV) in this process, its output caught, under the hermetic environment."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env(), clear=True), mock.patch("sys.stdout", out), \
                mock.patch("sys.stderr", err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def fill(self, fields, worktree=None):
        """(exit, stdout, stderr) of the script run in this process on FIELDS (a dict, bytes or a path) at WORKTREE."""
        path = fields if isinstance(fields, str) else self.file(fields)
        return self.called(script().main, ["fix_plan.py", path, worktree or self.project.worktree])

    def lint(self, plan):
        """(exit, stdout, stderr) of plan_lint.main on PLAN, written to the plans folder of the evidence tree."""
        path = os.path.join(self.plans, "PLAN-SF-052.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(plan)
        return self.called(plan_lint.main, ["plan_lint.py", path, self.project.worktree])

    def printed(self, **changes):
        """The plan the script prints on GOOD with CHANGES; any fault fails the case."""
        code, out, err = self.fill(dict(GOOD, **changes))
        self.assertEqual((code, err), (0, ""), out)
        return out

    def refused(self, change, *faults, lines=1):
        """GOOD with CHANGE applied is refused: exit 1, nothing on stdout and LINES stderr lines that hold FAULTS
        (LINES None: the label check gives one line per mention)."""
        fields = dict(GOOD)
        change(fields)
        code, out, err = self.fill(fields)
        self.assertEqual((code, out), (1, ""))
        if lines is not None:
            self.assertEqual(len(err.strip().split("\n")), lines, err)
        for fault in faults:
            self.assertIn(fault, err)

    def exit_2(self, code, out, err):
        """Exit 2 with one stderr line and nothing on stdout."""
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.strip().split("\n")), 1, err)
        self.assertNotIn("Traceback", err)

    def raw(self):
        """The template as it is shipped."""
        with open(TEMPLATE, encoding="utf-8") as handle:
            return handle.read()

    def fourth(self, path):
        """A change that adds PATH as a fourth allowed path: the count and the one absent path stay right."""
        return lambda fields: fields.update(paths=GOOD["paths"] + [path])

    def snapshot(self):
        """Every file under the scratch folder, the worktree's `.git` included, and its bytes."""
        return {os.path.join(root, name): read(os.path.join(root, name))
                for root, _, names in os.walk(self.project.tmp) for name in names}

    # --- what the script prints ---

    def test_a_whole_set_of_fields_prints_a_plan_the_lint_passes(self):
        code, plan, err = self.command(self.file(GOOD))
        self.assertEqual((code, err), (0, ""), plan)
        self.assertEqual(self.lint(plan), (0, "plan_lint: OK PLAN-SF-052.md\n", ""))

    def test_the_oracle_names_the_case_and_the_spec(self):
        oracle = [line for line in self.printed().split("\n") if line.startswith("- **Test oracle:**")]
        self.assertEqual(len(oracle), 1, oracle)
        for key in ("case", "spec"):
            self.assertIn(GOOD[key], oracle[0])

    def test_the_block_holds_the_paths_and_the_one_absent_path(self):
        self.assertEqual(block(self.printed()), {"allowed_paths": GOOD["paths"], "protected_paths": [],
                                                "deliverables_new": [ABSENT], "watched": [], "depends_on": []})

    def test_the_block_names_no_new_deliverable_when_every_path_is_present(self):
        self.project.put(ABSENT, "pass\n")
        self.assertEqual(block(self.printed())["deliverables_new"], [])

    def test_section_6_holds_the_bug_phrases_and_section_12_the_route_once(self):
        plan = self.printed()
        for number, words in ((6, PHRASES), (12, ROUTE)):
            for word in words:
                self.assertIn(word, section(plan, number), word)
                self.assertEqual(plan.count(word), 1, word)

    def test_a_finding_of_none_passes(self):
        self.printed(finding="none")

    def test_a_field_of_300_characters_wraps_within_the_column_limit(self):
        lines = prose(self.printed(fails=" ".join(["abcdefghij"] * 30)))  # 329 characters, in words of ten
        self.assertLessEqual(max(map(len, lines)), plan_lint.settings(self.project.worktree)[0]["docs"]["columns"])
        self.assertTrue(any(line.startswith("  abcdefghij") for line in lines), lines)  # wrapped, two spaces in
        self.assertGreaterEqual(sum("abcdefghij" in line for line in lines), 3)
        self.assertEqual(sum(line.split().count("abcdefghij") for line in lines), 30)  # never inside a word

    def test_a_value_that_holds_a_slot_is_printed_as_written(self):
        self.assertIn("the slots {packet} and {title} stay as written",
                      self.printed(fails="the slots {packet} and {title} stay as written"))

    def test_a_skipped_label_check_is_noted_on_stderr_never_stdout(self):
        self.project.reprofile(self.project.profile_text().replace("[checks]\n", '[checks]\nplain_names = "off"\n'))
        code, out, err = self.fill(GOOD)
        self.assertEqual(code, 0, err)
        self.assertIn("plan_lint: note:", err)
        self.assertNotIn("plan_lint: note:", out)

    # --- the template as it is shipped ---

    def test_the_raw_template_is_refused_by_the_validator_because_its_id_is_a_slot(self):
        raw = self.raw()
        self.assertIn("id: {plan}\n", raw)
        faults = plan_lint.validator(raw, plan_lint.settings(self.project.worktree)[2])
        self.assertTrue(faults and all(fault.startswith("validate_plan: ") for fault in faults), faults)

    def test_the_templates_keys_sections_and_fields_are_the_validators_lists_in_order(self):
        raw = self.raw()
        lines = raw.split("\n")
        self.assertEqual([line.split(": ", 1)[0] for line in lines[1:lines.index("---", 1)]], validate_plan.META)
        self.assertEqual(re.findall(r"^## [0-9]+\. (.*)$", raw, re.M), validate_plan.SECTIONS)
        self.assertEqual(re.findall(r"^- \*\*([^*]+):\*\*", raw, re.M), validate_plan.FIELDS)

    def test_the_templates_table_delimiter_row_has_the_header_cells(self):
        rows = [line for line in self.raw().split("\n") if line.startswith("|")]
        self.assertEqual(rows[1].count("|"), rows[0].count("|"), rows[:2])

    # --- a field at fault: exit 1, its fault line, nothing on stdout ---

    def test_a_missing_key_is_refused(self):
        self.refused(lambda fields: fields.pop("label"), "label")

    def test_an_extra_key_is_refused(self):
        self.refused(lambda fields: fields.update(colour="red"), "colour")

    def test_a_wrong_type_is_refused(self):
        self.refused(lambda fields: fields.update(exit="1"), "exit")

    def test_true_for_exit_or_lines_is_refused(self):
        for key in ("exit", "lines"):
            self.refused(lambda fields: fields.update({key: True}), key)

    def test_a_placeholder_value_is_refused(self):
        self.refused(lambda fields: fields.update(title="None"), "title")

    def test_five_paths_are_refused(self):
        for path in ("pipeline/c.py", "pipeline/d.py"):
            self.project.put(path, "pass\n")
        paths = PRESENT + ["pipeline/c.py", "pipeline/d.py", ABSENT]
        self.refused(lambda fields: fields.update(paths=paths), "paths")

    def test_two_absent_paths_are_refused(self):
        self.refused(self.fourth("pipeline/gone.py"), "paths")

    def test_a_glob_path_is_refused(self):
        self.refused(self.fourth("pipeline/*.py"), "*.py")

    def test_a_dot_dot_path_is_refused(self):
        self.refused(self.fourth("pipeline/../x.py"), "pipeline/../x.py")

    def test_a_leading_slash_path_is_refused(self):
        self.refused(self.fourth("/pipeline/x.py"), "/pipeline/x.py")

    def test_a_path_under_the_workflows_folder_is_refused(self):
        self.refused(self.fourth(".github/x.yml"), ".github/x.yml")

    def test_the_profile_file_is_a_path_and_a_protected_path(self):
        plan = block(self.printed(paths=GOOD["paths"] + ["factory.toml"]))
        self.assertEqual(plan["allowed_paths"][-1], "factory.toml")
        self.assertEqual(plan["protected_paths"], ["factory.toml"])

    def test_a_plan_that_changes_the_profile_file_passes_the_lint(self):
        code, plan, err = self.fill(dict(GOOD, paths=GOOD["paths"] + ["factory.toml"]))
        self.assertEqual((code, err), (0, ""), plan)
        self.assertEqual(self.lint(plan), (0, "plan_lint: OK PLAN-SF-052.md\n", ""))

    def test_a_policy_glob_over_the_profile_file_keeps_it(self):
        self.project.put("admission-policy.json", json.dumps({"plan": POLICY, "protected_globs": ["*.toml"]}))
        plan = block(self.printed(paths=GOOD["paths"] + ["factory.toml"]))
        self.assertEqual(plan["protected_paths"], ["factory.toml"])

    def test_a_path_under_the_hooks_folder_is_refused(self):
        self.refused(self.fourth(".githooks/pre-commit"), ".githooks/pre-commit", "in the protected set")

    def test_a_case_variant_of_the_profile_file_is_refused(self):
        self.refused(self.fourth("Factory.toml"), "Factory.toml", "in the protected set")

    def test_a_path_a_policy_glob_adds_is_refused(self):
        self.project.put("admission-policy.json", json.dumps({"plan": POLICY, "protected_globs": ["docs/**"]}))
        self.refused(self.fourth("docs/x.md"), "docs/x.md", "in the protected set")

    def test_a_profile_file_absent_from_the_worktree_is_refused(self):
        os.remove(os.path.join(self.project.worktree, "factory.toml"))
        self.refused(self.fourth("factory.toml"), "factory.toml", "in the protected set")

    def test_the_policy_file_is_refused(self):
        self.refused(self.fourth("admission-policy.json"), "admission-policy.json")

    def test_201_lines_are_refused(self):
        self.refused(lambda fields: fields.update(lines=201), "lines")

    def test_a_spec_outside_the_paths_is_refused(self):
        self.refused(lambda fields: fields.update(spec="pipeline/elsewhere.py"), "spec")

    def test_a_job_name_with_a_slash_is_refused(self):
        self.refused(lambda fields: fields.update(job="2026-12-24-a/b"), "2026-12-24-a/b")

    def test_a_new_line_in_a_value_is_refused(self):
        self.refused(lambda fields: fields.update(fails="today\n tomorrow"), "fails")

    def test_a_unicode_control_or_format_character_is_refused(self):
        for char in ("\u0085", "\u200b", "\u2028", "\u2029"):  # the categories Cc, Cf, Zl and Zp
            self.refused(lambda fields: fields.update(fails="today" + char + "tomorrow"), "fails")

    def test_a_pipe_in_a_value_is_refused(self):
        self.refused(lambda fields: fields.update(fails="a | b"), "fails")

    def test_a_fence_in_a_value_is_refused(self):
        for fence in ("```", "~~~"):
            self.refused(lambda fields: fields.update(fails=fence), "fails")

    def test_a_label_whose_kind_the_profile_lacks_is_refused(self):
        self.refused(lambda fields: fields.update(label="hotfix-bug-fix-plan"), "label")

    def test_a_bare_code_in_the_title_is_refused_by_the_label_check(self):
        self.refused(lambda fields: fields.update(title="fills what PLAN-SF-051 left bare"),
                     "plan_labels: line", "PLAN-SF-051 is bare", lines=None)

    def test_a_word_of_130_characters_is_refused(self):
        self.refused(lambda fields: fields.update(fails="x" * 130), "fails")

    def test_a_packet_heading_too_wide_is_refused(self):
        title = "restores the promise again and keeps each other promise the factory makes unbroken"
        self.assertEqual(len(title), 82)  # the title line is 120 columns; the heading of a longer packet id, 121
        self.refused(lambda fields: fields.update(packet="FIXPLAN001", title=title), "title", "121")

    def test_a_job_of_no_such_date_is_refused_by_the_validator_alone(self):
        self.refused(lambda fields: fields.update(job="2026-02-30-sample-fix"), "validate_plan:", "created")

    def test_a_title_with_a_colon_and_space_is_refused_by_the_validator_alone(self):
        self.refused(lambda fields: fields.update(title="restores this: the promise"), "validate_plan:", "scope")

    def test_three_faults_print_three_lines_after_the_whole_file_is_read(self):
        code, out, err = self.fill(dict(GOOD, label="hotfix-bug-fix-plan", exit=0, lines=500))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.strip().split("\n")), 3, err)
        for key in ("label", "exit", "lines"):
            self.assertIn(key, err)

    # --- the fields file ---

    def file_fault(self, raw):
        """A fields file of RAW bytes is a fault: exit 1, one stderr line and nothing on stdout."""
        code, out, err = self.fill(raw)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.strip().split("\n")), 1, err)

    def test_a_fields_file_over_64_kilobytes_is_refused(self):
        self.file_fault(json.dumps(GOOD).encode("utf-8").ljust(1 << 16, b" ") + b" ")

    def test_a_fields_file_that_is_not_utf8_is_refused(self):
        self.file_fault(b'{"title": "\xff"}')

    def test_a_fields_file_that_is_not_json_is_refused(self):
        self.file_fault(b"{")

    def test_a_fields_file_that_is_a_json_list_is_refused(self):
        self.file_fault(b"[]")

    # --- what cannot be read: exit 2, one line ---

    def test_a_fields_file_that_cannot_be_opened_exits_2(self):
        self.exit_2(*self.fill(os.path.join(self.project.tmp, "none.json")))

    def test_a_worktree_that_is_no_repository_exits_2(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        self.exit_2(*self.fill(GOOD, empty))

    def test_an_absent_template_exits_2(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        with mock.patch.object(script(), "TEMPLATE_DIR", empty):
            self.exit_2(*self.fill(GOOD))

    def test_a_policy_whose_protected_globs_is_a_string_exits_2(self):
        self.project.put("admission-policy.json", json.dumps({"plan": POLICY, "protected_globs": "docs/**"}))
        self.exit_2(*self.fill(GOOD))

    def test_the_fields_file_and_the_worktree_keep_their_bytes(self):
        marker = os.path.join(self.project.tmp, "ran")
        bad = dict(GOOD, label="hotfix-bug-fix-plan", command="touch " + marker)
        good, bad = self.file(GOOD, "good.json"), self.file(bad, "bad.json")
        before = self.snapshot()
        for path in (good, bad, os.path.join(self.project.tmp, "none.json")):
            self.fill(path)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
