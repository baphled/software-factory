# Documentation rules

These are the rules for the pages in this tree. Each rule names the check that holds it, or says "no check yet".
This page is the project's own to edit, like the [README](README.md): the tree command never replaces it.
For the records the pipeline makes, see [the records page](RECORDS.md).

## Scope

The rules cover the Markdown pages a person writes in this tree and in the store's `jobs` folder beside it: plans,
research notes, notes, reports and job files. They do not cover templates, machine-made records (`*.json`), files
that are not Markdown, `PLAN-INDEX.md` or the delivery work folder (`Metadata/attempts/SLUG/work`), whose files are
made by scripts and reviewers.

## The kinds

| Kind | Where | What the rule asks |
|---|---|---|
| plan | `Knowledge/Plans/PLAN-*.md` | the front matter is valid one-line YAML; every other rule is the validator's |
| research note | `Knowledge/Research/*.md` | the front matter and status as `pipeline/checks/research.py` has them; this page restates nothing |
| note | the folder `evidence.notes` names, only when that key is set (for example `Knowledge/Notes/*.md`) | front matter keys `status` and `created`; `status` is `draft` or `final`; width, ISO dates, file name, relative links |
| report | the folder `evidence.reports` names, only when that key is set (for example `Knowledge/Reports/*.md`) | the same as a note |
| job file | `jobs/*/*.md`, in the store's `jobs` folder beside this tree | no front matter is required; width, a date in figures is a valid `YYYY-MM-DD` date, and the file name rule (the fixed names `decide.md`, `change.md`, `check.md`, `landed.md`, `claim.md`, `scout-*`, `plan-*` pass) |
| delivery work file | `Metadata/attempts/*/work/*` | nothing: the folder is skipped whole, its logs included |
| skipped | templates, machine-made records (`*.json`), files that are not Markdown, `PLAN-INDEX.md` | nothing |

A tree has no default folder for notes or for reports. The note row applies only when `evidence.notes` is set,
and the report row only when `evidence.reports` is set; the rule then covers the folder the key names. With a key
unset, the rule covers no page of that kind. No check reads either folder yet: today only a plan and a research
note have a check.

## The rules

| Rule | What it says | The check that holds it |
|---|---|---|
| Front matter | A plan has valid one-line YAML front matter. A research note has the keys its template shows. A note and a report have `status` and `created`. A job file has none. | plan: the plan validator. Research note: the research gate. Note, report: no check yet |
| Status words | See the status words below. | plan: the plan validator. Research note: the research gate. Note, report: no check yet |
| Dates | Write a date in figures as `YYYY-MM-DD`. | plan: the plan validator reads `created`. Research note: the research gate. Every other kind: no check yet |
| File names | See the file name rule below. | job and attempt folder names: the plain-name check (`plan_labels.py --name`), where the profile sets `checks.label_kinds`. Every other name: no check yet |
| Width | Wrap a line at 120 columns. A table row, a fenced block and one long word are exempt. Never reflow a paragraph that holds list items or table rows. | the docs precheck reads staged repository files only; for this tree: no check yet |
| Links | Link to another page by a relative path that resolves. Use no wikilink. | no check yet |
| Plain names | Name work by what it does, in words. Write no bare packet, requirement or plan code and no bare severity code. | plan: the plan label check. Every other kind: no check yet |
| Store first | Research, briefs, findings, review outputs and notes are written into this tree before they are used, and never to a scratch folder. | no check yet |

## Status words

Only the words this repository owns:

| Kind | Words |
|---|---|
| plan | `draft`, `review-candidate` |
| research note | `draft`, `final` |
| note | `draft`, `final` |
| report | `draft`, `final` |

Job status words belong to the job tools of a workspace, which are outside this repository. This page lists none
of them.

## File names

A plan is `PLAN-ID-rN-slug.md` (the project's plan id, the revision, a slug). A job or attempt folder is an
optional `YYYY-MM-DD-` date, then a kind word and two or more plain words (`fix-slug-never-guessed`); the
profile's `checks.label_kinds` lists the kind words.
Every other name is lowercase letters and digits in words joined by hyphens, then its extension. Templates are exempt.
No check reads a plan's or a file's name yet.

## Style

Use one `#` title per page. Use a table for a lookup, a numbered list for steps and bullets for a set. Write plain
sentences and active verbs. Prose style is advice, and no check holds it.
