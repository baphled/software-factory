# 00_project_contract - what the factory needs from a project

One job: a project knows everything it must supply, and an agent knows which supplied value changes what. The
contract is one file, the profile, and a runtime home beside the repository. Read this page before the step pages.

## Inputs
- The project's `factory.toml`, schema `factory-profile-v1`, on its integration branch. `profile.py` reads it from the
  fetched tip named by `<home>/source.toml` (`ref`, and `path` when not `factory.toml`), never from a worktree or a
  change under review. A key that is unknown, missing or of the wrong type is refused (exit 4) naming the key; nothing
  is defaulted except an optional key. `profile.py template` prints the blank file;
  `pipeline/testdata/blank-profile.toml` holds it.
- The runtime home: `.factory` beside the repository (the checkout root, or the bare repository), mode 0700, holding
  `source.toml`, the keys (`paths.keys` moves them out), `config.json`, `trusted-src/` and `state/`. It is untracked
  and ignored by its own `.gitignore` holding `*`. `pipeline/install.sh --project DIR --profile-ref REF` makes it.
  Its path holds neither whitespace nor `:`; another repository's home is refused. An agent never reads it.
- Harness: the delivery agents are Pi sessions run by `pi-review.sh` and `open-pr.sh`; their names come from
  `review.*` and the agent files under `~/.pi/agent`, which the factory does not copy. The session observer reads
  the harness session stores (Pi, Claude Code, OpenCode); stage 05 says how. `git`, `gh`,
  `bash`, `python3` 3.14 and `timeout` are on `PATH`.

### Profile keys

A key is `section.key`; the first three rows are top-level. A row names the keys that share a reader. "None" means
the key is parsed and checked by `profile.py` and no script reads it yet. `gates.py` reads `gates` and `commands`
from `FACTORY_RUN_JSON`, which `profile.py env` exports with `FACTORY_PYTHON`.

| Key | Status | Must hold | Read by |
|---|---|---|---|
| `schema` | required | the tag `factory-profile-v1` | `profile.py` only |
| `name` | required | the project's short name | `open-pr.sh` (`{name}` of the review intro) |
| `gates` | required | a list of tables, empty when none | `gates.py` |
| `gates[].name`, `gates[].argv`, `gates[].phase`, `gates[].blocking` | required | name; argv list; phase `pre-commit`, `commit-msg`, `pre-push`, `precheck` or `ci`; blocking flag | `gates.py` |
| `gates[].job`, `gates[].each` | optional | a CI job name (phase `ci` only); `commit`: run once per commit of the range (pre-push, precheck, ci) | `gates.py` |
| `gates[].timeout`, `gates[].when_paths`, `gates[].env`, `gates[].output`, `gates[].filter` | optional | seconds; paths that trigger the gate; variables; `full`, `quiet`, `tail:N` or `head:N`; a regex | `gates.py` |
| `gates[].strip_colour`, `gates[].on_timeout`, `gates[].on_error`, `gates[].error_output` | optional | colour flag; messages; what a failure prints (`on_error`'s `{exit}`) | `gates.py` |
| `gates[].trusted`, `gates[].trusted_from` | optional | set both or neither: plain relative paths (the checker, its config, `go.mod`: files and trees); `base` or `tip`, the commit they are copied from | `gates.py` |
| `gates[].log` | optional | a log file name under `paths.work`; named `$FACTORY_SLUG-NAME`, it is the delivery's file in `delivery_status.py` | `gates.py`, `delivery_status.py` |
| `repository.slug` | required | `owner/name` on the forge | `attest.sh`, `open-pr.sh`, `ship.sh`, `wait-merge.sh`, `release_gate.sh`, `release_cut.py`, `runner/common.py` |
| `repository.integration_branch`, `repository.remote` | required | a safe branch name; a remote name | `ship.sh`, `open-pr.sh`, `rebase-confirm.sh`, `gates.py`, `release_gate.sh`, `release_gate.py`, `release_cut.py`, `runner/common.py` |
| `repository.release_branch` | required | a safe branch name | `release_gate.sh`, `release_gate.py`, `release_cut.py`, `pi-review.sh`, `runner/common.py` |
| `repository.release_worktree` | required | an absolute path (`~` expanded) | `release_gate.sh`, `pi-review.sh` |
| `evidence.root`, `evidence.tree`, `evidence.attempts` | required | absolute folder; its folder under root; per-delivery folder under tree | `attest.sh`, `open-pr.sh`, `ship.sh`, `release_gate.sh`, `release_gate.py`, `release_cut.py`, `delivery_status.py`, `runner/common.py` |
| `evidence.ref_prefix` | required | text; a reference is prefix + `/` + a path under tree | `attest.sh`, `ship.sh`, `runner/common.py` |
| `evidence.ref_pattern` | required | a Python regex of accepted references | `runner/common.py` |
| `evidence.plans`, `evidence.release_sets` | required | folder under tree; file under plans | `release_gate.sh`, `release_gate.py` |
| `evidence.vault` | optional | the folder a person opens as a vault (an absolute path, `~` expanded), which must hold the plans folder; empty, the default, means `evidence.root`. The installer writes the plan index's Dataview block with the plans folder's path inside it, so the block lists the plans when the page is opened; a vault that cannot be resolved, one that does not hold the plans folder, and a path inside it that no query can name, each refuse the install before its first write | `plans_install.py` |
| `evidence.research`, `evidence.notes`, `evidence.reports` | optional | folders under tree for research notes, curated notes and reports a person reads; empty (the default) means the folder is not made. A set `evidence.research` is read at `--base` by the research gate and gets `research-template.md` | `evidence_tree.py`, `pipeline/checks/research.py` |
| `evidence.plan_validator`, `evidence.plan_index`, `evidence.packets_heading` | required | files under plans; the plan heading that lists packets | `signers/plan_approval.py` |
| `evidence.pack`, `evidence.pack_manifest`, `evidence.active`, `evidence.required_reads`, `evidence.repair_hint`, `evidence.read_source` | required | the sealed pack folder, its seal, the file naming the seal's digest, paths read before every record (leading slash), the repair text, the read label | `record_reads.py` |
| `evidence.pack_exempt` | optional | file name suffixes the seal does not list | `record_reads.py` |
| `evidence.read_roots` | optional; required under merge admission | folders under root (leading slash, `/<tree>/...`) the admission publisher may read; empty by default, and with none the publisher's worker fails every scan (`no Dropbox read roots configured`) and no status is published | `runner/admission/scan.py`, `admission_onboard.py --check` |
| `records.project_metadata_type` | required | a record type name | `build_record.py` |
| `records.agent_review_type`, `records.review_execution_type` | required | record type names | `signers/attest.py` |
| `records.plan_approval_type`, `records.activation_type` | required | record type names | `signers/plan_approval.py` |
| `records.delivery_type`, `records.delivery_file` | required | a type name; a file name | `record_delivery.py`, `release_gate.py` |
| `records.admission_file` | required | a file name under a delivery's folder | `ship.sh`, `build_record.py` |
| `records.packet_file` | required | a file name | `build_record.py`, `open-pr.sh`, `record_delivery.py` |
| `records.plan_approval_file` | required | a file name | `build_record.py`, `signers/plan_approval.py` |
| `records.agent_review_file`, `records.review_execution_file`, `records.review_trailer` | required | names with `{head}`; the PR body's trailer | `attest.sh` |
| `records.signature_domain` | optional | the domain text a review signature covers: letters, digits, dot, underscore, hyphen; empty when none is signed | none yet (`profile.py` validates) |
| `records.packet_type` | optional | the work packet's record type name; empty when the project has none | none yet (`profile.py` validates) |
| `records.metadata_trailer` | optional | the commit trailer that names the project metadata (letters, digits, hyphens); empty when none | none yet (`profile.py` validates) |
| `checks.required` | required | the check names that gate a merge | `wait-merge.sh`, `release_cut.py` |
| `checks.admission_context` | required | the status the publisher writes | `wait-merge.sh`, `release_cut.py`, `runner/common.py` |
| `checks.admission_result` | required | the check that mirrors it; `ci.yml` defines it by a job named exactly so that uses the composite `.github/actions/merge-admission-result` (a project copies `templates/merge-admission-result-caller.yml`, pinned to a tag's commit SHA), which runs `python3 -m runner.admission.monitor --watch HEAD --profile <the caller's factory.toml>` (passes with a notice while no `admission_bot_logins` are set) | `wait-merge.sh`, `admission_onboard.py` (`--check` looks for the job, `--require` requires it) |
| `checks.repair_env`, `checks.repair_note` | required | a variable name; a file name | `ship.sh` (it passes the variable's name on to the next-red check) |
| `checks.workflow`, `checks.red_job_prefix` | required | a workflow path; a job prefix | `next_red.sh` |
| `checks.commit_policy` | optional | a commitlint-style JSON file in the repository, empty for none; bound as `$FACTORY_CHECKS_COMMIT_POLICY` | `gates.py` (the gate runs `pipeline/checks/subject.py`), `open-pr.sh` (the title's rules, `pipeline/pr_title.py`) |
| `checks.branch_pattern` | optional | a Python regex the whole branch name must match, empty for none; `$FACTORY_CHECKS_BRANCH_PATTERN` | `gates.py` (the gate runs `pipeline/checks/branch.py`) |
| `checks.budgets`, `checks.budget_prefix` | optional | a `KEY=VALUE` budgets file; the keys' common prefix (`PREFIX_LINES`, `PREFIX_FILES`, each with a `_<TYPE>` override) | `gates.py` (the gate runs `pipeline/checks/budget.py` and `pipeline/checks/size.py`) |
| `checks.change_kinds` | optional | `type=branchprefix` words | `gates.py` (the gate runs `pipeline/checks/budget.py` and `pipeline/checks/size.py`); `open-pr.sh` (the type of the title it builds, `pipeline/pr_title.py`) |
| `checks.label_kinds` | optional | the kind words (lower-case, space separated) a plan, packet, job or branch name starts with; the default is `feature feat fix docs refactor chore test research`, so the rule is on unless `checks.plain_names = "off"`; an empty value is refused (delete the line to take the default); `$FACTORY_CHECKS_LABEL_KINDS` | `gates.py` (the gate runs `pipeline/checks/plan_labels.py`), `new_packet.py` |
| `checks.plain_names` | optional | `on` (the default) or `off`, the switch of every plain-name check; a missing key is `on`, any other value is refused; `$FACTORY_CHECKS_PLAIN_NAMES`; see `specs/plain-names/settings.md` | `gates.py` |
| `checks.bare_code_limit` | optional | the most bare work codes a plan may hold, an integer from 0 to 1000, default 0 (a string or a number outside the range is refused); `$FACTORY_CHECKS_BARE_CODE_LIMIT` | `gates.py` |
| `checks.not_codes` | optional | the tokens never read as a code (letters, digits, dot, underscore, hyphen; space separated), default empty; an entry shaped as a plan id, a requirement id or a ledger row is refused; `$FACTORY_CHECKS_NOT_CODES` | `gates.py` |
| `checks.real_failure`, `checks.infrastructure` | required | two regexes (`grep -aP`) | `wait-merge.sh` |
| `checks.admission_bot_logins` | optional | GitHub logins (a `[bot]` suffix allowed) whose status counts as the publisher's; left out means none, set and empty is refused; never derived (the CI token cannot look an App up) | `admission_onboard.py` (`--check`, `--live`: the bot whose shadow status is awaited) |
| `checks.size_budget`, `checks.size_budget_kinds`, `checks.size_moved_tests` | optional | the most added lines a pull request may change (deleted lines are free), 0 for no budget; a table of branch prefix (a slug) to its own limit, 1 to 999999, used when `--branch` and `--title` are given and both hold that prefix (empty: the flat budget); path patterns (`fnmatch`, `*` crosses `/`) of moved test files, which the budget does not count | `pipeline/checks/size_budget.py` |
| `icm.entry` | optional | the page the documentation tree starts from (relative, plain names); set with `icm.stage_globs` and `icm.headings`, or none of the three | `pipeline/checks/icm.py` |
| `icm.stage_globs` | optional | path patterns (`fnmatch`, `*` crosses `/`) of the stage pages; set with the other two `icm` keys | `pipeline/checks/icm.py` |
| `icm.headings` | optional | the heading lines every stage page holds (`#` to `######`, a space, text); set with the other two `icm` keys | `pipeline/checks/icm.py` |
| `icm.indexes` | optional | path patterns of index pages that must be Dataview queries (no hand-kept table line, a `dataview` block with `FROM "folder"` and real front-matter fields); needs the three keys above | `pipeline/checks/icm.py` |
| `icm.skill_dir` | optional | a folder of the repository whose first name starts with a dot, such as `.agents/skills`; the project must track `<skill_dir>/icm-architect/SKILL.md` (the icm-architect skill, included by the project itself) as a regular file whose front matter `name` is `icm-architect`; may be set without the three keys above; `precheck.sh` reports, after the gates and without changing its exit status, a project that leaves it empty | `pipeline/checks/icm.py` |
| `icm.entry_max_lines` | optional | a cap on the lines of the entry file (0 means none); blank lines count; set with the full table | `pipeline/checks/icm.py` |
| `icm.pointers` | optional | files other agents read instead of the entry file: each a tracked regular file of exactly one line that names the entry (`@AGENTS.md`, `@./AGENTS.md`, `Read AGENTS.md first.`); set with the full table | `pipeline/checks/icm.py` |
| `icm.title_globs` | optional | path patterns of pages whose first line, after front matter, must be a `# ` heading with text; a pattern matching no tracked page makes the check unusable; set with the full table | `pipeline/checks/icm.py` |
| `icm.stage_lines` | optional | line prefixes (non-blank, one line, no edge space) every stage page holds outside code fences, such as `One job:` and `Do NOT load`; set with the full table | `pipeline/checks/icm.py` |
| `icm.step_max_bytes` | optional | a cap, in bytes, on a stage page's step: the entry, the page and the tracked files its `## Inputs` bullets name, counted once; about 4 bytes per token, so 32000 for upstream's 8,000; 0 means none; set with the full table | `pipeline/checks/icm.py` |
| `icm.numbered` | optional | path patterns of files or folders whose name, at the first wildcard component, must start with two or more digits and `-` or `_` (`01_research`, `00-tracker.md`); a pattern matching no tracked file makes the check unusable; set with the full table | `pipeline/checks/icm.py` |
| `icm.check_globs` | optional | path patterns of verdict files whose first line must be `pass` or `fail: ` and a reason (the format only); no match is fine; this repository sets none, as it breaks invariant 6 on purpose; set with the full table | `pipeline/checks/icm.py` |
| `pipeline/checks/prepush_reconcile.py` | runs a project's pre-push gate for HEAD, then a follow-up command; the project passes every command as a JSON argv in its gate (`--packet-cmd`, `--gate-cmd`, `--then-cmd`, `--needs`, `--venv-bin`); the token reaches the gate's environment alone; the gate's exit code is the check's | the gate's own arguments |
|  `admission.policy` | optional | a policy file in the repository (relative, plain names, no `.git`, no glob); empty means none. Setting it makes the loader refuse an empty `checks.required` and a derived shadow context (`checks.admission_context` plus `-shadow`) that equals the live context, `checks.admission_result` or a required check This repository sets it (`admission-policy.json`) with `records.signature_domain`, `records.packet_type` and `records.metadata_trailer`; the gate refuses a profile without them, and `pipeline/test_admission_self.py` builds `Rules.from_values` from both files. | none yet (`profile.py` validates) |
| `admission.gate_cache` | optional | an absolute folder (`~` expanded) for the reconcile gate's cache; empty means a per-project folder under the user's cache. Never under the publisher's service home: hooks run the gate and agents are denied that home | none yet (`profile.py` validates) |
| `release.auto` | optional | `off`, `on-merge`, `daily`, `plan` or `batch(N)` with N from 1 to 99; default `off`. Anything else refuses the profile. When no release set is due, the post-merge gate asks `release_policy.py`, and releases without a person only when the policy is on and every precondition holds; `plan` also needs a finished plan whose commit types earn a level | `release_gate.sh`, `release_policy.py` |
| `release.max_age_days` | optional | an integer from 1 to 365; default 14; used only by `plan`: an unreleased commit that earns a level and is older than this many whole days releases without a finished plan | `release_policy.py` |
| `release.live_checkout` | optional | an absolute folder (`~` expanded) outside the evidence root and the release worktree; empty means none. Validated here; no script reads it yet | none yet (`profile.py` validates) |
| `queue.speculative_depth` | optional | an integer from 0 to 999999; default 0. A depth above 0 is refused until the qualification record passes | `merge_queue.py` |
| `queue.head_timeout_minutes` | optional | an integer from 1 to 999999; default 60. A head past it is ejected (`specs/merge-queue/`, rule 10) | `merge_queue.py` |
| `dispatch.stall_minutes` | optional | an integer from 1 to 999999; default 30. Whole minutes since the newest file of a delivery or job after which `python3 -I pipeline/dispatcher.py list` names it stalled, when no live process names its key | `dispatcher.py` |
| `dispatch.retries` | optional | an integer from 1 to 999999; default 3. The stopped tries a stalled turn is given before the item is stopped; `list` prints it in its settings line | `dispatcher.py` |
| `dispatch.wait_minutes` | optional | an integer from 1 to 999999; default 5. Minutes before a second try, doubled each try and six times it at most; `list` prints it in its settings line | `dispatcher.py` |
| `dispatch.start` | optional | a list of strings, an argv run with no shell; default empty, which starts nothing. The project's command that starts one ready item: in one pass `$FACTORY_KIND` (`packet` or `job`), `$FACTORY_ITEM`, `$FACTORY_SLUG`, `$FACTORY_STATE`, `$FACTORY_PLAN_FILE` and `$FACTORY_WORKTREE` are bound and any other `$FACTORY_` word is refused, except in the script of a `sh -c` form, which is left as written: hand values to it as the arguments after it; a command should carry `$FACTORY_SLUG` so a live check sees what it started; `python3 -I pipeline/dispatcher.py start` runs it for the first ready item | `dispatcher.py` |
| `method.name` | optional | a name of letters, digits, dot, underscore or hyphen; no line (the default) means the plan lint's method check is off, and an empty name is refused. Any name turns the check on: a name other than `shaped-kanban` takes the same defaults unless the keys below say otherwise, because no code names a method | `pipeline/checks/plan_method.py` |
| `method.packets_max` | optional | an integer from 0 to 999999; default 2; 0 means no cap. For a plan the method holds (one that declares a pitch, or was created on or after `applies_from`), the plan lint refuses a plan that holds more packets than this | `pipeline/checks/plan_method.py` |
| `method.lines_max` | optional | an integer from 0 to 999999; default 400; 0 means no cap. For a plan the method holds (one that declares a pitch, or was created on or after `applies_from`), the plan lint refuses a packet whose Budget line states more added and deleted lines than this | `pipeline/checks/plan_method.py` |
| `method.pitch_fields` | optional | a list of field names, each with a capital first and then letters, single spaces and hyphens; default empty, and `[]` is the same: the plan lint checks no pitch. With fields named, for a plan the method holds (one that declares a pitch, or was created on or after `applies_from`), the plan lint refuses a plan whose pitch lacks one, in this order | `pipeline/checks/plan_method.py` |
| `method.applies_from` | optional | empty (the default), or a date `YYYY-MM-DD`. Under a named method that names `pitch_fields`, a plan created on or after it is held to the pitch fields though it declares no pitch; the date alone asks for no pitch. One that declares a pitch is held to the named fields whatever the date | `pipeline/checks/plan_method.py` |
| `method.breaker_revisions` | optional | an integer from 0 to 999999; default 0; 0 means no breaker. Under a named method, the installer refuses, before any write, a new plan of the run (no row of the plans index names it) whose front-matter revision is past it, or whose name says another revision than its front matter; a plan at or under it, and a plan the index already has a row for, install as today | `plans_install.py` |
| `method.wip_limit` | optional | an integer from 0 to 999999; default 0, no hold. With `method.name` set and this above 0, the next-packet answer prints each packet of an unstarted plan as a held `blocked:` line while this many plans or more are in progress (installed, started, an open packet), unless an open packet of an in-progress plan depends on it | `pipeline/next_packet.py` |
| `evidence.queue_qualification` | optional | a file under tree; default `Knowledge/Plans/QUEUE-QUALIFICATION.json`. The queue accepts a second entry only when it passes for the running `merge_queue.py`; a record that cannot be read is refused by name | `merge_queue.py` |
| `evidence.deliveries` | optional | `work` (default) or `store`: where a delivery's glue files start. `store` puts them in `<root>/<tree>/<attempts>/SLUG/work`, made by `pipeline/delivery_dir.sh`; `work` keeps `paths.work`; the step scripts still read `paths.work`, so a `store` delivery is copied there to ship. A slug with a leading dot is refused in `store` mode. Any other value is refused by name | `pipeline/delivery_dir.sh`, `new-delivery.sh` |
| `evidence.log_max_bytes` | optional | a positive integer, default 65536: the most bytes of a log a later step keeps in the store. Read by no script yet | none yet |
| `evidence.jobs` | optional | a folder under `evidence.root`, default empty (none): the job folders. `pipeline/evidence_tree.py` writes `CONTEXT.md` there between two marker lines, one row per job folder, and `--check` names a page that is missing or stale; a page with no markers is left alone. The store check reads that folder's job files when no `--jobs` option names another | `pipeline/evidence_tree.py`, `pipeline/checks/evidence_docs.py` |
| `adr.dir` | optional | the folder of the project's ADRs (relative, plain names, no `.git`, no glob); empty or a missing `adr` table means none. Read at `--base` and at `--head` by the ADR gate, `ADR_GATE_REPOSITORY` in `profile.py` (a repository's own gate) or `ADR_GATE_INSTALLED` (a project's), which freezes an accepted ADR. The profile rule: a profile that sets `adr.dir` is refused unless one of its gates is that gate: blocking, of phase `pre-push` or `ci`, with no `when_paths` and no `each`, its `argv`, `trusted` and `trusted_from` those of one constant word for word (the installed gate has no trusted paths) | `pipeline/checks/adr.py` (`ADR_GATE_REPOSITORY`, `ADR_GATE_INSTALLED` in `pipeline/profile.py`) |
| `python.requirements` | optional | a hash-pinned pip requirements file in the repository (relative, plain names; `pip install --require-hashes`), read from the profile's commit; empty means none. Set it, or `python.imports`, and the venv is required: `install.sh --project` builds `<home>/venv` from it and `gates.py run` refuses to start without it | `profile.py` (`profile.py python`, the reader the installer and the conformance check call), `gates.py` (`FACTORY_RUN_JSON`) |
| `python.imports` | optional | module names (identifiers joined by dots) the venv must import: `install.sh` checks them after the install and `gates.py run` before the first gate; empty means none | `profile.py` (`profile.py python`, the reader the installer and the conformance check call), `gates.py` (`FACTORY_RUN_JSON`) |
| `services.publisher` | required | the publisher's user unit; empty means none; `--check` wants `software-factory-publisher.service` | `wait-merge.sh` |
| `paths.links` | required | absolute folder: the linked scripts | `attest.sh`, `open-pr.sh`, `pi-review.sh`, `rebase-confirm.sh`, `release_gate.sh`, `ship.sh`, `wait-merge.sh` |
| `paths.work` | required | absolute folder: per-delivery state | `attest.sh`, `open-pr.sh`, `pi-review.sh`, `rebase-confirm.sh`, `ship.sh`, `delivery_dir.sh`, `review-status.sh`, `delivery_status.py` |
| `paths.scratch` | required | absolute folder: temporary files | `precheck.sh`, `ship.sh`, `release_gate.sh` |
| `paths.tools` | required | absolute folder: `bin/` of the linter, bound as `$FACTORY_TOOLS` in gates | `gates.py` |
| `paths.keys` | optional | empty (`<home>/keys`) or an absolute folder outside every worktree, mode 0700 | `runner/common.py` (the signers take it from there) |
| `commands.records_env` | required | the variable naming the records file during a push | `ship.sh` |
| `commands.commit`, `commands.merge`, `commands.push`, `commands.release`, `commands.release_dry_run`, `commands.free_disk` | required, may be empty | `argv` with `$FACTORY_*` and the output fields; empty means the built-in | `gates.py` (called by the ship and wait-merge steps) |
| `commands.push_env` | required | variables the project's hooks expect during a push | `gates.py` |
| `review.intro`, `review.rules`, `review.bar`, `review.hunt`, `review.report`, `review.bot_intro` | required | texts printed to the reviewer | `open-pr.sh` |
| `review.rebase` | required | the rebase confirmation text | `rebase-confirm.sh` |
| `review.agent_model` | required | the model when an agent file names none | `pi-review.sh` |
| `review.thinking` | required | the thinking level a session runs with | `pi-review.sh` |
| `review.plan_reviewers` | required | agent names allowed to review a plan | `signers/plan_approval.py` |
| `review.signers` | optional | agent names allowed to run a signing command, default `factory-signer`; a name also in `review.plan_reviewers` refuses the profile | nothing yet (the signer turn, PLAN-SF-023) |
| `review.default_agent`, `review.review_model` | required | the review's agent (the command line's wins); its model (`REVIEW_MODEL` wins) | `open-pr.sh` |
| `review.review_timeout` | required | seconds a review session may run (`pi-review.sh`: when `REVIEW_TIMEOUT` is not set) | `open-pr.sh`, `pi-review.sh` |
| `review.rebase_agent`, `review.rebase_timeout` | required | the rebase confirmation's agent (`REVIEW_AGENT` wins); seconds | `rebase-confirm.sh` |
| `review.bot_reviewer` | required | a login matched without case, empty for none; `open-pr.sh` hands it to `bot_comments.sh` as `BOT_REVIEWER` | `open-pr.sh` |
| `source.modules` | required | project files the checkout must hold for the embedded fallback; used only while no command below is named | `signers/plan_approval.py` |
| `source.packet_ids`, `source.load_packet`, `source.check_approval` | optional | argv lists, all three or none, empty by default: a `.py` file of the source checkout (relative, no `.` or `..`) then fixed arguments; run `-I -B`, 60 s, shapes in [00 plan approval](00-plan-approval.md) | `signers/plan_approval.py` |
| `source.worktree` | required | an absolute checkout path, exported as `FACTORY_SOURCE_WORKTREE` | `signers/attest.py`, `signers/plan_approval.py` (the variable names the checkout the signer imports, else `trusted-src/`) |
| `docs.columns`, `docs.citation`, `docs.pr_number` | required | width; two regexes | `docs_precheck.py` |
| `docs.base_name` | required | the base's name | `docs_precheck.py`, `open-pr.sh` |
| `docs.evidence_check` | optional, default off | on: `pipeline/checks/evidence_docs.py` reads the store's pages | `pipeline/checks/evidence_docs.py` |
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
   with plans names the three commands under `source` (stage [00 plan approval](00-plan-approval.md)). This
   repository is one of them: its `[source]` names `runner/admission/reconcile/workmodel.py` with the verbs `ids`,
   `load` and `check`, and `--source-worktree` (or `FACTORY_SOURCE_WORKTREE`) makes the signer run those commands
   in that worktree. The signer itself still reads the profile from the fetched tip; the command reads that
   worktree's `factory.toml` and policy file, so the two must agree.

Toolbox: start from `templates/project/` and `templates/evidence/README.md`.

## Outputs
- A loaded profile: `FACTORY_<SECTION>_<KEY>` variables for scripts (`profile.sh`), a frozen `Profile` for Python.
- The commands and gates a project supplies are the profile's `commands` and `gates`, run by `gates.py`
  (`gates.py run --phase P`, `gates.py command NAME`); the built-ins apply when a command is empty. What the profile
  writes is not listed here; what it must honour is:

| Supplied by the project | Run by | Exit rule |
|---|---|---|
| `commands.commit` (built-in `git commit -q -F $FACTORY_MSG`) | `ship.sh` | exit unread (`\|\| true`); HEAD still at base exits 1; with `$FACTORY_META_REF` and `$FACTORY_TRAILER` bound, the message gets one last line naming the admission record in the profile's trailer (never a second) |
| `gates` of phase `pre-commit`, then `pre-push` | `ship.sh` | a blocking gate's failure stops `ship.sh`; a non-blocking one is shown |
| `commands.push` (built-in `git push -f -u $FACTORY_REMOTE $FACTORY_BRANCH`) | `ship.sh` | a rejected push exits 1 |
| `commands.free_disk` | `ship.sh` | exit unread, only when under 5 GB are free |
| `gates` of phase `precheck` | `precheck.sh` | all run; a blocking failure fails the run |
| `gates` of phases `pre-commit`, `commit-msg`, `pre-push` and `ci` | the project's git hooks and CI jobs, through `gates.py run --base` (below) | the first blocking failure exits 1 and stops the hook or job; a gate whose tool is missing fails (127) |
| a pre-push hook reading the records file named by `commands.records_env` | `git push` in `ship.sh` | a rejected push exits 1 |
| `commands.merge` (built-in `gh pr merge $FACTORY_PR --merge`) | `wait-merge.sh` | its last line is shown; its exit is not read |
| the workflow `checks.workflow` with jobs named by `checks.red_job_prefix` | `next_red.sh` | a failed job stops new deliveries (exit 1); a missing key exits 2 |

`ship.sh` runs under `set -euo pipefail` (line 9); only the `|| true` line above is unread.

### The generic checks

The checks every project's delivery needs are the factory's own commands, in `pipeline/checks/`: standard library and
`git` only, no home, no network, each one small and run on its own or as a gate. They hold no project's name or rule;
the rules are the project's data, in files and keys the profile names, bound into a gate's argv as `$FACTORY_PIPELINE`
(the factory's `pipeline/` folder) and `$FACTORY_CHECKS_<KEY>`. A key left empty is never a pass: the subject and
branch checks exit 2; the `budget` and `size` checks exit 1 (their data
cannot be used). Exits: 0 pass; 1 a rule is broken (budget and size: also data that cannot be used); 2 subject and
branch cannot run, budget cannot classify the change (no known type, or title and branch disagree: a push job may skip
it), size was misused (an absent or bad option). A data file is read from the base commit (`--at $FACTORY_BASE_SHA`),
so a change under review cannot loosen the rules that judge it. Each check's header says its options;
`testdata/example-profile.toml` wires all of them as gates.

| Command | Checks | Data |
|---|---|---|
| `pipeline/checks/subject.py` | a commit subject (`--message-file` for a commit-msg hook, `--header` per commit): type, scope, case, lengths; Merge and Revert headers pass | `checks.commit_policy` |
| `pipeline/checks/branch.py` | the whole branch name (`--branch NAME` or `--current`) against one regex | `checks.branch_pattern` |
| `pipeline/checks/budget.py` | selects the line or path budget (`--files`) for the title's change kind, the branch prefix agreeing | `checks.budgets`, `checks.budget_prefix`, `checks.change_kinds` |
| `pipeline/checks/plan_labels.py` | a plan (`--plan`), a job or attempt name (`--name`) or a branch (`--branch`, `--current`) carries a kind word and a plain description, never a bare code | `checks.label_kinds` |
| `pipeline/checks/pr_body.py` | a pull request body (`--file`): every `## ` heading of `--template` (default What, Why, How it is checked, Not in this change) in order, each with text outside HTML comments; `open-pr.sh` runs it before opening a PR | none (this repository's `.github/pull_request_template.md` is the template) |
| `pipeline/checks/size.py` | measures `--base`..`--head` (or `--live`, the working tree) against `--max-lines` and `--max-files` | the two numbers `pipeline/checks/budget.py` prints |
| `pipeline/checks/size_budget.py` | adds the added lines of `--base`..`--head` (deleted lines are free; a rename counts as its additions) and compares them with the profile's own budget, read from the base commit; a path matching `checks.size_moved_tests` is not counted, a new test is; no budget, a binary file or a base that is no ancestor is exit 1; run as a `ci` gate: `python3 -I $FACTORY_PIPELINE/checks/size_budget.py --base $FACTORY_BASE_SHA --head HEAD [--branch NAME --title TITLE]`; the per-kind limit of `checks.size_budget_kinds` applies only when branch and title agree on the key | `checks.size_budget`, `checks.size_budget_kinds`, `checks.size_moved_tests` |
| `pipeline/checks/icm.py` | the documentation tree of `--worktree`'s index, with the `icm` rules read at `--base`: links, `@` imports and `Inputs` paths resolve to tracked files inside the root; the entry is tracked; each stage page holds every heading outside fences and is reachable from the entry; the icm-architect skill is tracked under `icm.skill_dir` (a copy, a vendored folder or a subtree; a submodule is not a file and fails; the factory carries and fetches nothing, and reads neither content nor version); the entry is within `icm.entry_max_lines` and each `icm.pointers` file is one line naming it; each `icm.title_globs` page starts with a heading and each stage page holds every `icm.stage_lines` prefix; each stage step is within `icm.step_max_bytes`; each `icm.numbered` name starts with digits and each `icm.check_globs` file with `pass` or `fail: <why>`; each `icm.indexes` page is a Dataview query, not a hand-kept table, that `pipeline/checks/dataview.py` can read as rows (list it under `trusted`, or the check is exit 1); no or partial `icm` table, an unmatched glob or a bad base is exit 1 (no JSON), a bad `--worktree` or missing `_tools/links.py` is exit 2; run as a `ci` gate: `python3 -I $FACTORY_PIPELINE/checks/icm.py --base $FACTORY_BASE_SHA --worktree .` | `icm.entry`, `icm.stage_globs`, `icm.headings` |
| `pipeline/checks/adr.py` | `--base SHA [--head REV] [--worktree DIR]` (or `--write-log [--head REV] [--worktree DIR]`): the ADR folder (`adr.dir`, with `docs.columns`, both read at `--base`) at `--base` against the one at `--head` (default `HEAD`), from commits, never the index or the working files. A new ADR is proposed, accepted or rejected with one Status line and a number no other has; a proposed one changes freely and becomes accepted or rejected; an accepted one changes its Status line only, to deprecated or `superseded by ADR-NNNN` (an accepted ADR, plain or as a link to its file); a rejected, deprecated or superseded one changes nothing; no ADR is deleted or renamed, or is a link or a submodule; the folder holds `template.md`, `README.md` and `NNNN-title.md` only; a new or retitled proposed ADR's log line fits `docs.columns`. A file and line on stderr and exit 1 for a break or an unusable base (no `adr.dir`, diverged: rebase); `--head` behind the base is exit 0; a bad `--worktree` is exit 2. The log (the folder's `README.md`, between `<!-- toc -->` and `<!-- tocstop -->`) must equal what `--write-log` writes for `--head`'s ADRs, one line each: a link labelled `ADR-NNNN` to the file (in angle brackets when the name holds `)`), the first heading and the plain status in square brackets, or the gate fails naming its first differing line; a folder with no README.md at the base or at `--head` has none to judge; `--write-log` rewrites that block in the worktree and nothing else, and refuses (exit 1) a log without the markers. Exports `status_of(text)`. Run as a trusted gate: `ADR_GATE_REPOSITORY` | `adr.dir` |
| `pipeline/checks/evidence_docs.py` | `--file FACTORY_TOML [--jobs DIR] [--worktree DIR] [--structure]`: the pages of the kinds in the store's `documentation-rules.md` (plans, research notes, and notes and reports when `evidence.notes` or `evidence.reports` is set, job files of `--jobs`), and with `--structure` the four structure rules of that page's Store structure section, as `path:line: fault`, read and never written; plan and research rules are the validator's and `pipeline/checks/research.py`'s, never restated. Off unless `docs.evidence_check` is true. Exit 0 clean, 1 faults, 2 no tree or unreadable profile; reported, never blocking. Test: `pipeline/test_evidence_docs.py` |
| `pipeline/delivery_dir.sh` | `SLUG`: prints one absolute path, the delivery's folder (`evidence.deliveries`: the store's `SLUG/work` under the attempts folder, made with the default mode, or `paths.work`); reads the exported `FACTORY_EVIDENCE_*` keys at each call and loads no profile. Exit 2 with one line for a slug with a slash or leading dot, an evidence root that is not a folder, a folder that resolves outside the tree, or no profile loaded | `evidence.deliveries`, `evidence.root`, `evidence.tree`, `evidence.attempts` |
| `pipeline/checks/dataview.py` | `--worktree DIR --file PAGE [--format json\|md]`: the rows of each ` ```dataview ` block of the tracked PAGE, evaluated from the tracked pages (a subset: TABLE or LIST, one `FROM "folder"`, `WHERE` with `=`, `!=` and bare fields, `SORT`, `LIMIT`); a clause outside the subset is exit 1 naming it; for an agent or a script that reads an index outside Obsidian | none (the caller names the page) |
| `pipeline/checks/scan_compare.py` | two scanner reports of the same scan, the base's and the head's (gosec JSON, with an optional SARIF run as a cross-check): a finding the head has beyond the base's count is new; none is waived | the project's scanner argv (below) |
| `pipeline/checks/research.py` | `--base SHA --worktree DIR` (or `--file NOTE --worktree DIR`, or `--cites FILE --base SHA --worktree DIR`): each `*.md` note (not `README.md` or `*-template.md`) directly in `<evidence.root>/<evidence.tree>/<evidence.research>` at `--base`. G1: front matter id, question, decision, base (a 40-hex commit of the repository), author, created, status (draft or final); a draft is checked no further. G2, final notes: each `###` finding has `Evidence:` of one kind: `path:LINE[-END]` resolved at the note's `base` (`git ls-tree` and `cat-file`, a regular file, lines in range, no `..`), `PR #N` or `issue #N`, or `Evidence: command` with a fenced `$ command` and output. G4: every Questions row answered or `unanswered: <reason>`, no `TBD` or `TODO`. G6: `--cites` (and `cite_problems`) needs each cited research path to carry a matching `sha256:` of a final note; the plan validator does not call it yet. No folder, unset key or absent root is exit 0; a rule broken or an unusable base is exit 1 (`file: why` on stderr); a folder linking out of the tree or a bad `--worktree` is exit 2. G3, G5 and G7 are not checked here. Listed under `trusted` with `trusted_from = "base"`; this repository runs it reported, not blocking, as the store is the owner's folder and varies by machine | `evidence.root`, `evidence.tree`, `evidence.research` |
| `pipeline/checks/metadata.py` | no run record in a blob (`--changed --base B`, `--staged`, `--tree-root`), one neutral reference per commit message (`--message-file`); also `--receipt`, `--external-record`, `--prepare-message` | `evidence.ref_prefix`, `evidence.attempts` (`$FACTORY_EVIDENCE_REF_PREFIX`, `$FACTORY_EVIDENCE_ATTEMPTS`); `records.project_metadata_type` and `evidence.required_reads` for the record modes |

### The scan comparison

`pipeline/checks/scan_compare.py` compares two scanner reports and holds no scanner. The project supplies the scan: a
wrapper script (the scanner, its version pin and its flags are the project's) that writes one report for the base and
one for the head, each from a folder that holds every tracked blob of that commit, with the scanner's
comment-suppression off (gosec: `-nosec=true`), and then calls the command with `--base-report`, `--head-report`,
`--base-root`, `--head-root` (the folders the scans ran in) and `--base-exit`, `--head-exit` (the scanner's statuses,
`1,1` when a SARIF run came too). The profile runs the wrapper as a gate with `trusted = [wrapper]` and
`trusted_from = "base"`, so the base report is produced by base code and a change cannot rewrite the scan that judges
it; `testdata/example-profile.toml` has the gate (`scan-compare`, phase `ci`).
- A finding is its file relative to the scanned folder, rule, details, the stripped text of the lines it covers,
  severity and confidence; a move to another line is the same finding, a rename or a changed rule, text, severity or
  confidence is new, and a copy beyond the base's count is new. Nothing waives a finding: a `nosec` comment, a
  suppression entry or an inherited baseline is not read. A report whose `Stats.nosec` is above 0 (the scan honoured
  comments, so suppressed findings are invisible) is exit 2 unless `--allow-nosec` is passed; absent or 0 is fine.
- Prints `Inherited findings (...): N; rules=...; severity=...`, `New findings: N; rules=...; severity=...` and a
  `NEW xCOUNT: ...` line per new finding. Exit 0 no new finding; 1 a new finding; 2 the comparison cannot be made.
- Exit 2, whatever the cause: a report that is missing, over 64 MiB, not JSON of the expected shape, reporting scanner
  or import errors or no scanned file, whose counts disagree, or with a file outside its folder; a `Stats.nosec`
  above 0 without `--allow-nosec`; a SARIF run that
  disagrees, failed or notified; a scanner status other than 0 or 1, or not agreeing with the findings (a timeout,
  124, or a kill, 137, with any partial report, is exit 2); one report given for both sides. The command does not
  separate a timeout from an error: the gate does. An advisory gate (`blocking = false`) with `on_timeout` and
  `on_error` messages reports exit 2 without stopping anything; a blocking gate stops on it. The command never
  passes on a failed scan.
- SARIF is never a stand-alone source, and there is no `--format` option. gosec's SARIF drops a package's taint findings
  (G701, G706) when the head has a type error there and the exit stays 1; only the JSON shows it (`Golang errors`, exit
  2). The SARIF run is a cross-check only: a result count that differs from the JSON's is exit 2.
- A source line that `str.splitlines` splits (form feed, U+2028) is read as the original reads it: the part with no
  line number is not part of the finding.

### The metadata guard

Its reference is `ref_prefix/attempts/<attempt>/<record>.json` in one trailer line (`--trailer`,
default `Project-Metadata`); `--store` names the place records live in its messages, `--mirror DIR` makes a trailer
resolve to a readable file in a local copy, and `--forbid-bdd` also refuses Cucumber and Godog files. It exits 0 pass,
1 a record or message breaks the policy, 2 it cannot run (an empty option, an unreadable file, a git failure).

### Hooks and CI

A project's git hooks and CI jobs hold no gate list: they call the factory, so the profile's `gates` are the one list.
- Hooks: `pipeline/install_hooks.py WORKTREE --tip refs/remotes/<remote>/<branch>` writes `commit-msg`, `pre-commit`
  and `pre-push` stubs and sets `core.hooksPath` in the repository's own config; nothing else is written. Its folder
  is `--hooks-dir DIR` (inside the worktree) or `<git dir>/factory-hooks`. It is idempotent; it refuses, without
  `--force`, a hook that is not its own, a link, or another `core.hooksPath`, and `--force` keeps no copy.
- The call, from a stub or a CI step: `python3 -I <factory>/pipeline/gates.py run --phase P [--job J] [--msgfile F]
  --base SHA`. Phases are `pre-commit`, `commit-msg` (needs `--msgfile`, bound as `$FACTORY_MSGFILE`), `pre-push`,
  `precheck` and `ci` (`--job J` runs the ci gates whose `job` is J). A gate with `each = "commit"` runs once per
  commit of `SHA..HEAD`, oldest first, with `$FACTORY_COMMIT` and `$FACTORY_SUBJECT`. `$FACTORY_BASE_SHA` is SHA.
- No home, no network: `gates.py run --base` needs no `.factory`, no `FACTORY_RUN_JSON` and fetches nothing (the
  `pre-push` stub fetches the tip itself). Standard library and `git` only. CI checks out the factory (a pinned
  release or commit) beside the project and runs the line above; the PR's base commit must be in the checkout.
- Which profile: the `factory.toml` committed at SHA, read by `profile.py`'s schema. SHA is the integration tip in a
  hook (the stub resolves the `--tip` ref) and the pull request's base commit in CI; never the working tree or the
  change under review, so a change cannot alter the gates that judge it. This is the rule deliveries follow (the
  fetched integration tip). The stub's own trust: it runs as the owner and holds only quoted constants; the gates are
  argv lists run without a shell, as the profile writes them.
- This repository's CI base: the merge commit's first parent on a pull request (`HEAD^1`), the tip before the push on a
  push to `next` (`github.event.before`; all zeros fails, since `next` exists). The job `Test (gates)` runs
  `gates.py` from a worktree of that base. The factory has no hooks, and `workflow/tools/land-pr.sh` pushes
  without `ship.sh`, so on that route CI is the only ADR control.
  The job also runs two reported gates before `adr`, each limited to 120 s: `gate-integrity`, whose list of removed
  or disabled tests and weakened workflow lines is for the pull request's reviewer, and `profile-compat`. A reported
  gate that fails or runs out of time prints its own output and a `not blocking` line, and the job goes on.
- Exit rule: 0 every blocking gate passed; 1 a blocking gate failed, timed out or could not start (a missing tool is
  exit 127: a gate is never skipped); 2 usage (an unknown phase or job, a bad `--base`, `--msgfile` misuse); 4 the
  profile cannot be read at SHA, or a gate names a variable that is not bound. Anything but 0 stops the hook or job.

### The project's virtualenv

A project whose gates or scripts import packages declares them in an optional `[python]` table: `requirements`, a
hash-pinned requirements file in the repository, and `imports`, the modules the check below imports. A project with
neither declares nothing and no venv is required of it. Left out of the blank profile and the example, so a project
that does not use it stays valid for every loader.
- Built: `install.sh --project DIR --profile-ref REF` makes `<home>/venv` (`python3 -m venv`, never the system
  python), reads the requirements file from the profile's commit (`profile.py python`), runs the venv's own
  `python -m pip install --require-hashes -r`, imports each declared module, and records the installed set in
  `<home>/venv-installed.txt` (its first line holds the requirements file's sha256). A package that cannot be
  installed (no such distribution, a hash that does not match) or a module that does not import is exit 1 naming the
  declared requirements. A second run that finds the record, the venv and every import in place changes nothing. A
  profile that cannot be read yet (`new-project.sh` installs before it pushes) leaves a venv with no package and
  prints `skipped`; with no `[python]` table the venv holds no package and no pip.
- Used: `gates.py` (every phase, `command`, a hook or CI job through `--base`, a trusted gate's private environment)
  puts `<home>/venv/bin` first on `PATH` after any `PATH` the caller or a gate's `env` gave. The home is
  `FACTORY_HOME`, or for `run --base` the working folder's own. A home with no venv changes nothing.
- Checked: when `[python]` is declared, `gates.py run` first confirms the venv exists and each declared module
  imports with its python; if not it runs no gate and exits 4 with one line, `software-factory: run install.sh
  --project <dir> (the reason)`: no gate runs, or skips a check, on a Python that lacks a declared package. `command`
  makes no such check. `new-project.sh --check DIR` lists a missing venv, a module that does not import and a venv
  installed from another version of the requirements file as gaps, one per line (exit 1), and edits nothing.
- Why a profile key is safe to add: a profile without the table is valid for every loader, and a loader that
  predates it refuses a profile that has one (`unknown key 'python'`). So this repository's profile, the blank profile
  and the example do not hold it; a project adds it only after the release that carries it is the one its loaders run.

### Making a new project

`pipeline/new-project.sh NAME --evidence-root DIR [--evidence-tree NAME] [--root DIR] [--owner OWNER] [--stack a,b]
[--origin URL] [--public|--private] [--dry-run]` builds a project that meets this contract from the start, offline
unless `--origin` names a remote (never `gh`). It makes the bare repository `<root>/NAME.git` with `main` (released)
and `next` (integration), one initial commit each, and a worktree of each inside it (`NAME.git/main`,
`NAME.git/next`). The core set of `templates/project/` is committed on `next`: `AGENTS.md` (every agent makes a
worktree first and never works in the bare directory or on `main` or `next`), `CLAUDE.md` and `GEMINI.md` (pointers to
it), `.gitignore`, `.editorconfig`, `README.md`, `CONTRIBUTING.md`, `LICENSE` (MIT, `{owner}`), `Makefile`, and
`factory.toml` made from `profile.py template` for the project. `{name}`, `{owner}` and `{slug}` are filled in. It
refuses a NAME that is not `[a-z0-9-]+`, an existing target (exit 1, nothing written) and a stack with no
`templates/stacks/<id>/pack.toml` (exit 2); it never overwrites, and a failure part way removes only what the run
made. Stack packs, CI, the forge repository and branch protection are later steps.

`--evidence-root DIR` names the existing folder outside the repository that holds the project's records (any shared or
synced folder); it has no default, and a run without it is exit 2 with one line and nothing made. The tree
`DIR/<tree>/` (`--evidence-tree`, default NAME: letters, digits and hyphens) is made there by `evidence_tree.py` after
the scaffold commit and before any push; the folders already made stay if it is refused, and a rerun completes them.
`next` also holds `docs/adr/template.md` and a decision log, and `factory.toml` names the tree, `adr.dir`, the two
`read_roots` and two `pre-push` gates: `adr` (blocking) and `evidence-tree` (reported, not blocking).

`--origin URL` (an empty repository, or one without `main` and `next`) makes the project complete. After the scaffold
commit it adds remote `origin`, runs `install.sh --project <bare> --profile-ref refs/remotes/origin/next` (the runtime
home; it needs no ref to exist, so a refusal leaves the origin untouched), pushes `main` and `next` in one atomic push
(never forced) with upstreams, fetches, and last runs `install_hooks.py <next worktree> --tip refs/remotes/origin/next`
(the hooks). The hooks are last because they need the ref: each resolves `refs/remotes/origin/next` whenever git runs
it ("does not resolve: fetch it" otherwise) and the pre-push one fetches origin's `next`, which exists only after
the push. The generated entry files then
give `git -C <bare> fetch origin && git -C <bare> worktree add -b <type>/<slug> wt-<slug> origin/next`: every branch
starts from the fetched `origin/next`, never from `main`, which only receives the release merge. Refused before
anything is made: a URL that is empty, starts with `-` or holds a quote, backslash or control character; a `--root` whose
home `profile.py` refuses (whitespace or `:`); an origin that cannot be reached or already has `main` or `next`. A later
failure removes the local project (exit 1) and, if the push had happened, names the command that removes the two branches
from the origin; the script never deletes there. `install.sh` must run from the live checkout (it refuses a linked
worktree, the bare repository's `live` one excepted).
Without `--origin` the project keeps `next` in its entry files and the closing output lists the commands
to run once a remote exists.
`new-project.sh --check DIR` is the conformance report of an existing project: it lists each gap, one line each, exit 1 when
there is one, and edits nothing (the venv rules are the only ones so far, above).

### Which project a verb serves

`factory software resume`, `status` and `jobs` name their project from git, offline (`pipeline/factory_project.py`): the
`owner/name` of `origin`, checked against `repository.slug` of the `factory.toml` on the integration branch (the
worktree's declared remote and branch, else `origin/HEAD`, `next`, `main`). The folder name is never the identity. The
home is `FACTORY_HOME`, else `<root>/.factory`; a second home for the slug is named as `home: PATH (also OTHER)`. The
plan folder is `FACTORY_PLAN_HOME`, else the profile's `evidence.root`; `jobs` and `resume` run its status script
only when `FACTORY_PLAN_HOME` is set or the project's home is installed (has `source.toml`), else they print
`no jobs folder for SLUG`.

`status` and `resume` also read the project's evidence store (`pipeline/evidence_store.py`: `evidence.root` and each
`evidence.read_roots` entry), read-only and offline. A delivery is matched to its attempt folder by slug, date and
slug, a `<slug>-*` or `*-<slug>` alias, an attest pointer, then a pull request number; the newest folder wins. A store
an attest pointer names outside the root is a stale duplicate: it is named once, read after the root and never
changed. A merge is looked for on the local integration ref as last fetched. `--forge` is the one network call:
`gh pr view N`, GET only; a missing, logged-out (401) or rate-limited (429) `gh` prints one line and the offline
result stands. Until the C1 packet merges, `profile.load` still fetches the integration ref, so `status` is not
network-free end to end.

`--project SLUG` (or `FACTORY_PROJECT`) names the project from any folder, found under `FACTORY_PROJECTS` (default
`~/Projects`); of several matches it takes one holding a `.factory` home, a bare repository first. Each refusal is one
line on stderr and exit 2: not a worktree, a bare repository, the home folder (`detect` and `init` treat it as "not a
repository" and write nothing), no `origin`, an `origin` with no `owner/name`, no `factory.toml` on any candidate ref, a
profile slug that differs from the origin's, a `--project` matching no repository, a git call over 20 seconds.

### Setting up an existing project

A repository that already exists and has no `factory.toml` is set up in four steps, each one command and each its own
review. `factory software detect` (also the first part of `resume`) names the state, read-only and offline, and prints
`ask: yes` unless `FACTORY_SETUP=owner-session` is set; only that exact value skips the question, so an agent asks once
per session before it writes anything.

| `project:` state | What holds | Next |
|---|---|---|
| `not a repository` | the folder is in no repository, or in a bare root or `.git` folder (no worktree) | `factory software project NAME` (makes a new project), or run it from a worktree of the project |
| `no factory.toml` | the worktree has none | `factory software init --defaults FILE` |
| `profile not at the reviewed ref` | the file is not yet in the remote copy of the integration branch | merge it through the project's own pull request, fetch, run `init` again |
| `runtime home missing` | the home fails the loader's home checks (its interpreter is never run), has no `source.toml`, or its ref is not in the repository | `install.sh --project DIR --profile-ref REF` from the live checkout |
| `venv gap` | the home's venv is missing, stale or cannot import a declared module | the same `install.sh` command |
| `hooks missing` | a commit-msg, pre-commit or pre-push stub is not a regular file the user can execute in `core.hooksPath` (read as git reads a path, so `~/hooks` works; else `.git/hooks`); `why:` says which and how | `install_hooks.py WORKTREE --tip REF` |
| `ready` | all of the above | `factory software resume` |

`detect` exits 0 for every state, whatever the input: a FIFO, a folder or a link at `factory.toml`, a profile too
deeply nested to parse, or a folder or non-program at `venv/bin/python` each give a state, never a traceback or a hang.

`init` writes `factory.toml`, uncommitted, from `--defaults FILE`: a reviewed profile of another project that passes
`profile.py check --file`; it reads `--defaults` only at `no factory.toml`. At `profile not at the reviewed ref` it
refuses and exits 1; from `runtime home missing` onward it prints what remains and exits 0. It fills only `name`,
`repository.slug` and the two branches from git, copies every other value as it is and prints them under "defaults,
nothing guessed". The slug comes only from an `origin` URL whose path is exactly `OWNER/NAME` (an optional `.git`):
`git@host:`, `ssh://[user@]host[:port]/` or `http(s)://[user@]host[:port]/`; a subgroup, `file://` or a local path is
refused in one line that does not print the URL. Before it writes, the parsed new profile must equal FILE's in every
leaf but those four, else it is refused. The file keeps FILE's line endings, has mode `0666` less the umask, is
written beside its place, linked in (never replacing a file or a link) and then the temporary name is unlinked; a
failure leaves neither file. In a bare root or `.git` folder it says it is in no worktree. It never commits, fetches
or runs the installers; without `--defaults`, with no `origin`, or with a bad file it writes nothing and exits 1.
Tests: `pipeline/test_factory_detect.py`, `pipeline/test_factory_init.py`.

### The evidence tree

`pipeline/evidence_tree.py (--worktree DIR [--base SHA] | --file FACTORY_TOML) [--check]` makes a project's tree in
the evidence store, `<evidence.root>/<evidence.tree>/`: the attempts and plans folders, each of
`evidence.research`, `evidence.notes` and `evidence.reports` that is set, and the templates of
`templates/evidence/` (the list is `evidence_tree.TEMPLATES`: the tree's `README.md`, the plan, plan review,
devil's advocate and note templates, `RECORDS.md`, `documentation-rules.md` and, in the research folder,
`research-template.md`). The
profile is read at a commit (`--base`, else `HEAD`), never from the working file; `--file` reads one file, with no
repository and no home. It never makes the root, replaces a file, follows a link out of the tree or deletes.
`--check` writes nothing: exit 1 lists each missing folder and template, then the command that makes them, runnable
from any folder. A missing root, or a folder that links out of the tree, is exit 2, nothing written.

As a gate the check is reported, never blocking: `python3 -I $FACTORY_PIPELINE/evidence_tree.py --check --worktree .
--base $FACTORY_BASE_SHA`, phase `pre-push`, `blocking = false`. The tree is outside git and outside CI, and no
delivery needs it whole (`ship.sh` makes the delivery's own folder), so a store that has not synced a folder yet
prints what is missing and the fix on each push, and stops nothing.

### Trusted gates

A gate that sets `trusted` and `trusted_from` runs its checker from a commit the change under review cannot touch, so
a change cannot rewrite the gate that judges it. `trusted_base.py` (called by `gates.py`) holds the rules. The copy is
made before any change code runs and cannot be rewritten by the change; it cannot stop code running as the same user
at the same time from touching the copy or the repository config for the run's length (see the module's threat-model
paragraph), so run trusted gates in a step that runs no change code where that matters.
- `base` is `$FACTORY_BASE_SHA` (`--base`): a 40-hex commit id, never a name, an abbreviation or a tag, and an ancestor
  of `HEAD`. `tip` is `refs/remotes/<remote>/<integration_branch>` as the profile names them, read and never fetched.
- Before the first gate of the phase starts, every trusted gate's commit is resolved and every trusted gate's paths are
  copied from it into a new private folder (mode 0700, from `mkdtemp`); the folders are held until the run ends. A gate
  that runs the change's code (`make test`, say) therefore cannot rewrite a checker a later gate has yet to copy.
- Every git object read is hash-verified: the commit, each tree from the root down and each blob are read raw with
  `cat-file`, and the id is recomputed from `<type> <length>`, a NUL and the bytes (sha1; sha256 in a sha256
  repository, though `--base` is still a 40-hex id in this release). git does not check a hash when it reads, so a
  change with write access to `.git` could otherwise rewrite a loose object or add a pack that answers to the same id.
  A mismatch is a refusal. Trees are parsed by `trusted_base.py`, not listed by `ls-tree`, so none is believed before
  its hash is known. `git archive` is not used: it applies `.gitattributes` (`export-subst` rewrites the checker's
  bytes, `export-ignore` drops it). Replacement refs are off for every git call and no `GIT_*` variable is inherited.
- Refused (exit 4, nothing runs, no fallback to the working tree): a path the commit lacks, a symlink, a submodule or
  any other non-regular entry, more than 1000 files, a file over 4 MiB or 32 MiB in all, a path with `..`, a leading
  `/` or `-`, `.git`, a glob or pathspec magic, a base that is not an ancestor, a worktree that is not a repository.
- The gate's argv runs in the copy. It sees `$FACTORY_CANDIDATE` (the change's worktree) and `GIT_DIR` (the change's
  repository) with `GIT_WORK_TREE` set to the copy, so it reads the change's objects but runs the base's code. The
  folder is removed after the gate however it ends (`SIGKILL` excepted).
- `GIT_INDEX_FILE` is stripped, on purpose: git's temporary index (under `git commit -a` or `git commit <paths>`) would
  make a checker's `git add` or `git diff --cached` act on an index that is not the checker's own copy, and a checker
  must not write the change's index. The result is that a trusted `pre-commit` gate reading the index reads the
  repository's real index, not the temporary one a partial commit builds; it should read content through
  `$FACTORY_CANDIDATE` or `git diff HEAD`, not assume `--cached` is what will be committed.
- `GIT_WORK_TREE` is the copy, which has no `.gitattributes`, so the change's own attributes still apply to what a
  checker reads from the repository: a `-diff` attribute makes `git diff` print "Binary files differ". A checker that
  reads diffs should pass `--text` (or `git -c core.attributesFile=/dev/null` and its own handling) and not trust the
  default.

## Check
`profile.py check --file factory.toml` exits 0, and `python3 -B -m unittest discover -s pipeline -p 'test_*.py'`
passes: `pipeline/test_project_contract.py` fails when a schema key is missing from the table above, a table key is not
in the schema, a status word differs, a script a Read by cell names never names the key's variable or accessor (best
effort, by text), or a cited file:line does not exist or no longer holds the literal quoted after it. A cold agent can
list the keys to set and the commands to supply from this page and `AGENTS.md` alone.

## Known gaps
- A new project has no `ci` gate until bootstrap slice 3 gives it one, so its ADR freeze is a pre-push gate only: a
  push that skips the hook, or an edit made on the forge, lands unjudged.
- The ADR gate can be weakened for the change after it, by a change that passes it. Four files are read at the base and
  protected by nothing: `pipeline/checks/adr.py`, `pipeline/profile.py`, `pipeline/gates.py` and
  `pipeline/trusted_base.py`. `factory.toml` may drop the `ci` gate, drop the `[adr]` table with both gates (no
  `adr.dir`, no rule) or re-point `adr.dir` with both gates kept (nothing is deleted, so the next change is judged
  against the new folder). A workflow edit can change the job's steps. Each shows in the diff, and the reviewer is the
  control until admission is live. A red `next` from `Test (gates)` lasts one push: the failed run is the record, and
  the repair is owed after the check has gone green. Repair: a red from an edited accepted ADR's body is repaired by a
  change that supersedes that ADR (a revert is itself a body edit and fails); any other red from `Test (gates)` goes to
  the owner, and `SOFTWARE_FACTORY_REPAIR_NEXT` is not used for it.
- The `icm` gates reach what a static check can of the ten invariants of RinDig/icm-architect, and every key is
  opt-in. Not enforced: 5 (factory apart from product) and 10 (instantiate by copying), which are judgement; that
  every working folder has a contract file, and exactly one check (1, 4); that the entry routes and holds no
  content, only its length (2); 7 is a byte proxy, not tokens; one home per fact and no wikilinks outside a declared
  vault (8); that status lives on disk, and generated indexes only for projects that list `icm.indexes` (9); 6 only
  for a project that sets `icm.check_globs`, which this repository does not. These stay with the walk test in review.
- This repository sets no `icm.step_max_bytes`: its stage page `00-project-contract.md` (about 99,800 bytes with its
  inputs) is alone over upstream's 32,000, so a cap tuned to pass would not be a budget. `test_check_icm` records
  that page; splitting it is a later job.
- F1, script literals the profile has keys for: closed for the branch and remote, the commit, gate, push, free-disk
  and merge commands, the required checks and the failure patterns, the red-branch workflow and job prefix. `gates.py`
  runs the gates and commands from the profile, `wait-merge.sh` reads `checks.*`, `next_red.sh` reads
  `checks.workflow` and `checks.red_job_prefix`; the review agents, model, thinking level, timeouts and bot reviewer
  are read by `open-pr.sh`, `pi-review.sh`, `rebase-confirm.sh` and `bot_comments.sh`; the security gate's log
  name is the gate's own `log`, read by `delivery_status.py`; a dependency step is a gate of its phase
  (`precheck.sh` links nothing in). What is left, each cite followed by the literal it holds:
  - `install.sh:183` (`-pipeline`) holds the first project's old pipeline path: the one-time move from its folder
    name, which `test_layout` allows and nothing else names.
- F2, closed for the imports (job 9): the plan approval's embedded fallback and the signer import the factory's own
  `runner.admission` modules, not the project's `scripts.*`, with `records.signature_domain` and `records.packet_type`
  from the profile (a project that signs must set both). `source.modules` still names the files the checkout must
  hold on that path, and the fallback goes once the project names its three commands. The stage page is
  [00 plan approval](00-plan-approval.md).

Do NOT load: the scripts to learn a key (this table says who reads it), `.factory`, another project's profile.
