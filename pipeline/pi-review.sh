#!/bin/bash
# Run one agent role as a named, persisted Pi session (observable by the admission signer).
# Usage: pi-review.sh AGENT CWD PROMPT_FILE [SESSION_ID]. Prints the session id, then the reply.
# The model is the agent definition's, else REVIEW_MODEL's, else the one the project's profile gives a session whose
# agent file names none (review.agent_model): the profile of CWD, a worktree of the project (profile.sh, profile.py).
set -euo pipefail
agent=$1; cwd=$2; prompt=$3
sid=${4:-$(python3 -c "import uuid;print(uuid.uuid7())")}
def="$HOME/.pi/agent/agents/$agent.md"
[[ -f $def ]] || { echo "unknown agent $agent" >&2; exit 1; }
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$cwd"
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
args=(-p --session-id "$sid" --name "$agent" --model "$model" --thinking high --append-system-prompt "$body")
[[ $tools != - ]] && args+=(--tools "$tools")
echo "$sid"
# A review is time-boxed: one that has not reported within REVIEW_TIMEOUT seconds (default 25 minutes)
# is stopped and says so, instead of hanging the pipeline. Fixture commits must not use the operator's
# signing key (gpg waits ~20 s per commit inside a sandbox), so signing is switched off for the review.
export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=commit.gpgsign GIT_CONFIG_VALUE_0=false \
       GIT_CONFIG_KEY_1=tag.gpgsign GIT_CONFIG_VALUE_1=false
cd "$cwd"
rc=0; timeout --signal=TERM --kill-after=30 "${REVIEW_TIMEOUT:-1500}" pi "${args[@]}" "$(cat "$prompt")" || rc=$?
if [[ $rc -eq 124 || $rc -eq 137 ]]; then
  echo "REVIEW TIMED OUT after ${REVIEW_TIMEOUT:-1500}s without a verdict (session $sid). See review-status.sh."
fi
exit $rc
