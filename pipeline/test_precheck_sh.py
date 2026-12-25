"""precheck.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and one failing gate, on the stub harness in test_support.py. Nothing
reaches GitHub, the real ~/.cache or a real evidence folder. A change to precheck.sh changes these records on purpose.

What the fixture gives it: `wt-ship`, a worktree with one edited file and one new page uncommitted on `feature/x`,
and the base it is measured from, the fixture's `next`. The gates are stubs: `make` answers, the linter prints
`0 issues.`, the project's own scripts under `scripts/` are stand-ins that log through the `python3` wrapper.

The project in code (jobs project-agnostic and scripts-run-profile): precheck.sh reads the scratch folder and the
gates from the worktree's profile (the six lines after its own in each record: `profile.py env`, then the loader's
git calls); gates.py runs the profile's `precheck` gates. The fixture project is the example of
`testdata/example-profile.toml`, which the harness installs as its profile (test_support.py), and its gates are the
first project's. Against the records of 7 December two things differ, both the runner's: the security header no
longer names the report's folder, and the linter, a `bash -c` gate, logs the bash wrapper's line before its own.
"""
import os
import shutil
import unittest
from unittest import mock

import test_support
from test_support import HarnessTest, record
from test_ship_sh import LOOKUP

LINT_CONTRACT = ('bash -c c=$(mktemp -d) && python3 -B scripts/base_checkers.py config --base "$0" --dest "$c/g.yml" '
                 '&& GOTOOLCHAIN=go$(sed -n "s/^go //p" go.mod) "$1" run --config "$c/g.yml" --new-from-rev="$0" '
                 '--whole-files; r=$?; rm -rf "$c"; exit $r NEXT ~/.cache/example-pipeline/bin/golangci-lint')

# The linter gate is a `bash -c` script of the profile, so the bash wrapper logs its own line before the linter's.
LINT = ('bash -c GOTOOLCHAIN=go$(sed -n \'s/^go //p\' go.mod) "$0" run ./... '
        '~/.cache/example-pipeline/bin/golangci-lint')

NORMAL = record("""\
exit 0
--- stdout
== security (reported, not required)
New findings: 0
== code-contract
check-code-contract: ok
== test-contract
check-test-contract: ok
== lint
0 issues.
== lint-contract
0 issues.
--- stderr
--- trace
precheck.sh ~/Projects/example.git/wt-ship NEXT
@LOOKUP@
git -C ~/Projects/example.git/wt-ship worktree add -q --detach ~/.cache/example-scratch/precheck.XXXXXX/wt HEAD
git -C ~/Projects/example.git/wt-ship diff HEAD --binary
git -C ~/Projects/example.git/wt-ship ls-files --others --exclude-standard -z
git apply --index ~/.cache/example-scratch/precheck.XXXXXX/work.patch
git add -A
git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q -m precheck
timeout 480 python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/precheck.XXXXXX/sec
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/precheck.XXXXXX/sec
make -s check-code-contract BASE_SHA=NEXT
make -s check-test-contract BASE_SHA=NEXT
@LINT@
golangci-lint run ./... (GOTOOLCHAIN=go1.23.0)
@LINT_CONTRACT@
python3 -B scripts/base_checkers.py config --base NEXT --dest ~/tmp/tmp.XXXXXX/g.yml
golangci-lint run --config ~/tmp/tmp.XXXXXX/g.yml --new-from-rev=NEXT --whole-files (GOTOOLCHAIN=go1.23.0)
git -C ~/Projects/example.git/wt-ship worktree remove --force ~/.cache/example-scratch/precheck.XXXXXX/wt
""", LOOKUP="\n".join(LOOKUP), LINT_CONTRACT=LINT_CONTRACT, LINT=LINT)

GATE_FAILS = record("""\
exit 1
--- stdout
== security (reported, not required)
New findings: 0
== code-contract
check-code-contract: ok
== test-contract
check-test-contract: FAIL (stub)
FAILED (exit 2)
== lint
0 issues.
== lint-contract
0 issues.
--- stderr
--- trace
precheck.sh ~/Projects/example.git/wt-ship NEXT
@LOOKUP@
git -C ~/Projects/example.git/wt-ship worktree add -q --detach ~/.cache/example-scratch/precheck.XXXXXX/wt HEAD
git -C ~/Projects/example.git/wt-ship diff HEAD --binary
git -C ~/Projects/example.git/wt-ship ls-files --others --exclude-standard -z
git apply --index ~/.cache/example-scratch/precheck.XXXXXX/work.patch
git add -A
git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q -m precheck
timeout 480 python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/precheck.XXXXXX/sec
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/precheck.XXXXXX/sec
make -s check-code-contract BASE_SHA=NEXT
make -s check-test-contract BASE_SHA=NEXT
@LINT@
golangci-lint run ./... (GOTOOLCHAIN=go1.23.0)
@LINT_CONTRACT@
python3 -B scripts/base_checkers.py config --base NEXT --dest ~/tmp/tmp.XXXXXX/g.yml
golangci-lint run --config ~/tmp/tmp.XXXXXX/g.yml --new-from-rev=NEXT --whole-files (GOTOOLCHAIN=go1.23.0)
git -C ~/Projects/example.git/wt-ship worktree remove --force ~/.cache/example-scratch/precheck.XXXXXX/wt
""", LOOKUP="\n".join(LOOKUP), LINT_CONTRACT=LINT_CONTRACT, LINT=LINT)


class PrecheckTest(HarnessTest):
    def precheck(self, **extra):
        return self.h.run("precheck.sh", self.h.wt, self.h.next_sha, **extra)

    def test_normal_case_runs_every_gate_and_exits_zero(self):
        run = self.precheck()
        self.assertEqual(run.pin(), NORMAL)
        # The worktree and its branch are untouched: the commit went into a throwaway worktree, since removed.
        status = self.h.git(self.h.wt, "status", "--porcelain").splitlines()
        self.assertEqual(([line.split()[-1] for line in status], self.h.git(self.h.wt, "rev-parse", "HEAD")),
                         (["README.md", "docs/NEW.md"], self.h.next_sha))

    def test_one_failing_gate_is_named_and_the_rest_still_run(self):
        self.assertEqual(self.precheck(STUB_FAIL="make:check-test-contract").pin(), GATE_FAILS)

    NOTE = ["== icm-architect skill (reported, not required)",
            "not set: set icm.skill_dir and track <folder>/icm-architect/SKILL.md"]

    def without_skill_dir(self):
        """The fixture project's own profile with `icm.skill_dir` emptied, installed as the project's profile."""
        original = test_support.fixture_text
        with mock.patch.object(test_support, "fixture_text",
                               lambda name: original(name).replace('skill_dir = ".agents/skills"', 'skill_dir = ""')):
            self.h.use_profile()

    def test_a_project_that_sets_no_skill_folder_is_told_and_the_exit_is_unchanged(self):
        self.without_skill_dir()
        run = self.precheck()
        self.assertEqual((run.code, run.stdout.splitlines()[-2:]), (0, self.NOTE))

    def test_the_note_is_added_after_a_failing_gate_and_the_exit_stays_1(self):
        self.without_skill_dir()
        run = self.precheck(STUB_FAIL="make:check-test-contract")
        self.assertEqual((run.code, run.stdout.splitlines()[-2:]), (1, self.NOTE))

    def test_a_project_that_sets_the_folder_gets_no_note(self):
        self.assertNotIn("skill", self.precheck().stdout)

    def with_store_check(self):
        """The fixture project's own profile with `docs.evidence_check` on, and a plan page that breaks the rules."""
        original = test_support.fixture_text
        with mock.patch.object(test_support, "fixture_text",
                               lambda name: original(name).replace("columns = 120", "columns = 120\nevidence_check = true")):
            self.h.use_profile()

    def put_plan(self):
        folder = os.path.join(self.h.tree, "Knowledge", "Plans")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "PLAN-X-001-r1-a.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nscope: a: b\n---\n")

    def test_key_on_a_bad_page_is_a_notice_and_the_exit_is_unchanged(self):
        self.with_store_check()
        self.put_plan()
        for fail, code in (("", 0), ("make:check-test-contract", 1)):
            run = self.precheck(STUB_FAIL=fail) if fail else self.precheck()
            notices = [line for line in run.stdout.splitlines() if line.startswith("notice: ")]
            self.assertEqual(run.code, code)
            self.assertTrue([line for line in notices if "PLAN-X-001-r1-a.md:" in line], run.stdout)

    def test_key_on_with_no_evidence_tree_is_a_notice_not_a_failure(self):
        self.with_store_check()
        shutil.rmtree(self.h.tree, ignore_errors=True)
        run = self.precheck()
        self.assertEqual(run.code, 0)
        self.assertIn("notice: store check cannot run", run.stdout)

    def test_key_on_a_knowledge_page_without_front_matter_is_a_notice(self):
        self.with_store_check()
        self.h._write("evidence/example/documentation-rules.md", "### Job folder files\n\n- `decide.md`\n\n"
                      "### Script-written pages\n\n- `Knowledge/Decisions/register.md`\n")  # both lists: no notice
        self.h._write("evidence/example/Knowledge/Epics/an-epic.md", "# An epic\n")
        run = self.precheck()
        self.assertEqual(run.code, 0)
        page = os.path.relpath(os.path.join(self.h.tree, "Knowledge", "Epics", "an-epic.md"), self.h.home)
        self.assertIn("notice: ~/%s:1: no front matter: start with a --- block holding status and created" % page,
                      run.stdout.splitlines())  # a run's stdout prints the temporary home as ~

    def test_key_off_prints_no_notice(self):
        self.put_plan()
        self.assertNotIn("notice:", self.precheck().stdout)


if __name__ == "__main__":
    unittest.main()
