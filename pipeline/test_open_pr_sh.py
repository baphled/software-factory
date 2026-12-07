"""open-pr.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and its refusals, on the stub harness in test_support.py. The review
prompt it builds (fx-review.txt) is pinned word for word, as the text and as its sha256: a later change must keep
it byte-identical or change the record on purpose. Nothing reaches GitHub, a model or the real ~/.cache: `gh` is a
stub, `nohup` starts nothing, Copilot's answer comes from the stub.

What the fixture gives it: `wt-ship` on `feature/x` with the fixture's change committed and pushed, so the branch
is at the worktree's HEAD and the tree is clean; PR 7; `fx-body.md` and `fx-task.txt` in the pipeline folder. The
prompt is shown with the temporary HOME as `~` and the fixture's commits as HEAD and NEXT (the base); the one
other thing that varies per run, the session id, is a uuid7.

The last two trace lines race: `nohup ... &` logs from the background, so its line lands before or after the
`date` line that follows it in the script (the harness waits for it to be written). The records put it last.
"""
import hashlib
import os
import unittest

from test_support import UUID7, HarnessTest, record

HOME = os.path.expanduser("~")  # the prompt names skill files under the real home on purpose
TITLE = "fixture: a change to review"
TASK = "Task: review the fixture change.\n"
ARGV = "open-pr.sh fx ~/Projects/FlowState.git/wt-ship " + TITLE + " 20"
COPILOT_REVIEWS = (r'''gh api repos/baphled/FlowState/pulls/7/reviews --jq [.[]|select((.user.login|test("copilot";"i")) '''
                   r'''and .commit_id=="HEAD")]|length''')
COPILOT_COMMENTS = (r'''gh api repos/baphled/FlowState/pulls/7/comments --paginate --jq .[]|select((.user.login|'''
                    r'''test("copilot";"i")) and .in_reply_to_id==null and .original_commit_id=="HEAD")|'''
                    r'''"\(.path):\(.line // .original_line)\t\(.body|gsub("\n";" "))"''')
NOHUP = ("nohup ~/.cache/flowstate-pipeline/pi-review.sh QA-Engineer ~/Projects/FlowState.git/wt-ship "
         "~/.cache/flowstate-pipeline/fx-review.txt UUID")
DATE = "date +%H:%M:%S"

# The review prompt for the pushed head: Copilot has reviewed it and said nothing.
REVIEW_PROMPT = """\
Exact-head review of FlowState PR #7 "fixture: a change to review". TIME BUDGET: 20 minutes; you will be stopped at 25.

Rules: READ-ONLY (do not modify, commit, push or stash anything in the worktree). Create your own scratch directory with `export TMPDIR=$(mktemp -d ~/.cache/flowstate-scratch/review.XXXXXX)` and use ONLY $TMPDIR; never pick a scratch directory by glob or listing, and remove only $TMPDIR. Run every command in the FOREGROUND under `timeout 600`; no background jobs, no sleep loops; if a probe starts a process stop it by its exact PID, never by pattern. Tests must not reach a real service: no real API keys, never read ~/.config/flowstate or ~/.claude, never run the real `claude` binary; do not touch the installed admission runner or its systemd unit. Scratch copies via git archive | tar under $TMPDIR, never /tmp. Stay on what this diff touches.

Review bar (owner rule, 2026-11-29): do NOT assume a defect exists. P0-P2 block the merge: report P2 only for a false claim that would mislead a reader, a behaviour that breaks a gate or a stated contract, or (for a design doc) something that would make an implementer build the wrong thing. Wording, style, stale line cites in dated text and gaps the PR body already states are P3. Design docs and ADRs get at most two review rounds; a delta round checks only the delta and is time-boxed to 10 minutes. One PR at a time: touch nothing outside this PR. FAIL FAST AND SAVE TOKENS (owner rule 2026-11-30): do NOT run `make preflight`, `make test`, `go test ./...` or the full suite: ship.sh, the pre-push hook and CI already run them on this exact head and the PR cannot merge if they fail. Run only the narrow package/spec tests your finding needs and your mutants. The first failing command ends that line of inquiry: report it and stop; do not retry, re-run or widen.

Scope: PR number 7; worktree ~/Projects/FlowState.git/wt-ship; head SHA HEAD; base SHA NEXT (origin/next); diff ~/.cache/flowstate-pipeline/fx.patch (2 files).

Task: review the fixture change.

Defect hunt (owner rule 2026-12-02, so this review finds what GitHub Copilot finds before it does): besides the task, read EVERY changed function line by line and check each of these, naming file:line for any hit: (1) nil, missing or unavailable values reached after a lookup whose ok/err result is ignored; (2) goroutines and channels: every send can block forever if the reader leaves on cancel, every abandoned channel is drained or the sender selects on ctx; (3) every error-class or switch branch, including errors that arrive after partial output; (4) state that is latched, set or cleared: is it set only when the thing really happened, and cleared on every store that holds it (shared and local); (5) cancellation and timeouts mid-operation, including a stream closing without an error after cancel; (6) ordering rules the design states (earliest, first, last) applied in every code path, not one; (7) platform portability: CI runs Windows, so no Unix-only absolute paths such as /tmp in code or specs. Load and follow these skills: /home/baphled/.pi/agent/skills/defect-hunt/SKILL.md, /home/baphled/Projects/FlowState.git/.agents/skills/find-bugs/SKILL.md, /home/baphled/Projects/FlowState.git/.agents/skills/go-concurrency-patterns/SKILL.md, /home/baphled/Projects/FlowState.git/.agents/skills/differential-review/SKILL.md. A confirmed defect of kinds 1, 2 or 6 is at least P2.

GitHub Copilot review of this head (verify each comment against the code: confirm with evidence and grade it, or refute it with evidence; a confirmed comment stays open until fixed):

Report: verdict APPROVE or REJECT first; findings with severity (P0 blocker / P1 major / P2 minor / P3 nit; P0-P2 block the merge, so grade carefully), file:line, evidence and a concrete fix. Separate what you ran from what you inferred. End by restating the PR number and the head SHA.

The runtime home of the project, the folder named .factory, next to the worktrees of the project, holds keys, config and state: it must never be read, listed, searched or opened, and you must not run any command that would print its contents.
"""
REVIEW_PROMPT_SHA = {
    "Copilot reviewed, no comment": "96554975c3415de98ffa8c6857451bbb8e9f2b5a5bbac55260e8ab45016ca343",
    "Copilot reviewed, one comment": "f191701cc58ebe8f11fc10b681f6852fe9b0daf4fb2fe38fb48d0ed058a0ef76",
    "Copilot has not reviewed": "b456fc56ca4f983b3cd4a89716757866a5609b1cd3da5d43ba8640bb6708b5f0",
}
COPILOT_LINE = "a confirmed comment stays open until fixed):\n"
COMMENT = "README.md:5\tthe edit has a typo\n"

CHECKED = [ARGV, "git branch --show-current", "git rev-parse HEAD", "git log -1 --format=%P HEAD",
           "git ls-remote origin refs/heads/feature/x", "git status --porcelain"]
PR_READ = ["gh pr view --json number", "gh pr view --json number --jq .number"]
PATCH_AND_COPILOT = ["git diff NEXT HEAD", "copilot_comments.sh 7 HEAD 120", COPILOT_REVIEWS, COPILOT_COMMENTS]
BUILT = ["git diff --name-only NEXT HEAD", "python3 -c import uuid;print(uuid.uuid7())"]

NORMAL = record("""\
exit 0
--- stdout
PR #7 QA-Engineer review started 2026-12-07 at HEAD
--- stderr
--- trace
@ARGV@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
git status --porcelain
gh pr view --json number
gh pr view --json number --jq .number
git diff NEXT HEAD
copilot_comments.sh 7 HEAD 120
@COPILOT_REVIEWS@
@COPILOT_COMMENTS@
git diff --name-only NEXT HEAD
python3 -c import uuid;print(uuid.uuid7())
@DATE@
@NOHUP@
""", ARGV=ARGV, COPILOT_REVIEWS=COPILOT_REVIEWS, COPILOT_COMMENTS=COPILOT_COMMENTS, DATE=DATE, NOHUP=NOHUP)

NOT_PUSHED = record("""\
exit 1
--- stdout
branch feature/x is not pushed at NEXT: no review started
--- stderr
--- trace
@ARGV@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
""", ARGV=ARGV)

DIRTY = record("""\
exit 1
--- stdout
worktree is dirty: no review started
--- stderr
--- trace
@ARGV@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
git status --porcelain
""", ARGV=ARGV)

NO_PR = record("""\
exit 1
--- stdout
no PR: no review started
--- stderr
--- trace
@ARGV@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
git status --porcelain
gh pr view --json number
gh pr view --json number --jq .number
""", ARGV=ARGV)

CREATED = NORMAL.replace("--- stdout\n", "--- stdout\nhttps://github.com/baphled/FlowState/pull/7\n").replace(
    "gh pr view --json number\n", "gh pr view --json number\ngh pr create --base next --head feature/x --title "
    + TITLE + " --body-file ~/.cache/flowstate-pipeline/fx-body.md\n")
UNREVIEWED = NORMAL.replace(COPILOT_REVIEWS + "\n" + COPILOT_COMMENTS + "\n",
                            "\n".join([COPILOT_REVIEWS, "sleep 20"] * 6 + [COPILOT_REVIEWS]) + "\n")


def pin(run):
    """run.pin(), with the two racing last lines in the order the records use."""
    lines = run.trace
    if [line.split()[0] for line in lines[-2:]] == ["nohup", "date"]:
        lines[-2], lines[-1] = lines[-1], lines[-2]
    return "exit %d\n--- stdout\n%s--- stderr\n%s--- trace\n%s" % (
        run.code, run.stdout, run.stderr, "\n".join(lines) + "\n")


class OpenPrTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.p = self.h.pipeline
        self.h._write(".cache/flowstate-pipeline/fx-body.md", "# Fixture PR\n\nThe body.\n")
        self.h._write(".cache/flowstate-pipeline/fx-task.txt", TASK)

    def pushed(self):
        """The fixture's change committed on feature/x and pushed: the branch is at the worktree's HEAD, the tree
        clean."""
        self.h.git(self.h.wt, "add", "-A")
        self.h.git(self.h.wt, "commit", "-q", "-m", "fixture: open the PR")
        self.h.git(self.h.wt, "push", "-q", "-u", "origin", "feature/x")

    def open_pr(self, **extra):
        return self.h.run("open-pr.sh", "fx", self.h.wt, TITLE, "20", **extra)

    def read(self, name):
        """One of the files the script writes, by its name in the pipeline folder."""
        with open(os.path.join(self.p, name)) as handle:
            return handle.read()

    def prompt(self):
        """fx-review.txt as written, with the temporary HOME as ~ and the fixture's commits named."""
        return self.h.normalise(self.read("fx-review.txt"), self.h.table(), allow=[HOME])

    def test_normal_case_checks_the_push_builds_the_prompt_and_starts_the_review(self):
        self.pushed()
        run = self.open_pr(GH_COPILOT_REVIEWS="1")
        self.assertEqual(pin(run), NORMAL)
        prompt = self.prompt()
        self.assertEqual((prompt == REVIEW_PROMPT, hashlib.sha256(prompt.encode()).hexdigest()),
                         (True, REVIEW_PROMPT_SHA["Copilot reviewed, no comment"]))
        sid = self.read("fx.sid")
        self.assertRegex(sid, UUID7)
        self.assertEqual((sid.strip() in run.raw_trace, self.read("fx.num"), self.read("fx-copilot.txt"),
                          self.read("fx-review.out"), self.read("fx.patch")),
                         (True, "7\n", "", "", self.h.git(self.h.wt, "diff", self.h.next_sha, "HEAD") + "\n"))

    def test_a_pr_that_is_not_there_yet_is_created_from_the_body_file(self):
        self.pushed()
        run = self.open_pr(GH_COPILOT_REVIEWS="1", GH_PR_CREATE="1")
        self.assertEqual(pin(run), CREATED)
        self.assertEqual(hashlib.sha256(self.prompt().encode()).hexdigest(),
                         REVIEW_PROMPT_SHA["Copilot reviewed, no comment"])

    def test_copilots_comments_become_part_of_the_prompt(self):
        self.pushed()
        run = self.open_pr(GH_COPILOT_REVIEWS="1", GH_COPILOT_COMMENTS=COMMENT)
        self.assertEqual(pin(run), NORMAL)
        self.assertEqual(self.read("fx-copilot.txt"), COMMENT)
        prompt = self.prompt()
        self.assertEqual(prompt, REVIEW_PROMPT.replace(COPILOT_LINE, COPILOT_LINE + COMMENT))
        self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(),
                         REVIEW_PROMPT_SHA["Copilot reviewed, one comment"])

    def test_a_head_copilot_has_not_reviewed_is_said_in_the_prompt(self):
        self.pushed()
        run = self.open_pr()  # the stub's default: no review of this head within the 120 s wait
        self.assertEqual(pin(run), UNREVIEWED)
        self.assertEqual(self.read("fx-copilot.txt"),
                         "COPILOT HAS NOT REVIEWED %s after 120s\n" % self.h.git(self.h.wt, "rev-parse", "HEAD"))
        prompt = self.prompt()
        self.assertEqual(prompt, REVIEW_PROMPT.replace(
            COPILOT_LINE, COPILOT_LINE + "COPILOT HAS NOT REVIEWED HEAD after 120s\n"))
        self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(), REVIEW_PROMPT_SHA["Copilot has not reviewed"])

    def test_an_unpushed_branch_a_dirty_tree_or_no_pr_starts_no_review(self):
        self.assertEqual(self.open_pr().pin(), NOT_PUSHED)
        self.pushed()
        self.h._write("Projects/FlowState.git/wt-ship/docs/NEW.md", "# Dirty\n")
        self.h.forget_trace()
        self.assertEqual(self.open_pr().pin(), DIRTY)
        self.h.git(self.h.wt, "checkout", "--", ".")
        self.h.forget_trace()
        self.assertEqual(self.open_pr(GH_PR_NUMBER="").pin(), NO_PR)
        self.assertEqual([name for name in os.listdir(self.p) if name.startswith("fx-")],
                         ["fx-body.md", "fx-task.txt"])


if __name__ == "__main__":
    unittest.main()
