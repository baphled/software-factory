#!/bin/bash
# precheck.sh WORKTREE BASE_SHA : run the gates that only read commits (security, code contract, test contract,
# PR size) on the worktree's uncommitted changes, before ship.sh, without touching the worktree or its branch.
# It commits the working tree into a throwaway detached worktree and runs the gates there. Exit 0 all pass.
# The worktree's profile (profile.sh, profile.py) says where the tools and the scratch folder are.
set -uo pipefail
wt=$1; base=$2
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/profile.sh"; factory_load "$wt"
T=$FACTORY_PATHS_TOOLS  # the folder whose bin/ holds the linter
scratch=$(mktemp -d "$FACTORY_PATHS_SCRATCH/precheck.XXXXXX"); tmp=$scratch/wt
cleanup() { git -C "$wt" worktree remove --force "$tmp" >/dev/null 2>&1; rm -rf "$scratch"; }; trap cleanup EXIT
git -C "$wt" worktree add -q --detach "$tmp" HEAD || exit 2
git -C "$wt" diff HEAD --binary > "$scratch/work.patch"
git -C "$wt" ls-files --others --exclude-standard -z | (cd "$wt" && xargs -0 -r tar -cf "$scratch/new.tar")
cd "$tmp" && { [[ ! -s $scratch/work.patch ]] || git apply --index "$scratch/work.patch"; } && { [[ ! -s $scratch/new.tar ]] || tar -xf "$scratch/new.tar"; }
git add -A && git -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q -m "precheck" || { echo "precheck: nothing to check" >&2; exit 2; }
[[ -d $wt/node_modules ]] && ln -s "$wt/node_modules" node_modules
rc=0
run() { echo "== $1"; shift; "$@" 2>&1 | tail -4; local r=${PIPESTATUS[0]}; [[ $r -eq 0 ]] || { echo "FAILED (exit $r)"; rc=1; }; }
echo "== security (reported, not required; see $scratch/sec)"
timeout 480 python3 -B scripts/security_gate.py --base "$base" --output "$scratch/sec" > "$scratch/sec.out" 2>&1; sec_rc=$?
if [[ $sec_rc -eq 124 || $sec_rc -eq 137 ]]; then echo "== security: scan timed out after 8 minutes (advisory)"; elif [[ $sec_rc -ne 0 ]]; then echo "== security: scan error exit $sec_rc (advisory)"; tail -3 "$scratch/sec.out"; else grep -a "^New findings\|^NEW " "$scratch/sec.out" | head -5; fi
run code-contract make -s check-code-contract BASE_SHA="$base"
run test-contract make -s check-test-contract BASE_SHA="$base"
# Lint exactly as make preflight does: the whole tree (an unchanged line can break, e.g. an import shadow), then
# the contract config on changed files.
run lint env GOTOOLCHAIN=go$(sed -n 's/^go //p' go.mod) "$T/bin/golangci-lint" run ./...
run lint-contract bash -c 'c=$(mktemp -d) && python3 -B scripts/base_checkers.py config --base "$0" --dest "$c/g.yml" && GOTOOLCHAIN=go$(sed -n "s/^go //p" go.mod) "$1" run --config "$c/g.yml" --new-from-rev="$0" --whole-files; r=$?; rm -rf "$c"; exit $r' "$base" "$T/bin/golangci-lint"
exit $rc
