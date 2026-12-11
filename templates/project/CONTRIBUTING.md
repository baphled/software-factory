# Contributing to {name}

## Branches

- `main`: released. `next`: integration. Both are protected; nobody commits to them.
- Work in a worktree, and start every branch from `{base}`, never from `main` (`main` only receives the release merge):
  `{fetch}git -C <bare> worktree add -b <type>/<slug> wt-<slug> {base}` (`<type>` is a conventional type, such as `feat` or `fix`).
- Name branches `feat/<slug>`, `fix/<slug>`, `docs/<slug>` or `chore/<slug>`.

## Commits and pull requests

- Conventional subjects: `type(scope): subject`.
- Open a pull request into `next`; keep it small and tested. Required checks are listed in `factory.toml`.
- A release is cut with `make release`, which merges `next` into `main`. Never tag or edit the changelog by hand.
