#!/bin/bash
# approve.sh WORKTREE FINDINGS SLUG SLUG... : the batch form (four or more arguments): the same, once per slug in
# order, from the one plan-review session saved as W/<first slug>-plan-review.session; it stops at the first refusal,
# naming that slug, keeps the receipts already signed and signs nothing after. Three arguments are always the form below.
# approve.sh WORKTREE SLUG FINDINGS : sign the plan approval of this delivery's packet (stage 00's last step,
# after the plan-review turn, before stage 02). The project is the worktree's profile (profile.sh, profile.py):
# it is loaded beside this script, and names the home (the signer's Python is its virtualenv), the packet
# record's file name, and where the evidence and this delivery's state live. The session file
# W/<slug>-plan-review.session holds the plan reviewer's session id (pi-review.sh --turn saved it); without it
# nothing is signed; with `evidence.deliveries = "store"` W is the folder delivery_dir.sh names.
# It runs in a signer turn (pi-review.sh --turn --role sign): PI_SESSION_ID is the third session.
# FACTORY_SOURCE_WORKTREE is unset: the project's commands run from the home's trusted-src at
# the integration tip, never from this worktree. The exit is the signer's.
# With checks.label_kinds set, the plan the record names is read in full by pipeline/checks/plan_labels.py under the
# plain-name settings of the reviewed profile before anything is signed: a fault, or a plan or record it cannot read,
# stops here with exit 1 and no signature.
# Before that, for every slug and with or without checks.label_kinds, pipeline/checks/plan_installed.py judges the plan
# the record names (plan_ref, plan_sha256) by the index: it must be the newest installed revision of its plan (one row
# with its sha256, the file at those bytes, no later row), or approve.sh stops with exit 1, the check's line and
# `nothing is signed`, before the label check and the first signature.
# After the installed and label checks of every slug, and before the first signature, pipeline/checks/review_turns.py
# counts each slug's plan with the installed validator: a plan of more than four packets is signed one slug per turn,
# so a batch holding such a slug is refused, and a slug whose plan-review session another attempt's approval names.
# After that, once per run, pipeline/checks/review_weighs.py judges the plan review's last message in the same
# session: every path of the slugs' records' `allowed_paths` must be weighed in a WEAKENS/STRENGTHENS: section, or
# approve.sh stops with exit 1, the check's line and `nothing is signed`. A plan created before 2026-12-26 passes.
set -euo pipefail
(( $# >= 3 )) || { echo "usage: approve.sh WORKTREE SLUG FINDINGS | approve.sh WORKTREE FINDINGS SLUG SLUG..." >&2; exit 2; }
wt=$1
if (( $# == 3 )); then slugs=("$2"); findings=$3; else findings=$2; slugs=("${@:3}"); fi
slug=${slugs[0]}  # the plan-review session is the first slug's
tok='^[A-Za-z0-9_][A-Za-z0-9._-]*$'  # as pi-review.sh names a slug: no slash or dot-dot, so it cannot leave W or the attempts folder
for one in "${slugs[@]}"; do
  [[ $one =~ $tok ]] || { echo "approve: slug '$one' must start with a letter, digit or _, then letters, digits, . _ -" >&2; exit 2; }
done
(( ${#slugs[@]} == $(printf '%s\n' "${slugs[@]}" | LC_ALL=C sort -u | wc -l) )) || { echo "approve: a slug is named twice: one receipt per slug" >&2; exit 2; }
wt=$(readlink -f "$wt")  # absolute: the plan check reads the policy files under it after the cd below
[[ $findings == /* ]] || findings=$PWD/$findings  # resolved before the working folder changes
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/stage_note.sh"; stage_begin approve "$wt" "${slugs[@]}"; trap 'stage_end $?' EXIT
AT=$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")/signers/attest.py  # the signer, beside the pipeline
PY=$FACTORY_HOME/venv/bin/python  # the home's virtualenv
W=$FACTORY_PATHS_WORK
[[ ${FACTORY_EVIDENCE_DELIVERIES:-work} != store ]] || W=$("$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/delivery_dir.sh" "$slug") || exit 1  # the store's folder
sidfile=$W/$slug-plan-review.session
sid=$(cat "$sidfile" 2>/dev/null || true)
[[ $sid =~ ^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ ]] || { echo "approve: no plan-review session id in $sidfile: run the plan-review turn first (pipeline/pi-review.sh --turn --slug $slug --role plan-review --plan PLAN_FILE PLAN_REVIEWER WORKTREE PROMPT_FILE)" >&2; exit 1; }
[[ -n ${PI_SESSION_ID:-} ]] || { echo "approve: PI_SESSION_ID is unset: approve.sh signs only in a signer turn (pipeline/pi-review.sh --turn --slug $slug --role sign factory-signer WORKTREE PROMPT_FILE)" >&2; exit 1; }
plan_check() {
  here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
  plan=$(python3 -I -c 'import json, os, sys; record = json.load(open(sys.argv[1])); print(os.path.basename(record["plan_ref"]));
print(record.get("plan_sha256") or "")' "$A/$FACTORY_RECORDS_PACKET_FILE" 2>/dev/null) || plan=  # two lines: the plan's name, its sha256
  planfile=${plan%%$'\n'*}; plansha=${plan#*$'\n'}
  [[ -n $planfile && $planfile != .* ]] || { echo "approve: the packet record $A/$FACTORY_RECORDS_PACKET_FILE names no plan (plan_ref): nothing is signed" >&2; exit 1; }
  plans=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_PLANS
  python3 -I "$here/checks/plan_installed.py" --plans "$plans" --index "$FACTORY_EVIDENCE_PLAN_INDEX" \
      --validator "$FACTORY_EVIDENCE_PLAN_VALIDATOR" --plan="$planfile" --sha256="$plansha" >/dev/null || {
    echo "approve: $slug: the plan $planfile fails the installed check: nothing is signed" >&2; exit 1; }
  if [[ -n ${FACTORY_CHECKS_LABEL_KINDS//[[:space:]]/} ]]; then
    args=(--kinds "$FACTORY_CHECKS_LABEL_KINDS" --plan "$plans/$planfile" --plans "$plans" --policy "$wt/$FACTORY_ADMISSION_POLICY"
          --plain-names "$FACTORY_CHECKS_PLAIN_NAMES" --bare-code-limit "$FACTORY_CHECKS_BARE_CODE_LIMIT"
          --not-codes "$FACTORY_CHECKS_NOT_CODES")
    [[ -z $FACTORY_CHECKS_COMMIT_POLICY || ! -r $wt/$FACTORY_CHECKS_COMMIT_POLICY ]] || args+=(--commit-policy "$wt/$FACTORY_CHECKS_COMMIT_POLICY")
    python3 -I "$here/checks/plan_labels.py" "${args[@]}" >/dev/null || { echo "approve: the plan $planfile fails the plain-name check: nothing is signed" >&2; exit 1; }
  fi
  weigh+=(--plan "$plans/$planfile" --packet "$A/$FACTORY_RECORDS_PACKET_FILE")  # kept for the weighing check: the next slug overwrites planfile
}
unset FACTORY_SOURCE_WORKTREE  # the commands run from trusted-src, not the delivering worktree
# The signer reads the working folder's repository to find the project (runner/common.py): run it in the worktree.
cd "$wt"
weigh=()  # every slug's plan and record, for the weighing check
for slug in "${slugs[@]}"; do A=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$slug; plan_check; done
python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/review_turns.py" \
    --plans "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_PLANS" --session "$sid" \
    --attempts "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS" "${slugs[@]}" >/dev/null || {
  echo "approve: nothing is signed: a large plan is signed one slug per plan-review turn" >&2; exit 1; }
python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/review_weighs.py" --session "$sid" "${weigh[@]}" >/dev/null || {
  echo "approve: the plan review does not weigh every path: nothing is signed" >&2; exit 1; }
for slug in "${slugs[@]}"; do
  A=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$slug
  "$PY" "$AT" plan-approval --packet "$A/$FACTORY_RECORDS_PACKET_FILE" --reviewer-session "$sid" \
      --verdict ACCEPT --findings "$findings" --delivered-commit "" | tail -1 || {
    code=$?; (( ${#slugs[@]} == 1 )) || echo "approve: $slug was refused: nothing after it is signed" >&2; exit $code; }
  if (( ${#slugs[@]} == 1 )); then label=; else label="$slug "; fi
  echo "approve: ${label}signed in signer session $PI_SESSION_ID" >&2  # the signer session is checked, never written into the receipt
done
