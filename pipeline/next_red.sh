#!/bin/bash
# next_red.sh SHA REPO [REPAIR_ENV] : exit 1 when the newest completed push run of the profile's workflow for SHA has
# a job named with the profile's prefix (empty: any job) that failed or timed out, naming the run and the jobs; 0 otherwise (no run, a
# run still going, a cancelled job such as a runner that was never acquired, or a job with another name like the
# build); 2 when GitHub cannot be read or the profile's values are not in the environment.
# REPO is owner/name on the forge: there is no default. REPAIR_ENV, when given, is the variable that lets a repair
# delivery start on a red branch (the profile's checks.repair_env); the hint names it. ship.sh passes both.
# The profile's checks.workflow, checks.red_job_prefix and repository.integration_branch (the messages name it) come
# from the environment the loaded profile is exported into (profile.sh): ship.sh has loaded it.
# PLAN-SDLC-001/NEXTRED1 (D-SDLC-20): some jobs run only on pushes to the integration branch, not on pull requests,
# so a red branch must stop new work until it is repaired in its own PR.
set -uo pipefail
sha=$1; repo=${2:?usage: next_red.sh SHA REPO [REPAIR_ENV]}; repair_env=${3:-}
# An empty checks.red_job_prefix is allowed and means every job of the workflow; it must still be exported.
[[ -v FACTORY_CHECKS_RED_JOB_PREFIX ]] || { echo "next_red.sh: FACTORY_CHECKS_RED_JOB_PREFIX is not set (the profile's value, exported by profile.sh)" >&2; exit 2; }
for name in FACTORY_CHECKS_WORKFLOW FACTORY_REPOSITORY_INTEGRATION_BRANCH; do
  [[ -n ${!name:-} ]] || { echo "next_red.sh: $name is not set (the profile's value, exported by profile.sh)" >&2; exit 2; }
done
integ=$FACTORY_REPOSITORY_INTEGRATION_BRANCH
runs=$(gh api "repos/$repo/actions/runs?head_sha=$sha&event=push&status=completed&per_page=50" 2>&1) || {
  echo "${integ^^} STATE UNREADABLE for $sha: $runs" >&2; exit 2; }
run=$(printf '%s' "$runs" | python3 -c '
import json, os, sys
runs = [r for r in json.load(sys.stdin).get("workflow_runs", []) if r.get("path") == os.environ["FACTORY_CHECKS_WORKFLOW"]]
runs.sort(key=lambda r: r.get("created_at", ""))
print("%s %s" % (runs[-1]["id"], runs[-1].get("html_url", "")) if runs else "")') || { echo "${integ^^} STATE UNPARSABLE for $sha" >&2; exit 2; }
[[ -z $run ]] && exit 0
id=${run%% *}; url=${run#* }
jobs=$(gh api "repos/$repo/actions/runs/$id/jobs?per_page=100" 2>&1) || { echo "${integ^^} STATE UNREADABLE for run $id: $jobs" >&2; exit 2; }
red=$(printf '%s' "$jobs" | python3 -c '
import json, os, sys
for j in json.load(sys.stdin).get("jobs", []):
    if j.get("name", "").startswith(os.environ["FACTORY_CHECKS_RED_JOB_PREFIX"]) and j.get("conclusion") in ("failure", "timed_out"):
        print("  %s: %s" % (j["name"], j["conclusion"]))') || { echo "${integ^^} STATE UNPARSABLE for run $id" >&2; exit 2; }
[[ -z $red ]] && exit 0
echo "${integ^^} IS RED at $sha ($url):" >&2
printf '%s\n' "$red" >&2
if [[ -n $repair_env ]]; then echo "Repair $integ in its own PR first; ship that PR with $repair_env=$url." >&2
else echo "Repair $integ in its own PR first." >&2; fi
exit 1
