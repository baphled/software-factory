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
3. Decide everything else yourself and record the assumption. Only where nothing but the owner can decide, write
   `Owner decision: <the question>`, ask, and stop. When the answer comes,
   add `Owner's answer: <their words, verbatim, with the date>`.

## Outputs
- `jobs/<date>-<name>/decide.md`

## Check
`decide.md` has no `Owner decision:` line without an `Owner's answer:` line. The next stage reads whatever is here.
