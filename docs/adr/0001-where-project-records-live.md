# ADR-0001: Where a project's records live

* Status: accepted
* Deciders: the owner
* Date: 2026-12-11
* Template used: [MADR 3.0.0](https://adr.github.io/madr/)

## Context and Problem Statement

A project leaves two kinds of writing behind it. The first kind is its decisions: a few short pages that say what
was chosen and why. The second kind is its working records: plans and their reviews, research, curated notes, and
the record of each delivery.

Every project already has one home outside its repository. Its profile (`factory.toml`) names it with
`evidence.root`: the evidence store. And `evidence.tree` names
the project's own tree in it. The pipeline writes each delivery's record
there. Everything else was left to habit. Two projects kept their decisions in their repositories, each in its own
format, and in one of them accepted decisions were edited in place. That project also kept its plans and research
in the store, by hand. A new project got no folder for any of them.

Where does each kind of record live, in every project, and what may change in a record after it is written?

## Decision Drivers

* A reader must be able to trust that an accepted decision says today what it said on the day it was accepted.
* A decision is reviewed with the code that it governs.
* Working records are written before the code and around it. A plan passes through many revisions before any code
  exists, and its reviews come from other sessions. A delivery's record is written while its change is in review.
* A commit message holds no delivery record. `pipeline/checks/metadata.py` refuses one, and lets a commit
  message carry one reference to the record instead.
* The arrangement is the same in every project, so that a person or an agent who knows one project can find the
  same record in the next.
* A person can read a plan from the top and understand it.
* The home outside the repository does not depend on one product. It can be any shared drive or synced folder.

## Considered Options

* Decisions in the repository, working records in the evidence store
* Everything in the repository
* Everything in the evidence store

## Decision Outcome

Chosen option: "Decisions in the repository, working records in the evidence store", because each kind of record
then sits where its own rules can be kept. A decision is reviewed with the code, and frozen by a check. A working
record can be written at any time, by any session, without a commit. The owner decided this on 11 December 2026.

**Decisions are ADRs, tracked in the repository in `docs/adr`.**

* The format is MADR 3.0.0. Each ADR is one file, `NNNN-title.md`, copied from `template.md`. The decision log,
  `README.md`, lists every ADR with its status.
* An ADR has one of five statuses: `proposed`, `accepted`, `rejected`, `deprecated` or `superseded by ADR-NNNN`.
* A `proposed` ADR is a draft. Any line of it may change until it becomes `accepted` or `rejected`.
* An `accepted` ADR is frozen. Only its Status line may change, and only to `deprecated` or to
  `superseded by ADR-NNNN`, where that ADR exists and is accepted. To change a decision, write the ADR that
  supersedes it.
* An ADR is never deleted and never renamed, and its number is never used again. A decision that was not taken
  stays in the folder as `rejected`.

**Working records live in the project's tree in the evidence store.** The evidence store is a folder outside the
repository. A synced folder such as Dropbox is one way to provide it, and nothing this decision adds assumes a
particular one. The project's tree is `<evidence.root>/<evidence.tree>/`, and it has the same layout in every project:

| Folder | Holds |
|---|---|
| `Knowledge/Plans` | plans, one file for each revision |
| `Knowledge/Research` | research notes |
| `Knowledge/Notes` | curated notes |
| `Reports` | audits and reviews that are written for a person to read |
| `Metadata/attempts` | one folder for each delivery, and one for each plan's two reviews, named after the plan's file |

**Plans have one structure, the same in every project.** A plan is one Markdown file for each revision, and a new
revision is a new file. A person reads it from the top: the summary comes first, and each piece of work says in
plain words what it changes. The plan validator enforces the structure.

This decision does not say who reviews a plan, or how a curated note is kept current. The owner decided
both on 11 December 2026; they are recorded in a later decision.

### Positive Consequences

* What an accepted ADR says is what was accepted. A change of mind shows as a new ADR and one changed Status line,
  and git keeps both.
* A decision changes only through a pull request, so it gets the same review as the code.
* A person who knows one project's layout knows every project's. A new project can be given its ADR folder and its
  tree on its first day, and a check can name a folder that is missing.
* A plan can go through many revisions without a commit, and the repository holds no drafts and no run records.
* The evidence store can move to another drive or service. The folder is moved and `evidence.root` is changed.

### Negative Consequences

* The records are in two places. A clone of the repository has the decisions, but not the plans that carried them
  out. A reader needs access to the evidence store for those.
* The evidence store has no git history and no review of its own. Each kind of record there needs its own protection.
  A plan has one: its approval is signed and names the plan's sha256. A research note or a report has none.
* A mistake in an accepted ADR cannot be corrected in place, not even a spelling mistake. The correction is a
  superseding ADR. An ADR therefore needs a closer review before it is accepted than a page that can be fixed later.
* The freeze is only a rule until a check enforces it. That check is built after this decision. When it is built, it
  runs where a change is shipped and again in CI's `Test (gates)` job. On a route that skips the shipping step, that
  CI job is the only control.

## Pros and Cons of the Options

### Decisions in the repository, working records in the evidence store

* Good, because a decision is reviewed in a pull request, and git shows every change to it.
* Good, because the freeze can be checked. A check compares each ADR in a change with the same ADR at the base
  commit.
* Good, because plans, reviews and delivery records are written by sessions that have no commit to put them in.
* Good, because delivery records already live in the evidence store, so no project moves any.
* Bad, because a reader needs two places, and no link check connects a plan in the store to the ADR it rests on.
* Bad, because the evidence store keeps no history.

### Everything in the repository

This option was the first proposal: a folder under `docs/` for each of ADRs, plans, reviews and knowledge.

* Good, because one clone holds everything, with history and review for every record.
* Good, because one link check covers every record.
* Bad, because the repository changes only through reviewed pull requests. Every plan revision and every review of
  it would be a delivery of its own, before the work that it plans is approved.
* Bad, because a delivery's record is written while its change is in review, so the record cannot be part of that
  change. The commit check refuses a run record in any case.
* Bad, because the history fills with drafts of long documents.

### Everything in the evidence store

This option was the second one offered: the ADR folder would sit in the project's tree, beside its plans.

* Good, because every record is in one place, and writing there needs no pull request.
* Bad, because the store has no base commit to compare with, so no check can tell that an accepted decision was
  edited.
* Bad, because a decision is not reviewed with the code that it governs, and a clone of the repository does not
  say why the code is the way it is.

## Links

* Follows the format of [template.md](template.md), and is listed in [the decision log](README.md).
* The plan structure is described in `stages/00-plan-approval.md`, under "The plan's structure".
* The profile keys `evidence.root` and `evidence.tree` are described in `stages/00-project-contract.md`.
