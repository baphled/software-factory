# stage_note.sh, sourced by a shell stage once its profile is loaded (never run). stage_begin STAGE WORKTREE SLUG...:
# the outermost stage of a run (a child arms nothing) notes its start. stage_end EXIT [KEY=VALUE]..., the EXIT trap's
# last act: the stage's line in each slug's job, by the stage_note.py beside this file (one checkout, one version),
# found as its callers find this file (readlink -f, not builtins alone). A line lost to a missing or failing writer
# fails the stage: stage_end ends the stage with exit, 11 where it would have exited 0.
STAGE_NOTE_PY=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/stage_note.py  # as its callers find this file

stage_begin() {  # the variable is exported before anything is looked at: a child sees it, with or without a jobs folder
  [[ -n ${FACTORY_STAGE_OUTER:-} ]] && return 0
  local one
  export FACTORY_STAGE_OUTER=$1; STAGE_WORKTREE=$2; STAGE_SLUGS=()
  printf -v STAGE_START '%(%H:%M)T' -1
  for one in "${@:3}"; do if [[ -n $one ]]; then STAGE_SLUGS+=("$one"); fi; done  # a stage with no slug (06) names none
  return 0
}

stage_end() {  # a child, or no jobs folder in the profile: nothing runs, and the script keeps its own exit. Else the
  # writer beside this file runs, and stage_end ends the stage: a line lost to a writer that is missing or exits
  # non-zero is one stderr line, the writer's own lines first, and exit 11 where the stage would exit 0
  [[ -n ${STAGE_START:-} && -n ${FACTORY_EVIDENCE_JOBS:-} ]] || return 0
  local code=$1 lost=0
  if [[ ! -f $STAGE_NOTE_PY ]]; then
    printf 'stage_note: %s is missing: no timing line written; restore the checkout (git -C %s status) or reinstall\n' \
      "$STAGE_NOTE_PY" "$(dirname "$(dirname "$STAGE_NOTE_PY")")" >&2
    lost=1
  else
    python3 -I "$STAGE_NOTE_PY" record --stage "$FACTORY_STAGE_OUTER" --start "$STAGE_START" --exit "$code" \
      --worktree "$STAGE_WORKTREE" "${@:2}" -- ${STAGE_SLUGS[@]+"${STAGE_SLUGS[@]}"} || lost=$?
    (( ! lost )) || printf 'stage_note: %s exited %d: no timing line written; fix the writer (its lines above) %s\n' \
      "$STAGE_NOTE_PY" "$lost" "or restore the checkout" >&2
  fi
  (( code != 0 || ! lost )) || code=11
  exit "$code"
}
