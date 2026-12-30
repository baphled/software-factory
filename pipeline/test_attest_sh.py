"""attest.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and three failures, on the stub harness in test_support.py. Nothing
reaches GitHub, the signer or the real ~/.cache or ~/Dropbox, and no release gate is started. A change to
attest.sh, wait-merge.sh or review_threads.sh changes these records on purpose.

What the fixture gives it: `wt-ship` at the fixture's `next` commit, so HEAD is NEXT and its parent MAIN; PR 7,
whose threads are resolved and whose merge commit the `gh` stub reports as NEXT; a packet.json, a findings file and
a PR body under the profile's attempts folder for fixture-packet. The signer's Python is a stub that writes the
record and prints its line; `nohup` only records that the release gate was started; `scripts/merge_pr.sh` is a
stand-in that makes the `gh` stub answer MERGED from then on.

The project in code (job project-agnostic): attest.sh names no project. It reads the worktree's profile (the
first six trace lines of every record: `profile.py env`, then the loader's git calls) for the home (the signer's
Python is its virtualenv), the evidence folder and its references, the review records' file names and the PR
trailer, and where the scripts and the state live. The fixture project is the example of
`testdata/example-profile.toml`, which the harness installs as its profile (test_support.py): so every path and
name in these records is the profile's, the merge command and the checks wait-merge.sh waits for included (job
scripts-run-profile).

The weighing check's cases (pipeline/checks/review_weighs.py, which attest.sh runs after the conversations check)
stand on `AttestTest.weighed`: the head commits a file, so the diff is not empty; the packet record names a plan of
the plans folder; the reviewer's session is a Pi-shaped id in a scratch Pi store. Nothing reaches a real store.
"""
import json
import os
import re
import subprocess
import sys
import unittest

import test_support
from test_support import HarnessTest, record, write_executable
from test_ship_sh import LOADER, LOOKUP
from test_plans_install import VERDICT, session_id, write_session

ATTEST_ARGV = ('attest.sh ~/Projects/example.git/wt-ship fixture-packet 7 reviewer-session-0002 implementer-session-0001 '
               '~/evidence/example/Metadata/attempts/fixture-packet/findings.json No findings nothing was run '
               '~/evidence/example/Metadata/attempts/fixture-packet/body.md')
GRAPHQL = ('gh api graphql -f query=query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){'
           'pullRequest(number:$p){reviewThreads(first:100){nodes{isResolved path line originalLine '
           'comments(first:1){nodes{author{login} body}}}}}}} -f o=example -f n=project -F p=7 '
           '--jq .data.repository.pullRequest.reviewThreads.nodes[]|select(.isResolved|not)|'
           '"\\(.comments.nodes[0].author.login) \\(.path):\\(.line // .originalLine) '
           '\\(.comments.nodes[0].body|gsub("\\\\s+";" ")|.[0:120])"')
SIGN_REVIEW = ('python ~/Projects/software-factory/signers/attest.py review '
               '--metadata-ref local:/example/Metadata/attempts/fixture-packet/agent-review-HEAD.json '
               '--head-sha HEAD --base-sha NEXT --pr-number 7 --reviewer-session reviewer-session-0002 '
               '--implementer-session implementer-session-0001 '
               '--findings ~/evidence/example/Metadata/attempts/fixture-packet/findings.json '
               '--summary No findings --oracle-evidence nothing was run '
               '--execution-ref local:/example/Metadata/attempts/fixture-packet/review-execution-HEAD.json '
               '--out ~/evidence/example/Metadata/attempts/fixture-packet/agent-review-HEAD.json')
SIGN_EXECUTION = ('python ~/Projects/software-factory/signers/attest.py execution --review-file '
                  '~/evidence/example/Metadata/attempts/fixture-packet/agent-review-HEAD.json --out '
                  '~/evidence/example/Metadata/attempts/fixture-packet/review-execution-HEAD.json')
ADMISSION_STATE = ('gh api repos/example/project/commits/HEAD/status '
                   '--jq [.statuses[]|select(.context=="example/merge-admission")][0].state // "unknown"')
ADMISSION_DESCRIPTION = ('gh api repos/example/project/commits/HEAD/status '
                         '--jq [.statuses[]|select(.context=="example/merge-admission")][0].description // ""')
PR_STATE = 'gh pr view 7 --json state,headRefOid --jq "\\(.state) \\(.headRefOid)"'  # asked first, then at each poll
QUEUE = "python3 -B ~/.cache/example-pipeline/merge_queue.py --worktree ~/Projects/example.git/wt-ship"
ENQUEUE = QUEUE + " enqueue --attempt fixture-packet --pr 7 --head HEAD --base NEXT"
TURN = "\n".join([QUEUE + " status"] + LOADER + ["git fetch -q origin next", "git rev-parse origin/next",
                  "gh pr view 7 --json headRefOid --jq .headRefOid", QUEUE + " step"] + LOADER)  # one poll of the queue (the head asks status first); the loader's calls follow each queue command
PUBLISHER_DOWN = "ADMISSION PUBLISHER DOWN: "  # journalctl says nothing: the script's line ends in a space
CHECK = "python3 -I ~/.cache/example-pipeline/check_record.py ~/evidence/example/Metadata/attempts/fixture-packet HEAD NEXT"
REVIEWER = session_id(2)  # the reviewer's session in the scratch Pi store: a Pi-shaped id, as the weighing check reads
HEADER = "WEAKENS/STRENGTHENS:"
SECTION = HEADER + "\n- %s: neither: a fixture path; checked: read\n"  # the header, then one path weighed
NOT_JUDGED = "attest: the packet record names no plan: the review's weighing is not judged"
NOT_WEIGHED = "attest: not signing PR 7: the review does not weigh every change"
NO_DIFF = "attest: not signing PR 7: the changed paths cannot be read"
LINES = dict(CHECK=CHECK, ATTEST_ARGV=ATTEST_ARGV, GRAPHQL=GRAPHQL, SIGN_REVIEW=SIGN_REVIEW, SIGN_EXECUTION=SIGN_EXECUTION,
             ADMISSION_STATE=ADMISSION_STATE, ADMISSION_DESCRIPTION=ADMISSION_DESCRIPTION,
             PUBLISHER_DOWN=PUBLISHER_DOWN, PR_STATE=PR_STATE, LOOKUP="\n".join(LOOKUP), ENQUEUE="\n".join([ENQUEUE] + LOADER), TURN=TURN,
             WINDOW="\n".join(["sleep 1", ADMISSION_STATE] * 15),  # a queued head's poll: 15 one-second reads
             MERGED=QUEUE + " step\n" + "\n".join(LOADER), LOADER="\n".join(LOADER), NOT_JUDGED=NOT_JUDGED,
             RECORD="python3 -B ~/.cache/example-pipeline/record_merge.py --worktree ~/Projects/example.git/wt-ship --pr 7 "
                    "--commit NEXT --slug fixture-packet")  # the wait's writer call, slug from the saved arguments

NORMAL = record("""\
exit 0
--- stdout
wrote ~/evidence/example/Metadata/attempts/fixture-packet/agent-review-HEAD.json (3 bytes)
wrote ~/evidence/example/Metadata/attempts/fixture-packet/review-execution-HEAD.json (3 bytes)
merged
admission=success admitted
MERGED NEXT
delivery P/fixture NEXT
--- stderr
@NOT_JUDGED@
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
@CHECK@
review_threads.sh 7 example/project
@GRAPHQL@
@SIGN_REVIEW@
@SIGN_EXECUTION@
gh pr edit 7 --body-file ~/evidence/example/Metadata/attempts/fixture-packet/body.md
@ENQUEUE@
wait-merge.sh ~/Projects/example.git/wt-ship 7
@LOOKUP@
git rev-parse HEAD
@PR_STATE@
systemctl --user is-active example-admission.service
@PR_STATE@
gh pr checks 7
@ADMISSION_STATE@
@ADMISSION_DESCRIPTION@
@TURN@
review_threads.sh 7 example/project
@GRAPHQL@
systemctl --user is-active example-admission.service
git fetch -q origin next
git rev-parse origin/next
git merge-base --is-ancestor NEXT HEAD
bash scripts/merge_pr.sh --pr 7 --base next
gh pr view 7 --json state --jq .state
gh pr view 7 --json state,mergeCommit --jq "\\(.state) \\(.mergeCommit.oid)"
@MERGED@
@RECORD@
@LOADER@
gh pr view 7 --json mergeCommit --jq .mergeCommit.oid
python3 -B ~/.cache/example-pipeline/record_delivery.py ~/Projects/example.git/wt-ship ~/evidence/example/Metadata/attempts/fixture-packet NEXT
@LOADER@
nohup bash ~/.cache/example-pipeline/release_gate.sh ~/Projects/example.git/wt-ship
""", **LINES)

NEVER_MERGED = record("""\
exit 4
--- stdout
wrote ~/evidence/example/Metadata/attempts/fixture-packet/agent-review-HEAD.json (3 bytes)
wrote ~/evidence/example/Metadata/attempts/fixture-packet/review-execution-HEAD.json (3 bytes)
admission=pending rescanning
OPEN null
--- stderr
@NOT_JUDGED@
NOT MERGED after 1 polls: PR 7 is OPEN, admission=pending rescanning
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
@CHECK@
review_threads.sh 7 example/project
@GRAPHQL@
@SIGN_REVIEW@
@SIGN_EXECUTION@
gh pr edit 7 --body-file ~/evidence/example/Metadata/attempts/fixture-packet/body.md
@ENQUEUE@
wait-merge.sh ~/Projects/example.git/wt-ship 7
@LOOKUP@
git rev-parse HEAD
@PR_STATE@
systemctl --user is-active example-admission.service
@PR_STATE@
gh pr checks 7
@ADMISSION_STATE@
@ADMISSION_DESCRIPTION@
@TURN@
review_threads.sh 7 example/project
@GRAPHQL@
systemctl --user is-active example-admission.service
@WINDOW@
gh pr view 7 --json state,mergeCommit --jq "\\(.state) \\(.mergeCommit.oid)"
""", **LINES)

OPEN_CONVERSATIONS = record("""\
exit 1
--- stdout
--- stderr
UNRESOLVED REVIEW CONVERSATIONS on PR 7 (1):
  Copilot a.md:3 a finding
Fix each finding or reply why not, have the reviewer confirm, then resolve the thread.
attest: not signing PR 7 while review conversations are open (see above)
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
@CHECK@
review_threads.sh 7 example/project
@GRAPHQL@
""", **LINES)

PUBLISHER_IS_DOWN = record("""\
exit 3
--- stdout
wrote ~/evidence/example/Metadata/attempts/fixture-packet/agent-review-HEAD.json (3 bytes)
wrote ~/evidence/example/Metadata/attempts/fixture-packet/review-execution-HEAD.json (3 bytes)
--- stderr
@NOT_JUDGED@
admission publisher is not running; attempting one restart
@PUBLISHER_DOWN@
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
@CHECK@
review_threads.sh 7 example/project
@GRAPHQL@
@SIGN_REVIEW@
@SIGN_EXECUTION@
gh pr edit 7 --body-file ~/evidence/example/Metadata/attempts/fixture-packet/body.md
@ENQUEUE@
wait-merge.sh ~/Projects/example.git/wt-ship 7
@LOOKUP@
git rev-parse HEAD
@PR_STATE@
systemctl --user is-active example-admission.service
systemctl --user reset-failed example-admission.service
systemctl --user start example-admission.service
sleep 8
systemctl --user is-active example-admission.service
journalctl --user -u example-admission.service --no-pager -n 3
""", **LINES)


def base_is_current(h):
    """The fixture's HEAD is `next` itself, so the queue would see a moved base and rebase it: add a commit on top, as
    a real pull request is, so that `next` is its parent and the base has not moved. HEAD is then a name of its own."""
    h.git(h.wt, "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m", "change")
    h.names = {}


class AttestTest(HarnessTest):
    def check(self, first="pass", head=True):
        """The independent check's record in the attempts folder: FIRST line, then the head it was run for."""
        with open(os.path.join(self.h.attempt, "check.md"), "w") as handle:
            handle.write(first + "\n" + ("Head: %s\n" % self.h.git(self.h.wt, "rev-parse", "HEAD") if head else ""))

    def attest(self, check=True, **extra):
        base_is_current(self.h)
        a = self.h.attempt
        if check:
            self.check()
        return self.h.run("attest.sh", self.h.wt, test_support.SLUG, "7", "reviewer-session-0002",
                          "implementer-session-0001", a + "/findings.json", "No findings", "nothing was run", a + "/body.md", **extra)

    def test_normal_case_signs_edits_the_pr_waits_merges_and_records_the_delivery(self):
        # The running session is not the fifth argument: the argv pin then catches a script that signs as PI_SESSION_ID.
        run = self.attest(PI_SESSION_ID="signer-session-0000")
        self.assertEqual(run.pin(), NORMAL)
        with open(os.path.join(self.h.attempt, "delivery.json")) as handle:
            note = json.load(handle)
        with open(os.path.join(self.h.attempt, "body.md")) as handle:
            body = handle.read()
        trailer = "Agent-Review: local:/example/Metadata/attempts/fixture-packet/agent-review-%s.json" % (
            self.h.git(self.h.wt, "rev-parse", "HEAD"))
        self.assertEqual((note["commit"], note["packet_id"], body.splitlines()[-1]),
                         (self.h.next_sha, "P/fixture", trailer))

    def test_a_second_pr_with_no_qualification_record_is_signed_and_waits_unqueued(self):
        """The queue refuses a second live entry without its record: attest has signed by then, so it goes on to the
        plain wait (no queue-entry.json, no saved arguments) and does not exit 1 after signing."""
        os.makedirs(os.path.join(self.h.attempt, "..", "other"))
        other = subprocess.run(["python3", "-B", os.path.join(self.h.pipeline, "merge_queue.py"), "--worktree", self.h.wt,
                                "enqueue", "--attempt", "other", "--pr", "9", "--head", self.h.next_sha, "--base", self.h.next_sha],
                               env=self.h.env(), capture_output=True, text=True)
        self.assertEqual(other.returncode, 0, other.stdout + other.stderr)
        run = self.attest()
        self.assertEqual((run.code, run.stdout.splitlines()[-1]), (0, "delivery P/fixture NEXT"), run.pin())
        self.assertIn("waits unqueued", run.stderr)
        self.assertEqual(("wait-merge: PR 7 merged, no slug known, no record written" in run.stderr, "record_merge.py" in run.pin()),
                         (True, False))
        self.assertEqual([os.path.exists(os.path.join(self.h.attempt, "queue-entry.json")),
                          os.path.exists(os.path.join(self.h.pipeline, "pr-7-attest.argv"))], [False, False])

    def test_a_pr_that_never_merges_exits_with_the_wait_and_leaves_no_delivery_note(self):
        run = self.attest(WAIT_MERGE_ITERS="1", GH_ADMISSION_STATE="pending", GH_ADMISSION_DESCRIPTION="rescanning")
        self.assertEqual(run.pin(), NEVER_MERGED)
        self.assertEqual(os.path.exists(os.path.join(self.h.attempt, "delivery.json")), False)

    def test_a_check_record_that_does_not_pass_this_head_signs_nothing_and_never_reaches_the_queue(self):
        """The gate is called by the script, before the signer and the queue, and nothing in the environment skips it."""
        for name in ("fail", "missing", "no head", "stale"):
            base_is_current(self.h)
            self.check("fail: the spec guards nothing" if name == "fail" else "pass", head=name != "no head")
            if name == "missing":
                os.remove(os.path.join(self.h.attempt, "check.md"))
            if name == "stale":
                self.h.git(self.h.wt, "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m", "later")
            self.h.forget_trace()
            a = self.h.attempt
            run = self.h.run("attest.sh", self.h.wt, test_support.SLUG, "7", "reviewer-session-0002", "implementer-session-0001",
                             a + "/findings.json", "No findings", "nothing was run", a + "/body.md",
                             FACTORY_REATTEST="1", FACTORY_SKIP_CHECK="1")
            self.assertEqual(run.code, 1, name + run.pin())
            self.assertIn("attest: not signing PR 7: the check record does not pass this head", run.stderr, name)
            for later in ("attest.py", "review_threads.sh", "merge_queue.py", "gh pr edit"):
                self.assertNotIn(later, run.pin(), name)

    def test_an_open_review_conversation_stops_before_anything_is_signed(self):
        self.assertEqual(self.attest(GH_THREADS="Copilot a.md:3 a finding\n").pin(), OPEN_CONVERSATIONS)

    def test_a_down_publisher_stops_the_wait_with_its_own_exit_code(self):
        self.assertEqual(self.attest(STUB_FAIL="systemctl").pin(), PUBLISHER_IS_DOWN)

    def test_a_body_of_nothing_but_old_trailer_lines_gets_the_new_one_and_the_run_goes_on(self):
        """The trailer is taken literally from the profile; a body where it is every line is emptied and refilled,
        not an error that stops the run after the signing (as a `grep -v` selecting no line was under `set -e`)."""
        self.h._write("evidence/example/Metadata/attempts/fixture-packet/body.md",
                      "Agent-Review: dropbox:/old/agent-review.json\nAgent-Review: another\n")
        run = self.attest()
        self.assertEqual((run.code, run.stdout.splitlines()[-1]), (0, "delivery P/fixture NEXT"), run.pin())
        with open(os.path.join(self.h.attempt, "body.md")) as handle:
            self.assertEqual(handle.read(), "\nAgent-Review: local:/example/Metadata/attempts/fixture-packet/"
                             "agent-review-%s.json\n" % self.h.git(self.h.wt, "rev-parse", "HEAD"))

    def weighed(self, *replies, created="2026-12-26", plan="PLAN-SF-091.md", change=True, merge=False, git=None, python=None, mode=None, **extra):
        """attest.sh on a fresh fixture whose head commits CHANGE (False: nothing; a name or a tuple; MERGE: side.txt
        merged with an edit of README.md, two parents). The packet record names PLAN, created CREATED (None: no
        plan_ref; False: no record), file MODE; the session holds REPLIES. GIT and PYTHON: stubs, `%s` the real tool."""
        self.h.cleanup()
        self.h = test_support.Harness()  # setUp's cleanup of the last fixture is harmless on a removed folder
        self.addCleanup(self.h.cleanup)
        if change:
            for name in change if isinstance(change, tuple) else (change if isinstance(change, str) else "change.txt",):
                with open(os.path.join(self.h.wt, name), "w") as handle:
                    handle.write("a change\n")
                self.h.git(self.h.wt, "add", ":(literal)" + name)
        base_is_current(self.h)  # commits what is staged: change.txt, or nothing
        if merge:
            side, parent = os.path.join(self.h.root, "side"), self.h.git(self.h.wt, "rev-parse", "HEAD~1")
            self.h.git(self.h.root, "worktree", "add", "-q", "-b", "side", side, parent)
            with open(os.path.join(side, "side.txt"), "w") as handle:
                handle.write("a change from the side branch\n")
            self.h.git(side, "add", "side.txt")
            self.h.git(side, "commit", "-q", "-m", "side")
            self.h.git(self.h.wt, "merge", "-q", "--no-ff", "--no-commit", "side")
            with open(os.path.join(self.h.wt, "README.md"), "a") as handle:  # an edit in the merge itself: both parents share the file
                handle.write("edited in the merge\n")
            self.h.git(self.h.wt, "add", "README.md")
            self.h.git(self.h.wt, "commit", "-q", "-m", "merge")
        self.check()
        with open(os.path.join(self.h.tree, "Knowledge", "Plans", "PLAN-SF-091.md"), "w") as handle:
            handle.write("---\nid: PLAN-SF-091\ncreated: %s\n---\n" % created)
        packet = os.path.join(self.h.attempt, "packet.json")
        if plan is False:
            os.remove(packet)
        else:
            with open(packet, "w") as handle:
                handle.write(json.dumps({"packet_id": "P/fixture", **({"plan_ref": plan} if plan else {})}))
        if mode is not None:
            os.chmod(packet, mode)
        store = os.path.join(self.h.home, "pi-store")
        write_session(store, REVIEWER, "factory-reviewer", ["review"], replies)
        env = dict(FACTORY_SESSION_STORE_PI=store)
        env.update(extra)
        first = os.path.join(self.h.home, "first")  # of the live fixture: its stubs stay ahead of any real tool
        for name, script, real in (("git", git, self.h.real["git"]), ("python3", python, sys.executable)):
            if script:
                write_executable(os.path.join(first, name), script % real)
                env["PATH"] = first + os.pathsep + self.h.path
        return self.h.run("attest.sh", self.h.wt, test_support.SLUG, "7", REVIEWER, "implementer-session-0001",
                          self.h.attempt + "/findings.json", "No findings", "nothing was run", self.h.attempt + "/body.md", **env)

    def unsigned(self, run, code, stderr):
        """The run exits CODE with exactly STDERR; the signer did not run, the folders are as the fixture left them."""
        self.assertEqual((run.code, run.stderr, "attest.py" in run.pin()), (code, stderr, False), run.pin())
        with open(os.path.join(self.h.attempt, "body.md")) as handle:
            self.assertEqual(handle.read(), "# Fixture PR\n\nThe body.\n")
        self.assertEqual(sorted(os.listdir(os.path.join(self.h.tree, "Knowledge", "Plans"))),
                         ["PLAN-SF-091.md", "RELEASE-SETS.json", "validate_plan.py"])
        self.assertEqual([name for name in os.listdir(self.h.attempt) if "review" in name], [])

    def test_a_review_with_no_section_in_any_message_signs_nothing(self):
        """A review reply, then a rebase reply, neither with the section: the check's line, then attest's, exit 1, the
        signer not run; a section on a path outside the diff is refused the same way."""
        for reply, fault in ((VERDICT, "no assistant message holds the " + HEADER + " header"),
                             (SECTION % "other.txt" + VERDICT, "other.txt: it is outside the scope")):
            with self.subTest(fault=fault):
                self.unsigned(self.weighed(reply, VERDICT), 1, "review-weighs refused: %s\n%s\n" % (fault, NOT_WEIGHED))

    def test_the_review_is_read_past_a_rebase_confirmation_reply(self):
        """The newest message holding the section is judged, past a rebase reply without it, and the run signs and
        goes on to the wait and the merge; with no section in either reply, nothing is signed."""
        self.unsigned(self.weighed(VERDICT, VERDICT), 1, "review-weighs refused: no assistant message holds the %s "
                      "header\n%s\n" % (HEADER, NOT_WEIGHED))
        run = self.weighed(SECTION % "change.txt" + VERDICT, VERDICT)
        self.assertEqual((run.code, run.stdout.splitlines()[-1]), (0, "delivery P/fixture NEXT"), run.pin())
        self.assertNotIn("review-weighs", run.stdout)  # the check's own line goes to /dev/null

    def test_a_diff_that_fails_signs_nothing(self):
        """Unavailable dependency: a `git` ahead of the harness's on PATH exits 128 on `diff` and runs the real one
        otherwise: the changed paths cannot be read, exit 1, the signer not run."""
        self.unsigned(self.weighed(SECTION % "change.txt" + VERDICT, git='#!/bin/bash\n[[ $1 == diff ]] && exit 128\nexec %s "$@"\n'),
                      1, NO_DIFF + "\n")

    def test_the_weighing_comes_after_the_conversations_check_and_before_the_signer(self):
        """Ordering, in a re-attest (FACTORY_REATTEST=1: the same block, then no wait): review_threads.sh, the check,
        the signer; the check is waited for, not put in the background."""
        run = self.weighed(SECTION % "change.txt" + VERDICT, FACTORY_REATTEST="1")
        at = [next((i for i, line in enumerate(run.trace) if step in line), -1)  # -1: the step did not run
              for step in ("review_threads.sh", "review_weighs.py", "attest.py review")]
        self.assertEqual((run.code, min(at) >= 0 and at == sorted(at)), (0, True), run.pin())
        with open(os.path.join(test_support.HERE, "attest.sh"), encoding="utf-8") as handle:  # the call, not the header
            block = handle.read().rsplit("review_threads.sh", 1)[1].split('"$AT" review')[0]
        self.assertIsNone(re.search(r"&[ \t]*$", block, re.M), block)  # a line ending in `&` would background a command

    def test_an_empty_diff_a_cut_plan_a_merge_head_and_a_record_naming_no_plan(self):
        """Edge cases, each a re-attest (signed, no wait): an empty diff asks for the header alone; a cut plan is not
        judged; a head of two parents is judged on its first parent's diff; a record with no plan_ref, and a missing
        record, print the notice and are not judged."""
        rows = (("empty diff", dict(change=False), HEADER + "\n", " --path\n"),
                ("cut plan", dict(created="2026-12-25"), VERDICT, " --path change.txt\n"),
                ("two parents", dict(merge=True), SECTION % "README.md" + SECTION.split("\n", 1)[1] % "side.txt" + VERDICT,
                 " --path README.md side.txt\n"),
                ("no plan_ref", dict(plan=None), VERDICT, None),
                ("no record", dict(plan=False), VERDICT, None))
        for why, options, reply, tail in rows:
            with self.subTest(case=why):
                run = self.weighed(reply, FACTORY_REATTEST="1", **options)
                self.assertEqual((run.code, (NOT_JUDGED + "\n") in run.stderr), (0, tail is None), run.pin())
                self.assertEqual(tail in run.pin() if tail else "review_weighs.py" not in run.pin(), True, run.pin())

    def test_a_changed_path_holding_a_glob_character_is_weighed_as_named(self):
        """Security inputs: a changed file named `*.md` is one path, not a pattern the tree's README.md answers to."""
        run = self.weighed(SECTION % "*.md" + VERDICT, change="*.md", FACTORY_REATTEST="1")
        self.assertEqual((run.code, " --path *.md\n" in run.pin()), (0, True), run.pin())

    def test_a_plan_ref_with_a_folder_part_is_read_from_the_plans_folder_by_its_base_name(self):
        """Security inputs: a plan_ref of `../elsewhere/PLAN-SF-091.md` names the plan in the plans folder."""
        run = self.weighed(SECTION % "change.txt" + VERDICT, plan="../elsewhere/PLAN-SF-091.md", FACTORY_REATTEST="1")
        self.assertEqual((run.code, "/Plans/PLAN-SF-091.md --newest UUID --path change.txt\n" in run.pin()), (0, True), run.pin())

    def test_a_changed_path_starting_with_a_dash_signs_nothing(self):
        """Security inputs: the check's parser reads `-h` among the paths as a help request and exits 0, so no such
        path may reach it (`--help` too); a path with a dash inside is judged."""
        for name in ("-h", "--help", ("+a", "-h")):  # the last: a dash path that is not the first of the diff
            with self.subTest(name=name):
                self.unsigned(self.weighed(SECTION % "+a" + SECTION.split("\n", 1)[1] % "-h" + VERDICT if isinstance(name, tuple)
                                           else SECTION % name + VERDICT, change=name), 1,
                              "attest: not signing PR 7: a changed path starts with -\n")
        run = self.weighed(SECTION % "a-h" + VERDICT, change="a-h", FACTORY_REATTEST="1")
        self.assertEqual((run.code, " --path a-h\n" in run.pin()), (0, True), run.pin())

    def test_a_packet_record_that_cannot_be_read_signs_nothing(self):
        """State: a record that is there but unreadable is no record naming no plan: nothing is signed."""
        self.unsigned(self.weighed(SECTION % "change.txt" + VERDICT, mode=0), 1,
                      "attest: not signing PR 7: the packet record cannot be read\n")

    def test_a_changed_path_with_non_ascii_letters_is_weighed_as_named(self):
        """Git quotes such a name as `"caf\\303\\251.md"` unless told not to: the review that names it is judged."""
        run = self.weighed(SECTION % "caf\u00e9.md" + VERDICT, change="caf\u00e9.md", FACTORY_REATTEST="1")
        self.assertEqual((run.code, " --path caf\u00e9.md\n" in run.pin()), (0, True), run.pin())

    def test_a_check_that_ends_with_no_verdict_is_not_called_a_refusal(self):
        """Errors after partial output: a crash of the check stops attest with its own line and passes its text on."""
        crash = '#!/bin/bash\n[[ "$*" == *review_weighs* ]] && { echo "Traceback (most recent call last):" >&2; exit 1; }\nexec %s "$@"\n'
        self.unsigned(self.weighed(SECTION % "change.txt" + VERDICT, python=crash), 1,
                      "Traceback (most recent call last):\nattest: not signing PR 7: the weighing check ended with no verdict\n")

    def test_a_plan_or_a_session_the_check_cannot_read_stops_attest_with_exit_2(self):
        """Security inputs: the plan the record names is missing from the plans folder, or the reviewer's session is
        outside the Pi store: the check cannot judge, attest stops with exit 2 and the check's one line, nothing
        signed."""
        for why, options, line in (("plan missing", dict(plan="absent.md"), "absent.md is missing or no regular file"),
                                   ("session outside the store", dict(FACTORY_SESSION_STORE_PI=os.path.join(self.h.home, "no-store")),
                                    "the session cannot be read: ")):
            with self.subTest(case=why):
                run = self.weighed(SECTION % "change.txt" + VERDICT, **options)
                self.assertEqual((run.code, "attest.py" in run.pin(), run.stderr.count("\n"), line in run.stderr),
                                 (2, False, 1, True), run.pin())
                self.assertTrue(run.stderr.startswith("review-weighs cannot judge: "), run.stderr)


class UsageTest(HarnessTest):
    def test_eight_arguments_exit_2_naming_the_usage_and_sign_nothing(self):
        a = self.h.attempt
        run = self.h.run("attest.sh", self.h.wt, test_support.SLUG, "7", "reviewer-session-0002",
                         a + "/findings.json", "No findings", "nothing was run", a + "/body.md")
        self.assertEqual(run.code, 2, run.pin())
        self.assertIn("usage: attest.sh WORKTREE SLUG PR REVIEWER_SESSION IMPLEMENTER_SESSION", run.stderr)
        self.assertNotIn("attest.py", run.pin())


class SpacedHomeTest(HarnessTest):
    """A home whose path holds a space (the loader refuses one itself: test_support.spaced_home stands the loader in
    to answer it): the signer's Python and the signer are each passed as one word, and the run is the normal one."""

    def test_the_signer_runs_as_one_word_from_a_home_whose_path_holds_a_space(self):
        home = test_support.spaced_home(self.h)
        base_is_current(self.h)
        a = self.h.attempt
        with open(os.path.join(a, "check.md"), "w") as handle:
            handle.write("pass\nHead: %s\n" % self.h.git(self.h.wt, "rev-parse", "HEAD"))
        run = self.h.run("attest.sh", self.h.wt, test_support.SLUG, "7", "reviewer-session-0002",
                         "implementer-session-0001", a + "/findings.json", "No findings", "nothing was run", a + "/body.md", SPACED_HOME=home)
        self.assertEqual(run.pin(), NORMAL)


if __name__ == "__main__":
    unittest.main()
