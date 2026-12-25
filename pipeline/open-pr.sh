#!/bin/bash
# open-pr.sh [--title TEXT] KEY WORKTREE BUDGET_MINUTES [AGENT] : open the PR for a pushed branch and start a scoped,
# time-boxed review. The title of a new PR is built from the packet record's plain title (pr_title.py); --title TEXT
# is for a packet whose words build none, or whose built title fails the plain-name check, and is refused when the
# built title fits. A call without --title opens no PR when the record is absent or unusable; with --title the typed
# text is the title whatever the record holds (it still passes the plain-name check). A PR that exists keeps its own title, which the review's intro carries. Refuses to start a review unless the branch is pushed at the worktree's HEAD and the PR exists.
# Refuses unless check.md in the attempts folder passes this head or patch (check_record.py). Needs KEY-body.md (it must follow the pull request template: checks/pr_body.py, else no PR is opened) and KEY-task.txt in the profile's paths.work. Writes KEY.sid, KEY.num, KEY.patch, KEY-review.txt,
# KEY-review.out there, and KEY-bot.txt (the bot reviewer's comments). BOT_WAIT is the seconds to wait for the bot
# (default 120); the old name COPILOT_WAIT still reads when BOT_WAIT is unset or empty.
# The project is the worktree's profile (profile.sh, profile.py): its repository and bot reviewer (asked about the
# bot's review), the review agent, model and timeout (review.default_agent, review_model, review_timeout), its
# remote and integration branch (the pull request's base, named in the scope as docs.base_name), where the scripts and
# the state live, and the prompt's texts: the intro (the project's name, the PR, the title and the budget filled in),
# the rules, the bar, the hunt, the bot's intro when it has one (the comments follow it), the report, and the
# sentence every prompt ends with.
# With `evidence.deliveries = "store"` every file above but KEY.num and KEY.sid is read and written in the folder
# delivery_dir.sh names; KEY.num and KEY.sid stay in paths.work (wait-merge.sh and rebase-confirm.sh read them there)
# and the session id is copied to the delivery's folder. With the key off nothing changes.
set -euo pipefail
HERE=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")  # the tool's real folder: checks/ and pr_title.py are not in the links folder
unset TITLE; HAVE_TITLE=0; TYPED=  # TITLE is set only by a title this run chose: a caller's own is never used
if [[ ${1:-} == --title ]]; then
  [[ $# -ge 2 ]] || { echo "usage: open-pr.sh [--title TEXT] KEY WORKTREE BUDGET_MINUTES [AGENT]" >&2; exit 2; }
  HAVE_TITLE=1; TYPED=$2; shift 2
  [[ -n $TYPED && $TYPED != *[[:cntrl:]]* ]] || { echo "the title is empty or holds a control character or newline: no PR opened" >&2; exit 1; }
fi
if [[ $# -lt 3 || $# -gt 4 ]]; then
  echo "usage: open-pr.sh [--title TEXT] KEY WORKTREE BUDGET_MINUTES [AGENT] (the title is now built from the packet record)" >&2; exit 2
fi
K=$1; WT=$2; BUDGET=$3
[[ $K =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ && $K != *..* ]] || { echo "the key $K is not a plain name: no PR opened" >&2; exit 2; }
. "$HERE/profile.sh"; factory_load "$WT"
. "$HERE/stage_note.sh"; stage_begin open-pr "$WT" "$K"; trap 'stage_end $? head=${H:-} pr=${N:-}' EXIT
[[ $BUDGET =~ ^[0-9]+$ ]] || { echo "BUDGET_MINUTES must be a number, got $BUDGET: the title is now built from the packet record, so it is no longer an argument" >&2; exit 2; }
AGENT=${4:-$FACTORY_REVIEW_DEFAULT_AGENT}  # the profile's review agent unless one is given
L=$FACTORY_PATHS_LINKS; W=$FACTORY_PATHS_WORK  # the scripts; this PR's files
store=0; D=$W; [[ ${FACTORY_EVIDENCE_DELIVERIES:-work} != store ]] || store=1  # D: where the delivery's other files are
if (( store )); then
  D=$("$HERE/delivery_dir.sh" "$K") || exit 1
  [[ -w $D ]] || { echo "open-pr: $D is not writable: no PR opened" >&2; exit 1; }
fi
cd "$WT"; BR=$(git branch --show-current); H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
[ "$(git ls-remote "$FACTORY_REPOSITORY_REMOTE" "refs/heads/$BR" | cut -f1)" = "$H" ] || { echo "branch $BR is not pushed at $H: no review started"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "worktree is dirty: no review started"; exit 1; }
# The independent check's record (check.md in the delivery's attempts folder) must be a pass for this head or this patch.
python3 -I "$HERE/check_record.py" "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$K" "$H" "$B" \
  || { echo "no PR opened, no review started: the check record does not pass this head"; exit 1; }
if ! gh pr view --json number >/dev/null 2>&1; then
  python3 -I "$HERE/checks/pr_body.py" --file "$D/$K-body.md" >/dev/null || { echo "the body does not follow the pull request template: no PR opened"; exit 1; }
  # The title: built from the packet record. With --title, the typed text is used instead, and only when the built title
  # does not fit (no title builds, or the plain-name check refuses it); a built title that fits makes --title an error.
  PACKET=$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$K/$FACTORY_RECORDS_PACKET_FILE
  build=(python3 -I "$HERE/pr_title.py" --kinds "$FACTORY_CHECKS_CHANGE_KINDS")
  [[ -z $FACTORY_CHECKS_COMMIT_POLICY || ! -r $WT/$FACTORY_CHECKS_COMMIT_POLICY ]] || build+=(--policy "$WT/$FACTORY_CHECKS_COMMIT_POLICY")
  # The scope: the one the branch's commits share; none is refused, so a PR title always names its scope.
  SUBJECTS=$(git log --format=%s "$FACTORY_REPOSITORY_REMOTE/$FACTORY_REPOSITORY_INTEGRATION_BRANCH..HEAD" 2>/dev/null) || SUBJECTS=
  SCOPE=$(python3 -I "$HERE/pr_title.py" --scope-of-stdin <<<"$SUBJECTS") || SCOPE=
  build+=(--scope "$SCOPE")
  built_ok=0; BUILT=$("${build[@]}" "$PACKET" 2>/dev/null) && built_ok=1  # stdout is the title, stderr the message
  # The plain-name check's arguments, once: the fit test below and the check after it read the same ones, the worktree's
  # commit policy included when it is there.
  args=(--kinds "$FACTORY_CHECKS_LABEL_KINDS" --plain-names "$FACTORY_CHECKS_PLAIN_NAMES" --not-codes "$FACTORY_CHECKS_NOT_CODES")
  [[ -z $FACTORY_CHECKS_COMMIT_POLICY || ! -r $WT/$FACTORY_CHECKS_COMMIT_POLICY ]] || args+=(--commit-policy "$WT/$FACTORY_CHECKS_COMMIT_POLICY")
  if (( HAVE_TITLE )); then
    if (( built_ok )); then
      fits=1
      if [[ -n ${FACTORY_CHECKS_LABEL_KINDS//[[:space:]]/} ]]; then
        python3 -I "$HERE/checks/plan_labels.py" "${args[@]}" "--title=$BUILT" >/dev/null 2>&1 || fits=0
      fi
      (( ! fits )) || { echo "the packet record builds the title \"$BUILT\": drop --title: no PR opened" >&2; exit 1; }
    fi
    TITLE=$TYPED
  elif (( built_ok )); then TITLE=$BUILT
  else "${build[@]}" "$PACKET" >&2 || true; echo "no PR opened: give the title with open-pr.sh --title TEXT" >&2; exit 1
  fi
  # The plain-name check of the title, then the body (the first refusal stops), only for a PR still to be opened; it
  # runs only when the reviewed profile sets label kinds.
  if [[ -n ${FACTORY_CHECKS_LABEL_KINDS//[[:space:]]/} ]]; then
    for text in "--title=$TITLE" "--body=$D/$K-body.md"; do
      python3 -I "$HERE/checks/plan_labels.py" "${args[@]}" "$text" \
        || { echo "the ${text%%=*} fails the plain-name check: no PR opened" >&2
             (( HAVE_TITLE )) || [[ $text != --title=* ]] || echo "the title was built from the packet record: give another with open-pr.sh --title TEXT" >&2
             exit 1; }
    done
  fi
  gh pr create --base "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" --head "$BR" --title "$TITLE" --body-file "$D/$K-body.md" | tail -1
fi
N=$(gh pr view --json number --jq .number); [ -n "$N" ] || { echo "no PR: no review started"; exit 1; }
[[ -n ${TITLE+x} ]] || TITLE=$(gh pr view --json title --jq .title)  # a PR that exists: its own title, not a built one
git diff "$B" "$H" > "$D/$K.patch"
CP="$D/$K-bot.txt"; GH_REPO=$FACTORY_REPOSITORY_SLUG BOT_REVIEWER=$FACTORY_REVIEW_BOT_REVIEWER "$L/bot_comments.sh" "$N" "$H" "${BOT_WAIT:-${COPILOT_WAIT:-120}}" > "$CP" 2>&1 || true
intro=$(factory_fill "$FACTORY_REVIEW_INTRO" name="$FACTORY_NAME" pr="$N" title="$TITLE" budget="$BUDGET")
out=$D/$K-review.txt  # with the key on the prompt is built in the scratch and moved whole: a failure leaves no empty file
if (( store )); then out=$(mktemp "$FACTORY_PATHS_SCRATCH/review.XXXXXX"); trap 'stage_rc=$?; rm -f -- "$out"; stage_end $stage_rc head=${H:-} pr=${N:-}' EXIT; fi
{ echo "$intro"; echo; echo "$FACTORY_REVIEW_RULES"; echo; echo "$FACTORY_REVIEW_BAR"; echo
  echo "Scope: PR number $N; worktree $WT; head SHA $H; base SHA $B ($FACTORY_DOCS_BASE_NAME); diff $D/$K.patch ($(git diff --name-only "$B" "$H" | wc -l) files)."; echo
  cat "$D/$K-task.txt"; echo; echo "$FACTORY_REVIEW_HUNT"; echo
  if [[ -n $FACTORY_REVIEW_BOT_INTRO ]]; then echo "$FACTORY_REVIEW_BOT_INTRO"; cat "$CP"; echo; fi
  echo "$FACTORY_REVIEW_REPORT"; echo; echo "$FACTORY_NEVER_READ"; } > "$out"
(( ! store )) || mv -f -- "$out" "$D/$K-review.txt"
SID=$(python3 -c "import uuid;print(uuid.uuid7())"); echo "$SID" > "$W/$K.sid"; echo "$N" > "$W/$K.num"
(( ! store )) || echo "$SID" > "$D/$K.sid"
REVIEW_MODEL=${REVIEW_MODEL:-$FACTORY_REVIEW_REVIEW_MODEL} REVIEW_TIMEOUT=$FACTORY_REVIEW_REVIEW_TIMEOUT nohup "$L/pi-review.sh" "$AGENT" "$WT" "$D/$K-review.txt" "$SID" > "$D/$K-review.out" 2>&1 &
echo "PR #$N $AGENT review started $(date +%H:%M:%S) at $H"
