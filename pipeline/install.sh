#!/bin/bash
# install.sh [--force] : link every versioned pipeline script into ~/.cache/flowstate-pipeline.
# Idempotent. A target that is the expected symlink is left alone; a byte-identical regular file is replaced by
# the symlink; anything else makes the script refuse unless --force, which first backs the target up under
# $PIPELINE_DIR/backup-install-<UTC timestamp>/. Per-PR state and one-off wrappers in that directory are never touched.
set -euo pipefail
SRC=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
DEST=${PIPELINE_DIR:-$HOME/.cache/flowstate-pipeline}
force=0
case "${1:-}" in --force) force=1;; "") ;; *) echo "usage: install.sh [--force]" >&2; exit 2;; esac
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
