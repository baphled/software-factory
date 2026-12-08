#!/bin/bash
# next_red.sh SHA REPO [REPAIR_ENV] : exit 1 when the newest completed ci-next.yml push run for SHA has a "Test (...)"
# job that failed or timed out, naming the run and the jobs; 0 otherwise (no run, a run still going, a cancelled job
# such as a macOS runner that was never acquired, or a non-test job like Build); 2 when GitHub cannot be read.
# REPO is owner/name on the forge: there is no default. REPAIR_ENV, when given, is the variable that lets a repair
# delivery start on a red branch (the profile's checks.repair_env); the hint names it. ship.sh passes both.
# PLAN-SDLC-001/NEXTRED1 (D-SDLC-20): macOS runs on pushes to next, not on pull requests, so a red next must stop
# new work until it is repaired in its own PR.
set -uo pipefail
sha=$1; repo=${2:?usage: next_red.sh SHA REPO [REPAIR_ENV]}; repair_env=${3:-}
runs=$(gh api "repos/$repo/actions/runs?head_sha=$sha&event=push&status=completed&per_page=50" 2>&1) || {
  echo "NEXT STATE UNREADABLE for $sha: $runs" >&2; exit 2; }
run=$(printf '%s' "$runs" | python3 -c '
import json, sys
runs = [r for r in json.load(sys.stdin).get("workflow_runs", []) if r.get("path") == ".github/workflows/ci-next.yml"]
runs.sort(key=lambda r: r.get("created_at", ""))
print("%s %s" % (runs[-1]["id"], runs[-1].get("html_url", "")) if runs else "")') || { echo "NEXT STATE UNPARSABLE for $sha" >&2; exit 2; }
[[ -z $run ]] && exit 0
id=${run%% *}; url=${run#* }
jobs=$(gh api "repos/$repo/actions/runs/$id/jobs?per_page=100" 2>&1) || { echo "NEXT STATE UNREADABLE for run $id: $jobs" >&2; exit 2; }
red=$(printf '%s' "$jobs" | python3 -c '
import json, sys
for j in json.load(sys.stdin).get("jobs", []):
    if j.get("name", "").startswith("Test (") and j.get("conclusion") in ("failure", "timed_out"):
        print("  %s: %s" % (j["name"], j["conclusion"]))') || { echo "NEXT STATE UNPARSABLE for run $id" >&2; exit 2; }
[[ -z $red ]] && exit 0
echo "NEXT IS RED at $sha ($url):" >&2
printf '%s\n' "$red" >&2
if [[ -n $repair_env ]]; then echo "Repair next in its own PR first; ship that PR with $repair_env=$url." >&2
else echo "Repair next in its own PR first." >&2; fi
exit 1
