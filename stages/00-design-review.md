# 00_design-review - a draft ADR is reviewed by a design turn and walked to accepted

One job: a draft ADR of the store gets one design-review turn by a plan reviewer who did not write it; each ADR the
reviewer accepts is set to accepted, numbered if it was a draft, and listed in the store's ADR index. Run by the
job's lead agent, in a linked worktree, in the foreground.

## Inputs
- The job's decide record, which names the draft ADRs to review, and each ADR file in the store's ADRs folder. The
  store is read only except for the ADR files and the index.
- A prompt file the lead writes. It asks, for each ADR, one verdict line, `KEY: ACCEPT` or `KEY: STAYS PROPOSED`,
  and the evidence for it. KEY is the ADR's `adr:` value (`ADR-0003`) or, for a draft, its file name without `.md`
  (`draft-status-from-records`).
- Arguments of the turn: JOB, a slug that does not end `-plan`; BRANCH and WORKTREE, a linked worktree on BRANCH;
  AGENT, an agent of the profile's list of plan reviewers (review.plan_reviewers) that did not write the ADR.
- For a draft, the top level of a worktree of the project, which gives its next number.

Do NOT load: the plans' bodies, a findings file, the ADRs the job does not name, `.factory`.

## Process
1. The job's lead agent writes the decide record naming the drafts, then the prompt file (see Inputs).
2. The lead starts the turn:
   `pipeline/pi-review.sh --turn --slug JOB --branch BRANCH --role design AGENT WORKTREE PROMPT_FILE`.
   The reply is the `.out` that its `saved ... and ...` line names, and the `.out` and `.session` pair comes only from
   the turn, never written by hand. A stopped turn leaves a newer `.out` and is run again before the command of step
   3 will accept it. The reviewer may not be the ADR's author; no record checks that.
3. For each `ACCEPT` the lead runs `python3 -I pipeline/adr_accept.py ADR_FILE REPLY [--worktree WORKTREE]`, REPLY
   being that `.out`. A draft needs `--worktree`, the top level of a worktree. A verdict of STAYS PROPOSED leaves the
   ADR as it is.
4. The lead edits the ADR's row of the store's ADR index by hand. This departs from the store's ADR guide, which asks
   for the index's tool, because no such tool exists.
5. The plan's author names the accepted ADR in a plan and runs
   `python3 -I pipeline/plan_lint.py PLAN WORKTREE`, which then passes the ADR.

## Outputs
- The ADR file: `status: accepted`, a `review:` line naming the reply, the number of a draft in its `adr:` line and
  heading, and its Status bullet. The command prints one line naming the ADR and its number, and says the index was
  not changed.
- The reply, `W/JOB-design.out`, and `W/JOB-design.session`, written by the turn.
- The ADR's row of the store's ADR index, edited by hand.
- Refusals: exit 1 when a condition fails (one stderr line, nothing written), exit 2 when an input cannot be used.

## Check
`python3 -I pipeline/adr_accept.py ADR_FILE REPLY` exits 0, and `python3 -I pipeline/plan_lint.py PLAN WORKTREE` prints
`plan_lint: OK` for a plan that names the ADR.
