# 05_attest - sign the review and its execution, reference the record in the pull request, merge

One job: the approved head's review record is signed and referenced in the pull request body, the pull request is
merged (stage 06 inside), its delivery note is written and the release gate is started.
Command: `pipeline/attest.sh WORKTREE SLUG PR REVIEWER_SESSION IMPLEMENTER_SESSION FINDINGS SUMMARY ORACLE BODYFILE`,
run in a signer turn (below). Eight arguments exit 2 naming the usage.

## Inputs
- Arguments: the worktree at the reviewed head; SLUG; the pull request number; REVIEWER_SESSION, the id in
  `$W/$K.sid`; IMPLEMENTER_SESSION, the session that made the change (before this packet it was the running
  session); FINDINGS, the path of a JSON file (a list of `{id, severity, status}`; the signer only requires a
  list, but merge admission refuses a P0 to P2 finding whose status is not `resolved`: by convention `severity` is
  `P0` to `P3` and `status` is `resolved` or `open`; `[]` from `templates/findings.json`); SUMMARY and
  ORACLE, texts (not files): the review's summary and its negative-oracle evidence;
  BODYFILE, the pull request's body file (`$W/$K-body.md`).
- Files: a delivery's evidence folder, `<attempts>/SLUG/`, is `FACTORY_EVIDENCE_ROOT` / `FACTORY_EVIDENCE_TREE` /
  `FACTORY_EVIDENCE_ATTEMPTS` / SLUG; `<attempts>/SLUG/packet.json` (the delivery note's packet id; its `plan_ref`,
  when it holds one, names the plan the review is weighed against, a page under `evidence.plans`); the three
  sessions' files under `~/.pi/agent/sessions/`, observed by the signer before anything is signed.
- Profile keys (the profile file, by `profile.sh`; braces expand): `FACTORY_HOME` (the signer's Python is its
  `venv`; its keys sign), `FACTORY_EVIDENCE_{ROOT,TREE,ATTEMPTS,REF_PREFIX,PLANS}`,
  `FACTORY_RECORDS_{AGENT_REVIEW_FILE,REVIEW_EXECUTION_FILE,REVIEW_TRAILER,DELIVERY_FILE,PACKET_FILE}`,
  `FACTORY_REPOSITORY_SLUG`, `FACTORY_PATHS_{LINKS,WORK}`; the tables: `[repository]`, `[evidence]`, `[records]`
  (the signer and `record_delivery.py` read it again), `[checks]`, `[paths]`, `[review]` (the signers) and `[queue]`
  (the merge queue's: unset here, so its defaults). Stages 06 and 07 name what `wait-merge.sh` and `release_gate.sh`
  read (`[services]`, `[checks]`, `[release]` among them); `review_threads.sh` reads none: `attest.sh` hands it the pull
  request number and the repository slug.
- Environment: `PI_SESSION_ID`, the signer's session, a third one: persisted, launched as a `review.signers` agent
  (the profile names none: `factory-signer`), its transcript naming the head sha and the PR, and neither the
  reviewer's nor the implementer's (else exit 1, nothing written, no signing key read). Three sessions deliver: the
  implementer (IMPLEMENTER_SESSION) made the change, the reviewer (REVIEWER_SESSION) approved it, and the signer
  runs `attest.sh` in the attest turn below. Two exceptions. The queue's re-attest of a clean rebase (stage 06 runs
  it, `FACTORY_REATTEST=1`): the implementer's and the signer's transcripts may name the reviewed head instead, which
  git proves (the signer's `reviewed_head`) to be the head's clean rebase; the reviewer's names the head. An amend
  (stage 02 or 04): the implementer's may name the head it replaced, which git proves the same way
  (`amended_head`); the reviewer's and the signer's name the head.

### The attest turn
The signer is a turn `pipeline/pi-review.sh --turn` starts in the worktree (`--branch BRANCH` too, when the branch
is not SLUG or ending `/SLUG`):

    pipeline/pi-review.sh --turn --slug SLUG --role sign factory-signer WORKTREE PROMPT

PROMPT names the head sha and the pull request number and holds one command, which starts `attest.sh` detached:
the signer agent runs one command and prints its output, and the turn ends before the merge wait. With `W` the
profile's `paths.work`, the prompt holds this command on one line:

    nohup bash WORKTREE/pipeline/attest.sh WORKTREE SLUG N REVIEWER_SESSION IMPLEMENTER_SESSION \
        W/SLUG-findings.json "SUMMARY" "ORACLE" W/SLUG-body.md > W/SLUG-attest.log 2>&1 < /dev/null &

Both records are signed in the script's first seconds, while the turn's session is live and before `wait-merge.sh`;
stage 06's wait (about 22 minutes) then runs on its own and `$W/SLUG-attest.log` holds its output. The turn saves
`$W/SLUG-sign.out` and `$W/SLUG-sign.session`, and `delivery_status.py` prints the command at `review approved`.
When the signer's own session is not yet observed (its file is written late), the same session signs in a second
turn: the command above with `--session SID` and the same prompt. A run killed mid-wait is resumed as stage 06
says.

Do NOT load: the runtime home `.factory` (keys, config, state: never read or listed), the signer's body.

## Process
1. Loads the profile; eight arguments exit 2 naming the usage; `review_threads.sh PR`: one unresolved
   conversation, exit 1, nothing signed. Then `pipeline/checks/review_weighs.py` weighs the review: when
   `<attempts>/SLUG/packet.json` holds a `plan_ref`, the newest message of the reviewer's session holding a
   `WEAKENS/STRENGTHENS:` section (a rebase confirmation's later reply is read past) must weigh every path of the
   pull request's diff (the first parent's, to HEAD), against that plan, a page of `evidence.plans`; a plan created
   before the cut of 2026-12-26 is not judged. A record missing or naming no plan (a repair, an amend) is not
   judged: the script says so on stderr and goes on. A record that is there and cannot be read, and a changed path
   that starts with `-` (the check's parser would read it as an option), stop the script: exit 1, nothing signed.
2. `signers/attest.py review`, then `execution` (the home's venv): the reviewer, the implementer and the running
   signer session are observed against the local session store first, as the signer's docstring says; the observer
   reads the harness session stores (`signers/session_observation.py` names the three) and refuses an id found in two
   files; the review record, then the receipt, is signed. The signer's id goes to no record.
3. BODYFILE: drops every old trailer line, appends `<FACTORY_RECORDS_REVIEW_TRAILER>: <the record's reference>`;
   `gh pr edit --body-file`.
4. `merge_queue.py enqueue` (the pipeline's queue; `specs/merge-queue/README.md`): the new head's place, its
   `queue-entry.json` under `<attempts>/SLUG/`; once the queue takes it, the arguments are saved in
   `$W/pr-PR-attest.argv`. Without the qualification record the queue refuses a second live entry ("no qualification
   record"): the script says on stderr that the PR waits unqueued, as before, removes any saved arguments and goes on
   to stage 06 (exit 0 is still possible); any other refusal is exit 1. An entry whose wait ended without a merge or
   an eject (a killed wait, a closed PR) stays live and so makes every later PR wait unqueued until
   `python3 -B pipeline/merge_queue.py prune` drops it (stage 06). With `FACTORY_REATTEST=1`
   (the queue re-attesting a rebased head, from stage 06) the script ends here, exit 0.
5. `wait-merge.sh WORKTREE PR` (stage 06); its exit is this script's when not 0 (8: ejected from the queue).
6. `record_delivery.py`: the delivery note of the merge commit (an existing note naming another commit: exit 1).
7. `release_gate.sh WORKTREE` in the background (stage 07), its log in `$W/$slug-release.log`.

## Outputs
- Signed, under `<attempts>/SLUG/`: the review record and the execution receipt, as `[records]` names them
  (`{head}` filled in). The pull request body with its trailer; the merge; `delivery.json`; this stage's line in
  the job's `timing.md`; the release gate's log `$W/$slug-release.log`.

## Check
Exit 0: the pull request is merged, the note is written, the gate is started. Stops: exit 1 with review
conversations open (resolve them, run again); exit 1 with the review weighing no path (`the review does not weigh
every change`: have the reviewer weigh each changed path in a `WEAKENS/STRENGTHENS:` section, then run again) or
with the changed paths unreadable; exit 2 when the weighing check cannot judge (its one line names the missing plan
file or the session); exit 1 naming the signer session (not a signer turn, or the
reviewer's or the implementer's: run the attest turn above); stage 06's exit, as its page says; exit 2, eight
arguments; exit 4, no profile.
