# Documentation rules

These are the rules for the pages in this tree. Each rule names the check that holds it, or says "no check yet".
This page is the project's own to edit, like the [README](README.md): the tree command never replaces it.
For the records the pipeline makes, see [the records page](RECORDS.md).

## Scope

The rules cover the Markdown pages a person writes in this tree and in the store's `jobs` folder beside it: plans,
research notes, notes, reports and job files. They do not cover templates, files that are not Markdown, `PLAN-INDEX.md`
or the delivery work folder (`Metadata/attempts/SLUG/work`), whose files are made by scripts and reviewers. Only a
structure run of the store check reads more: the names of the `*.json` records and of job files that are not Markdown,
this page's two lists, `RECORDS.md` in this tree, and `AGENTS.md` or `CONTEXT.md` at the store's top.

## The kinds

| Kind | Where | What the rule asks |
|---|---|---|
| plan | `Knowledge/Plans/PLAN-*.md` | the front matter is valid one-line YAML; every other rule is the validator's |
| research note | `Knowledge/Research/*.md` | the front matter and status as `pipeline/checks/research.py` has them; this page restates nothing |
| note | the folder `evidence.notes` names, only when that key is set (for example `Knowledge/Notes/*.md`) | front matter keys `status` and `created`; `status` is `draft` or `final`; width, ISO dates, file name, relative links |
| report | the folder `evidence.reports` names, only when that key is set (for example `Knowledge/Reports/*.md`) | the same as a note |
| job file | `jobs/*/*.md`, in the store's `jobs` folder beside this tree | no front matter is required; width, a date in figures is a valid `YYYY-MM-DD` date, and the file name rule (the fixed names `decide.md`, `change.md`, `check.md`, `landed.md`, `claim.md`, `scout-*`, `plan-*` pass) |
| delivery work file | `Metadata/attempts/*/work/*` | nothing: the folder is skipped whole, its logs included |
| skipped | templates, machine-made records (`*.json`), files that are not Markdown, `PLAN-INDEX.md` | nothing; a structure run reads the names of records and of job files that are not Markdown |

A tree has no default folder for notes or for reports. The note row applies only when `evidence.notes` is set,
and the report row only when `evidence.reports` is set; the rule then covers the folder the key names. With a key
unset, the rule covers no page of that kind. The store check reads each folder whose key is set.

## The rules

| Rule | What it says | The check that holds it |
|---|---|---|
| Front matter | A plan has valid one-line YAML front matter. A research note has the keys its template shows. A note and a report have `status` and `created`. A job file has none. | plan: the plan validator. Research note: the research gate. Note, report: the store check (`evidence_docs.py`, shown as notices by precheck) |
| Status words | See the status words below. | plan: the plan validator. Research note: the research gate. Note, report: the store check (`evidence_docs.py`, shown as notices by precheck) |
| Dates | Write a date in figures as `YYYY-MM-DD`. | plan: the plan validator reads `created`. Research note: the research gate. Note, report, job file: the store check (`evidence_docs.py`, shown as notices by precheck) |
| File names | See the file name rule below. | job and attempt folder names: the plain-name check (`plan_labels.py --name`), where the profile sets `checks.label_kinds`. Note, report, job file: the store check (`evidence_docs.py`, shown as notices by precheck) |
| Width | Wrap a line at 120 columns. A table row, a fenced block and one long word are exempt. Never reflow a paragraph that holds list items or table rows. | the docs precheck reads staged repository files only. Note, report, job file: the store check (`evidence_docs.py`, shown as notices by precheck) |
| Links | Link to another page by a relative path that resolves. Use no wikilink. | a relative link that resolves inside the store, in a note, a report or a job file: the store check (`evidence_docs.py`, shown as notices by precheck). A wikilink: no check yet |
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
The store check (`evidence_docs.py`, shown as notices by precheck) reads a note's, a report's and a job file's name;
no check reads a plan's name yet.

## Store structure

A structure run of the store check (`evidence_docs.py --structure`; precheck passes it and shows the lines as notices)
adds four rules to the ones above, each fault one `path:line: fault` line.

- **Job folders.** A job folder that is not finished (it holds none of `landed.md`, `stopped.md`, `superseded.md`) holds
  `decide.md`, no folder, no link and only the names the job folder list matches. The top of the `jobs` folder holds
  only its `CONTEXT.md` and job folders.
- **Knowledge pages.** A `*.md` in a folder beside the plans folder, not the plans, research, notes or reports folder,
  opens with a closed front-matter block holding `status` and `created` as `YYYY-MM-DD`; the status word is not judged.
- **Records.** A `*.json` directly in an attempt folder has a `## ` heading of the [records page](RECORDS.md) for its
  name. A heading is a glob: `agent-review-*.json` covers every review of a merge.
- **Top folders.** A folder at the store's top that is not a dot-folder is named by `AGENTS.md` or `CONTEXT.md` there,
  in a backticked span or a link target that begins with its name.

In a structure run no `CONTEXT.md` or `INDEX.md` is judged as a note, a report or a knowledge page, and neither is a
page of the script-written list. A missing list is one line on this page's path; with no job folder list the names of
job files are not judged. The lists are this page's own to widen: add a name here, never a rule.

### Job folder files

- `decide.md`, `change.md`, `check.md`, `landed.md`, `claim.md`, `stopped.md`, `superseded.md`, `change-*.md`
- `landed-*.md`, `timing.md`, `asked.md`, `pr-body.md`, `bug.md`, `plan-*`, `scout-*`, `check-*.md`
- `*-prompt.md`, `*.out`, `*.start`, `*.end`, `*.sid`, `*.session`, `*.exit`, `*.sha`, `t-start`
- `findings*.json`, `*.txt`

### Script-written pages

- `Knowledge/Decisions/register.md`

## Style

Use one `#` title per page. Use a table for a lookup, a numbered list for steps and bullets for a set. Write plain
sentences and active verbs. Prose style is advice, and no check holds it.
