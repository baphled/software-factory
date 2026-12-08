# Software factory

The generic delivery tool: pipeline scripts that take a reviewed change to merge, the signer that attests reviews,
and the tests and installer for both. Any project can use it: a project's identity is its own `factory.toml` and
its runtime home (`README.md`, "The profile"), and no file here names one.

## Where the work is recorded

This tool's plan, its stage contracts and one folder per change live outside the repository, on this workstation:
`~/Dropbox/software-factory/`. Start there: read its `AGENTS.md`, then run `python3 -I _tools/status.py` in it.
Every change here is one job in that workspace, made and checked by the stages it names.

## Route by task

| Task | Read |
|---|---|
| What a pipeline step does | the script's header line under `pipeline/`, then the script |
| Installing the scripts, giving a project its profile | `README.md`, "The profile" and "Installing the pipeline"; `pipeline/profile.py`, its docstring |
| Changing a script | its test beside it (`pipeline/test_*.py`); the test first |
| The signer | `signers/attest.py`, its docstring |
| Releasing | `make release`, run by hand from the release worktree: the `release` comment in `Makefile`, then `pipeline/release_cli.py`, its docstring; the rules below |
| Model lanes and rate limits | the `provider-lanes` skill |

## The rules

- Nothing lands here while a delivery is running, and nothing lands without a passing check recorded in the job folder.
- Changes reach `next` by pull request only; a release is `make release` alone, which merges `next` into `main`.
- Never edit `CHANGELOG.md` or `VERSION` (the release bot writes them), never tag by hand, never merge `main` into `next`.
