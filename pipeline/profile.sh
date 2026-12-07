#!/bin/bash
# profile.sh: a shell library that loads the project profile. Source it, then call:
#   factory_load WORKTREE
# On success the profile is in shell variables, named FACTORY_<SECTION>_<KEY> (lists are arrays), together with
# FACTORY_HOME, FACTORY_PROFILE_COMMIT and FACTORY_PROFILE_SHA256. On refusal the calling script exits with the
# loader's exit code (4 for every refusal), so it works under `set -e` and without it.
# Only the loader's output is evaluated, never a value from the profile: profile.py quotes every value (shlex),
# reads the profile from the reviewed commit (never from this worktree) and prints nothing when it refuses.
# FACTORY_HOME in the environment names a home elsewhere; see profile.py.
FACTORY_LIB=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
factory_load() {
  local out
  out=$(python3 -I "$FACTORY_LIB/profile.py" env --worktree "${1:?usage: factory_load WORKTREE}") || exit $?
  eval "$out"
}
