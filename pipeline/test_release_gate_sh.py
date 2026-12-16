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
against its branches. A due set on an integration branch that holds no pipeline/release_cli.py is refused at the
gate's own check of the ref, before any check run is waited for and before the release worktree is touched.
The tool then does what the first project's release did: reads the same profile from the
release worktree, fetches, checks the worktree, resolves the candidate, the required checks and the protection
(403 on next: the profile's checks), merges --no-ff, pushes --no-verify, waits for the Release run, verifies the
bot commit and its tag, and restores the protection with a read-back. A failed release never prints the
released line.
"""
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timezone

import test_release_tool_forge as forge
import test_support
from test_support import HarnessTest, record
from test_ship_sh import LOADER, LOOKUP

RELEASE_GATE_PY = ('python3 -B ~/.cache/example-pipeline/release_gate.py --worktree ~/Projects/example.git/wt-ship '
                   '--sets ~/evidence/example/Knowledge/Plans/RELEASE-SETS.json '
                   '--attempts ~/evidence/example/Metadata/attempts --repo ~/Projects/example.git\n'
                   + "\n".join(LOADER))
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
         "git -C ~/Projects/example.git describe --tags --abbrev=0 refs/remotes/origin/main"]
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

    def test_a_due_set_is_released_by_the_tool_from_the_release_worktree(self):
        self.deliver()
        run = self.gate(self.h.wt)
        self.assertEqual(self.pin(run), NORMAL)
        log = os.path.join(self.h.tree, "Metadata", "attempts", "2026-12-07-release-gate")
        self.assertEqual((sorted(os.listdir(log)), self.h.git(self.origin, "tag", "-l"),
                          self.h.git(self.h.main_wt, "branch", "--show-current"),
                          self.h.git(self.h.main_wt, "log", "-1", "--format=%s")), (
            ["dry-run.log", "due.jsonl", "release.log"], "v0.1.0", "main", MESSAGE))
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

    def test_with_no_worktree_and_no_home_named_nothing_is_run(self):
        run = self.h.run("release_gate.sh")
        self.assertEqual((run.code, run.stdout), (4, ""), run.pin())
        self.assertEqual(run.stderr, "profile: no home: neither a worktree nor FACTORY_HOME names a project; run "
                         "install.sh --project DIR or pass --worktree\n")
        self.assertEqual(run.trace, ["release_gate.sh",
                                     "python3 -I ~/Projects/software-factory/pipeline/profile.py env"])


if __name__ == "__main__":
    unittest.main()
