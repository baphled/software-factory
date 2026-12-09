#!/bin/bash
# install.sh [--force] : link every versioned pipeline script into FACTORY_DEFAULT, the folder profile.sh names
# (~/.cache/software-factory), or into PIPELINE_DIR.
# Idempotent. A target that is the expected symlink is left alone; a byte-identical regular file is replaced by
# the symlink, and so is a link of its own left dangling (into this source folder, at a script since renamed or
# removed); anything else makes the script refuse unless --force, which replaces it with the link and keeps no
# copy of it (no backups). Per-PR state and one-off wrappers in that directory are never touched.
# One-time move: the scripts used to be linked into a folder named for the first project. When that folder exists,
# the default one does not and PIPELINE_DIR names nothing else, it is moved to the default folder and a link is left
# at the old path, so a path that still names it keeps working (a link that cannot be made puts the folder back).
# Two folders are never merged.
# install.sh --project DIR --profile-ref REF [--profile-path PATH] : make the project's runtime home instead of
# linking anything: <project>/.factory (mode 0700) with a .gitignore holding * and a source.toml naming REF (and
# PATH, else factory.toml). DIR is a repository, a checkout or a worktree of it; profile.py home says where the home
# is. Nothing else is made: keys/, config.json, trusted-src/ and state/ come with the move or from attest.py keygen.
# Idempotent: an existing home and its files are left alone, and a source.toml that differs is refused, never
# overwritten. The home, its .gitignore and its source.toml must be regular paths, never symbolic links; an existing
# home must be mode 0700 and owned by the current user; an existing .gitignore must hold exactly *.
# Run it from the live checkout: from a linked worktree the script refuses unless PIPELINE_DIR names another folder.
set -euo pipefail
SRC=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$SRC/profile.sh"  # FACTORY_DEFAULT: the folder the scripts are linked into
DEST=${PIPELINE_DIR:-$FACTORY_DEFAULT}
usage() { echo "usage: install.sh [--force] | install.sh --project DIR --profile-ref REF [--profile-path PATH]" >&2; exit 2; }
refuse() { echo "install: $*" >&2; exit 1; }
badarg() { echo "install: $*" >&2; exit 2; }
default=$(realpath -m -- "$FACTORY_DEFAULT")
named=${PIPELINE_DIR:-}
[[ -z $named ]] || named=$(realpath -m -- "$named")  # a realpath that cannot answer stops the script here
if [[ -z $named || $named == "$default" ]]; then
  # A linked worktree has a git dir of its own under the common dir; the live checkout's two are one. The caller's
  # GIT_DIR-family redirects are dropped first (they would answer for another repository), and a git that cannot
  # answer is a refusal, never "not a linked worktree". PIPELINE_DIR skips this only when it names another folder.
  git_dirs=$(env -u GIT_DIR -u GIT_COMMON_DIR -u GIT_WORK_TREE git -C "$SRC" rev-parse --path-format=absolute \
    --git-common-dir --git-dir 2>&1) || \
    badarg "cannot tell whether $SRC is a linked worktree: ${git_dirs%%$'\n'*}; run install.sh from the live checkout"
  if [[ ${git_dirs%%$'\n'*} != "${git_dirs#*$'\n'}" ]]; then
    badarg "$SRC is a linked worktree: install.sh runs from the live checkout and never from a feature worktree"
  fi
fi
force=0
project=
ref=
profile_path=
case "${1:-}" in
  --project)
    [[ -n ${2:-} && ${3:-} == --profile-ref && -n ${4:-} ]] || usage
    case "$#:${5:-}" in 4:) ;; 6:--profile-path) [[ -n $6 ]] || usage; profile_path=$6;; *) usage;; esac
    project=$2
    ref=$4;;
  --force) force=1;;
  "") ;;
  *) usage;;
esac
if [[ -n $project ]]; then
  # A refused argument is echoed quoted, so a control character or a space cannot pose as something else.
  [[ $ref =~ ^([0-9a-f]{40}|refs/remotes/[^/[:space:][:cntrl:]]+/[^[:space:][:cntrl:]]+)$ ]] || badarg \
    "--profile-ref $(printf '%q' "$ref") is refused: a 40-hex commit id or refs/remotes/<remote>/<branch>"
  [[ -z $profile_path || $profile_path =~ ^[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*$ ]] || badarg \
    "--profile-path $(printf '%q' "$profile_path") is refused: a relative path inside the repository"
  # A TOML basic string: a quote or a backslash in a branch name is escaped (the path admits neither).
  ref=${ref//\\/\\\\}
  ref=${ref//\"/\\\"}
  set -o noclobber  # a file that appears between its check and its write is never written over or through
  home=$(python3 -I "$SRC/profile.py" home --worktree "$project")
  if [[ -L $home ]]; then
    refuse "home $home is a symbolic link: the home is a folder of its own, never a link to one"
  elif [[ -d $home ]]; then
    access=$(stat -c %a "$home")
    owner=$(stat -c %u "$home")
    [[ $access == 700 ]] || refuse "home $home has mode $access: chmod 700 it"
    [[ $owner == "$(id -u)" ]] || \
      refuse "home $home is owned by uid $owner, not $(id -u): chown it to the account that runs it"
    echo "ok        home $home"
  elif [[ -e $home ]]; then
    refuse "home $home exists and is not a folder"
  else
    mkdir -m 700 -- "$home"
    echo "created   home $home"
  fi
  star=$home/.gitignore
  if [[ -L $star ]]; then
    refuse "$star is a symbolic link: the home holds regular files only (nothing was written through it)"
  elif [[ -e $star ]]; then
    [[ $(<"$star") == "*" ]] || refuse "$star exists and does not hold exactly *: the home must ignore itself"
    echo "ok        $star"
  else
    printf '*\n' > "$star"
    echo "wrote     $star"
  fi
  source=$home/source.toml
  wanted=$(printf 'ref = "%s"\n' "$ref"; [[ -z $profile_path ]] || printf 'path = "%s"\n' "$profile_path")
  if [[ -L $source ]]; then
    refuse "$source is a symbolic link: the home holds regular files only (nothing was written through it)"
  elif [[ -e $source ]]; then
    [[ $(<"$source") == "$wanted" ]] || \
      refuse "$source exists and differs; change the ref by hand (nothing was overwritten)"
    echo "ok        $source"
  else
    printf '%s\n' "$wanted" > "$source"
    echo "wrote     $source"
  fi
  exit 0
fi
if [[ -z $named || $named == "$default" ]]; then
  # The old folder's name is that of the first project; it is written in two parts, as test_layout.py writes the
  # tool's old folder. An old path that is a link (the move already happened) or a default folder that exists
  # (two folders) moves nothing.
  old=$HOME/.cache/"flowstate"-pipeline
  if [[ -d $old && ! -L $old && ! -e $DEST ]]; then
    mv -- "$old" "$DEST" || refuse "cannot move $old to $DEST"
    # A link that cannot be made puts the folder back where it was: nothing is left half-moved. Should the put-back
    # fail too (a full disk), the refusal says where the folder is: a failed mv inside the group would otherwise
    # end the script with no word of its own (errexit).
    ln -s -- "$DEST" "$old" || {
      mv -- "$DEST" "$old" || \
        refuse "cannot leave a link at $old, nor put the folder back: nothing is lost, the folder is at $DEST"
      refuse "cannot leave a link at $old; the folder was put back"
    }
    echo "moved     $old -> $DEST; a link is left at the old path"
  fi
fi
mkdir -p "$DEST"
refused=0
# Old names that still link to a script's new one, for callers that name the old path (job bot-review-naming).
compat_old=(copilot_comments.sh); compat_new=(bot_comments.sh)
link_one() {  # link_one NAME SRCFILE : link DEST/NAME to SRCFILE as the rules above say
  local name=$1 src=$2 target=$DEST/$1
  if [[ -L $target && $(readlink "$target") == "$src" ]]; then echo "ok        $name"; return 0; fi
  if [[ -L $target && ! -e $target && $(dirname -- "$(readlink "$target")") == "$SRC" ]]; then
    # Its own stale link: a script renamed or removed here left it pointing at nothing in the source folder.
    ln -sfn -- "$src" "$target"; echo "replaced  $name (its old link pointed at a removed script)"; return 0
  fi
  if [[ -e $target || -L $target ]]; then
    if [[ -f $target && ! -L $target ]] && cmp -s "$src" "$target"; then
      :
    elif [[ $force == 1 ]]; then
      :  # --force: the link below replaces it; no copy is kept
    else
      echo "REFUSED   $name: $target exists and is neither the expected symlink nor identical to the repo copy (use --force)" >&2
      refused=1; return 0
    fi
  fi
  ln -sfn -- "$src" "$target"
  echo "linked    $name"
}
for src in "$SRC"/*.sh "$SRC"/*.py; do
  name=$(basename "$src")
  case $name in test_*|install.sh) continue;; esac
  link_one "$name" "$src"
  for i in "${!compat_new[@]}"; do
    [[ $name == "${compat_new[$i]}" ]] && link_one "${compat_old[$i]}" "$src"
  done
done
[[ $refused == 0 ]] || { echo "install: some targets were refused; nothing was overwritten for them" >&2; exit 1; }
