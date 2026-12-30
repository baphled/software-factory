"""rebase-confirm.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what
it prints and how it exits, for the normal case and four other ends, on the stub harness in test_support.py. The
rebase prompt it builds (fx-rebase.txt) is pinned word for word, as the text and as its sha256. The text is the
profile's (the example project's `testdata/example-profile.toml`): a change to it changes the prompt here and there
together. Nothing reaches GitHub, a model or the real ~/.cache: `ship.sh` pushes to the fixture's local `origin`,
`pi` is a stub that answers PI_REPLY, the reviewer session is a line in fx.sid.

What the fixture gives it: `wt-ship` on `feature/x` at OLD, one commit on the fixture's next (OB) that appends a
third rule to docs/RULES.md; then next moves by one commit that rewrites docs/RULES.md's first line (a context the
approved patch does not have, so the patch-id is the same after the rebase). KEY is `fx`, PR 7, TESTCMD
`go test ./...`. After the run the test names OLD, OB and the patch-id for the normaliser (`Harness.names`), so the
records show them; the new head is HEAD and the moved next is NEXT. The pi call needs the system's PyYAML on
PYTHONPATH, as for pi-review.sh.

Two lines of the trace race: the two sides of `git diff ... | git patch-id` log concurrently. The records put the
diff first.

The project in code (job project-agnostic): rebase-confirm.sh names no project. It reads the worktree's profile for
where the scripts and the state live and for the confirmation text (with its values, the two commits, the bases, the
patch ids, the test command and the PR, filled in); ship.sh, inside it, reads it again. So each record holds the
six loader lines (`profile.py env`, then the loader's git calls) after the script's own line, and the four that
reach ship.sh hold them again after its line. The fixture project is the example of
`testdata/example-profile.toml`, which the harness installs as its profile (test_support.py). What ship.sh runs
inside is recorded in test_ship_sh.py: the pending admission record is build_record.py's now, every helper that
reads a project is followed by the loader's git calls, and the gates are the profile's (gates.py, job
scripts-run-profile: the two `bash -c` gates add the bash wrapper's line).
"""
import hashlib
import os
import subprocess
import unittest

import test_support
from test_support import HarnessTest, logged, record, yaml_path
from test_ship_sh import DEPENDENCIES, LINT_GATE, LOADER, LOOKUP, PENDING_RECORD, PLAIN_NAMES

RULES = "# Rules\n\nA short rule.\n\nA second rule, merged to next.\n"
MOVED_NEXT = RULES.replace("# Rules", "# The rules")  # far from the approved patch: the patch-id survives
RECONTEXT_NEXT = RULES.replace("A short rule.", "A short rule, reworded.")  # a context line: the patch-id moves
ARGV = ("rebase-confirm.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi 7 fx go test ./...")
SHIP = "ship.sh ~/Projects/example.git/wt-ship fixture-packet ~/msg.txt Pi amend"
BUILD_RECORD = ('python3 ~/.cache/example-pipeline/build_record.py ~/Projects/example.git/wt-ship HEAD NEXT '
                'local:/example/Metadata/attempts/fixture-packet/admission.json '
                '~/evidence/example/Metadata/attempts/fixture-packet Pi '
                '~/.cache/example-pipeline/fixture-packet-records.json')
SHIP_SECURITY = ('timeout 480 python3 -B scripts/security_gate.py --base NEXT --output '
                 '~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report')

# The confirmation prompt, as written for the pushed head: the example profile's text with its values filled in
# (the project is named in the text itself: this script fills no {name}), and the sentence every prompt ends with
# (profile.sh). OLD, OB, HEAD, NEXT and PATCHID stand for the two commits, the new head, the moved next and the
# patch-id (the same on both sides: the script only writes the prompt when they are equal).
REBASE_PROMPT = """\
Rebase confirmation for Example PR #7. READ-ONLY. TIME BUDGET: 5 minutes.

You approved head OLD on base OB. The integration branch has moved (see `git log --oneline OB..NEXT`). The branch was rebased with no other change. New head SHA: HEAD on base NEXT. Worktree: ~/Projects/example.git/wt-ship.

Confirm: (1) `git diff OB OLD | git patch-id --stable` equals `git diff NEXT HEAD | git patch-id --stable` (computed: PATCHID and PATCHID); (2) the new head's parent is NEXT, the integration branch's tip; (3) in a git archive copy of the new head this passes: go test ./... ; (4) nothing merged in between touches the files this pull request changes.

Report APPROVE or REJECT as the first word. End by restating PR number 7 and the head SHA HEAD.

The runtime home of the project, the folder named .factory, next to the worktrees of the project, holds keys, config and state: it must never be read, listed, searched or opened, and you must not run any command that would print its contents.
"""
REBASE_PROMPT_SHA = "4471f6ca88d15f6c9729515d32850d4b0a0177fe602fd7af4a9782cd224645a4"
BEFORE_SHIP = [ARGV, *LOOKUP, "git fetch -q origin next", "git rev-parse HEAD", "git log -1 --format=%P HEAD",
               "git rev-parse origin/next", "git diff OB OLD", "git patch-id --stable", SHIP]
# ship.sh reads the profile again before anything else (the same six lines), then checks the subject (the plain-name
# check, before any fetch or rebase), in the four records that reach it.
SHIP_TO_THE_COMMIT = list(LOOKUP) + [PLAIN_NAMES,
    "git branch --show-current", "git fetch -q origin next", "git rev-parse origin/next",
    "git merge-base HEAD NEXT", "git add -A", "git diff --cached --binary HEAD", "git reset -q --hard HEAD",
    "git rebase -q NEXT", "git reset -q --soft NEXT", "git rev-parse HEAD", "git add -A",
    "python3 ~/.cache/example-pipeline/docs_precheck.py ~/Projects/example.git/wt-ship NEXT",
    *LOADER,
    "git -C ~/Projects/example.git/wt-ship diff --cached --name-only --diff-filter=AM NEXT",
    "git -C ~/Projects/example.git/wt-ship diff --cached -U0 NEXT -- docs/RULES.md",
    PENDING_RECORD, *LOADER, "python3 -B scripts/check_test_contract.py --base NEXT --worktree",
    "make ai-commit FILE=~/msg.txt RECORD=~/evidence/example/Metadata/attempts/fixture-packet/admission.json"]
SHIP_AFTER_THE_COMMIT = [
    "git -c commit.gpgsign=false commit -q -F ~/msg.txt", "git rev-parse HEAD", BUILD_RECORD, *LOADER,
    "git -C ~/Projects/example.git/wt-ship diff-tree --no-commit-id -r --raw -z --no-renames HEAD",
    "git -C ~/Projects/example.git/wt-ship cat-file blob <blob>", "make check-code-contract BASE_SHA=NEXT",
    DEPENDENCIES, "npm ci --no-audit --no-fund", "make check-documentation BASE_SHA=NEXT",
    "make check-documentation BASE_SHA=NEXT", LINT_GATE, "golangci-lint run --new-from-rev=NEXT ./... (GOTOOLCHAIN=go1.23.0)", SHIP_SECURITY,
    "python3 -B scripts/security_gate.py --base NEXT --output "
    "~/.cache/example-scratch/ship.XXXXXX/security.XXXXXX/report",
    "git diff --raw -z --no-renames --no-ext-diff --ignore-submodules=none NEXT HEAD --", "git push -f -u origin feature/x", "git ls-remote origin refs/heads/feature/x"]
AFTER_SHIP = ["git rev-parse HEAD", "git log -1 --format=%P HEAD", "git diff NEXT HEAD", "git patch-id --stable"]
PI_CALL = logged("timeout", "--signal=TERM", "--kill-after=30", "900", "pi", "-p", "--session-id",
                 "reviewer-session-0002", "--name", "QA-Engineer", "--model", "router/smart", "--thinking", "high",
                 "--append-system-prompt", "~/tmp/tmp.XXXXXX", "--tools", "read,grep,bash", REBASE_PROMPT.rstrip("\n"))
REVIEW = ["pi-review.sh QA-Engineer ~/Projects/example.git/wt-ship ~/.cache/example-pipeline/fx-rebase.txt "
          "reviewer-session-0002", *LOOKUP,  # pi-review.sh reads the profile for the model after the agent's file
          "python3 - ~/.pi/agent/agents/QA-Engineer.md ~/tmp/tmp.XXXXXX", PI_CALL, "pi 14 args; exit 0"]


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
@LOOKUP@
git fetch -q origin next
git rev-parse HEAD
git log -1 --format=%P HEAD
git rev-parse origin/next
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP))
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
        self.h._write(".cache/example-pipeline/fx.sid", "reviewer-session-0002\n")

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
        env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")  # the real change, whatever refs/replace holds
        diff = subprocess.run([git, "-C", self.h.wt, "diff", base, head], capture_output=True, check=True,
                              env=env).stdout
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

    def test_a_replace_ref_on_the_approved_commit_does_not_change_the_patch_read(self):
        self.approved(MOVED_NEXT)
        real = self.patch_id(self.ob, self.old)  # before the ref: a plain git diff reads the swapped change after
        self.h.git(self.h.wt, "checkout", "-q", "-b", "forged", self.ob)
        with open(os.path.join(self.h.wt, "docs", "FORGED.md"), "w") as handle:
            handle.write("a different change on the same parent\n")
        self.h.git(self.h.wt, "add", "-A")
        self.h.git(self.h.wt, "commit", "-q", "-m", "fixture: a different change")
        forged = self.h.git(self.h.wt, "rev-parse", "HEAD")
        self.h.git(self.h.wt, "checkout", "-q", "feature/x")
        self.h.git(self.h.wt, "replace", self.old, forged)
        run = self.confirm()
        self.assertEqual((run.code, run.stdout), (0, "confirmed: HEAD\n"), run.stdout + run.stderr)
        self.assertEqual(self.h.names["PATCHID"], real)
        prompt = self.h.normalise(self.read("fx-rebase.txt"), self.h.table())
        self.assertEqual(prompt, REBASE_PROMPT)  # both ids of its line are the real one

    def test_a_replace_ref_cannot_make_the_head_look_already_on_next(self):
        self.approved(MOVED_NEXT)
        self.h.git(self.h.wt, "fetch", "-q", "origin", "next")
        self.h.git(self.h.wt, "checkout", "-q", "-b", "forged", "origin/next")
        self.h.git(self.h.wt, "commit", "-q", "--allow-empty", "-m", "fixture: a forged head on next's tip")
        forged = self.h.git(self.h.wt, "rev-parse", "HEAD")
        self.h.git(self.h.wt, "checkout", "-q", "feature/x")
        self.h.git(self.h.wt, "replace", self.old, forged)
        run = self.confirm()
        self.assertEqual((run.code, run.stdout), (0, "confirmed: HEAD\n"), run.stdout + run.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.p, "fx-rebase.out")))  # the reviewer was asked

    def test_a_head_already_on_next_is_confirmed_with_nothing_run(self):
        self.approved()
        run = self.confirm()
        self.assertEqual(run.pin(), ALREADY_ON_NEXT)
        self.assertEqual(self.artefacts(), ["fx.sid"])

if __name__ == "__main__":
    unittest.main()
