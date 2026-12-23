# {name}

Entry file for every agent (Claude Code, Pi, OpenCode, Gemini, others). Read it first.

## Before any work

- Never work in the bare directory (`{name}.git`) or on `main` or `next`: they are checkouts that others read.
- Make a worktree first, from the bare directory, then work only in it:
  `{fetch}git -C <bare> worktree add -b <type>/<slug> wt-<slug> {base}`
  (`<type>` is a conventional type: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`).

## Gitflow

- `main` holds what is released; `next` is integration; every branch starts from `{base}`, never from `main`.
- Never commit to `main` or `next`. Changes reach `next` by pull request; a release is `make release`, nothing by hand.
- Never edit `CHANGELOG.md` or `VERSION`, never tag by hand, never merge `main` into `next`.
- Commit subjects are conventional (`type(scope): subject`).
- Plans, packets, jobs and branches carry a kind word and a plain name; the factory checks this unless a reviewed
  profile pull request sets `checks.plain_names = "off"`.

## Where the rules are

| Need | Read |
|---|---|
| How to contribute, branch and commit | `CONTRIBUTING.md` |
| What the delivery tool checks, and the commands it runs | `factory.toml` |
| Build, test and lint commands | `Makefile` |
| A decision already made, or to be recorded | `docs/adr/README.md`: an accepted ADR is never edited |
| Plans, records and notes | the evidence tree: `{tree}/` in the store (`evidence.root`); start at its `README.md` |
