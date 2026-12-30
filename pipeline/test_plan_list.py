"""Specs for plan_list.py: one table row per plan file, from its title, status and the approval receipts. Each spec
names the failure it catches in plans_install-style fixtures: a temporary plans folder and attempts folder, and this
repository's validator rendered with the policy's grammar, so a plan is judged as the installer judges it."""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import plan_list  # noqa: E402
import plans_install  # noqa: E402
from test_plans_install import POLICY, standard_plan  # noqa: E402

TOOL = os.path.join(HERE, "plan_list.py")
BLOCK = """```json
{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": [], "watched": [], "depends_on": %s}
```
"""
PACKETS = [("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
           ("WM2", "second-thing: The second packet", "WM1", BLOCK % '["WM1"]')]
DOCS = "feature-fixture-plan: A fixture plan"


def validator_bytes():
    with open(os.path.join(HERE, "validate_plan.py"), encoding="utf-8") as handle:
        source = handle.read()
    plan_id, packet = plans_install.grammar(POLICY)
    return plans_install.rendered(source, plan_id, packet, POLICY["section"]).encode("utf-8")


def plan(revision="r1", title=DOCS, status="draft", plan_id="PLAN-SF-001"):
    """A fixture plan of two packets, its title line and status replaced."""
    text = standard_plan(plan_id, revision, PACKETS)
    return text.replace("A fixture plan\n", title + "\n", 1).replace("status: draft", "status: " + status, 1)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plan-list-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans = os.path.join(self.tmp, "plans")
        self.attempts = os.path.join(self.tmp, "attempts")
        os.makedirs(self.plans)
        self.validator = validator_bytes()

    def put(self, name, text, folder=None, binary=False):
        path = os.path.join(folder or self.plans, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8", "newline": ""})) as handle:
            handle.write(text)
        return path

    def install_validator(self, raw=None):
        self.put("validate_plan.py", raw or self.validator, binary=True)

    def attempt(self, slug, packet_id, text, receipt=True, sha=None):
        """An attempt folder: packet.json, and a plan approval receipt naming the packet and TEXT's sha256."""
        sha = sha or hashlib.sha256(text.encode("utf-8")).hexdigest()
        record = json.dumps({"packet_id": packet_id, "plan_sha256": sha})
        self.put(os.path.join(slug, "packet.json"), record, self.attempts)
        if receipt:
            self.put(os.path.join(slug, "plan-approval.json"), record, self.attempts)

    def table(self, **extra):
        return plan_list.table(self.plans, self.attempts, **extra)

    def rows(self, **extra):
        """The table's data rows as lists of cells."""
        lines = self.table(**extra).splitlines()
        return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:] if line.startswith("|")]


class RowsTest(Scratch):
    def test_each_plan_is_one_row_of_file_title_kind_and_status_with_the_receipts_counted(self):
        self.install_validator()
        text = plan()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", text)
        self.attempt("a1", "PLAN-SF-001/WM1", text)
        self.assertEqual(self.rows(), [["PLAN-SF-001-r1-feature-fixture-plan.md", "A fixture plan", "feature",
                                        "draft; 1 of 2 packets with a receipt"]])
        self.assertIn("receipts counted, not verified", self.table().splitlines()[0])

    def test_a_superseded_revision_is_not_shown_as_current(self):
        self.install_validator()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan("r1"))
        self.put("PLAN-SF-001-r2-feature-fixture-plan.md", plan("r2", status="review-candidate"))
        old, new = (row[3] for row in self.rows())
        self.assertTrue(old.startswith("superseded by r2"), old)
        self.assertTrue(new.startswith("review-candidate"), new)

    def test_a_plan_with_no_label_is_listed_with_kind_none_and_its_title_words(self):
        self.install_validator()
        self.put("PLAN-SF-001-r1-no-label.md", plan(title="Just some words here"))
        self.assertEqual(self.rows()[0][1:3], ["Just some words here", "none"])

    def test_a_receipt_for_another_sha256_or_another_plan_is_not_counted(self):
        self.install_validator()
        text = plan()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", text)
        self.attempt("a1", "PLAN-SF-001/WM1", text, sha="0" * 64)
        self.attempt("a2", "PLAN-SF-009/WM2", text)
        self.attempt("a3", "PLAN-SF-001/WM2", text, receipt=False)
        self.assertEqual(self.rows()[0][3], "draft; 0 of 2 packets with a receipt")

    def test_a_file_the_validator_refuses_is_listed_as_not_a_plan(self):
        self.install_validator()
        self.put("PLAN-SF-001-r1-broken.md", "# PLAN-SF-001 \u2014 broken-one: A broken plan\n\nNothing else.\n")
        self.assertEqual(self.rows(), [["PLAN-SF-001-r1-broken.md", "A broken plan", "broken", "not a plan"]])

    def test_only_plan_names_get_a_row(self):
        self.install_validator()
        for name in ("DEFERRED-SF-001.md", "PLAN-INDEX.md", "plan.md", "PLAN-SF-001-r1.md", "PLAN-SF-001-notes.md",
                     "PLAN-SF-002-r1-note.txt", "RELEASE-SETS.json"):
            self.put(name, plan())
        os.makedirs(os.path.join(self.plans, "PLAN-SF-003-r1-a-folder.md"))
        self.put("PLAN-SF-004-r1-fixture.md", plan())
        self.assertEqual([row[0] for row in self.rows()], ["PLAN-SF-003-r1-a-folder.md", "PLAN-SF-004-r1-fixture.md"])
        self.assertEqual(self.rows()[0][3], "unreadable")



class TitleTest(Scratch):
    def listed(self, title, name="PLAN-SF-001-r1-fixture.md", text=None):
        self.install_validator()
        self.put(name, text if text is not None else plan(title=title))
        return self.table()

    def one_line_per_plan(self, out):
        self.assertEqual(len(out.splitlines()), 3, out)  # the header, its rule and one row
        self.assertEqual(out.count("\n"), 3, out)
        return out.splitlines()[2]

    def test_a_pipe_in_a_title_is_escaped_so_the_row_keeps_its_cells(self):
        row = self.one_line_per_plan(self.listed("feature-pipes: A | B and a\\ backslash \\| too"))
        self.assertEqual(row.replace("\\|", "").count("|"), 5, row)
        self.assertIn("A \\| B and a backslash \\| too", row)

    def test_a_control_character_or_line_separator_in_a_title_keeps_one_line(self):
        for char in ("\x01", "\x1b", "\x85", "\u2028", "\u2029", "\x0b", "\x0c", "\x7f"):
            row = self.one_line_per_plan(self.listed("feature-x: before%safter" % char))
            self.assertIn("before after", row, repr(char))

    def test_a_carriage_return_in_a_title_keeps_one_line_and_the_plan_is_not_a_plan(self):
        row = self.one_line_per_plan(self.listed(None, text=plan(title="feature-x: before\rafter")))
        self.assertIn("before after", row)
        self.assertIn("not a plan", row)

    def test_a_backticked_markdown_name_in_a_title_or_a_file_name_is_removed(self):
        out = self.listed("feature-x: reads `x.md` and `y.md`", name="PLAN-SF-001-r1-`z.md`.md")
        self.assertNotIn("`", out)
        self.assertEqual(re.findall(r"`([^`/ ]+\.md)`", out), [])
        self.assertIn("reads x.md and y.md", out)



class FolderTest(Scratch):
    def test_a_validator_moving_run_judges_every_plan_with_the_validator_it_is_given(self):
        old = b'def check(text):\n    raise ValueError("the old validator refuses everything")\n\ndef packets(text):\n    return []\n'
        self.install_validator(old)
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
        self.assertEqual(self.rows()[0][3], "not a plan")
        self.assertEqual(self.rows(validator_raw=self.validator)[0][3], "draft; 0 of 2 packets with a receipt")

    def test_a_first_install_lists_the_runs_own_plans_with_no_validator_or_plans_in_the_folder(self):
        shutil.rmtree(self.plans)
        rows = self.rows(validator_raw=self.validator, plans={"PLAN-SF-001-r1-feature-fixture-plan.md": plan().encode()})
        self.assertEqual([row[0] for row in rows], ["PLAN-SF-001-r1-feature-fixture-plan.md"])
        self.assertNotIn("unavailable", rows[0][3])
        self.assertNotIn("not a plan", rows[0][3])

    def test_the_runs_plans_are_listed_beside_the_plans_already_in_the_folder(self):
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
        rows = self.rows(validator_raw=self.validator, plans={"PLAN-SF-001-r2-feature-fixture-plan.md": plan("r2").encode()})
        self.assertEqual([row[0] for row in rows], ["PLAN-SF-001-r1-feature-fixture-plan.md",
                                                    "PLAN-SF-001-r2-feature-fixture-plan.md"])
        self.assertTrue(rows[0][3].startswith("superseded by r2"), rows[0])

    def test_no_validator_in_the_folder_and_none_given_is_validator_unavailable_not_an_abort(self):
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
        self.assertEqual(self.rows()[0][3], "validator unavailable")

    def test_a_validator_that_cannot_run_is_validator_unavailable_for_every_row(self):
        for raw in (b"def check(:\n", b"import sys\ndef check(text):\n    sys.exit(3)\n\ndef packets(text):\n    return []\n", b"raise RuntimeError('no')\n", b"\xff\xfe", b"import nothing_here_exists\n",
                    b"def check(text):\n    raise KeyError(text)\n\ndef packets(text):\n    return None\n"):
            self.install_validator(raw)
            self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
            self.put("PLAN-SF-002-r1-feature-fixture-plan.md", plan(plan_id="PLAN-SF-002"))
            self.assertEqual({row[3] for row in self.rows()}, {"validator unavailable"}, raw)

    def test_a_missing_attempts_folder_means_zero_receipts(self):
        self.install_validator()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
        self.assertFalse(os.path.exists(self.attempts))
        out = self.table()
        self.assertIn("draft; 0 of 2 packets with a receipt", out)
        self.assertNotIn("unreadable", out)

    def test_an_unreadable_attempts_folder_is_a_note_and_a_row_still_prints(self):
        self.install_validator()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
        self.put("attempts", "a file, not a folder", self.tmp)
        out = self.table()
        self.assertIn("draft; receipts unreadable", out)
        self.assertEqual(len(self.rows()), 1)

    def test_a_malformed_packet_record_or_receipt_is_noted_and_the_others_still_count(self):
        self.install_validator()
        text = plan()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", text)
        self.attempt("good", "PLAN-SF-001/WM1", text)
        self.put("a-bad-receipt/plan-approval.json", "{not json", self.attempts)
        self.put("a-list-receipt/plan-approval.json", "[1]", self.attempts)
        self.put("a-typed-receipt/plan-approval.json", json.dumps({"packet_id": ["x"], "plan_sha256": 4}), self.attempts)
        self.put("a-deep-receipt/plan-approval.json", "[" * 600000, self.attempts)
        self.put("not-an-attempt/readme.txt", "no records", self.attempts)
        out = self.table()
        self.assertEqual(self.rows()[0][3], "draft; 1 of 2 packets with a receipt")
        self.assertIn("4 malformed receipt record(s) were not counted", out)

    def test_an_unreadable_plans_folder_is_a_note_not_an_abort(self):
        self.put("plans-file", "x", self.tmp)
        out = plan_list.table(os.path.join(self.tmp, "plans-file"), self.attempts)
        self.assertEqual(len(out.splitlines()), 3, out)
        self.assertIn("plans folder unreadable", out)



class StateTest(Scratch):
    """`--worktree DIR [--format md|json]` joins the plan state rule's answer to each row; no git, no profile file."""
    PINS = "| name | sha256 |\n| --- | --- |\n| `validate_plan.py` | `%s` |\n%s\n"

    def values(self):
        evidence = {"root": self.tmp, "tree": "", "plans": "plans", "attempts": "attempts", "vault": self.tmp,
                    "plan_index": "PLAN-INDEX.md", "plan_validator": "validate_plan.py"}
        return {"evidence": evidence, "records": {"plan_approval_file": "plan-approval.json"}}

    def setUp(self):
        super().setUp()
        self.fixture()

    def fixture(self, broken=""):
        """One unpinned plan and a pin table holding the validator's row, and BROKEN under it."""
        self.install_validator()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", plan())
        self.put("PLAN-INDEX.md", self.PINS % (hashlib.sha256(self.validator).hexdigest(), broken))

    def main(self, *args):
        """(exit, stdout, stderr) of `main` in this process, with `profile.load` patched to hand-built values."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(plan_list.profile, "load", return_value=types.SimpleNamespace(values=self.values())), \
                mock.patch.dict(os.environ, {"FACTORY_PLAN_HOME": self.tmp}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = plan_list.main(["--worktree", self.tmp, *args])
        return code, out.getvalue(), err.getvalue()

    def test_the_md_form_heads_a_state_cell_and_an_unpinned_plan_waits_for_review(self):
        code, out, err = self.main()
        lines = out.splitlines()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(lines[0].endswith("| state |"), lines[0])
        self.assertTrue(lines[1].endswith("| --- | --- |"), lines[1])
        self.assertTrue(lines[2].endswith("| waiting for review |"), lines[2])
        self.assertEqual(out, self.main("--format", "md")[1])

    def test_the_json_form_is_the_rules_answer_on_one_line(self):
        import plan_state
        code, out, err = self.main("--format", "json")
        self.assertEqual((code, err, len(out.splitlines())), (0, "", 1))
        self.assertEqual(json.loads(out), plan_state.of(self.values()))

    def test_an_unknown_format_a_missing_value_and_an_extra_word_are_usage_exit_2_with_empty_stdout(self):
        for args in (("--format", "xml"), ("--format",), ("--format", "md", "now"), ("now",)):
            code, out, err = self.main(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertIn("usage: plan_list.py", err)

    def test_stated_passes_a_note_line_unchanged_and_gives_a_row_with_no_entry_an_empty_cell(self):
        note = "1 malformed receipt record(s) were not counted"
        text = "\n".join(plan_list.HEADER + ["| a.md | A | none | draft |", "| b.md | B | none | draft |", note]) + "\n"
        lines = plan_list.stated(text, {"a.md": "waiting for review"}).splitlines()
        self.assertEqual(lines[2:], ["| a.md | A | none | draft | waiting for review |",
                                     "| b.md | B | none | draft | |", note])

    def test_importing_plan_list_or_plan_rows_leaves_plan_state_unloaded(self):
        for module in ("plan_list", "plan_rows"):
            code = "import sys; sys.path.insert(0, %r); import %s; print('plan_state' in sys.modules)" % (HERE, module)
            run = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, check=False)
            self.assertEqual((run.returncode, run.stdout.strip()), (0, "False"), run.stderr)

    def test_two_runs_print_the_same_bytes_and_write_no_store_file(self):
        def store():
            return {os.path.join(root, name): open(os.path.join(root, name), "rb").read()
                    for root, _, names in os.walk(self.tmp) for name in names}
        before = store()
        for args in ((), ("--format", "json")):
            first = self.main(*args)
            self.assertEqual((first[0], first[2]), (0, ""))
            self.assertEqual(first, self.main(*args))
        self.assertEqual(before, store())

    def test_a_broken_pin_row_keeps_every_plan_row_at_five_cells_with_no_backtick_and_an_unknown_state(self):
        self.fixture("| `x.md` | `short` |")
        code, out, err = self.main()
        rows = [line for line in out.splitlines()[2:] if line.startswith("| PLAN-")]
        self.assertEqual((code, err, len(rows)), (0, "", 1))
        for row in rows:
            cells = re.split(r"(?<!\\)\|", row)[1:-1]
            self.assertEqual(len(cells), 5, row)
            self.assertNotIn("`", row)
            self.assertTrue(cells[4].strip().startswith("unknown: "), row)


class CommandTest(Scratch):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", TOOL, *args], capture_output=True, text=True, check=False)

    def test_two_bare_folders_print_the_table_and_exit_0_even_when_the_inputs_are_bad(self):
        self.install_validator()
        text = plan()
        self.put("PLAN-SF-001-r1-feature-fixture-plan.md", text)
        self.put("bad/packet.json", "{", self.attempts)
        run = self.run_tool(self.plans, self.attempts)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(run.stdout, plan_list.table(self.plans, self.attempts))
        self.assertIn("| PLAN-SF-001-r1-feature-fixture-plan.md | A fixture plan | feature |", run.stdout)

    def test_a_wrong_number_of_folders_is_usage_exit_2(self):
        for args in ((), ("one",), ("a", "b", "c"), ("--bogus", "a")):
            run = self.run_tool(*args)
            self.assertEqual((run.returncode, run.stdout), (2, ""), args)
            self.assertIn("usage: plan_list.py", run.stderr)
            self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
