# 00_plan_approval - approve a plan's work item before a delivery builds it

One job: a signed approval receipt exists for one work item (a packet record) of one plan, written by a reviewer's
session that is not the item's author's. Command: `signers/attest.py plan-approval` (the signer,
`signers/plan_approval.py`); `signers/attest.py keygen` makes its dedicated key.
A plan's structure is the factory's, the same in every project (below);
who writes a plan is the project's own work model.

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
- **Packets:** in section 9, each `### <ID> — <title>`, a line of plain text, fifteen `- **Name:** value` fields in
  order (Kind, Readiness, Outcome, Owner, Requirements, Dependencies, Inputs, Allowed paths, Steps, Contract and
  failure behaviour, Test oracle, Required checks, Evidence, Budget, Stop and rollback), then one `json` block.
- **One line:** `Kind`, `Readiness`, `Requirements`, `Dependencies` and `Budget` hold their whole value on the
  field's line; the other ten may continue on indented lines.
- **Values:** no bare `TBD`, `TODO`, `N/A`, `unknown` or `none` (`Dependencies` may be `none`); a packet names every
  requirement; `Dependencies` names earlier packets and holds the block's `depends_on`.

### Plain labels
Every plan, packet, requirement, job and branch is named with a kind word and a plain description; a bare code
(`E1`, `REQ-X-01`) is never the only name.
- **Kind words:** the project's `checks.label_kinds`, never written into a script. This repository's are fix,
  feature, feat, research, docs, refactor, chore and test (`feat` is a commit type, kept for the `feat/*` size budget).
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
  bracket; any other shape, such as `(PD2)` or `x (a (PD2))`, is one unknown id. A plain name holds no comma:
  the field splits on `, `, so `the reader, writer (PD2)` is two items and `the reader` is refused as unknown.
- **Good:** `### E1 — fix-factory-polish-findings: the open findings`; `2026-12-15-feature-plain-labels-check`;
  `feat/plain-labels-check`. **Refused:** `### E1 — Close the open findings` (no kind); `fix-polish` (one word); `F1`;
  `feat/polish`.
- **Check:** `pipeline/checks/plan_labels.py --kinds WORDS` with `--plan FILE`, `--name NAME`, `--branch NAME` or
  `--current`: exit 0, 1 with one `line N: ...` per fault, or 2. `new_packet.py` runs the plan and slug checks when
  `checks.label_kinds` is set; `approve.sh` runs it again before signing.
- **Plan check:** `--plan FILE --plain-names on|off --policy FILE` reads every line, table and field.
  It refuses a bare own or foreign code, a code as a label part, a packet id another plan uses, a comma in a plain
  name, and more bare codes than `checks.bare_code_limit`. Plans in `pipeline/checks/plain_names_legacy.txt`
  keep the first-mention rule. Unreadable input exits 2.

### Research packets

A packet of Kind `research` is answered by a note in `evidence.research`, made from `research-template.md` and judged
by `pipeline/checks/research.py`. A plan cites a note by path and `sha256:<digest>`; the validator does not call the
cite check yet: a reviewer runs `pipeline/checks/research.py --cites PLAN`.

### This repository

This tool approves its own plan's work items the same way. A job's `decide.md` names one packet;
`pipeline/new_packet.py WORKTREE SLUG PACKET_ID PLAN_FILE` writes `packet.json` and prints the packet's and the
plan's digests; the plan-review turn

`pipeline/pi-review.sh --turn --slug SLUG --role plan-review PLAN_REVIEWER WORKTREE PROMPT_FILE`

reads the plan and the packet, and saves the reviewer's session id as `W/SLUG-plan-review.session`; then the signer
turn

`pipeline/pi-review.sh --turn --slug SLUG --role sign factory-signer WORKTREE PROMPT_FILE`

whose prompt runs only `pipeline/approve.sh WORKTREE SLUG FINDINGS` signs the receipt beside the packet: author, plan
review and signer are three persisted sessions. `approve.sh` takes the reviewer's id from `W/SLUG-plan-review.session`,
reads the packet as `$A/$FACTORY_RECORDS_PACKET_FILE` and unsets `FACTORY_SOURCE_WORKTREE`: only merged code runs.
The plan-review prompt carries the two digests `pipeline/new_packet.py` printed, which the reviewer's transcript must
hold; the signer prompt carries the packet's digest. The reviewer's last
message ends `VERDICT: ACCEPT` then a `FINDINGS:` line. The signer refuses, writing nothing, unless `PI_SESSION_ID` is
a session launched as a `review.signers` agent that holds the packet's digest and is neither the author's nor the
reviewer's; `approve.sh` prints it and the receipt does not hold it. This is no cryptographic proof.

A packet's `author_session` must be a persisted Pi session. Run `new_packet.py` in a `pipeline/pi-review.sh --turn`
whose prompt runs only that command, never in a subagent, whose session is not persisted. It is never the reviewer's.

### Installing a plan

An agent installs a plan; `plans_install.py` refuses to write unless a signer session runs it (REQ-AS-01, REQ-AS-02).
The author session (a persisted Pi session) writes the plan; a plan-review turn
(`pi-review.sh --turn --role plan-review PLAN_REVIEWER WORKTREE PROMPT_FILE`, no `--slug`, so the session id is the
`--session SID` you pass, or the one the turn prints) holds the plan's sha256 and ends `VERDICT: ACCEPT` then a
`FINDINGS:` line. Then the coordinating session starts the signer turn

`pipeline/pi-review.sh --turn --role sign factory-signer WORKTREE PROMPT_FILE`

whose prompt names the sha256 of every plan and runs only

`python3 -I pipeline/plans_install.py WORKTREE PLAN... --review PLAN=REVIEW_SID --author PLAN=AUTHOR_SID
[--ack-validator] [--as-written PLAN]`

Name only the plans to install, each with `--review` and `--author` (PLAN is the base name); the index keeps the
other rows, refusing if a file changed. It refuses, writing nothing, unless the reviewer's session was
launched as a `review.plan_reviewers` agent, holds its plan's sha256 and ends as above, the author's is a persisted
Pi session, and `PI_SESSION_ID` is a `review.signers` session holding every sha256; the three differ per plan.
`--ack-validator` also needs `validate_plan.py` to equal the reviewed commit's `pipeline/validate_plan.py`;
`--as-written NAME` needs a line `AS-WRITTEN: NAME` in that plan's review. The index gains an `Installed by:` line
per plan; the signer's pin read is unchanged.

## Inputs
- Arguments: the packet record's path (it sits directly in an attempt folder under the evidence tree); the reviewer's
  session id (saved as `$W/<slug>-plan-review.session` by the plan-review turn); the verdict (`ACCEPT` only); the
  findings file (a JSON list of `{id, severity, status}`); the delivered commit or empty; optional
  `--source-worktree DIR`.
- Files: the plan named by the packet's `plan_ref` under `evidence.plans`; the plan validator and its index there (the
  validator's sha256 must equal the pin in the index); the dedicated key `plan-approval.pem` in the keys folder
  (mode 0600, never the review or execution key).
  A changed policy `plan` table needs the validator re-installed and its pin re-acknowledged with
  `plans_install.py --ack-validator` (a signer turn runs the installer).
  A plan written before the standard is judged by its exact bytes, with the earlier checks only, when the installer
  is given `--as-written NAME`; the run must repeat the flag, or it needs `--ack-validator`.
- Profile keys (`factory.toml`, by `profile.py`): `evidence.{root,tree,plans,plan_validator,plan_index,attempts,
  ref_prefix,packets_heading}`, `records.{plan_approval_type,plan_approval_file}`, `review.plan_reviewers`, and the
  project's commands `source.packet_ids`, `source.load_packet` and `source.check_approval` (below), or, only while a
  profile names none, `source.modules`.
- Environment: `FACTORY_SOURCE_WORKTREE`, optional: a checkout to run the project's commands from.

Do NOT load: the runtime home `.factory` (keys, config, state), the signer's body, another project's plans.

## Process
0. A finding's `severity` is `P0` to `P3` and its `status` is `resolved` or `open`; plan approval and merge
   admission refuse a P0 to P2 finding that is not `resolved`.
1. The off switch comes first: no command and `source.modules` empty refuses "plan approval is off"; some commands
   but not all refuses; nothing else is read or written.
2. The signer checks the validator's pin and runs it on a copy of the plan bytes.
3. The packet ids of the plan come from `source.packet_ids`; the packet record is loaded and checked against them by
   `source.load_packet`; the packet must bind the plan's sha256.
4. The reviewer's session must be a persisted Pi session whose agent name is a plan reviewer, whose transcript holds
   the plan's and the packet's digests, whose last message ends `VERDICT: ACCEPT` and a `FINDINGS:` line, and which
   is not the author's session. The running session must be a signer's (above).
5. The receipt is signed, then its exact bytes are checked by `source.check_approval` before anything is written.

### The project's commands
Each of the three keys is an argv list with no shell; all three are set, or none. The first item is a Python file
of the project's source checkout: a relative path with no `.` or `..` part, ending `.py`; at run time its realpath
must be a regular file under the checkout's realpath, else the signer refuses naming it. The rest are fixed arguments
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

Standard output holds that one object and nothing else: an extra key, another type or a non-object is refused. Exit 0
with that object is a pass; exit 1 is a refusal; any other exit, a timeout or another standard output is refused too.
Every refusal is `refused by <first argv item>: <reason>` (the last non-blank standard error line, `timed out after
60 s`, or `bad stdout: <what is wrong>`); nothing is written. Before signing the signer prints one standard error line:
`plan-approval: command path; ids=<file> load=<file> check=<file>; source commit <sha>`
(`unknown` when the checkout is not a git checkout).

### Which checkout runs
By default the signer runs the commands from the home's `trusted-src`, fetched to the integration tip before the
signer starts: only merged code runs. With `--source-worktree` or `FACTORY_SOURCE_WORKTREE` it runs whatever checkout
is named: the flag wins, then the variable. The profile is read only from the fetched tip, never from a worktree.

### The fallback
While a profile names none of the three commands and sets `source.modules`, the signer runs its embedded programs,
which import those modules from the checkout. A profile that names neither is off.

## Outputs
- `<attempts>/SLUG/<records.plan_approval_file>`: the signed receipt, written once. Its bytes are the same on either
  path (`signers/test_record_pins.py`, `PLAN_APPROVAL_PIN`).
- Nothing on any refusal.

## Check
Exit 0 and the receipt in place. A refusal names its reason and leaves no partial file. Re-run only after the fix it
names: a new approval is a new attempt folder.
