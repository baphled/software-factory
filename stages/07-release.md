# 07_release - cut a release when a release set is complete, into the release branch

One job: the release branch gets the integration branch's releasable commits as one `--no-ff` merge, the Release
workflow tags and versions them, and the branch's protection is back as it was. Two entries: stage 05 starts
`pipeline/release_gate.sh WORKTREE` in the background after a merge; by hand, `make release` from the release
worktree runs `pipeline/release_cli.py --worktree . [--dry-run] [--boundary SHA]`.
`factory software release-due` says, read-only, whether a release is due. With `release.auto` off (the default)
nothing is released unless a release set is complete or a person runs it.

## Inputs
- Files: every delivered packet's `<attempts>/<slug>/delivery.json`; the sets file under the plans folder
  (`RELEASE-SETS.json`, optional: absent means no set is due);
  `.releaserc.json` (the expected assets); the release worktree, on the release branch,
  clean and at its remote tip; the integration tip, its check runs completed and green.
- Profile keys (the profile file; the gate and the tool both read it; braces expand): `FACTORY_PROJECT_ROOT`,
  `FACTORY_REPOSITORY_{SLUG,REMOTE,INTEGRATION_BRANCH,RELEASE_BRANCH,RELEASE_WORKTREE}`,
  `FACTORY_EVIDENCE_{ROOT,TREE,PLANS,RELEASE_SETS,ATTEMPTS}`, `FACTORY_PATHS_{LINKS,SCRATCH}`,
  `FACTORY_CHECKS_{REQUIRED,ADMISSION_CONTEXT}` (the required checks when the forge cannot protect the branch),
  and the optional `[release]` table: `release.auto` (`off`, `on-merge`, `daily`, `plan` or `batch(N)`; default
  `off`) and `release.live_checkout` (an absolute path; default empty, which is off).
- Environment: `DRY_RUN` (empty, 0 or 1; anything else stops `make`), `BOUNDARY=<sha>` (the integration tip),
  `RECORD=<dir>` (a restore), `RELEASE_GATE_DRY=1` (the gate stops after its dry run), `GH_REPO`.

Do NOT load: the release tool's modules (`release_cut.py`, `release_git.py` and the rest: their docstrings say
what they check), other releases' records, `.factory`.

## Process
1. The gate: fetches both branches; `release_gate.py` prints the due sets. An absent sets file is no due set (one
   note, exit 0); a broken one is exit 2. Due sets go to step 3, whatever `release.auto` says.
2. The policy: with no set due and `release.auto` not `off`, the gate waits up to 45 minutes for the tip's checks,
   then asks `release_policy.py`. It says go only when all hold: the due check passes with every check known; the
   newest release record is neither failed nor pending (the pause, below); and the mode's rule: `on-merge` any,
   `daily` the last release tag at least 24 hours old, `batch(N)` at least N releasable commits not yet released,
   `plan` a finished plan (every packet delivered, on the integration branch) whose unreleased commits earn a
   level; with no plan finished, a breaking `fix` commit, or an unreleased commit older than `release.max_age_days`
   (14 by default, whole days) that earns a level, also goes (the valves: the other checks still apply). The
   decision is made from the commit types alone: neither the plan's nor a packet's kind decides. A kind
   that disagrees with its commit will show in `factory software release-due` and needs no recovery.
   No go is one line, `release gate: no automatic release (<why>)`, exit 0, no log folder. Exit 2 or 4 from the
   policy leaves `notice.txt` and `policy.log` in the gate's log folder, and the gate exits the same. The log's
   `due.jsonl` holds the policy's answer and the commit of `factory.toml` that set it.
   The policy and step 1's due check are asked about the repository, not the delivery's worktree: that one is
   removed while the checks are waited for.
3. The gate refuses an integration branch without `pipeline/release_cli.py`; waits up to 45 minutes for the tip's
   checks (once: step 2 did on the policy path); fast-forwards the release worktree; runs the tool from an
   export of the integration branch: `--dry-run` first (refused: its exit), then the release, unless the dry run
   answers nothing to release (`release gate: nothing to release`, exit 0). When the tool holds
   `pipeline/publisher_install.py` and the profile names no live checkout, the gate then installs the new release
   into the publisher: a clean checkout of the tag's commit, the installer with `--go` (with a live checkout named,
   step 6's sync installs it). Logs under `<attempts>/<day>-release-gate/`.
   The tool and the live sync are run without the delivery repository's default home, so each finds the release
   worktree's own home; a home `FACTORY_HOME` names anywhere else is passed on unchanged.
4. The tool (`release_cli.py`; its docstring says each refusal and step) first takes the run lock,
   `<paths.work>/<slug>-release.lock`, shared by `make release`, its dry run, its restore and the gate; a second run
   prints `release: another release is running`, exits 2 and changes nothing (the gate says `release gate: another
   release is running; skipped`, exit 0). It refuses a pending record, an unready worktree or candidate, or a cut
   that would leave a release set half-merged; answers
   nothing releasable with `release: nothing to release: <why>`, exit 0, no record; keeps the release branch's
   protection, lifts it, publishes (`git merge --no-ff`, `git push --no-verify`), waits for the Release workflow,
   verifies the bot's `chore(release)` commit and tag; then always restores the protection with a read-back and
   seals a record.
5. A dry run or release that fails leaves `notice.txt` in the gate's log folder: the exit, the record and the next
   command (`make release-restore RECORD=<dir>` after exit 6, else read the log). A release that succeeds the same
   day removes it.
   `factory software resume` and `factory software status` print the
   newest notice. A failed or pending record also pauses the policy: no automatic release until a later release
   succeeds, by hand or by `make release-restore`, which closes a pending record. A release by hand is never paused.
6. After a release, the live checkout (`~/Projects/software-factory.git/live`) would move to the new tag and be
   reinstalled; `live_sync.py` still refuses a linked worktree, so today the sync stops with that refusal. When
   `release.live_checkout` is set, the gate starts `factory software release-sync` detached (log `sync.log` in the
   gate's log folder). It refuses a path that is not a checkout of its own, a tag not on the release branch and an
   origin that is not the profile's. It waits up to 30 minutes for a running delivery script, then defers with a
   `sync pending` notice. Otherwise it runs `git checkout --detach vX.Y.Z` with no `--force` (git refuses what it
   would overwrite; nothing is stashed or reset), then `pipeline/install.sh` and `factory software install
   --force`. A failure leaves `notice.txt` with the previous tag and does not roll back. With the key empty, the
   checkout's owner does it by hand (an agent never edits the live checkout):
   `git fetch origin --tags && git checkout --detach vX.Y.Z`, then those two install commands. Until then the live
   pipeline runs the old tag and can refuse a profile key the new tag added.
   By the owner's word only, `factory software release-sync --integration` moves the checkout to the integration
   branch tip for a test: both installs run, the publisher is skipped. The plain command returns it to the
   latest tag. An agent runs it only when the owner asks.

A Release workflow that stopped after the merge to the release branch (cancelled or failed) leaves that branch with
commits after the last tag and no release commit, and while `next` has not moved, every later release says "nothing to
release". Then run, from the release worktree, `python3 -B pipeline/release_cli.py --resume`. It works only from a
`main` that carries it: until the first release that includes this change, run the tool from an export of origin/next
with `--worktree`, as the release gate does. It lifts the branch's protection as a release
does, reruns the failed jobs of that Release run (twice at most), waits for it, puts the protection back and reads it
back on every exit, and prints the live checkout command `python3 -B pipeline/live_sync.py --tag vX.Y.Z`. It reruns
only after a failed or cancelled conclusion, not after a timeout or an interrupt. It cannot be combined with
`--dry-run`, `--boundary` or `--restore` (exit 2, nothing run). A refused `--resume` changes nothing and leaves no
record, so it never pauses automatic releases: it refuses when the branch already holds the release commit, holds
no commit after the tag, has no failed or cancelled Release run for its tip, has an unreadable run state or has no
attempts folder. A hand-run `make release` syncs the live checkout when `release.live_checkout` is set, and only a
release really cut does.

Install only from the live checkout (`release.live_checkout`), for the factory and the publisher, never from another
worktree (the gate's own clean clone of the tag, made while no live checkout is named, is not a worktree). The live
checkout carries no local edits: land them by pull request. Its commands run as written, for
example `pipeline/publisher_install.py --release vX.Y.Z --commit SHA --go` from that checkout.

Owner only: setting `release.auto` (to any mode, `plan` included) and `release.live_checkout`, the content of
`RELEASE-SETS.json`, generating or rotating a signing key, and a hand edit of the live checkout. An agent never sets
them. The owner turns a key
on through a reviewed pull request to `factory.toml` whose body quotes the owner's words; the commit on the
integration branch is the record.

## Outputs
- The merge, the tag, `VERSION` and `CHANGELOG.md` (the bot's). The gate's log folder (`due.jsonl`, `dry-run.log`,
  `release.log`, `release-notes.md` (one line per packet by its plain title, plus any missing or loose commits, from
  `release_notes.py`; never the changelog), and when needed `policy.log`, `sync.log`, `notice.txt`); the tool's
  sealed record under `<attempts>/`, `<day>-release-<outcome>-<...>`; the sync's folder
  `<attempts>/<day>-release-sync-<tag>/` (`sync.out`, `notice.txt`).

## Check
`RELEASED: <tag>` (the gate), `release record: <path>` with exit 0 (the tool). Exit 2, refused: a pending record
(`make release-restore RECORD=<dir>` puts the protection back and closes it), a worktree or candidate not ready,
a cut that would leave a release set half-merged (no record).
The gate's own exit 2: the fetch failed, the integration branch holds no `pipeline/release_cli.py`, the tip's
checks still run after 45 minutes, the release worktree is dirty or cannot fast-forward. Nothing to release (no
releasable commit, or the candidate is already on the release branch) is no refusal: `make release` prints
`release: nothing to release: <why>`, the gate `release gate: nothing to release`; exit 0, no record.
Exit 7: released, but the publisher install failed (read `publisher-install.log`, run the installer by hand).
Exit 4: no profile. Exit 6: the protection did not read back equal: `make release-restore RECORD=<dir>`.
`factory software release-due [--json] [--offline]`: exit 10 due, 0 not due, 2 cannot tell, 4 no profile; the first
line is `release due: yes|no (<bump>, <n> commits): <reasons>`. Online and without `--json`, it then prints
`policy: <mode>: go|no (<why>)` and, under `plan`, a `waiting:` line per plan that waits, a `rides along:` line per
finished plan whose commits earn nothing, and each `kind disagrees` or `kind unchecked` line, whatever the policy
answered (`pipeline/release_explain.py`; read it before a release by hand). `factory software release-sync
[--tag vX.Y.Z] [--integration] [--wait SECONDS] [--report]`: exit 0 done, off (`live sync: off`), pending or already
there; exit 2 refused or failed; exit 4 no profile. The policy's exit 10 go, 0 no, 2 cannot tell, 4 no profile.
