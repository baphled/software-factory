#!/bin/bash
# open-pr.sh KEY WORKTREE TITLE BUDGET_MINUTES [AGENT] : open the PR for a pushed branch and start a scoped,
# time-boxed review. Refuses to start a review unless the branch is pushed at the worktree's HEAD and the PR exists.
# Needs KEY-body.md (it must follow the pull request template: checks/pr_body.py, else no PR is opened) and KEY-task.txt in the profile's paths.work. Writes KEY.sid, KEY.num, KEY.patch, KEY-review.txt,
# KEY-review.out there, and KEY-bot.txt (the bot reviewer's comments). BOT_WAIT is the seconds to wait for the bot
# (default 120); the old name COPILOT_WAIT still reads when BOT_WAIT is unset or empty.
# The project is the worktree's profile (profile.sh, profile.py): its repository and bot reviewer (asked about the
# bot's review), the review agent, model and timeout (review.default_agent, review_model, review_timeout), its
# remote and integration branch (the pull request's base, named in the scope as docs.base_name), where the scripts and
# the state live, and the prompt's texts: the intro (the project's name, the PR, the title and the budget filled in),
# the rules, the bar, the hunt, the bot's intro when it has one (the comments follow it), the report, and the
# sentence every prompt ends with.
set -euo pipefail
K=$1; WT=$2; TITLE=$3; BUDGET=$4
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$WT"
AGENT=${5:-$FACTORY_REVIEW_DEFAULT_AGENT}  # the profile's review agent unless one is given
L=$FACTORY_PATHS_LINKS; W=$FACTORY_PATHS_WORK  # the scripts; this PR's files
cd "$WT"; BR=$(git branch --show-current); H=$(git rev-parse HEAD); B=$(git log -1 --format=%P HEAD)
[ "$(git ls-remote "$FACTORY_REPOSITORY_REMOTE" "refs/heads/$BR" | cut -f1)" = "$H" ] || { echo "branch $BR is not pushed at $H: no review started"; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "worktree is dirty: no review started"; exit 1; }
if ! gh pr view --json number >/dev/null 2>&1; then
  python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/pr_body.py" --file "$W/$K-body.md" >/dev/null || { echo "the body does not follow the pull request template: no PR opened"; exit 1; }
  # The plain-name check of the title, then the body (the first refusal stops), only for a PR still to be opened; it
  # runs only when the reviewed profile sets label kinds, and reads the worktree's commit policy when it is there.
  if [[ -n ${FACTORY_CHECKS_LABEL_KINDS//[[:space:]]/} ]]; then
    args=(--kinds "$FACTORY_CHECKS_LABEL_KINDS" --plain-names "$FACTORY_CHECKS_PLAIN_NAMES" --not-codes "$FACTORY_CHECKS_NOT_CODES")
    [[ -z $FACTORY_CHECKS_COMMIT_POLICY || ! -r $WT/$FACTORY_CHECKS_COMMIT_POLICY ]] || args+=(--commit-policy "$WT/$FACTORY_CHECKS_COMMIT_POLICY")
    for text in "--title=$TITLE" "--body=$W/$K-body.md"; do
      python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/checks/plan_labels.py" "${args[@]}" "$text" \
        || { echo "the ${text%%=*} fails the plain-name check: no PR opened" >&2; exit 1; }
    done
  fi
  gh pr create --base "$FACTORY_REPOSITORY_INTEGRATION_BRANCH" --head "$BR" --title "$TITLE" --body-file "$W/$K-body.md" | tail -1
fi
N=$(gh pr view --json number --jq .number); [ -n "$N" ] || { echo "no PR: no review started"; exit 1; }
git diff "$B" "$H" > "$W/$K.patch"
CP="$W/$K-bot.txt"; GH_REPO=$FACTORY_REPOSITORY_SLUG BOT_REVIEWER=$FACTORY_REVIEW_BOT_REVIEWER "$L/bot_comments.sh" "$N" "$H" "${BOT_WAIT:-${COPILOT_WAIT:-120}}" > "$CP" 2>&1 || true
intro=$(factory_fill "$FACTORY_REVIEW_INTRO" name="$FACTORY_NAME" pr="$N" title="$TITLE" budget="$BUDGET")
{ echo "$intro"; echo; echo "$FACTORY_REVIEW_RULES"; echo; echo "$FACTORY_REVIEW_BAR"; echo
  echo "Scope: PR number $N; worktree $WT; head SHA $H; base SHA $B ($FACTORY_DOCS_BASE_NAME); diff $W/$K.patch ($(git diff --name-only "$B" "$H" | wc -l) files)."; echo
  cat "$W/$K-task.txt"; echo; echo "$FACTORY_REVIEW_HUNT"; echo
  if [[ -n $FACTORY_REVIEW_BOT_INTRO ]]; then echo "$FACTORY_REVIEW_BOT_INTRO"; cat "$CP"; echo; fi
  echo "$FACTORY_REVIEW_REPORT"; echo; echo "$FACTORY_NEVER_READ"; } > "$W/$K-review.txt"
SID=$(python3 -c "import uuid;print(uuid.uuid7())"); echo "$SID" > "$W/$K.sid"; echo "$N" > "$W/$K.num"
REVIEW_MODEL=${REVIEW_MODEL:-$FACTORY_REVIEW_REVIEW_MODEL} REVIEW_TIMEOUT=$FACTORY_REVIEW_REVIEW_TIMEOUT nohup "$L/pi-review.sh" "$AGENT" "$WT" "$W/$K-review.txt" "$SID" > "$W/$K-review.out" 2>&1 &
echo "PR #$N $AGENT review started $(date +%H:%M:%S) at $H"
