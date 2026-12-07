"""ship.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it prints
and how it exits, for the normal case and three failures, on the stub harness in test_support.py. Nothing reaches
GitHub or the real ~/.cache or ~/Dropbox. A change to ship.sh changes these records on purpose, in the same change.

What the fixture gives it: `wt-ship`, a worktree on `feature/x` at `origin/next` with one edited file and one new
page uncommitted, a message file, and a next that is green. The `make` stub commits when asked for `ai-commit`.

The home in code (job 8): ship.sh asks the loader where the project's home is (`profile.py home --worktree`, the
first trace line of every record; the loader's own git call is the second) and takes the virtualenv it puts on the
path for the push from the home. Those two lines are the only change to these records.
"""
import json
import os
import unittest

import test_support
from test_support import HarnessTest, record

RUNS_PARSE = ('python3 -c ⏎import json, sys⏎runs = [r for r in json.load(sys.stdin).get("workflow_runs", []) '
              'if r.get("path") == ".github/workflows/ci-next.yml"]⏎runs.sort(key=lambda r: r.get("created_at", ""))⏎'
              'print("%s %s" % (runs[-1]["id"], runs[-1].get("html_url", "")) if runs else "")')
JOBS_PARSE = ('python3 -c ⏎import json, sys⏎for j in json.load(sys.stdin).get("jobs", []):⏎    '
              'if j.get("name", "").startswith("Test (") and j.get("conclusion") in ("failure", "timed_out"):⏎        '
              'print("  %s: %s" % (j["name"], j["conclusion"]))')
ADMISSION_RECORD = ('python3 - ~/Dropbox/FlowState/Metadata/attempts/fixture-packet NEXT '
                    'dropbox:/FlowState/Metadata/attempts/fixture-packet/admission.json Pi')
BUILD_RECORD = ('python3 ~/.cache/flowstate-pipeline/build_record.py ~/Projects/FlowState.git/wt-ship HEAD NEXT '
                'dropbox:/FlowState/Metadata/attempts/fixture-packet/admission.json '
                '~/Dropbox/FlowState/Metadata/attempts/fixture-packet Pi '
                '~/.cache/flowstate-pipeline/fixture-packet-records.json')
REPAIR_HINT = ('Repair next in its own PR first; ship that PR with '
               'FLOWSTATE_REPAIR_NEXT=https://github.com/baphled/FlowState/actions/runs/7.')
SHIP_SECURITY = ('timeout 480 python3 -B scripts/security_gate.py --base NEXT --output '
                 '~/.cache/flowstate-scratch/ship.XXXXXX/security.XXXXXX/report')
RED_RUN = json.dumps({"workflow_runs": [{"id": 7, "path": ".github/workflows/ci-next.yml",
                                        "created_at": "2026-12-01T19:00:00Z",
                                        "html_url": "https://github.com/baphled/FlowState/actions/runs/7"}]})
RED_JOB = json.dumps({"jobs": [{"name": "Test (macos-latest)", "conclusion": "failure"}]})
LOOKUP = ('python3 -I ~/.cache/flowstate-pipeline/profile.py home --worktree ~/Projects/FlowState.git/wt-ship\n'
          'git -C ~/Projects/FlowState.git/wt-ship rev-parse --path-format=absolute --git-common-dir')

NORMAL = record("""\
exit 0
--- stdout
docs_precheck ok (2 markdown files)
check_test_contract: ok
subject: test: ship the fixture
record: head=HEAD[:12] base=NEXT[:12] files=2
check-code-contract: ok
check-documentation: PASS
0 issues.
New findings: 0
 * [new branch]      feature/x -> feature/x
HEAD=HEAD BASE=NEXT
--- stderr
--- trace
ship.sh ~/Projects/FlowState.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
next_red.sh NEXT
gh api repos/baphled/FlowState/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
git add -A
python3 ~/.cache/flowstate-pipeline/docs_precheck.py ~/Projects/FlowState.git/wt-ship NEXT
git -C ~/Projects/FlowState.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@ADMISSION_RECORD@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/Dropbox/FlowState/Metadata/attempts/fixture-packet/admission.json
git -c commit.gpgsign=false commit -q -F ~/msg.txt
git rev-parse HEAD
@BUILD_RECORD@
git -C ~/Projects/FlowState.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD
git -C ~/Projects/FlowState.git/wt-ship cat-file blob <blob>
git -C ~/Projects/FlowState.git/wt-ship cat-file blob <blob>
make check-code-contract BASE_SHA=NEXT
npm ci --no-audit --no-fund
make check-documentation BASE_SHA=NEXT
make check-documentation BASE_SHA=NEXT
golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)
@SHIP_SECURITY@
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/flowstate-scratch/ship.XXXXXX/security.XXXXXX/report
git diff --name-only NEXT HEAD
git push -f -u origin feature/x
git ls-remote origin refs/heads/feature/x
""", LOOKUP=LOOKUP, RUNS_PARSE=RUNS_PARSE, ADMISSION_RECORD=ADMISSION_RECORD,
    BUILD_RECORD=BUILD_RECORD, SHIP_SECURITY=SHIP_SECURITY)

PUSH_REJECTED = record("""\
exit 1
--- stdout
docs_precheck ok (2 markdown files)
check_test_contract: ok
subject: test: ship the fixture
record: head=HEAD[:12] base=NEXT[:12] files=2
check-code-contract: ok
check-documentation: PASS
0 issues.
New findings: 0
 ! [remote rejected] feature/x -> feature/x (pre-receive hook declined)
error: failed to push some refs to '~/Projects/origin.git'
--- stderr
push failed (exit 1); full output in ~/.cache/flowstate-scratch/ship.XXXXXX/push.XXXXXX
--- trace
ship.sh ~/Projects/FlowState.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
next_red.sh NEXT
gh api repos/baphled/FlowState/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
git add -A
python3 ~/.cache/flowstate-pipeline/docs_precheck.py ~/Projects/FlowState.git/wt-ship NEXT
git -C ~/Projects/FlowState.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@ADMISSION_RECORD@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/Dropbox/FlowState/Metadata/attempts/fixture-packet/admission.json
git -c commit.gpgsign=false commit -q -F ~/msg.txt
git rev-parse HEAD
@BUILD_RECORD@
git -C ~/Projects/FlowState.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD
git -C ~/Projects/FlowState.git/wt-ship cat-file blob <blob>
git -C ~/Projects/FlowState.git/wt-ship cat-file blob <blob>
make check-code-contract BASE_SHA=NEXT
npm ci --no-audit --no-fund
make check-documentation BASE_SHA=NEXT
make check-documentation BASE_SHA=NEXT
golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)
@SHIP_SECURITY@
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/flowstate-scratch/ship.XXXXXX/security.XXXXXX/report
git diff --name-only NEXT HEAD
git push -f -u origin feature/x
""", LOOKUP=LOOKUP, RUNS_PARSE=RUNS_PARSE, ADMISSION_RECORD=ADMISSION_RECORD,
    BUILD_RECORD=BUILD_RECORD, SHIP_SECURITY=SHIP_SECURITY)

COMMIT_FAILED = record("""\
exit 1
--- stdout
docs_precheck ok (2 markdown files)
check_test_contract: ok
ai-commit: FAIL (stub)
--- stderr
commit failed
--- trace
ship.sh ~/Projects/FlowState.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
next_red.sh NEXT
gh api repos/baphled/FlowState/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
git add -A
python3 ~/.cache/flowstate-pipeline/docs_precheck.py ~/Projects/FlowState.git/wt-ship NEXT
git -C ~/Projects/FlowState.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@ADMISSION_RECORD@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/Dropbox/FlowState/Metadata/attempts/fixture-packet/admission.json
git rev-parse HEAD
""", LOOKUP=LOOKUP, RUNS_PARSE=RUNS_PARSE, ADMISSION_RECORD=ADMISSION_RECORD)

NEXT_RED = record("""\
exit 1
--- stdout
--- stderr
NEXT IS RED at NEXT (https://github.com/baphled/FlowState/actions/runs/7):
  Test (macos-latest): failure
@REPAIR_HINT@
ship: next is red; not starting new work (see above)
--- trace
ship.sh ~/Projects/FlowState.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
next_red.sh NEXT
gh api repos/baphled/FlowState/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
gh api repos/baphled/FlowState/actions/runs/7/jobs?per_page=100
@JOBS_PARSE@
""", LOOKUP=LOOKUP, RUNS_PARSE=RUNS_PARSE, JOBS_PARSE=JOBS_PARSE, REPAIR_HINT=REPAIR_HINT)


class ShipTest(HarnessTest):
    def ship(self, **extra):
        return self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", **extra)

    def test_normal_case_commits_gates_and_pushes(self):
        run = self.ship()
        self.assertEqual(run.pin(), NORMAL)
        origin = os.path.join(self.h.home, "Projects", "origin.git")
        pushed = self.h.git(origin, "rev-parse", "refs/heads/feature/x")
        self.assertEqual((pushed, os.path.exists(os.path.join(self.h.attempt, "admission.json"))),
                         (self.h.git(self.h.wt, "rev-parse", "HEAD"), True))

    def test_a_refused_push_stops_before_the_remote_is_read(self):
        self.h.reject_pushes()
        self.assertEqual(self.ship().pin(), PUSH_REJECTED)

    def test_a_commit_that_did_not_happen_stops_before_the_record_is_built(self):
        self.assertEqual(self.ship(STUB_FAIL="make:ai-commit").pin(), COMMIT_FAILED)

    def test_a_red_next_stops_before_anything_is_staged(self):
        self.assertEqual(self.ship(GH_RUNS=RED_RUN, GH_JOBS=RED_JOB).pin(), NEXT_RED)


if __name__ == "__main__":
    unittest.main()
