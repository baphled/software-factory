# 02_ship - commit through the project's commit command, rebuild the admission record, gate, push

One job: the change is committed on its branch and pushed, with the admission record the push's hook reads.
Command: `pipeline/ship.sh WORKTREE SLUG MSGFILE SOURCE [amend]`. A new delivery starts with
`pipeline/new-delivery.sh SLUG [WORKTREE]`, which copies `templates/` into `W` as `$W/SLUG-msg.txt` (this page),
`-body.md` and `-task.txt` (stage 03) and `-findings.json` (stage 05), refusing to overwrite; `delivery_status.py`
says which step each delivery in `W` is at, from the files alone.

## Inputs
- Arguments: the worktree, HEAD at `origin/next` (after stage 01); SLUG, the delivery's name; the message file;
  SOURCE, the record's attribution label; `amend` for an in-flight pull request.
- Files: the message file (`$W/$slug-msg.txt`, from `new-delivery.sh`); the evidence pack sealed and every
  required read present (else no record is built);
  `<attempts>/SLUG/packet.json` when the delivery has a packet.
- Profile keys (`factory.toml`, by `profile.sh`; braces expand): `FACTORY_PATHS_{LINKS,WORK,TOOLS,SCRATCH}`,
  `FACTORY_EVIDENCE_{ROOT,TREE,ATTEMPTS,REF_PREFIX}`, `FACTORY_RECORDS_ADMISSION_FILE`, `FACTORY_REPOSITORY_SLUG`,
  `FACTORY_CHECKS_{REPAIR_ENV,REPAIR_NOTE}`, `FACTORY_COMMANDS_RECORDS_ENV`, `FACTORY_HOME` (its `venv` is on PATH
  for the push); `docs_precheck.py` and `build_record.py` read `[docs]`, `[evidence]` and `[records]` themselves.
- Environment: `PI_SESSION_ID` (the attribution); the repair variable, when `next` is red.

Do NOT load: the last delivery's files in `paths.work` (copy no glue file from them), the gate scripts, `.factory`.

## Process
1. Loads the profile (none: exit 4); `git fetch origin next`; `BASE` is its tip.
2. `amend`: when `BASE` has moved, rebases onto it carrying uncommitted edits as a patch, then
   `git reset --soft BASE`; without `amend`, HEAD must equal `BASE`.
3. New mode only: `next_red.sh`; a red `next` stops unless the repair variable is set (its value becomes the
   repair note under `<attempts>/SLUG/`).
4. `git add -A`; `docs_precheck.py`; `build_record.py --pending`: the pending admission record.
5. The project's gates, literals in the script: `scripts/check_test_contract.py`, then
   `make ai-commit FILE=MSGFILE RECORD=<admission record>`; then `build_record.py` writes the committed record
   and the records map.
6. `make check-code-contract`; the docs gate (blocking); the linter, the security scan and govulncheck (advisory);
   `git push -f -u origin <branch>`, the records map exported for the pre-push hook.

## Outputs
- The commit, pushed; `<attempts>/SLUG/admission.json` (`records.admission_file`); the records map
  `$W/$slug-records.json` (`W` is `paths.work`), exported as `FACTORY_COMMANDS_RECORDS_ENV`; the scan's report
  `$W/$slug-gosec.txt`; in new mode with `next` red, the repair note `<attempts>/SLUG/<checks.repair_note>`.

## Check
Exit 0, the last line `HEAD=<sha> BASE=<sha>`, the remote branch at `HEAD`. Exit 1: not on current `next`; `next`
red; a docs line over the limit; the commit, the docs gate or the push failed (its log is named). `next` and
`origin` are the script's literals today.
