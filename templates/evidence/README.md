# Where things live

This folder is a project's tree in the evidence store: the folder outside the repository that the profile's
`evidence.root` names. The tree is `<evidence.root>/<evidence.tree>/`. The folder names below are the ones a new
project gets; the profile key beside each holds the real name, and a folder whose key is empty is not made.
`evidence_tree.py` makes the tree and, with `--check`, lists what is missing. It never replaces a file, so this
page and each template in the tree are the project's own to edit.

## What each folder holds

| Folder | Profile key | Holds |
|---|---|---|
| `docs/adr`, in the repository | `adr.dir` | `NNNN-title.md`, `template.md`, `README.md` (the decision log) |
| `Knowledge/Plans` | `evidence.plans` | one file per plan revision |
| `Knowledge/Research` | `evidence.research` | research notes; `research-template.md` (front matter, findings with evidence, questions, ran and inferred) |
| `Knowledge/Notes` | `evidence.notes` | curated notes |
| `Reports` | `evidence.reports` | audits and swarm reviews a person reads |
| `Metadata/attempts` | `evidence.attempts` | one folder per delivery; a plan's two reviews (below) |

At the top of the tree, beside this page, sit the templates and two pages: `PLAN-TEMPLATE.md`,
`PLAN-REVIEW-TEMPLATE.md`, `DEVILS-ADVOCATE-TEMPLATE.md` and `NOTE-TEMPLATE.md`; `RECORDS.md`, the keys of each
machine-made record; and the [documentation rules](documentation-rules.md), the rules for pages written here.

## Who writes it and who checks it

| Folder | Written by | Checked by |
|---|---|---|
| `docs/adr` | pull requests | the ADR gate (`checks/adr.py`), before a push, and in CI where a job runs it |
| `Knowledge/Plans` | the planner | the plan validator (`evidence.plan_validator`); the signer |
| `Knowledge/Research` | a researcher | the research gate (`checks/research.py`: front matter, evidence that resolves at the note's base, every question answered; a plan or ADR that cites a note pins its sha256) |
| `Knowledge/Notes` | by hand | nothing yet |
| `Reports` | anyone | nothing |
| `Metadata/attempts` | the pipeline, the reviewer, the advocate | the signer, the merge gate |

A plan's `plan-review.md` and `devils-advocate.md` sit in `Metadata/attempts/<plan file stem>/`, the stem being
the plan's file name without `.md`.

Decisions (ADRs) are the one record kept in the repository: a pull request changes them, and the gate freezes an
accepted one. Everything else is here, outside git and outside CI.
