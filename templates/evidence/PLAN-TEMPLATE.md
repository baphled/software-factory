---
schema: software-factory-plan-v2
id: {plan id}
revision: r1
status: draft
created: 2026-12-24
author: the planner session that wrote this plan
scope: one line naming what the plan changes
base: the commit of the repository the plan was written against
supersedes: none
adrs: none
---

# {plan id} — feature-sample-plan: say in one line what the plan delivers

Two to ten lines: why the plan exists, what it changes and what it leaves alone. Fill in the id above first.

## 1. Objective

What must be true when the plan is done.

### Pitch

The plan lint checks a pitch only when the profile's method names `pitch_fields`; a project keeps the fields it names.
- **Problem.** The need, and who has it.
- **Appetite.** The most added and deleted lines, set before the design.
- **Paths and turns.** The most paths, and the most agent turns.
- **Solution sketch.** The parts, and how they meet.
- **Rabbit holes.** Each risk seen, and how it is avoided.
- **Oracle.** One passing case and one failing case.
- **No-gos.** What the work will not do.

## 2. Scope and exclusions

What the plan covers, and what it does not.

## 3. Discovery and evidence

What was read or measured, and where.

## 4. Requirements

| ID | What must hold | Sources | Packets |
|---|---|---|---|
| REQ-AB-01 | feature-sample-rule: one behaviour that must hold | where the need came from | feature-sample-packet (AB1) |

## 5. Decisions and assumptions

Each choice made, with the reason, and each assumption.

## 6. Architecture and contracts

The shape of the change and the interfaces it keeps.

## 7. Quality and acceptance targets

How the work is judged done.

## 8. Dependencies and sequencing

What must land first, and the order of the packets.

## 9. Delivery packets

### AB1 — feature-sample-packet: one change that ships as one pull request

One or two lines of plain text before the fields.
- **Kind:** implementation
- **Readiness:** candidate: ready to start once the plan is approved
- **Outcome:** What exists when the packet is done.
- **Owner:** The role that does the work. Reviewer: a different session.
- **Requirements:** feature-sample-rule (REQ-AB-01)
- **Dependencies:** none
- **Inputs:** The files and pages to read first.
- **Allowed paths:** `path/to/file`
- **Steps:** 1. Write the spec and see it fail. 2. Make it pass. 3. Run the checks.
- **Contract and failure behaviour:** What the change promises, and what happens on bad input.
  Doc impact: the pages, comments and messages the change touches, or none.
- **Test oracle:** The cases that prove it, the negative cases included.
  Edge cases: the empty, missing and boundary inputs and what each does, or none.
  Guards: `path/to/test_file.py::ATest.test_case`, a case green on the base by design (drop the line if none).
- **Required checks:** The checks that must pass.
- **Evidence:** What the reviewer is shown.
- **Budget:** 1–2 agent-hours; one pull request, 1 path, at most 100 added and deleted lines
- **Stop and rollback:** When to stop, and how to undo the change.
```json
{"allowed_paths": ["path/to/file"], "protected_paths": [], "deliverables_new": [], "watched": [], "depends_on": []}
```

## 10. Verification and quality gates

The gates the whole plan passes.

## 11. Risks and recovery

What can go wrong, and the way back.

## 12. Admission and closeout

How the plan is approved, and what closes it.
