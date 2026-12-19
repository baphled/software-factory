"""open-pr.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and its refusals, on the stub harness in test_support.py. The review
prompt it builds (fx-review.txt) is pinned word for word, as the text and as its sha256: a later change must keep
it byte-identical or change the record on purpose. The texts are the profile's (the example project's
`testdata/example-profile.toml`): a change to them changes the prompt here and there together. Nothing reaches
GitHub, a model or the real ~/.cache: `gh` is a stub, `nohup` starts nothing, Copilot's answer comes from the stub.

What the fixture gives it: `wt-ship` on `feature/x` with the fixture's change committed and pushed, so the branch
is at the worktree's HEAD and the tree is clean; PR 7; `fx-body.md` and `fx-task.txt` in the profile's work folder.
The prompt is shown with the temporary HOME as `~` and the fixture's commits as HEAD and NEXT (the base); the one
other thing that varies per run, the session id, is a uuid7.

The last two trace lines race: `nohup ... &` logs from the background, so its line lands before or after the
`date` line that follows it in the script (the harness waits for it to be written). The records put it last.

The project in code (job project-agnostic): open-pr.sh names no project. It reads the worktree's profile (the six
lines after its own in every record: `profile.py env`, then the loader's git calls) for the repository it asks
Copilot about, where the scripts and the state live, and the prompt's texts: the intro (with the project's name, the
PR, the title and the budget filled in), the rules, the bar, the hunt, the bot's intro (none when empty) and the
report. The fixture project is the example of `testdata/example-profile.toml`, which the harness installs as its
profile (test_support.py): the prompt is the profile's texts, each with its values filled in.
"""
import hashlib
import os
import unittest

from test_ship_sh import LOWER_CASE_POLICY, checks_profile
from test_support import UUID7, HarnessTest, record
from test_ship_sh import LOOKUP

TITLE = "fixture: a change to review"
BODY = "## What\n%s\n\n## Why\ny\n\n## How it is checked\nz\n\n## Not in this change\nn\n"
TASK = "Task: review the fixture change.\n"
ARGV = "open-pr.sh fx ~/Projects/example.git/wt-ship " + TITLE + " 20"
COPILOT_REVIEWS = (r'''gh api repos/example/project/pulls/7/reviews --jq [.[]|select((.user.login|test("copilot";"i")) '''
                   r'''and .commit_id=="HEAD")]|length''')
COPILOT_COMMENTS = (r'''gh api repos/example/project/pulls/7/comments --paginate --jq .[]|select((.user.login|'''
                    r'''test("copilot";"i")) and .in_reply_to_id==null and .original_commit_id=="HEAD")|'''
                    r'''"\(.path):\(.line // .original_line)\t\(.body|gsub("\n";" "))"''')
NOHUP = ("nohup ~/.cache/example-pipeline/pi-review.sh QA-Engineer ~/Projects/example.git/wt-ship "
         "~/.cache/example-pipeline/fx-review.txt UUID")
DATE = "date +%H:%M:%S"

# The review prompt for the pushed head: Copilot has reviewed it and said nothing. The example profile's texts, in
# the script's order: the intro (filled in), the rules, the bar, the scope line, the task, the hunt, the bot's intro
# and its comments (none), the report, and the sentence every prompt ends with (profile.sh).
REVIEW_PROMPT = """\
Exact-head review of Example PR #7 "fixture: a change to review". TIME BUDGET: 20 minutes; you will be stopped at 25.

READ-ONLY: change nothing in the worktree, and commit, push or stash nothing. Make your own scratch folder with `export TMPDIR=$(mktemp -d ~/.cache/example-scratch/review.XXXXXX)` and use only $TMPDIR. Run every command in the foreground under `timeout 600`.

P0-P2 block the merge; P2 is a false claim, a broken gate or a broken stated contract; wording is P3. One pull request at a time.

Scope: PR number 7; worktree ~/Projects/example.git/wt-ship; head SHA HEAD; base SHA NEXT (origin/next); diff ~/.cache/example-pipeline/fx.patch (2 files).

Task: review the fixture change.

Defect hunt: read every changed function line by line and name file:line for each hit: (1) a value used after a lookup that failed; (2) an error branch reached after partial output; (3) state that is set and never cleared; (4) a path that leaves its root. Confirm a defect with a command that fails without it.

The bot's review of this head follows; confirm or refute each comment against the code:

Report: verdict APPROVE or REJECT first; findings with severity, file:line, evidence and a fix. Separate what you ran from what you inferred. End by restating the PR number and the head SHA.

The runtime home of the project, the folder named .factory, next to the worktrees of the project, holds keys, config and state: it must never be read, listed, searched or opened, and you must not run any command that would print its contents.
"""
REVIEW_PROMPT_SHA = {
    "Copilot reviewed, no comment": "bf163e8f2d91eb84b111a32f024bf244978cb2c33e8375389b2a0047cecf75b6",
    "Copilot reviewed, one comment": "426cee7963fb056afa6eabae0898e74432d1555763d6a6a5fc22dbd71eef1c92",
    "Copilot has not reviewed": "9e15f1909bab18be71cdf654c6d9c30c1a6eb2c2dd36ed2039c7839a1a1b6892",
}
COPILOT_LINE = "confirm or refute each comment against the code:\n"
COMMENT = "README.md:5\tthe edit has a typo\n"

CHECKED = [ARGV, "git branch --show-current", "git rev-parse HEAD", "git log -1 --format=%P HEAD",
           "git ls-remote origin refs/heads/feature/x", "git status --porcelain"]
PR_READ = ["gh pr view --json number", "gh pr view --json number --jq .number"]
PATCH_AND_COPILOT = ["git diff NEXT HEAD", "bot_comments.sh 7 HEAD 120", COPILOT_REVIEWS, COPILOT_COMMENTS]
BUILT = ["git diff --name-only NEXT HEAD", "python3 -c import uuid;print(uuid.uuid7())"]

NORMAL = record("""\
exit 0
--- stdout
PR #7 QA-Engineer review started 2026-12-07 at HEAD
--- stderr
--- trace
@ARGV@
@LOOKUP@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
git status --porcelain
gh pr view --json number
gh pr view --json number --jq .number
git diff NEXT HEAD
bot_comments.sh 7 HEAD 120
@COPILOT_REVIEWS@
@COPILOT_COMMENTS@
git diff --name-only NEXT HEAD
python3 -c import uuid;print(uuid.uuid7())
@DATE@
@NOHUP@
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP), COPILOT_REVIEWS=COPILOT_REVIEWS, COPILOT_COMMENTS=COPILOT_COMMENTS,
    DATE=DATE, NOHUP=NOHUP)

NOT_PUSHED = record("""\
exit 1
--- stdout
branch feature/x is not pushed at NEXT: no review started
--- stderr
--- trace
@ARGV@
@LOOKUP@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP))

DIRTY = record("""\
exit 1
--- stdout
worktree is dirty: no review started
--- stderr
--- trace
@ARGV@
@LOOKUP@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
git status --porcelain
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP))

NO_PR = record("""\
exit 1
--- stdout
no PR: no review started
--- stderr
--- trace
@ARGV@
@LOOKUP@
git branch --show-current
git rev-parse HEAD
git log -1 --format=%P HEAD
git ls-remote origin refs/heads/feature/x
git status --porcelain
gh pr view --json number
gh pr view --json number --jq .number
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP))

# The plain-name check of the title, then the body, after pr_body.py and before gh pr create: the profile's label
# kinds, its switch and its not-codes (empty, with the space the page would not show), the text last.
PLAIN_NAMES = ("python3 -I ~/Projects/software-factory/pipeline/checks/plan_labels.py --kinds fix feature feat "
               "research docs refactor chore test --plain-names on --not-codes  ")
BODY_FILE = "~/.cache/example-pipeline/fx-body.md"
CREATED = NORMAL.replace(
    "--- stdout\n", "--- stdout\nPlain labels OK: " + TITLE + "\nPlain labels OK: " + BODY_FILE
    + "\nhttps://github.com/example/project/pull/7\n").replace(
    "gh pr view --json number\n", "gh pr view --json number\npython3 -I ~/Projects/software-factory/pipeline/checks/pr_body.py "
    "--file " + BODY_FILE + "\n" + PLAIN_NAMES + "--title=" + TITLE + "\n" + PLAIN_NAMES + "--body=" + BODY_FILE
    + "\ngh pr create --base next --head feature/x --title " + TITLE + " --body-file " + BODY_FILE + "\n")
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
        self.h._write(".cache/example-pipeline/fx-body.md", BODY % "x")
        self.h._write(".cache/example-pipeline/fx-task.txt", TASK)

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
        """fx-review.txt as written, with the temporary HOME as ~ and the fixture's commits named; a path into the
        real home would fail the normalisation, as in any record."""
        return self.h.normalise(self.read("fx-review.txt"), self.h.table())

    def waited(self, **extra):
        """The seconds open-pr.sh gave bot_comments.sh to wait, from the trace line that names it."""
        run = self.open_pr(GH_COPILOT_REVIEWS="1", **extra)
        return [line.split()[-1] for line in run.trace if line.startswith("bot_comments.sh ")][-1:]

    def test_the_bot_wait_is_bot_wait_and_the_old_name_still_reads_but_the_new_one_wins(self):
        self.pushed()
        self.assertEqual((self.waited(BOT_WAIT="30"), self.waited(COPILOT_WAIT="40"),
                          self.waited(BOT_WAIT="30", COPILOT_WAIT="40")), (["30"], ["40"], ["30"]))

    def test_normal_case_checks_the_push_builds_the_prompt_and_starts_the_review(self):
        self.pushed()
        run = self.open_pr(GH_COPILOT_REVIEWS="1")
        self.assertEqual(pin(run), NORMAL)
        prompt = self.prompt()
        self.assertEqual((prompt == REVIEW_PROMPT, hashlib.sha256(prompt.encode()).hexdigest()),
                         (True, REVIEW_PROMPT_SHA["Copilot reviewed, no comment"]))
        sid = self.read("fx.sid")
        self.assertRegex(sid, UUID7)
        self.assertEqual((sid.strip() in run.raw_trace, self.read("fx.num"), self.read("fx-bot.txt"),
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
        self.assertEqual(self.read("fx-bot.txt"), COMMENT)
        prompt = self.prompt()
        self.assertEqual(prompt, REVIEW_PROMPT.replace(COPILOT_LINE, COPILOT_LINE + COMMENT))
        self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(),
                         REVIEW_PROMPT_SHA["Copilot reviewed, one comment"])

    def test_a_head_copilot_has_not_reviewed_is_said_in_the_prompt(self):
        self.pushed()
        run = self.open_pr()  # the stub's default: no review of this head within the 120 s wait
        self.assertEqual(pin(run), UNREVIEWED)
        self.assertEqual(self.read("fx-bot.txt"),
                         "COPILOT HAS NOT REVIEWED %s after 120s\n" % self.h.git(self.h.wt, "rev-parse", "HEAD"))
        prompt = self.prompt()
        self.assertEqual(prompt, REVIEW_PROMPT.replace(
            COPILOT_LINE, COPILOT_LINE + "COPILOT HAS NOT REVIEWED HEAD after 120s\n"))
        self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(), REVIEW_PROMPT_SHA["Copilot has not reviewed"])

    def test_an_unpushed_branch_a_dirty_tree_or_no_pr_starts_no_review(self):
        self.assertEqual(self.open_pr().pin(), NOT_PUSHED)
        self.pushed()
        self.h._write("Projects/example.git/wt-ship/docs/NEW.md", "# Dirty\n")
        self.h.forget_trace()
        self.assertEqual(self.open_pr().pin(), DIRTY)
        self.h.git(self.h.wt, "checkout", "--", ".")
        self.h.forget_trace()
        self.assertEqual(self.open_pr(GH_PR_NUMBER="").pin(), NO_PR)
        self.assertEqual(sorted(name for name in os.listdir(self.p) if name.startswith("fx-")),
                         ["fx-body.md", "fx-task.txt"])

    def create(self, title=TITLE, **extra):
        return self.h.run("open-pr.sh", "fx", self.h.wt, title, "20", GH_COPILOT_REVIEWS="1", GH_PR_CREATE="1", **extra)

    def publish(self, policy):
        """The worktree's commit policy file as given, committed and pushed (the script wants a clean, pushed tree)."""
        self.h._write("Projects/example.git/wt-ship/.commitlintrc.json", policy)
        self.h.git(self.h.wt, "add", "-A")
        self.h.git(self.h.wt, "commit", "-q", "-m", "fixture: the commit policy")
        self.h.git(self.h.wt, "push", "-q")

    def stopped(self, run, fault):
        """A refusal: exit 1, the check's fault and the script's line, and no PR created nor review started."""
        self.assertEqual(run.code, 1, run.pin())
        self.assertIn(fault, run.stderr)
        self.assertFalse([line for line in run.trace if line.startswith(("gh pr create", "nohup"))], run.pin())

    def test_a_bare_code_in_the_title_is_refused_before_the_pr_is_created(self):
        self.pushed()
        run = self.create("feat: ship the scheduler pilot PD3")
        self.stopped(run, "the --title fails the plain-name check: no PR opened")
        self.assertIn("line 1: the code ", run.stderr)

    def test_a_bare_code_in_the_body_is_refused_after_the_title_passes(self):
        self.pushed()
        self.h._write(".cache/example-pipeline/fx-body.md", BODY % "Packet: PLAN-SF-008/E1")
        self.stopped(self.create(), "the --body fails the plain-name check: no PR opened")

    def test_the_title_is_checked_before_the_body_and_the_first_refusal_stops(self):
        self.pushed()
        self.h._write(".cache/example-pipeline/fx-body.md", BODY % "see PD3 here")
        run = self.create("feat: ship the scheduler pilot PD3")
        self.stopped(run, "the --title fails")
        self.assertNotIn("--body", run.stderr)

    def test_a_title_that_starts_with_a_dash_is_checked_as_text_not_read_as_an_option(self):
        self.pushed()
        self.stopped(self.create("-x feat"), "the --title fails the plain-name check")

    def test_an_open_pr_s_text_is_left_alone(self):
        self.pushed()
        run = self.open_pr(GH_COPILOT_REVIEWS="1")  # the PR exists: the title is not read
        self.assertEqual(run.code, 0, run.pin())
        self.assertFalse([line for line in run.trace if "plan_labels.py" in line])

    def test_no_label_kinds_means_no_text_check_and_a_bare_code_is_accepted(self):
        checks_profile(self.h, label_kinds="")
        self.pushed()
        run = self.create("feat: ship the scheduler pilot PD3")
        self.assertEqual(run.code, 0, run.pin())
        self.assertFalse([line for line in run.trace if "plan_labels.py" in line])

    def test_a_reviewed_profile_that_turns_the_check_off_prints_the_line_and_goes_on(self):
        checks_profile(self.h, plain_names="off")
        self.pushed()
        run = self.create("feat: ship the scheduler pilot PD3")
        self.assertEqual(run.code, 0, run.pin())
        self.assertEqual(run.stdout.count('Plain names: a reviewed profile turned the checks off'), 2)

    def test_the_worktree_s_own_profile_cannot_turn_the_check_off(self):
        self.h._write("Projects/example.git/wt-ship/factory.toml", '[checks]\nplain_names = "off"\nlabel_kinds = ""\n')
        self.pushed()
        self.stopped(self.create("feat: ship the scheduler pilot PD3"), "the --title fails")

    def test_the_commit_policy_widens_not_codes_and_one_that_is_not_json_refuses(self):
        checks_profile(self.h, not_codes="H264")
        self.pushed()
        title = "fix: decode h264 streams again"
        self.stopped(self.create(title), "the --title fails")  # no policy file: exact case, so h264 is a code
        self.publish("not json\n")
        self.stopped(self.create(title), "the --title fails")
        self.publish(LOWER_CASE_POLICY)
        self.assertEqual(self.create(title).code, 0)


if __name__ == "__main__":
    unittest.main()
