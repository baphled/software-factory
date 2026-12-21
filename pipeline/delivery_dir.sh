#!/bin/bash
# delivery_dir.sh SLUG : print the folder of one delivery's files, an absolute path, one line.
# `evidence.deliveries = "store"`: <evidence.root>/<tree>/<attempts>/SLUG/work, made here with the caller's default
# mode (the evidence root is never made); otherwise paths.work, as today. The mode is read from the exported
# FACTORY_EVIDENCE_DELIVERIES at each call, so a caller may set it for one call. The profile is the caller's to load
# (profile.sh, its loader function); this script reads the exported keys and loads nothing. Exit 2 with one line: bad arguments, no profile
# loaded, a slug that is not one plain word, an evidence root that is not a folder, a folder that resolves outside
# the tree. No key, token or signing file is ever placed in the folder.
set -euo pipefail
die() { echo "delivery_dir: $*" >&2; exit 2; }
[[ $# -eq 1 ]] || die "usage: delivery_dir.sh SLUG"
slug=$1
[[ -n ${FACTORY_PATHS_WORK:-} ]] || die "no profile loaded: source profile.sh and load it first"
[[ $slug =~ ^[A-Za-z0-9._][A-Za-z0-9._-]*$ && $slug != . && $slug != .. ]] || die "the slug is one word of letters, digits, . _ -, not starting with -"
case ${FACTORY_EVIDENCE_DELIVERIES:-work} in
  work) printf '%s\n' "$FACTORY_PATHS_WORK"; exit 0 ;;
  store) [[ $slug != .* ]] || die "in store mode the slug does not start with a dot: the folder would be hidden" ;;
  *) die "evidence.deliveries is work or store" ;;
esac
root=${FACTORY_EVIDENCE_ROOT:-}
[[ -n $root && -d $root ]] || die "evidence root ${root:-(unset)} is not a folder"
tree=$(realpath -e -- "$root/$FACTORY_EVIDENCE_TREE" 2>/dev/null) || die "evidence tree $root/$FACTORY_EVIDENCE_TREE is not a folder"
[[ -d $tree ]] || die "evidence tree $tree is not a folder"
dir=$tree/$FACTORY_EVIDENCE_ATTEMPTS/$slug/work
# Resolve every link before anything is made: the folder, made or not, must lie inside the tree.
resolved=$(realpath -m -- "$dir")
[[ $resolved == "$tree"/* ]] || die "$dir resolves outside the evidence tree"
mkdir -p -- "$resolved"
[[ $(realpath -e -- "$resolved") == "$resolved" ]] || die "$dir resolves outside the evidence tree"
printf '%s\n' "$resolved"
