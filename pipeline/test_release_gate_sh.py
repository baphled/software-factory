"""release_gate.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for a release that is due and succeeds, one whose dry run is refused, and nothing due, on
the stub harness in test_support.py. Nothing reaches GitHub or the real ~/Dropbox. A change to release_gate.sh or
release_gate.py changes these records on purpose.

What the fixture gives it: the bare `~/Projects/FlowState.git` with its `main` worktree, `origin/next` one commit
(NEXT) ahead of `origin/main` (MAIN); `Knowledge/Plans/RELEASE-SETS.json` naming one set of one packet; and, when
a release is due, the packet's `delivery.json` naming NEXT. The release tool is a stand-in committed under
`scripts/` on next: it prints one line, tags `v0.1.0` and pushes it on a real release, and exits with
`RELEASE_CLI_RC`. The `date` stub answers 2026-12-07, so the log folder is the same every run.
"""
import os
import unittest

from test_support import HarnessTest, record

RELEASE_GATE_PY = ('python3 -B ~/.cache/flowstate-pipeline/release_gate.py --sets '
                   '~/Dropbox/FlowState/Knowledge/Plans/RELEASE-SETS.json '
                   '--attempts ~/Dropbox/FlowState/Metadata/attempts --repo ~/Projects/FlowState.git')
DUE = '{"packets": ["P/fixture"], "set": "S1", "unreleased": ["P/fixture"]}'
LOG = "~/Dropbox/FlowState/Metadata/attempts/2026-12-07-release-gate"

NORMAL = record("""\
exit 0
--- stdout
RELEASE DUE:
@DUE@
release_cli: dry run of ~/Projects/FlowState.git/main
release_cli: release of ~/Projects/FlowState.git/main
RELEASED: v0.1.0; a separate QA review observes it (PLAN-SDLC-001)
--- stderr
--- trace
release_gate.sh
git -C ~/Projects/FlowState.git fetch -q origin next main
@RELEASE_GATE_PY@
git -C ~/Projects/FlowState.git merge-base --is-ancestor NEXT origin/next
git -C ~/Projects/FlowState.git merge-base --is-ancestor NEXT origin/main
date -u +%Y-%m-%d
git -C ~/Projects/FlowState.git rev-parse origin/next
gh api repos/baphled/FlowState/commits/NEXT/check-runs --jq [.check_runs[]|select(.status!="completed")]|length
git status --porcelain --untracked-files=no
git switch -q main
git merge -q --ff-only origin/main
git -C ~/Projects/FlowState.git archive origin/next scripts
python3 -B -m scripts.release_cli --worktree ~/Projects/FlowState.git/main --dry-run
python3 -B -m scripts.release_cli --worktree ~/Projects/FlowState.git/main
git -C ~/Projects/FlowState.git/main tag v0.1.0
git -C ~/Projects/FlowState.git/main push -q origin v0.1.0
git -C ~/Projects/FlowState.git fetch -q --tags origin main
git -C ~/Projects/FlowState.git describe --tags --abbrev=0 origin/main
""", RELEASE_GATE_PY=RELEASE_GATE_PY, DUE=DUE)

DRY_RUN_REFUSED = record("""\
exit 2
--- stdout
RELEASE DUE:
@DUE@
release_cli: dry run of ~/Projects/FlowState.git/main
--- stderr
release gate: dry run refused (exit 2); see ~/Dropbox/FlowState/Metadata/attempts/2026-12-07-release-gate/dry-run.log
--- trace
release_gate.sh
git -C ~/Projects/FlowState.git fetch -q origin next main
@RELEASE_GATE_PY@
git -C ~/Projects/FlowState.git merge-base --is-ancestor NEXT origin/next
git -C ~/Projects/FlowState.git merge-base --is-ancestor NEXT origin/main
date -u +%Y-%m-%d
git -C ~/Projects/FlowState.git rev-parse origin/next
gh api repos/baphled/FlowState/commits/NEXT/check-runs --jq [.check_runs[]|select(.status!="completed")]|length
git status --porcelain --untracked-files=no
git switch -q main
git merge -q --ff-only origin/main
git -C ~/Projects/FlowState.git archive origin/next scripts
python3 -B -m scripts.release_cli --worktree ~/Projects/FlowState.git/main --dry-run
""", RELEASE_GATE_PY=RELEASE_GATE_PY, DUE=DUE)

NOTHING_DUE = record("""\
exit 0
--- stdout
release gate: no release set is complete and unreleased
--- stderr
--- trace
release_gate.sh
git -C ~/Projects/FlowState.git fetch -q origin next main
@RELEASE_GATE_PY@
""", RELEASE_GATE_PY=RELEASE_GATE_PY)


class ReleaseGateTest(HarnessTest):
    def deliver(self):
        self.h.deliver(self.h.next_sha)

    def test_a_due_set_is_released_from_the_main_worktree(self):
        self.deliver()
        run = self.h.run("release_gate.sh")
        self.assertEqual(run.pin(), NORMAL)
        origin = os.path.join(self.h.home, "Projects", "origin.git")
        log = os.path.join(self.h.home, "Dropbox", "FlowState", "Metadata", "attempts", "2026-12-07-release-gate")
        self.assertEqual((sorted(os.listdir(log)), self.h.git(origin, "tag", "-l"),
                         self.h.git(self.h.main_wt, "branch", "--show-current")),
                         (["dry-run.log", "due.jsonl", "release.log"], "v0.1.0", "main"))

    def test_a_refused_dry_run_stops_before_the_release(self):
        self.deliver()
        run = self.h.run("release_gate.sh", RELEASE_CLI_RC="2")
        self.assertEqual(run.pin(), DRY_RUN_REFUSED)
        self.assertEqual(self.h.git(self.h.root, "tag", "-l"), "")

    def test_nothing_due_exits_zero_after_the_fetch_and_the_check(self):
        self.assertEqual(self.h.run("release_gate.sh").pin(), NOTHING_DUE)


if __name__ == "__main__":
    unittest.main()
