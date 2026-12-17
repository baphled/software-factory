# 00_plan_approval - approve a plan's work item before a delivery builds it

One job: a signed approval receipt exists for one work item (a packet record) of one plan, written by a reviewer's
session that is not the item's author's. Command: `signers/attest.py plan-approval` (the signer,
`signers/plan_approval.py`); `signers/attest.py keygen` makes its dedicated key.
A project with no plans does not run it. A plan's structure is the factory's and the same in every project (below);
who writes a plan is the project's own work model, set by its commands below and its plans folder.

### The plan's structure
`pipeline/validate_plan.py` enforces it and refuses with one line naming the fault; the lists are its `META`,
`SECTIONS` and `FIELDS`.
- **File:** one Markdown file per revision, `PLAN-<ID>-rN-<slug>.md`; a new revision is a new file.
- **Keys:** ten, in order, one `key: value` line each: `schema` (`software-factory-plan-v2`), `id`, `revision` (`rN`,
  N from 1, no leading zero), `status` (`draft` or `review-candidate`), `created` (`YYYY-MM-DD`), `author`, `scope`,
  `base`, `supersedes`, `adrs` (`ADR-NNNN, ...` or `none`). Approval is a signed record, never a key.
- **Title and summary:** one line `# <id> — <title>`, then 1 to 40 non-blank lines of summary before section 1.
- **Sections:** twelve `## N. Name` headings, in order, none empty, no other `## ` heading outside a code fence:
  Objective; Scope and exclusions; Discovery and evidence; Requirements (a table, one `REQ-<DOMAIN>-NN` row each);
  Decisions and assumptions; Architecture and contracts; Quality and acceptance targets; Dependencies and
  sequencing; Delivery packets; Verification and quality gates; Risks and recovery; Admission and closeout.
  The project's `plan.section` pattern must match exactly section 9, up to the heading of section 10.
- **Packets:** in section 9, each `### <ID> — <title>`, a line of plain text, fifteen `- **Name:** value` fields in
  order (Kind, Readiness, Outcome, Owner, Requirements, Dependencies, Inputs, Allowed paths, Steps, Contract and
  failure behaviour, Test oracle, Required checks, Evidence, Budget, Stop and rollback), then one `json` block.
- **One line:** `Kind`, `Readiness`, `Requirements`, `Dependencies` and `Budget` hold their whole value on the
  field's line; the next non-blank line starts `- **`. The other ten may continue on indented lines.
- **Values:** no bare `TBD`, `TODO`, `N/A`, `unknown` or `none` (`Dependencies` may be `none`); every requirement is
  named by a packet; `Dependencies` names earlier packets and holds the block's `depends_on`.

### Plain labels
Every plan, packet, requirement, job and branch is named with a kind word and a plain description, so a human
reads what it is without a lookup. A bare code (`E1`, `REQ-X-01`, `PLAN-SF-008`) is never the only name.
- **Kind words:** the project's `checks.label_kinds`, read from the profile and never written into a script. This
  repository's are fix, feature, feat, research, docs, refactor, chore and test (`feat` is a commit type, kept for
  the `feat/*` size budget).
- **Branch prefix:** a branch's prefix is its commit type: `feat/` means the change's kind is feature, `fix/` fix,
  `docs/` docs. A plan names the branch by its commit type.
- **Grammar:** a label is `<kind>-<word>-<word>...`: the kind, then two or more lower-case words of letters and
  digits joined by `-`, at least two of them letters only. A title or packet heading is `<label>` or
  `<label>: <text>`; a requirement row's second cell starts `<label>: `; a job or attempt name is a label with an
  optional `YYYY-MM-DD-` before it; a branch is `<kind>/<description>`.
- **Forced codes:** the plan id, the packet id and the requirement id come from the project's policy and stay. The
  label goes beside the code in its title, heading or row, and on the line of the code's first mention in the plan.
  `Kind`, `Requirements` and `Dependencies` keep bare ids; the kind word lives in the title.
- **Good:** `### E1 — fix-factory-polish-findings: the open findings`;
  `| REQ-LBL-02 | feature-plain-labels-check: ... |`; `2026-12-15-feature-plain-labels-check`;
  `feat/plain-labels-check`.
- **Refused:** `### E1 — Close the open findings` (no kind); `fix-polish` (one word); `F1`; `factory-polish` (no kind
  word); `feat/polish`.
- **Check:** `pipeline/checks/plan_labels.py --kinds WORDS` with `--plan FILE`, `--name NAME`, `--branch NAME` or
  `--current`. It exits 0, 1 with one `line N: ...` per fault, or 2 when it cannot run. `new_packet.py` runs the
  plan and slug checks when `checks.label_kinds` is set. A project turns the gate on with that key.

### Research packets

A packet of Kind `research` is answered by a note in the evidence store's research folder (`evidence.research`), made
from `research-template.md` and judged by `pipeline/checks/research.py` (front matter, evidence that resolves at its
`base`, every question answered). A plan cites a note by path and `sha256:<digest>`. The plan validator
does not call the cite check yet: a reviewer runs `pipeline/checks/research.py --cites PLAN`.

### This repository

This tool approves its own plan's work items the same way. A job's `decide.md` names one packet;
`pipeline/new_packet.py WORKTREE SLUG PACKET_ID PLAN_FILE` writes `packet.json` and prints the packet's and the
plan's digests; the plan-review turn

`pipeline/pi-review.sh --turn --slug SLUG --role plan-review PLAN_REVIEWER WORKTREE PROMPT_FILE`

reads the plan and the packet, and saves the reviewer's session id as `W/SLUG-plan-review.session`; then
`pipeline/approve.sh WORKTREE SLUG FINDINGS` signs the receipt beside the packet. The prompt file carries the two
digests `pipeline/new_packet.py` printed, which the reviewer's transcript must hold as literal terms.

A packet's `author_session` must be a persisted Pi session. Run `new_packet.py` in a turn of
`pipeline/pi-review.sh --turn` whose prompt runs only that command, never in a delegated subagent: a subagent's session
is not persisted and cannot be corroborated. That session is never the plan reviewer's.

## Inputs
- Arguments: the packet record's path (it sits directly in an attempt folder under the evidence tree); the reviewer's
  Pi session id; the verdict (`ACCEPT` only); the findings file (a JSON list of `{id, severity, status}`); the
  delivered commit or empty; `--source-worktree DIR`, optional.
- Files: the plan named by the packet's `plan_ref` under `evidence.plans`; the plan validator and its index there (the
  validator's sha256 must equal the pin in the index); the dedicated key `plan-approval.pem` in the keys folder
  (mode 0600, never the review or execution key). The runtime home `.factory` is never read by an agent.
  A changed policy `plan` table needs the validator re-installed and its pin re-acknowledged with
  `plans_install.py --ack-validator` (an agent runs the installer in a signer turn).
  A plan written before the standard is judged by its exact bytes with the earlier checks only when the installer is
  told so, `plans_install.py ... --as-written NAME`; the run must repeat the flag, or it needs `--ack-validator`.
- Profile keys (`factory.toml`, by `profile.py`): `evidence.{root,tree,plans,plan_validator,plan_index,attempts,
  ref_prefix,packets_heading}`, `records.{plan_approval_type,plan_approval_file}`, `review.plan_reviewers`, and the
  project's commands `source.packet_ids`, `source.load_packet` and `source.check_approval` (below), or, only while a
  profile names none, `source.modules`.
- Environment: `FACTORY_SOURCE_WORKTREE`, optional: a checkout to run the project's commands from.
  `pipeline/approve.sh` (the "This repository" section above) takes the session id from `$W/<slug>-plan-review.session`
  and reads the packet as `$A/$FACTORY_RECORDS_PACKET_FILE`; it unsets `FACTORY_SOURCE_WORKTREE`.

Do NOT load: the runtime home `.factory` (keys, config, state), the signer's body, another project's plans.

## Process
0. Finding strings: by convention a finding's `severity` is `P0` to `P3` and its `status` is `resolved` or
   `open`; plan approval and merge admission both check them, and refuse a P0 to P2 finding that is not
   `resolved`.
1. The off switch comes first: no command named and `source.modules` empty refuses "plan approval is off"; some
   commands named and not all refuses; nothing else is read or written.
2. The signer checks the validator's pin and runs the validator on a copy of the plan bytes.
3. The packet ids of the plan come from `source.packet_ids`; the packet record is loaded and checked against them by
   `source.load_packet`; the packet must bind the plan's sha256.
4. The reviewer's session must be a persisted Pi session whose agent name is a plan reviewer, whose transcript holds
   the plan's and the packet's digests, and which is not the author's session.
5. The receipt is signed, then its exact bytes are checked by `source.check_approval` before anything is written.

### The project's commands
Each of the three keys is an argv list with no shell; all three are set, or none. The first item is a Python file
of the project's source checkout: a relative path with no `.` or `..` part, ending `.py`; at run time its realpath
must be a regular file under the checkout's realpath, else the signer refuses naming it. The rest are fixed arguments
the project chooses; the signer adds its own. The signer runs
`<its interpreter> -I -B <checkout>/<argv...> <added arguments>` with the checkout as working directory, an
environment of `PATH` and `LC_ALL=C.UTF-8` alone, and a timeout of 60 seconds. Isolated mode adds neither the
script's folder nor the working directory to the import path, so the script puts its own checkout root on `sys.path`.
The factory does not sandbox the command, and the command must not use the network.

| Command | Added arguments | Standard input | Standard output on exit 0 |
|---|---|---|---|
| `source.packet_ids` | none | the plan bytes | `{"packet_ids": ["PLAN-ID", "PLAN-ID/ITEM"]}`: sorted, no duplicates, the plan id and its items |
| `source.load_packet` | the ids as one JSON list | the packet bytes | `{"packet": {...}}`: strings `packet_id`, `plan_ref`, `plan_sha256`, `author_session`; list `protected_paths` |
| `source.check_approval` | the ids as one JSON list, the public key as 64 hex digits | the receipt bytes | `{"key_id": "<string>"}`: required, never compared |

Standard output holds that one object and nothing else: an extra key, another type or a non-object is refused. Exit 0
with that object is a pass; exit 1 is a refusal; any other exit, a timeout or another standard output is refused too.
Every refusal is `refused by <first argv item>: <reason>`, the reason being the last non-blank standard error line,
`timed out after 60 s`, or `bad stdout: <what is wrong>`; nothing is written. Before signing, on this path, the signer
prints one standard error line: `plan-approval: command path; ids=<file> load=<file> check=<file>; source commit <sha>`
(`unknown` when the checkout is not a git checkout).

### Which checkout runs
By default the signer runs the commands from the home's `trusted-src`, fetched to the project's latest integration
tip before the signer starts: only code merged on the integration branch runs. With `--source-worktree` or
`FACTORY_SOURCE_WORKTREE` the signer imports from, and runs, whatever checkout is named: the flag wins, then the
variable. The profile itself is read only from the fetched tip, never from a worktree.

### The fallback
While a profile names none of the three commands and sets `source.modules`, the signer runs its own embedded
programs, which import the named modules from the checkout. A profile that names neither is off.

## Outputs
- `<attempts>/SLUG/<records.plan_approval_file>`: the signed receipt, written once and never rewritten. Its bytes are
  the same on either path (`signers/test_record_pins.py`, `PLAN_APPROVAL_PIN`).
- Nothing on any refusal.

## Check
Exit 0 and the receipt in place. A refusal names its reason; it never leaves a partial file. Re-run only after the
fix the message names: a new approval is a new attempt folder.
