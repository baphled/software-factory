#!/bin/bash
# Run one agent role as a named, persisted Pi session (observable by the admission signer).
# Usage: pi-review.sh AGENT CWD PROMPT_FILE [SESSION_ID]. Prints the session id, then the reply.
# The thinking level is the profile's (review.thinking). The model is the agent definition's, else REVIEW_MODEL's,
# else the one the project's profile gives a session whose agent file names none (review.agent_model): the profile of
# CWD, a worktree of the project (profile.sh, profile.py).
# One command for a whole turn, reviewer or planner (stages/03-open-pr.md):
#   pi-review.sh --turn [--slug SLUG] [--role ROLE] [--plan PLAN_FILE] [--branch BRANCH] [--session SID] \
#     AGENT CWD PROMPT_FILE
# It refuses (exit 2, pi not run) a CWD that is not a linked worktree of the profile's repository, is its release
# worktree or release branch, or, with a SLUG, is not on the delivery's branch (SLUG, or ending /SLUG, or BRANCH).
# It runs the turn (the legacy form above) in CWD, checks that the signer's observation (signers/
# session_observation.py) finds exactly that session under CWD (else exit 5, naming the stray file), and with a SLUG
# saves the reply as W/SLUG-ROLE.out and the session id as W/SLUG-ROLE.session (ROLE: review by default; rebase for
# the rebase confirmation; W is the profile's work folder, or with `evidence.deliveries = "store"` the folder
# delivery_dir.sh names, where a stopped turn also leaves SLUG-ROLE.exit; an unwritable folder stops the turn before pi
# runs). It ends with the next command. A stopped turn keeps its exit code (124), saves no session and, with a SLUG,
# leaves W/SLUG-ROLE.rerun, the record of its exit and its own arguments for a rerun (one a line, never --session); a
# passing turn removes the record. A record that cannot be written or removed changes no exit: one stderr line says so.
# Without a SLUG (a planner's turn) nothing is saved.
# A try of pi that fails on a network fault (exit 1 after the session id, a fault line and no verdict line) runs again
# on the same session, three tries at most, waiting 30 s then 60 s. A try that left a tool call in the session, or whose
# session file cannot be read, runs again only in the roles review, rebase and plan-review; in any other role the turn
# gives up at once. Out of tries, or when a profile fetch ran out of its own three tries, the turn exits 75, says so on
# stderr and prints `next: rerun: ...`: the command that runs it again on the same session, quoted as printed.
# A --turn runs with PI_REVIEW_PLAN_LINT=1, which hands pi `-e` and templates/pi/extensions/plan-lint-turn.ts: each plan
# file the turn writes comes back with the plan lint's lines in its own result. Without the hook the turn goes on.
# A plan-review turn (--role plan-review) takes --plan PLAN_FILE, and no other role does. Before the store folder is
# read or anything is written, the turn asks validate_plan.py --cut-applies PLAN_FILE whether the plan was created
# on or after the validator's cut date (TWO_LINES_FROM); a plan older than that is reviewed as today, with no lint.
# Any other answer runs plan_lint.py -- PLAN_FILE CWD first: a lint exit of 1 or 2 ends the turn with exit 3, the
# lint's lines on stderr after `pi-review --turn: plan lint refused PLAN_FILE`, pi not run and no file saved. The
# inner CI wait's value 3 is not this one: it still ends the turn with exit 1.
# PLAN_FILE is a path; a bare plan name with no such path in the starting folder is read from the plans folder.
# A prompt that holds the token @CI_RUN@ (review.rules does) is a review that trusts CI's full run: the token becomes the
# finished, green run of every required test job (checks.required, named with checks.red_job_prefix) on the head SHA the
# prompt's scope line names, read from GitHub; no such run on that exact head (none, another head's, red, or one still
# going after REVIEW_CI_WAIT seconds, default 1500) refuses the review: exit 1, pi not run. A prompt without the token
# is handed over as it is.
set -euo pipefail
HERE=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
turn_refuse() { echo "pi-review --turn: $1" >&2; exit "${2:-2}"; }
# The rerun line: from the caller's folder, this script, the session it made (when the caller gave none), then the
# caller's arguments, each quoted as bash prints it. A fault line is data and never runs.
turn_rerun() {
  local a; printf 'next: rerun: cd %q && %q --turn' "$PWD" "$HERE/pi-review.sh"
  [[ -z $sid || -n ${passed:-} ]] || printf ' --session %q' "$sid"
  for a in "${argv[@]}"; do printf ' %q' "$a"; done; echo
}
# Whether the session holds a tool call, as _pi_entries reads it (an assistant toolCall item, or a toolResult); no one
# readable file counts as one: a role that acts is not tried again on a guess.
tool_call() { python3 -I - "$HERE/../signers/session_observation.py" "$sid" << 'PY' 2>/dev/null
import os, sys
try:
    sys.path.insert(0, os.path.dirname(sys.argv[1]))
    import session_observation as so
    for entry in so._pi_entries(sys.argv[2]):
        message = entry.get("message") or {}
        if message.get("role") == "toolResult" or (message.get("role") == "assistant" and any(
                isinstance(item, dict) and item.get("type") == "toolCall" for item in message.get("content") or [])):
            sys.exit(0)
except Exception:  # no one readable file, or an entry of another shape
    sys.exit(0)
sys.exit(1)
PY
}
# The record of a stopped turn with a slug, `W/SLUG-ROLE.rerun`: the turn's exit, then its own arguments, each on a
# line (--slug, --role, --plan for a plan review, --branch when given, the agent, the worktree, PROMPT_FILE), for
# whatever runs the turn again; never --session. A relative --plan or PROMPT_FILE is made absolute: $PWD/ and the value
# as given. Written through a temporary name in W and renamed into place, so nothing reads a half record. A value
# holding a newline, or a W that cannot be written in, leaves no record and one stderr line; no exit changes here.
absolute() { local -n to=$1; [[ $2 == /* ]] && to=$2 || to=$PWD/$2; }
no_record() { echo "pi-review --turn: no rerun record: ${1:-$W/$slug-$role.rerun}" >&2; [[ -z ${RERUN_TMP:-} ]] || rm -f -- "$RERUN_TMP" 2>/dev/null; RERUN_TMP=; }
rerun_record() {  # $1 the turn's exit
  local plan_path prompt_path line tmp why
  absolute plan_path "$plan"; absolute prompt_path "$prompt"
  local -a lines=("$1" --slug "$slug" --role "$role")
  [[ $role != plan-review ]] || lines+=(--plan "$plan_path")
  [[ -z $branch ]] || lines+=(--branch "$branch")
  lines+=("$agent" "$cwd" "$prompt_path")
  for line in "${lines[@]}"; do [[ $line != *$'\n'* ]] || { no_record "a value holds a newline"; return; }; done
  tmp=$(mktemp "$W/.$slug-$role.rerun.XXXXXX" 2>&1) || { no_record "${tmp%%$'\n'*}"; return; }
  RERUN_TMP=$tmp; why=$(printf '%s\n' "${lines[@]}" 2>&1 > "$RERUN_TMP") \
    && why=$(mv -f -- "$RERUN_TMP" "$W/$slug-$role.rerun" 2>&1) && RERUN_TMP= || no_record "$why"
}
turn() {
  local slug= role=review branch= sid= plan= passed= rc=0 argv=("$@")
  local usage="usage: pi-review.sh --turn [--slug SLUG] [--role ROLE] [--plan PLAN_FILE] [--branch BRANCH]"
  usage+=" [--session SID] AGENT CWD PROMPT_FILE"
  while [[ ${1:-} == --* ]]; do
    [[ $# -ge 2 ]] || turn_refuse "$1 needs a value"
    case $1 in --slug) slug=$2;; --role) role=$2;; --plan) plan=$2;; --branch) branch=$2;; --session) sid=${passed:=$2};; *) turn_refuse "unknown option $1";; esac
    shift 2
  done
  [[ $# -eq 3 ]] || turn_refuse "$usage"
  [[ $role != plan-review || -n $plan ]] || turn_refuse "$usage (--role plan-review needs --plan PLAN_FILE)"
  [[ -z $plan || $role == plan-review ]] || turn_refuse "$usage (--plan goes with --role plan-review only)"
  local agent=$1 cwd=$2 prompt=$3 tok='^[A-Za-z0-9_][A-Za-z0-9._-]*$'
  [[ -z $slug || $slug =~ $tok ]] || turn_refuse "slug $slug must start with a letter, digit or _, then letters, digits, . _ -"
  [[ $role =~ $tok ]] || turn_refuse "role $role must start with a letter, digit or _, then letters, digits, . _ -"
  [[ -f $prompt ]] || turn_refuse "no prompt file $prompt"
  [[ -d $cwd ]] || turn_refuse "$cwd is not a worktree of the project"
  cwd=$(cd "$cwd" && pwd -P)
  local top gitdir common here_branch
  top=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null) || turn_refuse "$cwd is not a git worktree"
  [[ $(cd "$top" && pwd -P) == "$cwd" ]] || turn_refuse "$cwd is not the root of a git worktree"
  . "$HERE/profile.sh"; factory_try_load "$cwd" || rc=$?
  (( rc != 75 )) || { echo "pi-review --turn: gave up: the profile fetch ran out of tries; no turn run" >&2; turn_rerun; exit 75; }
  (( rc == 0 )) || exit "$rc"
  gitdir=$(git -C "$cwd" rev-parse --path-format=absolute --git-dir)
  common=$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir)
  [[ $gitdir != "$common" ]] || turn_refuse "$cwd is the main checkout, not a linked worktree of the project"
  [[ $(cd "$FACTORY_REPOSITORY_RELEASE_WORKTREE" 2>/dev/null && pwd -P) != "$cwd" ]] \
    || turn_refuse "$cwd is the release worktree"
  here_branch=$(git -C "$cwd" branch --show-current)
  [[ -n $here_branch ]] || turn_refuse "$cwd has a detached HEAD, not a delivery branch"
  [[ $here_branch != "$FACTORY_REPOSITORY_RELEASE_BRANCH" ]] || turn_refuse "$cwd is on the release branch $here_branch"
  if [[ -n $slug && $here_branch != "$slug" && $here_branch != */"$slug" && $here_branch != "$branch" ]]; then
    turn_refuse "$cwd is on branch $here_branch, not the branch of delivery $slug (pass --branch if it is)"
  fi
  if [[ $role == plan-review ]]; then  # no plan review starts on a plan the lint refuses
    local answer plans=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_PLANS
    [[ $plan == */* || -e $plan || ! -f $plans/$plan ]] || plan=$plans/$plan  # a bare name of the plans folder
    answer=$(python3 -I "$HERE/validate_plan.py" --cut-applies "$plan" 2>/dev/null) || answer=
    if [[ $answer != no ]]; then  # `no`: created before the validator's cut date, reviewed as today
      [[ -f $HERE/plan_lint.py ]] || turn_refuse "no plan_lint.py beside this script: no turn run" 3
      local lint
      lint=$(python3 -I "$HERE/plan_lint.py" -- "$plan" "$cwd" 2>&1) \
        || turn_refuse "plan lint refused $plan"$'\n'"${lint%$'\n'}" 3
    fi
  fi
  [[ -n $sid ]] || sid=$(python3 -c "import uuid;print(uuid.uuid7())")
  local out W=$FACTORY_PATHS_WORK store=0 try line note=
  local fault='^(Request timed out\.|Connection error\.|429 )|UND_ERR_CONNECT_TIMEOUT|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND'
  local verdict='^[[:space:]*#>]*([Vv][Ee][Rr][Dd][Ii][Cc][Tt]:|(APPROVE|REJECT|ACCEPT|REVISE)([^[:alpha:]]|$))'
  if [[ -n $slug && ${FACTORY_EVIDENCE_DELIVERIES:-work} == store ]]; then
    store=1; W=$("$HERE/delivery_dir.sh" "$slug") || exit 1
    [[ -w $W ]] || turn_refuse "$W is not writable: no turn run" 1
  fi
  if (( store )); then out=$(mktemp "$FACTORY_PATHS_SCRATCH/turn.XXXXXX"); else out=$(mktemp); fi
  TURN_OUT=$out; trap 'rm -f -- "$TURN_OUT" ${RERUN_TMP:+"$RERUN_TMP"}' EXIT
  for (( try = 1; try <= 3; try++ )); do  # each try is today's whole run, on the one session
    line=; rc=0; PI_REVIEW_PLAN_LINT=1 "$HERE/pi-review.sh" "$agent" "$cwd" "$prompt" "$sid" 2>&1 | tee "$out" || rc=${PIPESTATUS[0]}
    if (( rc == 1 )) && grep -q -a -x -F -- "$sid" "$out" && ! grep -q -a -E "$verdict" "$out"; then
      line=$(grep -a -m1 -E "$fault" "$out" || true)  # no fault line: grep's status must not end the turn here
      if [[ -n $line ]] && { [[ $role =~ ^(review|rebase|plan-review)$ ]] || ! tool_call; }; then
        (( try < 3 )) || break
        echo "pi-review --turn: try $try of 3 failed on a network fault (${line:0:200}); trying again in $(( try * 30 ))s with session $sid" >&2
        sleep $(( try * 30 )); continue
      fi
    fi
    (( rc != 75 )) || note="gave up on try $try of 3: the profile fetch ran out of tries; no verdict"
    break
  done
  (( rc != 1 )) || [[ -z $line ]] || note="gave up after $try tries on a network fault (${line:0:200}); no verdict"
  [[ -z $note ]] || { rc=75; echo "pi-review --turn: $note" >&2; }
  [[ $rc -eq 0 ]] || { [[ -z $slug ]] || { mkdir -p "$W"; cp -- "$out" "$W/$slug-$role.out"; (( ! store )) || printf '%s\n' "$rc" > "$W/$slug-$role.exit"; rerun_record "$rc"; }; [[ $rc -ne 75 ]] || turn_rerun; exit "$rc"; }
  python3 -I - "$HERE/../signers/session_observation.py" "$sid" "$cwd" << 'PY' \
    || { echo "pi-review --turn: session $sid is not the one observed under $cwd" >&2; exit 5; }
import glob, json, os, re, sys
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import session_observation as so
sid, cwd = sys.argv[2], sys.argv[3]
try:
    so.session_transcript(sid)  # exactly one file, its header binds the id, a model answered
    paths = glob.glob(os.path.join(glob.escape(so.store_path("pi")), "*", "*_%s.jsonl" % sid))
    with open(paths[0], encoding="utf-8") as handle:
        header = json.loads(handle.readline())
except (ValueError, OSError, IndexError) as error:
    near = glob.glob(os.path.join(glob.escape(so.store_path("pi")), "*", "*_%s.jsonl" % re.sub(r"[^0-9a-f-]", "", sid)))
    print("%s; stray session file(s): %s" % (error, ", ".join(near) or "none"), file=sys.stderr)
    sys.exit(1)
if os.path.realpath(header.get("cwd") or "") != cwd:
    print("stray session %s: started in %s, not %s" % (paths[0], header.get("cwd"), cwd), file=sys.stderr)
    sys.exit(1)
PY
  if [[ -n $slug ]]; then
    mkdir -p "$W"; cp -- "$out" "$W/$slug-$role.out"; printf '%s\n' "$sid" > "$W/$slug-$role.session"
    rm -f -- "$W/$slug-$role.rerun" 2>/dev/null || echo "pi-review --turn: $W/$slug-$role.rerun is left: the pass could not remove it" >&2
    echo "saved $W/$slug-$role.out and $W/$slug-$role.session"
    echo "next: python3 -I $FACTORY_PATHS_LINKS/delivery_status.py --worktree $cwd"
  else
    echo "next: session $sid ran in $cwd; pass --slug SLUG to save it with a delivery"
  fi
}
if [[ ${1:-} == --turn ]]; then shift; turn "$@"; exit 0; fi
agent=$1; cwd=$2; prompt=$3
sid=${4:-$(python3 -c "import uuid;print(uuid.uuid7())")}
def="$HOME/.pi/agent/agents/$agent.md"
[[ -f $def ]] || { echo "unknown agent $agent" >&2; exit 1; }
. "$HERE/profile.sh"; factory_load "$cwd"
body=$(mktemp); trap 'rm -f -- "$body"' EXIT
read -r model tools < <(python3 - "$def" "$body" << 'PY'
import sys, yaml
text = open(sys.argv[1]).read()
_, front, body = text.split("---", 2)
meta = yaml.safe_load(front) or {}
open(sys.argv[2], "w").write(body.lstrip())
tools = meta.get("tools") or []
if isinstance(tools, str):
    tools = [t.strip() for t in tools.split(",")]
print(meta.get("model") or "-", ",".join(tools) or "-")
PY
)
[[ $model != - ]] || model=$FACTORY_REVIEW_AGENT_MODEL  # the agent file names no model
model=${REVIEW_MODEL:-$model}
text=$(cat "$prompt")
if [[ $text == *@CI_RUN@* ]]; then
  head=$(grep -a -m1 '^Scope:' "$prompt" | grep -aom1 'head SHA [0-9a-f]\{40\}' | cut -d' ' -f3 || true)  # the scope line's head, not a title's
  [[ -n $head ]] || { echo "pi-review: the prompt asks for CI's run but names no head SHA: no review started" >&2; exit 1; }
  wanted=$(printf '%s\n' ${FACTORY_CHECKS_REQUIRED[@]+"${FACTORY_CHECKS_REQUIRED[@]}"} | grep -aF -- "$FACTORY_CHECKS_RED_JOB_PREFIX" || true)
  deadline=$((SECONDS + ${REVIEW_CI_WAIT:-1500}))
  while :; do
    rc=0; ci=$(WANTED=$wanted PREFIX=$FACTORY_CHECKS_RED_JOB_PREFIX python3 -I - "$FACTORY_REPOSITORY_SLUG" "$head" << 'PY'
import json, os, subprocess, sys
repo, head = sys.argv[1:3]
prefix = os.environ["PREFIX"]
wanted = [n for n in os.environ["WANTED"].splitlines() if n.startswith(prefix)]
def api(path):
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if done.returncode:
        print("GitHub unreadable: " + done.stderr.strip(), file=sys.stderr)
        sys.exit(3)
    return json.loads(done.stdout or "{}")
if not wanted:
    print("no required test job to cite in checks.required", file=sys.stderr)
    sys.exit(1)
runs = [r for r in api("repos/%s/actions/runs?head_sha=%s&per_page=50" % (repo, head)).get("workflow_runs", [])
        if r.get("head_sha") == head]
runs.sort(key=lambda r: r.get("created_at", ""), reverse=True)
jobs = {}
for run in runs:
    for job in api("repos/%s/actions/runs/%s/jobs?per_page=100" % (repo, run["id"])).get("jobs", []):
        jobs.setdefault(job.get("name"), job)  # the newest run's job of each name
lines = []
for name in wanted:
    job = jobs.get(name)
    if job is None or job.get("status") != "completed":
        print("no finished CI run of %s on %s yet" % (name, head), file=sys.stderr)
        sys.exit(3)
    if job.get("conclusion") != "success":
        print("CI is red on %s: %s is %s (%s)" % (head, name, job.get("conclusion"), job.get("html_url")), file=sys.stderr)
        sys.exit(1)
    lines.append("CI ran %s on %s and it passed: %s" % (name, head, job.get("html_url")))
print("\n".join(lines))
PY
    ) || rc=$?
    [[ $rc -eq 3 && $SECONDS -lt $deadline ]] || break
    sleep 30
  done
  case $rc in 0) ;; 3) echo "pi-review: no finished CI run on $head (or GitHub unreadable, see above): no review started" >&2; exit 1;; *) echo "pi-review: no review started" >&2; exit 1;; esac
  shopt -u patsub_replacement 2>/dev/null || true  # an & in the replacement stays an &
  text=${text//@CI_RUN@/$ci}
fi
args=(-p --session-id "$sid" --name "$agent" --model "$model" --thinking "$FACTORY_REVIEW_THINKING" --append-system-prompt "$body")
[[ $tools != - ]] && args+=(--tools "$tools")
echo "$sid"
if [[ ${PI_REVIEW_PLAN_LINT:-} == 1 ]]; then  # a --turn: every plan file the turn writes gets the plan lint's lines
  hook=$HERE/../templates/pi/extensions/plan-lint-turn.ts  # as built, not normalised: the missing-hook line shows it
  if [[ -f $hook ]]; then args+=(-e "$hook"); else echo "pi-review: no plan lint hook at $hook: the turn runs without it" >&2; fi
fi
# A review is time-boxed: one that has not reported within REVIEW_TIMEOUT seconds (default: review.review_timeout)
# is stopped and says so, instead of hanging the pipeline. Fixture commits must not use the operator's
# signing key (gpg waits ~20 s per commit inside a sandbox), so signing is switched off for the review.
export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=commit.gpgsign GIT_CONFIG_VALUE_0=false \
       GIT_CONFIG_KEY_1=tag.gpgsign GIT_CONFIG_VALUE_1=false
cd "$cwd"
rc=0; timeout --signal=TERM --kill-after=30 "${REVIEW_TIMEOUT:-$FACTORY_REVIEW_REVIEW_TIMEOUT}" pi "${args[@]}" "$text" </dev/null || rc=$?
if [[ $rc -eq 124 || $rc -eq 137 ]]; then
  echo "REVIEW TIMED OUT after ${REVIEW_TIMEOUT:-$FACTORY_REVIEW_REVIEW_TIMEOUT}s without a verdict (session $sid). See review-status.sh."
fi
exit $rc
