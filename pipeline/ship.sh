#!/bin/bash
# ship.sh WORKTREE SLUG MSGFILE SOURCE [amend] : commit through ai-commit, rebuild the record, gate, push.
# The project is the worktree's profile (profile.sh, profile.py): its home, its evidence folder and references,
# its record types and file names, the variable that lets a repair delivery start on a red branch, the one that
# names the records during a push, and where the scripts, the delivery's state, the scratch and the tools live.
set -euo pipefail
# Disk guard: a full disk shows up as "build failed". The Go build cache is regenerable.
free_kb=$(df --output=avail -k "$HOME" | tail -1 | tr -d " ")
if [ "${free_kb:-0}" -lt 5000000 ]; then echo "ship: under 5 GB free on $HOME; cleaning the Go build cache" >&2; go clean -cache; fi
wt=$1; slug=$2; msg=$3; source=$4; mode=${5:-}
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
VENV=$FACTORY_HOME/venv  # the home's virtualenv: the push runs with it on the path
L=$FACTORY_PATHS_LINKS; W=$FACTORY_PATHS_WORK; T=$FACTORY_PATHS_TOOLS; S=$FACTORY_PATHS_SCRATCH  # scripts; this delivery's state; the linter; temporary files
A=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$slug  # this delivery's folder
REF=$FACTORY_EVIDENCE_REF_PREFIX/$FACTORY_EVIDENCE_ATTEMPTS/$slug/$FACTORY_RECORDS_ADMISSION_FILE  # its reference
export TMPDIR=$(mktemp -d "$S/ship.XXXXXX")
cd "$wt"; branch=$(git branch --show-current)
git fetch -q origin next; BASE=$(git rev-parse origin/next)
if [[ $mode == amend ]]; then
    # Rebase first: a soft reset onto a base that has moved would stage the
    # reversal of everything merged since (2026-11-21, caught by admission).
    # Staged or unstaged edits made on top of the commit are carried across the
    # rebase as a patch, because git will not rebase a dirty tree.
    if [[ $(git merge-base HEAD "$BASE") != "$BASE" ]]; then
      git add -A
      carry=$(mktemp "$S/carry.XXXXXX")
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
# that repairs next ships with the profile's repair variable (checks.repair_env) set to the red run's url, which
# is recorded in the attempt directory under the profile's note (checks.repair_note).
if [[ $mode != amend ]]; then
  red_rc=0; "$L/next_red.sh" "$BASE" "$FACTORY_REPOSITORY_SLUG" "$FACTORY_CHECKS_REPAIR_ENV" || red_rc=$?
  [[ $red_rc -eq 2 ]] && { echo "ship: next state unreadable; not starting new work" >&2; exit 1; }
  if [[ $red_rc -ne 0 ]]; then
    repair=${!FACTORY_CHECKS_REPAIR_ENV:-}
    [[ -n $repair ]] || { echo "ship: next is red; not starting new work (see above)" >&2; exit 1; }
    mkdir -p "$A"; echo "$repair" > "$A/$FACTORY_CHECKS_REPAIR_NOTE"
    echo "ship: repairing the red next run $repair (recorded in $FACTORY_CHECKS_REPAIR_NOTE)" >&2
  fi
fi
mkdir -p "$A"; git add -A
python3 "$L/docs_precheck.py" "$wt" "$BASE" || { echo "ship: docs precheck failed: fix the lines above (nothing committed)" >&2; exit 1; }
# The pending admission record the commit step references: the profile's identity with no paths yet (build_record.py).
python3 "$L/build_record.py" --pending "$wt" "$BASE" "$REF" "$A" "$source"
AFILE=$A/$FACTORY_RECORDS_ADMISSION_FILE
python3 -B scripts/check_test_contract.py --base "$BASE" --worktree | tail -1
make ai-commit FILE="$msg" RECORD="$AFILE" 2>&1 | grep -a "lines,\|FAIL\|rror\|must be\|subject" | tail -4 || true
HEAD=$(git rev-parse HEAD); [[ $HEAD != "$BASE" ]] || { echo "commit failed" >&2; exit 1; }
python3 "$L/build_record.py" "$wt" "$HEAD" "$BASE" "$REF" "$A" "$source" "$W/$slug-records.json"
make check-code-contract BASE_SHA="$BASE" 2>&1 | tail -9
# The docs gate checks the committed tree; CI fails the whole build on it.
[[ -d node_modules ]] || npm ci --no-audit --no-fund >/dev/null 2>&1
make check-documentation BASE_SHA="$BASE" 2>&1 | grep -E "MD[0-9]+|Error|PASS" | tail -6
make check-documentation BASE_SHA="$BASE" >/dev/null 2>&1 || { echo "docs gate failed; not pushing" >&2; exit 1; }
# The CI-pinned linter, run on the repo's Go toolchain (the system Go is newer than the linter supports).
GOTOOLCHAIN=go$(sed -n 's/^go //p' go.mod) "$T/bin/golangci-lint" run --new-from-rev="$BASE" ./... 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -E "^[a-z].*\.go:[0-9]+|issues" | head -12
# Security scan before push, reported not blocking (owner rule 2026-12-02: gosec must not be a required gate).
# CI's Security Scan job enforces the repository policy on pull requests; locally the findings are review input.
sec_out=$(mktemp -d "$TMPDIR/security.XXXXXX")/report  # the gate creates it and refuses an existing one
timeout 480 python3 -B scripts/security_gate.py --base "$BASE" --output "$sec_out" > "$W/$slug-gosec.txt" 2>&1; src=$?
if [[ $src -eq 124 || $src -eq 137 ]]; then echo "gosec scan timed out after 8 minutes (advisory; reported, CI still scans)"; elif [[ $src -ne 0 ]]; then echo "gosec scan error (exit $src; advisory, reported below)"; fi
grep -a "^New findings\|^NEW " "$W/$slug-gosec.txt" | head -5 || true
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
export "$FACTORY_COMMANDS_RECORDS_ENV=$W/$slug-records.json"  # the profile's variable names the records file for the push
push_rc=0; PATH="$VENV/bin:$PATH" git push -f -u origin "$branch" > "$push_log" 2>&1 || push_rc=$?
grep -avE "^PASS|^OK|^ok" "$push_log" | grep -a "qualified\|rejected\|rror\|->\|FAIL" | tail -6 || true
[[ $push_rc -eq 0 ]] || { echo "push failed (exit $push_rc); full output in $push_log" >&2; exit 1; }
[[ $(git ls-remote origin "refs/heads/$branch" | cut -f1) == "$HEAD" ]] || { echo "push reported success but the remote branch is not at $HEAD" >&2; exit 1; }
echo "HEAD=$HEAD BASE=$BASE"
