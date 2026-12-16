# 05_attest - sign the review and its execution, reference the record in the pull request, merge

One job: the approved head's review record is signed and referenced in the pull request body, the pull request is
merged (stage 06 inside), its delivery note is written and the release gate is started.
Command: `pipeline/attest.sh WORKTREE SLUG PR REVIEWER_SESSION FINDINGS SUMMARY ORACLE BODYFILE`.

## Inputs
- Arguments: the worktree at the reviewed head; SLUG; the pull request number; REVIEWER_SESSION, the id in
  `$W/$K.sid`; FINDINGS, the path of a JSON file (a list of `{id, severity, status}`; the signer only requires a
  list, but merge admission refuses a P0 to P2 finding whose status is not `resolved`: by convention `severity` is
  `P0` to `P3` and `status` is `resolved` or `open`; `[]` from `templates/findings.json`); SUMMARY and
  ORACLE, texts (not files): the review's summary and its negative-oracle evidence;
  BODYFILE, the pull request's body file (`$W/$K-body.md`).
- Files: a delivery's evidence folder, `<attempts>/SLUG/`, is `FACTORY_EVIDENCE_ROOT` / `FACTORY_EVIDENCE_TREE` /
  `FACTORY_EVIDENCE_ATTEMPTS` / SLUG; `<attempts>/SLUG/packet.json` (the delivery note's packet id); both
  sessions' files under `~/.pi/agent/sessions/`, observed by the signer before anything is signed.
- Profile keys (`factory.toml`, by `profile.sh`; braces expand): `FACTORY_HOME` (the signer's Python is its
  `venv`; its keys sign), `FACTORY_EVIDENCE_{ROOT,TREE,ATTEMPTS,REF_PREFIX}`,
  `FACTORY_RECORDS_{AGENT_REVIEW_FILE,REVIEW_EXECUTION_FILE,REVIEW_TRAILER,DELIVERY_FILE}`, `FACTORY_REPOSITORY_SLUG`,
  `FACTORY_PATHS_{LINKS,WORK}`; the signer and `record_delivery.py` read `[records]` again.
- Environment: `PI_SESSION_ID`, the implementer's session (unset: the script stops; the reviewer's own: refused).

`attest.sh` holds the merge wait of stage 06 (about 22 minutes) and can outlast an agent tool's time limit (a 600 s
limit killed one mid-wait). Run it detached, its output in a file under the work folder, and read that file; or run it
under a timeout longer than stage 06's wait. A run killed mid-wait is resumed as stage 06 says.

Do NOT load: the runtime home `.factory` (keys, config, state: never read or listed), the signer's body.

## Process
1. Loads the profile; `review_threads.sh PR`: one unresolved conversation, exit 1, nothing signed.
2. `signers/attest.py review`, then `execution` (the home's venv): both sessions are observed against the local
   session store first, as its docstring says; the observer reads the harness session stores (Pi, Claude Code,
   OpenCode) and refuses an id found in two files; the review record, then the receipt, is signed.
3. BODYFILE: drops every old trailer line, appends `<FACTORY_RECORDS_REVIEW_TRAILER>: <the record's reference>`;
   `gh pr edit --body-file`.
4. `wait-merge.sh WORKTREE PR` (stage 06); its exit is this script's when not 0.
5. `record_delivery.py`: the delivery note of the merge commit (an existing note naming another commit: exit 1).
6. `release_gate.sh WORKTREE` in the background (stage 07), its log in `$W/$slug-release.log`.

## Outputs
- Signed, under `<attempts>/SLUG/`: the review record and the execution receipt, as `[records]` names them
  (`{head}` filled in). The pull request body with its trailer; the merge; `delivery.json`; the release gate's
  log `$W/$slug-release.log`.

## Check
Exit 0: the pull request is merged, the note is written, the gate is started. Stops: exit 1 with review
conversations open (resolve them, run again); stage 06's exit, as its page says; exit 4, no profile.
