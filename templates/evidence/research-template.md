---
id: RES-<date>-<slug>
question: the one question this note answers
decision: the decision this note feeds
base: <40-hex commit the work read>
author: who wrote it
created: YYYY-MM-DD
status: draft
---
# RES-<date>-<slug>: title

Set `status: final` only when every question below is answered and every finding has evidence.
`pipeline/checks/research.py` judges a note: a draft needs its front matter; a final note needs all of this.

## Findings

One `###` heading per finding. Each carries one or more `Evidence:` lines of one allowed kind:

- `Evidence: `path/file.py:120-130`` : a line or range at `base` (resolved with `git show base:path`)
- `Evidence: PR #123` or `Evidence: issue #45`
- `Evidence: command`, then a fenced block: a `$ command` line, then its output

### F1 a claim in one line

What was found, in a sentence or two.
Evidence: command
```
$ git -C repo grep -n pattern -- path
path:12:the matching line
```

## Questions

Every question is answered, or marked `unanswered: <reason>`.

| id | question | answer |
|---|---|---|
| Q1 | the first question | the answer, with the finding that supports it (F1) |
| Q2 | a second question | unanswered: why it could not be answered |

## Ran

What was run or read, with the command or file: measurements and facts.

## Inferred

What is reasoning, not observation: say so here, not in the findings.
