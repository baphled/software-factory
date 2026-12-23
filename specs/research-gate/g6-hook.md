# The plan validator's research hook (G6, with G5)

Status: specified, not installed. No plan validator source changes with this page. The research gate stays
non-blocking (`blocking = false` in `factory.toml`). Installing the hook and making the gate blocking are the
coordinator's follow-up.

## What the hook does

A plan that rests on a research note names the note and the sha256 of its bytes:
`Knowledge/Research/NAME.md sha256:<64 hex>`. The plan validator refuses the plan when that note is not the one that
was cited, is not final, or has no independent review.

## Where it goes

In `pipeline/validate_plan.py`, at the end of `check()`: after the `AS_WRITTEN` return and after the structure checks.

The validator runs as a pinned, standalone copy, on a temporary copy of the plan's bytes (`python3 -I -B`, see
`signers/plan_approval.py`, `admit_plan`). It cannot find the store from the plan's path, and it must not import
`pipeline/checks/research.py`, because imported code is outside the pin. So:

- The source gets `RESEARCH = None`. `pipeline/plans_install.py` writes into the installed copy
  `(tree, research, attempts)` from the profile's `evidence` table, as it writes `PLAN`, `PACKET` and `SECTION`.
  `RESEARCH` stays `None` when `evidence.research` is unset, and then the hook does nothing.
- The hook holds its own copy of `cite_problems` and `review_problems`, standard library only. A spec runs both
  copies on the same cases and requires the same verdicts, apart from the one difference under "What is a citation".

## What it reads

- The plan text it was given.
- For each citation, `<tree>/<research>/NAME.md`.
- For each cited note, `<tree>/<attempts>/NAME/research-review.md`.

It reads no repository, no network and no other file. A plan with no citation passes even when the store is absent.

## What is a citation

A mention of `<research>/NAME.md` in the plan text is a citation when either is true:

- `sha256:<64 hex>` follows it, or
- `NAME.md` is a note that exists in the research folder (not `README.md`, not `*-template.md`).

Any other mention is a plain path and is not judged. This differs from `research.py --cites`, which refuses every
mention without a digest. The difference is needed: plans name notes that a packet is still to write. On 2026-12-23
the strict rule reported problems for plans SF-020 (all six revisions, including the approved one), SF-028 and SF-041.

## What it refuses

One line on stderr and exit 1, as for every validator refusal:

| Case | Rule |
|---|---|
| An existing note is mentioned with no `sha256:` | G6 |
| The cited note is missing, a link, or outside the research folder | G6 |
| The note's bytes do not hash to the digest | G6 |
| The note's `status` is not `final` | G6 |
| `research-review.md` is missing, a link, or not a regular file | G5 |
| Its first line is not `ACCEPT` or `APPROVE` (`VERDICT:` may precede it) | G5 |
| It has no `reviewer:` line, or the reviewer is the note's `author` | G5 |
| It does not name the note's sha256 | G5 |

G5 is a check of the review's text. It does not attest who wrote it. A signed reviewer identity, as plan approvals
have, is a later decision.

## How plan approval keeps working

- A plan that cites nothing is judged exactly as before.
- A plan listed in `AS_WRITTEN` returns before the hook, so plans accepted as written are not judged again.
- Installed plans are not rewritten. A plan's bytes never change.
- A revision that mentions a note which now exists adds the note's `sha256:` and needs its review. If the note is
  still a draft, finish it or remove the mention.
- A cited note that changes after the install makes the validator refuse the plan at the next packet approval. This
  is intended. Restore the reviewed bytes, or write a plan revision that cites the new bytes.
- Before the pin moves, run the new validator, as it would be installed, over the plan bytes of every packet that
  still waits for approval. Any refusal stops the install.

## The pin change

The validator's sha256 is pinned in `PLAN-INDEX.md`, and the signer refuses a validator that differs from the pin.
The hook changes those bytes, so it takes effect only in this order:

1. The change to `pipeline/validate_plan.py` and `pipeline/plans_install.py` merges through the admission gate, in a
   job of its own.
2. A signer turn runs `plans_install.py --ack-validator` from the reviewed commit. This installs the validator and
   moves the pin.
3. An approval that started under the old pin is run again.

To go back, revert the change through the same gate and install it with `--ack-validator` again.

## One real note through the gate

Run on 2026-12-23, with the gate at this change. All four notes in the store are drafts.

| Run | Result |
|---|---|
| `python3 -I pipeline/checks/research.py --base 3ec3dee210f2b266ae219a171d1d156d03f7a6da --worktree .` | `{"notes": 4}`, exit 0 |
| `python3 -I pipeline/checks/research.py --file /home/baphled/Dropbox/software-factory/evidence/Knowledge/Research/RES-2026-12-23-plan-32-revision-churn.md --worktree .` | `{"notes": 1}`, exit 0 |
| The same note, `status: final` in a temporary copy | one G3 problem, line 12, exit 1 |

Line 12 is the note's "Terms" paragraph. It holds figures (a date and a bit count) and names no source. A draft is
checked for its front matter only, so the note passes as it stands.
