"""A second project, with other gates, commands, branches, remote, check names and log patterns, runs through the
same scripts: what each script runs is the profile's (testdata/second-profile.toml) and nothing else (job
scripts-run-profile, boundary gap F1).

The first project's values are the example profile's, and the records of the pipeline/test_*_sh.py specs hold them
byte for byte (what changed in them is explained in the job's change.md). Here the fixture repository is a Python
service: its integration branch is `trunk` on the remote `upstream`, its gates and commands are stand-ins under
`tools/` (committed to the fixture's first commit), its required checks are `ci/unit` and `ci/lint & format`. Every
spec asserts what the trace shows: the commands the profile names ran, in the profile's order and with its words, and
none of the first project's (`make`, `golangci-lint`, `security_gate.py`, `npm`, `origin`, `next`) ran.
"""
import json
import os
import unittest

import test_support
from test_support import Harness, HarnessTest

SECOND = "second-profile.toml"
TOOLS = {
    "tools/check_message.py": 'import argparse, os, sys\nif os.environ.get("MESSAGE_FAILS"):\n    print("message-check: bad")\n'
                              '    sys.exit(3)\np = argparse.ArgumentParser()\np.add_argument("--base")\n'
                              'p.add_argument("--message")\np.parse_args()\nprint("message-check: ok")\n',
    "tools/run_unit.py": 'import argparse, os, sys\np = argparse.ArgumentParser()\np.add_argument("--base")\n'
                         'p.add_argument("--quick", action="store_true")\np.parse_args()\n'
                         'print("unit: 12 passed")\nif os.environ.get("UNIT_FAILS"):\n'
                         '    print("unit: 1 failed")\n    sys.exit(3)\n',
    "tools/typecheck.py": 'import os\nif os.environ.get("SHOW_MODULES"):\n    print("error: node_modules is there: %s" % os.path.lexists("node_modules"))\n'
                          'print("error: model.py:3 a type")\nprint("fine")\n',
    "tools/audit.py": 'import argparse\np = argparse.ArgumentParser()\np.add_argument("--out")\n'
                      'args = p.parse_args()\nopen(args.out, "x").write("report\\n")\nprint("FINDINGS: 0")\n',
    "tools/lock_check.py": 'print("lock ok")\n',
    "tools/commit.sh": '#!/bin/bash\ngit -c commit.gpgsign=false commit -q -F "$1" && '
                       'echo "second-commit: $(head -1 "$1")"\necho "unrelated noise"\n',
    "tools/land.sh": '#!/bin/bash\ntouch "$STUB_STATE/merged"\necho "landed $*"\n',
}
FIRST_WORDS = ("make", "npm", "QA-Engineer", "router/review", "gosec", "copilot", "origin", "next", "origin/next")  # whole words of a trace line
FIRST_PARTS = ("golangci", "security_gate", "scripts/", "ci-next", "origin ")  # parts of one
CHECKS_FIRST = "Lint & Format\tpending\nTest (ubuntu-latest)\tpending\nBuild\tpending\nci/unit\tpass\nci/lint & format\tpass\n"


class Second(Harness):
    INTEGRATION = "trunk"
    REMOTE = "upstream"
    SEED = TOOLS

    def use_profile(self, name=None):
        return super().use_profile(name or SECOND)


class SecondTest(HarnessTest):
    def setUp(self):
        self.h = Second()
        self.addCleanup(self.h.cleanup)

    def commands(self, run):
        """The trace without the loader's own git calls (each helper that reads a project makes them)."""
        loader = ("python3 -I ", "git -C ~/Projects/example.git")
        return [line for line in run.trace if not line.startswith(loader)]

    def assertRan(self, run, expected):
        """The expected lines, in order, as a subsequence of the commands; and none of the first project's."""
        lines = iter(self.commands(run))
        missing = [line for line in expected if line not in lines]
        self.assertEqual(missing, [], "\n".join(self.commands(run)))
        for line in self.commands(run):
            self.assertEqual(({word for word in line.split() if word in FIRST_WORDS},
                              [part for part in FIRST_PARTS if part in line]), (set(), []), line)

    def ship(self, **extra):
        return self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", **extra)


class ShipTest(SecondTest):
    def test_the_profile_s_remote_branch_gates_commands_and_checks_run_in_its_order(self):
        run = self.ship()
        self.assertEqual(run.code, 0, run.pin())
        self.assertRan(run, [
            "ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi",
            "git fetch -q upstream trunk", "git rev-parse upstream/trunk",
            "next_red.sh NEXT second/service SECOND_REPAIR_TRUNK",
            "gh api repos/second/service/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50",
            "python3 -B tools/check_message.py --base NEXT --message ~/msg.txt",
            "bash tools/commit.sh ~/msg.txt ~/evidence/example/Metadata/attempts/fixture-packet/admission.json",
            "python3 -B tools/run_unit.py --base NEXT",
            "python3 -B tools/typecheck.py",
            "timeout 90 python3 -B tools/audit.py --out ~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report",
            "python3 -B tools/audit.py --out ~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report",
            "git push -u upstream feature/x", "git ls-remote upstream refs/heads/feature/x"])

    def test_what_the_gates_print_is_what_their_fields_let_through(self):
        run = self.ship()
        lines = [line for line in run.stdout.split("HEAD=")[0].splitlines()
                 if not line.startswith(("docs_precheck", "pending record", "record:"))]
        self.assertEqual(lines, ["Plain labels OK: test: ship the fixture", "message-check: ok",
                                 "second-commit: test: ship the fixture", "unit: 12 passed",
                                 "error: model.py:3 a type", "FINDINGS: 0",
                                 " * [new branch]      feature/x -> feature/x"], run.pin())

    def test_a_gate_whose_paths_did_not_change_is_not_run_and_one_whose_paths_changed_is(self):
        quiet = self.ship()
        other = Second()  # a repository of its own: this push has no force, so the first run's branch would refuse it
        self.addCleanup(other.cleanup)
        other._write("Projects/example.git/wt-ship/requirements.txt", "requests\n")
        loud = other.run("ship.sh", other.wt, test_support.SLUG, other.message, "Pi")
        self.assertEqual(([line for line in quiet.trace if "lock_check" in line], loud.code,
                          [line for line in loud.trace if "lock_check" in line]),
                         ([], 0, ["python3 -B tools/lock_check.py"]), loud.pin())

    def test_a_nearly_full_disk_runs_the_profile_s_free_disk_command_and_not_the_first_project_s(self):
        test_support.write_executable(os.path.join(self.h.home, "bin", "df"), "#!/bin/bash\necho Avail\necho 1000\n")
        run = self.ship()
        self.assertEqual((run.code, run.stderr.splitlines()[0], "cache cleared" in run.stdout,
                          [line for line in run.trace if line.startswith("go ")]),
                         (0, "ship: under 5 GB free on %s; running the profile's free_disk command" % "~", True, []),
                         run.pin())
        self.assertRan(run, ["python3 -c print('cache cleared')"])

    def test_a_failing_blocking_pre_commit_gate_stops_ship_before_the_commit(self):
        before = self.h.git(self.h.wt, "rev-parse", "HEAD")
        run = self.ship(MESSAGE_FAILS="1")
        self.assertEqual((run.code, self.h.git(self.h.wt, "rev-parse", "HEAD"), run.stderr.splitlines()[-1],
                          [line for line in run.trace if "commit.sh" in line or line.startswith("git push")]),
                         (1, before, "ship: a gate failed: nothing committed", []), run.pin())

    def test_a_failing_blocking_gate_stops_the_push_and_the_later_gates(self):
        run = self.ship(UNIT_FAILS="1")
        self.assertEqual((run.code, run.stderr), (1, "gate unit failed (exit 3)\nship: a gate failed; not pushing\n"),
                         run.pin())
        self.assertEqual([line for line in run.trace if line.startswith(("git push", "timeout", "python3 -B tools/types"))],
                         [])

    def test_a_red_integration_branch_is_read_from_the_profile_s_workflow_and_job_prefix(self):
        runs = ('{"workflow_runs": [{"id": 9, "path": ".github/workflows/trunk.yml", '
                '"created_at": "2026-12-01T19:00:00Z", "html_url": "https://github.com/second/service/actions/runs/9"}]}')
        jobs = '{"jobs": [{"name": "Unit (linux)", "conclusion": "failure"}]}'
        run = self.ship(GH_RUNS=runs, GH_JOBS=jobs)
        self.assertEqual((run.code, run.stdout, run.stderr), (1, "Plain labels OK: test: ship the fixture\n", (
            "TRUNK IS RED at NEXT (https://github.com/second/service/actions/runs/9):\n  Unit (linux): failure\n"
            "Repair trunk in its own PR first; ship that PR with "
            "SECOND_REPAIR_TRUNK=https://github.com/second/service/actions/runs/9.\n"
            "ship: trunk is red; not starting new work (see above)\n")), run.pin())

    def test_the_first_project_s_workflow_and_job_names_are_not_red_here(self):
        runs = ('{"workflow_runs": [{"id": 9, "path": ".github/workflows/ci-next.yml", '
                '"created_at": "2026-12-01T19:00:00Z", "html_url": "u"}]}')
        run = self.ship(GH_RUNS=runs, GH_JOBS='{"jobs": [{"name": "Test (macos)", "conclusion": "failure"}]}')
        self.assertEqual(run.code, 0, run.pin())

    def test_a_push_refused_by_the_remote_prints_the_profile_s_filtered_lines_and_fails(self):
        self.h.reject_pushes()
        run = self.ship()
        self.assertEqual((run.code, "rejected" in run.stdout, run.stderr.startswith("push failed (exit 1)")),
                         (1, True, True), run.pin())


class PrecheckTest(SecondTest):
    def test_the_precheck_gates_of_the_profile_run_each_under_its_name(self):
        run = self.h.run("precheck.sh", self.h.wt, self.h.next_sha)
        self.assertEqual((run.code, run.stdout), (0, (
            "== unit\nunit: 12 passed\n== types (reported, not required)\nerror: model.py:3 a type\n"
            "== audit-report (reported, not required)\nFINDINGS: 0\n"
            "== icm-architect skill (reported, not required)\n"
            "not set: set icm.skill_dir and track <folder>/icm-architect/SKILL.md\n")), run.pin())
        self.assertRan(run, ["python3 -B tools/run_unit.py --base NEXT --quick", "python3 -B tools/typecheck.py",
                             "python3 -B tools/audit.py --out ~/.cache/example-scratch/precheck.XXXXXX/sec"])

    def test_a_failing_blocking_gate_is_named_and_the_rest_still_run(self):
        run = self.h.run("precheck.sh", self.h.wt, self.h.next_sha, UNIT_FAILS="1")
        self.assertEqual((run.code, run.stdout.splitlines()[:4], "== audit-report (reported, not required)" in run.stdout),
                         (1, ["== unit", "unit: 12 passed", "unit: 1 failed", "FAILED (exit 3)"], True), run.pin())


    def test_a_dependency_folder_of_the_worktree_is_not_linked_in_when_the_profile_has_no_gate_for_it(self):
        self.h._write("Projects/example.git/wt-ship/.gitignore", "node_modules/\n")
        self.h._write("Projects/example.git/wt-ship/node_modules/pkg/index.js", "x\n")
        run = self.h.run("precheck.sh", self.h.wt, self.h.next_sha, SHOW_MODULES="1")
        self.assertEqual(("node_modules is there: False" in run.stdout, "node_modules is there: True" in run.stdout),
                         (True, False), run.pin())


class WaitMergeTest(SecondTest):
    def wait(self, checks, iters="3"):
        return self.h.run("wait-merge.sh", self.h.wt, "7", GH_CHECKS=checks, WAIT_MERGE_POLL="0",
                          WAIT_MERGE_ITERS=iters)

    def test_the_profile_s_required_checks_gate_and_its_merge_command_merges(self):
        run = self.wait(CHECKS_FIRST)
        self.assertEqual(run.code, 0, run.pin())
        self.assertRan(run, ["gh pr checks 7", "bash tools/land.sh 7 --into trunk"])

    def test_the_status_asked_for_is_the_profile_s_context_on_the_profile_s_repository(self):
        run = self.wait(CHECKS_FIRST)
        status = [line for line in run.trace if line.startswith("gh api repos/") and "/status" in line]
        self.assertEqual({line.split(" --jq ")[0].rsplit("/", 2)[0] for line in status}, {"gh api repos/second/service/commits"})
        self.assertTrue(all('select(.context=="second/merge-admission")' in line for line in status), status)

    def test_a_required_check_of_the_profile_that_is_pending_holds_the_merge_back(self):
        run = self.wait("ci/unit\tpending\nci/lint & format\tpass\nBuild\tpass\n")
        self.assertEqual((run.code, [line for line in run.trace if "land.sh" in line]), (4, []), run.pin())


BUILT = "feat(pipeline): a title for the second project (P fixture)"  # built from the packet record written by pushed()


class OpenPrTest(SecondTest):
    def started(self):
        """nohup records the agent, the review model and the timeout it was started with."""
        test_support.write_executable(os.path.join(self.h.home, "bin", "nohup"),
                                      '#!/bin/bash\necho "$REVIEW_MODEL $REVIEW_TIMEOUT $*" > "$HOME/nohup.seen"\n')
        self.pushed()
        run = self.h.run("open-pr.sh", "fx", self.h.wt, "20", GH_PR_CREATE="1",
                         GH_COPILOT_REVIEWS="1", PYTHONPATH=test_support.yaml_path())
        with open(os.path.join(self.h.home, "nohup.seen")) as handle:
            return run, handle.read()

    def test_the_review_starts_with_the_profile_s_agent_model_and_timeout(self):
        run, seen = self.started()
        self.assertEqual((run.code, seen.split()[:3], "PR #7 reader review started" in run.stdout),
                         (0, ["second/review", "700", self.h.pipeline + "/pi-review.sh"], True), run.pin())

    def test_an_agent_given_on_the_command_line_still_wins(self):
        self.pushed()
        run = self.h.run("open-pr.sh", "fx", self.h.wt, "20", "minimal", GH_PR_CREATE="1",
                         GH_COPILOT_REVIEWS="1", PYTHONPATH=test_support.yaml_path())
        self.assertIn("PR #7 minimal review started", run.stdout, run.pin())

    def test_the_bot_asked_about_is_the_profile_s_reviewer_and_not_copilot(self):
        run, _ = self.started()
        asked = [line for line in run.trace if line.startswith("gh api") and "/reviews" in line]
        self.assertEqual(('test("second-bot";"i")' in asked[0], "copilot" in asked[0]), (True, False), run.pin())

    def pushed(self):
        record = os.path.join(self.h.tree, "Metadata", "attempts", "fx", "packet.json")  # the new PR's title is built from it
        os.makedirs(os.path.dirname(record))
        with open(record, "w") as handle:
            json.dump({"packet_id": "P/fixture", "title": "feature-second-project-title: a title for the second project"},
                      handle)
        self.h._write(".cache/example-pipeline/fx-body.md", "## What\nx\n\n## Why\ny\n\n## How it is checked\nz\n\n## Not in this change\nn\n")
        self.h._write(".cache/example-pipeline/fx-task.txt", "Task: review the fixture change.\n")
        self.h.git(self.h.wt, "add", "-A")
        self.h.git(self.h.wt, "commit", "-q", "-m", "fixture(pipeline): open the PR")
        self.h.git(self.h.wt, "push", "-q", "-u", "upstream", "feature/x")
        with open(os.path.join(os.path.dirname(record), "check.md"), "w") as handle:  # the independent check's pass for this head
            handle.write("pass\nHead: %s\n" % self.h.git(self.h.wt, "rev-parse", "HEAD"))

    def test_the_pull_request_is_made_against_the_profile_s_branch_and_the_push_checked_on_its_remote(self):
        self.pushed()
        run = self.h.run("open-pr.sh", "fx", self.h.wt, "20", GH_PR_CREATE="1",
                         GH_COPILOT_REVIEWS="1", PYTHONPATH=test_support.yaml_path())
        self.assertEqual(run.code, 0, run.pin())
        self.assertRan(run, ["git ls-remote upstream refs/heads/feature/x",
                             "gh pr create --base trunk --head feature/x --title " + BUILT + " --body-file "
                             "~/.cache/example-pipeline/fx-body.md"])
        with open(os.path.join(self.h.pipeline, "fx-review.txt")) as handle:
            self.assertIn("(upstream/trunk)", handle.read())

    def test_the_rebase_confirmation_runs_the_profile_s_rebase_agent_and_timeout(self):
        self.h.git(self.h.wt, "add", "-A")  # committed, not pushed: ship's push has no force
        self.h.git(self.h.wt, "commit", "-q", "-m", "fixture: the approved change")
        self.h._write(".cache/example-pipeline/fx.sid", "reviewer-session-0002\n")
        mover = os.path.join(self.h.home, "next-mover")
        self.h.git(self.h.home, "clone", "-q", "-b", "trunk", os.path.join(self.h.home, "Projects", "origin.git"), mover)
        self.h._write("next-mover/OTHER.md", "other\n")
        self.h.git(mover, "add", "-A")
        self.h.git(mover, "commit", "-q", "-m", "trunk moves")
        self.h.git(mover, "push", "-q", "origin", "trunk")
        self.h.git(self.h.wt, "remote", "set-url", "upstream", os.path.join(self.h.home, "Projects", "origin.git"))
        test_support.write_executable(os.path.join(self.h.pipeline, "pi-review.sh"),
                                      '#!/bin/bash\necho "$1 $REVIEW_TIMEOUT" > "$HOME/rebase.seen"\necho APPROVE\n')
        run = self.h.run("rebase-confirm.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", "7", "fx", "true")
        seen = os.path.join(self.h.home, "rebase.seen")
        self.assertTrue(os.path.exists(seen), run.pin())
        with open(seen) as handle:
            seen = handle.read()
        self.assertEqual((run.code, seen), (0, "minimal 400\n"), run.pin())

    def test_a_rebase_confirmation_on_a_branch_already_on_the_profile_s_integration_branch_says_so(self):
        self.pushed()
        run = self.h.run("rebase-confirm.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", "7", "fx", "true")
        self.assertEqual((run.code, run.stdout.startswith("already on trunk: ")), (0, True), run.pin())
        self.assertRan(run, ["git fetch -q upstream trunk", "git rev-parse upstream/trunk"])


if __name__ == "__main__":
    unittest.main()
