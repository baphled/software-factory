"""Specs for owner_acts.py: one read-only list, the owner's acts then the agent's, from fixture folders."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import owner_acts  # noqa: E402

TOOL = os.path.join(HERE, "owner_acts.py")
NAME = "PLAN-SF-001-r1-feature-x.md"
DECISION = "Owner decision: %s\nOwner-only: %s\n"


def source():
    with open(os.path.join(HERE, "validate_plan.py"), "rb") as handle:
        return handle.read()


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="owner-acts-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans, self.attempts, self.jobs = (os.path.join(self.tmp, x) for x in ("plans", "attempts", "jobs"))
        for folder in (self.plans, self.attempts, self.jobs):
            os.makedirs(folder)

    def put(self, folder, name, text):
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(text if isinstance(text, bytes) else text.encode("utf-8"))

    def plan(self, name=NAME, verdict="ACCEPT", slug=None, text="a plan\n", indexed=False):
        """A plan file, an attempt naming it, and optionally an index row for it."""
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.put(self.plans, name, text)
        record = {"plan_ref": "local:/evidence/Knowledge/Plans/" + name, "plan_sha256": sha, "verdict": verdict}
        self.put(self.attempts, (slug or name) + "/plan-approval.json", json.dumps(record))
        if indexed:
            self.put(self.plans, "PLAN-INDEX.md", "| name | sha256 |\n| --- | --- |\n| `%s` | `%s` |\n" % (name, sha))

    def lines(self):
        return owner_acts.acts(self.plans, self.attempts, self.jobs, source())

    def tree(self):
        """Every file under the scratch folder: its path from it and its bytes."""
        found = {}
        for base, _, names in os.walk(self.tmp):
            for name in names:
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    found[os.path.relpath(path, self.tmp)] = handle.read()
        return found


class ListTest(Scratch):
    def test_no_acts_prints_nothing_for_the_owner(self):
        self.assertEqual(self.lines(), ["nothing for the owner"])

    def test_an_accepted_plan_with_no_index_row_is_listed_and_an_indexed_one_is_not(self):
        self.plan()
        self.plan("PLAN-SF-002-r1-feature-y.md", indexed=True)
        self.assertEqual(self.lines(), ["agent: plan: " + NAME])

    def test_a_malformed_record_does_not_abort_the_list(self):
        self.plan()
        for bad in ('{"plan_ref":"x.md","plan_sha256":["a"],"verdict":"ACCEPT"}', "[" * 100000,
                    '{"plan_ref":"a\\u0000b.md","plan_sha256":"0","verdict":"ACCEPT"}'):
            self.put(self.plans, "x.md", "x\n")
            self.put(self.attempts, "bad/plan-approval.json", bad)
            self.assertEqual(self.lines(), ["agent: plan: " + NAME])

    def test_control_characters_in_a_question_are_not_printed(self):
        self.put(self.jobs, "job-1/decide.md", DECISION % ("ok\x1b[31m red", "release"))
        self.assertNotIn("\x1b", "".join(self.lines()))

    def test_a_rejected_plan_a_changed_file_and_a_superseded_revision_are_not_listed(self):
        self.plan(verdict="REVISE")
        self.plan("PLAN-SF-002-r1-feature-y.md")
        self.put(self.plans, "PLAN-SF-002-r1-feature-y.md", "other bytes\n")
        self.plan("PLAN-SF-003-r1-feature-z.md")
        self.put(self.plans, "PLAN-SF-003-r2-feature-z.md", "later\n")
        self.assertEqual(self.lines(), ["nothing for the owner"])

    def test_a_changed_validator_prints_one_command_naming_every_plan(self):
        self.put(self.plans, "validate_plan.py", source() + b"# changed\n")
        self.plan()
        self.plan("PLAN-SF-002-r1-feature-y.md")
        found = [x for x in self.lines() if x.startswith("agent: validator: ")]
        self.assertEqual(len(found), 1)
        for name in (NAME, "PLAN-SF-002-r1-feature-y.md"):
            self.assertIn(os.path.join(self.plans, name), found[0])
            self.assertIn("--review %s=" % name, found[0])
        self.assertTrue(found[0].endswith("--ack-validator"))

    def test_the_installed_validator_with_its_constants_and_as_written_filled_is_not_a_change(self):
        filled = source().replace(b"\nAS_WRITTEN = ()\n", b"\nAS_WRITTEN = ('abc',)\n")
        for name in (b"PLAN", b"PACKET", b"SECTION"):
            filled = filled.replace(b"\n" + name + b" = None\n", b"\n" + name + b" = 'X'\n")
        self.put(self.plans, "validate_plan.py", filled)
        self.assertEqual(self.lines(), ["nothing for the owner"])

    def test_a_job_waiting_for_the_owner_and_a_key_are_listed_apart_and_an_answered_one_is_not(self):
        self.put(self.jobs, "j1/decide.md", DECISION % ("Which login to use?", "login"))
        self.put(self.jobs, "j2/decide.md", DECISION % ("Set release.auto to true?", "owner-reserved"))
        self.put(self.jobs, "j3/decide.md", DECISION % ("Done already?", "scope") + "Owner's answer: yes\n")
        self.assertEqual(self.lines(), ["job: j1: login: Which login to use?", "key: j2: Set release.auto to true?"])

    def test_each_unreadable_folder_raises(self):
        for folder in (self.plans, self.attempts, self.jobs):
            shutil.rmtree(folder)
            self.assertRaises(owner_acts.Unreadable, self.lines)
            os.makedirs(folder)

    def test_a_changed_validator_with_no_plan_names_the_placeholder(self):
        self.put(self.plans, "validate_plan.py", source() + b"# changed\n")
        self.assertIn("/PLAN --review PLAN=REVIEWER_SESSION --author PLAN=AUTHOR_SESSION --ack-validator", self.lines()[0])

    def test_installs_are_agent_lines_after_the_owner_acts(self):
        self.put(self.jobs, "j1/decide.md", DECISION % ("Which login to use?", "login"))
        self.put(self.jobs, "j2/decide.md", DECISION % ("Set release.auto to true?", "owner-reserved"))
        self.plan()
        self.plan("PLAN-SF-002-r1-feature-y.md")
        self.put(self.plans, "validate_plan.py", source() + b"# changed\n")
        lines = self.lines()
        self.assertEqual(lines[:4], ["job: j1: login: Which login to use?", "key: j2: Set release.auto to true?",
                                     "agent: plan: " + NAME, "agent: plan: PLAN-SF-002-r1-feature-y.md"])
        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[4].startswith(
            "agent: validator: this checkout's validate_plan.py differs from the installed one; run: "))


class CommandTest(Scratch):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", TOOL, *args], capture_output=True, text=True, check=False)

    def test_three_bare_folders_print_the_list_and_exit_0(self):
        run = self.run_tool(self.plans, self.attempts, self.jobs)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, "nothing for the owner\n", ""))

    def test_an_unreadable_folder_is_exit_2_and_a_wrong_usage_too(self):
        missing = os.path.join(self.tmp, "missing")
        for args in ((missing, self.attempts, self.jobs), (self.plans, missing, self.jobs), (self.plans, self.attempts, missing)):
            run = self.run_tool(*args)
            self.assertEqual((run.returncode, run.stdout), (2, ""))
            self.assertIn("owner_acts: cannot list", run.stderr)
        for args in ((), ("one",), ("--bogus", "a")):
            run = self.run_tool(*args)
            self.assertEqual((run.returncode, run.stdout), (2, ""), args)
            self.assertIn("usage: owner_acts.py", run.stderr)

    def test_worktree_mode_reads_the_profile_of_head_with_no_home_and_prints_the_list(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo)
        with open(os.path.join(HERE, "testdata", "blank-profile.toml"), encoding="utf-8") as handle:
            text = handle.read()
        text = re.sub(r'(?m)^root = .*$', 'root = "%s"' % self.tmp, text, count=1)
        text = re.sub(r'(?m)^tree = .*$', 'tree = "tree"', text, count=1)
        with open(os.path.join(repo, "factory.toml"), "w", encoding="utf-8") as handle:
            handle.write(text)
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
            subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)
        os.makedirs(os.path.join(self.tmp, "tree", "Knowledge", "Plans"))
        os.makedirs(os.path.join(self.tmp, "tree", "Metadata", "attempts"))
        env = {"PATH": os.environ["PATH"], "HOME": self.tmp}  # no FACTORY_HOME: a home-reading load would refuse
        run = subprocess.run([sys.executable, "-I", "-B", TOOL, "--worktree", repo, "--jobs", self.jobs],
                             capture_output=True, text=True, check=False, env=env)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, "nothing for the owner\n", ""))

    def test_a_tab_or_newline_in_a_plan_name_prints_one_line(self):
        self.plan("PLAN-SF-001\tr1-feature-x\n.md")
        self.put(self.plans, "validate_plan.py", source() + b"# changed\n")
        for line in self.lines():
            self.assertNotIn("\t", line)
            self.assertNotIn("\n", line)
        run = self.run_tool(self.plans, self.attempts, self.jobs)
        self.assertEqual((run.returncode, run.stdout.splitlines()[0], len(run.stdout.splitlines())),
                         (0, "agent: plan: PLAN-SF-001 r1-feature-x .md", 2))
        self.assertTrue(run.stdout.splitlines()[1].startswith("agent: validator: "))

    def test_the_list_writes_nothing(self):
        self.plan()
        self.put(self.jobs, "j1/decide.md", DECISION % ("Which login to use?", "login"))
        self.put(self.plans, "validate_plan.py", source() + b"# changed\n")
        before = self.tree()
        run = self.run_tool(self.plans, self.attempts, self.jobs)
        self.assertEqual((run.returncode, len(run.stdout.splitlines())), (0, 3))
        self.assertEqual(self.tree(), before)


if __name__ == "__main__":
    unittest.main()
