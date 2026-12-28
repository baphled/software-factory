---
name: software-factory
description: Load and drive the software factory. Use for "factory software ...", "resume the factory" or pipeline work.
---

Run the command, then read only what it names.
The verb is what follows `factory software`: `/factory VERB` takes the verb alone, and a leading `software` is dropped
(`factory software software VERB` also works, but never write it).

| User says | Run | Then |
|---|---|---|
| `factory software resume` (or "resume", "pick up where we left off") | `factory software resume` | Read the three files it lists, in order. If `ask: yes` and a `question:` line is printed, ask it once, and write nothing until the owner says yes (`FACTORY_SETUP=owner-session` prints `ask: no`). Say each job's and delivery's stage and its next command. Then run `factory software next` and carry on with the packet it prints. |
| `factory software detect` | same | Read-only: report the `project:` state and next command. |
| `factory software init --defaults FILE` | same, only after the owner says yes | Writes `factory.toml`, uncommitted, from reviewed defaults; never commit it yourself. |
| `factory software status [--all]` | same | Report the stage and next command per delivery. |
| `factory software next [PLAN_FILE]` | same | Read-only: prints the next ready packet, its command and what blocks the rest. Run it after each packet and on every restart, then carry on with the packet it prints; it never runs the command for you. |
| `factory software index` | same | Read-only: prints the rows of the project's plan index, one JSON object per plan (`--format md` for a table). Read a plan index this way, never by opening the page. |
| `factory software jobs` | same | Report each planned job's state. |
| `factory software delivery SLUG [WT]` | same | Run from the delivery's worktree (the profile is read from there); it copies the four glue files, refuses to overwrite. |
| `factory software project ...` | same | Arguments go to `new-project.sh`; read `stages/00-project-contract.md` first. |
| `factory software check` | same | Run the factory's own tests; quote the output before claiming green. |
| `factory software release-due [--json]` | same | Read-only: say whether a release is due, with the reasons. Never set `release.auto`; only the owner does. |
| `factory software triage --bet` | same | Run after `resume` and after each new intake item: it bets the items a settled decision covers. Report only the owner lines. |
| `factory software release-sync [--report]` | same, only when the owner asks | Moves the live checkout to the release tag and reinstalls; off while `release.live_checkout` is empty. `--report` only reads. |
| `factory software install` | same | Links the command and every bundled Pi file (`templates/pi/bundle.json`: this skill, the `/factory` prompt, the signer agent) under `$HOME`. Run from the live checkout. Refuses a file that differs from the source (naming its `git status` line), writing nothing; `--force` replaces it. A file with the source's bytes becomes the link, tracked or not. |
| `factory software bundle [--check]` | same | Read-only: one line per bundled file and runtime (`linked`, `same`, `differs <sha12>`, `missing`, `no runtime`), then the external entries. `--check` exits 1 on `differs` or `missing`. |
| `factory software export DIR [--runtime R] [--force]` | same | Copies R's bundled files (default `pi`; `codex`: skills only) into DIR in the runtime's layout, with a filtered `bundle.json` and a `SHA256SUMS`. Writes only DIR; refuses a DIR inside or holding a runtime home or the checkout, a link on the way in, a differing file without `--force` and a folder or fifo at a destination. |

Rules:
- `factory` is `~/.local/bin/factory`, made by `pipeline/factory.sh software install` from a checkout.
  If it is missing, run that from the live checkout.
- Run it from the worktree the work belongs to; the profile is read from there.
- The repo's `AGENTS.md` wins over this skill.
  Delivery rules still apply: no hand commits, no hand-signing, no edits to `CHANGELOG.md` or `VERSION`.
