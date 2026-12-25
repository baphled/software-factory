# stage_note.sh, sourced by a shell stage once its profile is loaded (never run). stage_begin STAGE WORKTREE SLUG...:
# the outermost stage of a run (a child arms nothing) notes its start. stage_end EXIT [KEY=VALUE]..., the EXIT trap's
# last act: the stage's line in each slug's job, by stage_note.py. Builtins alone until then; it cannot fail (set -e).
STAGE_NOTE_PY=${FACTORY_PATHS_LINKS:-}/stage_note.py  # set here: approve.sh names no L, and runs under set -u

stage_begin() {  # the variable is exported before anything is looked at: a child sees it, with or without a jobs folder
  [[ -n ${FACTORY_STAGE_OUTER:-} ]] && return 0
  local one
  export FACTORY_STAGE_OUTER=$1; STAGE_WORKTREE=$2; STAGE_SLUGS=()
  printf -v STAGE_START '%(%H:%M)T' -1
  for one in "${@:3}"; do if [[ -n $one ]]; then STAGE_SLUGS+=("$one"); fi; done  # a stage with no slug (06) names none
  return 0
}

stage_end() {  # a child, no jobs folder in the profile, no linked writer: nothing runs; the script keeps its own exit
  [[ -n ${STAGE_START:-} && -n ${FACTORY_EVIDENCE_JOBS:-} && -n ${STAGE_NOTE_PY:-} ]] || return 0
  python3 -I "$STAGE_NOTE_PY" record --stage "$FACTORY_STAGE_OUTER" --start "$STAGE_START" --exit "$1" \
    --worktree "$STAGE_WORKTREE" "${@:2}" -- ${STAGE_SLUGS[@]+"${STAGE_SLUGS[@]}"} || true
  return 0
}
