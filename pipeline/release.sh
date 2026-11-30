#!/bin/bash
# release.sh EVIDENCE_DIR WORKTREE : push the release merge to main with protection lifted, wait for
# the Release workflow (the bot pushes the release commit and tag), then restore protection. The
# restore runs on EVERY exit path.
set -uo pipefail
D=$1; WT=$2; R=baphled/FlowState
cd "$WT" || exit 1
HERE=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
log(){ echo "$(date -u +%H:%M:%S) $*" >> "$D/release.log"; }
# Refuse to start when there is nothing valid to restore: protection must never be lifted without it.
python3 -c 'import json,sys; assert isinstance(json.load(open(sys.argv[1])), dict)' "$D/main-protection-restore.json" 2>/dev/null \
  || { echo "release: $D/main-protection-restore.json is missing or not a valid JSON object; protection not lifted" >&2
       log "REFUSED: restore payload missing or invalid; protection not lifted"; exit 1; }
restore(){
  local rc=$? restored=0 verdict
  for attempt in 1 2 3 4 5; do
    if gh api -X PUT "repos/$R/branches/main/protection" --input "$D/main-protection-restore.json" > "$D/restore-put.json" 2>>"$D/release.log"; then
      log "PROTECTION RESTORED (attempt $attempt)"; restored=1; break
    fi
    sleep 5
  done
  [[ $restored == 1 ]] || log "RESTORE FAILED after 5 attempts — main is UNPROTECTED"
  # Read the live protection back and compare it with the payload; a restore that is not shown is an incident.
  if gh api "repos/$R/branches/main/protection" > "$D/main-protection-readback.json" 2>>"$D/release.log"; then
    verdict=$(python3 "$HERE/protection_compare.py" "$D/main-protection-restore.json" "$D/main-protection-readback.json")
  else
    verdict="READBACK FAILED: could not GET the live protection"
  fi
  [[ $restored == 1 ]] || verdict="RESTORE FAILED: main may be unprotected
$verdict"
  printf '%s\n' "$verdict" > "$D/protection-compare.txt"
  log "protection compare: $(printf '%s' "$verdict" | paste -sd';' -)"
  if [[ $restored != 1 || $verdict != MATCH ]]; then
    echo "release: PROTECTION NOT SHOWN RESTORED (see $D/protection-compare.txt)" >&2
    exit 6
  fi
  exit "$rc"
}
trap restore EXIT
SHA=$(git rev-parse HEAD)
log "release merge $SHA; lifting protection"
gh api -X DELETE "repos/$R/branches/main/protection" >> "$D/release.log" 2>&1 || { log "could not lift protection"; exit 1; }
log "pushing to main"
git push origin HEAD:main --no-verify >> "$D/release.log" 2>&1 || { log "push failed"; exit 1; }
log "pushed; waiting for the Release workflow on $SHA"
for i in $(seq 150); do
  S=$(gh run list -R "$R" --workflow Release --branch main --limit 5 --json status,conclusion,headSha --jq "[.[]|select(.headSha==\"$SHA\")][0]|\"\(.status) \(.conclusion)\"" 2>/dev/null)
  case "$S" in completed*) log "Release workflow: $S"; break;; esac
  sleep 12
done
case "$S" in "completed success") ;; *) log "Release workflow did not succeed: $S"; exit 2;; esac
git fetch -q origin main --tags
log "main is now $(git rev-parse origin/main) ($(git log -1 --format=%s origin/main)); latest tag $(git tag --sort=-creatordate | head -1)"
exit 0
