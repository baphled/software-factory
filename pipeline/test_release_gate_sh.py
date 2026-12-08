"""release_gate.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for a release that is due and succeeds, one whose dry run is refused, and nothing due, on
the stub harness in test_support.py. Nothing reaches GitHub or the real ~/Dropbox. A change to release_gate.sh or
release_gate.py changes these records on purpose.

What the fixture gives it: the bare `~/Projects/example.git` with its `main` worktree, `origin/next` one commit
(NEXT) ahead of `origin/main` (MAIN); the plans folder's `RELEASE-SETS.json` naming one set of one packet; and,
when a release is due, the packet's `delivery.json` naming NEXT. The release tool is a stand-in committed under
`scripts/` on next: it prints one line, tags `v0.1.0` and pushes it on a real release, and exits with
`RELEASE_CLI_RC`. The `date` stub answers 2026-12-07, so the log folder is the same every run.

The project in code (job project-agnostic): release_gate.sh names no project. It takes the worktree of the delivery
(attest.sh passes it) and reads the profile (the six lines after its own: `profile.py env`, then the loader's git
calls) for the repository, the evidence folder with its plans and attempts, the release sets file, the release
worktree and the scratch folder; FACTORY_HOME names the home when no worktree is given. The release tool itself,
the branches and the wait are NOT extracted yet (job release-tool-extraction): `scripts.release_cli`, `next` and
`main` are still this script's own. release_gate.py reads the profile itself (the loader's git calls follow its
line) and compares against the profile's branches, refs/remotes/origin/next and origin/main. The fixture project is
the example of `testdata/example-profile.toml`, which the harness installs as its profile (test_support.py): so
every path in these records is the profile's. A failed release now says so instead of printing the released line
with an empty tag.
"""
import os
import unittest

import test_support
from test_support import HarnessTest, record
from test_ship_sh import LOADER, LOOKUP

RELEASE_GATE_PY = ('python3 -B ~/.cache/example-pipeline/release_gate.py --worktree ~/Projects/example.git/wt-ship '
                   '--sets ~/evidence/example/Knowledge/Plans/RELEASE-SETS.json '
                   '--attempts ~/evidence/example/Metadata/attempts --repo ~/Projects/example.git\n'
                   + "\n".join(LOADER))
DUE = '{"packets": ["P/fixture"], "set": "S1", "unreleased": ["P/fixture"]}'
LOG = "~/evidence/example/Metadata/attempts/2026-12-07-release-gate"

NORMAL = record("""\
exit 0
--- stdout
RELEASE DUE:
@DUE@
release_cli: dry run of ~/Projects/example.git/main
release_cli: release of ~/Projects/example.git/main
RELEASED: v0.1.0; a separate QA review observes it (PLAN-SDLC-001)
--- stderr
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
git -C ~/Projects/example.git fetch -q origin next main
@RELEASE_GATE_PY@
git -C ~/Projects/example.git merge-base --is-ancestor NEXT refs/remotes/origin/next
git -C ~/Projects/example.git merge-base --is-ancestor NEXT refs/remotes/origin/main
date -u +%Y-%m-%d
git -C ~/Projects/example.git rev-parse origin/next
gh api repos/example/project/commits/NEXT/check-runs --jq [.check_runs[]|select(.status!="completed")]|length
git status --porcelain --untracked-files=no
git switch -q main
git merge -q --ff-only origin/main
git -C ~/Projects/example.git archive origin/next scripts
python3 -B -m scripts.release_cli --worktree ~/Projects/example.git/main --dry-run
python3 -B -m scripts.release_cli --worktree ~/Projects/example.git/main
git -C ~/Projects/example.git/main tag v0.1.0
git -C ~/Projects/example.git/main push -q origin v0.1.0
git -C ~/Projects/example.git fetch -q --tags origin main
git -C ~/Projects/example.git describe --tags --abbrev=0 origin/main
""", LOOKUP="\n".join(LOOKUP), RELEASE_GATE_PY=RELEASE_GATE_PY, DUE=DUE)

DRY_RUN_REFUSED = record("""\
exit 2
--- stdout
RELEASE DUE:
@DUE@
release_cli: dry run of ~/Projects/example.git/main
--- stderr
release gate: dry run refused (exit 2); see ~/evidence/example/Metadata/attempts/2026-12-07-release-gate/dry-run.log
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
git -C ~/Projects/example.git fetch -q origin next main
@RELEASE_GATE_PY@
git -C ~/Projects/example.git merge-base --is-ancestor NEXT refs/remotes/origin/next
git -C ~/Projects/example.git merge-base --is-ancestor NEXT refs/remotes/origin/main
date -u +%Y-%m-%d
git -C ~/Projects/example.git rev-parse origin/next
gh api repos/example/project/commits/NEXT/check-runs --jq [.check_runs[]|select(.status!="completed")]|length
git status --porcelain --untracked-files=no
git switch -q main
git merge -q --ff-only origin/main
git -C ~/Projects/example.git archive origin/next scripts
python3 -B -m scripts.release_cli --worktree ~/Projects/example.git/main --dry-run
""", LOOKUP="\n".join(LOOKUP), RELEASE_GATE_PY=RELEASE_GATE_PY, DUE=DUE)

NOTHING_DUE = record("""\
exit 0
--- stdout
release gate: no release set is complete and unreleased
--- stderr
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
git -C ~/Projects/example.git fetch -q origin next main
@RELEASE_GATE_PY@
""", LOOKUP="\n".join(LOOKUP), RELEASE_GATE_PY=RELEASE_GATE_PY)


class ReleaseGateTest(HarnessTest):
    def deliver(self):
        self.h.deliver(self.h.next_sha)

    def test_a_due_set_is_released_from_the_main_worktree(self):
        self.deliver()
        run = self.h.run("release_gate.sh", self.h.wt)
        self.assertEqual(run.pin(), NORMAL)
        origin = os.path.join(self.h.home, "Projects", "origin.git")
        log = os.path.join(self.h.home, "evidence", "example", "Metadata", "attempts", "2026-12-07-release-gate")
        self.assertEqual((sorted(os.listdir(log)), self.h.git(origin, "tag", "-l"),
                         self.h.git(self.h.main_wt, "branch", "--show-current")),
                         (["dry-run.log", "due.jsonl", "release.log"], "v0.1.0", "main"))

    def test_a_refused_dry_run_stops_before_the_release(self):
        self.deliver()
        run = self.h.run("release_gate.sh", self.h.wt, RELEASE_CLI_RC="2")
        self.assertEqual(run.pin(), DRY_RUN_REFUSED)
        self.assertEqual(self.h.git(self.h.root, "tag", "-l"), "")

    def test_nothing_due_exits_zero_after_the_fetch_and_the_check(self):
        self.assertEqual(self.h.run("release_gate.sh", self.h.wt).pin(), NOTHING_DUE)

    def test_a_failed_release_says_so_and_never_prints_the_released_line(self):
        """The stand-in on next answers the dry run and fails the release itself (the fixture's exits with one code
        for both, which is the refused dry run above)."""
        clone = os.path.join(self.h.home, "next-mover")
        self.h.git(self.h.home, "clone", "-q", "-b", "next", os.path.join(self.h.home, "Projects", "origin.git"),
                   clone)
        self.h._write("next-mover/scripts/release_cli.py", test_support.RELEASE_CLI.replace(
            'sys.exit(int(os.environ.get("RELEASE_CLI_RC", "0")))', "sys.exit(0 if dry else 1)"))
        self.h.git(clone, "commit", "-q", "-am", "the release fails")
        self.h.git(clone, "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        self.deliver()
        run = self.h.run("release_gate.sh", self.h.wt)
        self.assertEqual((run.code, run.stdout), (1, "RELEASE DUE:\n%s\nrelease_cli: dry run of "
                         "~/Projects/example.git/main\nrelease_cli: release of ~/Projects/example.git/main\n" % DUE))
        self.assertEqual(run.stderr, "release gate: release failed (exit 1); see ~/evidence/example/Metadata/attempts/"
                         "2026-12-07-release-gate/release.log\n")
        self.assertEqual(run.trace[-4:], ["python3 -B -m scripts.release_cli --worktree "
                                         "~/Projects/example.git/main --dry-run",
                                         "python3 -B -m scripts.release_cli --worktree ~/Projects/example.git/main",
                                         "git -C ~/Projects/example.git/main tag v0.1.0",
                                         "git -C ~/Projects/example.git/main push -q origin v0.1.0"])
        # ... the stand-in tagged and pushed before it exited 1; the script then fetched no tags and described none.

    def test_with_no_worktree_and_no_home_named_nothing_is_run(self):
        run = self.h.run("release_gate.sh")
        self.assertEqual((run.code, run.stdout), (4, ""), run.pin())
        self.assertEqual(run.stderr, "profile: no home: neither a worktree nor FACTORY_HOME names a project; run "
                         "install.sh --project DIR or pass --worktree\n")
        self.assertEqual(run.trace, ["release_gate.sh",
                                     "python3 -I ~/Projects/software-factory/pipeline/profile.py env"])


if __name__ == "__main__":
    unittest.main()
