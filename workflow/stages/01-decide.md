# 01_decide - say what changes and why

One job: one change from `PLAN.md`, with its reason and every decision that belongs to the owner.

## Inputs
- Working (this run): the request, in the owner's words
- Reference (every run): PLAN.md in the workspace folder (see CONTEXT.md)

Do NOT load: the tool's scripts (not yet), other jobs.

## Process
1. Start the job: `mkdir -p jobs/$(date +%F)-<name>`, then copy `workflow/templates/decide.md` to
   `jobs/$(date +%F)-<name>/decide.md`
2. Fill `decide.md`: the change, the reason, what it touches, how it will be checked,
   and `Fixes:` (the stage page or gate it fixes, or `none`).
3. Decide everything else yourself and record the assumption. Where a question is open, write
   `Owner decision: <the question>` and one line under it: `Default: <what you do>` (then proceed and add
   `Assumed: <default>, <YYYY-MM-DD>, session <id>`), or, only for a kind below, `Owner-only: <kind>` (then ask and
   stop). When the answer comes, add `Owner's answer: <their words, verbatim, with the date>`; it wins, and is
   never a rewrite of the default.
   Before an `Owner decision:` line, search the store: write a question file (`question:`, `job:`, `keywords:`,
   `area:`, `scope:` lines) and run `python3 -I pipeline/ask_gate.py QUESTION_FILE`. Write the line only on
   `next: ask: owner`; on `next: answered: <path>`, quote that answer as the `Owner's answer:` line and do not ask.

Owner-only kinds: secret, login, physical, outward, scope, owner-reserved

Owner-reserved acts: App creation; branch protection; the project list; a size exception; a policy pin;
generating or rotating a key; setting release.auto; setting release.live_checkout;
the content of RELEASE-SETS.json; a hand edit of the live checkout

Two stops are no decision: a check still red after two honest attempts, and a rate limit (report the reset time).

Toolbox: start from `workflow/templates/decide.md`.

## Outputs
- `jobs/<date>-<name>/decide.md`

## Check
`pipeline/checks/owner_decision.py JOB/decide.md --proceeding` exits 0 (JOB is the job folder in the workspace; every
decision has a `Default:` or `Owner-only:` line, and an `Assumed:` line or an answer before you proceed; and, for a
job dated after 2026-12-26, an entry for each question in `jobs/<date>-<name>/asked.md`).
`python3 -I pipeline/checks/owner_decision.py --asked jobs/*/decide.md` is the lint, reported for the job at hand
(its own decide.md): an unasked decision in another job does not block this check.
The next stage reads whatever is here.
