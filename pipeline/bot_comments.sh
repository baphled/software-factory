#!/bin/bash
# bot_comments.sh PR HEAD [WAIT_SECONDS] : wait for the bot reviewer's review of HEAD on PR, then print its
# summary and every top-level inline comment as "path:line<TAB>body". Exit 0 with comments printed (possibly none);
# exit 3 if the bot has not reviewed HEAD within WAIT_SECONDS (default 900), so the caller can say so instead of
# reviewing blind. GH_REPO names the repository (owner/name) and BOT_REVIEWER the bot's login (matched without case):
# there is no default for either (open-pr.sh passes the profile's repository and review.bot_reviewer). An empty
# BOT_REVIEWER means the project has no bot: the script says so, asks nothing and exits 0. A login with a quote or a
# backslash is refused (exit 2): it would break the query. BOT_POLL is the seconds between asks (default 20); the
# old name COPILOT_POLL still reads when BOT_POLL is unset or empty.
set -euo pipefail
N=$1; H=$2; WAIT=${3:-900}; step=${BOT_POLL:-${COPILOT_POLL:-20}}; t=0
R=${GH_REPO:?usage: GH_REPO=owner/name BOT_REVIEWER=login bot_comments.sh PR HEAD [WAIT_SECONDS]}
BOT=${BOT_REVIEWER?usage: GH_REPO=owner/name BOT_REVIEWER=login bot_comments.sh PR HEAD [WAIT_SECONDS]}
[[ -n $BOT ]] || { echo 'NO BOT REVIEWER IS NAMED in the profile (review.bot_reviewer)'; exit 0; }
[[ $BOT != *[\"\\]* ]] || { echo "bot_comments: the bot reviewer's login must not hold a quote or a backslash" >&2; exit 2; }
reviewed() { gh api "repos/$R/pulls/$N/reviews" --jq "[.[]|select((.user.login|test(\"$BOT\";\"i\")) and .commit_id==\"$H\")]|length"; }
until [ "$(reviewed)" -gt 0 ]; do
  [ "$t" -ge "$WAIT" ] && { echo "${BOT^^} HAS NOT REVIEWED $H after ${WAIT}s"; exit 3; }
  sleep "$step"; t=$((t+step))
done
gh api "repos/$R/pulls/$N/comments" --paginate \
  --jq ".[]|select((.user.login|test(\"$BOT\";\"i\")) and .in_reply_to_id==null and .original_commit_id==\"$H\")|\"\(.path):\(.line // .original_line)\t\(.body|gsub(\"\n\";\" \"))\""
