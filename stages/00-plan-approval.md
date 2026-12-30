# 00_plan_approval - approve a plan's work item before a delivery builds it

One job: a signed approval receipt exists for one work item (a packet record) of one plan, written by a reviewer's
session that is not the item's author's. Command: `signers/attest.py plan-approval` (the signer,
`signers/plan_approval.py`); `signers/attest.py keygen` makes its key.
A plan's structure is the factory's, the same in every project (below); who writes one is the project's work model.

### The plan's structure
`pipeline/validate_plan.py` enforces it, refusing with one line naming the fault; the lists are its `META`,
`SECTIONS` and `FIELDS`.
- **File:** one Markdown file per revision, `PLAN-<ID>-rN-<slug>.md`; a new revision is a new file.
- **Keys:** ten, in order, one `key: value` line each: `schema` (`software-factory-plan-v2`), `id`, `revision` (`rN`,
  N from 1, no leading zero), `status` (`draft` or `review-candidate`), `created` (`YYYY-MM-DD`), `author`, `scope`,
  `base`, `supersedes`, `adrs` (`ADR-NNNN, ...` or `none`). Approval is a signed record, never a key.
- **Title and summary:** `# <id> — <title>`, then 1 to 40 non-blank summary lines before section 1.
- **Sections:** twelve `## N. Name` headings, in order, none empty, no other `## ` heading outside a code fence:
  Objective; Scope and exclusions; Discovery and evidence; Requirements (a table, one `REQ-<DOMAIN>-NN` row each);
  Decisions and assumptions; Architecture and contracts; Quality and acceptance targets; Dependencies and
  sequencing; Delivery packets; Verification and quality gates; Risks and recovery; Admission and closeout.
  The project's `plan.section` pattern must match exactly section 9.
- **Pitch:** optional, in section 1: a `### Pitch` heading and `- **Field.** text` lines. The plan lint checks it only
  when the profile's method names `pitch_fields`; a project that names none is asked for no pitch.
- **Packets:** in section 9, each `### <ID> — <title>`, a line of plain text, fifteen `- **Name:** value` fields in
  order (Kind, Readiness, Outcome, Owner, Requirements, Dependencies, Inputs, Allowed paths, Steps, Contract and
  failure behaviour, Test oracle, Required checks, Evidence, Budget, Stop and rollback), then one `json` block.
- **One line:** `Kind`, `Readiness`, `Requirements`, `Dependencies` and `Budget` hold their whole value on the
  field's line; the other ten may continue on indented lines.
- **The two lines:** a plan created on or after 2026-12-24 holds, in every packet of Kind `implementation`,
  `Edge cases:` in its Test oracle field and `Doc impact:` in its Contract and failure behaviour field, outside a code
  span (the template shows both); the validator refuses the packet without them, naming it and the line. A plan created
  before that day is judged as before.
- **Values:** no bare `TBD`, `TODO`, `N/A`, `unknown` or `none` (`Dependencies` may be `none`); a packet names every
  requirement; `Dependencies` names earlier packets and holds the block's `depends_on`.

### Plain labels
Every plan, packet, requirement, job and branch is named with a kind word and a plain description; a bare code
(`E1`, `REQ-X-01`) is never the only name.
- **Kind words:** `checks.label_kinds`, never in a script; default feature, feat, fix, docs, refactor, chore, test,
  research (`feat` is for the `feat/*` budget). On unless a reviewed profile sets `checks.plain_names = "off"`; an
  empty `label_kinds` is refused (delete the line).
- **Branch prefix:** a branch's prefix is its commit type: `feat/` means kind feature, `fix/` fix, `docs/` docs.
- **Grammar:** a label is `<kind>-<word>-<word>...`: the kind, then two or more lower-case words of letters and
  digits joined by `-`, at least two of them letters only. A title or packet heading is `<label>` or
  `<label>: <text>`; a requirement row's second cell starts `<label>: `; a job or attempt name is a label, optionally
  after `YYYY-MM-DD-`; a branch is `<kind>/<description>`.
- **Forced codes:** the plan, packet and requirement ids come from the project's policy and stay; the label goes
  beside the code in its title, heading or row, and on every later mention. `Kind` keeps a bare id.
  An item of `Requirements` or `Dependencies` is a bare id, or a plain name with its id in a trailing bracket,
  `the scheduler (PD2)`. The validator reads the id from the bracket and judges it as a bare id: a known requirement,
  an earlier packet, `PLAN-ID/PACKET` or `none`; an unknown id in a bracket is refused, naming it. A trailing bracket
  ends the item, holds one ` (` after a name that is not blank, and neither the name nor the bracket text holds a
  bracket; any other shape, such as `(PD2)`, is one unknown id. A plain name holds no comma:
  the field splits on `, `, so `the reader, writer (PD2)` is two items and `the reader` is refused as unknown.
- **Good:** `### E1 — fix-factory-polish-findings: the open findings`.
  **Refused:** `### E1 — Close the open findings` (no kind); `fix-polish` (one word); `F1`.
- **Check:** `pipeline/checks/plan_labels.py --kinds WORDS` with `--plan FILE`, `--name NAME`, `--branch NAME` or
  `--current`: exit 0, 1 with one `line N: ...` per fault, or 2. `new_packet.py` runs the plan and slug checks;
  `approve.sh` runs it again before signing.
- **Plan check:** `--plan FILE --plain-names on|off --policy FILE` reads every line, table and field.
  It refuses a bare own or foreign code, a code as a label part, a packet id another plan uses, a comma in a plain
  name, and more bare codes than `checks.bare_code_limit`. Plans in `pipeline/checks/plain_names_legacy.txt`
  keep the first-mention rule. Unreadable input exits 2.

### Who writes a plan
One chain turns a review into a plan.
1. Intake: `analyst.md` (read, grep, find, ls, graphify, write; `anthropic/claude-sonnet-5-5`) writes `ledger.md`.
2. Plan: `planner.md` (same tools, no subagent; `anthropic/claude-fable-5-2`, no failover) writes one plan file.
3. Checks: the coordinator (bash): `python3 -I pipeline/plan_lint.py [--ledger LEDGER]... PLAN [WORKTREE]` runs the
   validator, the label check, the sources check (with each LEDGER) and the ADR check in one go and prints every
   fault (exit 1 for a fault, 2 when it cannot read or run `git`). Each one alone:
   `python3 -I pipeline/validate_plan.py PLAN`,
   `python3 -I pipeline/checks/plan_labels.py --kinds WORDS --plan PLAN --plain-names on --policy POLICY`,
   `python3 -I pipeline/checks/plan_sources.py --plan PLAN --ledger LEDGER`,
   `python3 -I pipeline/checks/plan_adrs.py --plan PLAN [--worktree WORKTREE]`, and each packet's write scope.
   The ADR check: each ADR of the plan's `adrs:` line is a file of the project's ADR folder (its profile's `adr.dir`) at
   the commit, or one the evidence store's `ADRs` folder beside the plans folder holds as accepted in its front matter;
   one the store holds otherwise is refused until a design review accepts it. A plan that needs an ADR not yet written
   says so and waits for the ADR route, or names `none`.
4. Review: `plan-reviewer.md` (read-only; `anthropic-account-2/claude-sonnet-5-5`), its own persisted session.
5. Decision: the owner, once, in `decide.md`.
6. Packets: the coordinator, an author turn, a plan-review turn and one `approve.sh` loop each.

Name the planner by its pin, never a lane. A 429 at step 1, 2 or 4 stops the turn: run
`pi auth check --provider anthropic`, report the reset time, never retry on another model.

### Research packets

A packet of Kind `research` is answered by a note in `evidence.research`, made from `research-template.md` and judged
by `pipeline/checks/research.py`. A plan cites a note by path and `sha256:<digest>`; the validator does not call
the cite check yet, so a reviewer runs `pipeline/checks/research.py --cites PLAN`.

### This repository

This tool approves its own work items the same way. A job's `decide.md` names one packet;
`pipeline/new_packet.py WORKTREE SLUG PACKET_ID PLAN_FILE` writes `packet.json` and prints the packet's and the
plan's digests; the plan-review turn

`pipeline/pi-review.sh --turn --slug SLUG --role plan-review --plan PLAN_FILE PLAN_REVIEWER WORKTREE PROMPT_FILE`

reads the plan and the packet, and saves the reviewer's session id as `W/SLUG-plan-review.session`; then the signer
turn

`pipeline/pi-review.sh --turn --slug SLUG --role sign factory-signer WORKTREE PROMPT_FILE`

whose prompt runs only `pipeline/approve.sh WORKTREE SLUG FINDINGS` signs the receipt beside the packet: author, plan
review and signer are three persisted sessions. `approve.sh` takes the reviewer's id from it, reads the
packet as `$A/$FACTORY_RECORDS_PACKET_FILE` and unsets `FACTORY_SOURCE_WORKTREE`: only merged code runs.
The plan-review prompt carries both digests `new_packet.py` printed, which the reviewer's transcript must hold;
the signer prompt carries the packet's. The reviewer's last message ends `VERDICT: ACCEPT` then a `FINDINGS:`
line. The signer refuses, writing nothing, unless `PI_SESSION_ID` is a `review.signers` agent's session holding
the packet's digest, neither the author's nor the reviewer's; `approve.sh` prints it, the receipt does not. No
cryptographic proof.

The plan-review turn takes `--plan PLAN_FILE`, and no other role does. Before the delivery's folder is read or
anything is written, the turn asks `python3 -I pipeline/validate_plan.py --cut-applies PLAN_FILE` whether the plan
was created on or after the validator's cut date; any answer but `no` runs `pipeline/plan_lint.py` on the plan
first, and a plan with a lint fault ends the turn with exit 3 and the lint's lines, the reviewer not run. A plan
created before 2026-12-24 is reviewed with no lint.

PLAN_FILE is a path; a bare plan name with no such path in the starting folder is read from the plans folder.
A bare name found in neither place ends the turn as before, with the lint's own line naming it as given.

A packet's `author_session` must be a persisted Pi session: run `new_packet.py` in a `pipeline/pi-review.sh
--turn` whose prompt runs only that command, never in a subagent, whose session is not persisted. It is never the
reviewer's.

A plan's ready packets go in one batch: one author turn runs `new_packet.py WORKTREE PLAN_FILE SLUG=PACKET_ID...`
(one plan; a repeated slug or a second plan is refused, nothing written) and prints every digest; one plan-review
turn with `--slug` the first slug holds every digest; one signer turn runs `approve.sh WORKTREE FINDINGS SLUG SLUG...`
(four or more arguments; three are always the one-packet form). It signs each receipt with the signer, unchanged,
stops at the first refusal naming its slug, keeps the receipts already signed and signs nothing after it; a packet
whose digest the reviewer's transcript lacks is refused by the signer.

That batch is for a plan of four packets or fewer. A plan of more than four packets (a large plan) is reviewed and
signed one packet per turn: one plan-review turn with `--slug SLUG`, from its own session, then one signer turn
running `pipeline/approve.sh WORKTREE SLUG FINDINGS` for that packet alone. After the installed and label checks of
every slug, and before its first signature, `approve.sh` runs `pipeline/checks/review_turns.py`, which counts the
packets of each slug's plan with the installed validator: a batch holding a slug of a large plan is refused, and so
is a slug whose plan-review session the approval of another attempt (a closed attempt's counts) names as its
reviewer; either way exit 1 and `nothing is signed`. The check proves which prompt the reviewer was given and that
no session approved two packets of a large plan; what the reviewer judged stays the reviewer's. A receipt signed
before this rule is not judged again.

Every plan review, and every pull request review, weighs each path of its scope in a `WEAKENS/STRENGTHENS:` section:
one line per path, `- <path>: <word>: <what>; checked: <the code read or command run>[; reason: <the plan's stated
reason>]`, the word `weakens`, `strengthens`, `both` or `neither`. `pipeline/checks/review_weighs.py` judges the
section's form and coverage, not its truth: it refuses a review with no section, a path of the scope not weighed, a
path outside it, or a weakening with no stated reason. `approve.sh` runs it once per run, after
`pipeline/checks/review_turns.py` and before the first signature, on the reviewer's last message and the union of the
slugs' records' `allowed_paths`; `attest.sh` (stage 05) runs it on a pull request's changed paths. A plan created
before the cut of 2026-12-26 passes.

A packet is made, and approved, only from the newest installed revision of its plan (REQ-SG-01).
`pipeline/checks/plan_installed.py` reads the plan's row in the index (`evidence.plan_index`), through the one reader
of its pin table: the row holds the plan file's name and sha256, the file has those bytes now, and no row holds a
later revision of the same plan. A draft nobody installed, an older revision under a newer one, a file changed after
its install: each is refused before anything is written or signed, and the refusal names the revision that is
installed. `new_packet.py` runs it before the plan validator; `approve.sh` runs it for every slug before the label
check and the first signature. Only these two scripts refuse: a call of `signers/attest.py plan-approval` that goes
round `approve.sh` is not refused, and no profile key turns the check off.

### Installing a plan

An agent installs a plan with `plans_install.py`, in a signer turn (REQ-AS-01, REQ-AS-02).
The author session (a persisted Pi session) writes the plan; a plan-review turn
(`pi-review.sh --turn --role plan-review --plan PLAN_FILE PLAN_REVIEWER WORKTREE PROMPT_FILE`, no `--slug`, so the
session id is the `--session SID` you pass, or the one the turn prints) holds the plan's sha256 and ends
`VERDICT: ACCEPT` then a `FINDINGS:` line. It lints the plan as the packet's turn does ("This repository"). Then the
coordinating session starts the signer turn

`pipeline/pi-review.sh --turn --role sign factory-signer WORKTREE PROMPT_FILE`

whose prompt names the sha256 of every plan and runs only

`python3 -I pipeline/plans_install.py WORKTREE PLAN... --review PLAN=REVIEW_SID --author PLAN=AUTHOR_SID
[--ack-validator] [--as-written PLAN]`

Name only the plans to install, each with `--review` and `--author` (PLAN is the base name); the index keeps the
other rows, refusing if a file changed. It refuses, writing nothing, unless the reviewer was launched as a
`review.plan_reviewers` agent and `PI_SESSION_ID` as a `review.signers` one holding every sha256; the three
sessions differ per plan.
A plan of more than four packets (a large plan) installs only when its reviewer's session also holds the first line
of `templates/plan-review-structure.txt`: its whole-plan review runs from a prompt that starts with that file and
then names the plan file and its sha256. The installer reads the file's first line and searches the session for it
as a literal, as it searches for the sha256. The count is made with the installed validator. A plan of four packets or
fewer installs only when that last message also weighs every path of its packets' records in a `WEAKENS/STRENGTHENS:`
section ("This repository"): the refusal, one line naming the plan, comes before the first write. A large plan is not
judged at install: its review is the structure review, which weighs no path, and each of its packets' reviews is judged
at `approve.sh`. A plan created before the cut of 2026-12-26 is not judged.
`--ack-validator` also needs `validate_plan.py` to equal the reviewed commit's `pipeline/validate_plan.py`;
`--as-written NAME` needs a line `AS-WRITTEN: NAME` in that plan's review. The index gains an `Installed by:` line
per plan; the signer's pin read is unchanged.

A packet of a plan is made, and approved, only after the plan is installed: `new_packet.py` and `approve.sh` refuse
a plan file the index does not hold at those bytes, or that has a later revision installed ("This repository").
An installed plan is frozen in flight. `pipeline/checks/live_deliveries.py [--worktree DIR]` lists the attempts of
`evidence.attempts` that are open or live (`merged` with its delivery record, else `closed` with a `closed.md` beside
its packet record, else `live` with its plan approval, else `open`), exit 1 when it prints any. Before its first write
the installer refuses, in one line, a plan file that an approved attempt of any state cites at another sha256, and a
new revision of a plan with a live delivery: it merges or is closed first, or the change becomes a new plan. A delivery
stops being live by a record, never by age: merged, by the delivery record `record_merge.py --slug` writes for a merge
that left none; closed unmerged, by the agent that closed the pull request writing `closed.md`, one line naming the
pull request and why (no command writes it). A record that cannot be judged refuses every install naming it.

The index is a Dataview page: between those lines and the generated table the installer writes a `dataview` block
of the plans folder's pages and their front matter, the folder as the vault (`evidence.vault`, else
`evidence.root`) names it. It is written whole: a block is replaced, never doubled, and a vault or folder is
refused before any write. Read it by `factory software index`, never by opening the page.

## Inputs
- Arguments: the packet record's path (directly in an attempt folder under the evidence tree); the reviewer's
  session id (saved as `$W/<slug>-plan-review.session` by the plan-review turn); the verdict (`ACCEPT` only); the
  findings file (a JSON list of `{id, severity, status}`); the delivered commit or empty; optional
  `--source-worktree DIR`.
- Files: the plan named by the packet's `plan_ref` under `evidence.plans`; the plan validator and its index there (the
  validator's sha256 must equal the index's pin); the dedicated key `plan-approval.pem` in the keys folder
  (mode 0600, never the review or execution key).
  A changed policy `plan` table needs the validator re-installed and its pin re-acknowledged with
  `plans_install.py --ack-validator`, in a signer turn.
  A plan written before the standard is judged by its exact bytes, with the earlier checks only, given
  `--as-written NAME`; every run must repeat the flag, or it needs `--ack-validator`.
- Profile keys (the profile file, by `profile.py`): `evidence.{root,tree,plans,plan_validator,plan_index,attempts,
  ref_prefix,packets_heading}`, `records.{plan_approval_type,plan_approval_file}`, `review.plan_reviewers`, and the
  project's commands `source.packet_ids`, `source.load_packet` and `source.check_approval` (below), or, while a
  profile names none, `source.modules`.
- Environment: `FACTORY_SOURCE_WORKTREE`, optional: a checkout to run the project's commands from.

Do NOT load: the runtime home `.factory` (keys, config, state), the signer's body, another project's plans.

## Process
0. A finding's `severity` is `P0` to `P3`, its `status` `resolved` or `open`; plan approval and merge admission
   refuse a P0 to P2 finding that is not `resolved`.
1. The off switch comes first: no command and `source.modules` empty refuses "plan approval is off"; some but not
   all refuses; nothing else is read or written.
2. The signer checks the validator's pin and runs it on a copy of the plan bytes.
3. The plan's packet ids come from `source.packet_ids`; `source.load_packet` loads the packet record and checks
   it against them; the packet must bind the plan's sha256.
4. The reviewer's session must be a persisted Pi session of a plan reviewer, holding the plan's and the packet's
   digests, its last message ending `VERDICT: ACCEPT` and a `FINDINGS:` line, and not the author's. The running
   session must be a signer's (above).
5. The receipt is signed, then its exact bytes are checked by `source.check_approval` before anything is written.

### The project's commands
Each of the three keys is an argv list with no shell; all three are set, or none. The first item is a Python file
of the project's source checkout: a relative path with no `.` or `..` part, ending `.py`; at run time its realpath
must be a regular file under the checkout's, else the signer refuses naming it. The rest are fixed arguments
the project chooses; the signer adds its own. It runs
`<its interpreter> -I -B <checkout>/<argv...> <added arguments>` with the checkout as working directory, an
environment of `PATH` and `LC_ALL=C.UTF-8` alone, and a timeout of 60 seconds. Isolated mode adds neither the
script's folder nor the working directory to the import path, so the script puts its checkout root on `sys.path`.
The command is not sandboxed and must not use the network.

| Command | Added arguments | Standard input | Standard output on exit 0 |
|---|---|---|---|
| `source.packet_ids` | none | the plan bytes | `{"packet_ids": ["PLAN-ID", "PLAN-ID/ITEM"]}`: sorted, no duplicates, the plan id and its items |
| `source.load_packet` | the ids as one JSON list | the packet bytes | `{"packet": {...}}`: strings `packet_id`, `plan_ref`, `plan_sha256`, `author_session`; list `protected_paths` |
| `source.check_approval` | the ids as one JSON list, the public key as 64 hex digits | the receipt bytes | `{"key_id": "<string>"}`: required, never compared |

Standard output holds that one object and nothing else: an extra key, another type or a non-object is refused.
Exit 0 with that object passes; exit 1 refuses; any other exit, a timeout or other standard output is refused too.
Every refusal is `refused by <first argv item>: <reason>` (the last non-blank standard error line, `timed out after
60 s`, or `bad stdout: <what is wrong>`); nothing is written. Before signing it prints one standard error line:
`plan-approval: command path; ids=<file> load=<file> check=<file>; source commit <sha>`
(`unknown` when the checkout is not a git checkout).

### Which checkout runs
By default the signer runs the commands from the home's `trusted-src`, fetched to the integration tip before it
starts: only merged code runs. `--source-worktree` or `FACTORY_SOURCE_WORKTREE` names another checkout: the flag
wins, then the variable. The profile is read only from the fetched tip, never from a worktree.

### The fallback
While a profile names none of the three commands and sets `source.modules`, the signer runs its embedded programs,
which import those modules from the checkout. A profile naming neither is off.

## Outputs
- `<attempts>/SLUG/<records.plan_approval_file>`: the signed receipt, written once; its bytes are the same on
  either path (`signers/test_record_pins.py`, `PLAN_APPROVAL_PIN`).
- No receipt on any refusal; the timing line is written either way.
- The job's `timing.md`: this stage appends its line.

## Check
Exit 0 and the receipt in place. A refusal names its reason and leaves no partial file. Re-run only after the fix it
names: a new approval is a new attempt folder.
