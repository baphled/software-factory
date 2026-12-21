# The software factory's own targets. `make check` runs the test commands of README.md (ci.yml, ci-next.yml and
# release.yml run them through pipeline/run_tests.py);
# `make release` cuts a release with the tool in pipeline/.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.ONESHELL:
DRY_RUN ?= 0
export DRY_RUN BOUNDARY RECORD   # the recipes read them from the environment, so the shell never re-parses them;
# make itself still expands a $(...) given on the make command line, which is the caller's own authority

.PHONY: check fast release release-restore

check:
	python3 -B -m unittest discover -s signers -p 'test_*.py'
	python3 -B -m unittest discover -s pipeline -p 'test_*.py'
	python3 -B -m unittest discover -s runner/admission -t . -p 'test_*.py'

# `make fast` is the same three suites for local use: spec files in parallel (JOBS, default 4), and the slow
# differential spec only when it or what it depends on changed (pipeline/checks/, profile.py, its helper
# specs) or ALL=1. PR CI runs run_tests.py with --jobs 4 --all, never this target.
fast:
	python3 -B pipeline/run_tests.py --jobs $${JOBS:-4} $$([ "$${ALL:-0}" = 1 ] && echo --all)

# A release is next merged --no-ff into main and pushed to main by the release tool, pipeline/release_cli.py,
# which reads this repository's profile (factory.toml) for the branches, the remote and the folder of the record.
# Run from the release worktree (the profile's repository.release_worktree), on main, clean and at origin/main,
# it lifts main's protection (a repository the forge cannot protect is released without that, and a protection with
# nothing to lift, no review rule and admins not enforced, is left as it is and read back after the release; the
# record says so either way), merges, pushes with --no-verify, waits for the Release workflow, verifies the
# chore(release) commit and its tag, and restores the protection with a read-back; the tool's exit 6 is a restore
# that did not read back equal (make reports every failed recipe with its own exit 2 and the tool's exit in its
# error line). A candidate already on main, or a range with nothing releasable, is no refusal: the tool says
# `nothing to release`, exits 0 and keeps no record, in a dry run as in a release. A pending record of a release
# that did not end (a crash after its lift) under the attempts folder refuses the release, and the dry run, naming
# the record and the command that puts that release's protection back; the record then stays, refusing every
# release, until `make release-restore RECORD=<dir>` puts that protection back and closes the record as restored.
# release.yml, on that push, runs the tests and then semantic-release: it computes the version from the
# conventional commits (.releaserc.json), tags, publishes the GitHub release and commits CHANGELOG.md and
# VERSION. The record of a release is under the profile's evidence root: <date>-release-* under its attempts.
# The rules of a release are AGENTS.md's: changes reach next by pull request only, CHANGELOG.md and VERSION are
# the bot's and are never edited, nothing is tagged by hand, and main is never merged into next.
# DRY_RUN=1 (on the command line or in the environment) runs every check and prints what would be merged and
# pushed; nothing is lifted, merged or pushed. Empty or 0 is the release; any other value (true, yes, 2) stops
# the recipe before the tool runs, so a typo is never a real release. BOUNDARY=<sha> names the candidate; it must
# be next's tip. `make release-restore RECORD=<dir>` puts a release record's protection back: after a failed
# restore, or while a pending record of an unfinished release refuses the release; one still pending, read back
# equal to its backup, is then sealed with the outcome restored and renamed `-release-restored-<sha12>`, and
# refuses no longer. DRY_RUN, BOUNDARY and RECORD reach the recipes through the environment, as they were given,
# and the tool gets BOUNDARY and RECORD as one argument each: a quote, a space or a `$(...)` in them is never the
# shell's to run; the tool refuses what is not a candidate.
# The tool must run from a checkout whose main predates it: a release is cut from what main holds, and this
# file and pipeline/release_cli.py reach main only with the release they cut. pipeline/release_gate.sh, which
# fires the release after a merge, runs the tool from an export of origin/next against the main worktree, so it
# never depends on what main holds; by hand, run this target from a main that has the tool.
# A hand-run `make release` now syncs the live checkout to the new tag when release.live_checkout is set (not for a
# dry run, nor for `nothing to release`); a failed sync leaves the release standing and exits with the sync's code.
release:
	@if [[ $$DRY_RUN != '' && $$DRY_RUN != 0 && $$DRY_RUN != 1 ]]; then
		echo "release: DRY_RUN must be empty, 0 or 1, not '$$DRY_RUN': nothing is released" >&2; exit 2
	fi
	set -- --worktree .
	[[ $$DRY_RUN == 1 ]] && set -- "$$@" --dry-run
	[[ -n $${BOUNDARY:-} ]] && set -- "$$@" --boundary "$$BOUNDARY"
	tag() { git fetch -q --tags origin main 2>/dev/null && git describe --tags --abbrev=0 origin/main 2>/dev/null || true; }
	before=$$(tag)
	python3 -B pipeline/release_cli.py "$$@"
	# Only a release really cut moves the live checkout: not a dry run, not the "nothing to release" answer (exit 0).
	[[ $$DRY_RUN == 1 ]] && exit 0
	after=$$(tag)
	[[ -n $$after ]] || { echo "release: tag lookup failed; run factory software release-sync" >&2; exit 0; }
	[[ $$after != "$$before" ]] || exit 0
	python3 -B pipeline/live_sync.py --worktree . --tag "$$after" || { rc=$$?
		echo "release stands; live sync failed (exit $$rc): run factory software release-sync" >&2; exit $$rc; }

release-restore:
	@python3 -B pipeline/release_cli.py --restore "$${RECORD:-}"
