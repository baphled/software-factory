# 01_precheck - the read-only gates on the uncommitted change, before anything is committed

One job: the profile's `precheck` gates (the ones that only read commits) run on the worktree's uncommitted
changes in a throwaway worktree; the worktree and its branch are not touched.
Command: `pipeline/precheck.sh WORKTREE BASE_SHA`.

## Inputs
- Arguments: the worktree holding the change (edited and new files, nothing committed); BASE_SHA, what the change
  is measured from (the integration branch's commit the branch is on).
- Profile keys (`factory.toml`, loaded by `profile.sh`): `FACTORY_PATHS_SCRATCH` (the throwaway worktree's folder,
  removed on exit) and the `[[gates]]` whose `phase` is `precheck`, each with its `argv`, `blocking`, `timeout`,
  `filter`, `output`, `strip_colour`, `on_timeout`, `on_error` and `when_paths`. `gates.py` runs them; no gate
  means none run. A gate's `argv` may name `$FACTORY_BASE_SHA` (BASE_SHA), `$FACTORY_REPORT` (a path under the
  scratch folder, for a gate that writes a report) and `$FACTORY_TOOLS` (`paths.tools`).
- The project's own: the programs those gates name, as the profile writes them; nothing here names one.
  Nothing is linked into the scratch checkout: a project whose gates need an installed dependency folder lists
  that step as a precheck gate.

Do NOT load: `ship.sh` (the next step commits), the gate scripts' bodies, the runtime home `.factory`.

## Process
1. Loads the profile (no profile: exit 4); `git worktree add --detach` at HEAD under the scratch folder.
2. Copies the change in: the tracked edits as a patch, the new files as a tar; commits it as `precheck` with the
   hooks off; nothing to check: exit 2.
3. `gates.py run --phase precheck`: each gate in the order the profile lists them, printed as `== <name>` (a gate
   with `blocking = false` as `== <name> (reported, not required)`) with the lines its `filter` and `output` keep.
   A blocking gate that fails adds `FAILED (exit N)`; a gate that does not block never fails the run.
   A profile may list `pipeline/checks/gate_integrity.py` here (`blocking = false`): it tags removed or disabled tests, loosened
   lint rules and weakened CI steps (RH-1 to RH-3) in the globs the profile gives, for the reviewer; it never fails.
   After the gates, a project whose profile leaves `icm.skill_dir` empty gets `== icm-architect skill (reported, not
   required)` and one line saying how to set it; the exit status stays the gates' own.

## Outputs
- Nothing kept: the scratch folder is removed on exit. The lines it printed.

## Check
Exit 0 and no `FAILED (exit N)` line: every gate ran and none that blocks failed. A failed gate does not stop
the others; the exit is 1, and the gate's own lines say what to fix; then run this again, then stage 02.
