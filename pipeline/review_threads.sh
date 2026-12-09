#!/bin/bash
# review_threads.sh PR REPO : exit 0 when every review conversation on the PR is resolved, 1 naming each
# unresolved one (author, path:line, first words), 2 when GitHub cannot be read. Bot reviewers (an AI code reviewer, say)
# count the same as people: `next` requires resolved conversations, and a finding is answered by fixing it or by
# a reply that says why not, then resolving the thread. Added 2026-12-01 after PR #549's bot findings were
# missed: nothing in the pipeline read them, so attestation would have signed and the merge wait timed out.
# REPO is owner/name on the forge: there is no default (attest.sh and wait-merge.sh pass the profile's).
set -uo pipefail
pr=$1; repo=${2:?usage: review_threads.sh PR REPO}; owner=${repo%/*}; name=${repo#*/}
q='query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){reviewThreads(first:100){nodes{isResolved path line originalLine comments(first:1){nodes{author{login} body}}}}}}}'
out=$(gh api graphql -f query="$q" -f o="$owner" -f n="$name" -F p="$pr" \
  --jq '.data.repository.pullRequest.reviewThreads.nodes[]|select(.isResolved|not)|"\(.comments.nodes[0].author.login) \(.path):\(.line // .originalLine) \(.comments.nodes[0].body|gsub("\\s+";" ")|.[0:120])"' 2>&1)
rc=$?
if [[ $rc -ne 0 ]]; then echo "REVIEW THREADS UNREADABLE for PR $pr: $out" >&2; exit 2; fi
if [[ -n $out ]]; then
  echo "UNRESOLVED REVIEW CONVERSATIONS on PR $pr ($(printf '%s\n' "$out" | wc -l)):" >&2
  printf '%s\n' "$out" | sed 's/^/  /' >&2
  echo "Fix each finding or reply why not, have the reviewer confirm, then resolve the thread." >&2
  exit 1
fi
exit 0
