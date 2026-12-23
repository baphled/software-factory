#!/bin/bash
# factory software VERB [ARGS] : one entry point to the software factory, from any directory.
#   resume              print the session brief: rules to read, the project's state, job status, deliveries, worktree
#   detect              name this project's state (read-only, offline) and the next command (factory_detect.py)
#   init --defaults F   write factory.toml from the reviewed profile F, uncommitted; print the rest (factory_init.py)
#   status [--all] [--forge]  where each delivery stands and its next command (delivery_status.py), then each merged packet with no record (merged_records.py, offline)
#   next [PLAN_FILE]    name the next ready packet, its command and what blocks the rest (next_packet.py)
#   plans               print each plan's title, kind and status, with its receipt count (plan_list.py; read-only)
#   index [--format md] print the rows of the plan index's Dataview block (plan_rows.py; read-only)
#   release-due [--json] [--offline]  is a release due, and how big (release_explain.py over release_due.py; reads, never fetches)
#   release-sync [--tag vX.Y.Z]  move the live checkout to a release tag and reinstall (live_sync.py)
#   jobs                where each planned job stands (the plan folder's _tools/status.py, else workflow/tools/status.py)
#   delivery SLUG [WT]  start a delivery's glue files (new-delivery.sh)
#   project ARGS...     make or check a project (new-project.sh)
#   check               run the factory's own tests (make check)
#   install [--force]   link the command and every bundled Pi file in templates/pi/bundle.json under $HOME (bundle.py)
#   bundle [--check]    read-only: each bundled file's state per runtime; --check exits 1 on drift
#   export DIR [--runtime R] [--force]  copy R's bundled files (default pi) into DIR, with bundle.json and SHA256SUMS
# resume, status, next, plans, index, jobs and release-due name their project from git (factory_project.py); --project SLUG or FACTORY_PROJECT overrides.
# Read-only except init, delivery, project, install, export (writes only DIR) and release-sync. Exit 1: install or init refused (install: a linked
# worktree, a file that differs; nothing written, --force replaces it), bundle --check found drift or export was refused. Exit 2: bad arguments.
# A leading repeated `software` (`factory software software VERB`, from the /factory prompt) is dropped once.
set -euo pipefail
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")"); repo=$(dirname "$here")
usage() { sed -n '2,${/^#/!q;p}' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2; }
[[ ${1:-} == software ]] || usage
shift; if [[ ${1:-} == software ]]; then shift; fi
verb=${1:-resume}; [[ $# -gt 0 ]] && shift
proj=${FACTORY_PROJECT:-}; rest=()
while [[ $# -gt 0 ]]; do  # --project SLUG is for the verbs that read the project
  if [[ $1 == --project && $# -gt 1 && $verb =~ ^(resume|status|next|plans|index|jobs|release-due|release-sync)$ ]]; then proj=$2; shift 2
  else rest+=("$1"); shift; fi
done
set -- ${rest[@]+"${rest[@]}"}
# release_lines WORK: whether a release is due, then the live checkout against the latest tag and the newest notice
release_lines() {
  local out
  out=$(python3 -I "$here/release_due.py" --worktree "$1" --offline 2>/dev/null | head -1) && [[ -n $out ]] && echo "$out"
  python3 -I "$here/live_sync.py" --worktree "$1" --report 2>/dev/null || echo "(release status unavailable)"
}
# runs_plan: the plan's script runs only for FACTORY_PLAN_HOME or an installed home (source.toml, no tracked file)
runs_plan() { local h; h=$(resolve home); [[ -f $plan/_tools/status.py && ( -n ${FACTORY_PLAN_HOME:-} ||
  ( -f $h/source.toml && -z $(git -C "$h" ls-files -- . 2>/dev/null | head -c1) ) ) ]]; }
# plan_jobs [ARG...]: the plan's own script first; else, for a plan folder with jobs/, the repository's, given the folder
plan_jobs() {
  if runs_plan; then (cd "$plan" && python3 -I _tools/status.py "$@")
  elif [[ ! -f $plan/_tools/status.py && -d $plan/jobs ]]; then
    [[ -f $repo/workflow/tools/status.py ]] || { echo "(job status unavailable)"; return 0; }
    python3 -I "$repo/workflow/tools/status.py" "${plan/#-/./-}" "$@"
  else echo "no jobs folder for $(resolve slug)"; fi
}
# resolve KEY: the project's value (slug, plan, worktree), or its one-line refusal on stderr and exit 2
resolve() { python3 -I "$here/factory_project.py" ${proj:+--project "$proj"} --start "$PWD" --print "$1" 2>&1; }
case $verb in
  resume)
    refusal=; plan=$(resolve plan) && work=$(resolve worktree) || { refusal=$plan; plan=; }
    [[ -n $plan ]] && { note=$(resolve note); [[ -z $note ]] || echo "$note" >&2; }
    echo "== software-factory: read first =="
    echo "$repo/AGENTS.md   (routes to stages/ by what just happened)"
    echo "$repo/workflow/CONTEXT.md   (the stages that make a change)"
    [[ -n $plan ]] && echo "$plan/AGENTS.md   (the plan, jobs and evidence)"
    echo; echo "== project =="
    python3 -I "$here/factory_detect.py" 2>&1 || echo "project: not checked"
    echo; echo "== jobs =="  # a project with no profile still gets this heading, then its one refusal line
    [[ -z $refusal ]] || { echo "$refusal" >&2; exit 2; }
    plan_jobs || echo "(job status unavailable)"
    echo; echo "== deliveries (this worktree's profile) =="
    if ! python3 -I "$here/delivery_status.py" --worktree "$work" 2>&1; then
      top=$(git -C "$PWD" rev-parse --show-toplevel 2>/dev/null || true)
      if [[ -n $top && -f $top/factory.toml ]]; then echo "(delivery status failed)"
      else echo "(no profile here: run from a worktree with factory.toml)"; fi
    fi
    echo; echo "== next packet =="
    python3 -I "$here/next_packet.py" --worktree "$work" --jobs "$plan/jobs" 2>&1 || echo "(next packet unavailable)"
    echo; echo "== release =="; release_lines "$work"
    echo; echo "== this worktree =="
    git -C "$PWD" branch --show-current 2>/dev/null || true
    git -C "$PWD" status --short 2>/dev/null | head -10 || true ;;
  detect) exec python3 -I "$here/factory_detect.py" "$@" ;;
  init) exec python3 -I "$here/factory_init.py" "$@" ;;
  status) work=$(resolve worktree) || { echo "$work" >&2; exit 2; }
    note=$(resolve note); [[ -z $note ]] || echo "$note" >&2
    [[ $# -gt 0 ]] && exec python3 -I "$here/delivery_status.py" --worktree "$work" "$@"
    code=0; table=$(python3 -I "$here/delivery_status.py" --worktree "$work") || code=$?
    [[ $code -ne 0 ]] || release_lines "$work"  # the release lines come before the table
    if [[ $code -eq 0 ]]; then  # then each merged packet with no record; the check's exit is never this command's
      if ! plan=$(resolve plan); then echo "merged records: not checked (no plan folder)"
      elif [[ ! -f $here/checks/merged_records.py ]]; then echo "merged records: not checked (absent)"
      else
        check=$(python3 -I "$here/checks/merged_records.py" --worktree "$work" --jobs "$plan/jobs" --offline 2>/dev/null |
                tr -d '\000-\011\013-\037\177') && check_code=0 || check_code=$?
        case $check_code in 1) [[ -z $check ]] || printf '%s\n' "$check" ;; 0) ;; *) echo "merged records: not checked (exit $check_code)" ;; esac
      fi
    fi
    [[ -z $table ]] || printf '%s\n' "$table"; exit "$code" ;;
  next) work=$(resolve worktree) || { echo "$work" >&2; exit 2; }
    plan=$(resolve plan) || { echo "$plan" >&2; exit 2; }
    exec python3 -I "$here/next_packet.py" --worktree "$work" --jobs "$plan/jobs" "$@" ;;
  plans) work=$(resolve worktree) || { echo "$work" >&2; exit 2; }
    exec python3 -I "$here/plan_list.py" --worktree "$work" "$@" ;;
  index) work=$(resolve worktree) || { echo "$work" >&2; exit 2; }
    exec python3 -I "$here/plan_rows.py" --worktree "$work" "$@" ;;
  release-sync) work=$(resolve worktree) || { echo "$work" >&2; exit 2; }
    exec python3 -I "$here/live_sync.py" --worktree "$work" "$@" ;;
  release-due) work=$(resolve worktree) || { echo "$work" >&2; exit 2; }
    exec python3 -B -I "$here/release_explain.py" --worktree "$work" "$@" ;;
  jobs) plan=$(resolve plan) || { echo "$plan" >&2; exit 2; }
    plan_jobs "$@" ;;
  delivery) [[ $# -eq 1 ]] && set -- "$1" "$PWD"; exec "$here/new-delivery.sh" "$@" ;;
  project) exec "$here/new-project.sh" "$@" ;;
  install) exec python3 -I "$here/bundle.py" install --root "$repo" "$@" ;;
  bundle) exec python3 -I "$here/bundle.py" list --root "$repo" "$@" ;;
  export) exec python3 -I "$here/bundle.py" export "$@" --root "$repo" ;;
  check) cd "$repo" && exec make check ;;
  *) usage ;;
esac
