# 00_plan_approval - approve a plan's work item before a delivery builds it

One job: a signed approval receipt exists for one work item (a packet record) of one plan, written by a reviewer's
session that is not the item's author's. Command: `signers/attest.py plan-approval` (the signer,
`signers/plan_approval.py`); `signers/attest.py keygen` makes its dedicated key.
A project with no plans does not run it. Who writes a plan, and how its work items are shaped, is the project's own
work model, set by its commands below and its plans folder, never by this tool.

### This repository

This tool approves its own plan's work items the same way. A job's `decide.md` names one packet;
`pipeline/new_packet.py WORKTREE SLUG PACKET_ID PLAN_FILE` writes `packet.json` and prints the packet's and the
plan's digests; the plan-review turn

`pipeline/pi-review.sh --turn --slug SLUG --role plan-review PLAN_REVIEWER WORKTREE PROMPT_FILE`

reads the plan and the packet, and saves the reviewer's session id as `W/SLUG-plan-review.session`; then
`pipeline/approve.sh WORKTREE SLUG FINDINGS` signs the receipt beside the packet. The prompt file carries the two
digests `pipeline/new_packet.py` printed, which the reviewer's transcript must hold as literal terms.

## Inputs
- Arguments: the packet record's path (it sits directly in an attempt folder under the evidence tree); the reviewer's
  Pi session id; the verdict (`ACCEPT` only); the findings file (a JSON list of `{id, severity, status}`); the
  delivered commit or empty; `--source-worktree DIR`, optional.
- Files: the plan named by the packet's `plan_ref` under `evidence.plans`; the plan validator and its index there (the
  validator's sha256 must equal the pin in the index); the dedicated key `plan-approval.pem` in the keys folder
  (mode 0600, never the review or execution key). The runtime home `.factory` is never read by an agent.
  A changed policy `plan` table needs the validator re-installed and its pin re-acknowledged with
  `plans_install.py --ack-validator` (the owner runs the installer; agents never do).
- Profile keys (`factory.toml`, by `profile.py`): `evidence.{root,tree,plans,plan_validator,plan_index,attempts,
  ref_prefix,packets_heading}`, `records.{plan_approval_type,plan_approval_file}`, `review.plan_reviewers`, and the
  project's commands `source.packet_ids`, `source.load_packet` and `source.check_approval` (below), or, only while a
  profile names none, `source.modules`.
- Environment: `FACTORY_SOURCE_WORKTREE`, optional: a checkout to run the project's commands from.
  `pipeline/approve.sh` (the "This repository" section above) takes the session id from `$W/<slug>-plan-review.session`
  and reads the packet as `$A/$FACTORY_RECORDS_PACKET_FILE`; it unsets `FACTORY_SOURCE_WORKTREE`.

Do NOT load: the runtime home `.factory` (keys, config, state), the signer's body, another project's plans.

## Process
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
