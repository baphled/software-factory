"""Specs (a), (b) and (d) to (i), and the drift guard (m), for plan_rows.py: the read-only verb that prints the rows
of the plan index's Dataview block, and `pins`, the reader of that page's pin table.

Each spec that needs an installed index runs the installer itself on a scratch project (`Project` of
test_plans_install, imported and never edited), so the page the verb reads is the page the installer writes. The
specs that only read a pin table are given their text and touch no folder at all. Nothing of this repository and
nothing outside a temporary folder is written.
"""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import plan_rows  # noqa: E402
import profile  # noqa: E402
from test_plans_install import PACKET, Project, git_env, set_key, standard_plan  # noqa: E402

TOOL = os.path.join(HERE, "plan_rows.py")
COLUMNS = ["file", "id", "revision", "status", "supersedes", "created", "scope"]
PINNED = """| name | sha256 |
| --- | --- |
| `validate_plan.py` | `%s` |
| `PLAN-SF-001-r1-feature-x.md` | `%s` |

Installed by: PLAN-SF-001-r1-feature-x.md: signer s, author a, reviewer r

```dataview
TABLE WITHOUT ID file.name AS "file", id, revision, status, supersedes, created, scope
FROM "example/Knowledge/Plans"
WHERE schema
SORT file.name ASC
```

| file | title | kind | status (receipts counted, not verified) |
| --- | --- | --- | --- |
| PLAN-SF-001-r1-feature-x.md | A fixture plan | feature | draft; 0 of 1 packets with a receipt |
""" % ("a" * 64, "b" * 64)


def page_with(scope):
    """A plan page of the front matter the block selects, whose `scope` is SCOPE (a double-quoted YAML scalar)."""
    return ('---\nschema: plan/v1\nid: PLAN-SF-009\nrevision: r1\nstatus: draft\nsupersedes: initial\n'
            'created: 2026-01-02\nscope: %s\n---\n\n# PLAN-SF-009 \u2014 An odd plan\n' % json.dumps(scope))


class PinTable(unittest.TestCase):
    """(d) and (i): `pins` reads the text it is given, and never guesses."""

    def test_d_pins_returns_every_pin_row_the_validators_among_them_and_reads_nothing_else(self):
        self.assertEqual(plan_rows.pins(PINNED),
                         [("validate_plan.py", "a" * 64), ("PLAN-SF-001-r1-feature-x.md", "b" * 64)])

    def test_d_pins_opens_no_file_and_hashes_nothing(self):
        with mock.patch("builtins.open", side_effect=AssertionError("pins opened a file")), \
                mock.patch("hashlib.sha256", side_effect=AssertionError("pins hashed bytes")):
            self.assertEqual(len(plan_rows.pins(PINNED)), 2)

    def test_i_a_pin_table_line_that_is_neither_header_rule_nor_row_makes_pins_raise(self):
        for broken in ("| `name.md` | `short` |", "| name.md | %s |" % ("c" * 64), "a note under the header"):
            text = PINNED.replace("| `validate_plan.py` | `%s` |" % ("a" * 64), broken)
            with self.assertRaises(ValueError, msg=broken):
                plan_rows.pins(text)

    def test_i_a_text_with_no_pin_table_or_no_rule_line_makes_pins_raise(self):
        for text in ("# A page\n\nNo table here.\n", PINNED.replace("| --- | --- |\n", "")):
            with self.assertRaises(ValueError, msg=text[:40]):
                plan_rows.pins(text)


class Vault(unittest.TestCase):
    """`vault` is the one reader of where the vault is: the installer's block and this verb's read agree."""

    def test_the_verb_and_the_installer_find_the_same_vault_above_the_root(self):
        project = Project()
        self.addCleanup(project.remove)
        base = os.path.realpath(project.tmp)
        os.makedirs(os.path.join(base, "a", ".obsidian"))
        project.reprofile(set_key(project.profile_text(), "evidence", "root", os.path.join(base, "a", "b", "store")))
        plan = project.source("PLAN-SF-001-r1-feature-x.md", standard_plan("PLAN-SF-001", "r1", [PACKET]))
        self.assertEqual(project.install(plan).returncode, 0)
        values = profile.load(project.worktree, project.home).values
        self.assertEqual(plan_rows.places(values)[0], os.path.join(base, "a"))
        with mock.patch.dict(os.environ, {"FACTORY_HOME": project.home, "HOME": project.user_home}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(plan_rows.main(["--worktree", project.worktree]), 0)
        self.assertEqual([row["id"] for row in json.loads(out.getvalue())], ["PLAN-SF-001"])


class Installed(unittest.TestCase):
    """One scratch project per spec; the plans it names are installed by the installer, with fixture sessions."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)

    def install(self, *letters):
        """Install one plan per LETTER (`PLAN-SF-00N-r1-feature-<letter>.md`); their base names, in page order."""
        names = ["PLAN-SF-%03d-r1-feature-%s.md" % (number, letter) for number, letter in enumerate(letters, 1)]
        paths = [self.project.source(name, standard_plan(name[:11], "r1", [PACKET])) for name in names]
        run = self.project.install(*paths)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        return names

    def evidence(self):
        return profile.load(self.project.worktree, self.project.home)["evidence"]

    def index_path(self):
        return os.path.join(self.project.plans_dir(), self.evidence()["plan_index"])

    def index(self):
        with open(self.index_path(), encoding="utf-8") as handle:
            return handle.read()

    def put(self, name, text):
        with open(os.path.join(self.project.plans_dir(), name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_tool(self, *args):
        env = git_env(self.project.user_home)
        env["FACTORY_HOME"] = self.project.home
        return subprocess.run([sys.executable, "-I", "-B", TOOL, "--worktree", self.project.worktree, *args],
                              env=env, capture_output=True, text=True, check=False)

    def in_process(self, *args):
        """(exit, stdout, stderr) of `main` in this process, so a spec can reach into the evaluator it loads."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FACTORY_HOME": self.project.home, "HOME": self.project.user_home}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = plan_rows.main(["--worktree", self.project.worktree, *args])
        return code, out.getvalue(), err.getvalue()

    def test_a_the_json_is_one_line_of_one_object_per_installed_plan_keyed_by_the_blocks_labels(self):
        names = self.install("x", "y", "z")
        run = self.run_tool()
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        self.assertEqual(len(run.stdout.splitlines()), 1, run.stdout)
        found = json.loads(run.stdout)
        self.assertEqual(len(found), 3, found)
        for item in found:
            self.assertEqual(list(item), COLUMNS)
        self.assertEqual([item["file"] for item in found], [name[:-3] for name in names])
        self.assertEqual([item["revision"] for item in found], ["r1", "r1", "r1"])

    def test_b_the_markdown_format_prints_one_table_of_the_same_rows(self):
        self.install("x", "y")
        run = self.run_tool("--format", "md")
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        lines = run.stdout.splitlines()
        self.assertEqual(lines[:2], ["| " + " | ".join(COLUMNS) + " |", "| " + " | ".join(["---"] * 7) + " |"])
        self.assertEqual(len(lines), 4, run.stdout)  # one table: a header, its rule line and the two rows
        self.assertNotIn("", lines)  # a second table would come one blank line after the first

    def test_e_no_plans_folder_and_no_index_file_each_exit_2_with_one_line_naming_what_is_missing(self):
        missing_folder = self.run_tool()
        self.install("x")
        os.remove(self.index_path())
        missing_page = self.run_tool()
        for run, wanted in ((missing_folder, self.project.plans_dir()), (missing_page, self.evidence()["plan_index"])):
            self.assertEqual((run.returncode, run.stdout), (2, ""), run.stderr)
            self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
            self.assertIn(wanted, run.stderr)
            self.assertNotIn("Traceback", run.stderr)

    def test_f_an_index_page_that_holds_no_block_exits_1_and_names_the_fix(self):
        self.install("x")
        text = self.index()
        with open(self.index_path(), "w", encoding="utf-8") as handle:
            handle.write(text[:text.index("```dataview")] + text[text.index("| file |"):])
        run = self.run_tool()
        self.assertEqual((run.returncode, run.stdout), (1, ""), run.stderr)
        self.assertIn("holds no dataview block: an install run writes it", run.stderr)

    def test_g_a_plan_page_removed_after_the_listing_leaves_stdout_empty(self):
        names = self.install("x", "y")
        gone = os.path.join(self.project.plans_dir(), names[1])
        evaluator = plan_rows.evaluator()
        listing = evaluator.disk_names

        def list_then_remove(root, folder, links):
            found = listing(root, folder, links)
            os.remove(gone)
            return found

        with mock.patch.object(evaluator, "disk_names", list_then_remove):
            code, out, err = self.in_process()
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)

    def test_h_a_row_value_holding_a_pipe_a_backtick_or_a_newline_stays_inside_its_cell(self):
        self.install("x")
        scope = "a | b ` c \n d"
        self.put("PLAN-SF-009-r1-feature-odd.md", page_with(scope))
        run = self.run_tool()
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        self.assertEqual(len(run.stdout.splitlines()), 1, run.stdout)
        self.assertEqual([item["scope"] for item in json.loads(run.stdout)][1], scope)
        table = self.run_tool("--format", "md")
        self.assertEqual((table.returncode, table.stderr), (0, ""), table.stdout)
        lines = table.stdout.splitlines()
        self.assertEqual(len(lines), 4, table.stdout)  # the newline did not open a line of its own
        self.assertTrue(lines[3].endswith("| a \\| b ` c   d |"), lines[3])

    def test_m_pins_returns_the_rows_the_installer_wrote_in_page_order(self):
        names = self.install("x", "y")
        folder = self.project.plans_dir()
        wanted = []
        for name in [self.evidence()["plan_validator"]] + names:
            with open(os.path.join(folder, name), "rb") as handle:
                wanted.append((name, hashlib.sha256(handle.read()).hexdigest()))
        self.assertEqual(plan_rows.pins(self.index()), wanted)


if __name__ == "__main__":
    unittest.main()
