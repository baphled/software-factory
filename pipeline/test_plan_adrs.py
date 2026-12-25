"""plan_adrs.py and plan_lint.py as commands on one scratch project whose committed profile names `docs/adr` and
carries the ADR gate. Its commit holds in `docs/adr`: two files numbered 0001, a link 0002-link.md, a sub-folder
0003-sub.md/, template.md and README.md; `decisions/` holds 0004-four.md. Run as
`python3 -B -m unittest discover -s pipeline -p 'test_plan_adrs.py'`."""
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "checks"))

import plan_adrs  # noqa: E402
import plan_lint  # noqa: E402
import profile  # noqa: E402
from test_plan_lint import LINT, good_plan  # noqa: E402
from test_plans_install import Project, blank_text, git_env, set_key  # noqa: E402

CHECK = os.path.join(HERE, "checks", "plan_adrs.py")
FAULT = "plan_adrs: adrs names ADR-%s, which %s does not hold at %s: write the ADR first, or name none"
GATE = '{ name = "adr", phase = "pre-push", blocking = true, trusted_from = %s, argv = %s, trusted = %s }' % tuple(
    json.dumps(profile.ADR_GATE_REPOSITORY[key]) for key in ("trusted_from", "argv", "trusted"))
CASES = [  # (the `adrs:` value, the numbers the folder does not hold): the command and the lint agree
    ("ADR-0001", []), ("none", []), ("ADR-0001, ADR-0001", []), ("ADR-0002", ["0002"]), ("ADR-0003", ["0003"]),
    ("ADR-0001, ADR-0002", ["0002"]), ("ADR-0002, ADR-0008", ["0002", "0008"]), ("ADR-0002, ADR-0002", ["0002"])]
OTHER_FORM = ("ADR-0002/../x", "ADR-0002\x01", "-ADR-0002", "ADR-0002 ")  # the validator's own line refuses each


def profile_text(folder="docs/adr", plain=None):
    """The fixture's profile naming FOLDER as its ADR folder, plain names set to PLAIN when given."""
    text = set_key(set_key(blank_text(), "admission", "policy", "admission-policy.json"),
                   "checks", "label_kinds", "feature fix").replace("gates = []", "gates = [%s]" % GATE)
    text = set_key(text, "adr", "dir", folder)
    return text if plain is None else text.replace("[checks]\n", '[checks]\nplain_names = "%s"\n' % plain, 1)


def plan_naming(value):
    """A plan that passes the other three checks and whose `adrs:` line is VALUE."""
    return good_plan().replace("adrs: none", "adrs: " + value)


class PlanAdrsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project()
        cls.addClassCleanup(cls.project.remove)
        cls.worktree = cls.project.worktree
        os.makedirs(os.path.join(cls.worktree, "docs", "adr", "0003-sub.md"))
        os.makedirs(os.path.join(cls.worktree, "decisions"))
        for name in ("docs/adr/0001-one.md", "docs/adr/0001-two.md", "docs/adr/0003-sub.md/0003-inner.md",
                     "docs/adr/template.md", "docs/adr/README.md", "decisions/0004-four.md"):
            cls.project.put(name, "# A decision\n")
        os.symlink("0001-one.md", os.path.join(cls.worktree, "docs", "adr", "0002-link.md"))
        cls.project.reprofile(profile_text())
        cls.folder = os.path.join(cls.project.tmp, "evidence", "Knowledge", "Plans")
        os.makedirs(cls.folder)

    def plan(self, text, name="PLAN-SF-001.md"):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def run_tool(self, tool, path, env=None):
        argv = ["--plan", path, "--worktree", self.worktree] if tool == CHECK else [path, self.worktree]
        return subprocess.run([sys.executable, "-I", "-B", tool] + argv, env=env or git_env(self.project.user_home),
                              capture_output=True, text=True, check=False)

    def both(self, path, env=None):
        return self.run_tool(CHECK, path, env), self.run_tool(LINT, path, env)

    def head(self):
        return self.project.git("rev-parse", "HEAD")[:12]

    def state(self):
        """(HEAD, the status of the index and worktree, the bytes of each plan file): what no run may change."""
        files = sorted(path.read_bytes() for path in pathlib.Path(self.folder).iterdir())
        return self.head(), self.project.git("status", "--porcelain"), files

    @contextmanager
    def profile_of(self, text):
        """With TEXT as the committed profile; the fixture's own is committed again afterwards."""
        self.project.reprofile(text)
        try:
            yield
        finally:
            self.project.reprofile(profile_text())

    def test_each_name_must_be_held_and_the_command_and_the_lint_agree(self):
        for value, missing in CASES:
            with self.subTest(value=value):
                path, before = self.plan(plan_naming(value)), self.state()
                for done, ok in zip(self.both(path), ("plan_adrs: OK PLAN-SF-001.md", "plan_lint: OK PLAN-SF-001.md")):
                    lines = [FAULT % (number, "docs/adr", self.head()) for number in missing] or [ok]
                    self.assertEqual((done.returncode, done.stderr), (1 if missing else 0, ""), done.stdout)
                    self.assertEqual(done.stdout, "".join(line + "\n" for line in lines))
                self.assertEqual(self.state(), before)

    def test_a_value_of_another_form_names_nothing_and_asks_git_for_nothing(self):
        for value in ("none",) + OTHER_FORM:
            with mock.patch.object(plan_adrs.adr, "git", side_effect=AssertionError("git was asked")):
                self.assertEqual(plan_adrs.check(plan_naming(value), None, "a" * 40, "docs/adr"), ([], False))
            command, lint = self.both(self.plan(plan_naming(value)))
            self.assertEqual((command.returncode, command.stdout), (0, "plan_adrs: OK PLAN-SF-001.md\n"))
            self.assertEqual((lint.returncode, "plan_adrs:" in lint.stdout), (int(value != "none"), False))

    def test_the_worktree_is_never_read(self):
        path, adr = self.plan(plan_naming("ADR-0001, ADR-0002")), os.path.join(self.worktree, "docs", "adr")
        try:
            for name in ("0001-one.md", "0001-two.md"):  # deleted in the worktree, held by the commit
                os.remove(os.path.join(adr, name))
            with open(os.path.join(adr, "0002-new.md"), "w") as handle:  # in the worktree, not in the commit
                handle.write("# Not committed\n")
            want = FAULT % ("0002", "docs/adr", self.head()) + "\n"
            for done in self.both(path):
                self.assertEqual((done.returncode, done.stdout), (1, want))
        finally:
            self.project.git("checkout", "--", "docs/adr")
            os.remove(os.path.join(adr, "0002-new.md"))

    def test_the_folder_is_the_profiles_and_one_the_commit_does_not_hold_faults_every_name(self):
        path = self.plan(plan_naming("ADR-0001, ADR-0004"))
        for folder, missing in (("decisions", ["0001"]), ("nowhere", ["0001", "0004"])):
            with self.subTest(folder=folder), self.profile_of(profile_text(folder)):
                lines = "".join(FAULT % (number, folder, self.head()) + "\n" for number in missing)
                for done in self.both(path):
                    self.assertEqual((done.returncode, done.stdout), (1, lines))

    def test_no_folder_skips_the_check_with_a_note_only_when_a_name_is_given(self):
        with self.profile_of(profile_text("")):
            for tool in ("plan_adrs", "plan_lint"):
                for value, noted in (("ADR-0002", True), ("none", False)):
                    done = self.run_tool(CHECK if tool == "plan_adrs" else LINT, self.plan(plan_naming(value)))
                    want = "%s: OK PLAN-SF-001.md\n" % tool + ("%s: note: ADR check skipped, the profile names no ADR folder\n"
                                                               % tool if noted else "")
                    self.assertEqual((done.returncode, done.stdout, done.stderr), (0, want, ""))

    def test_only_the_front_matter_is_read(self):
        body = plan_naming("none").replace("Text.\n\n## 2.", "Text.\nadrs: ADR-0002\n\n## 2.", 1)
        command, lint = self.both(self.plan(body))
        self.assertEqual((command.returncode, command.stdout), (0, "plan_adrs: OK PLAN-SF-001.md\n"))
        self.assertNotIn("plan_adrs:", lint.stdout)
        done = self.run_tool(CHECK, self.plan("# No front matter\n\nadrs: ADR-0002\n", "bare.md"))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "plan_adrs: OK bare.md\n", ""))

    def test_the_adr_lines_follow_the_sources_lines_and_precede_the_notes(self):
        bad = plan_naming("ADR-0002").replace("revision: r1", "revision: x1")
        bad = bad.replace("owner 2026-01-02", "job build-it")
        with self.profile_of(profile_text(plain="off")):
            prefixes = [line.split(":")[0] for line in self.run_tool(LINT, self.plan(bad)).stdout.split("\n") if line]
            self.assertEqual((prefixes[0], prefixes[-1]), ("validate_plan", "plan_lint"))
            self.assertGreater(prefixes.index("plan_adrs"), len(prefixes) - 1 - prefixes[::-1].index("plan_sources"))
            done = self.run_tool(LINT, self.plan(plan_naming("ADR-0001")))
            self.assertEqual(done.returncode, 0)
            self.assertRegex(done.stdout, r"^plan_lint: OK PLAN-SF-001.md\nplan_lint: note: label check skipped")

    def test_no_git_exits_2_with_one_stderr_line_and_nothing_on_stdout(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        path = self.plan(plan_naming("ADR-0002"))
        for done in self.both(path, dict(git_env(self.project.user_home), PATH=empty)):
            self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
            self.assertEqual((len(done.stderr.splitlines()), "Traceback" in done.stderr), (1, False), done.stderr)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(plan_adrs.adr, "git", side_effect=plan_adrs.adr.Start("git was not found on PATH")), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):  # gone by the check's own call
            code = plan_lint.main(["plan_lint.py", path, self.worktree])
        self.assertEqual((code, out.getvalue()), (2, ""))
        self.assertEqual(len(err.getvalue().strip().split("\n")), 1, err.getvalue())


if __name__ == "__main__":
    unittest.main()
