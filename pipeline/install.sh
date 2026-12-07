#!/bin/bash
# install.sh [--force] : link every versioned pipeline script into ~/.cache/flowstate-pipeline.
# Idempotent. A target that is the expected symlink is left alone; a byte-identical regular file is replaced by
# the symlink; anything else makes the script refuse unless --force, which first backs the target up under
# $PIPELINE_DIR/backup-install-<UTC timestamp>/. Per-PR state and one-off wrappers in that directory are never touched.
# install.sh --project DIR --profile-ref REF [--profile-path PATH] : make the project's runtime home instead of
# linking anything: <project>/.factory (mode 0700) with a .gitignore holding * and a source.toml naming REF (and
# PATH, else factory.toml). DIR is a repository, a checkout or a worktree of it; profile.py home says where the home
# is. Nothing else is made: keys/, config.json, trusted-src/ and state/ come with the move or from attest.py keygen.
# Idempotent: an existing home and its files are left alone, and a source.toml that differs is refused, never
# overwritten. Run it from the live checkout: from a linked worktree the script refuses unless PIPELINE_DIR is set.
set -euo pipefail
SRC=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
DEST=${PIPELINE_DIR:-$HOME/.cache/flowstate-pipeline}
usage() { echo "usage: install.sh [--force] | install.sh --project DIR --profile-ref REF [--profile-path PATH]" >&2; exit 2; }
refuse() { echo "install: $*" >&2; exit 1; }
badarg() { echo "install: $*" >&2; exit 2; }
if [[ -z ${PIPELINE_DIR:-} ]]; then
  # A linked worktree has a git dir of its own under the common dir; the live checkout's two are one.
  git_dirs=$(git -C "$SRC" rev-parse --path-format=absolute --git-common-dir --git-dir 2>/dev/null) || git_dirs=
  if [[ -n $git_dirs && ${git_dirs%%$'\n'*} != "${git_dirs#*$'\n'}" ]]; then
    echo "install: $SRC is a linked worktree: install.sh runs from the live checkout and never from a feature worktree" >&2
    exit 2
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
  [[ $ref =~ ^([0-9a-f]{40}|refs/remotes/[^/[:space:][:cntrl:]]+/[^[:space:][:cntrl:]]+)$ ]] || badarg \
    "--profile-ref $ref is refused: a 40-hex commit id or refs/remotes/<remote>/<branch>"
  [[ -z $profile_path || $profile_path =~ ^[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*$ ]] || badarg \
    "--profile-path $profile_path is refused: a relative path inside the repository"
  # A TOML basic string: a quote or a backslash in a branch name is escaped (the path admits neither).
  ref=${ref//\\/\\\\}
  ref=${ref//\"/\\\"}
  home=$(python3 -I "$SRC/profile.py" home --worktree "$project")
  if [[ -d $home ]]; then
    [[ $(stat -c %a "$home") == 700 ]] || refuse "home $home has mode $(stat -c %a "$home"): chmod 700 it"
    echo "ok        home $home"
  elif [[ -e $home ]]; then
    refuse "home $home exists and is not a folder"
  else
    mkdir -m 700 -- "$home"
    echo "created   home $home"
  fi
  star=$home/.gitignore
  if [[ -e $star ]]; then
    grep -qx '\*' "$star" || refuse "$star exists and does not hold *: the home must ignore itself"
    echo "ok        $star"
  else
    printf '*\n' > "$star"
    echo "wrote     $star"
  fi
  source=$home/source.toml
  wanted=$(printf 'ref = "%s"\n' "$ref"; [[ -z $profile_path ]] || printf 'path = "%s"\n' "$profile_path")
  if [[ -e $source ]]; then
    [[ $(<"$source") == "$wanted" ]] || \
      refuse "$source exists and differs; change the ref by hand (nothing was overwritten)"
    echo "ok        $source"
  else
    printf '%s\n' "$wanted" > "$source"
    echo "wrote     $source"
  fi
  exit 0
fi
mkdir -p "$DEST"
backup=""
refused=0
for src in "$SRC"/*.sh "$SRC"/*.py; do
  name=$(basename "$src")
  case $name in test_*|install.sh) continue;; esac
  target=$DEST/$name
  if [[ -L $target && $(readlink "$target") == "$src" ]]; then echo "ok        $name"; continue; fi
  if [[ -e $target || -L $target ]]; then
    if [[ -f $target && ! -L $target ]] && cmp -s "$src" "$target"; then
      :
    elif [[ $force == 1 ]]; then
      [[ -n $backup ]] || { backup=$DEST/backup-install-$(date -u +%Y%m%dT%H%M%SZ); mkdir -p "$backup"; }
      cp -a -- "$target" "$backup/$name"
      echo "backed up $name -> $backup/"
    else
      echo "REFUSED   $name: $target exists and is neither the expected symlink nor identical to the repo copy (use --force)" >&2
      refused=1; continue
    fi
  fi
  ln -sfn -- "$src" "$target"
  echo "linked    $name"
done
[[ $refused == 0 ]] || { echo "install: some targets were refused; nothing was overwritten for them" >&2; exit 1; }
