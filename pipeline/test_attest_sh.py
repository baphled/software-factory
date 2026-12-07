"""attest.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and three failures, on the stub harness in test_support.py. Nothing
reaches GitHub, the signer or the real ~/.cache or ~/Dropbox, and no release gate is started. A change to
attest.sh, wait-merge.sh or review_threads.sh changes these records on purpose.

What the fixture gives it: `wt-ship` at the fixture's `next` commit, so HEAD is NEXT and its parent MAIN; PR 7,
whose threads are resolved and whose merge commit the `gh` stub reports as NEXT; a packet.json, a findings file and
a PR body under Metadata/attempts/fixture-packet. The signer's Python is a stub that writes the record and prints
its line; `nohup` only records that the release gate was started; `scripts/merge_pr.sh` is a stand-in that makes
the `gh` stub answer MERGED from then on.

The home in code (job 8): attest.sh asks the loader where the project's home is (`profile.py home --worktree`, the
first trace line of every record; the loader's own git call is the second) and takes the signer's Python from the
home's virtualenv. Those two lines are the only change to these records; the signer's path reads the same because
the fixture's copy of the tool sits at `~/Projects/software-factory`, as the live checkout does.
"""
import json
import os
import unittest

import test_support
from test_support import HarnessTest, record

ATTEST_ARGV = ('attest.sh ~/Projects/FlowState.git/wt-ship fixture-packet 7 reviewer-session-0002 '
               '~/Dropbox/FlowState/Metadata/attempts/fixture-packet/findings.json No findings nothing was run '
               '~/Dropbox/FlowState/Metadata/attempts/fixture-packet/body.md')
GRAPHQL = ('gh api graphql -f query=query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){'
           'pullRequest(number:$p){reviewThreads(first:100){nodes{isResolved path line originalLine '
           'comments(first:1){nodes{author{login} body}}}}}}} -f o=baphled -f n=FlowState -F p=7 '
           '--jq .data.repository.pullRequest.reviewThreads.nodes[]|select(.isResolved|not)|'
           '"\\(.comments.nodes[0].author.login) \\(.path):\\(.line // .originalLine) '
           '\\(.comments.nodes[0].body|gsub("\\\\s+";" ")|.[0:120])"')
SIGN_REVIEW = ('python ~/Projects/software-factory/signers/attest.py review '
               '--metadata-ref dropbox:/FlowState/Metadata/attempts/fixture-packet/agent-review-NEXT.json '
               '--head-sha NEXT --base-sha MAIN --pr-number 7 --reviewer-session reviewer-session-0002 '
               '--implementer-session implementer-session-0001 '
               '--findings ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/findings.json '
               '--summary No findings --oracle-evidence nothing was run '
               '--execution-ref dropbox:/FlowState/Metadata/attempts/fixture-packet/review-execution-NEXT.json '
               '--out ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/agent-review-NEXT.json')
SIGN_EXECUTION = ('python ~/Projects/software-factory/signers/attest.py execution --review-file '
                  '~/Dropbox/FlowState/Metadata/attempts/fixture-packet/agent-review-NEXT.json --out '
                  '~/Dropbox/FlowState/Metadata/attempts/fixture-packet/review-execution-NEXT.json')
ADMISSION_STATE = ('gh api repos/baphled/FlowState/commits/NEXT/status '
                   '--jq [.statuses[]|select(.context=="flowstate/merge-admission")][0].state // "unknown"')
ADMISSION_DESCRIPTION = ('gh api repos/baphled/FlowState/commits/NEXT/status '
                         '--jq [.statuses[]|select(.context=="flowstate/merge-admission")][0].description // ""')
PUBLISHER_DOWN = "ADMISSION PUBLISHER DOWN: "  # journalctl says nothing: the script's line ends in a space
LOOKUP = ('python3 -I ~/.cache/flowstate-pipeline/profile.py home --worktree ~/Projects/FlowState.git/wt-ship\n'
          'git -C ~/Projects/FlowState.git/wt-ship rev-parse --path-format=absolute --git-common-dir')
LINES = dict(ATTEST_ARGV=ATTEST_ARGV, GRAPHQL=GRAPHQL, SIGN_REVIEW=SIGN_REVIEW, SIGN_EXECUTION=SIGN_EXECUTION,
             ADMISSION_STATE=ADMISSION_STATE, ADMISSION_DESCRIPTION=ADMISSION_DESCRIPTION,
             PUBLISHER_DOWN=PUBLISHER_DOWN, LOOKUP=LOOKUP)

NORMAL = record("""\
exit 0
--- stdout
wrote ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/agent-review-NEXT.json (3 bytes)
wrote ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/review-execution-NEXT.json (3 bytes)
merged
admission=success admitted
MERGED NEXT
delivery P/fixture NEXT
--- stderr
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
review_threads.sh 7
@GRAPHQL@
@SIGN_REVIEW@
@SIGN_EXECUTION@
gh pr edit 7 --body-file ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/body.md
wait-merge.sh ~/Projects/FlowState.git/wt-ship 7
git rev-parse HEAD
systemctl --user is-active flowstate-admission.service
gh pr checks 7
@ADMISSION_STATE@
@ADMISSION_DESCRIPTION@
@GRAPHQL@
systemctl --user is-active flowstate-admission.service
bash scripts/merge_pr.sh --pr 7 --base next
gh pr view 7 --json state --jq .state
gh pr view 7 --json state,mergeCommit --jq "\\(.state) \\(.mergeCommit.oid)"
gh pr view 7 --json mergeCommit --jq .mergeCommit.oid
python3 -B ~/.cache/flowstate-pipeline/record_delivery.py ~/Dropbox/FlowState/Metadata/attempts/fixture-packet NEXT
nohup bash ~/.cache/flowstate-pipeline/release_gate.sh
""", **LINES)

NEVER_MERGED = record("""\
exit 4
--- stdout
wrote ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/agent-review-NEXT.json (3 bytes)
wrote ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/review-execution-NEXT.json (3 bytes)
admission=pending rescanning
OPEN null
--- stderr
NOT MERGED after 1 polls: PR 7 is OPEN, admission=pending rescanning
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
review_threads.sh 7
@GRAPHQL@
@SIGN_REVIEW@
@SIGN_EXECUTION@
gh pr edit 7 --body-file ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/body.md
wait-merge.sh ~/Projects/FlowState.git/wt-ship 7
git rev-parse HEAD
systemctl --user is-active flowstate-admission.service
gh pr checks 7
@ADMISSION_STATE@
@ADMISSION_DESCRIPTION@
@GRAPHQL@
systemctl --user is-active flowstate-admission.service
sleep 15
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
review_threads.sh 7
@GRAPHQL@
""", **LINES)

PUBLISHER_IS_DOWN = record("""\
exit 3
--- stdout
wrote ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/agent-review-NEXT.json (3 bytes)
wrote ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/review-execution-NEXT.json (3 bytes)
--- stderr
admission publisher is not running; attempting one restart
@PUBLISHER_DOWN@
--- trace
@ATTEST_ARGV@
@LOOKUP@
git rev-parse HEAD
git log -1 --format=%P HEAD
review_threads.sh 7
@GRAPHQL@
@SIGN_REVIEW@
@SIGN_EXECUTION@
gh pr edit 7 --body-file ~/Dropbox/FlowState/Metadata/attempts/fixture-packet/body.md
wait-merge.sh ~/Projects/FlowState.git/wt-ship 7
git rev-parse HEAD
systemctl --user is-active flowstate-admission.service
systemctl --user reset-failed flowstate-admission.service
systemctl --user start flowstate-admission.service
sleep 8
systemctl --user is-active flowstate-admission.service
journalctl --user -u flowstate-admission.service --no-pager -n 3
""", **LINES)


class AttestTest(HarnessTest):
    def attest(self, **extra):
        a = self.h.attempt
        return self.h.run("attest.sh", self.h.wt, test_support.SLUG, "7", "reviewer-session-0002",
                          a + "/findings.json", "No findings", "nothing was run", a + "/body.md", **extra)

    def test_normal_case_signs_edits_the_pr_waits_merges_and_records_the_delivery(self):
        run = self.attest()
        self.assertEqual(run.pin(), NORMAL)
        with open(os.path.join(self.h.attempt, "delivery.json")) as handle:
            note = json.load(handle)
        with open(os.path.join(self.h.attempt, "body.md")) as handle:
            body = handle.read()
        trailer = "Agent-Review: dropbox:/FlowState/Metadata/attempts/fixture-packet/agent-review-%s.json" % (
            self.h.next_sha)
        self.assertEqual((note["commit"], note["packet_id"], body.splitlines()[-1]),
                         (self.h.next_sha, "P/fixture", trailer))

    def test_a_pr_that_never_merges_exits_with_the_wait_and_leaves_no_delivery_note(self):
        run = self.attest(WAIT_MERGE_ITERS="1", GH_ADMISSION_STATE="pending", GH_ADMISSION_DESCRIPTION="rescanning")
        self.assertEqual(run.pin(), NEVER_MERGED)
        self.assertEqual(os.path.exists(os.path.join(self.h.attempt, "delivery.json")), False)

    def test_an_open_review_conversation_stops_before_anything_is_signed(self):
        self.assertEqual(self.attest(GH_THREADS="Copilot a.md:3 a finding\n").pin(), OPEN_CONVERSATIONS)

    def test_a_down_publisher_stops_the_wait_with_its_own_exit_code(self):
        self.assertEqual(self.attest(STUB_FAIL="systemctl").pin(), PUBLISHER_IS_DOWN)


if __name__ == "__main__":
    unittest.main()
