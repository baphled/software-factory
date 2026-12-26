"""release_gate.sh as it runs today, recorded not designed (8 December 2026): the commands it runs in order, what it
prints and how it exits, for a release that is due and succeeds, one whose dry run is refused, one whose Release
workflow fails, a dry run only, and nothing due, on the stub harness in test_support.py. Nothing reaches GitHub or
the real ~/Dropbox. A change to release_gate.sh or to the release tool changes these records on purpose.

What the fixture gives it: the bare `~/Projects/example.git` with its `main` worktree, `origin/next` ahead of
`origin/main` (MAIN): the harness's own commit (PREV, the head of `wt-ship`) and, on top of it, the release tool
committed under `pipeline/` (NEXT), since the gate runs the tool from an export of the integration branch; the
plans folder's `RELEASE-SETS.json` naming one set of one packet; and, when a release is due, the packet's
`delivery.json` naming PREV. The forge is the stub gh of test_release_tool_forge.py, first on PATH in the
harness's home: next cannot be protected (403), so the profile's checks are the required ones and the candidate's
check runs carry them; main is protected, lifted and restored; and a post-receive hook on the origin is the
Release workflow, which gives the pushed merge its `chore(release): 0.1.0 [skip ci]` commit and its tag. The
`date` stub answers 2026-12-07, so the gate's log folder is the same every run; the tool's records are named for
the real day (DATE below).

The project in code (job project-agnostic, job release-tool-extraction): release_gate.sh names no project and no
branch. It takes the worktree of the delivery (attest.sh passes it) and reads the profile (the six lines after
its own: `profile.py env`, then the loader's git calls) for the repository, both branches and their remote, the
evidence folder with its plans and attempts, the release sets file, the release worktree and the scratch folder;
FACTORY_HOME names the home when no worktree is given. release_gate.py reads the profile itself and compares
against its branches; it and release_policy.py are asked about the repository, never the delivery's worktree, and
the tool and the live sync are not handed this repository's default home (job fix-automatic-release-finds-its-homes). A due set on an integration branch that holds no pipeline/release_cli.py is refused at the
gate's own check of the ref, before any check run is waited for and before the release worktree is touched.
The tool then does what the first project's release did: reads the same profile from the
release worktree, fetches, checks the worktree, resolves the candidate, the required checks and the protection
(403 on next: the profile's checks), merges --no-ff, pushes --no-verify, waits for the Release run, verifies the
bot commit and its tag, and restores the protection with a read-back. A failed release never prints the
released line.
"""
import json
import os
import time
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timezone

import test_release_tool_forge as forge
import test_support
from test_support import HarnessTest, record
from test_ship_sh import LOADER, LOOKUP

RELEASE_GATE_PY = ('python3 -B ~/.cache/example-pipeline/release_gate.py --worktree ~/Projects/example.git '
                   '--sets ~/evidence/example/Knowledge/Plans/RELEASE-SETS.json '
                   '--attempts ~/evidence/example/Metadata/attempts --repo ~/Projects/example.git\n'
                   + "\n".join(line.replace("example.git/wt-ship rev-parse", "example.git rev-parse") for line in LOADER))
DUE = '{"packets": ["P/fixture"], "set": "S1", "unreleased": ["P/fixture"]}'
LOG = "~/evidence/example/Metadata/attempts/2026-12-07-release-gate"
TOOL_DRY = ("python3 -B ~/.cache/example-scratch/release-tool.XXXXXX/pipeline/release_cli.py "
            "--worktree ~/Projects/example.git/main --dry-run")
TOOL_RUN = ("python3 -B ~/.cache/example-scratch/release-tool.XXXXXX/pipeline/release_cli.py "
            "--worktree ~/Projects/example.git/main")
DRY_RECORD = "release record: ~/evidence/example/Metadata/attempts/DATE-release-dryrun-NEXT[:12]"
MAIN_WT = "~/Projects/example.git/main"
SLUG = "example/project"
MESSAGE = "Merge branch 'next' into main for release"
GREEN = json.dumps({"total_count": 3, "check_runs": [  # the profile's three checks on the candidate
    {"name": name, "status": "completed", "conclusion": "success"}
    for name in ("Lint & Format", "Test (ubuntu-latest)", "Build")]})
RED = json.dumps({"total_count": 3, "check_runs": [
    {"name": name, "status": "completed", "conclusion": "failure" if name == "Build" else "success"}
    for name in ("Lint & Format", "Test (ubuntu-latest)", "Build")]})
RUN_FAILED = json.dumps({"workflow_runs": [{"name": "Release", "status": "completed", "conclusion": "failure"}]})

TOOL_LOAD = [line.replace("~/Projects/example.git/wt-ship", MAIN_WT) for line in LOOKUP[1:]]
GATE_CHECK = [
    "git -C ~/Projects/example.git fetch -q origin next main",
    RELEASE_GATE_PY,
    "git -C ~/Projects/example.git merge-base --is-ancestor PREV refs/remotes/origin/next",
    "git -C ~/Projects/example.git merge-base --is-ancestor PREV refs/remotes/origin/main",
    # A due set with no tool on the integration branch stops here: before any check is waited for and before the
    # release worktree is touched.
    "git -C ~/Projects/example.git cat-file -e refs/remotes/origin/next:pipeline/release_cli.py",
    "date -u +%Y-%m-%d",
    "git -C ~/Projects/example.git rev-parse refs/remotes/origin/next",
    "gh api repos/%s/commits/NEXT/check-runs --jq [.check_runs[]|select(.status!=\"completed\")]|length" % SLUG,
    "git status --porcelain --untracked-files=no",
    "git switch -q main",
    "git merge -q --ff-only refs/remotes/origin/main",
    "git -C ~/Projects/example.git archive refs/remotes/origin/next pipeline",
]
# What the tool does before anything is lifted, in a dry run and in a release alike.
PREPARE = TOOL_LOAD + [
    "gh api repos/%s" % SLUG,
    "gh api repos/%s/branches/next" % SLUG,
    "git fetch -q origin next main",
    "git branch --show-current",
    "git status --porcelain",
    "git rev-parse HEAD",
    "git rev-parse refs/remotes/origin/main",
    "gh api repos/%s" % SLUG,
    "gh api repos/%s/branches/next" % SLUG,
    "git merge-base --is-ancestor NEXT refs/remotes/origin/next",
    "git merge-base --is-ancestor NEXT refs/remotes/origin/main",
    "gh api repos/%s/branches/next/protection" % SLUG,
    "gh api repos/%s/commits/NEXT/status" % SLUG,
    "gh api repos/%s/commits/NEXT/check-runs" % SLUG,
    "gh api repos/%s" % SLUG,
    "gh api repos/%s/branches/main" % SLUG,
    "git rev-list --format=%B%x00 --no-commit-header OLD..NEXT",
    "gh api repos/%s/branches/main/protection" % SLUG,
]
DRY_RUN = PREPARE + ["git log --oneline refs/remotes/origin/main..NEXT"]
AFTER = ["git -C ~/Projects/example.git fetch -q --tags origin main",
         "git -C ~/Projects/example.git describe --tags --abbrev=0 refs/remotes/origin/main",
         "git -C ~/Projects/example.git describe --tags --abbrev=0 v0.1.0^",
         "python3 -B ~/.cache/example-scratch/release-tool.XXXXXX/pipeline/release_notes.py  v0.1.0 --repo ~/Projects/example.git "
         "--attempts ~/evidence/example/Metadata/attempts --evidence ~/evidence/example --trailer Project-Metadata "
         "--out ~/evidence/example/Metadata/attempts/2026-12-07-release-gate/release-notes.md",
         "git -C ~/Projects/example.git log --no-merges --reverse --format=%h<RN-FIELD>%s<RN-FIELD>%B<RN-END> v0.1.0"]
RELEASE = PREPARE + [
    "gh api --method PUT repos/%s/branches/main/protection --input -" % SLUG,
    "gh api repos/%s" % SLUG,
    "gh api repos/%s/branches/main" % SLUG,
    "git merge --no-ff -m %s NEXT" % MESSAGE,
    "git rev-parse HEAD",
    "git rev-list --parents -n 1 MERGE",
    "git rev-list OLD..NEXT",
    "git merge-base --is-ancestor NEXT HEAD",
    "git merge-base --is-ancestor PREV HEAD",
    "git push --no-verify origin MERGE:refs/heads/main",
    "gh api repos/%s/actions/runs?head_sha=MERGE" % SLUG,
    "git fetch origin main",
    "git log -1 --format=%s refs/remotes/origin/main",
    "gh api repos/%s/git/ref/tags/v0.1.0" % SLUG,
    "git rev-parse refs/remotes/origin/main",
    "gh api --method PUT repos/%s/branches/main/protection --input -" % SLUG,
    "gh api repos/%s/branches/main/protection" % SLUG,
]
# Labels are the harness's (test_support.Harness.normalise): MAIN and NEXT are what origin holds when the record
# is read. After a release the forge's main is the bot commit (MAIN), the merge is named MERGE and the main it
# merged into OLD; when the Release workflow failed, nothing fetched the bot commit into the repository, so
# origin/main is still the merge (MAIN); when nothing was pushed (a dry run only, a refused dry run) MAIN is the
# main the candidate is compared with.
REFUSED_PREPARE = PREPARE[:19]  # up to the candidate's check runs: the red one refuses before the rest
DRY_RUN_UNPUSHED = [line.replace("OLD..NEXT", "MAIN..NEXT") for line in DRY_RUN]
FAILED_RELEASE = [line.replace("MERGE", "MAIN")
                  for line in RELEASE[:len(PREPARE) + 11] + RELEASE[len(PREPARE) + 15:]]  # pushed, then failed
REFUSED = ("release refused: candidate not green on required checks [Build]: NEXT\n")

NORMAL = record("""\
exit 0
--- stdout
RELEASE DUE:
@DUE@
PREV[:7] next
$ git merge --no-ff -m 'Merge branch 'next' into main for release' NEXT
$ git push --no-verify origin <merge>:refs/heads/main
protection on main would be lifted (dry-run-put.json) and restored with a read-back
@DRY_RECORD@
release record: ~/evidence/example/Metadata/attempts/DATE-release-v0.1.0
RELEASED: v0.1.0
--- stderr
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
@GATE_CHECK@
@TOOL_DRY@
@DRY_RUN@
@TOOL_RUN@
@RELEASE@
@AFTER@
""", LOOKUP="\n".join(LOOKUP), GATE_CHECK="\n".join(GATE_CHECK), TOOL_DRY=TOOL_DRY, DRY_RUN="\n".join(DRY_RUN),
   TOOL_RUN=TOOL_RUN, RELEASE="\n".join(RELEASE), AFTER="\n".join(AFTER), DUE=DUE, DRY_RECORD=DRY_RECORD)

DRY_RUN_REFUSED = record("""\
exit 2
--- stdout
RELEASE DUE:
@DUE@
@REFUSED@
release record: @REFUSED_RECORD@
--- stderr
@REFUSED_LINE@
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
@GATE_CHECK@
@TOOL_DRY@
@REFUSED_PREPARE@
""", LOOKUP="\n".join(LOOKUP), GATE_CHECK="\n".join(GATE_CHECK), TOOL_DRY=TOOL_DRY, PREPARE="\n".join(PREPARE),
   REFUSED_PREPARE="\n".join(REFUSED_PREPARE),
   REFUSED=REFUSED.strip(), DUE=DUE, REFUSED_RECORD="~/evidence/example/Metadata/attempts/DATE-release-dryrun-failed-NEXT[:12]", REFUSED_LINE="release gate: dry run refused (exit 2); see %s/dry-run.log" % LOG)

DRY_ONLY = record("""\
exit 0
--- stdout
RELEASE DUE:
@DUE@
PREV[:7] next
$ git merge --no-ff -m 'Merge branch 'next' into main for release' NEXT
$ git push --no-verify origin <merge>:refs/heads/main
protection on main would be lifted (dry-run-put.json) and restored with a read-back
@DRY_RECORD@
release gate: dry run only (RELEASE_GATE_DRY=1)
--- stderr
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
@GATE_CHECK@
@TOOL_DRY@
@DRY_RUN@
""", LOOKUP="\n".join(LOOKUP), GATE_CHECK="\n".join(GATE_CHECK), TOOL_DRY=TOOL_DRY,
   DRY_RUN="\n".join(DRY_RUN_UNPUSHED), DUE=DUE, DRY_RECORD=DRY_RECORD)

RELEASE_FAILED = record("""\
exit 2
--- stdout
RELEASE DUE:
@DUE@
PREV[:7] next
$ git merge --no-ff -m 'Merge branch 'next' into main for release' NEXT
$ git push --no-verify origin <merge>:refs/heads/main
protection on main would be lifted (dry-run-put.json) and restored with a read-back
@DRY_RECORD@
release refused: Release workflow concluded failure
release record: @FAILED_RECORD@
--- stderr
@FAILED_LINE@
--- trace
release_gate.sh ~/Projects/example.git/wt-ship
@LOOKUP@
@GATE_CHECK@
@TOOL_DRY@
@DRY_RUN@
@TOOL_RUN@
@RELEASE@
""", LOOKUP="\n".join(LOOKUP), GATE_CHECK="\n".join(GATE_CHECK), TOOL_DRY=TOOL_DRY, DRY_RUN="\n".join(DRY_RUN),
   TOOL_RUN=TOOL_RUN, RELEASE="\n".join(FAILED_RELEASE), DUE=DUE, DRY_RECORD=DRY_RECORD,
   FAILED_LINE="release gate: release failed (exit 2); see %s/release.log" % LOG,
   FAILED_RECORD="~/evidence/example/Metadata/attempts/DATE-release-failed-NEXT[:12]")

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

HOLDER = """
import sys, time
import release_cli as cli
with cli.run_lock(sys.argv[1], sys.argv[2]):
    print("held", flush=True)
    time.sleep(120)
"""
SKIPPED = "release gate: another release is running; skipped\n"
STUB_TOOL = """\
import sys
if "--dry-run" in sys.argv:
    print("release: dry run")
    sys.exit(0)
print("release record: %s")
print("release refused: the stub")
sys.exit(%d)
"""


class ReleaseGateTest(HarnessTest):
    def setUp(self):
        super().setUp()
        h = self.h
        self.origin = os.path.join(h.home, "Projects", "origin.git")
        self.next_sha = h.next_sha  # the harness's own next tip: PREV in the records
        # The release tool on next, under pipeline/: the gate runs it from an export of the integration branch.
        clone = os.path.join(h.home, "next-mover")
        h.git(h.home, "clone", "-q", "-b", "next", self.origin, clone)
        os.makedirs(os.path.join(clone, "pipeline"))
        for name in sorted(os.listdir(test_support.HERE)):
            if (name.startswith("release_") and name.endswith(".py")) or name == "profile.py":
                with open(os.path.join(test_support.HERE, name), "rb") as source, \
                        open(os.path.join(clone, "pipeline", name), "wb") as target:
                    target.write(source.read())
        h.git(clone, "add", "-A")
        h.git(clone, "commit", "-q", "-m", "feat: the release tool")
        h.git(clone, "push", "-q", "origin", "next")
        h.git(h.root, "fetch", "-q", "origin")
        h.names["PREV"] = self.next_sha
        # The forge: next cannot be protected, main is; the Release hook on the origin.
        forge.install(os.path.join(h.home, "bin"), h.state, {"main": forge.PROTECTED, "next": "403"})
        forge.install_hook(self.origin)
        self.forge_env = {"GH_FORGE_ORIGIN": self.origin, "GH_FORGE_GIT": h.real["git"], "GH_RUNS": forge.RUN_DONE,
                          "GH_CHECK_RUNS": GREEN}

    def gate(self, *args, **extra):
        """Run the gate on the forge; afterwards the merge and the main it merged into are named in the table, so
        a record reads MERGE and OLD where the run printed their SHAs."""
        self.forge_env.update(extra)
        run = self.h.run("release_gate.sh", *args, **self.forge_env)
        if self.h.git(self.origin, "rev-parse", "refs/heads/main") != self.h.main_sha:  # a release was pushed
            self.h.names["MERGE"] = self.h.git(self.origin, "rev-parse", "refs/heads/main^")
            self.h.names["OLD"] = self.h.git(self.origin, "rev-parse", "refs/heads/main^^1")
        return run

    def pin(self, run):
        """The run's record with the tool's own record folders named for the day they were made as DATE."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return run.pin().replace(today, "DATE")

    def deliver(self):
        self.h.deliver(self.next_sha)

    def hold(self):
        """A second process holding the project's run lock, as `make release` would; returns it once it holds it."""
        holder = subprocess.Popen([sys.executable, "-B", "-c", HOLDER, self.h.pipeline, SLUG], text=True,
                                  stdout=subprocess.PIPE, cwd=test_support.HERE)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline(), "held\n")
        return holder

    def log_folder(self):
        return os.path.join(self.h.tree, "Metadata", "attempts", "2026-12-07-release-gate")

    def replace_tool(self, body):
        """The integration branch's release tool replaced by a stub that answers as `body` says."""
        clone = os.path.join(self.h.home, "next-mover")
        with open(os.path.join(clone, "pipeline", "release_cli.py"), "w") as handle:
            handle.write(body)
        self.h.git(clone, "commit", "-q", "-am", "feat: a stub tool")
        self.h.git(clone, "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        self.h.names.pop("PREV")

    def records(self):
        return sorted(os.listdir(os.path.join(self.h.tree, "Metadata", "attempts")))

    def auto(self, mode, commit="feat: a feature"):
        """The project's profile with `release.auto` set, and one releasable commit on the integration branch that
        the release branch lacks; no release set is complete, so only the policy can release."""
        self.h.use_profile(extra='\n[release]\nauto = "%s"\n' % mode)
        clone = os.path.join(self.h.home, "next-mover")
        self.h.git(clone, "commit", "-q", "--allow-empty", "-m", commit)
        self.h.git(clone, "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        sets = os.path.join(self.h.tree, "Knowledge", "Plans", "RELEASE-SETS.json")
        if os.path.exists(sets):
            os.remove(sets)
        # The forge stub has no pull-request list: answer "none open" and leave every other call to it.
        gh = os.path.join(self.h.home, "bin", "gh")
        if os.path.exists(gh + ".forge"):
            return
        os.rename(gh, gh + ".forge")
        with open(gh, "w") as handle:
            handle.write('#!/bin/bash\n[[ "$*" == "api repos/"*"/pulls?"* ]] && { echo "${GH_PULLS:-[]}"; exit 0; }\n'
                         'exec "$0.forge" "$@"\n')
        os.chmod(gh, 0o755)

    def tags(self):
        return self.h.git(self.origin, "tag", "-l")

    def test_auto_off_never_releases_and_never_asks_the_policy(self):
        self.auto("off")
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags(), run.stdout.splitlines()),
                         (0, "", ["release gate: no release set is complete and unreleased"]))
        self.assertFalse([line for line in run.trace if "release_policy" in line])

    def test_a_profile_without_the_release_table_never_releases_on_its_own(self):
        self.h.git(os.path.join(self.h.home, "next-mover"), "commit", "-q", "--allow-empty", "-m", "feat: a feature")
        self.h.git(os.path.join(self.h.home, "next-mover"), "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        os.remove(os.path.join(self.h.tree, "Knowledge", "Plans", "RELEASE-SETS.json"))
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags()), (0, ""))
        self.assertFalse([line for line in run.trace if "release_policy" in line])

    def test_on_merge_releases_through_the_same_dry_run_and_release_when_every_precondition_holds(self):
        self.auto("on-merge")
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags()), (0, "v0.1.0"), run.pin())
        self.assertIn("RELEASED: v0.1.0", run.stdout)
        self.assertEqual(sorted(os.listdir(self.log_folder())), ["dry-run.log", "due.jsonl", "release-notes.log", "release-notes.md", "release.log"])
        with open(os.path.join(self.log_folder(), "due.jsonl")) as handle:
            answer = json.load(handle)
        self.assertEqual((answer["mode"], answer["go"]), ("on-merge", True))
        self.assertIn("policy_commit", answer)

    def test_on_merge_with_red_checks_does_not_release(self):
        self.auto("on-merge")
        run = self.gate(self.h.wt, GH_CHECK_RUNS=RED)
        self.assertEqual((run.code, self.tags()), (0, ""))
        self.assertIn("release gate: no automatic release (release not due: ci ", run.stdout)
        self.assertEqual(self.h.git(self.h.main_wt, "log", "-1", "--format=%s"), "base")

    def test_an_open_pull_request_does_not_hold_an_automatic_release(self):
        self.auto("on-merge")
        run = self.gate(self.h.wt, GH_PULLS='[{"number": 1}]')
        self.assertEqual((run.code, self.tags()), (0, "v0.1.0"), run.stdout)
        self.assertIn("RELEASED: v0.1.0", run.stdout)

    def test_batch_waits_for_n_releasable_commits(self):
        self.auto("batch(3)")  # the tool's own commit and this one: two releasable commits
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags(), run.stdout.strip()),
                         (0, "", "release gate: no automatic release (batch(3): 2 releasable commits; 3 are needed)"))
        self.h.git(os.path.join(self.h.home, "next-mover"), "commit", "-q", "--allow-empty", "-m", "fix: a third")
        self.h.git(os.path.join(self.h.home, "next-mover"), "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        self.assertEqual((self.gate(self.h.wt).code, self.tags()), (0, "v0.1.0"))

    def test_daily_with_no_release_tag_waits(self):
        self.auto("daily")
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags()), (0, ""))
        self.assertIn("daily: no release tag", run.stdout)

    def test_a_failed_release_pauses_the_next_automatic_one_until_a_release_succeeds(self):
        self.auto("on-merge")
        failed = self.gate(self.h.wt, GH_RUNS=RUN_FAILED)
        self.assertEqual(failed.code, 2)
        self.assertTrue([n for n in self.records() if "-release-failed-" in n])
        tags = self.tags()
        paused = self.gate(self.h.wt)
        self.assertEqual((paused.code, self.tags()), (0, tags))
        self.assertIn("paused: the newest release record", paused.stdout)
        self.assertNotIn("RELEASE DUE", paused.stdout)

    def test_a_pending_record_pauses_it(self):
        self.auto("on-merge")
        os.makedirs(os.path.join(self.h.tree, "Metadata", "attempts", "2026-12-07-release-pending-example"))
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags()), (0, ""))
        self.assertIn("is pending", run.stdout)

    def test_a_held_lock_skips_an_automatic_release_too(self):
        self.auto("on-merge")
        self.hold()
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags(), run.stdout.splitlines()[-1]),
                         (0, "", "release gate: another release is running; skipped"))

    def stub_policy(self, body):
        """The gate's copy of release_policy.py replaced by a Python script that runs `body`."""
        path = os.path.join(self.h.pipeline, "release_policy.py")
        if os.path.islink(path):
            os.remove(path)
        with open(path, "w") as handle:
            handle.write("import sys, pathlib\n" + body + "\n")
        os.chmod(path, 0o755)

    def test_the_policy_is_asked_only_after_the_tips_checks_have_finished(self):
        """The push checks start at the merge and the due check counts a running one as not green, so asking first
        would almost never say go: with a check still running the gate ends exit 2 and never asks."""
        self.auto("on-merge")
        marker = os.path.join(self.h.home, "asked")
        self.stub_policy("pathlib.Path(%r).touch()" % marker)
        run = self.gate(self.h.wt, GH_PENDING="2")
        self.assertEqual((run.code, os.path.exists(marker)), (2, False))
        self.assertIn("still running after 45 minutes", run.stderr)
        self.assertFalse(os.path.exists(self.log_folder()))

    def test_a_no_go_leaves_no_log_folder_and_a_go_names_the_policy_commit(self):
        self.auto("batch(9)")
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, os.listdir(self.log_folder()) if os.path.exists(self.log_folder()) else []),
                         (0, []))
        self.auto("on-merge")
        self.assertEqual(self.gate(self.h.wt).code, 0)
        with open(os.path.join(self.log_folder(), "due.jsonl")) as handle:
            answer = json.load(handle)
        self.assertIsInstance(answer["policy_commit"], str)

    def test_a_policy_that_cannot_decide_or_refuses_the_profile_leaves_a_notice_and_its_exit(self):
        for code in (2, 4):
            shutil.rmtree(self.log_folder(), ignore_errors=True)
            self.auto("on-merge")
            self.stub_policy("print('release policy: stubbed', file=sys.stderr); sys.exit(%d)" % code)
            run = self.gate(self.h.wt)
            self.assertEqual((run.code, self.tags()), (code, ""))
            with open(os.path.join(self.log_folder(), "notice.txt")) as handle:
                self.assertIn("the policy could not decide (exit %d)" % code, handle.read())
            with open(os.path.join(self.log_folder(), "policy.log")) as handle:
                self.assertIn("release policy: stubbed", handle.read())
            self.assertNotIn("due.jsonl", os.listdir(self.log_folder()))

    def test_a_due_set_still_releases_whatever_the_policy_says(self):
        self.h.use_profile(extra='\n[release]\nauto = "off"\n')
        self.deliver()
        self.assertEqual((self.gate(self.h.wt).code, self.tags()), (0, "v0.1.0"))

    def test_a_due_set_is_released_by_the_tool_from_the_release_worktree(self):
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(self.pin(run), NORMAL)
        log = os.path.join(self.h.tree, "Metadata", "attempts", "2026-12-07-release-gate")
        self.assertEqual((sorted(os.listdir(log)), self.h.git(self.origin, "tag", "-l"),
                          self.h.git(self.h.main_wt, "branch", "--show-current"),
                          self.h.git(self.h.main_wt, "log", "-1", "--format=%s")), (
            ["dry-run.log", "due.jsonl", "release-notes.log", "release-notes.md", "release.log"], "v0.1.0", "main", MESSAGE))
        # The release worktree holds the merge; the forge holds the bot commit on top of it and the tag.
        self.assertEqual(self.h.git(self.origin, "log", "--format=%s", "-3", "refs/heads/main").splitlines(), [
            "chore(release): 0.1.0 [skip ci]", MESSAGE, "base"])
        self.assertEqual(self.h.git(self.origin, "rev-parse", "refs/tags/v0.1.0^{commit}"),
                         self.h.git(self.origin, "rev-parse", "refs/heads/main"))

    def test_the_release_s_record_is_sealed_under_the_attempts_folder_with_the_dry_run_s(self):
        self.deliver()
        self.gate(self.h.wt)
        attempts = os.path.join(self.h.tree, "Metadata", "attempts")
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        released = os.path.join(attempts, "%s-release-v0.1.0" % today)
        dry = os.path.join(attempts, "%s-release-dryrun-%s" % (today, self.h.git(self.origin, "rev-parse", "refs/heads/next")[:12]))
        self.assertEqual([name for name in self.records() if "-release-dryrun" in name or "-release-v" in name],
                         sorted([os.path.basename(released), os.path.basename(dry)]))
        with open(os.path.join(released, "seal.json")) as handle:
            seal = json.load(handle)
        self.assertEqual((seal["outcome"], seal["observed"]["protection"]), ("released", "restored"))
        self.assertEqual(sorted(seal["files"]), ["protection-after.json", "protection-backup.json",
                                                 "protection-restore.json", "release.out"])
        self.assertEqual(forge.read_protection(self.h.state, "main")["enforce_admins"], True)  # put back
        self.assertTrue(os.path.exists(os.path.join(dry, "dry-run-put.json")))

    def test_a_refused_dry_run_stops_before_the_release(self):
        self.deliver()
        run = self.gate(self.h.wt, GH_CHECK_RUNS=RED)
        self.assertEqual(self.pin(run), DRY_RUN_REFUSED)
        self.assertEqual((self.h.git(self.origin, "tag", "-l"), self.h.git(self.h.main_wt, "log", "-1",
                         "--format=%s")), ("", "base"))  # nothing merged, nothing pushed
        self.assertEqual(forge.read_protection(self.h.state, "main"), forge.PROTECTED)  # nothing lifted

    def test_release_gate_dry_stops_after_the_dry_run(self):
        self.deliver()
        run = self.gate(self.h.wt, RELEASE_GATE_DRY="1")
        self.assertEqual(self.pin(run), DRY_ONLY)
        self.assertEqual(self.h.git(self.origin, "tag", "-l"), "")

    def with_installer(self, exit_code):
        """next gains a stub pipeline/publisher_install.py that records its arguments and exits `exit_code`."""
        h = self.h
        clone = os.path.join(h.home, "next-mover")
        stub = os.path.join(clone, "pipeline", "publisher_install.py")
        with open(stub, "w") as handle:
            handle.write("import json, os, subprocess, sys\nc = sys.argv[sys.argv.index('--checkout') + 1]\n"
                         "g = lambda *a: subprocess.check_output(('git', '-C', c) + a, text=True).strip()\n"
                         "json.dump([sys.argv[1:], g('rev-parse', 'HEAD'), g('status', '--porcelain'), c], "
                         "open(os.environ['INSTALL_LOG'], 'w'))\nprint('installed stub')\nsys.exit(%d)\n" % exit_code)
        h.git(clone, "add", "-A")
        h.git(clone, "commit", "-q", "-m", "feat: the publisher installer")
        h.git(clone, "push", "-q", "origin", "next")
        h.git(h.root, "fetch", "-q", "origin")
        self.next_sha = h.names["PREV"] = h.git(self.origin, "rev-parse", "refs/heads/next")
        self.install_log = os.path.join(h.home, "install-args")
        self.forge_env["INSTALL_LOG"] = self.install_log

    def test_a_release_is_installed_into_the_publisher_when_the_tool_ships_the_installer(self):
        self.with_installer(0)
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 0)
        with open(self.install_log) as handle:
            argv, head, dirty, checkout = json.load(handle)
        sha = self.h.git(self.origin, "rev-parse", "refs/tags/v0.1.0^{commit}")
        self.assertEqual(argv[:4], ["--release", "v0.1.0", "--commit", sha])
        self.assertEqual(argv[-1], "--go")
        self.assertEqual(argv[argv.index("--source") + 1], self.h.git(self.h.root, "remote", "get-url", "origin"))
        self.assertEqual((head, dirty), (sha, ""))
        self.assertTrue(checkout.startswith(self.h.scratch) and not os.path.exists(checkout))
        self.assertIn("installed stub", run.stdout)

    def test_a_named_live_checkout_leaves_the_publisher_install_to_the_live_sync(self):
        self.with_installer(1)
        self.h.use_profile(extra='\n[release]\nlive_checkout = "%s"\n' % os.path.join(self.h.home, "live"))
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 0, run.pin())
        self.assertFalse(os.path.exists(self.install_log))

    def test_a_failed_publisher_install_is_exit_7_after_the_released_line(self):
        self.with_installer(1)
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 7)
        with open(os.path.join(self.log_folder(), "notice.txt")) as handle:
            self.assertIn("publisher install", handle.read())
        self.assertIn("RELEASED: v0.1.0", run.stdout)
        self.assertIn("is released but the publisher install failed", run.stderr)
        with open(self.install_log) as handle:
            self.assertFalse(os.path.exists(json.load(handle)[3]))

    def test_a_release_writes_its_notes_in_the_log_folder(self):
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 0, run.pin())
        with open(os.path.join(self.log_folder(), "release-notes.md")) as handle:
            self.assertIn("# Release notes:", handle.read())

    def test_a_notes_failure_is_one_warning_and_the_release_stands(self):
        clone = os.path.join(self.h.home, "next-mover")
        with open(os.path.join(clone, "pipeline", "release_notes.py"), "w") as handle:
            handle.write("import sys\nsys.exit(2)\n")
        self.h.git(clone, "add", "-A")
        self.h.git(clone, "commit", "-q", "-m", "feat: a broken notes tool")
        self.h.git(clone, "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        self.next_sha = self.h.names["PREV"] = self.h.git(self.origin, "rev-parse", "refs/heads/next")
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 0, run.pin())
        self.assertIn("RELEASED: v0.1.0", run.stdout)
        self.assertIn("warning: release notes not written", run.stderr)

    def test_a_tool_without_the_installer_runs_no_publisher_install(self):
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 0)
        self.assertNotIn("publisher-install", " ".join(os.listdir(self.log_folder())))

    def test_a_failed_release_workflow_says_so_and_never_prints_the_released_line(self):
        """The merge is pushed and the Release hook commits, but the workflow run fails: the tool restores main,
        records the failure and exits 2; the gate fetches no tags and describes none."""
        self.deliver()
        run = self.gate(self.h.wt, GH_RUNS=RUN_FAILED)
        self.assertEqual(self.pin(run), RELEASE_FAILED)
        self.assertEqual(forge.read_protection(self.h.state, "main")["enforce_admins"], True)
        self.assertEqual([name for name in self.records() if "failed" in name],
                         ["%s-release-failed-%s" % (datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                                                    self.h.git(self.origin, "rev-parse", "refs/heads/next")[:12])])

    def test_a_due_set_with_nothing_releasable_says_so_and_never_runs_the_release_or_prints_the_released_line(self):
        """The tool's dry run answers "nothing to release" (exit 0) when the range holds no releasable commit: the gate
        stops there, runs no release and claims none."""
        clone = os.path.join(self.h.home, "next-mover")
        self.h.git(clone, "commit", "-q", "--amend", "-m", "chore: the release tool")
        self.h.git(clone, "push", "-q", "-f", "origin", "next")
        self.deliver()
        run = self.gate(self.h.wt)
        log = os.path.join(self.h.tree, "Metadata", "attempts", "2026-12-07-release-gate")
        self.assertEqual((run.code, "RELEASED:" in run.stdout, "release gate: nothing to release" in run.stdout,
                          os.path.exists(os.path.join(log, "release.log")), self.h.git(self.origin, "tag", "-l")),
                         (0, False, True, False, ""))

    def test_nothing_due_exits_zero_after_the_fetch_and_the_check(self):
        self.assertEqual(self.gate(self.h.wt).pin(), NOTHING_DUE)

    def test_an_absent_sets_file_is_no_set_due_and_the_gate_exits_zero(self):
        os.remove(os.path.join(self.h.tree, "Knowledge", "Plans", "RELEASE-SETS.json"))
        before = self.records()
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, run.stdout.splitlines()),
                         (0, ["release gate: no release set is complete and unreleased"]))
        self.assertIn("release gate: no release sets file at", run.stderr)
        self.assertIn("no set is due", run.stderr)
        self.assertEqual(self.records(), before)

    def test_an_unreadable_sets_file_still_stops_the_gate(self):
        with open(os.path.join(self.h.tree, "Knowledge", "Plans", "RELEASE-SETS.json"), "w") as handle:
            handle.write("not json")
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 2)
        self.assertIn("release gate: unreadable input:", run.stderr)

    def test_a_held_run_lock_skips_the_dry_run_with_one_line_exit_0_and_no_notice(self):
        self.deliver()
        self.hold()
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, run.stderr), (0, ""))
        self.assertTrue(run.stdout.endswith("\n" + SKIPPED), run.stdout)
        self.assertNotIn("release refused", run.stdout)
        self.assertEqual(sorted(os.listdir(self.log_folder())), ["dry-run.log", "due.jsonl"])  # no notice
        self.assertEqual((self.h.git(self.origin, "tag", "-l"), forge.read_protection(self.h.state, "main")),
                         ("", forge.PROTECTED))
        self.assertEqual([name for name in self.records() if "release-" in name and "release-gate" not in name], [])

    def test_a_lock_taken_between_the_dry_run_and_the_release_skips_the_release(self):
        self.deliver()
        self.replace_tool("import sys\nif '--dry-run' in sys.argv:\n    sys.exit(0)\n"
                          "print('release: another release is running (pid 7 since 2026-12-07T00:00:00Z): nothing done',"
                          " file=sys.stderr)\nsys.exit(2)\n")
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, run.stderr, run.stdout.endswith("\n" + SKIPPED)), (0, "", True), run.stdout)
        self.assertEqual(sorted(os.listdir(self.log_folder())), ["dry-run.log", "due.jsonl", "release.log"])

    def test_a_refused_dry_run_leaves_a_notice_naming_the_exit_and_the_log_to_read(self):
        self.deliver()
        run = self.gate(self.h.wt, GH_CHECK_RUNS=RED)
        self.assertEqual(run.code, 2)
        with open(os.path.join(self.log_folder(), "notice.txt")) as handle:
            notice = handle.read()
        self.assertRegex(notice, r"\Arelease gate: the dry run failed \(exit 2\)\nrecord: \S+/\d{4}-\d\d-\d\d-release-dryrun-"
                                 r"failed-[0-9a-f]{12}\nnext: read %s/dry-run.log\n\Z" % self.log_folder())
        self.assertEqual(sorted(os.listdir(self.log_folder())), ["dry-run.log", "due.jsonl", "notice.txt"])

    def test_a_failed_release_leaves_a_notice_and_the_gate_keeps_its_exit(self):
        self.deliver()
        run = self.gate(self.h.wt, GH_RUNS=RUN_FAILED)
        self.assertEqual(run.code, 2)
        with open(os.path.join(self.log_folder(), "notice.txt")) as handle:
            notice = handle.read()
        self.assertEqual(notice.splitlines()[0], "release gate: the release failed (exit 2)")
        record = notice.splitlines()[1]
        self.assertRegex(record, r"^record: .*/\d{4}-\d\d-\d\d-release-failed-[0-9a-f]{12}$")  # the real record
        self.assertTrue(os.path.isdir(record[len("record: "):]), notice)
        self.assertTrue(notice.endswith("next: read %s/release.log\n" % self.log_folder()), notice)

    def test_a_restore_mismatch_notice_names_the_record_and_the_restore_command(self):
        self.deliver()
        record_dir = os.path.join(self.h.tree, "Metadata", "attempts", "DATE-release-pending-abcdef")
        self.replace_tool(STUB_TOOL % (record_dir, 6))
        run = self.gate(self.h.wt)
        self.assertEqual(run.code, 6)
        with open(os.path.join(self.log_folder(), "notice.txt")) as handle:
            notice = handle.read()
        self.assertEqual(notice, "release gate: the release failed (exit 6)\nrecord: %s\n"
                                 "next: make release-restore RECORD=%s\n" % (record_dir, record_dir))

    def test_a_release_starts_the_live_sync_detached_only_when_the_profile_names_a_live_checkout(self):
        self.deliver()
        self.assertEqual(self.gate(self.h.wt).code, 0)
        self.assertNotIn("sync.log", os.listdir(self.log_folder()))  # off: nothing started

    def test_a_live_checkout_that_is_not_a_checkout_is_refused_by_the_sync_the_release_started(self):
        plain = os.path.join(self.h.home, "not-a-checkout")
        os.makedirs(plain)
        self.h.use_profile(extra='\n[release]\nlive_checkout = "%s"\n' % plain)
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, self.tags()), (0, "v0.1.0"), run.pin())
        self.assertIn("RELEASED: v0.1.0", run.stdout)
        path = os.path.join(self.log_folder(), "sync.log")
        deadline, seen = time.time() + 30, ""
        while time.time() < deadline and "not a git checkout" not in seen:
            time.sleep(0.1)
            if os.path.exists(path):
                with open(path) as handle:
                    seen = handle.read()
        self.assertIn("not a git checkout", seen)

    def test_a_success_the_same_day_clears_the_notice_of_an_earlier_failure(self):
        self.deliver()
        os.makedirs(self.log_folder())
        with open(os.path.join(self.log_folder(), "notice.txt"), "w") as handle:
            handle.write("release gate: the release failed (exit 2)\n")  # an earlier run of the same day
        self.assertEqual(self.gate(self.h.wt).code, 0)
        self.assertNotIn("notice.txt", os.listdir(self.log_folder()))

    def test_no_notice_when_the_release_succeeds_or_nothing_is_due(self):
        self.deliver()
        self.assertEqual(self.gate(self.h.wt).code, 0)
        self.assertNotIn("notice.txt", os.listdir(self.log_folder()))

    def test_a_notice_is_whole_or_absent_when_the_rename_fails_and_the_gate_keeps_its_exit(self):
        self.deliver()
        stub = os.path.join(self.h.home, "bin", "mv")  # the rename fails after the notice was written aside
        with open(stub, "w") as handle:
            handle.write("#!/bin/sh\nexit 1\n")
        os.chmod(stub, 0o755)
        run = self.gate(self.h.wt, GH_RUNS=RUN_FAILED)
        self.assertEqual(run.code, 2)
        self.assertEqual(sorted(os.listdir(self.log_folder())), ["dry-run.log", "due.jsonl", "release.log"])

    def test_an_integration_branch_without_the_tool_is_refused_before_any_wait_or_the_release_worktree(self):
        """The gate stops at its own check of the integration ref: no check run is polled, the release worktree is
        neither switched nor fast-forwarded, no log folder is made and no export either."""
        self.deliver()
        clone = os.path.join(self.h.home, "next-mover")
        self.h.git(clone, "rm", "-q", "-r", "pipeline")
        self.h.git(clone, "commit", "-q", "-m", "feat: no tool")
        self.h.git(clone, "push", "-q", "origin", "next")
        self.h.git(self.h.root, "fetch", "-q", "origin")
        self.h.names.pop("PREV")
        run = self.gate(self.h.wt)
        self.assertEqual((run.code, run.stderr), (2, "release gate: the integration branch holds no "
                         "pipeline/release_cli.py: nothing to release with\n"))
        self.assertEqual(run.trace[-1:], ["git -C ~/Projects/example.git cat-file -e "
                                          "refs/remotes/origin/next:pipeline/release_cli.py"])
        for not_run in ("check-runs", "--untracked-files=no", "git switch -q main", "--ff-only", "archive"):
            self.assertFalse(any(not_run in line for line in run.trace), not_run)
        self.assertNotIn("2026-12-07-release-gate", self.records())  # refused before the log folder is made
        self.assertEqual((self.h.git(self.h.main_wt, "branch", "--show-current"), self.h.git(self.h.main_wt, "rev-parse",
                         "HEAD")), ("main", self.h.main_sha))
        self.assertEqual(os.listdir(os.path.join(self.h.scratch)), [])  # no export was made

    def second_repository(self):
        """The release worktree moved to a second repository, as on the workstation: a plain clone of the origin
        with a complete home of its own, naming the same profile commit, whose linked worktree on the release
        branch stands where both profiles name the release worktree. The clone's root is parked on a branch that
        is neither the release nor the integration branch, so the linked worktree can hold the release branch."""
        h = self.h
        clone = os.path.join(h.home, "Projects", "example")
        h.git(h.root, "worktree", "remove", "--force", h.main_wt)
        h.git(h.home, "clone", "-q", self.origin, clone)
        h.git(clone, "switch", "-q", "-c", "parked")
        h.git(clone, "worktree", "add", "-q", h.main_wt, "main")
        blob = h.git(clone, "hash-object", "-w", "--stdin",
                     text=h.git(h.root, "show", h.profile_commit + ":factory.toml") + "\n")
        tree = h.git(clone, "mktree", text="100644 blob %s\tfactory.toml\n" % blob)
        self.assertEqual(h.git(clone, "commit-tree", tree, "-m", "factory.toml"), h.profile_commit)
        shutil.copytree(h.factory, os.path.join(clone, ".factory"))
        os.chmod(os.path.join(clone, ".factory"), 0o700)
        return clone

    def read_log(self, name, wanted, wait=30):
        """A file of the gate's log folder, read until it holds `wanted` or `wait` seconds have passed."""
        path, deadline, seen = os.path.join(self.log_folder(), name), time.time() + wait, ""
        while time.time() < deadline and wanted not in seen:
            time.sleep(0.1)
            if os.path.exists(path):
                with open(path) as handle:
                    seen = handle.read()
        return seen

    def test_a_release_worktree_of_another_repository_is_released_from_its_own_home(self):
        """(a) The delivery repository's home is not handed to the tool, which finds the release worktree's own:
        handed on, the tool refuses it as another repository's (exit 4), as it did on 20 December 2026."""
        self.second_repository()
        self.deliver()
        run = self.gate(self.h.wt)
        with open(os.path.join(self.log_folder(), "dry-run.log")) as handle:
            self.assertNotIn("belongs to the repository", handle.read())
        self.assertEqual((run.code, self.tags()), (0, "v0.1.0"), run.process.stderr)
        self.assertIn("RELEASED: v0.1.0", run.process.stdout)

    def test_the_live_sync_of_such_a_release_finds_the_release_worktree_s_own_home_too(self):
        """(b) The sync is refused for its live checkout, never for the home."""
        plain = os.path.join(self.h.home, "not-a-checkout")
        os.makedirs(plain)
        self.h.use_profile(extra='\n[release]\nlive_checkout = "%s"\n' % plain)
        self.second_repository()
        self.deliver()
        self.assertEqual(self.gate(self.h.wt).code, 0)
        seen = self.read_log("sync.log", "not a git checkout")
        self.assertIn("not a git checkout", seen)
        self.assertNotIn("belongs to the repository", seen)

    def test_a_home_set_elsewhere_reaches_the_tool_and_the_live_sync_unchanged(self):
        """(c) Only the delivery repository's default home is withheld: a home FACTORY_HOME names beside no
        repository was set on purpose, and the tool and the sync are both run with it."""
        h = self.h
        self.h.use_profile(extra='\n[release]\nlive_checkout = "%s"\n' % h.home)
        home = os.path.join(h.home, "alone", ".factory")
        shutil.copytree(h.factory, home)
        os.chmod(home, 0o700)
        seen = os.path.join(h.home, "tool-home")
        self.deliver()
        self.replace_tool("import os, sys\nwith open(%r, 'w') as handle:\n"
                          "    handle.write(os.environ.get('FACTORY_HOME', 'absent'))\n"
                          "print('release: the stub')\n" % seen)
        with open(os.path.join(h.tool, "pipeline", "live_sync.py"), "w") as handle:
            handle.write("import os\nprint('sync home: ' + os.environ.get('FACTORY_HOME', 'absent'))\n")
        h.git(self.origin, "tag", "v0.0.1", "refs/heads/main")  # the sync starts only for a tag
        run = self.gate(h.wt, FACTORY_HOME=home)
        self.assertEqual(run.code, 0, run.process.stderr)
        with open(seen) as handle:
            self.assertEqual(handle.read(), home)
        self.assertIn("sync home: %s\n" % home, self.read_log("sync.log", "sync home"))

    def test_the_policy_is_asked_about_the_repository_when_the_delivery_s_worktree_is_gone(self):
        """(d) A merged delivery's worktree is removed while the gate waits for the tip's checks; the policy is
        asked about the repository, which stays. Only the exit, the tag and raw files are read afterwards: the
        harness's table of names runs git in the worktree that is gone."""
        h = self.h
        self.auto("on-merge")
        with open(os.path.join(h.home, "bin", "gh"), "w") as handle:
            handle.write('#!/bin/bash\n[[ "$*" == "api repos/"*"/pulls?"* ]] && { echo "[]"; exit 0; }\n'
                         '[[ "$*" == *check-runs* && -d %s ]] && %s -C %s worktree remove --force %s\n'
                         'exec "$0.forge" "$@"\n' % (h.wt, h.real["git"], h.root, h.wt))
        run = self.gate(h.wt)
        self.assertFalse(os.path.exists(h.wt))
        self.assertFalse(os.path.exists(os.path.join(self.log_folder(), "policy.log")), run.process.stderr)
        self.assertEqual((run.code, self.tags()), (0, "v0.1.0"), run.process.stderr)

    def test_with_no_worktree_and_a_home_named_no_worktree_is_passed_on(self):
        """(f) Under on-merge, so that the policy is reached: neither release_gate.py nor release_policy.py is
        given a --worktree the gate was not given."""
        self.auto("on-merge")
        run = self.h.run("release_gate.sh", FACTORY_HOME=self.h.factory, **self.forge_env)
        asked = [line for line in run.raw_trace.splitlines()
                 if "/release_gate.py" in line or "/release_policy.py" in line]
        self.assertEqual([os.path.basename(line.split()[2]) for line in asked], ["release_gate.py", "release_policy.py"])
        self.assertEqual([line for line in asked if "--worktree" in line], [])

    def test_with_no_worktree_and_no_home_named_nothing_is_run(self):
        run = self.h.run("release_gate.sh")
        self.assertEqual((run.code, run.stdout), (4, ""), run.pin())
        self.assertEqual(run.stderr, "profile: no home: neither a worktree nor FACTORY_HOME names a project; run "
                         "install.sh --project DIR or pass --worktree\n")
        self.assertEqual(run.trace, ["release_gate.sh",
                                     "python3 -I ~/Projects/software-factory/pipeline/profile.py env"])


if __name__ == "__main__":
    unittest.main()
