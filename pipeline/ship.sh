#!/bin/bash
# ship.sh WORKTREE SLUG MSGFILE SOURCE [amend] : commit through the project's commit command, rebuild the record,
# gate, push.
# The project is the worktree's profile (profile.sh, profile.py): its home, its evidence folder and references,
# its record types and file names, the remote and the integration branch, the variable that lets a repair delivery
# start on a red branch, the one that names the records during a push, where the scripts, the delivery's state and
# the scratch live, its gates (pre-commit, then pre-push: gates.py runs them) and its commit, push and free_disk
# commands (gates.py runs those too, the built-in commit and push when the profile gives none).
# With `evidence.deliveries = "store"` the delivery's files (the records file, a gate's log) go to the folder
# delivery_dir.sh names, and the gates' and the push's output is kept by the digest rule (keep_log below); the
# scratch is removed on exit. With the key off nothing changes.
set -euo pipefail
wt=$1; slug=$2; msg=$3; source=$4; mode=${5:-}
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/stage_note.sh"; stage_begin ship "$wt" "$slug"; trap 'stage_end $? head=${HEAD:-}' EXIT
# The plain-name check of the commit subject (the message file's first line: a trailer is a later line), before the
# disk guard, the fetch and the amend rebase, so a refusal changes nothing. It runs only when the reviewed profile
# sets label kinds; the commit policy is the worktree's file, skipped when it is missing (as approve.sh does).
if [[ -n ${FACTORY_CHECKS_LABEL_KINDS//[[:space:]]/} ]]; then
  subject=$(head -n 1 -- "$msg") || { echo "ship: the message file $msg cannot be read: nothing committed" >&2; exit 1; }
  args=(--kinds "$FACTORY_CHECKS_LABEL_KINDS" --plain-names "$FACTORY_CHECKS_PLAIN_NAMES" --not-codes "$FACTORY_CHECKS_NOT_CODES")
  [[ -z $FACTORY_CHECKS_COMMIT_POLICY || ! -r $wt/$FACTORY_CHECKS_COMMIT_POLICY ]] || args+=(--commit-policy "$wt/$FACTORY_CHECKS_COMMIT_POLICY")
  python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/plan_labels.py" "${args[@]}" --subject="$subject" \
    || { echo "ship: the commit subject fails the plain-name check: write plain words, a code only in a bracket at the end (nothing committed)" >&2; exit 1; }
fi
A=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$slug  # this delivery's folder
# A merged delivery's records are never rewritten: its delivery note (written at the merge) names a commit. Stop before
# the disk guard, the fetch and any staging; a note that is no regular file or cannot be read counts as merged, and is
# never opened unless it is a regular file (a FIFO would block), nor run, sourced or printed. Only builtins run here.
f=$A/$FACTORY_RECORDS_DELIVERY_FILE
if [[ -e $f || -L $f ]]; then
  note=; [[ ! -f $f ]] || { note=$(<"$f"); } 2>/dev/null || note=
  [[ $note == *'"commit": ""'* ]] || { echo "ship: $slug has a delivery note ($f) that names a merge commit or cannot be read: a merged delivery's records are never rewritten; ship follow-up work under a new slug (nothing staged or written)" >&2; exit 1; }
fi
# Disk guard: a full disk shows up as "build failed". The profile's free_disk command (a regenerable cache) frees it.
free_kb=$(df --output=avail -k "$HOME" | tail -1 | tr -d " ")
if [ "${free_kb:-0}" -lt 5000000 ]; then
  echo "ship: under 5 GB free on $HOME; running the profile's free_disk command" >&2; factory_command free_disk --worktree "$wt" || true
fi
VENV=$FACTORY_HOME/venv  # the home's virtualenv: the push runs with it on the path
L=$FACTORY_PATHS_LINKS; W=$FACTORY_PATHS_WORK; S=$FACTORY_PATHS_SCRATCH  # scripts; this delivery's state; temporary files
store=0; D=$W; [[ ${FACTORY_EVIDENCE_DELIVERIES:-work} != store ]] || store=1
if (( store )); then
  D=$("$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/delivery_dir.sh" "$slug") || exit 1
  [[ -w $D ]] || { echo "ship: $D is not writable: nothing committed" >&2; exit 1; }
fi
# keep_log NAME FILE EXIT: a bulk log by the digest rule, in the delivery's folder: the verdict, exit status, size and
# sha256 always (NAME.digest); the log whole (NAME.log) when it is at most evidence.log_max_bytes, else NAME.head and NAME.tail.
keep_log() {
  local n=$D/$slug-$1 f=$2 rc=$3 size=0 sum
  rm -f -- "$n.log" "$n.head" "$n.tail" "$n.digest"  # one run's record only: nothing of an earlier run stays beside it
  [[ ! -e $f ]] || size=$(stat -c %s -- "$f")
  sum=$({ cat -- "$f" 2>/dev/null || true; } | sha256sum | cut -d' ' -f1)
  printf 'verdict: %s\nexit: %s\nsize: %s\nsha256: %s\n' "$( ((rc)) && echo fail || echo pass)" "$rc" "$size" "$sum" > "$n.digest"
  if (( size == 0 )); then return 0
  elif (( size <= FACTORY_EVIDENCE_LOG_MAX_BYTES )); then cp -- "$f" "$n.log"
  else head -n 50 -- "$f" > "$n.head"; tail -n 50 -- "$f" > "$n.tail"; fi
}
remote=$FACTORY_REPOSITORY_REMOTE; integ=$FACTORY_REPOSITORY_INTEGRATION_BRANCH  # where the base is fetched from
REF=$FACTORY_EVIDENCE_REF_PREFIX/$FACTORY_EVIDENCE_ATTEMPTS/$slug/$FACTORY_RECORDS_ADMISSION_FILE  # its reference
export TMPDIR=$(mktemp -d "$S/ship.XXXXXX")
(( ! store )) || trap 'stage_rc=$?; rm -rf -- "$TMPDIR"; stage_end $stage_rc head=${HEAD:-}' EXIT
cd "$wt"; branch=$(git branch --show-current)
git fetch -q "$remote" "$integ"; BASE=$(git rev-parse "$remote/$integ")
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
# HEAD is `BASE`, or (new mode) an older commit of the branch: the build outlived a merge, the worktree holds no commit
# of its own, and the carry below brings its uncommitted work onto `BASE`. A commit of its own is no ancestor: refused.
wt_head=$(git rev-parse HEAD)  # not HEAD: the exit trap reads that name
[[ $wt_head == "$BASE" ]] || git merge-base --is-ancestor "$wt_head" "$BASE" || { echo "worktree is not on current $integ" >&2; exit 1; }
# PLAN-SDLC-001/NEXTRED1: no new delivery while the integration branch is red. In-flight PRs (amend) are never blocked; the PR
# that repairs next ships with the profile's repair variable (checks.repair_env) set to the red run's url, which
# is recorded in the attempt directory under the profile's note (checks.repair_note).
if [[ $mode != amend ]]; then
  red_rc=0; "$L/next_red.sh" "$BASE" "$FACTORY_REPOSITORY_SLUG" "$FACTORY_CHECKS_REPAIR_ENV" || red_rc=$?
  [[ $red_rc -eq 2 ]] && { echo "ship: $integ state unreadable; not starting new work" >&2; exit 1; }
  if [[ $red_rc -ne 0 ]]; then
    repair=${!FACTORY_CHECKS_REPAIR_ENV:-}
    [[ -n $repair ]] || { echo "ship: $integ is red; not starting new work (see above)" >&2; exit 1; }
    mkdir -p "$A"; echo "$repair" > "$A/$FACTORY_CHECKS_REPAIR_NOTE"
    echo "ship: repairing the red $integ run $repair (recorded in $FACTORY_CHECKS_REPAIR_NOTE)" >&2
  fi
  # The work model: a profile that names packets (FACTORY_SOURCE_PACKET_IDS) delivers with its packet record and
  # its plan approval beside it (new_packet.py, the plan-review turn, approve.sh). A repair delivery (above) and an
  # amend (in flight, never re-blocked) ship without them. The + form keeps the array reference safe under set -u
  # when the loader left it unset or empty.
  have=${FACTORY_SOURCE_PACKET_IDS[*]+${#FACTORY_SOURCE_PACKET_IDS[@]}}
  if (( ${have:-0} )) && [[ -z ${!FACTORY_CHECKS_REPAIR_ENV:-} ]]; then
    for need in "$FACTORY_RECORDS_PACKET_FILE" "$FACTORY_RECORDS_PLAN_APPROVAL_FILE"; do
      [[ -e $A/$need ]] || { echo "ship: this delivery has no $need (the profile names work-model commands): run pipeline/new_packet.py, the plan-review turn, then pipeline/approve.sh; nothing committed" >&2; exit 1; }
    done
  fi
fi
# The carry: the work as a patch, as amend's carry is (built from a copy of the real index, so what is staged
# there travels too), and a plain apply, stricter than a three-way merge. It is first
# applied to `BASE`'s tree in a scratch index (GIT_INDEX_FILE on each command, never exported), so a refusal leaves
# the worktree, its index and HEAD as they were. Only then the real index is staged, reset to `BASE` and applied.
if [[ $wt_head != "$BASE" ]]; then
  gi=$TMPDIR/carry.index
  { carry=$(mktemp "$S/carry.XXXXXX") && cp -- "$(git rev-parse --git-path index)" "$gi" && GIT_INDEX_FILE=$gi git add -A \
    && GIT_INDEX_FILE=$gi git diff --cached --binary "$wt_head" > "$carry" && GIT_INDEX_FILE=$gi git read-tree "$BASE" \
    && { [[ ! -s $carry ]] || GIT_INDEX_FILE=$gi git apply --cached "$carry"; }; } \
    || { rm -f -- "$carry"; echo "ship: the uncommitted work cannot be carried onto the current $integ, which moved (see above): the worktree, its index and HEAD are as they were; bring the work onto $integ by hand, then ship again (nothing committed)" >&2; exit 1; }
  { git add -A && git reset -q --hard "$BASE" && { [[ ! -s $carry ]] || git apply --index "$carry"; }; } \
    || { echo "ship: the uncommitted work was not carried onto the current $integ: it is kept in $carry (git reset --hard $BASE, then git apply --index $carry restores it; nothing committed)" >&2; exit 1; }
  rm -f -- "$carry"
fi
mkdir -p "$A"; git add -A
python3 "$L/docs_precheck.py" "$wt" "$BASE" || { echo "ship: docs precheck failed: fix the lines above (nothing committed)" >&2; exit 1; }
# The pending admission record the commit step references: the profile's identity with no paths yet (build_record.py).
python3 "$L/build_record.py" --pending "$wt" "$BASE" "$REF" "$A" "$source"
AFILE=$A/$FACTORY_RECORDS_ADMISSION_FILE
# What the gates and the commands may name ($FACTORY_BASE_SHA and the rest): bound here, never put in a shell.
sec_dir=$(mktemp -d "$TMPDIR/security.XXXXXX")  # the scan creates its report under it and refuses an existing one
# META_REF and TRAILER: the admission record's reference and the profile's trailer name, so the built-in commit
# names the record in the commit message (gates.py); a project's own commit command gets them bound too.
vars=(--var "BASE_SHA=$BASE" --var "SLUG=$slug" --var "BRANCH=$branch" --var "MSG=$msg" --var "RECORD=$AFILE"
      --var "REPORT=$sec_dir/report" --var "META_REF=$REF" --var "TRAILER=$FACTORY_RECORDS_METADATA_TRAILER")
FACTORY_PATHS_WORK=$D factory_gates --phase pre-commit --worktree . "${vars[@]}" || { echo "ship: a gate failed: nothing committed" >&2; exit 1; }
factory_command commit --worktree . "${vars[@]}" || true  # whether it committed is read from HEAD below
HEAD=$(git rev-parse HEAD); [[ $HEAD != "$BASE" ]] || { echo "commit failed" >&2; exit 1; }
python3 "$L/build_record.py" "$wt" "$HEAD" "$BASE" "$REF" "$A" "$source" "$D/$slug-records.json"
export "$FACTORY_COMMANDS_RECORDS_ENV=$D/$slug-records.json"  # the profile's variable names the records file for the pre-push gates and the push
# A change holding a spec file (a records-map path ending test_*.py; grep starts no logged process) has its new or
# changed spec cases run on BASE and on HEAD: one not red on BASE or not green on HEAD stops here, unless the
# packet's approved plan declares it a guard: checks/declared_guards.py beside the checker reads the `Guards:` lines
# of the plan the packet record names, by its sha256, and the check takes the list as `--guards=`, only in a profile
# with work-model commands and an approval record beside the packet's (else the check is strict). Both tools are
# beside this script, as profile.sh is, never in $L: the links folder has none until a release installs it.
guards=()  # only the reader below fills it: a `guards` in the caller's environment is never the check's option
if grep -q 'test_[^/]*\.py"' -- "$D/$slug-records.json"; then
  # The reader needs a spec file among the record's own paths (the trigger above reads every string of the map), work-model commands and an approval record present
  work_model=${FACTORY_SOURCE_PACKET_IDS[*]+${#FACTORY_SOURCE_PACKET_IDS[@]}}
  if (( ${work_model:-0} )) && python3 -I -c 'import fnmatch, json, sys; sys.exit(0 if any(fnmatch.fnmatchcase(p.rsplit("/", 1)[-1], "test_*.py") for r in json.load(sys.stdin).values() for p in r["local_candidate"]["paths"]) else 1)' < "$D/$slug-records.json" \
     && [[ -f $A/$FACTORY_RECORDS_PACKET_FILE && -f $A/$FACTORY_RECORDS_PLAN_APPROVAL_FILE ]]; then
    python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/declared_guards.py" "$A/$FACTORY_RECORDS_PACKET_FILE" \
      "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_PLANS" > "$TMPDIR/guards" \
      || { echo "ship: the packet's declared guards cannot be read; not pushing" >&2; exit 1; }
    [[ ! -s $TMPDIR/guards ]] || guards=(--guards="$TMPDIR/guards")
  fi
  python3 "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/red_on_base.py" "${guards[@]+${guards[@]}}" "$BASE" "$HEAD" || {
    echo "ship: the red-on-base check did not pass; not pushing" >&2; exit 1; }
fi
# The profile's pre-push gates, in order: the blocking ones stop here, the advisory ones (the security scan, the
# dependency audit) are reported. CI enforces the repository's own policy on pull requests.
gates_rc=0
(( ! store )) || rm -f -- "$D/${slug}-push".{digest,log,head,tail}  # no push yet: nothing of an earlier push stays
if (( store )); then  # the output is shown as it comes and kept by the digest rule, whether the gates pass or not
  set +e; FACTORY_PATHS_WORK=$D factory_gates --phase pre-push --worktree . "${vars[@]}" 2>&1 | tee -- "$TMPDIR/gates.log"
  gates_rc=${PIPESTATUS[0]}; set -e; keep_log gates "$TMPDIR/gates.log" "$gates_rc"
else factory_gates --phase pre-push --worktree . "${vars[@]}" || gates_rc=$?; fi
[[ $gates_rc -eq 0 ]] || { echo "ship: a gate failed; not pushing" >&2; exit 1; }
# Capture the push output first, then filter it, so the filter can never interrupt the push.
push_log=$(mktemp "$TMPDIR/push.XXXXXX")
# The pre-push hook runs the full test suite while git holds the SSH connection open; on a busy machine
# GitHub closed the idle connection and the push died with SIGPIPE after the hook passed (2026-11-26).
# Keep the connection alive for the hook's duration, keeping any command the caller set.
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh} -o ServerAliveInterval=30 -o ServerAliveCountMax=40"
push_rc=0; PATH="$VENV/bin:$PATH" factory_command push --worktree . "${vars[@]}" --capture "$push_log" || push_rc=$?
(( ! store )) || { keep_log push "$push_log" "$push_rc"; [[ $push_rc -eq 0 ]] || { echo "push failed (exit $push_rc); digest in ${D}/${slug}-push.digest" >&2; exit 1; }; }
[[ $push_rc -eq 0 ]] || { echo "push failed (exit $push_rc); full output in $push_log" >&2; exit 1; }
[[ $(git ls-remote "$remote" "refs/heads/$branch" | cut -f1) == "$HEAD" ]] || { echo "push reported success but the remote branch is not at $HEAD" >&2; exit 1; }
echo "HEAD=$HEAD BASE=$BASE"
