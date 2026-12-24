---
schema: software-factory-plan-v2
id: {plan}
revision: r1
status: draft
created: {created}
author: a script wrote this plan from a bug's fields; it is not approved
scope: {title}
base: {base}
supersedes: none
adrs: none
---

# {plan} — {label}: {title}

A found bug as a one-packet plan. A script filled this text from the bug's fields; the reviews judge whether it is
a bug at all, by the three conditions of section 6.

## 1. Objective

The promise written down in `{promise_path}` holds again: {promise_words}

Nothing else the factory promises changes.

## 2. Scope and exclusions

One bug, one packet, the paths in its block. Left out: every other promise of the factory.

## 3. Discovery and evidence

- Found by {finding}; the base commit is `{base}`.
- Today: {fails}
- The command `{command}` gave exit code {exit} at the base.
- The fix may change: {bounds}

## 4. Requirements

| ID | What must hold | Sources |
|---|---|---|
| {requirement} | {label}: {title} | job {job} |

## 5. Decisions and assumptions

- The fix is one packet, because the promise is one and the change that restores it is small.
- `python3 -I pipeline/fix_plan.py` judged every field, and ran the validator and the label check of
  `pipeline/plan_lint.py` on this text, before it printed it; it wrote no file and ran no command.
- Assumption: the plan id and the packet id are free. The author picked them by a grep of the plans folder; a clash
  shows at install.

## 6. Architecture and contracts

What makes this work a bug: all three conditions hold, or it is not one.

1. A promise is written down on the base: a line of a stage page, the README, a script's docstring or usage line, an
   accepted ADR, or the name of a spec's case. Section 1 quotes it with its path.
2. The factory breaks it today. One command, run on the base, shows it by its exit code; section 3 holds both.
3. The fix restores the promise and changes none: no verb, option, profile key, record field, exit code or printed line
   that another script reads is added, removed or given a new meaning.

Work that changes what the factory promises, or has no written promise, is not a bug: it takes a full plan.
Two promises that disagree need the owner's choice first.

The change is the smallest that makes the failing case green and keeps every other spec green.

## 7. Quality and acceptance targets

The failing case is green after the fix and red without it, and every spec that passed at the base passes after it.

## 8. Dependencies and sequencing

One packet, with no dependency. It lands on the integration branch through the merge queue like any delivery.

## 9. Delivery packets

### {packet} — {label}: {title}

The one packet of this plan: the fix, with its failing case as the oracle.
- **Kind:** implementation
- **Readiness:** candidate: ready to start once the plan is reviewed
- **Outcome:** The promise of section 1 holds again, and the failing case is green.
- **Owner:** The role that implements the fix. Reviewer: a different session.
- **Requirements:** {label} ({requirement})
- **Dependencies:** none
- **Inputs:** Sections 1, 3 and 6 of this plan; the promise written down in `{promise_path}`; the spec `{spec}`.
- **Allowed paths:** {paths_text}
- **Steps:** 1. See the case `{case}` of `{spec}` fail at the base. 2. Change only the allowed paths until it passes.
  3. Run the checks the profile requires. 4. Deliver with `pipeline/ship.sh`.
- **Contract and failure behaviour:** Condition 3 of section 6 holds, and nothing outside the allowed paths changes.
  Doc impact: none, or a comment inside the fixed code; never a page, comment or message that states what the
  factory promises.
- **Test oracle:** `{spec}`, the case `{case}`, red at the base and green after the fix.
  Edge cases: {negatives}
- **Required checks:** The failing case, then the checks the profile requires.
- **Evidence:** The command of section 3 at the base and after the fix; the spec red, then green.
- **Budget:** 1–2 agent-hours; one pull request, at most {count} paths, at most {lines} added and deleted lines
- **Stop and rollback:** Stop if the fix needs a path outside the block or more lines than the budget; section 6 says
  what is no bug and what happens to it. Rollback: revert the pull request.
```json
{block}
```

## 10. Verification and quality gates

- `python3 -I pipeline/plan_lint.py` passes on this file.
- The command of section 3 gives another exit code after the fix than the one it gave at the base.
- The failing case and the checks the profile requires pass.

## 11. Risks and recovery

The fix may need more than the budget allows, or the promise may be read two ways. Then the pull request is reverted,
and section 6 says what the work is then.

## 12. Admission and closeout

The route, as every plan takes it: the author runs the plan lint on this file; a plan-review turn makes the
whole-plan review; a packet review reads the packet and runs its oracle at the base; a signer turn approves the
packet through `pipeline/approve.sh`, the signed install. The plan closes when the packet's pull request merges
through the merge queue.
