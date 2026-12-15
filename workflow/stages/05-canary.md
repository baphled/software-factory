# 05_canary - prove a changed live script on one real delivery

One job: after a change to a script the live pipeline runs reaches the live checkout, one small real project pull
request goes through the pipeline, and the job records the result. Skip this stage for a change that touches only tests,
docs or CI.

## Inputs
- Working (this run): `landed.md` of the job that changed a live script
- Reference (every run): the delivering project's own process

Do NOT load: other jobs.

## Process
1. Pick a small real change that the project wants anyway (not a throwaway), in the project's own process, and deliver it
   with the live scripts: plain ship, open-pr, attest, wait-merge.
2. Watch for any step that behaves differently from the recorded behaviour. If one does, stop: revert the job (stage 04's
   undo), pull, install, and say which step.
3. Append to the job's `landed.md`: the pull request, its merge commit, what the delivery exercised, and anything that
   differed.

## Outputs
- a merged project pull request, and a `Canary` section in `landed.md`

## Check
`landed.md` holds a `Canary` section naming the merged pull request, which merged with every gate and review as normal.
An example: `jobs/2026-12-11-feat-size-budget/`.
