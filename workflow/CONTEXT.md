# Software factory workspace: turn a requested change into a landed, checked change in the tool

One job: take one change from the plan, make it in the tool's repository, have a different agent check it, and land it.

## Inputs
- Working (this job): `jobs/<date>-<name>/decide.md`
- Reference (every job): _meta/owner-directions.md (the owner's words; they win over any later step), PLAN.md,
  the stage page for the current stage, the tool's `README.md` and its tests

Where things are: this page, `workflow/stages/`, `workflow/templates/` and the scripts `workflow/tools/status.py`,
`workflow/tools/claim.sh`, `workflow/tools/start-job.sh`, `workflow/tools/finish-job.sh` and
`workflow/tools/land-pr.sh` are in the factory repository. The job folders (`jobs/`), `_meta/` and PLAN.md are in the
workspace folder `~/Dropbox/software-factory`; run the scripts with `FACTORY_PLAN_HOME` set to it. A stage page's path
to a template is repository-relative (`workflow/templates/decide.md`).

The stages, in order: [01 decide](stages/01-decide.md), [02 change](stages/02-change.md), [03 check](stages/03-check.md),
[04 land](stages/04-land.md), [05 canary](stages/05-canary.md).

Do NOT load: other jobs' folders, the delivering project's governance pack, its plans, old plan revisions.

## Process
1. If the job has no `decide.md`, or an `Owner-only:` decision with no answer, stop and say which; a `Default:` is
   proceeded on. Claim the job (`workflow/tools/claim.sh`); stop if someone else holds it.
2. Follow the stage page that `workflow/tools/status.py` names. The tool's code is changed only in its repository,
   tests first.
3. An agent other than the one that made the change writes `check.md`.
4. Land only at a quiet point, and record in `landed.md` what landed.

## Outputs
- `jobs/<date>-<name>/`: `decide.md`, then `change.md`, then `check.md`, then `landed.md`
- `jobs/<date>-<name>/timing.md`: one line per outermost stage of the job, appended by the pipeline, never by hand
- a pull request merged into the tool's `next` (the live checkout, the `live` worktree of the bare repository),
  and a release on `main` when one is cut
  (`make release`); nothing kept aside as a backup

## Check
`python3 -I workflow/tools/status.py` shows the job as `4 of 4 landed`, and both test commands in the tool's
`README.md` pass.
A fresh agent started in this folder answers "what is in progress and what is next" from `AGENTS.md` plus at most two
reads.
