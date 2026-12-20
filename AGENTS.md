# Software factory

The generic delivery tool: pipeline scripts that take a reviewed change to merge, the signer that attests reviews,
and the tests and installer for both. Any project can use it: a project's identity is its own `factory.toml` and
its runtime home (`README.md`, "The profile"), and no file here names one.

## Where the work is recorded

This tool's plan, its stage contracts and one folder per change live outside the repository, on this workstation:
`~/Dropbox/software-factory/`. Start there: read its `AGENTS.md`, then run `python3 -I _tools/status.py` in it.
Every change here is one job there, made and checked by the stages in [workflow/CONTEXT.md](workflow/CONTEXT.md).

## Route by what just happened

| If | Read |
|---|---|
| a delivery is to start, or where one stands | `pipeline/new-delivery.sh SLUG` copies its glue files from `templates/`; `python3 -I pipeline/delivery_status.py [--all]` says its stage and next command |
| a change sits uncommitted in a worktree | the decide named a packet: [00 plan approval](stages/00-plan-approval.md), "This repository" first (`pipeline/new_packet.py`, the plan-review turn, `pipeline/approve.sh`); then [01 precheck](stages/01-precheck.md), then [02 ship](stages/02-ship.md); `next` red: its repair variable |
| the branch is pushed; its pull request, review or a reviewer or planner turn (`pi-review.sh --turn`) is to run | [03 the pull request and its review](stages/03-open-pr.md) |
| `next` moved under an approved pull request | [04 rebase confirmation](stages/04-rebase-confirm.md) |
| the review said APPROVE | [05 attest](stages/05-attest.md) |
| the merge wait stopped (exit 2 to 6) | [06 wait for the merge](stages/06-wait-merge.md) |
| a delivery merged, or a release is due | [07 release](stages/07-release.md) |

## Reference by task

| Task | Read |
|---|---|
| A project is to be made (`pipeline/new-project.sh`), is new to the factory, a profile key or a command it supplies is to change, or its hooks or CI jobs are to call the factory's gates ("Hooks and CI"; `pipeline/install_hooks.py`) | [00 project contract](stages/00-project-contract.md) first (every key, who reads it, the known gaps); then `README.md`, "The profile" and "Installing the pipeline"; `pipeline/profile.py`, its docstring |
| What a pipeline step does, or changing its script | its page under `stages/`; then the script's header line and the script; for a change, its test beside it (`pipeline/test_*.py`) first |
| Naming a plan, packet, requirement, job or branch; the signer, or approving a plan's work item | [00 plan approval](stages/00-plan-approval.md) ("Plain labels" first); then `signers/attest.py`, its docstring |
| Releasing | `make release`: [07 release](stages/07-release.md) first, then `pipeline/release_cli.py`, its docstring; the rules below |
| Model lanes and rate limits | the `provider-lanes` skill |

## The rules

- Several deliveries may run at once. They land only through the merge queue (`pipeline/merge_queue.py`,
  `specs/merge-queue/README.md`), in arrival order, and nothing lands without a passing check recorded in the job
  folder. The queue orders merges only once its qualification record exists: without it the queue refuses a second
  entry, and deliveries wait unqueued, as before.
- Changes reach `next` by pull request only; a release is `make release` alone, which merges `next` into `main`.
- A stage's check is its exit code and the line it prints, not a `check.md`: a script has no one to write the file, and
  an exit code cannot be edited afterwards. This breaks ICM invariant 6 on purpose.
- An accepted ADR (`docs/adr/`) changes only by a new, superseding ADR.
- Never edit `CHANGELOG.md` or `VERSION` (the release bot writes them), never tag by hand, never merge `main` into `next`.
