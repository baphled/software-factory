"""rebase-confirm.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what
it prints and how it exits, for the normal case and four other ends, on the stub harness in test_support.py. The
rebase prompt it builds (fx-rebase.txt) is pinned word for word, as the text and as its sha256. Nothing reaches
GitHub, a model or the real ~/.cache: `ship.sh` pushes to the fixture's local `origin`, `pi` is a stub that answers
PI_REPLY, the reviewer session is a line in fx.sid.

What the fixture gives it: `wt-ship` on `feature/x` at OLD, one commit on the fixture's next (OB) that appends a
third rule to docs/RULES.md; then next moves by one commit that rewrites docs/RULES.md's first line (a context the
approved patch does not have, so the patch-id is the same after the rebase). KEY is `fx`, PR 7, TESTCMD
`go test ./...`. After the run the test names OLD, OB and the patch-id for the normaliser (`Harness.names`), so the
records show them; the new head is HEAD and the moved next is NEXT. The pi call needs the system's PyYAML on
PYTHONPATH, as for pi-review.sh.

Two lines of the trace race: the two sides of `git diff ... | git patch-id` log concurrently. The records put the
diff first.

The home in code (job 8) adds two lines after `ship.sh` in the four records that reach it: the loader call that
finds the project's home (`profile.py home --worktree`, for the virtualenv ship.sh puts on the path) and the
loader's own git call. Nothing else in them changed.
"""
import hashlib
import os
import subprocess
import unittest

import test_support
from test_support import HarnessTest, logged, record, yaml_path

RULES = "# Rules\n\nA short rule.\n\nA second rule, merged to next.\n"
MOVED_NEXT = RULES.replace("# Rules", "# The rules")  # far from the approved patch: the patch-id survives
RECONTEXT_NEXT = RULES.replace("A short rule.", "A short rule, reworded.")  # a context line: the patch-id moves
ARGV = ("rebase-confirm.sh ~/Projects/FlowState.git/wt-ship fixture-packet ~/msg.txt Pi 7 fx go test ./...")
SHIP = "ship.sh ~/Projects/FlowState.git/wt-ship fixture-packet ~/msg.txt Pi amend"
ADMISSION_RECORD = ('python3 - ~/Dropbox/FlowState/Metadata/attempts/fixture-packet NEXT '
                    'dropbox:/FlowState/Metadata/attempts/fixture-packet/admission.json Pi')
BUILD_RECORD = ('python3 ~/.cache/flowstate-pipeline/build_record.py ~/Projects/FlowState.git/wt-ship HEAD NEXT '
                'dropbox:/FlowState/Metadata/attempts/fixture-packet/admission.json '
                '~/Dropbox/FlowState/Metadata/attempts/fixture-packet Pi '
                '~/.cache/flowstate-pipeline/fixture-packet-records.json')
SHIP_SECURITY = ('timeout 480 python3 -B scripts/security_gate.py --base NEXT --output '
                 '~/.cache/flowstate-scratch/ship.XXXXXX/security.XXXXXX/report')

# The confirmation prompt, as written for the pushed head: OLD, OB, HEAD, NEXT and PATCHID stand for the two
# commits, the new head, the moved next and the patch-id (the same on both sides: the script only writes the
# prompt when they are equal).
REBASE_PROMPT = """\
Rebase confirmation for FlowState PR #7. READ-ONLY. TIME BUDGET: 5 minutes. Foreground commands only, each under `timeout 600`; no background jobs or sleep loops. Create your own scratch directory with `export TMPDIR=$(mktemp -d ~/.cache/flowstate-scratch/review.XXXXXX)` and use ONLY $TMPDIR; never pick a scratch directory by glob or listing, and remove only $TMPDIR. No real API keys; never read ~/.config/flowstate; never run `claude`.

You approved head OLD on base OB. origin/next has moved (see `git log --oneline OB..NEXT`). The branch was rebased with no other change. New head SHA: HEAD on base NEXT. Worktree: ~/Projects/FlowState.git/wt-ship.

Confirm: (1) `git diff OB OLD | git patch-id --stable` equals `git diff NEXT HEAD | git patch-id --stable` (computed: PATCHID and PATCHID); (2) the new head's parent is NEXT and that is origin/next; (3) in a git archive copy of the new head under $TMPDIR this passes: go test ./... ; (4) nothing merged in between touches the files this PR changes.

Report APPROVE or REJECT as the first word. End by restating PR number 7 and the head SHA HEAD.

The runtime home of the project, the folder named .factory, next to the worktrees of the project, holds keys, config and state: it must never be read, listed, searched or opened, and you must not run any command that would print its contents.
"""
REBASE_PROMPT_SHA = "a30d6a1db98991943ebb5ca768064579a7a1daee559348444cd9b44f492a2cbb"

BEFORE_SHIP = [ARGV, "git fetch -q origin next", "git rev-parse HEAD", "git log -1 --format=%P HEAD",
               "git rev-parse origin/next", "git diff OB OLD", "git patch-id --stable", SHIP]
# ship.sh asks the loader where the project's home is (profile.py home --worktree, and the loader's own git call)
# before anything else: the two lines the home in code (job 8) adds to the four records that reach ship.sh.
LOOKUP = ["python3 -I ~/.cache/flowstate-pipeline/profile.py home --worktree ~/Projects/FlowState.git/wt-ship",
          "git -C ~/Projects/FlowState.git/wt-ship rev-parse --path-format=absolute --git-common-dir"]
SHIP_TO_THE_COMMIT = LOOKUP + [
    "git branch --show-current", "git fetch -q origin next", "git rev-parse origin/next",
    "git merge-base HEAD NEXT", "git add -A", "git diff --cached --binary HEAD", "git reset -q --hard HEAD",
    "git rebase -q NEXT", "git reset -q --soft NEXT", "git rev-parse HEAD", "git add -A",
    "python3 ~/.cache/flowstate-pipeline/docs_precheck.py ~/Projects/FlowState.git/wt-ship NEXT",
    "git -C ~/Projects/FlowState.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT",
    "git -C ~/Projects/FlowState.git/wt-ship diff --cached -U0 NEXT -- docs/RULES.md",
    ADMISSION_RECORD, "python3 -B scripts/check_test_contract.py --base NEXT --worktree",
    "make ai-commit FILE=~/msg.txt RECORD=~/Dropbox/FlowState/Metadata/attempts/fixture-packet/admission.json"]
SHIP_AFTER_THE_COMMIT = [
    "git -c commit.gpgsign=false commit -q -F ~/msg.txt", "git rev-parse HEAD", BUILD_RECORD,
    "git -C ~/Projects/FlowState.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD",
    "git -C ~/Projects/FlowState.git/wt-ship cat-file blob <blob>", "make check-code-contract BASE_SHA=NEXT",
    "npm ci --no-audit --no-fund", "make check-documentation BASE_SHA=NEXT", "make check-documentation BASE_SHA=NEXT",
    "golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)", SHIP_SECURITY,
    "python3 -B scripts/security_gate.py --base NEXT --output "
    "~/.cache/flowstate-scratch/ship.XXXXXX/security.XXXXXX/report",
    "git diff --name-only NEXT HEAD", "git push -f -u origin feature/x", "git ls-remote origin refs/heads/feature/x"]
AFTER_SHIP = ["git rev-parse HEAD", "git log -1 --format=%P HEAD", "git diff NEXT HEAD", "git patch-id --stable"]
PI_CALL = logged("timeout", "--signal=TERM", "--kill-after=30", "900", "pi", "-p", "--session-id",
                 "reviewer-session-0002", "--name", "QA-Engineer", "--model", "router/smart", "--thinking", "high",
                 "--append-system-prompt", "~/tmp/tmp.XXXXXX", "--tools", "read,grep,bash", REBASE_PROMPT.rstrip("\n"))
REVIEW = ["pi-review.sh QA-Engineer ~/Projects/FlowState.git/wt-ship ~/.cache/flowstate-pipeline/fx-rebase.txt "
          "reviewer-session-0002", "python3 - ~/.pi/agent/agents/QA-Engineer.md ~/tmp/tmp.XXXXXX", PI_CALL,
          "pi 14 args; exit 0"]


def pin_text(code, out, err, trace):
    return "exit %d\n--- stdout\n%s--- stderr\n%s--- trace\n%s" % (code, out, err, "\n".join(trace) + "\n")


NORMAL = pin_text(0, "confirmed: HEAD\n", "", BEFORE_SHIP + SHIP_TO_THE_COMMIT + SHIP_AFTER_THE_COMMIT + AFTER_SHIP
                  + REVIEW)
REJECTED = pin_text(3, "reviewer did not confirm (see fx-rebase.out)\n", "",
                    BEFORE_SHIP + SHIP_TO_THE_COMMIT + SHIP_AFTER_THE_COMMIT + AFTER_SHIP + REVIEW)
PATCH_CHANGED = pin_text(2, "patch changed in the rebase: a full re-review is needed\n", "",
                         BEFORE_SHIP + SHIP_TO_THE_COMMIT + SHIP_AFTER_THE_COMMIT + AFTER_SHIP)
SHIP_FAILED = pin_text(1, "ship failed (see fx-ship.log)\n", "", BEFORE_SHIP + SHIP_TO_THE_COMMIT + ["git rev-parse HEAD"])
ALREADY_ON_NEXT = record("""\
exit 0
--- stdout
already on next: OLD
--- stderr
--- trace
@ARGV@
git fetch -q origin next
git rev-parse HEAD
git log -1 --format=%P HEAD
git rev-parse origin/next
""", ARGV=ARGV)
PIPES = [("git diff OB OLD", "git patch-id --stable"), ("git diff NEXT HEAD", "git patch-id --stable")]


def pin(run):
    """run.pin(), with each `git diff ... | git patch-id` pair diff first: the two sides of a pipe log concurrently."""
    lines = run.trace
    for first, second in PIPES:
        for i, line in enumerate(lines[:-1]):
            if line == second and lines[i + 1] == first:
                lines[i], lines[i + 1] = first, second
    return pin_text(run.code, run.stdout, run.stderr, lines)


class RebaseConfirmTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.p = self.h.pipeline
        self.h._write(".cache/flowstate-pipeline/fx.sid", "reviewer-session-0002\n")

    def approved(self, next_moves_to=None):
        """The fixture's change replaced by one commit on feature/x (OLD, on the fixture's next, OB): a third rule
        at the end of docs/RULES.md. With next_moves_to, next then moves by one commit that rewrites the file."""
        self.h.git(self.h.wt, "checkout", "--", ".")
        os.remove(os.path.join(self.h.wt, "docs", "NEW.md"))
        with open(os.path.join(self.h.wt, "docs", "RULES.md"), "a") as handle:
            handle.write("\nA third rule, approved.\n")
        self.h.git(self.h.wt, "add", "-A")
        self.h.git(self.h.wt, "commit", "-q", "-m", "fixture: the approved change")
        self.old = self.h.git(self.h.wt, "rev-parse", "HEAD")
        self.ob = self.h.git(self.h.wt, "rev-parse", "HEAD~1")
        if next_moves_to is not None:
            mover = os.path.join(self.h.home, "next-mover")
            self.h.git(self.h.home, "clone", "-q", "-b", "next", os.path.join(self.h.home, "Projects", "origin.git"),
                       mover)
            self.h._write("next-mover/docs/RULES.md", next_moves_to)
            self.h.git(mover, "commit", "-q", "-am", "next moves")
            self.h.git(mover, "push", "-q", "origin", "next")

    def confirm(self, **extra):
        """Run rebase-confirm.sh, then name OLD, OB and the approved patch's id for the normaliser."""
        extra.setdefault("PYTHONPATH", yaml_path())
        extra.setdefault("PI_REPLY", "APPROVE")
        run = self.h.run("rebase-confirm.sh", self.h.wt, test_support.SLUG, self.h.message, "Pi", "7", "fx",
                         "go test ./...", **extra)
        self.h.names = {"OLD": self.old, "OB": self.ob, "PATCHID": self.patch_id(self.ob, self.old)}
        return run

    def patch_id(self, base, head):
        """What `git diff base head | git patch-id --stable` prints, as the script computes it."""
        git = self.h.real["git"]
        diff = subprocess.run([git, "-C", self.h.wt, "diff", base, head], capture_output=True, check=True).stdout
        return subprocess.run([git, "-C", self.h.wt, "patch-id", "--stable"], input=diff, capture_output=True,
                              check=True).stdout.decode().split()[0]

    def read(self, name):
        with open(os.path.join(self.p, name)) as handle:
            return handle.read()

    def wt_origin(self):
        return os.path.join(self.h.home, "Projects", "origin.git")

    def artefacts(self):
        return sorted(name for name in os.listdir(self.p) if name.startswith("fx"))

    def test_normal_case_rebases_proves_the_patch_and_gets_the_same_session_to_confirm(self):
        self.approved(MOVED_NEXT)
        run = self.confirm()
        self.assertEqual(pin(run), NORMAL)
        prompt = self.h.normalise(self.read("fx-rebase.txt"), self.h.table())
        self.assertEqual((prompt == REBASE_PROMPT, hashlib.sha256(prompt.encode()).hexdigest()),
                         (True, REBASE_PROMPT_SHA))
        self.assertEqual((self.read("fx-rebase.out"), self.h.git(self.h.wt, "rev-parse", "HEAD~1"),
                          self.h.git(self.wt_origin(), "rev-parse", "refs/heads/feature/x"),
                          self.patch_id(self.h.git(self.h.wt, "rev-parse", "origin/next"),
                                        self.h.git(self.h.wt, "rev-parse", "HEAD"))),
                         ("reviewer-session-0002\nAPPROVE\n", self.h.git(self.h.wt, "rev-parse", "origin/next"),
                          self.h.git(self.h.wt, "rev-parse", "HEAD"), self.h.names["PATCHID"]))
        self.assertIn("HEAD=HEAD BASE=NEXT", self.h.normalise(self.read("fx-ship.log"), self.h.table()))

    def test_a_reviewer_who_rejects_stops_with_three_after_the_rebase_was_pushed(self):
        self.approved(MOVED_NEXT)
        run = self.confirm(PI_REPLY="REJECT: the third rule is unclear.")
        self.assertEqual(pin(run), REJECTED)
        self.assertEqual(self.read("fx-rebase.out"), "reviewer-session-0002\nREJECT: the third rule is unclear.\n")
        self.assertEqual(hashlib.sha256(self.h.normalise(self.read("fx-rebase.txt"), self.h.table()).encode())
                         .hexdigest(), REBASE_PROMPT_SHA)

    def test_a_patch_that_moved_in_the_rebase_needs_a_full_review_and_none_is_asked_for(self):
        self.approved(RECONTEXT_NEXT)
        run = self.confirm()
        self.assertEqual(pin(run), PATCH_CHANGED)
        self.assertNotEqual(self.patch_id(self.h.git(self.h.wt, "rev-parse", "origin/next"),
                                          self.h.git(self.h.wt, "rev-parse", "HEAD")), self.h.names["PATCHID"])
        self.assertEqual(self.artefacts(), ["fx-ship.log", "fx.sid"])

    def test_a_failed_ship_stops_before_the_patch_is_compared(self):
        self.approved(MOVED_NEXT)
        run = self.confirm(STUB_FAIL="make:ai-commit")
        self.assertEqual(pin(run), SHIP_FAILED)
        self.assertEqual((self.read("fx-ship.log").splitlines()[-2:],
                          self.h.git(self.h.wt, "status", "--porcelain"), self.artefacts()),
                         (["ai-commit: FAIL (stub)", "commit failed"], "M  docs/RULES.md", ["fx-ship.log", "fx.sid"]))

    def test_a_head_already_on_next_is_confirmed_with_nothing_run(self):
        self.approved()
        run = self.confirm()
        self.assertEqual(run.pin(), ALREADY_ON_NEXT)
        self.assertEqual(self.artefacts(), ["fx.sid"])

if __name__ == "__main__":
    unittest.main()
