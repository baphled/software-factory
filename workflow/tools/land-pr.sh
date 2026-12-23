#!/bin/bash
# land-pr.sh WORKTREE BRANCH "TITLE" JOB (needs jobs/JOB/pr-body.md, to the PR template) : rebase on origin/next, push, open (or reuse) the PR into next, wait for both
# checks, squash-merge, wait for next's CI. Prints one line: "<job> #<pr> MERGED" or the failure. Never pushes next/main.
# A job that names a packet needs a title ending with that packet's bracket (exit 2, one line, before any push); after the
# merge pipeline/record_merge.py of the worktree writes the landed file (exit 9 after the MERGED line when it cannot;
# exit 1 when the title could not be checked at all).
set -uo pipefail
wt=$1 br=$2 title=$3 job=$4 R=baphled/software-factory
[[ -n $job && $job != */* && $job != *..* && $job != -* && $job != . ]] || { echo "refused job name '$job'" >&2; exit 2; }
[[ $title != *$'\n'* && $title != -* ]] || { echo "$job: refused title with a newline or a leading -" >&2; exit 2; }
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
w="$wt/pipeline/record_merge.py"
why=$(python3 -I "$w" --worktree "$wt" --job "$job" --jobs "$ws/jobs" --check-title="$title" 2>&1); rc=$?
if [[ $rc == 3 ]]; then echo "$job: refused title: ${why#record_merge: }" >&2; exit 2; fi
[[ $rc == 0 ]] || { echo "$job: title not checked, the worktree's record_merge.py exit $rc (a branch cut before the title mode needs a rebase on origin/next): $why" >&2; exit 1; }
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
  [[ $(gh pr view "$n" -R $R --json state -q .state) == MERGED ]] && { echo "$job #$n MERGED"; m=$n; break; }
done
if [[ -n ${m:-} ]]; then
  for i in 1 2 3 4 5; do sha=$(gh pr view "$m" -R $R --json mergeCommit -q .mergeCommit.oid); [[ $sha =~ ^[0-9a-f]{40}$ ]] && break; sha=; sleep 5; done
  git fetch -q origin; [[ -n $sha ]] && python3 -I "$w" --worktree "$wt" --pr "$m" --commit "$sha" --job "$job" --jobs "$ws/jobs" ||
    { echo "$job #$m: record not written; run: python3 -I pipeline/record_merge.py --worktree $wt --pr $m --commit <merge commit> --job $job"; exit 9; }
fi
for i in $(seq 1 60); do s=$(gh run list -R $R --branch next --limit 1 --json status,conclusion -q '.[0].status+" "+.[0].conclusion'); [[ $s == completed* ]] && break; sleep 15; done
echo "next CI: $s"
