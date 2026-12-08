# The software factory's own targets. `make check` runs both test commands of README.md (ci.yml, ci-next.yml and
# release.yml run the same two); `make release` merges next into main for a release.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.ONESHELL:
DRY_RUN ?= 0

.PHONY: check release

check:
	python3 -B -m unittest discover -s signers -p 'test_*.py'
	python3 -B -m unittest discover -s pipeline -p 'test_*.py'

# A release is next merged --no-ff into main and pushed to main. release.yml, on that push, runs the tests and then
# semantic-release: it computes the version from the conventional commits (.releaserc.json), tags, publishes the
# GitHub release and commits CHANGELOG.md and VERSION. This target makes the merge in the checkout it is run in and
# names the push; it never pushes. Pushing main, and the protection on main, stay with the owner.
# DRY_RUN=1 (on the command line or in the environment) refuses nothing: it prints the log and the commands, and
# merges nothing. Only origin/main and origin/next are fetched first, so what it prints is what the remote holds.
# A shell's $ is written $$ here: make expands every $( it reads.
release:
	@git fetch -q origin main next
	if [[ $(DRY_RUN) == 1 ]]; then
		echo "release: dry run (DRY_RUN=1): nothing is merged or pushed"
		echo '$$ git log origin/main..origin/next'
		git log --oneline origin/main..origin/next
		echo "\$$ git merge --no-ff origin/next -m 'Merge branch next into main for release'"
		echo '$$ git push origin main'
		exit 0
	fi
	branch=$$(git branch --show-current)
	[[ -n $$branch ]] || branch='a detached HEAD'
	if [[ $$branch != main ]]; then
		printf 'release: not on main but on %s: run this from the main worktree\n' "$$branch" >&2
		exit 1
	fi
	if [[ -n $$(git status --porcelain) ]]; then
		echo "release: main worktree is dirty: commit or stash first (git status)" >&2
		exit 1
	fi
	if [[ $$(git rev-parse HEAD) != $$(git rev-parse origin/main) ]]; then
		echo "release: main is not at origin/main ($$(git rev-parse --short HEAD) here, $$(git rev-parse --short origin/main) on origin)" >&2
		echo "           bring it in line first (git merge --ff-only origin/main)" >&2
		exit 1
	fi
	if [[ $$(git rev-list --count origin/main..origin/next) -eq 0 ]]; then
		echo "release: nothing to release: origin/next is already on origin/main"
		exit 0
	fi
	if ! git merge --no-ff origin/next -m 'Merge branch next into main for release'; then
		git merge --abort 2>/dev/null || true
		echo "release: the merge of origin/next conflicted: aborted, main is as it was. Merge origin/main into next" >&2
		echo "           (and merge that through review), then release again" >&2
		exit 1
	fi
	echo "release: origin/next is merged into main here ($$(git rev-parse --short HEAD)); pushing main cuts the release:"
	echo '  $$ git push origin main'
