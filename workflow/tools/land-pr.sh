#!/bin/bash
# land-pr.sh WORKTREE BRANCH "TITLE" JOB (needs jobs/JOB/pr-body.md, to the PR template) : rebase on origin/next, push, open (or reuse) the PR into next, wait for both
# checks, squash-merge, wait for next's CI. Prints one line: "<job> #<pr> MERGED" or the failure. Never pushes next/main.
set -uo pipefail
wt=$1 br=$2 title=$3 job=$4 R=baphled/software-factory
[[ -n $job && $job != */* && $job != *..* && $job != -* && $job != . ]] || { echo "refused job name '$job'" >&2; exit 2; }
[[ $title != *$'\n'* ]] || { echo "$job: refused title with a newline" >&2; exit 2; }
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ws=${FACTORY_PLAN_HOME:-}; [[ -n $ws || ! -d $T/../jobs ]] || ws=$T/..
[[ -n $ws ]] && ws=$(cd "$ws" 2>/dev/null && pwd) || { echo "no workspace: set FACTORY_PLAN_HOME" >&2; exit 2; }
body=$ws/jobs/$job/pr-body.md
cd "$wt" || exit 2
# The PR body follows the template (.github/pull_request_template.md): jobs/JOB/pr-body.md, checked here and again on the live PR.
chk="$wt/pipeline/checks/pr_body.py"
[[ -f $body ]] || { echo "$job: no pr-body.md in the job folder (write it to the PR template)"; exit 1; }
python3 -I "$chk" --file "$body" >/dev/null || { echo "$job: pr-body.md does not follow the PR template"; exit 1; }
command -v gh >/dev/null || { echo "$job: gh not found"; exit 1; }
for attempt in 1 2 3; do
  git fetch -q origin && git rebase -q origin/next || { echo "$job: rebase conflict"; exit 1; }
  git push -q --force-with-lease -u origin "$br" 2>/dev/null
  n=$(gh pr list -R $R --head "$br" --json number -q '.[0].number')
  [[ -n $n ]] || n=$(gh pr create -R $R 2>/dev/null --base next --head "$br" --title "$title" --body-file "$body" 2>/dev/null | grep -o "[0-9]*$")
  gh pr view -R $R "$n" --json body -q .body > "$body.live"; python3 -I "$chk" --file "$body.live" >/dev/null || { rm -f "$body.live"; echo "$job #$n: PR body does not follow the template"; exit 1; }; rm -f "$body.live"
  sleep 60
  # The merge gate is the repository's CI jobs and its required checks. The admission publisher's own status contexts
  # (checks.admission_context in factory.toml at origin/next, and its `-shadow`, bare or `<project>/`-prefixed) are not a
  # gate until branch protection requires them: until then a pending or failing one is information, not a stop. The CI job
  # named "Merge Admission Result" is a real job and still gates.
  ctx=$(git -C "$wt" show origin/next:factory.toml 2>/dev/null | sed -n 's/^admission_context *= *"\([^"]*\)".*/\1/p' | head -1)
  [[ -n $ctx ]] || { echo "$job #$n: cannot read checks.admission_context from origin/next factory.toml"; exit 1; }
  gate() { awk -F'\t' -v c="$ctx" '{ b=$1; sub(/^[^\/]*\//, "", b) } b != c && b != c "-shadow"' <<<"$1"; }
  for i in $(seq 1 60); do o=$(gh pr checks -R $R "$n" 2>&1); g=$(gate "$o"); [[ -n $g ]] && ! grep -q pending <<<"$g" && break; sleep 15; done
  grep -q fail <<<"$g" && { echo "$job #$n: CI failed"; echo "$g" | grep fail; exit 1; }
  gh pr merge "$n" -R $R --squash --delete-branch >/dev/null 2>&1
  [[ $(gh pr view "$n" -R $R --json state -q .state) == MERGED ]] && { echo "$job #$n MERGED"; break; }
done
for i in $(seq 1 60); do s=$(gh run list -R $R --branch next --limit 1 --json status,conclusion -q '.[0].status+" "+.[0].conclusion'); [[ $s == completed* ]] && break; sleep 15; done
echo "next CI: $s"
