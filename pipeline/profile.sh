#!/bin/bash
# profile.sh: a shell library that loads the project profile. Source it, then call:
#   factory_load [WORKTREE]
#   factory_try_load [WORKTREE]          the same, returning the loader's exit code instead of exiting (pi-review.sh)
# On success the profile is in shell variables, named FACTORY_<SECTION>_<KEY> (lists are arrays), together with
# FACTORY_HOME, FACTORY_PROFILE_COMMIT and FACTORY_PROFILE_SHA256; every FACTORY_ variable is exported, so a helper
# the script runs that takes no worktree reads the same profile from its environment. Without a worktree,
# FACTORY_HOME names the home. On refusal the calling script exits with the loader's exit code (4 for every
# refusal, 75 when the fetch ran out of tries), so it works under `set -e` and without it.
# Only the loader's output is evaluated, never a value from the profile: profile.py quotes every value (shlex),
# reads the profile from the reviewed commit (never from this worktree) and prints nothing when it refuses.
# Also here, for the scripts that read a project:
#   factory_fill TEXT [NAME=VALUE...]   TEXT with every {NAME} replaced by its value: the profile's texts
#   factory_gates ARGS...               gates.py run ARGS: the gates of one phase (--phase P --worktree W --var N=V)
#   factory_command NAME ARGS...        gates.py command NAME ARGS: one of the profile's commands (commit, push...)
#   FACTORY_DEFAULT                     the folder install.sh links the scripts into when no profile names one
#   FACTORY_NEVER_READ                  the sentence every prompt built for an agent session ends with
# FACTORY_HOME in the environment names a home elsewhere; see profile.py.
FACTORY_LIB=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
FACTORY_DEFAULT=$HOME/.cache/software-factory
FACTORY_NEVER_READ='The runtime home of the project, the folder named .factory, next to the worktrees of the project, holds keys, config and state: it must never be read, listed, searched or opened, and you must not run any command that would print its contents.'
factory_try_load() {
    local out args=()
    [[ -n ${1:-} ]] && args=(--worktree "$1")
    out=$(python3 -I "$FACTORY_LIB/profile.py" env "${args[@]}") || return $?
    eval "$out"
    export "${!FACTORY_@}"
}
factory_load() { factory_try_load "$@" || exit $?; }
factory_gates() { "$FACTORY_PYTHON" -I "$FACTORY_LIB/gates.py" run "$@"; }
factory_command() { "$FACTORY_PYTHON" -I "$FACTORY_LIB/gates.py" command "$@"; }
factory_fill() {
    # One pass, prefix by prefix: a value is taken as it is, whatever it holds (an ampersand, a backslash, a quote).
    local text=$1 pair name out rest
    shift
    for pair in "$@"; do
        name={${pair%%=*}}; out=; rest=$text
        while [[ $rest == *"$name"* ]]; do out+=${rest%%"$name"*}${pair#*=}; rest=${rest#*"$name"}; done
        text=$out$rest
    done
    printf '%s\n' "$text"
}
