#!/bin/bash
# factory software VERB [ARGS] : one entry point to the software factory, from any directory.
#   resume              print the session brief: rules to read, the project's state, job status, deliveries, worktree
#   detect              name this project's state (read-only, offline) and the next command (factory_detect.py)
#   init --defaults F   write factory.toml from the reviewed profile F, uncommitted; print the rest (factory_init.py)
#   status [--all]      where each delivery stands and its next command (delivery_status.py)
#   jobs                where each planned job stands (Dropbox _tools/status.py)
#   delivery SLUG [WT]  start a delivery's glue files (new-delivery.sh)
#   project ARGS...     make or check a project (new-project.sh)
#   check               run the factory's own tests (make check)
#   install [--force]   link the command, the /factory prompt and the skill under $HOME (idempotent)
# Read-only except init, delivery, project and install. Exit 1: install or init refused. Exit 2: bad arguments.
set -euo pipefail
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")"); repo=$(dirname "$here")
plan=${FACTORY_PLAN_HOME:-$HOME/Dropbox/software-factory}
usage() { sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2; }
[[ ${1:-} == software ]] || usage
shift; verb=${1:-resume}; [[ $# -gt 0 ]] && shift
case $verb in
  resume)
    echo "== software-factory: read first =="
    echo "$repo/AGENTS.md   (routes to stages/ by what just happened)"
    echo "$repo/workflow/CONTEXT.md   (the stages that make a change)"
    echo "$plan/AGENTS.md   (the plan, jobs and evidence)"
    echo; echo "== project =="
    python3 -I "$here/factory_detect.py" 2>&1 || echo "project: not checked"
    echo; echo "== jobs =="
    (cd "$plan" && python3 -I _tools/status.py) || echo "(job status unavailable)"
    echo; echo "== deliveries (this worktree's profile) =="
    if ! python3 -I "$here/delivery_status.py" --worktree "$PWD" 2>&1; then
      top=$(git -C "$PWD" rev-parse --show-toplevel 2>/dev/null || true)
      if [[ -n $top && -f $top/factory.toml ]]; then echo "(delivery status failed)"
      else echo "(no profile here: run from a worktree with factory.toml)"; fi
    fi
    echo; echo "== this worktree =="
    git -C "$PWD" branch --show-current 2>/dev/null || true
    git -C "$PWD" status --short 2>/dev/null | head -10 || true ;;
  detect) exec python3 -I "$here/factory_detect.py" "$@" ;;
  init) exec python3 -I "$here/factory_init.py" "$@" ;;
  status) exec python3 -I "$here/delivery_status.py" --worktree "$PWD" "$@" ;;
  jobs) cd "$plan" && exec python3 -I _tools/status.py "$@" ;;
  delivery) [[ $# -eq 1 ]] && set -- "$1" "$PWD"; exec "$here/new-delivery.sh" "$@" ;;
  project) exec "$here/new-project.sh" "$@" ;;
  install)
    force=; [[ ${1:-} == --force ]] && force=1
    link() {  # link SRC DST: a link already right is left alone; a differing file is refused unless --force
      local src=$1 dst=$2
      mkdir -p "$(dirname "$dst")"
      if [[ -e $dst || -L $dst ]]; then
        [[ $(readlink -f "$dst") == "$(readlink -f "$src")" ]] && return 0
        [[ -n $force ]] || { echo "factory: $dst differs; not replaced (--force replaces it)" >&2; return 1; }
        rm -f "$dst" || return 1
      fi
      ln -sn "$src" "$dst" && echo "linked $dst"
    }
    link "$here/factory.sh" "$HOME/.local/bin/factory" || exit 1
    link "$repo/templates/pi/factory.md" "$HOME/.pi/agent/prompts/factory.md" || exit 1
    link "$repo/templates/pi/SKILL.md" "$HOME/.pi/agent/skills/software-factory/SKILL.md" || exit 1 ;;
  check) cd "$repo" && exec make check ;;
  *) usage ;;
esac
