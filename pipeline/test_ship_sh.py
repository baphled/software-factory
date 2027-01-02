"""ship.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and four failures, on the stub harness in test_support.py. Nothing
reaches GitHub, the real ~/.cache or a real evidence folder. A change to ship.sh changes these records on purpose,
in the same change.

What the fixture gives it: `wt-ship`, a worktree on `feature/x` at `origin/next` with one edited file and one new
page uncommitted, a message file, and a next that is green. The `make` stub commits when asked for `ai-commit`.

The project in code (job project-agnostic): ship.sh names no project. Where it hard-coded one it reads the
worktree's profile (`profile.sh`, `profile.py env`: the first six trace lines of every record): the home, the
evidence folder and its references, the record type, the repair variable and its note, the variable that names the
records during a push, where the scripts, the state, the scratch and the tools live. The fixture project is the
example of `testdata/example-profile.toml`, which the harness installs as its profile (test_support.py): so every
path and name in these records is the profile's. The gates, the commit and push commands, the remote, the branch, the
workflow it reads runs of and the job prefix are the profile's too (job scripts-run-profile): gates.py runs them and
the example profile holds the first project's values, so the records are those of 7 December, with these exceptions
only: the two `bash -c` gates (the dependency check and the linter) log the bash wrapper's own line before the
program the script runs, and the two Python snippets of next_red.sh read the workflow and the job prefix from the
environment, so their text (RUNS_PARSE, JOBS_PARSE) names the variables. test_second_profile.py runs other values.
"""
import hashlib
import os
import json
import shlex
import subprocess
import unittest

import test_support
from test_support import HarnessTest, record, write_executable

RUNS_PARSE = ('python3 -c ⏎import json, os, sys⏎runs = [r for r in json.load(sys.stdin).get("workflow_runs", []) '
              'if r.get("path") == os.environ["FACTORY_CHECKS_WORKFLOW"]]⏎runs.sort(key=lambda r: r.get("created_at", ""))⏎'
              'print("%s %s" % (runs[-1]["id"], runs[-1].get("html_url", "")) if runs else "")')
JOBS_PARSE = ('python3 -c ⏎import json, os, sys⏎for j in json.load(sys.stdin).get("jobs", []):⏎    '
              'if j.get("name", "").startswith(os.environ["FACTORY_CHECKS_RED_JOB_PREFIX"]) and '
              'j.get("conclusion") in ("failure", "timed_out"):⏎        '
              'print("  %s: %s" % (j["name"], j["conclusion"]))')
# The pending admission record the commit step references (build_record.py --pending): the profile's identity, no
# paths yet. Every helper that reads a project loads the profile itself, so its call is followed by the loader's
# own git calls.
PENDING_RECORD = ('python3 ~/.cache/example-pipeline/build_record.py --pending ~/Projects/example.git/wt-ship '
                  'NEXT local:/example/Metadata/attempts/fixture-packet/admission.json '
                  '~/evidence/example/Metadata/attempts/fixture-packet Pi')
BUILD_RECORD = ('python3 ~/.cache/example-pipeline/build_record.py ~/Projects/example.git/wt-ship HEAD NEXT '
                'local:/example/Metadata/attempts/fixture-packet/admission.json '
                '~/evidence/example/Metadata/attempts/fixture-packet Pi '
                '~/.cache/example-pipeline/fixture-packet-records.json')
# Two gates of the profile are `bash -c` scripts (the dependencies check and the linter on the repository's
# toolchain), so the bash wrapper logs its own line before the program the script runs: the only lines gates.py
# adds to a record. The script's arguments are the profile's words, expanded.
DEPENDENCIES = 'bash -c [[ -d node_modules ]] || npm ci --no-audit --no-fund'
LINT_GATE = ('bash -c GOTOOLCHAIN=go$(sed -n \'s/^go //p\' go.mod) "$0" run --new-from-rev="$1" ./... '
             '~/.cache/example-pipeline/bin/golangci-lint NEXT')
REPAIR_HINT = ('Repair next in its own PR first; ship that PR with '
               'EXAMPLE_REPAIR_NEXT=https://github.com/example/project/actions/runs/7.')
SHIP_SECURITY = ('timeout 480 python3 -B scripts/security_gate.py --base NEXT --output '
                 '~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report')
RED_RUN = json.dumps({"workflow_runs": [{"id": 7, "path": ".github/workflows/ci-next.yml",
                                        "created_at": "2026-12-01T19:00:00Z",
                                        "html_url": "https://github.com/example/project/actions/runs/7"}]})
RED_JOB = json.dumps({"jobs": [{"name": "Test (macos-latest)", "conclusion": "failure"}]})
# The loader reads the profile: the script's call, then the loader's own git calls (the common dir of the worktree,
# its worktrees, the pinned commit, its file and its bytes).
LOOKUP = ['python3 -I ~/Projects/software-factory/pipeline/profile.py env --worktree ~/Projects/example.git/wt-ship',
          'git -C ~/Projects/example.git/wt-ship rev-parse --path-format=absolute --git-common-dir',
          'git -C ~/Projects/example.git worktree list --porcelain',
          'git -C ~/Projects/example.git rev-parse --verify <commit>^{commit}',
          'git -C ~/Projects/example.git ls-tree -l -z <commit> -- factory.toml',
          'git -C ~/Projects/example.git cat-file blob <commit>:factory.toml']
# The plain-name check of the commit subject, straight after the loader's lines: the label kinds of the profile, its
# switch and its not-codes (empty, with the space the page would not show), and the message file's first line.
PLAIN_NAMES = ('python3 -I ~/Projects/software-factory/pipeline/checks/plan_labels.py --kinds fix feature feat '
               'research docs refactor chore test --plain-names on --not-codes  --subject=test: ship the fixture')
PLAIN_OK = 'Plain labels OK: test: ship the fixture'
LOADER = LOOKUP[1:]  # the loader's own git calls, after every helper that reads a project
NEXT_RED = "next_red.sh NEXT example/project EXAMPLE_REPAIR_NEXT"

NORMAL = record("""\
exit 0
--- stdout
@PLAIN_OK@
docs_precheck ok (2 markdown files)
pending record: base=NEXT[:12]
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
ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
@PLAIN_NAMES@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
@NEXT_RED@
gh api repos/example/project/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
git add -A
python3 ~/.cache/example-pipeline/docs_precheck.py ~/Projects/example.git/wt-ship NEXT
@LOADER@
git -C ~/Projects/example.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@PENDING_RECORD@
@LOADER@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/evidence/example/Metadata/attempts/fixture-packet/admission.json
git -c commit.gpgsign=false commit -q -F ~/msg.txt
git rev-parse HEAD
@BUILD_RECORD@
@LOADER@
git -C ~/Projects/example.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD
git -C ~/Projects/example.git/wt-ship cat-file blob <blob>
git -C ~/Projects/example.git/wt-ship cat-file blob <blob>
make check-code-contract BASE_SHA=NEXT
@DEPENDENCIES@
npm ci --no-audit --no-fund
make check-documentation BASE_SHA=NEXT
make check-documentation BASE_SHA=NEXT
@LINT_GATE@
golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)
@SHIP_SECURITY@
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report
git diff --raw -z --no-renames --no-ext-diff --ignore-submodules=none NEXT HEAD --
git push -f -u origin feature/x
git ls-remote origin refs/heads/feature/x
""", LOOKUP="\n".join(LOOKUP), PLAIN_NAMES=PLAIN_NAMES, PLAIN_OK=PLAIN_OK, RUNS_PARSE=RUNS_PARSE, PENDING_RECORD=PENDING_RECORD, LOADER="\n".join(LOADER),
    BUILD_RECORD=BUILD_RECORD, SHIP_SECURITY=SHIP_SECURITY, NEXT_RED=NEXT_RED, DEPENDENCIES=DEPENDENCIES,
    LINT_GATE=LINT_GATE)

PUSH_REJECTED = record("""\
exit 1
--- stdout
@PLAIN_OK@
docs_precheck ok (2 markdown files)
pending record: base=NEXT[:12]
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
push failed (exit 1); full output in ~/.cache/example-scratch/ship.XXXXXX/push.XXXXXX
--- trace
ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
@PLAIN_NAMES@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
@NEXT_RED@
gh api repos/example/project/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
git add -A
python3 ~/.cache/example-pipeline/docs_precheck.py ~/Projects/example.git/wt-ship NEXT
@LOADER@
git -C ~/Projects/example.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@PENDING_RECORD@
@LOADER@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/evidence/example/Metadata/attempts/fixture-packet/admission.json
git -c commit.gpgsign=false commit -q -F ~/msg.txt
git rev-parse HEAD
@BUILD_RECORD@
@LOADER@
git -C ~/Projects/example.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD
git -C ~/Projects/example.git/wt-ship cat-file blob <blob>
git -C ~/Projects/example.git/wt-ship cat-file blob <blob>
make check-code-contract BASE_SHA=NEXT
@DEPENDENCIES@
npm ci --no-audit --no-fund
make check-documentation BASE_SHA=NEXT
make check-documentation BASE_SHA=NEXT
@LINT_GATE@
golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)
@SHIP_SECURITY@
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report
git diff --raw -z --no-renames --no-ext-diff --ignore-submodules=none NEXT HEAD --
git push -f -u origin feature/x
""", LOOKUP="\n".join(LOOKUP), PLAIN_NAMES=PLAIN_NAMES, PLAIN_OK=PLAIN_OK, RUNS_PARSE=RUNS_PARSE, PENDING_RECORD=PENDING_RECORD, LOADER="\n".join(LOADER),
    BUILD_RECORD=BUILD_RECORD, SHIP_SECURITY=SHIP_SECURITY, NEXT_RED=NEXT_RED, DEPENDENCIES=DEPENDENCIES,
    LINT_GATE=LINT_GATE)

COMMIT_FAILED = record("""\
exit 1
--- stdout
@PLAIN_OK@
docs_precheck ok (2 markdown files)
pending record: base=NEXT[:12]
check_test_contract: ok
ai-commit: FAIL (stub)
--- stderr
commit failed
--- trace
ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
@PLAIN_NAMES@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
@NEXT_RED@
gh api repos/example/project/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
git add -A
python3 ~/.cache/example-pipeline/docs_precheck.py ~/Projects/example.git/wt-ship NEXT
@LOADER@
git -C ~/Projects/example.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@PENDING_RECORD@
@LOADER@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/evidence/example/Metadata/attempts/fixture-packet/admission.json
git rev-parse HEAD
""", LOOKUP="\n".join(LOOKUP), PLAIN_NAMES=PLAIN_NAMES, PLAIN_OK=PLAIN_OK, RUNS_PARSE=RUNS_PARSE, PENDING_RECORD=PENDING_RECORD, LOADER="\n".join(LOADER), NEXT_RED=NEXT_RED)

NEXT_IS_RED = record("""\
exit 1
--- stdout
@PLAIN_OK@
--- stderr
NEXT IS RED at NEXT (https://github.com/example/project/actions/runs/7):
  Test (macos-latest): failure
@REPAIR_HINT@
ship: next is red; not starting new work (see above)
--- trace
ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
@PLAIN_NAMES@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
@NEXT_RED@
gh api repos/example/project/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
gh api repos/example/project/actions/runs/7/jobs?per_page=100
@JOBS_PARSE@
""", LOOKUP="\n".join(LOOKUP), PLAIN_NAMES=PLAIN_NAMES, PLAIN_OK=PLAIN_OK, RUNS_PARSE=RUNS_PARSE, JOBS_PARSE=JOBS_PARSE, REPAIR_HINT=REPAIR_HINT,
    NEXT_RED=NEXT_RED)

# A red next with the profile's repair variable set: the delivery goes on, and the run is recorded in the note.
REPAIRED = record("""\
exit 0
--- stdout
@PLAIN_OK@
docs_precheck ok (2 markdown files)
pending record: base=NEXT[:12]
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
NEXT IS RED at NEXT (https://github.com/example/project/actions/runs/7):
  Test (macos-latest): failure
@REPAIR_HINT@
ship: repairing the red next run https://github.com/example/project/actions/runs/7 (recorded in next-red-repair.txt)
--- trace
ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi
@LOOKUP@
@PLAIN_NAMES@
git branch --show-current
git fetch -q origin next
git rev-parse origin/next
git rev-parse HEAD
@NEXT_RED@
gh api repos/example/project/actions/runs?head_sha=NEXT&event=push&status=completed&per_page=50
@RUNS_PARSE@
gh api repos/example/project/actions/runs/7/jobs?per_page=100
@JOBS_PARSE@
git add -A
python3 ~/.cache/example-pipeline/docs_precheck.py ~/Projects/example.git/wt-ship NEXT
@LOADER@
git -C ~/Projects/example.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- README.md
git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- docs/NEW.md
@PENDING_RECORD@
@LOADER@
python3 -B scripts/check_test_contract.py --base NEXT --worktree
make ai-commit FILE=~/msg.txt RECORD=~/evidence/example/Metadata/attempts/fixture-packet/admission.json
git -c commit.gpgsign=false commit -q -F ~/msg.txt
git rev-parse HEAD
@BUILD_RECORD@
@LOADER@
git -C ~/Projects/example.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD
git -C ~/Projects/example.git/wt-ship cat-file blob <blob>
git -C ~/Projects/example.git/wt-ship cat-file blob <blob>
make check-code-contract BASE_SHA=NEXT
@DEPENDENCIES@
npm ci --no-audit --no-fund
make check-documentation BASE_SHA=NEXT
make check-documentation BASE_SHA=NEXT
@LINT_GATE@
golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)
@SHIP_SECURITY@
python3 -B scripts/security_gate.py --base NEXT --output ~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report
git diff --raw -z --no-renames --no-ext-diff --ignore-submodules=none NEXT HEAD --
git push -f -u origin feature/x
git ls-remote origin refs/heads/feature/x
""", LOOKUP="\n".join(LOOKUP), PLAIN_NAMES=PLAIN_NAMES, PLAIN_OK=PLAIN_OK, RUNS_PARSE=RUNS_PARSE, JOBS_PARSE=JOBS_PARSE, REPAIR_HINT=REPAIR_HINT,
    PENDING_RECORD=PENDING_RECORD, LOADER="\n".join(LOADER), BUILD_RECORD=BUILD_RECORD, SHIP_SECURITY=SHIP_SECURITY, NEXT_RED=NEXT_RED, DEPENDENCIES=DEPENDENCIES,
    LINT_GATE=LINT_GATE)


def packet_check():
    """(guard line, closer line) of ship.sh's packet check: from its `have=` line to the `fi` that closes it at the
    same indentation."""
    with open(os.path.join(test_support.HERE, "ship.sh"), encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    start = next(i for i, line in enumerate(lines) if line.lstrip().startswith("have=${FACTORY_SOURCE_PACKET_IDS"))
    indent = " " * (len(lines[start]) - len(lines[start].lstrip()))  # the guard's own: the block it sits in
    end = next(i for i, line in enumerate(lines) if i > start and line == indent + "fi")
    return lines, start, end


def work_model_profile(h, required_read=None):  # `required_read`: a path first among the profile's required reads
    """The example profile with the three work-model commands set, as text: `use_profile`'s `extra` cannot re-open
    the fixture's [source] table after its [[gates]], so the keys go where test_profile.py's source_text puts them
    and the file is installed by name."""
    text = test_support.fixture_text(test_support.PROFILE)
    for key in ("packet_ids", "load_packet", "check_approval"):
        lines = [line for line in text.splitlines(True) if not line.startswith(key + " = ")]
        assert len(lines) == len(text.splitlines(True)) - 1, key
        text = "".join(lines)
    text = text.replace("[source]\n", '[source]\npacket_ids = ["scripts/workmodel.py", "ids"]\n'
                        'load_packet = ["scripts/workmodel.py", "load"]\n'
                        'check_approval = ["scripts/workmodel.py", "check"]\n')
    if required_read:
        text = text.replace("required_reads = [", 'required_reads = ["%s", ' % required_read)
    path = os.path.join(h.home, "tmp", "factory-work-model.toml")
    with open(path, "w") as handle:
        handle.write(text)
    return path


# A project with a spec file: the fixture with `tests/test_fixture.py` seeded on its branches, the change adding cases to it.
FIXTURE_SPEC = '''import pathlib
import unittest


class FixtureTest(unittest.TestCase):
    def test_the_old_page_is_there(self):
        self.assertTrue(pathlib.Path("README.md").is_file())
'''
NEW_PAGE = '''    def test_the_new_page_is_there(self):
        self.assertTrue(pathlib.Path("docs/NEW.md").is_file())
'''
ALREADY_TRUE = '''    def test_already_true(self):
        self.assertTrue(pathlib.Path("docs/RULES.md").is_file())
'''
RED_ON_BASE = "python3 ~/Projects/software-factory/pipeline/red_on_base.py NEXT HEAD"  # the call ship.sh makes
REFUSAL = ("red-on-base: tests/test_fixture.py: FixtureTest.test_already_true passed on the base\n"
           "red-on-base: refused: 1 of 2 new or changed cases\n"
           "ship: the red-on-base check did not pass; not pushing\n")
# A plan whose packet `fixture` declares the guard of ALREADY_TRUE in its Test oracle, and the record naming that plan
# by the sha256 of its bytes: ship runs the reader on both before the check, which takes its list as `--guards=`.
PLAN = '''# PLAN-P
## 9. Delivery packets
### fixture — the fixture's packet
- **Test oracle:** `pipeline/test_ship_sh.py`, its cases.
  Guards: `tests/test_fixture.py::FixtureTest.test_already_true` holds a rule page that is on the base.
'''
READER = ("python3 -I ~/Projects/software-factory/pipeline/checks/declared_guards.py "
          "~/evidence/example/Metadata/attempts/fixture-packet/packet.json ~/evidence/example/Knowledge/Plans")
GUARDED = RED_ON_BASE.replace("red_on_base.py ", "red_on_base.py --guards=~/.cache/example-scratch/ship.XXXXXX/guards ")
PLAN_CHANGED = "declared-guards: refused: plan does not match the record's plan_sha256\n"
NOT_READ = "ship: the packet's declared guards cannot be read; not pushing\n"

# What ship says when the work of a worktree on an older next cannot be carried, and when the carry fails after the
# move, as a normalised run shows it (the scratch folder's name is the profile's).
CARRY_REFUSED = ("ship: the uncommitted work cannot be carried onto the current next, which moved (see above): the "
                 "worktree, its index and HEAD are as they were; bring the work onto next by hand, then ship again "
                 "(nothing committed)\n")
CARRY_KEPT = ("ship: the uncommitted work was not carried onto the current next: it is kept in "
              "~/.cache/example-scratch/carry.XXXXXX (git reset --hard NEXT, then git apply --index "
              "~/.cache/example-scratch/carry.XXXXXX restores it; nothing committed)\n")
NOT_ON_NEXT = "worktree is not on current next\n"


class SpecHarness(test_support.Harness):
    """The fixture with a spec file on its branches: the base of a change that adds cases to it."""

    SEED = {"tests/test_fixture.py": FIXTURE_SPEC}


class ShipTest(HarnessTest):
    def ship(self, **extra):
        return self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", **extra)

    def with_work_model(self):
        """The fixture project with a profile whose source.packet_ids names packets: the packet check is on."""
        self.h.use_profile(name=work_model_profile(self.h))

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
        self.assertEqual(self.ship(GH_RUNS=RED_RUN, GH_JOBS=RED_JOB).pin(), NEXT_IS_RED)

    def test_a_red_next_with_the_repair_variable_set_is_repaired_recorded_and_shipped(self):
        """The variable and the note are the profile's (checks.repair_env, checks.repair_note)."""
        url = "https://github.com/example/project/actions/runs/7"
        run = self.ship(GH_RUNS=RED_RUN, GH_JOBS=RED_JOB, EXAMPLE_REPAIR_NEXT=url)
        self.assertEqual(run.pin(), REPAIRED)
        with open(os.path.join(self.h.attempt, "next-red-repair.txt")) as handle:
            self.assertEqual(handle.read(), url + "\n")
        with open(os.path.join(self.h.attempt, "admission.json")) as handle:
            self.assertEqual(json.load(handle)["record_type"], "example-project-metadata-v1")

    def test_a_packet_delivery_without_its_packet_record_or_approval_is_refused_before_it_is_staged(self):
        """(c) The profile names work-model commands and the delivery has neither record: ship refuses naming
        new_packet.py and approve.sh, and nothing is staged or committed. Which record is missing is named."""
        self.with_work_model()
        packet = os.path.join(self.h.attempt, "packet.json")
        for missing in ("packet.json", "plan-approval.json"):
            with self.subTest(missing=missing):
                with open(packet, "w") as handle:
                    handle.write(json.dumps({"packet_id": test_support.PACKET}) + "\n")
                path = os.path.join(self.h.attempt, missing)
                if os.path.exists(path):
                    os.remove(path)
                run = self.ship()
                self.assertEqual(run.code, 1, run.pin())
                self.assertEqual(run.stderr, "ship: this delivery has no %s (the profile names work-model commands): "
                                 "run pipeline/new_packet.py, the plan-review turn, then pipeline/approve.sh; "
                                 "nothing committed\n" % missing, run.pin())
                self.assertEqual(self.h.git(self.h.wt, "rev-parse", "HEAD"), self.h.next_sha)
                self.assertNotIn("git add -A", run.trace)

    def test_a_repair_delivery_ships_without_its_packet_record(self):
        """(d) The same missing records with the profile's repair variable set: the delivery proceeds (the
        repair of a red integration branch is the one exception)."""
        self.with_work_model()
        os.remove(os.path.join(self.h.attempt, "packet.json"))
        url = "https://github.com/example/project/actions/runs/7"
        self.assertEqual(self.ship(GH_RUNS=RED_RUN, GH_JOBS=RED_JOB, EXAMPLE_REPAIR_NEXT=url).pin(), REPAIRED)

    def test_a_profile_that_names_no_packets_ships_without_a_packet(self):
        """(e) The example profile's source.packet_ids is the empty array: no packet record, and ship proceeds
        as it always has (the existing specs keep their records)."""
        os.remove(os.path.join(self.h.attempt, "packet.json"))
        self.assertEqual(self.ship().pin(), NORMAL)

    def test_an_amend_never_reaches_the_packet_check(self):
        """The check sits inside the new-mode block: an amend (a delivery already in flight, or a repair shipped
        without a packet) is never re-blocked, so never left reset and refused."""
        lines, start, end = packet_check()
        opens = lines.index("if [[ $mode != amend ]]; then")
        # the new-mode block's own closer: the first line that is exactly `fi` after the check
        closes = next(i for i in range(end + 1, len(lines)) if lines[i] == "fi")
        stage = lines.index('mkdir -p "$A"; git add -A')
        self.assertTrue(opens < start < end < closes < stage, (opens, start, end, closes, stage))

    def test_the_packet_check_is_safe_under_set_u_when_the_array_is_unset_or_empty(self):
        """The guard reads the profile's array with the + form: an unset variable (an older loader) and a
        declared-empty array (the example profile's export) both mean no commands, neither trips set -u. The
        ship.sh lines between the guard's comment and its fi are evaluated as written."""
        lines, start, end = packet_check()
        guard = "\n".join(lines[start:end + 1])
        base = {"FACTORY_CHECKS_REPAIR_ENV": "X", "FACTORY_RECORDS_PACKET_FILE": "packet.json",
                "FACTORY_RECORDS_PLAN_APPROVAL_FILE": "plan-approval.json", "A": "/nonexistent"}
        for shape, extra in (("unset", {}), ("empty", {"FACTORY_SOURCE_PACKET_IDS": "()"})):
            with self.subTest(shape=shape):
                declares = "".join("%s=%s\n" % item for item in extra.items())
                script = "".join("%s=%s\n" % item for item in base.items()) + declares \
                    + "set -euo pipefail\n" + guard + "\necho reached\n"
                result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=self.h.env())
                self.assertEqual((result.returncode, result.stdout.strip()), (0, "reached"), result.stderr)

    def test_the_push_runs_with_the_home_s_venv_on_its_path_from_a_home_whose_path_holds_a_space(self):
        """The venv goes on PATH for the push as one entry, a space in the home's path notwithstanding (the loader
        refuses one itself: test_support.spaced_home stands it in to answer it): a pre-push hook records the PATH the
        push ran with."""
        home = test_support.spaced_home(self.h)
        write_executable(os.path.join(self.h.root, "hooks", "pre-push"),
                         '#!/bin/bash\nprintf "%s\\n" "$PATH" > "$STUB_STATE/push.path"\ncat > /dev/null\n')
        run = self.ship(SPACED_HOME=home)
        self.assertEqual(run.pin(), NORMAL)
        with open(os.path.join(self.h.state, "push.path")) as handle:
            entries = handle.read().rstrip("\n").split(os.pathsep)
        venv = os.path.join(home, "venv", "bin")
        # git puts its own exec-path first for a hook; after it comes what ship.sh set, the venv as one entry.
        self.assertEqual(entries[1:], [venv] + self.h.path.split(os.pathsep))

    def test_a_pre_push_gate_sees_the_records_file_the_profile_s_variable_names(self):
        """The variable (commands.records_env) is set once the records file is written, before the pre-push gates."""
        self.h.use_profile(extra='''
[[gates]]
name = "records-env"
argv = ["bash", "-c", 'printf "%s\\n" "$EXAMPLE_ADMISSION_RECORDS" > "$STUB_STATE/gate.records"']
phase = "pre-push"
blocking = true
output = "quiet"
''')
        self.ship()
        with open(os.path.join(self.h.state, "gate.records")) as handle:
            self.assertEqual(handle.read(), os.path.join(self.h.pipeline, test_support.SLUG + "-records.json") + "\n")

    def with_spec(self, *cases):
        """The fixture with its spec file, and the change adding `cases` to it: the harness anew (the seed is the first commit's)."""
        self.h.cleanup()
        self.h = SpecHarness()
        self.addCleanup(self.h.cleanup)
        self.h._write("Projects/example.git/wt-ship/tests/test_fixture.py", FIXTURE_SPEC + "".join(cases))

    def pushed(self):
        """Whether the remote's feature/x is at the worktree's HEAD."""
        origin = os.path.join(self.h.home, "Projects", "origin.git")
        return self.h.git(origin, "rev-parse", "refs/heads/feature/x") == self.h.git(self.h.wt, "rev-parse", "HEAD")

    def test_a_spec_case_green_on_the_base_stops_ship_and_an_all_red_change_ships(self):
        self.with_spec(NEW_PAGE, ALREADY_TRUE)
        run = self.ship()
        self.assertEqual((run.code, run.stderr), (1, REFUSAL), run.pin())
        origin = os.path.join(self.h.home, "Projects", "origin.git")
        self.assertEqual(self.h.git(origin, "branch", "--list", "feature/x"), "")  # nothing was pushed
        self.h._write("Projects/example.git/wt-ship/tests/test_fixture.py", FIXTURE_SPEC + NEW_PAGE)
        run = self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", "amend")
        self.assertEqual(run.code, 0, run.pin())
        self.assertIn("red-on-base: ok: 1 new or changed cases, none passed on the base, all passed on the head\n", run.stdout)
        self.assertTrue(self.pushed())

    def test_the_checker_is_found_beside_ship_and_not_in_the_links_folder(self):
        self.with_spec(NEW_PAGE)
        links = os.path.join(self.h.pipeline, "red_on_base.py")
        self.assertTrue(os.path.exists(links), links)  # the harness links every *.py of pipeline/ there
        os.remove(links)  # a links folder before a release installs the file
        run = self.ship()
        self.assertEqual((run.code, [line for line in run.trace if "red_on_base.py" in line]), (0, [RED_ON_BASE]), run.pin())
        self.assertTrue(self.pushed())

    def checks(self, run):
        """The reader's and the check's calls in a run's trace, in order."""
        return [line for line in run.trace if "red_on_base.py" in line or "declared_guards.py" in line]

    def amend(self):
        """An in-flight delivery shipped again, with a trace of this run's alone."""
        self.h.forget_trace()
        return self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", "amend")

    def declare_guard(self, approval=True, work_model=True, cases=(NEW_PAGE, ALREADY_TRUE)):
        """A change whose spec file gains `cases` (none: no spec case); its record names PLAN, declaring ALREADY_TRUE a guard."""
        self.with_spec(*cases)
        if work_model:
            self.with_work_model()
        plan = self.h._write("evidence/example/Knowledge/Plans/PLAN-P.md", PLAN)
        self.h._write("evidence/example/Metadata/attempts/%s/packet.json" % test_support.SLUG, json.dumps({"packet_id": test_support.PACKET,
             "plan_ref": "local:/example/Knowledge/Plans/PLAN-P.md", "plan_sha256": hashlib.sha256(PLAN.encode()).hexdigest()}) + "\n")
        if approval:
            self.h._write("evidence/example/Metadata/attempts/%s/plan-approval.json" % test_support.SLUG, "{}\n")
        return plan

    def test_ship_passes_the_guards_the_approved_plan_declares_and_stops_when_the_plan_changed(self):
        """(f) A case the packet's approved plan declares a guard reaches the check as `--guards=` and ships though it
        passes on the base; a reader fault (a changed plan, a missing reader) stops ship before the check, and a
        record that is no regular file gives none. The `+` form of the array is read as written (a bash before 4.4
        needs it). Only an approval behind the packet frees a case: the blank profile, a repair without one and an
        exported `guards` keep the check strict, as does a change with no spec file of its own."""
        plan = self.declare_guard()
        open(plan, "a").write("\n")  # one byte after the approval
        run = self.ship()
        self.assertEqual((run.code, run.stderr, self.checks(run), self.unpushed()),
                         (1, PLAN_CHANGED + NOT_READ, [READER], ""), run.pin())
        self.h._write("evidence/example/Knowledge/Plans/PLAN-P.md", PLAN)  # the approved bytes again
        run = self.amend()
        self.assertEqual(run.code, 0, run.pin())
        self.assertIn("red-on-base: ok: 2 new or changed cases, none passed on the base but 1 declared guards, "
                      "all passed on the head\n", run.stdout)
        self.assertEqual((self.checks(run), self.pushed()), ([READER, GUARDED], True), run.pin())
        os.remove(os.path.join(self.h.tool, "pipeline", "checks", "declared_guards.py"))  # a checkout without it
        run = self.amend()
        self.assertEqual((run.code, run.stderr.endswith(NOT_READ), self.checks(run)), (1, True, [READER]), run.pin())
        os.remove(os.path.join(self.h.attempt, "packet.json"))  # no packet record: no guards, the call of today
        run = self.amend()
        self.assertEqual((run.code, run.stderr, self.checks(run)), (1, REFUSAL, [RED_ON_BASE]), run.pin())
        with open(os.path.join(test_support.HERE, "ship.sh"), encoding="utf-8") as handle:
            self.assertIn('red_on_base.py" "${guards[@]+${guards[@]}}" "$BASE" "$HEAD"', handle.read())
        blank, repair = {"work_model": False}, {"EXAMPLE_REPAIR_NEXT": "x"}
        for label, kwargs, extra in (("blank profile", blank, {}), ("no approval", {"approval": False}, repair),
                                     ("exported guards", dict(blank, approval=False), {"guards": "--count"})):
            with self.subTest(label):
                self.declare_guard(**kwargs)
                run = self.ship(**extra)
                self.assertEqual((run.code, run.stderr, self.checks(run), self.unpushed()),
                                 (1, REFUSAL, [RED_ON_BASE], ""), run.pin())
        self.declare_guard(cases=())  # no spec case: a name with `test_` inside is no spec file, so no reader runs
        self.h._write("Projects/example.git/wt-ship/src/unit_test_support.py", "X = 1\n")
        run = self.ship()
        self.assertEqual((run.code, self.checks(run), self.pushed()), (0, [RED_ON_BASE], True), run.pin())
        self.h.use_profile(name=work_model_profile(self.h, "/example/Knowledge/test_rules.py"))  # a required read named like a spec
        self.h._write("evidence/example/Knowledge/test_rules.py", "RULES = 1\n")
        self.h._write("Projects/example.git/wt-ship/README.md", "# Example\n\nNo spec file in this change.\n")
        run = self.amend()
        self.assertEqual((run.code, self.checks(run), self.pushed()), (0, [RED_ON_BASE], True), run.pin())

    def test_the_ship_page_names_the_guard_reader_and_the_guards_line(self):
        """(g) The page names the reader from the repository root (the form test_stages resolves to a file), the
        plan's `Guards:` lines it reads, the line ship stops a reader fault with, and the plans folder's key."""
        with open(os.path.join(test_support.HERE, os.pardir, "stages", "02-ship.md")) as handle:
            page = handle.read()
        for wanted in ("pipeline/checks/declared_guards.py", "`Guards:`", NOT_READ.strip(), "FACTORY_EVIDENCE_{ROOT,TREE,ATTEMPTS,REF_PREFIX,PLANS}"):
            self.assertIn(wanted, page)

    def move_next(self, path, text):
        """Another delivery merges PATH to next while the build runs: a clone with -b next (the origin's HEAD is main)
        commits it and pushes. The old tip is named OLD_NEXT in a run's record; the new tip is returned."""
        clone = os.path.join(self.h.home, "mover")
        self.h.git(self.h.home, "clone", "-q", "-b", "next", os.path.join(self.h.home, "Projects", "origin.git"), clone)
        self.h._write("mover/" + path, text)
        self.h.git(clone, "add", "-A")
        self.h.git(clone, "commit", "-q", "-m", "moved")
        self.h.git(clone, "push", "-q", "origin", "HEAD:refs/heads/next")
        self.h.names["OLD_NEXT"] = self.h.next_sha
        return self.h.git(clone, "rev-parse", "HEAD")

    def fail_tool(self, name, pattern, partial=""):
        """A bin/NAME that prints PARTIAL and exits 1 when its arguments match the case PATTERN, else runs the real one."""
        real = self.h.real["git"] if name == "git" else test_support.tool(name)
        write_executable(os.path.join(self.h.home, "bin", name), "#!/bin/bash\ncase \"$*\" in\n  %s) printf %%s %s; exit 1;;\nesac\n"
                         "exec %s \"$@\"\n" % (pattern.replace(" ", "\\ "), shlex.quote(partial), real))

    def patches(self):
        """The patch files left at the top of the scratch folder (the scratch index stays in ship's own folder)."""
        return [n for n in os.listdir(self.h.scratch) if n.startswith("carry.")]

    def unpushed(self):
        """The origin's feature/x, listed: empty when nothing was pushed."""
        return self.h.git(os.path.join(self.h.home, "Projects", "origin.git"), "branch", "--list", "feature/x")

    def state(self):
        """What a refusal must leave as it was: the status, with the index's column, and HEAD."""
        return self.h.git(self.h.wt, "status", "--porcelain"), self.h.git(self.h.wt, "rev-parse", "HEAD")

    def refused(self, run, before, line=CARRY_REFUSED):
        """A run that stopped on LINE, with the worktree as it was, no patch left and nothing pushed."""
        self.assertEqual((run.code, run.stderr.endswith(line)), (1, True), run.pin())
        self.assertEqual((self.state(), self.patches()), (before, []))
        self.assertEqual(self.unpushed(), "")

    def test_new_mode_carries_uncommitted_work_onto_a_moved_next_and_ships(self):
        tip = self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        run = self.ship()
        self.assertEqual(run.code, 0, run.pin())
        wt = self.h.wt
        self.assertEqual(self.h.git(wt, "rev-parse", "HEAD^"), tip)
        self.assertTrue(self.h.git(wt, "show", "HEAD:README.md").endswith("An edit to ship."))
        for page in ("docs/NEW.md", "docs/MOVED.md"):
            self.h.git(wt, "cat-file", "-e", "HEAD:" + page)
        self.assertEqual((self.pushed(), self.h.git(wt, "status", "--porcelain"), self.patches()), (True, "", []))

    def test_new_mode_refuses_work_that_does_not_apply_to_a_moved_next_and_changes_nothing(self):
        self.move_next("README.md", "# Fixture\n\nRead me twice.\n")
        before = self.state()
        red = "ship: next is red; not starting new work (see above)\n"
        self.refused(self.ship(GH_RUNS=RED_RUN, GH_JOBS=RED_JOB), before, red)  # the red refusal comes before the carry
        run = self.ship()
        self.refused(run, before)
        self.assertIn("README.md", run.stderr)
        self.h.git(self.h.wt, "add", "-A")
        self.h.git(self.h.wt, "commit", "-q", "-m", "its own")
        run = self.ship()  # a commit of its own: refused as before
        self.assertEqual((run.code, run.stderr), (1, NOT_ON_NEXT), run.pin())

    def test_new_mode_refuses_an_untracked_file_the_moved_next_also_adds(self):
        self.move_next("docs/NEW.md", "# New\n\nAdded by another delivery.\n")
        before = self.state()
        self.refused(self.ship(), before)

    def test_the_carry_keeps_an_edit_to_a_tracked_file_the_work_also_ignores(self):
        self.h._write("Projects/example.git/wt-ship/.gitignore", "README.md\n")  # tracked, so still the work's
        self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        run = self.ship()
        self.assertEqual(run.code, 0, run.pin())
        self.assertTrue(self.h.git(self.h.wt, "show", "HEAD:README.md").endswith("An edit to ship."))

    def test_the_carry_ships_a_file_added_by_force_at_an_ignored_path_and_a_removal_from_the_index(self):
        wt = self.h.wt
        self.h._write("Projects/example.git/wt-ship/.gitignore", "docs/FORCED.md\ndocs/RULES.md\n")
        self.h._write("Projects/example.git/wt-ship/docs/FORCED.md", "# Forced\n")
        self.h.git(wt, "add", "-f", "docs/FORCED.md")  # staged at an ignored path: only the real index holds it
        self.h.git(wt, "rm", "-q", "--cached", "docs/RULES.md")  # tracked, now ignored: its removal is staged
        self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        run = self.ship()
        self.assertEqual(run.code, 0, run.pin())
        self.h.git(wt, "cat-file", "-e", "HEAD:docs/FORCED.md")
        self.assertEqual(self.h.git(wt, "ls-tree", "--name-only", "HEAD", "docs/RULES.md"), "")
        self.assertTrue(os.path.exists(os.path.join(wt, "docs", "FORCED.md")))

    def test_a_failure_after_the_move_keeps_the_work_in_a_named_patch(self):
        tip = self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        self.fail_tool("git", "apply --index *")
        run = self.ship()
        self.assertEqual((run.code, run.stderr.endswith(CARRY_KEPT)), (1, True), run.pin())
        kept = self.patches()
        self.assertEqual((len(kept), self.h.git(self.h.wt, "rev-parse", "HEAD")), (1, tip))
        self.assertEqual(self.unpushed(), "")
        self.h.git(self.h.wt, "apply", "--index", os.path.join(self.h.scratch, kept[0]))
        self.assertTrue(self.h.git(self.h.wt, "show", ":README.md").endswith("An edit to ship."))
        self.h.git(self.h.wt, "cat-file", "-e", ":docs/NEW.md")

    def test_a_clean_worktree_on_an_older_next_is_moved_without_a_patch(self):
        self.h.git(self.h.wt, "checkout", "--", "README.md")
        os.remove(os.path.join(self.h.wt, "docs", "NEW.md"))
        tip = self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        run = self.ship()
        self.assertEqual((run.code, self.h.git(self.h.wt, "rev-parse", "HEAD"), self.patches()), (1, tip, []), run.pin())
        self.assertIn("commit failed", run.stderr)  # the stub commit makes no empty commit
        self.assertNotIn("carried", run.stderr)

    def test_a_failed_scratch_step_removes_its_partial_patch_and_changes_nothing(self):
        self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        before = self.state()
        self.fail_tool("git", "diff --cached --binary *", partial="diff --git a/README.md")
        self.refused(self.ship(), before)

    def test_a_patch_file_that_cannot_be_made_refuses_and_changes_nothing(self):
        self.move_next("docs/MOVED.md", "# Moved\n\nAnother delivery.\n")
        before = self.state()
        self.fail_tool("mktemp", "*carry.*")
        self.refused(self.ship(), before)


class NoProfileTest(HarnessTest):
    """A project with no profile (the fixture's home with its source.toml taken away: a home install.sh made and no
    review has given a factory.toml): every script that reads one stops with the loader's refusal (exit 4) and does
    nothing else. The trace is the script's own line, the loader's call and the loader's two git calls (the common
    dir, the worktrees)."""

    def test_nothing_is_done_before_the_profile_is_read(self):
        a, h = self.h.attempt, self.h
        os.remove(os.path.join(h.factory, "source.toml"))
        scripts = [("ship.sh", h.wt, test_support.SLUG, h.message, "Pi"), ("precheck.sh", h.wt, h.next_sha),
                   ("attest.sh", h.wt, test_support.SLUG, "7", "r", a + "/findings.json", "No findings", "none",
                    a + "/body.md"), ("open-pr.sh", "fx", h.wt, "title", "20"),
                   ("pi-review.sh", "QA-Engineer", h.wt, h.message, "reviewer-session-0002"),
                   ("rebase-confirm.sh", h.wt, test_support.SLUG, h.message, "Pi", "7", "fx", "true"),
                   ("wait-merge.sh", h.wt, "7"), ("release_gate.sh", h.wt)]
        for script, *args in scripts:
            with self.subTest(script=script):
                h.forget_trace()
                run = h.run(script, *args)
                self.assertEqual((run.code, run.stdout), (4, ""), run.pin())
                self.assertEqual(run.stderr, "profile: ~/Projects/example.git/.factory has no source.toml: write "
                                 "one with ref = refs/remotes/<remote>/<branch> (install.sh --project DIR "
                                 "--profile-ref REF)\n")
                self.assertEqual(run.trace, [run.normalised("%s %s" % (script, " ".join(args))),
                                             "python3 -I ~/Projects/software-factory/pipeline/profile.py env "
                                             "--worktree ~/Projects/example.git/wt-ship",
                                             "git -C ~/Projects/example.git/wt-ship rev-parse "
                                             "--path-format=absolute --git-common-dir",
                                             "git -C ~/Projects/example.git worktree list --porcelain"], run.pin())
        self.assertEqual(sorted(os.listdir(a)), ["body.md", "findings.json", "packet.json"])


class ProfileLibraryTest(HarnessTest):
    """What profile.sh adds for the scripts that read a project: factory_fill, and the export of a loaded profile to
    the helpers a script runs. profile.sh's own other behaviour is in test_profile.py, where these can move."""

    LIBRARY = os.path.join(test_support.HERE, "profile.sh")

    def fill(self, text, *pairs):
        script = '. "$1"; factory_fill "$2" "${@:3}"'
        result = subprocess.run(["bash", "-c", script, "bash", self.LIBRARY, text, *pairs], capture_output=True,
                                text=True, env=self.h.env())
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_every_name_is_replaced_by_its_value_and_a_value_is_taken_literally(self):
        value = "it's a \"quote\" $HOME `id` & \\ ; {other}"
        self.assertEqual(self.fill("Review of {name} PR #{pr}: {name} again.\n", "name=" + value, "pr=7"),
                         "Review of %s PR #7: %s again.\n\n" % (value, value))  # {other} is no name given
        self.assertFalse(os.path.exists(os.path.join(self.h.home, "id")))

    def test_a_name_not_given_and_a_text_without_names_stay_as_they_are(self):
        self.assertEqual(self.fill("{head} and {base}", "head=a"), "a and {base}\n")
        self.assertEqual(self.fill("plain text\nsecond line\n"), "plain text\nsecond line\n\n")

    def test_a_loaded_profile_is_exported_so_a_helper_reads_the_same_values(self):
        """The harness's project and its profile (the example): every FACTORY_ variable exported for a helper."""
        script = ('. "$1"; factory_load "$2"; python3 -c ' + repr('import os, sys; print(os.environ["FACTORY_NAME"], '
                  'os.environ["FACTORY_RECORDS_ADMISSION_FILE"], os.environ["FACTORY_PATHS_LINKS"] != "", '
                  '"FACTORY_CHECKS_REQUIRED" in os.environ)'))
        result = subprocess.run(["bash", "-c", script, "bash", self.LIBRARY, self.h.wt], capture_output=True,
                                text=True, env=self.h.env())
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout, "Example admission.json True False\n")  # an array stays in the shell


LOWER_CASE_POLICY = ('{"rules": {"type-enum": [2, "always", ["feat", "fix", "docs", "refactor", "test", "chore"]],\n'
                     '  "subject-case": [2, "always", "lower-case"]}}\n')


def checks_profile(h, label_kinds=None, plain_names=None, not_codes=None):
    """The example profile with its plain-name settings changed, installed as the reviewed profile: label_kinds
    (a string, "" for none), plain_names ("off") and not_codes (a string). A setting left None stays as it is."""
    text = test_support.fixture_text(test_support.PROFILE)
    if label_kinds is not None:
        text = text.replace('label_kinds = "fix feature feat research docs refactor chore test"',
                            'label_kinds = "%s"' % label_kinds, 1)
    extra = ""
    if plain_names is not None:
        extra += 'plain_names = "%s"\n' % plain_names
    if not_codes is not None:
        extra += 'not_codes = "%s"\n' % not_codes
    text = text.replace('commit_policy = ".commitlintrc.json"', extra + 'commit_policy = ".commitlintrc.json"', 1)
    path = os.path.join(h.home, "tmp", "factory-plain-names.toml")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    h.use_profile(name=path)


class PlainNamesTest(HarnessTest):
    """ship.sh checks the commit subject (the message file's first line) straight after the loader, so a refusal
    stages, commits and fetches nothing."""

    def ship(self, subject, *mode, trailer="", **extra):
        with open(self.h.message, "w", encoding="utf-8") as handle:
            handle.write(subject + "\n" + trailer)
        return self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", *mode, **extra)

    def refused(self, run):
        """A refusal: exit 1, the check's own fault and the script's line, and no git call that changes anything."""
        self.assertEqual(run.code, 1, run.pin())
        self.assertIn("line 1: the code ", run.stderr)
        self.assertIn("ship: the commit subject fails the plain-name check", run.stderr)
        self.assertEqual(self.h.git(self.h.wt, "rev-parse", "HEAD"), self.h.next_sha)
        for line in run.trace:
            self.assertFalse(line.startswith(("git add", "git fetch", "git rebase", "git reset", "git -c ")), line)

    def test_a_bare_code_in_the_subject_is_refused_before_anything_is_staged(self):
        self.refused(self.ship("feat: ship the scheduler pilot PD3"))

    def test_an_amend_is_checked_before_any_fetch_or_rebase(self):
        self.refused(self.ship("feat: ship the scheduler pilot PD3", "amend"))

    def test_a_code_in_one_trailing_bracket_passes_and_the_trailer_line_is_never_read(self):
        run = self.ship("test: ship the fixture (PLAN-SF-020 PD3)", trailer="\nSoftware-Factory-Metadata: PD3 x\n")
        self.assertEqual(run.code, 0, run.pin())
        self.assertIn("Plain labels OK: test: ship the fixture (PLAN-SF-020 PD3)\n", run.stdout)

    def test_a_profile_with_an_empty_label_kinds_is_refused_naming_the_fix(self):
        checks_profile(self.h, label_kinds="")
        run = self.ship("feat: ship the scheduler pilot PD3")
        self.assertNotEqual(run.code, 0, run.pin())
        self.assertIn("delete the line to take the default", run.stderr)
        self.assertFalse([line for line in run.trace if "plan_labels.py" in line])

    def test_a_reviewed_profile_that_turns_the_check_off_prints_the_line_and_goes_on(self):
        checks_profile(self.h, plain_names="off")
        run = self.ship("feat: ship the scheduler pilot PD3")
        self.assertEqual(run.code, 0, run.pin())
        self.assertIn('Plain names: a reviewed profile turned the checks off (checks.plain_names = "off")\n',
                      run.stdout)

    def test_the_worktree_s_own_profile_cannot_turn_the_check_off(self):
        """The reviewed profile says on; a factory.toml in the worktree says off: the bare code is still refused."""
        self.h._write("Projects/example.git/wt-ship/factory.toml", '[checks]\nplain_names = "off"\nlabel_kinds = ""\n')
        self.refused(self.ship("feat: ship the scheduler pilot PD3"))

    def test_the_commit_policy_widens_not_codes_to_either_case_and_a_missing_one_is_skipped(self):
        checks_profile(self.h, not_codes="H264")
        subject = "test: decode h264 streams again"
        self.refused(self.ship(subject))  # no policy file in the worktree: exact case, so h264 is a code
        self.h._write("Projects/example.git/wt-ship/.commitlintrc.json", LOWER_CASE_POLICY)
        self.h.forget_trace()
        run = self.ship(subject)
        self.assertEqual(run.code, 0, run.pin())

    def test_a_commit_policy_that_is_not_json_is_refused_and_nothing_is_committed(self):
        self.h._write("Projects/example.git/wt-ship/.commitlintrc.json", "not json\n")
        run = self.ship("test: ship the fixture")
        self.assertEqual((run.code, self.h.git(self.h.wt, "rev-parse", "HEAD")), (1, self.h.next_sha), run.pin())
        self.assertIn("ship: the commit subject fails the plain-name check", run.stderr)
        self.assertFalse([line for line in run.trace if line.startswith(("git add", "git fetch"))])


class MergedDeliveryTest(HarnessTest):
    """ship.sh stops, after the profile load and the plain-name check and before its own fetch, when its attempt
    folder holds a delivery note that names a merge commit or cannot be read."""

    def ship(self, *mode):
        return self.h.run("ship.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", *mode)

    def note(self):
        return os.path.join(self.h.attempt, "delivery.json")

    def line(self):
        return ("ship: %s has a delivery note (%s) that names a merge commit or cannot be read: a merged delivery's "
                "records are never rewritten; ship follow-up work under a new slug (nothing staged or written)\n"
                % (test_support.SLUG, self.note().replace(self.h.home, "~")))  # a run's text shows the home as ~

    def seed_merged(self):
        os.makedirs(self.h.attempt, exist_ok=True)
        self.h.deliver("ab" * 20)
        with open(os.path.join(self.h.attempt, "admission.json"), "w") as handle:
            handle.write("MERGED\n")

    def folder(self):
        """The attempt folder as it is: each name with its bytes (a link or a FIFO by its kind, never read)."""
        out = {}
        for name in sorted(os.listdir(self.h.attempt)):
            path = os.path.join(self.h.attempt, name)
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as handle:
                    out[name] = handle.read()
            else:
                out[name] = "link" if os.path.islink(path) else "other"
        return out

    def stopped(self, run, seeded):
        self.assertEqual((run.code, run.stderr), (1, self.line()), run.pin())
        self.assertEqual(self.h.git(self.h.wt, "rev-parse", "HEAD"), self.h.next_sha)
        for line in run.trace:
            self.assertFalse(line.startswith(("git fetch", "git add", "git rebase", "git reset", "git -c ")), line)
            self.assertNotIn("build_record.py", line)
            self.assertNotIn("docs_precheck.py", line)
        self.assertEqual(self.folder(), seeded)

    def test_a_merged_delivery_stops_ship_before_its_fetch_and_writes_nothing(self):
        self.seed_merged()
        seeded = self.folder()
        self.stopped(self.ship(), seeded)

    def test_an_amend_of_a_merged_delivery_stops_before_any_fetch_or_rebase(self):
        self.seed_merged()
        seeded = self.folder()
        self.stopped(self.ship("amend"), seeded)

    def test_an_unreadable_note_stops_ship_and_an_empty_one_ships_as_before(self):
        os.makedirs(self.h.attempt, exist_ok=True)
        os.symlink("nowhere", self.note())  # dangling
        self.stopped(self.ship(), self.folder())
        os.unlink(self.note())
        os.mkfifo(self.note())  # opening it would block: it is never opened
        self.stopped(self.ship(), self.folder())
        os.unlink(self.note())
        with open(self.note(), "w") as handle:
            handle.write('{"commit": ""}')
        self.h.forget_trace()
        self.assertEqual(self.ship().pin(), NORMAL)


if __name__ == "__main__":
    unittest.main()
