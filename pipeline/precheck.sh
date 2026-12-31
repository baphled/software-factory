#!/bin/bash
# precheck.sh WORKTREE BASE_SHA [SLUG] : run the profile's precheck gates (the ones that only read commits) on the
# worktree's uncommitted changes, before ship.sh, without touching the worktree or its branch.
# It commits the working tree into a throwaway detached worktree and runs the gates there. Exit 0 all pass.
# The worktree's profile (profile.sh, profile.py) says which gates run (gates.py runs them) and where the scratch
# folder is. A project whose gates need its dependency folder makes it a precheck gate of its own; nothing is linked in.
# With SLUG, the change is first held to that delivery's packet (checks/packet_scope.py); its exit 1 or 2 is this one's.
set -uo pipefail
wt=$1; base=$2
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
if (($# > 2)); then
  [[ -n $3 && $3 != -* && $3 != */* && $3 != . && $3 != .. ]] || { echo "precheck: refused slug: $3" >&2; exit 1; }
  python3 -I "$FACTORY_LIB/checks/packet_scope.py" \
    --packet "$FACTORY_EVIDENCE_ROOT/$FACTORY_EVIDENCE_TREE/$FACTORY_EVIDENCE_ATTEMPTS/$3/$FACTORY_RECORDS_PACKET_FILE" \
    --policy "${FACTORY_ADMISSION_POLICY:-}" --profile "$FACTORY_PROFILE_PATH" --base "$base" --worktree "$wt" || exit
fi
scratch=$(mktemp -d "$FACTORY_PATHS_SCRATCH/precheck.XXXXXX"); tmp=$scratch/wt
cleanup() { git -C "$wt" worktree remove --force "$tmp" >/dev/null 2>&1; rm -rf "$scratch"; }; trap cleanup EXIT
git -C "$wt" worktree add -q --detach "$tmp" HEAD || exit 2
git -C "$wt" diff HEAD --binary > "$scratch/work.patch"
git -C "$wt" ls-files --others --exclude-standard -z | (cd "$wt" && xargs -0 -r tar -cf "$scratch/new.tar")
cd "$tmp" && { [[ ! -s $scratch/work.patch ]] || git apply --index "$scratch/work.patch"; } && { [[ ! -s $scratch/new.tar ]] || tar -xf "$scratch/new.tar"; }
git add -A && git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q -m "precheck" || { echo "precheck: nothing to check" >&2; exit 2; }
# The profile's precheck gates, in order, each printed as == NAME; every one runs and a failed blocking one is named.
# The security scan's report goes under the scratch folder (the scan creates it and refuses an existing one).
factory_gates --phase precheck --worktree . --var "BASE_SHA=$base" --var "REPORT=$scratch/sec"
rc=$?
# Reported, never required: a project that names no folder for the icm-architect skill is told once, after its gates.
# The exit status stays the gates' own. (A project that names one has the icm gate check it.)
if [[ -z ${FACTORY_ICM_SKILL_DIR:-} ]]; then
  echo "== icm-architect skill (reported, not required)"
  echo "not set: set icm.skill_dir and track <folder>/icm-architect/SKILL.md"
fi
# Reported, never required: with docs.evidence_check on, the store's page and structure faults, one `notice:` line each.
# The store is outside the repository, so a fault or a check that cannot run never changes the exit status. The check
# reads the profile as the loader read it (that commit's bytes), from the worktree, not from the throwaway copy.
if [[ ${FACTORY_DOCS_EVIDENCE_CHECK:-false} == true ]]; then
  git -C "$wt" show "$FACTORY_PROFILE_COMMIT:$FACTORY_PROFILE_PATH" 2>&1 |
    python3 -I "$FACTORY_LIB/checks/evidence_docs.py" --file /dev/stdin --structure --worktree "$wt" 2>&1 |
    sed -e 's/^evidence_docs: unavailable: /store check cannot run: /' -e 's/^/notice: /'
fi
exit $rc
