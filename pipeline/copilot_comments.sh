#!/bin/bash
# copilot_comments.sh PR HEAD [WAIT_SECONDS] : wait for GitHub Copilot's review of HEAD on PR, then print its
# summary and every top-level inline comment as "path:line<TAB>body". Exit 0 with comments printed (possibly none);
# exit 3 if Copilot has not reviewed HEAD within WAIT_SECONDS (default 900), so the caller can say so instead of
# reviewing blind. GH_REPO names the repository (owner/name): there is no default (open-pr.sh passes the profile's).
set -euo pipefail
N=$1; H=$2; WAIT=${3:-900}; step=${COPILOT_POLL:-20}; t=0
R=${GH_REPO:?usage: GH_REPO=owner/name copilot_comments.sh PR HEAD [WAIT_SECONDS]}
reviewed() { gh api "repos/$R/pulls/$N/reviews" --jq "[.[]|select((.user.login|test(\"copilot\";\"i\")) and .commit_id==\"$H\")]|length"; }
until [ "$(reviewed)" -gt 0 ]; do
  [ "$t" -ge "$WAIT" ] && { echo "COPILOT HAS NOT REVIEWED $H after ${WAIT}s"; exit 3; }
  sleep "$step"; t=$((t+step))
done
gh api "repos/$R/pulls/$N/comments" --paginate \
  --jq ".[]|select((.user.login|test(\"copilot\";\"i\")) and .in_reply_to_id==null and .original_commit_id==\"$H\")|\"\(.path):\(.line // .original_line)\t\(.body|gsub(\"\n\";\" \"))\""
