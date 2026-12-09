# 00_project_contract - what the factory needs from a project

One job: a project knows everything it must supply, and an agent knows which supplied value changes what. The
contract is one file, the profile, and a runtime home beside the repository. Read this page before the step pages.

## Inputs
- The project's `factory.toml`, schema `factory-profile-v1`, on its integration branch. `profile.py` reads it from the
  fetched tip named by `<home>/source.toml` (`ref`, and `path` when not `factory.toml`), never from a worktree or a
  change under review. A key that is unknown, missing or of the wrong type is refused (exit 4) naming the key; nothing
  is defaulted except an optional key. `profile.py template` prints the blank file; `pipeline/testdata/` holds it and
  a filled example.
- The runtime home: `.factory` beside the repository (the checkout root, or the bare repository), mode 0700, holding
  `source.toml`, the keys (`paths.keys` moves them out), `config.json`, `trusted-src/` and `state/`. It is untracked
  and ignored by its own `.gitignore` holding `*`. `pipeline/install.sh --project DIR --profile-ref REF` makes it.
  Its path holds neither whitespace nor `:`; another repository's home is refused. An agent never reads it.
- Harness: the delivery agents are Pi sessions run by `pi-review.sh` and `open-pr.sh`; their names come from
  `review.*` and the agent files under `~/.pi/agent`, which the factory does not copy. `signers/session_observation.py`
  reads the harness session stores (Pi, Claude Code, OpenCode) and refuses an id found in two files. `git`, `gh`,
  `bash`, `python3` 3.14 and `timeout` are on `PATH`.

### Profile keys

A key is `section.key`; the first three rows are top-level. A row names the keys that share a reader. "None" means
the key is parsed and checked by `profile.py` and no script reads it yet: the script holds a literal (Known gaps).

| Key | Status | Must hold | Read by |
|---|---|---|---|
| `schema` | required | the tag `factory-profile-v1` | `profile.py` only |
| `name` | required | the project's short name | `open-pr.sh` (`{name}` of the review intro) |
| `gates` | required | a list of tables, empty when none | none |
| `gates[].name`, `gates[].argv`, `gates[].phase`, `gates[].blocking` | required | name; argv list; phase `pre-commit`, `pre-push` or `precheck`; blocking flag | none |
| `gates[].timeout`, `gates[].when_paths`, `gates[].env`, `gates[].output`, `gates[].filter` | optional | seconds; paths that trigger the gate; variables; `full`, `quiet`, `tail:N` or `head:N`; a regex | none |
| `gates[].strip_colour`, `gates[].log`, `gates[].on_timeout`, `gates[].on_error` | optional | colour flag; a log file name under `paths.work`; messages | none |
| `repository.slug` | required | `owner/name` on the forge | `attest.sh`, `open-pr.sh`, `ship.sh`, `wait-merge.sh`, `release_gate.sh`, `release_cut.py`, `runner/common.py` |
| `repository.integration_branch`, `repository.remote` | required | a safe branch name; a remote name | `release_gate.sh`, `release_gate.py`, `release_cut.py`, `runner/common.py` |
| `repository.release_branch` | required | a safe branch name | `release_gate.sh`, `release_gate.py`, `release_cut.py`, `pi-review.sh`, `runner/common.py` |
| `repository.release_worktree` | required | an absolute path (`~` expanded) | `release_gate.sh`, `pi-review.sh` |
| `evidence.root`, `evidence.tree`, `evidence.attempts` | required | absolute folder; its folder under root; per-delivery folder under tree | `attest.sh`, `ship.sh`, `release_gate.sh`, `release_gate.py`, `release_cut.py`, `delivery_status.py`, `runner/common.py` |
| `evidence.ref_prefix` | required | text; a reference is prefix + `/` + a path under tree | `attest.sh`, `ship.sh`, `runner/common.py` |
| `evidence.ref_pattern` | required | a Python regex of accepted references | `runner/common.py` |
| `evidence.plans`, `evidence.release_sets` | required | folder under tree; file under plans | `release_gate.sh`, `release_gate.py` |
| `evidence.plan_validator`, `evidence.plan_index`, `evidence.packets_heading` | required | files under plans; the plan heading that lists packets | `signers/plan_approval.py` |
| `evidence.pack`, `evidence.pack_manifest`, `evidence.active`, `evidence.required_reads`, `evidence.repair_hint`, `evidence.read_source` | required | the sealed pack folder, its seal, the file naming the seal's digest, paths read before every record (leading slash), the repair text, the read label | `record_reads.py` |
| `evidence.pack_exempt` | optional | file name suffixes the seal does not list | `record_reads.py` |
| `records.project_metadata_type` | required | a record type name | `build_record.py` |
| `records.agent_review_type`, `records.review_execution_type` | required | record type names | `signers/attest.py` |
| `records.plan_approval_type`, `records.activation_type` | required | record type names | `signers/plan_approval.py` |
| `records.delivery_type`, `records.delivery_file` | required | a type name; a file name | `record_delivery.py`, `release_gate.py` |
| `records.admission_file` | required | a file name under a delivery's folder | `ship.sh`, `build_record.py` |
| `records.packet_file` | required | a file name | `build_record.py`, `record_delivery.py` |
| `records.plan_approval_file` | required | a file name | `build_record.py`, `signers/plan_approval.py` |
| `records.agent_review_file`, `records.review_execution_file`, `records.review_trailer` | required | names with `{head}`; the PR body's trailer | `attest.sh` |
| `checks.required` | required | the check names that gate a merge | `release_cut.py` only (when the forge cannot protect the branch) |
| `checks.admission_context` | required | the status the publisher writes | `wait-merge.sh`, `release_cut.py`, `runner/common.py` |
| `checks.admission_result` | required | the check that mirrors it | `wait-merge.sh` |
| `checks.repair_env`, `checks.repair_note` | required | a variable name; a file name | `ship.sh` (it passes the variable's name on to the next-red check) |
| `checks.workflow`, `checks.red_job_prefix`, `checks.real_failure`, `checks.infrastructure` | required | a workflow path; a job prefix; two regexes | none |
| `services.publisher` | required | the publisher's user unit; empty means none | `wait-merge.sh` |
| `paths.links` | required | absolute folder: the linked scripts | `attest.sh`, `open-pr.sh`, `pi-review.sh`, `rebase-confirm.sh`, `release_gate.sh`, `ship.sh`, `wait-merge.sh` |
| `paths.work` | required | absolute folder: per-delivery state | `attest.sh`, `open-pr.sh`, `pi-review.sh`, `rebase-confirm.sh`, `ship.sh`, `new-delivery.sh`, `review-status.sh`, `delivery_status.py` |
| `paths.scratch` | required | absolute folder: temporary files | `precheck.sh`, `ship.sh`, `release_gate.sh` |
| `paths.tools` | required | absolute folder: `bin/` of the linter | `precheck.sh`, `ship.sh` |
| `paths.keys` | optional | empty (`<home>/keys`) or an absolute folder outside every worktree, mode 0700 | `runner/common.py` (the signers take it from there) |
| `commands.records_env` | required | the variable naming the records file during a push | `ship.sh` |
| `commands.commit`, `commands.merge`, `commands.push`, `commands.release`, `commands.release_dry_run`, `commands.free_disk` | required, may be empty | `argv` with `$FACTORY_*` and the output fields; empty means the built-in | none |
| `commands.push_env` | required | variables the project's hooks expect during a push | none |
| `review.intro`, `review.rules`, `review.bar`, `review.hunt`, `review.report`, `review.bot_intro` | required | texts printed to the reviewer | `open-pr.sh` |
| `review.rebase` | required | the rebase confirmation text | `rebase-confirm.sh` |
| `review.agent_model` | required | the model when an agent file names none | `pi-review.sh` |
| `review.plan_reviewers` | required | agent names allowed to review a plan | `signers/plan_approval.py` |
| `review.default_agent`, `review.rebase_agent`, `review.review_model`, `review.thinking` | required | agent names; a model; a level | none |
| `review.review_timeout`, `review.rebase_timeout`, `review.bot_reviewer` | required | seconds; seconds; a login, empty for none | none |
| `source.modules` | required | project modules the embedded fallback imports; used only while no command below is named | `signers/plan_approval.py` |
| `source.packet_ids`, `source.load_packet`, `source.check_approval` | optional | argv lists, all three or none, empty by default: a `.py` file of the source checkout (relative, no `.` or `..`) then fixed arguments; run `-I -B`, 60 s, shapes in [00 plan approval](00-plan-approval.md) | `signers/plan_approval.py` |
| `source.worktree` | required | an absolute checkout path, exported as `FACTORY_SOURCE_WORKTREE` | `signers/attest.py`, `signers/plan_approval.py` (the variable names the checkout the signer imports, else `trusted-src/`) |
| `docs.columns`, `docs.citation`, `docs.pr_number`, `docs.base_name` | required | width; two regexes; the base's name | `docs_precheck.py` |
| `app.name`, `app.url`, `app.record_type`, `app.install_text` | required | the GitHub App's name, URL, record type and text | `app_manifest_flow.py` |

## Process
1. Copy the blank profile to the project's root as `factory.toml`, fill every required key, merge it through the
   project's own review, then run `pipeline/install.sh --project DIR --profile-ref refs/remotes/origin/<branch>`.
2. Check it: `profile.py check --file factory.toml` validates the file alone; `profile.py check --worktree W` also reads
   the home and the fetched commit. Both print the commit and sha256 and exit 0.
3. Supply the commands and gates below. Each runs from the worktree; what a non-zero exit does differs by command and
   is in the Exit rule column (under `ship.sh`'s `set -euo pipefail` most abort the delivery).
4. A project with no plans or packets sets `evidence.required_reads`, `evidence.pack_exempt` and `source.modules` to
   `[]` and still delivers; every other key stays set, because the schema has no way to drop one. Its plan approval
   is off: the signer refuses "this project's profile names no work-model commands" and writes nothing. A project
   with plans names the three commands under `source` (stage [00 plan approval](00-plan-approval.md)).

## Outputs
- A loaded profile: `FACTORY_<SECTION>_<KEY>` variables for scripts (`profile.sh`), a frozen `Profile` for Python.
- The commands and gates a project supplies, today, are the ones the scripts run as literals:

| Supplied by the project | Run by | Exit rule |
|---|---|---|
| `make ai-commit FILE= RECORD=` | `ship.sh` | exit unread (`\|\| true`); HEAD still at base exits 1 |
| `scripts/check_test_contract.py` (`\| tail -1`), `make check-code-contract BASE_SHA=` (`\| tail -9`) | `ship.sh` | a non-zero exit aborts `ship.sh` (pipefail) |
| `npm ci`, when `node_modules` is absent | `ship.sh` | a failure aborts `ship.sh` |
| `make check-documentation BASE_SHA=` | `ship.sh` | a non-zero exit, or the filter matching nothing, aborts at the pipeline |
| `golangci-lint` in `paths.tools/bin` | `ship.sh` | a non-zero exit aborts `ship.sh`; so does the filter matching nothing |
| `scripts/security_gate.py` | `ship.sh` | a non-zero exit, a timeout (124) too, aborts `ship.sh`; its "advisory" branch never runs |
| `govulncheck` | `ship.sh` | exit unread (`\|\| echo`), only on a `go.mod` or `go.sum` change |
| the same contracts, `make check-test-contract`, `scripts/base_checkers.py`, `golangci-lint` | `precheck.sh` | non-zero fails the run |
| `scripts/security_gate.py` | `precheck.sh` | reported only |
| a pre-push hook reading the records file named by `commands.records_env` | `git push` in `ship.sh` | a rejected push exits 1 |
| `scripts/merge_pr.sh --pr N --base next` | `wait-merge.sh` | its last line is shown; its exit is not read |
| `.github/workflows/ci-next.yml` with jobs named `Test (...)` | `next_red.sh` | a failed job stops new deliveries |

`ship.sh` runs under `set -euo pipefail` (line 6), so in a pipeline any stage's non-zero exit ends it, and the message
a later line would print is not reached. Only the `|| true` and `|| echo` lines above are unread.

## Check
`profile.py check --file factory.toml` exits 0, and `python3 -B -m unittest discover -s pipeline -p 'test_*.py'`
passes: `pipeline/test_project_contract.py` fails when a schema key is missing from the table above, a table key is not
in the schema, a status word differs, a script a Read by cell names never names the key's variable or accessor (best
effort, by text), or a cited file:line does not exist or no longer holds the literal quoted after it. A cold agent can
list the keys to set and the commands to supply from this page and `AGENTS.md` alone.

## Known gaps
- F1, script literals the profile has keys for and no script reads. Each cite is followed by the literal it holds:
  - the branch and remote `next` and `origin`: `ship.sh:18` (`origin next`), `rebase-confirm.sh:13` (`origin next`),
    `rebase-confirm.sh:15` (`origin/next`), `wait-merge.sh:74` (`--base next`), `open-pr.sh:23` (`origin/next`);
  - the commit, gate and push commands: `ship.sh:54-64` (`golangci-lint`), `ship.sh:68` (`timeout 480`),
    `ship.sh:82` (`git push -f -u origin`), `precheck.sh:21-28` (`timeout 480`);
  - the free-disk command: `ship.sh:9` (`go clean -cache`); the merge command: `wait-merge.sh:74` (`--pr "$pr"`);
  - the required checks and failure patterns: `wait-merge.sh:35` (`Lint & Format`), `wait-merge.sh:49-50`
    (`DATA RACE`), `next_red.sh:15` (`ci-next.yml`), `next_red.sh:24` (`Test (`);
  - the review agent, model, thinking level and timeouts: `open-pr.sh:11` (`QA-Engineer`), `open-pr.sh:28`
    (`router/review`), `pi-review.sh:100` (`--thinking high`), `rebase-confirm.sh:26` (`QA-Engineer`).

  Editing those profile keys changes nothing today, and a second project cannot run until the scripts read them.
- F2, the plan approval still has an embedded fallback that imports the project's own modules:
  `signers/plan_approval.py:106` (`scripts.admission_metadata`), `signers/plan_approval.py:107`
  (`scripts.reconcile_config`), `signers/plan_approval.py:108` (`scripts.reconcile_records`) and
  `signers/plan_approval.py:109` (`scripts.review_signature`) import the project's modules, so a project that has
  not named the three commands must carry those module names. `source.modules` names the ones the checkout must hold
  on that path; the imports are literals. The stage page is [00 plan approval](00-plan-approval.md); the fallback goes
  once the project names its commands.

Do NOT load: the scripts to learn a key (this table says who reads it), `.factory`, another project's profile.
