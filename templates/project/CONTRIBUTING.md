# Contributing to {name}

## Branches

- `main`: released. `next`: integration. Both are protected; nobody commits to them.
- Work in a worktree off `next`: `git -C <bare> worktree add -b feat/<slug> wt-<slug> origin/next`.
- Name branches `feat/<slug>`, `fix/<slug>`, `docs/<slug>` or `chore/<slug>`.

## Commits and pull requests

- Conventional subjects: `type(scope): subject`.
- Open a pull request into `next`; keep it small and tested. Required checks are listed in `factory.toml`.
- A release is cut with `make release`, which merges `next` into `main`. Never tag or edit the changelog by hand.
