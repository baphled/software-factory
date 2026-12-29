"""plan_adrs.py and plan_lint.py as commands on one scratch project whose committed profile names `docs/adr` and
carries the ADR gate. Its commit holds in `docs/adr`: two files numbered 0001, a link 0002-link.md, a sub-folder
0003-sub.md/, template.md and README.md; `decisions/` holds 0004-four.md. Run as
`python3 -B -m unittest discover -s pipeline -p 'test_plan_adrs.py'`."""
import io
import json
import os
import pathlib
import shutil
import signal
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
HELD = "plan_adrs: adrs names ADR-%s, which %s holds as %s: only a design review's ACCEPT makes it count"
CLAIM = "plan_adrs: adrs names ADR-%s, which %s of %s all claim: keep one number per ADR"
OK, NOTE = "TOOL: OK PLAN-SF-001.md", "TOOL: note: ADR check skipped, the profile names no ADR folder"
OTHER_FORM = ("ADR-0002/../x", "ADR-0002\x01", "-ADR-0002", "ADR-0002 ")  # the validator's own line refuses each


def profile_text(folder="docs/adr", plain=None):
    """The fixture's profile naming FOLDER as its ADR folder, plain names set to PLAIN when given."""
    text = set_key(set_key(blank_text(), "admission", "policy", "admission-policy.json"),
                   "checks", "label_kinds", "feature fix").replace("gates = []", "gates = [%s]" % GATE)
    text = set_key(text, "adr", "dir", folder)
    return text if plain is None else text.replace("[checks]\n", '[checks]\nplain_names = "%s"\n' % plain, 1)


def adr_file(number, status="accepted", head=""):
    """A store file's text: front matter claiming ADR-NUMBER with STATUS (none when empty) and HEAD, then a body."""
    return "---\nadr: ADR-%s\n%s%s---\n# x\n" % (number, "status: %s\n" % status if status else "", head)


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

    @contextmanager
    def store(self, files=None):
        """The store folder beside the plans folder, holding FILES (name: text or bytes); gone afterwards."""
        path = os.path.join(self.project.tmp, "evidence", "Knowledge", "ADRs")
        os.makedirs(path)
        try:
            for name, data in (files or {}).items():
                pathlib.Path(path, name).write_bytes(data if isinstance(data, bytes) else data.encode())
            yield path
        finally:
            if os.path.isdir(path):
                os.chmod(path, 0o755)
                shutil.rmtree(path)
            else:
                os.remove(path)

    def snapshot(self, store):
        """What no run may change: the plans' state and the name and bytes of every file of STORE."""
        files = [path for path in pathlib.Path(store).glob("*") if path.is_file()]
        return self.state(), sorted((path.name, path.read_bytes()) for path in files)

    def expect(self, path, code, lines):
        """Both tools exit CODE with stdout LINES (TOOL for the tool); at 2 stdout is empty, stderr one line."""
        for done, tool in zip(self.both(path), ("plan_adrs", "plan_lint")):
            if code == 2:
                self.assertEqual((done.returncode, done.stdout, len(done.stderr.splitlines())), (2, "", 1), done.stderr)
                self.assertNotIn("Traceback", done.stderr)
            else:
                self.assertEqual((done.returncode, done.stderr), (code, ""), done.stdout)
                self.assertEqual(done.stdout, "".join(line.replace("TOOL", tool) + "\n" for line in lines))

    def test_a_name_the_store_holds_as_accepted_counts_and_the_check_changes_nothing(self):
        files = {"0009-x.md": adr_file("0009"), "0010-y.md": adr_file("0010", "Accepted")}
        with self.store(files) as store:
            path = self.plan(plan_naming("ADR-0001, ADR-0009, ADR-0010"))
            before = self.snapshot(store)
            self.expect(path, 0, [OK])
            self.assertEqual(self.snapshot(store), before)
            with self.profile_of(profile_text("")):
                self.expect(self.plan(plan_naming("ADR-0009, ADR-0010")), 0, [OK])  # no note line
            text, commit = plan_naming("ADR-0002, ADR-0009"), self.project.git("rev-parse", "HEAD")
            self.assertEqual(plan_adrs.check(text, self.worktree, commit, "docs/adr", store=None)[0],
                             [FAULT % (number, "docs/adr", commit[:12]) for number in ("0002", "0009")])

    def test_a_name_the_store_holds_otherwise_is_refused_in_the_order_of_the_adrs_line(self):
        for status, shown in (("proposed", "proposed"), ("Proposed", "proposed"), ("rejected", "rejected"),
                              ("", "no status"), ("ac\x07cepted", "ac?cepted")):
            files = {"0009-x.md": adr_file("0009", status), "0008-y.md": adr_file("0008", "proposed"),
                     "0010-z.md": adr_file("0010")}
            with self.subTest(status=status), self.store(files) as store:
                lines = [HELD % ("0009", store, shown), HELD % ("0008", store, "proposed"),
                         FAULT % ("0002", "docs/adr", self.head())]
                self.expect(self.plan(plan_naming("ADR-0009, ADR-0010, ADR-0008, ADR-0002, ADR-0009")), 1, lines)
                with self.profile_of(profile_text("")):
                    self.expect(self.plan(plan_naming("ADR-0009, ADR-0010, ADR-0008")), 1, lines[:2])

    def test_files_claiming_one_number_are_named_in_sorted_order_and_a_name_no_file_claims_keeps_the_skip(self):
        for names, shown in ((["0009-b.md", "0009-a.md"], "0009-a.md and 0009-b.md"),
                             (["0009-c.md", "0009-a\x01.md", "0009-b.md"], "0009-a?.md, 0009-b.md and 0009-c.md")):
            with self.subTest(names=names), self.store({name: adr_file("0009") for name in names}) as store:
                self.expect(self.plan(plan_naming("ADR-0009")), 1, [CLAIM % ("0009", shown, store)])
                with self.profile_of(profile_text("")):
                    self.expect(self.plan(plan_naming("ADR-0009, ADR-0005")), 1, [CLAIM % ("0009", shown, store), NOTE])
        with self.profile_of(profile_text("")):
            for files in ({}, {"0001-x.md": adr_file("0001")}):  # an empty store is as an absent one
                with self.store(files):
                    self.expect(self.plan(plan_naming("ADR-0005")), 0, [OK, NOTE])
            with self.store({"0009-x.md": adr_file("0009", "proposed")}) as store:
                self.expect(self.plan(plan_naming("ADR-0005, ADR-0009")), 1, [HELD % ("0009", store, "proposed"), NOTE])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_a_link_a_body_line_a_sub_folder_a_pipe_and_a_file_with_no_front_matter_claim_nothing(self):
        files = {"target.txt": adr_file("0009"), "0007-bare.md": "# ADR-0007\nadr: ADR-0007\nstatus: accepted\n",
                 "0008-body.md": adr_file("0008") + "adr: ADR-0009\nstatus: accepted\n"}
        with self.store(files) as store:
            os.symlink("target.txt", os.path.join(store, "0009-link.md"))
            os.mkdir(os.path.join(store, "0009-x.md"))
            os.mkfifo(os.path.join(store, "0009-y.md"))
            old, head = signal.signal(signal.SIGALRM, lambda *_: self.fail("a pipe was opened")), self.head()
            signal.alarm(10)
            try:
                self.expect(self.plan(plan_naming("ADR-0007, ADR-0008, ADR-0009")), 1,
                            [FAULT % (number, "docs/adr", head) for number in ("0007", "0009")])
                with self.profile_of(profile_text("")):
                    self.expect(self.plan(plan_naming("ADR-0008, ADR-0009")), 0, [OK, NOTE])
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, old)

    def test_a_front_matter_with_two_adr_or_two_status_lines_is_exit_2_naming_the_file(self):
        for head in ("status: accepted\n", "adr: ADR-0009\n"):
            with self.subTest(head=head), self.store({"0009-dup.md": adr_file("0009", head=head)}):
                path = self.plan(plan_naming("ADR-0009"))
                self.expect(path, 2, [])
                self.assertTrue(all("0009-dup.md" in done.stderr for done in self.both(path)))

    def test_a_store_that_cannot_be_read_is_exit_2_for_a_store_only_name_and_never_a_partial_list(self):
        for kind in ("file", "mode 000", "a bad byte"):
            if kind == "mode 000" and os.geteuid() == 0:  # root lists any folder
                continue
            files = {"0009-x.md": adr_file("0009"), "0008-y.md": b"---\nadr: ADR-0008\n---\n\xff"}
            with self.subTest(kind=kind), self.store(files if kind == "a bad byte" else {}) as store:
                if kind == "file":
                    os.rmdir(store)
                    pathlib.Path(store).write_text("not a folder\n")
                elif kind == "mode 000":
                    os.chmod(store, 0)
                self.expect(self.plan(plan_naming("ADR-0009")), 2, [])
                path = self.plan(plan_naming("ADR-0001, ADR-0009"))
                before = self.snapshot(store) if kind == "a bad byte" else None
                self.expect(path, 2, [])
                if kind == "a bad byte":  # the name the repository holds never reads the store
                    self.assertEqual(self.snapshot(store), before)
                    self.expect(self.plan(plan_naming("ADR-0001")), 0, [OK])


if __name__ == "__main__":
    unittest.main()
