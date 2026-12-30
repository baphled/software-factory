verdict: ACCEPT or REVISE
# Plan review: {plan id}

Reviewer session: {session id}. Plan revision read: {40-hex commit or plan file digest}. Date: YYYY-MM-DD.

One paragraph: what the plan sets out to do, and the main reason for the verdict above.

## Checked

- Each packet has an outcome, allowed paths, a test oracle and a budget.
- Each requirement is covered by a packet, and each packet by a check.
- Dependencies between packets are real and have no cycle.

## Weakens or strengthens

One line per path of the scope, each of the form
`- <path>: <word>: <what>; checked: <the code read or command run>[; reason: <the plan's stated reason>]`.
The word is `weakens`, `strengthens`, `both` or `neither`. A `weakens` or `both` with no reason is a finding of
severity (P1).

WEAKENS/STRENGTHENS:
- {path}: {word}: {what changes}; checked: {the code read or command run}; reason: {the plan's reason, if it weakens}

## Findings

One row per finding. Severity is `P0` to `P3`, as the signer reads it.
An unresolved `P0`, `P1` or `P2` makes the verdict REVISE.

| # | Severity | Finding | Where | Suggested change |
|---|----------|---------|-------|------------------|
| 1 | P3 | what is wrong, in one line | section or packet id | the smallest fix |
