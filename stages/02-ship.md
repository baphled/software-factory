# 02_ship - commit through the profile's commit command, rebuild the admission record, gate, push

One job: the change is committed on its branch and pushed, with the admission record the push's hook reads.
Command: `pipeline/ship.sh WORKTREE SLUG MSGFILE SOURCE [amend]`. A new delivery starts with
`pipeline/new-delivery.sh SLUG [WORKTREE]`, which copies `templates/` into `W` as `$W/SLUG-msg.txt` (this page),
`-body.md` and `-task.txt` (stage 03) and `-findings.json` (stage 05), refusing to overwrite; `delivery_status.py`
says which step each delivery in `W` is at, from the files alone.

## Inputs
- Arguments: the worktree, HEAD at the integration branch's tip on the profile's remote (after stage 01), or in
  new mode at an older commit of the branch (one with no commit of its own), when it moved during the build; SLUG,
  the delivery's name; the message file; SOURCE, the record's attribution label; `amend` for an in-flight pull
  request.
- Files: the message file (`$W/$slug-msg.txt`, from `new-delivery.sh`); the evidence pack sealed and every
  required read present (else no record is built);
  `<attempts>/SLUG/packet.json` and `<attempts>/SLUG/plan-approval.json` when the delivery has a packet:
  the profile names work-model commands, and stage 00 wrote both (else ship refuses, below); the plan the packet
  record names (`plan_ref`: a file of the plans folder, its bytes the record's `plan_sha256`).
- Profile keys (the profile file, by `profile.sh`; braces expand): `FACTORY_PATHS_{LINKS,WORK,TOOLS,SCRATCH}`,
  `FACTORY_EVIDENCE_{ROOT,TREE,ATTEMPTS,REF_PREFIX,PLANS}`, `FACTORY_RECORDS_ADMISSION_FILE`,
  `FACTORY_RECORDS_{PACKET_FILE,PLAN_APPROVAL_FILE,DELIVERY_FILE}`, `FACTORY_SOURCE_PACKET_IDS`,
  `FACTORY_REPOSITORY_SLUG`, `FACTORY_CHECKS_{REPAIR_ENV,REPAIR_NOTE,WORKFLOW,RED_JOB_PREFIX}`,
  `FACTORY_COMMANDS_RECORDS_ENV`, `FACTORY_REPOSITORY_{REMOTE,INTEGRATION_BRANCH}`, `FACTORY_HOME` (its `venv` is on
  PATH for the push);
  `docs_precheck.py` and `build_record.py` read `[docs]`, `[evidence]` and `[records]` themselves.
- Profile tables run by `gates.py`: the `[[gates]]` of phases `pre-commit` then `pre-push`, and the commands
  `commands.commit`, `commands.push` and `commands.free_disk` (the built-in commit is `git commit -q -F
  $FACTORY_MSG` and the built-in push `git push -f -u $FACTORY_REMOTE $FACTORY_BRANCH`; no free_disk means nothing
  is freed). Their words may name `$FACTORY_BASE_SHA`, `_SLUG`, `_BRANCH`, `_MSG`, `_RECORD`, `_REPORT` (a fresh path
  for a gate's report) and `$FACTORY_TOOLS`; `gates.py`'s docstring has the whole contract.
- Environment: `PI_SESSION_ID` (the attribution); `FACTORY_SOURCE_PACKET_IDS` (empty or unset: the profile
  names no work-model commands and the packet check is skipped); the repair variable, when the integration
  branch is red.

Do NOT load: the last delivery's files in `paths.work` (copy no glue file from them), the gate scripts, `.factory`.

## Process
1. Loads the profile (none: exit 4); stops (exit 1) when the delivery has merged, before its own fetch (see Check);
   under 5 GB free, runs `commands.free_disk`; fetches the integration branch
   from the profile's remote; `BASE` is its tip.
2. `amend`: when `BASE` has moved, rebases onto it carrying uncommitted edits as a patch, then
   `git reset --soft BASE`; without `amend`, HEAD must equal `BASE` or be an ancestor of it (every commit it
   holds is on the branch).
3. New mode only: `next_red.sh` (the newest push run of `checks.workflow`, its jobs named with
   `checks.red_job_prefix`); a red integration branch stops unless the repair variable is set (its value becomes
   the repair note under `<attempts>/SLUG/`). When the profile names packets and the repair variable is
   empty, a missing packet record or plan approval refuses here too (exit 1, nothing committed, naming
   `pipeline/new_packet.py` and `pipeline/approve.sh`); a repair delivery ships without them. Then, when HEAD is an
   older commit of the branch, the uncommitted work is carried onto `BASE` as a plain patch (as `amend` carries it,
   built from the real index too, and stricter than a three-way merge), checked first in a scratch index. Work
   that does not apply, or a scratch step that fails, stops ship (exit 1) with the worktree, its index and HEAD as
   they were and no patch left. A failure after the move keeps the patch in the scratch folder and names it.
4. `git add -A`; `docs_precheck.py`; `build_record.py --pending`: the pending admission record.
5. The `pre-commit` gates (a blocking failure stops here: nothing committed), then `commands.commit` with
   MSGFILE, the pending admission record and its reference: the built-in commit ends its message with the profile's
   trailer naming that record (a project's own commit command gets the same two variables and adds it itself);
   then `build_record.py` writes the committed record and the records map.
   When the map names a spec file (a path whose last part matches `test_*.py`), the `red_on_base.py` beside
   `ship.sh` runs each new or changed spec case in two throwaway worktrees, on `BASE` with the head's spec file
   and on `HEAD`; a case that does not fail on `BASE`, or does not pass on `HEAD`, stops ship here (not pushing),
   with one exception: a guard the packet's approved plan declares. Before the check, and only with a spec file among
   the record's own paths, in a profile naming work-model commands (`FACTORY_SOURCE_PACKET_IDS`) with `packet.json`
   and `plan-approval.json` regular files, `pipeline/checks/declared_guards.py` reads the `Guards:` lines of the
   packet's Test oracle in the plan the record names, and the check takes it as `--guards=`: such a case may pass
   on `BASE` and must pass on `HEAD`; else the check is strict. A reader fault (a changed plan, a missing one) stops
   ship here before the check; a `packet.json` that is no regular file gives no guards. No spec file: nothing runs.
6. The `pre-push` gates in the profile's order (a blocking failure stops: not pushing; a gate with `blocking =
   false` is reported), then `commands.push`, the records map exported for the pre-push hook under
   `FACTORY_COMMANDS_RECORDS_ENV`.
7. Ship does not merge and does not queue. The delivery joins the merge queue (`merge_queue.py`) at stage 05, which
   enqueues the approved head.

Toolbox: start from `templates/`.

## Outputs
- The commit, pushed; `<attempts>/SLUG/admission.json` (`records.admission_file`); the records map
  `$W/$slug-records.json` (`W` is `paths.work`), exported as `FACTORY_COMMANDS_RECORDS_ENV`; any gate's `log`
  file under `W`; in new mode with the integration branch red, the repair note `<attempts>/SLUG/<checks.repair_note>`.
- The job's `timing.md`: this stage appends its line.

## Check
Exit 0, the last line `HEAD=<sha> BASE=<sha>`, the remote branch at `HEAD`. Exit 1: not on the current
integration branch; the uncommitted work cannot be carried onto it, or was not carried (above); it is red; a packet
delivery without its packet record or plan approval (above); a docs line over the limit; the commit, a blocking gate
or the push failed (its log is named). The remote and the branch are the profile's `repository.remote` and
`repository.integration_branch`.
Exit 1 too when the delivery has merged: its delivery note names a merge commit or cannot be read (before the fetch;
nothing staged or written).
Exit 1 too when a new or changed spec case passed on the base or failed on the head, or that run could not finish
(the `red-on-base:` lines name each case), or the packet's declared guards cannot be read: the reader refused the
plan the record names, is missing from the tool's checkout or could not run. Its own line comes first, then
`ship: the packet's declared guards cannot be read; not pushing`; the check does not run.
Exit 3: `build_record.py` refused a delivery note written while ship ran, or one ship's text check let pass; it wrote
nothing, but ship may have staged and, in the committed form, written the pending record and committed.
