#!/bin/bash
# ship.sh WORKTREE SLUG MSGFILE SOURCE [amend] : commit through ai-commit, rebuild the record, gate, push.
set -euo pipefail
# Disk guard: a full disk shows up as "build failed". The Go build cache is regenerable.
free_kb=$(df --output=avail -k "$HOME" | tail -1 | tr -d " ")
if [ "${free_kb:-0}" -lt 5000000 ]; then echo "ship: under 5 GB free on $HOME; cleaning the Go build cache" >&2; go clean -cache; fi
P=$HOME/.cache/flowstate-pipeline; VENV=$(python3 -I "$P/profile.py" home --worktree "$1")/venv  # the home's: FACTORY_HOME or <project>/.factory
wt=$1; slug=$2; msg=$3; source=$4; mode=${5:-}
A=$HOME/Dropbox/FlowState/Metadata/attempts/$slug; REF="dropbox:/FlowState/Metadata/attempts/$slug/admission.json"
export TMPDIR=$(mktemp -d "$HOME/.cache/flowstate-scratch/ship.XXXXXX")
cd "$wt"; branch=$(git branch --show-current)
git fetch -q origin next; BASE=$(git rev-parse origin/next)
if [[ $mode == amend ]]; then
  # Rebase first: a soft reset onto a base that has moved would stage the
  # reversal of everything merged since (2026-11-21, caught by admission).
  # Staged or unstaged edits made on top of the commit are carried across the
  # rebase as a patch, because git will not rebase a dirty tree.
  if [[ $(git merge-base HEAD "$BASE") != "$BASE" ]]; then
    git add -A
    carry=$(mktemp "$HOME/.cache/flowstate-scratch/carry.XXXXXX")
    git diff --cached --binary HEAD > "$carry"
    git reset -q --hard HEAD
    git rebase -q "$BASE"
    [[ -s $carry ]] && git apply --index "$carry"
    rm -f -- "$carry"
  fi
  git reset -q --soft "$BASE"
fi
[[ $(git rev-parse HEAD) == "$BASE" ]] || { echo "worktree is not on current next" >&2; exit 1; }
# PLAN-SDLC-001/NEXTRED1: no new delivery while next is red. In-flight PRs (amend) are never blocked; the PR
# that repairs next ships with FLOWSTATE_REPAIR_NEXT=<red run url>, which is recorded in the attempt directory.
if [[ $mode != amend ]]; then
  red_rc=0; "$P/next_red.sh" "$BASE" || red_rc=$?
  [[ $red_rc -eq 2 ]] && { echo "ship: next state unreadable; not starting new work" >&2; exit 1; }
  if [[ $red_rc -ne 0 ]]; then
    [[ -n ${FLOWSTATE_REPAIR_NEXT:-} ]] || { echo "ship: next is red; not starting new work (see above)" >&2; exit 1; }
    mkdir -p "$A"; echo "$FLOWSTATE_REPAIR_NEXT" > "$A/next-red-repair.txt"
    echo "ship: repairing the red next run $FLOWSTATE_REPAIR_NEXT (recorded in next-red-repair.txt)" >&2
  fi
fi
mkdir -p "$A"; git add -A
python3 "$P/docs_precheck.py" "$wt" "$BASE" || { echo "ship: docs precheck failed: fix the lines above (nothing committed)" >&2; exit 1; }
python3 - "$A" "$BASE" "$REF" "$source" << 'PY'
import os, sys
sys.path.insert(0, os.path.expanduser('~/.cache/flowstate-pipeline'))
import json
import record_reads
a, base, ref, source = sys.argv[1:]
record = {
    'record_type': 'flowstate-project-metadata-v1', 'metadata_ref': ref, 'base_sha': base,
    'docs_pack_manifest_sha256': record_reads.pack_digest(),
    'attribution': record_reads.attribution(source),
    'dropbox_reads': record_reads.dropbox_reads(),
    'local_candidate': {'patch_path': 'pending', 'paths': {}},
}
json.dump(record, open(a + '/admission.json', 'w'), indent=2, sort_keys=True)
PY
python3 -B scripts/check_test_contract.py --base "$BASE" --worktree | tail -1
make ai-commit FILE="$msg" RECORD="$A/admission.json" 2>&1 | grep -a "lines,\|FAIL\|rror\|must be\|subject" | tail -4 || true
HEAD=$(git rev-parse HEAD); [[ $HEAD != "$BASE" ]] || { echo "commit failed" >&2; exit 1; }
python3 "$P/build_record.py" "$wt" "$HEAD" "$BASE" "$REF" "$A" "$source" "$P/$slug-records.json"
make check-code-contract BASE_SHA="$BASE" 2>&1 | tail -9
# The docs gate checks the committed tree; CI fails the whole build on it.
[[ -d node_modules ]] || npm ci --no-audit --no-fund >/dev/null 2>&1
make check-documentation BASE_SHA="$BASE" 2>&1 | grep -E "MD[0-9]+|Error|PASS" | tail -6
make check-documentation BASE_SHA="$BASE" >/dev/null 2>&1 || { echo "docs gate failed; not pushing" >&2; exit 1; }
# The CI-pinned linter, run on the repo's Go toolchain (the system Go is newer than the linter supports).
GOTOOLCHAIN=go$(sed -n 's/^go //p' go.mod) "$P/bin/golangci-lint" run --new-from-rev="$BASE" ./... 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -E "^[a-z].*\.go:[0-9]+|issues" | head -12
# Security scan before push, reported not blocking (owner rule 2026-12-02: gosec must not be a required gate).
# CI's Security Scan job enforces the repository policy on pull requests; locally the findings are review input.
sec_out=$(mktemp -d "$TMPDIR/security.XXXXXX")/report  # the gate creates it and refuses an existing one
timeout 480 python3 -B scripts/security_gate.py --base "$BASE" --output "$sec_out" > "$P/$slug-gosec.txt" 2>&1; src=$?
if [[ $src -eq 124 || $src -eq 137 ]]; then echo "gosec scan timed out after 8 minutes (advisory; reported, CI still scans)"; elif [[ $src -ne 0 ]]; then echo "gosec scan error (exit $src; advisory, reported below)"; fi
grep -a "^New findings\|^NEW " "$P/$slug-gosec.txt" | head -5 || true
if git diff --name-only "$BASE" HEAD | grep -qxE "go\.(mod|sum)"; then
  vuln=$(sed -n "s/^ *GOVULNCHECK_VERSION: *//p" .github/workflows/ci-next.yml | head -1 | tr -d "\"'")
  go run "golang.org/x/vuln/cmd/govulncheck@${vuln:-latest}" ./... || echo "govulncheck failed (reported; CI enforces it)" >&2
fi
# Capture the push output first, then filter it, so the filter can never interrupt the push.
push_log=$(mktemp "$TMPDIR/push.XXXXXX")
# The pre-push hook runs the full test suite while git holds the SSH connection open; on a busy machine
# GitHub closed the idle connection and the push died with SIGPIPE after the hook passed (2026-11-26).
# Keep the connection alive for the hook's duration, keeping any command the caller set.
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh} -o ServerAliveInterval=30 -o ServerAliveCountMax=40"
push_rc=0; PATH=$VENV/bin:$PATH FLOWSTATE_ADMISSION_RECORDS="$P/$slug-records.json" git push -f -u origin "$branch" > "$push_log" 2>&1 || push_rc=$?
grep -avE "^PASS|^OK|^ok" "$push_log" | grep -a "qualified\|rejected\|rror\|->\|FAIL" | tail -6 || true
[[ $push_rc -eq 0 ]] || { echo "push failed (exit $push_rc); full output in $push_log" >&2; exit 1; }
[[ $(git ls-remote origin "refs/heads/$branch" | cut -f1) == "$HEAD" ]] || { echo "push reported success but the remote branch is not at $HEAD" >&2; exit 1; }
echo "HEAD=$HEAD BASE=$BASE"
