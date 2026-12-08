"""Git operations for the release tool: check the release worktree, validate the candidate, merge the
integration branch into the release branch with ``--no-ff`` preserving history, check that history, and push
the merge.

A release is a ``git merge --no-ff`` of the candidate into the release branch with a fixed message, so the
release branch keeps every original commit by its original SHA. ``require_worktree`` is the gate before
anything else: it fetches both branches and refuses a worktree that is not on the release branch, is dirty,
or is not at the release branch's remote tip. ``require_candidate`` refuses a candidate that is not on the
integration branch, and answers one that is already on the release branch with ``NothingToMerge``: the range holds
no commit, so there is nothing to release. ``merge`` performs the no-ff merge and returns the
merge SHA; a merge that fails is aborted first, so the worktree is as it was. ``require_two_parents`` refuses
anything but a two-parent merge, which is how a squash or a fast-forward is rejected.
``require_originals`` checks every commit in ``old_release..candidate`` is reachable from the merge.
``push`` pushes the merge to the release branch with ``--no-verify`` (the one authorised hook exemption, since
a repository's pre-push hook may reject the release branch) and never ``--force``.

Every git call goes through an injected ``run`` returning ``Result(returncode, stdout, stderr)``, so the command
construction is testable with a fake and the behaviours with throwaway repositories. ``git_runner`` binds the
real git to a working directory.
"""
import subprocess
from collections import namedtuple

Result = namedtuple("Result", "returncode stdout stderr")


def merge_message(integration, release):
    """The fixed subject of a release merge: both branch names are the profile's."""
    return "Merge branch '%s' into %s for release" % (integration, release)


class ReleaseGitError(RuntimeError):
    """A release git operation that failed or would break history."""


class NothingToMerge(ReleaseGitError):
    """The candidate is already on the release branch: the range holds no commit, so there is nothing to release
    (release_cli says so and exits 0; every other git refusal is exit 2)."""


def git_runner(cwd):
    """A ``run(args)`` that executes ``git <args>`` in ``cwd`` and returns a Result."""
    def run(args):
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
        return Result(done.returncode, done.stdout.strip(), done.stderr.strip())
    return run


def _check(result, what):
    if result.returncode != 0:
        raise ReleaseGitError(what + ": " + (result.stderr or result.stdout))
    return result.stdout


def _is_ancestor(commit, ref, run):
    return run(["merge-base", "--is-ancestor", commit, ref]).returncode == 0


def require_worktree(run, remote, integration, release):
    """Fetch both branches, then refuse a worktree that is not on the release branch, is dirty, or is not at
    the release branch's remote tip; the refusals name the fix."""
    _check(run(["fetch", "-q", remote, integration, release]), "fetch")
    branch = _check(run(["branch", "--show-current"]), "branch --show-current").strip()
    if branch != release:
        raise ReleaseGitError("release worktree is not on %s but on %s: run this from the %s worktree"
                              % (release, branch or "a detached HEAD", release))
    if _check(run(["status", "--porcelain"]), "status --porcelain").strip():
        raise ReleaseGitError("release worktree is dirty: commit or stash first (git status)")
    tip = "refs/remotes/%s/%s" % (remote, release)
    head = _check(run(["rev-parse", "HEAD"]), "rev-parse HEAD").strip()
    there = _check(run(["rev-parse", tip]), "rev-parse " + tip).strip()
    if head != there:
        raise ReleaseGitError("%s is not at %s/%s (%s here, %s on %s): bring it in line first "
                              "(git merge --ff-only %s/%s)"
                              % (release, remote, release, head[:7], there[:7], remote, remote, release))


def require_candidate(candidate, run, integration, release):
    """Refuse a candidate that is not on the integration branch; one already on the release branch is
    ``NothingToMerge`` (both refs named in full)."""
    if not _is_ancestor(candidate, integration, run):
        raise ReleaseGitError("candidate is not on %s: %s" % (integration, candidate))
    if _is_ancestor(candidate, release, run):
        raise NothingToMerge("candidate is already on %s: %s" % (release, candidate))


def merge(candidate, run, message):
    """Merge the candidate with ``--no-ff`` and the release message; return the merge SHA. A merge that fails
    is aborted first (a conflicted worktree is left as it was; a merge git never started has nothing to abort)."""
    done = run(["merge", "--no-ff", "-m", message, candidate])
    if done.returncode != 0:
        run(["merge", "--abort"])
        raise ReleaseGitError("merge: " + (done.stderr or done.stdout))
    return _check(run(["rev-parse", "HEAD"]), "rev-parse HEAD")


def parents(commit, run):
    """The parent SHAs of a commit, in order."""
    return _check(run(["rev-list", "--parents", "-n", "1", commit]), "rev-list parents").split()[1:]


def require_two_parents(merge_sha, run):
    """Refuse anything but a two-parent merge; this is how a squash or a fast-forward is rejected."""
    got = parents(merge_sha, run)
    if len(got) != 2:
        raise ReleaseGitError("not a two-parent merge (got %d parents): a squash or rebase is refused" % len(got))
    return got


def require_originals(old_release, candidate, run):
    """Refuse unless every commit in ``old_release..candidate`` is reachable from the merge by original SHA."""
    revs = _check(run(["rev-list", old_release + ".." + candidate]), "rev-list range").split()
    for rev in revs:
        if not _is_ancestor(rev, "HEAD", run):
            raise ReleaseGitError("original commit not preserved on the release branch: " + rev)
    return revs


def push(merge_sha, remote, release, run):
    """Push the merge to the release branch with ``--no-verify`` and never ``--force``."""
    _check(run(["push", "--no-verify", remote, merge_sha + ":refs/heads/" + release]), "push")
