# software-factory

The generic delivery tool: pipeline scripts that take a reviewed change to merge, the signer that attests reviews
and the session observation it relies on, the runner helpers, and the GitHub App manifest flow, with the tests and
the installer for both. Any project can use it. No file here names a project: a project's identity (its repository,
its evidence folder, its record types, where its scripts are linked) comes only from its own `factory.toml` and its
runtime home.

| Path | Purpose |
|---|---|
| `pipeline/` | The delivery scripts (`ship.sh`, `open-pr.sh`, `pi-review.sh`, `rebase-confirm.sh`, `attest.sh`, `wait-merge.sh`, `review-status.sh`, `precheck.sh`, `release_gate.sh`, and the helpers they call: `profile.sh`, `next_red.sh`, `review_threads.sh`, `bot_comments.sh` and the Python helpers), with their tests. `pipeline/checks/` holds the generic delivery checks (`subject.py`, `branch.py`, `budget.py`, `size.py`, `size_budget.py` (a flat added-line budget, or a per-kind one from `checks.size_budget_kinds` when `--branch` and `--title` agree), `prepush_reconcile.py`, `scan_compare.py`, `metadata.py`, `icm.py`, `pr_body.py`): standard library only, driven by the data files and `checks.*` keys the profile names, run as gates (`stages/00-project-contract.md`, "The generic checks"). `new-delivery.sh SLUG` starts a delivery's glue files from `templates/`; `new-project.sh NAME --evidence-root DIR [--evidence-tree NAME]` makes a new project with its `docs/adr/` folder and its tree in the store DIR (no default), offline or with `--origin URL` pushed with its runtime home and hooks (bare repository, `main` and `next`, the core files of `templates/project/`; `stages/00-project-contract.md`, "Making a new project"); `new-project.sh --check DIR` lists what an existing project lacks, one gap per line (so far its venv), and edits nothing; `evidence_imports.py` re-derives a project's admission import order at a commit and fails on a back-edge; `evidence_tree.py` makes a project's tree in the evidence store (the folders its profile names and the templates of `templates/evidence/`) and, with `--check`, lists what is missing and the command that makes it; `pr_title.py` builds the title `open-pr.sh` opens a pull request with; `delivery_status.py [--all] [--forge]` prints each delivery's stage and next command from the work folder's files, checked against the evidence store (`evidence_store.py`, offline and read-only; `--forge` asks `gh pr view` per pull request, GET only). |
| `pipeline/factory.sh` | `factory software VERB`, one entry that loads the factory into a session: `resume` (the files to read, job and delivery status), `detect` (the project's setup state, read-only), `init` (writes `factory.toml`, uncommitted, from `--defaults FILE`), `status`, `jobs`, `delivery SLUG`, `project`, `check`, `install` (links the command and every bundled file of `templates/pi/bundle.json` under `$HOME`, in each runtime whose home folder exists: for Pi the `/factory` prompt, the `software-factory` skill and the signer agent; for Claude Code and opencode the skill and the `/factory` command, never an agent; a runtime whose home is absent is reported and never created; `pipeline/bundle.py` checks every target first and writes nothing when one is refused: a differing file, naming its `git status` line, and `--force` replaces it; a file with the source's bytes becomes the link, tracked or not; it refuses a linked worktree), `bundle` (each bundled file's state per runtime) and `export DIR [--runtime R] [--force]` (copies R's bundled files into DIR with a `bundle.json` and a `SHA256SUMS`; writes only DIR, refuses a DIR inside or holding a runtime home or the checkout, a link on the way in, a differing file without `--force`, and anything but a regular file at a destination). `resume`, `status` and `jobs` infer the project from git (`pipeline/factory_project.py`: the origin's owner and name, checked against the profile on the integration branch); `--project SLUG` or `FACTORY_PROJECT` overrides, and a folder in no worktree, the home folder, no origin, no profile or a slug mismatch is one line and exit 2. Tests: `pipeline/test_factory_cli.py`, `pipeline/test_factory_project.py`, `pipeline/test_bundle_install.py`, `pipeline/test_bundle_list.py`, `pipeline/test_bundle_export.py`, `pipeline/test_bundle_runtimes.py`. |
| `templates/` | The blank glue files of a delivery: `body.md`, `task.txt`, `findings.json`, `msg.txt`, copied by `new-delivery.sh` as `<slug>-body.md` and so on into the profile's work folder; `templates/project/` holds the core files `new-project.sh` writes; `templates/evidence/` holds the files `evidence_tree.py` copies into a project's tree, among them `PLAN-TEMPLATE.md`, a plan that is valid once its id is filled in. |
| `pipeline/release_cli.py` | The release tool (`release_cli.py` with `release_cut.py`, `release_gate.py`, `release_git.py`, `release_protection.py`, `release_record.py`, `release_transport.py`, `release_verify.py`): from the profile's branches and remote it lifts the release branch's protection, merges the integration branch with `--no-ff`, pushes, waits for the Release workflow, verifies the bot commit and its tag, and restores the protection with a read-back, leaving a sealed record under the attempts folder (`--dry-run` checks and prints only; `--restore RECORD` puts a record's protection back, closing a record still pending as `-release-restored-<sha12>`; a branch the forge cannot protect is released without a lift, and a protection that holds nothing to lift, no review rule and admins not enforced, is left as it is and read back after the release; the record says so either way; it holds an exclusive run lock, `<paths.work>/<slug>-release.lock`, so one release, dry run or restore runs at a time). `stages/07-release.md` has the process, the notice files and the owner-only steps. |
| `pipeline/release_due.py`, `pipeline/release_explain.py` | The read-only `factory software release-due [--json] [--offline]`: whether a release is due and how big, with a line per check (commits, bump, CI, pending record, open pull requests, half-merged sets), then online the policy's answer and, under `plan`, what each plan waits for and the kind report; exit 10 due, 0 not due, 2 cannot tell, 4 no profile. It never fetches and writes nothing. |
| `pipeline/triage.py` | `factory software triage [--json] [--bet]`: each item awaiting a bet judged by its kind and the decision entries (a bug to the fix lane, research to the research route, a feature or finding a settled decision entry names by its id to the plan route; any other, and a `hold:` item, stays for the owner with one reason), one report or, with `--json`, one object for a board; `--bet` bets the covered items through intake's bet, the only write. It never fetches; exit 10 something to bet, 0 none, 1 a refused bet, 2 cannot run, 4 no profile. |
| `pipeline/release_policy.py` | The post-merge gate's question "may it release with no human step": the profile's `[release] auto` (`off` by default, `on-merge`, `daily`, `plan` or `batch(N)`), then the newest release record (a failed or pending one pauses it), then the due check. Turning it on is the owner's act, by a reviewed pull request to `factory.toml`. |
| `pipeline/live_sync.py` | `factory software release-sync [--tag vX.Y.Z] [--wait SECONDS] [--report]`: moves the live checkout (`release.live_checkout`, empty means off) to the release tag and reinstalls, or leaves a notice saying why not; `--report` only reads. |
| `stages/` | One page per delivery step, in order: 00 the front of the line (intake, the bet and the bug lane), 00 the project contract (what a project supplies), 01 precheck, 02 ship, 03 the pull request and its review, 04 rebase confirmation, 05 attest, 06 the merge wait, 07 release. Each is its step's contract (the command, what it reads, runs and writes, and when it stops), written from its script; `AGENTS.md` routes to the pages by what just happened, and `pipeline/test_stages.py` fails when a page and its script disagree. |
| `pipeline/profile.py`, `pipeline/profile.sh` | The profile loader. Every script reads the project's `factory.toml` from the reviewed commit of its own repository, never from a worktree; `profile.py template` prints the commented blank profile. |
| `pipeline/gates.py`, `pipeline/install_hooks.py` | The gate runner (`run --phase P`, with `--base SHA` for a git hook or a CI job: no home, no network) and the hook installer (`install_hooks.py WORKTREE --tip REF` writes commit-msg, pre-commit and pre-push stubs that call it; see the contract page, "Hooks and CI"). |
| `pipeline/install.sh` | Links each script into the folder the profile names (`~/.cache/software-factory` when none does), where the scripts find each other; `--project` makes a project's runtime home and its virtualenv, built from the profile's `[python]` table with `--require-hashes` (`stages/00-project-contract.md`, "The project's virtualenv"). |
| `pipeline/testdata/` | Two profiles: `blank-profile.toml`, the blank starting file, and `example-profile.toml`, a worked example (the profile of the stub harness's fixture project). |
| `pipeline/test_*.py` | Specs of the scripts and helpers on a stub harness (test_support.py): real `git` on temporary repositories and a stub `gh`, so nothing reaches GitHub, a model or a real home. |
| `signers/attest.py` | Signs review and execution records for a pull request (`attest.sh` in the pipeline calls it). |
| `signers/session_observation.py` | Observes agent-harness sessions before anything is signed; rejects an id present in two session files. |
| `signers/test_session_observation.py` | Specs for the observation; run with the virtualenv Python. |
| `runner/` | The signer's shared module (`common`), and `runner/admission/`: the publisher's transport, metadata, manifest, review signature, credentials, status and the rules in `runner/admission/reconcile/` (paths, globs, protected set, drift class, disposition, config, target) (project data from the profile, never in code). |
| `app_manifest_flow.py` | One-off flow that registers the GitHub App. |
| `.releaserc.json`, `package.json`, `package-lock.json`, `.github/workflows/`, `Makefile`, `VERSION`, `CHANGELOG.md` | The factory's own release: `ci.yml` (pull requests to `next`: the tests and the lint), `pr-body.yml` (the `PR body` check, which also runs when the body is edited), `ci-next.yml` (pushes to `next`) and `release.yml` (pushes to `main`, where semantic-release, installed by `npm ci` from the two package files that pin it and lock every package it pulls in, computes the version from conventional commits, pushes its commit with the repository secret `RELEASE_TOKEN` (the workflow's `GITHUB_TOKEN` while that secret is not set) and writes `VERSION` and `CHANGELOG.md`). `make check` runs both test commands; `make release` is the release tool, run by hand from the release worktree (`DRY_RUN=1` only prints, and any other value than empty, 0 or 1 is refused; `make release-restore RECORD=` restores a record's protection, closing a record still pending), and `release_gate.sh` runs the tool after a merge. |
| `factory.toml`, `admission-policy.json` | This repository's own profile, and its admission policy (`[admission] policy`: the evidence type and a plan layout; the project has no plans, so the layout matches nothing yet). `pipeline/test_admission_self.py` builds the gate's rules from both. |

## The profile

A project is known to the tool by two things of its own: its `factory.toml` (schema `factory-profile-v1`) at the
reviewed commit of its repository, and its runtime home, `.factory` beside the repository (mode 0700, ignored by
itself), whose `source.toml` names the commit or the `refs/remotes/<remote>/<branch>` the profile is read from.
The profile holds the repository slug and branches, the evidence folder and its references, the record types and
file names, the checks, the review texts, and where the scripts, the delivery's state, the scratch files and the
tools live. Nothing is defaulted; every key, what it must hold and which script reads it is in
[the project contract](stages/00-project-contract.md). `paths.keys` moves the keys out of the home to a folder of
mode 0700 outside every worktree; the signer and the services read them there.

The home's path holds neither whitespace nor `:` (the scripts pass it as one word and put its venv on `PATH`),
and `FACTORY_HOME` names another place for it only when that place is the working folder's own default home or
sits beside no repository: another project's home is refused, naming both repositories, so one project's keys
never sign for another.

To give a project its profile: copy `pipeline/testdata/blank-profile.toml` to the project's root as `factory.toml`
(the example beside it shows every table filled), merge it through the project's own review, then run
`pipeline/install.sh --project DIR --profile-ref refs/remotes/origin/<integration branch>`. Without a profile a
script stops with the loader's refusal (exit 4) and names the fix.

## Not in this repository

A project's runtime home (its keys, `config.json`, `trusted-src/`, `state/` and the App's credentials), `server.log`,
`node_modules/` (what the release job's `npm ci` installs), the virtualenvs and the `backup-*` directories stay on
the machine and are ignored by the allowlist `.gitignore`.
Check `git status` shows nothing else before every commit.

## Installing the pipeline

```sh
pipeline/install.sh          # idempotent; refuses to overwrite a file that differs from the repo copy
pipeline/install.sh --force  # replaces a differing file with the link; no copy is kept
pipeline/factory.sh software install --force  # the `factory` command, the prompt and the skill, from this checkout
pipeline/publisher_install.py --release vX.Y.Z --commit SHA --go  # the publisher's service home (owner only)
```

Install only from the live checkout, never from another worktree. That is the checkout named by the profile's
`release.live_checkout`: here the `live` worktree of the bare repository, `~/Projects/software-factory.git/live`.
`install.sh` accepts that one linked worktree and refuses every other, such as a `wt-*` feature worktree;
`factory software install` applies the same rule. The live checkout carries no local edits: land every change by pull
request, then let the release move it, for the factory and for the publisher alike. The commands above run as written,
from that checkout; each script is executable.

The scripts are linked into the folder the project's profile names (`paths.links`), or `~/.cache/software-factory`
when no profile names one. A folder the scripts were linked into before the tool was renamed is moved to that
default once, and a link is left at its old path. The per-PR state files, logs and one-off `ship-<name>.sh` wrappers
in that folder stay local and are not versioned.

## Putting a project under merge admission

Owner only, once the project's profile names an `[admission] policy` and its home holds its keys and `config.json`
(agents are denied the credential files this reads):

1. `pipeline/admission_onboard.py --worktree DIR --token-from PROJECT` prints the App's install link; add the
   project's repository to the App's installation on GitHub.
2. The same command with `--go`, under the home's `venv/bin/python`: it writes the project's publisher config in
   shadow mode, re-renders the publisher's unit so it binds the project's evidence root, and pins the policy.
3. `--check` (safe for an agent: it reads no credential, service config or home) lists each gap, one line each, with
   the exact command for an owner gap; exit 0 when none is left. `services.publisher` must name
   `software-factory-publisher.service`, and the commit policy is read from the project's own repository.
4. Once a pull request shows the shadow status, `--live --go` sets the project's mode to live and restarts the unit
   (refused until the bot's shadow status is seen on a pull request head), then `--require --go` makes one PATCH of
   the integration branch's required checks to `checks.required` plus the admission context and result, keeping
   `strict` and the checks' app ids, and prints before and after (refused unless live; run twice it changes nothing).

The monitor behind that check accepts a trusted status on the live or the shadow context, so going live needs no CI edit.
The project's "Merge Admission Result" check is one composite action (a reusable workflow would name the check
"<caller job> / <called job>"): copy the job in `templates/merge-admission-result-caller.yml` into its pull-request
workflow and pin the action by a released tag's full commit SHA.

## Tests

```sh
python3 -B -m unittest discover -s signers -p 'test_*.py'
python3 -B -m unittest discover -s pipeline -p 'test_*.py'
python3 -B -m unittest discover -s runner/admission -t . -p 'test_*.py'
```

For local runs, `make fast` (`pipeline/run_tests.py`; `JOBS=N`, `ALL=1`) runs the same suites with each pipeline spec
file in its own process, four at a time, and leaves out `test_check_differential.py` (about two minutes) unless
`pipeline/checks/`, `pipeline/profile.py` or the specs it uses changed against `origin/next`. PR CI (`ci.yml`) and
the push and release workflows (`ci-next.yml`, `release.yml`) run them through
`python3 -B pipeline/run_tests.py --jobs 4 --all`; `make check` runs the three commands above.
`pipeline/run_tests.py` lists the specs in `workflow/tools` on every pipeline run.
Run them as written: `python3 -m unittest pipeline.<module>` from the repository root resolves `profile` to the standard
library's module rather than `pipeline/profile.py` and finds no `test_support`, so the specs that import the tool's
modules by name error; `discover -s pipeline` puts the directory first on the path, where both are found.

The pipeline specs need git, bash, Python 3.14 and PyYAML for the system `python3` (two specs run `pi-review.sh`),
and nothing else: `gh`, `make`, `go`, `npm`, `systemctl` and the linter are stubs. `pipeline/test_blank_profile.py`
seals every run of a script with the kernel's Landlock (the syscall numbers are those of x86_64, aarch64 and riscv):
a kernel without it fails the test closed, nothing is skipped, and the CI runner has it. The signer specs that pin
record bytes import a project's real signature module: without `SOFTWARE_FACTORY_TRUSTED_SRC` (or a `trusted-src/`
beside the tool) four modules skip, naming the variable.
