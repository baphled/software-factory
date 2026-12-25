# Records that tools write

This page lists the keys of the records that code writes. It documents them and never defines them: the writer
named under each heading is the authority, and a spec fails when a page and its writer differ. Nobody fills in
these files by hand. Signed records carry an `attestation` key made by the signer, so they have no template.

The first five records are pinned to their writers. The last four are listed but not pinned.

## packet.json

Writer: `pipeline/new_packet.py`. One per delivery, beside the other records of its attempt.

| Key | Meaning |
|-----|---------|
| `record_type` | the profile's packet type |
| `packet_id` | `<plan id>/<packet id>` |
| `title` | the packet's heading |
| `plan_ref` | the plan file, as a reference into the tree |
| `plan_sha256` | digest of the plan bytes the packet was made from |
| `author_session` | session of the packet's author |
| `allowed_paths` | paths the delivery may change |
| `protected_paths` | paths that need an explicit approval |
| `deliverables_new` | paths the delivery must add |
| `watched` | paths the delivery must leave alone |
| `dependencies` | delivered packets this one needs |
| `release_disposition` | per topic: a status and a statement |

## plan-approval.json

Writer: `signers/plan_approval.py` (`build_receipt`), sealed by `signers/attest.py`. Signed.

| Key | Meaning |
|-----|---------|
| `record_type` | the profile's plan-approval type |
| `packet_id` | the packet approved |
| `packet_ref` | the packet record, as a reference |
| `packet_sha256` | digest of the packet record's bytes |
| `plan_ref` | copied from the packet |
| `plan_sha256` | copied from the packet |
| `reviewer` | the observed reviewer session |
| `author_session` | copied from the packet |
| `protected_paths_approved` | the packet's protected paths, sorted, without repeats |
| `verdict` | the review's verdict |
| `findings` | the review's findings |
| `approved_at` | time of approval |
| `delivered_commit` | commit the delivery landed at, when known |
| `attestation` | algorithm, key id and signature |

## agent-review-*.json

Writer: `signers/attest.py` (`cmd_review`). Signed. One per reviewed head.

| Key | Meaning |
|-----|---------|
| `record_type` | the profile's agent-review type |
| `metadata_ref` | reference to the review's metadata |
| `repository` | repository the review is for |
| `pr_number` | pull request number |
| `head_sha` | head commit reviewed |
| `base_sha` | base commit reviewed against |
| `verdict` | the review's verdict; the writer sets `PASS` |
| `issued_at` | time of issue |
| `expires_at` | time after which the record is void |
| `reviewer` | the observed reviewer session |
| `implementer` | the observed implementer session |
| `findings` | the review's findings |
| `summary` | one-paragraph summary |
| `negative_oracle` | result and evidence of the failing case |
| `execution_ref` | the review-execution record it points to |
| `attestation` | algorithm, key id and signature |

## review-execution-*.json

Writer: `signers/attest.py` (`cmd_execution`). Signed. Made from a signed agent review.

| Key | Meaning |
|-----|---------|
| `record_type` | the profile's review-execution type |
| `metadata_ref` | copied from the review's `execution_ref` |
| `state` | state of the run, `completed` when written |
| `verdict` | the review's verdict; the writer sets `PASS` |
| `issued_at` | time of issue |
| `completed_at` | time the run completed |
| `review_payload_sha256` | digest of the review's signed payload |
| `reviewer` | copied from the review |
| `implementer` | copied from the review |
| `observed_by` | what corroborated the sessions |
| `attestation` | algorithm, key id and signature |

## delivery.json

Writer: `pipeline/record_delivery.py`. Written after the merge, beside `packet.json`.

| Key | Meaning |
|-----|---------|
| `commit` | the merge commit |
| `packet_id` | copied from the packet record |
| `packet_sha256` | digest of the packet record's bytes |
| `record_type` | the profile's delivery type |

## queue-entry.json

Writer: `pipeline/merge_queue.py`. Unpinned. The merge queue's entry for the attempt, rewritten on each change.

| Key | Meaning |
|-----|---------|
| `pr`, `head`, `base` | the pull request, its head and its base |
| `arrived`, `since` | when it joined the queue and when it entered its phase |
| `phase` | its place in the queue |
| `attempt`, `paths` | the attempt folder and paths, when known |
| `state` | queued, rebasing, re-attesting, checking, or ejected |
| `reason` | why it was ejected, when it was |

## activation record

Writer: `signers/plan_approval.py` (`cmd_activation`). Unpinned. Signed. Written where `--out` says.

| Key | Meaning |
|-----|---------|
| `record_type` | the profile's activation type |
| `exempt` | pairs of `pr_number` and `head_sha` the gate lets through |
| `issued_at` | time of issue |
| `attestation` | algorithm, key id and signature |

## timing.md

Writer: `pipeline/stage_note.py`, run by `pipeline/stage_note.sh` from beside it in the same checkout. Unpinned.
One line per outermost stage of the job's runs, `<stage> <HH:MM>-<HH:MM> <ok|failed> exit <N>[ <key>=<value>]...`, and
a finish line last for a run that merged, installed or stopped. With a jobs folder in the profile, a writer that is
missing or exits non-zero leaves the run without its line and fails the stage: one `stage_note:` line on stderr names
the file and the fix, and the stage ends with exit 11, or keeps its own failing exit. A gap line of the writer's (no job
folder, `timing.md` not written) changes no exit.

## landed.md

Writer: `pipeline/record_merge.py`. Unpinned. The job's merges: the landing record, then one line per later merge.
