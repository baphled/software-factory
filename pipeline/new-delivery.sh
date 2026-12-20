#!/bin/bash
# new-delivery.sh SLUG [WORKTREE] : start a delivery's glue files from the blank templates of templates/.
# Copies body.md, task.txt, findings.json and msg.txt into the profile's paths.work as SLUG-body.md, SLUG-task.txt,
# SLUG-findings.json and SLUG-msg.txt, the names the step scripts read. With `evidence.deliveries = "store"` they go,
# under their own names, into the delivery's folder of the store (delivery_dir.sh); the step scripts still read
# paths.work until later changes move them. Refuses (exit 1, nothing written)
# when any of the four exists: a delivery already started is never overwritten. Each file is written whole under a
# temporary name in the folder and linked into place, so a TERM leaves no half-written file. Exit 2: bad arguments or
# a folder delivery_dir.sh refuses; 4: no profile.
# The project is the worktree's profile (profile.sh, profile.py); without WORKTREE it is FACTORY_HOME's.
set -euo pipefail
usage() { echo "usage: new-delivery.sh SLUG [WORKTREE]  (SLUG: letters, digits, . _ -, not starting with -)" >&2; exit 2; }
[[ $# -ge 1 && $# -le 2 && ${1:-} =~ ^[A-Za-z0-9._][A-Za-z0-9._-]*$ && $1 != . && $1 != .. ]] || usage
slug=$1; wt=${2:-}
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
. "$here/profile.sh"; factory_load "$wt"
templates=$here/../templates
names=(body.md task.txt findings.json msg.txt)
for name in "${names[@]}"; do
  [[ -f $templates/$name ]] || { echo "new-delivery: template $templates/$name is missing" >&2; exit 1; }
done
D=$("$here/delivery_dir.sh" "$slug") || exit 2
store=; [[ ${FACTORY_EVIDENCE_DELIVERIES:-work} == store ]] && store=1
target() { if [[ -n $store ]]; then echo "$D/$1"; else echo "$D/$slug-$1"; fi; }
for name in "${names[@]}"; do
  [[ ! -e $(target "$name") ]] || { echo "new-delivery: $(target "$name") exists; nothing written" >&2; exit 1; }
done
mkdir -p "$D"
tmp=
trap '[[ -z $tmp ]] || rm -f -- "$tmp"' EXIT
trap 'exit 143' TERM INT HUP
for name in "${names[@]}"; do
  final=$(target "$name")
  tmp=$(mktemp "$D/.new-delivery.XXXXXX")
  cat -- "$templates/$name" > "$tmp"
  chmod "$(printf '%03o' $((0666 & ~$(umask))))" "$tmp"  # mktemp makes it 0600; a copied file has the default mode
  # ln, not mv: it never replaces, so a file made since the check above is kept.
  ln -- "$tmp" "$final" 2>/dev/null || {
    [[ -e $final ]] && echo "new-delivery: $final appeared meanwhile; not replaced" >&2 || echo "new-delivery: cannot link $final" >&2
    exit 1
  }
  rm -f -- "$tmp"; tmp=
  echo "made $final"
done
if [[ -n $store ]]; then
  echo "next: fill them in; the step scripts and delivery_status.py still read paths.work, so copy them there to ship"
else
  echo "next: fill them in, then ship.sh; delivery_status.py says where $slug stands"
fi
