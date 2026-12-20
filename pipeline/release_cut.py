"""Release cut orchestration: prepare, publish and verify a release, and always put the release branch's
protection back, leaving a sealed evidence record.

The flow is fixed. Prepare refuses first while a pending record of a release that did not end is under the
attempts folder: a crash after its lift leaves the release branch lifted, and that lifted protection is all this
release could read as its backup, so nothing is read, lifted or pushed until that record's backup is put back
(``release_cli.py --restore``). ``require_worktree`` (release_git) then checks that the worktree is on the
release branch, clean and at its remote tip, and prepare refuses a candidate that is not the live integration tip
(the forge's own answer, in the profile's repository) or whose required checks are not all green, before it reads
and keeps the release branch's protection backup: it does not lift yet. A candidate already on the release branch,
or a range with nothing releasable, is not a refusal but ``NOTHING_TO_RELEASE``: nothing was read, lifted or
pushed, the staging record is removed, and ``release_cli`` says "nothing to release" and exits 0.
The required checks are the integration branch's live protection minus the profile's admission context (a pull
request head carries it, the integration tip does not); a forge that cannot protect the branch answers 403 or
404, or its protection names no required check, and the profile's ``checks.required`` are the required checks
instead, which the record says. The second case is intended, and new: before, a protection that named no
required check refused the release ("no required checks configured"); the profile's list errs toward requiring
checks. Likewise a release branch the forge cannot protect is released without a lift or a restore, and the
record says so; one whose protection holds nothing to lift (no review rule, admins not enforced:
``nothing_to_lift``) is released without a put as well, but its protection is read back after the release and
compared with the backup.
A protection the forge answers in a shape the tool cannot read is refused, naming the branch. ``cut`` lifts,
publishes (``--no-ff`` merge, history checks, push), waits for the Release workflow (injected, so the polling
lives in the CLI), and verifies by observing the ``chore(release)`` bot commit and its tag: the version is read,
never chosen; a pushed merge with no bot commit is a partial-release failure. Restore, seal and finalize always
run after the main steps, on success and on any caught failure, so protection is restored and the record sealed
on every path, including an exception after the lift (for an unprotected release branch the restore's read-back
equal check is vacuous, and the record logs exactly that). Restore reads the protection back and compares it,
and a mismatch raises ``RestoreMismatch`` (exit 6), which takes priority over any other failure, even when the
release itself succeeded.

``resume`` finishes a release whose Release workflow stopped after the merge to the release branch: it refuses
(leaving no record, so it never pauses automatic releases) unless that branch holds commits after the last tag and
no release commit and its tip has a failed or cancelled Release run; it then lifts, reruns the failed jobs (twice
at most, and only after a failed or cancelled conclusion), waits, verifies and restores as ``cut`` does.

Every collaborator (the project, the transport, the git runner, the clock and the attempts directory) is
injected through a ``Context``, so the whole flow is testable with fakes.
"""
import dataclasses
import os
import re

import release_git as rgit
import release_protection as prot
import release_record as rec
import release_verify
from release_transport import ProtectionUnavailable, TransportError

RELEASABLE = ("feat", "fix", "perf", "refactor")
HEADER = re.compile(r"^([a-z]+)(\([^)]*\))?(!)?:")
BREAKING = re.compile(r"^BREAKING[ -]CHANGE:", re.M)
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
RERUNS = 2  # the most a resume reruns the Release workflow
BOT = re.compile(r"^chore\(release\): ([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)")


class ReleaseError(RuntimeError):
    """A release step that refused: a bad worktree or candidate, red CI or a verification failure."""


class NothingToRelease(ReleaseError):
    """The range from the release branch to the candidate holds no commit of a releasable type: there is nothing to
    release, no record is kept and the exit is 0."""


# What a caller treats as "nothing to release" (release_cli prints it and exits 0): this module's own error, and
# release_git's for a candidate already on the release branch.
NOTHING_TO_RELEASE = (NothingToRelease, rgit.NothingToMerge)


class RestoreMismatch(RuntimeError):
    """The protection read back after restore did not match the backup; the overall exit is 6."""


@dataclasses.dataclass(frozen=True)
class Context:
    """One release's injected collaborators: the project (its profile's repository, checks and evidence), the
    forge, git, the clock and the attempts folder the record is written under."""
    repo: str
    integration_branch: str
    release_branch: str
    remote: str
    attempts: str
    required: tuple  # checks.required: the contexts required when the forge cannot protect the integration branch
    pr_only: tuple   # checks.admission_context: left out of the protection's contexts when it lists it
    transport: object
    git: object
    now: object

    @classmethod
    def from_profile(cls, loaded, transport, git, now):
        """The context of a loaded profile: its repository, its checks and the folder of its attempts."""
        repository, evidence, checks = loaded["repository"], loaded["evidence"], loaded["checks"]
        return cls(repo=repository["slug"], integration_branch=repository["integration_branch"],
                   release_branch=repository["release_branch"], remote=repository["remote"],
                   attempts=os.path.join(evidence["root"], evidence["tree"], evidence["attempts"]),
                   required=tuple(checks["required"]),
                   pr_only=(checks["admission_context"],) if checks["admission_context"] else (),
                   transport=transport, git=git, now=now)

    @property
    def integration_ref(self):
        return "refs/remotes/%s/%s" % (self.remote, self.integration_branch)

    @property
    def release_ref(self):
        return "refs/remotes/%s/%s" % (self.remote, self.release_branch)


@dataclasses.dataclass(frozen=True)
class Prepared:
    """What prepare found: the protection backup (None when the forge cannot protect the release branch, and
    then `unavailable` says why; otherwise whatever it holds, a rule to lift or nothing to lift), the release
    branch's tip before the merge and the required checks."""
    backup: object
    unavailable: str
    old_main: str
    required: list


def failing_checks(required, statuses, check_runs):
    """The required contexts that are not a success; a missing context counts as not success."""
    state = {s.get("context"): s.get("state") for s in statuses or []}
    state.update({c.get("name"): c.get("conclusion") for c in check_runs or []})
    return [name for name in required if state.get(name) != "success"]


def ci_green(required, statuses, check_runs):
    """True iff there is at least one required context and none of them is failing or missing."""
    return bool(required) and not failing_checks(required, statuses, check_runs)


def release_contexts(protection, pr_only):
    """``protection`` minus the exact ``pr_only`` names; a name the protection does not list leaves nothing out."""
    return [name for name in protection if name not in pr_only]


def _releasable(message):
    """True iff a full commit message is a releasable type on its first line, or declares a breaking change."""
    head = message.splitlines()[0] if message else ""
    match = HEADER.match(head)
    typed = bool(match) and (bool(match.group(3)) or match.group(1) in RELEASABLE)
    return typed or bool(BREAKING.search(message))


def has_releasable(messages):
    """True iff any commit message is a releasable conventional type or declares a breaking change."""
    return any(_releasable(message) for message in messages)


def _messages(ctx, old_main, candidate):
    """The full commit messages in ``old_main..candidate``, null-separated so bodies and footers are kept."""
    out = ctx.git(["rev-list", "--format=%B%x00", "--no-commit-header", old_main + ".." + candidate])
    return [message.strip() for message in out.stdout.split("\0") if message.strip()]


def _profile_contexts(ctx, staging, why):
    """The profile's checks.required as the required checks, logged with why the live protection's are not them."""
    required = list(ctx.required)
    rec.log(staging, "required checks are the profile's [%s]: %s" % (", ".join(required) or "none", why), ctx.now())
    return required


def required_contexts(ctx, staging):
    """The contexts the candidate must be green on: the integration branch's live protection minus the admission
    context; the profile's checks.required when the forge cannot protect the branch, or when its protection names
    no required check at all (a rule the forge does not have is the profile's to state; intended, and new: it was
    a refusal, "no required checks configured"). Either way, logged. A protection in a shape the tool cannot read
    is refused, naming the branch."""
    try:
        protection = ctx.transport.get_protection(ctx.repo, ctx.integration_branch)
    except ProtectionUnavailable as error:
        return _profile_contexts(ctx, staging, "protection unavailable (%s)" % error)
    try:
        contexts = prot.required_contexts(protection)
    except prot.ProtectionError as error:
        raise ReleaseError("protection of %s: %s" % (ctx.integration_branch, error)) from None
    if not contexts:
        return _profile_contexts(ctx, staging, "the protection of %s names no required check" % ctx.integration_branch)
    required = release_contexts(contexts, ctx.pr_only)
    rec.log(staging, "required checks from the protection of %s: [%s]"
            % (ctx.integration_branch, ", ".join(required) or "none"), ctx.now())
    return required


def protection(ctx, staging):
    """The release branch's protection (the GET shape) and ''; or None and the reason when the forge cannot
    protect the branch, which the record then says (protection-unavailable.json). A backup that could not be
    safely restored is refused, naming the branch, before anything is lifted; one with nothing to lift is kept
    and named in the log: nothing is put for it, and it is read back after the release."""
    try:
        backup = ctx.transport.get_protection(ctx.repo, ctx.release_branch)
    except ProtectionUnavailable as error:
        rec.write_json(staging, rec.UNAVAILABLE, {"branch": ctx.release_branch, "reason": str(error)})
        rec.log(staging, "protection unavailable (%s): nothing is lifted or restored" % error, ctx.now())
        return None, str(error)
    try:
        prot.require_restorable(backup)
    except prot.ProtectionError as error:
        raise ReleaseError("protection of %s: %s" % (ctx.release_branch, error)) from None
    rec.write_json(staging, rec.BACKUP, backup)
    if prot.nothing_to_lift(backup):
        rec.log(staging, "protection present, nothing to lift (%s: no review rule, admins not enforced): nothing is "
                "put; it is read back after the release" % ctx.release_branch, ctx.now())
    return backup, ""


def _require_no_pending(ctx, staging):
    """Refuse while a pending record of another release is under the attempts folder, before anything is read: a
    release that did not end (a crash after its lift, which no ``finally`` covers) may have left the release branch
    lifted, and the lifted protection is all this release could read as its own backup. That record holds the true
    one: ``--restore`` puts it back, and a restore that reads back equal closes the record (renamed off the pending
    name, ``release_cli``), after which this refusal no longer applies."""
    found = rec.pending(ctx.attempts, exclude=staging)
    if found:
        raise ReleaseError("unfinished release: a release that did not end may have left %s lifted; put its "
                           "protection back first: %s. That command closes the record as restored when the "
                           "read-back equals the backup, and the release goes on; until then it refuses every release"
                           % (ctx.release_branch, "; ".join("make release-restore RECORD=" + path for path in found)))


def _nothing_to_record(staging, error):
    """A release with nothing to release: its staging record is removed (``release_record.discard``: nothing was
    read, lifted or pushed, so there is nothing to record) and ``error``, a ``NOTHING_TO_RELEASE``, is raised. A
    staging directory that cannot be removed is a ReleaseError instead, which the caller's own failure path records
    failed, as any refusal: it then refuses no release."""
    try:
        rec.discard(staging)
    except OSError as failure:
        raise ReleaseError("nothing to release (%s), but the empty record it started could not be removed: %s: %s"
                           % (error, staging, failure)) from None
    raise error


def prepare(ctx, candidate, staging):
    """Refuse while a pending record of a release that did not end is under the attempts folder; validate the
    worktree and the candidate (integration tip, green CI) and read the protection backup; no lift. A candidate
    already on the release branch, or a range with nothing releasable, is ``NOTHING_TO_RELEASE`` and removes the
    staging record (``_nothing_to_record``)."""
    _require_no_pending(ctx, staging)
    rgit.require_worktree(ctx.git, ctx.remote, ctx.integration_branch, ctx.release_branch)
    decision = release_verify.check_candidate(ctx.repo, ctx.integration_branch, candidate, ctx.transport)
    if not decision.allowed:
        raise ReleaseError("candidate is not the integration tip: " + decision.reason)
    try:
        rgit.require_candidate(candidate, ctx.git, ctx.integration_ref, ctx.release_ref)
    except rgit.NothingToMerge as error:
        _nothing_to_record(staging, error)
    required = required_contexts(ctx, staging)
    statuses = ctx.transport.combined_status(ctx.repo, candidate).get("statuses") or []
    checks = ctx.transport.check_runs(ctx.repo, candidate)
    if not ci_green(required, statuses, checks):
        bad = ", ".join(failing_checks(required, statuses, checks)) or "no required checks configured"
        raise ReleaseError("candidate not green on required checks [" + bad + "]: " + candidate)
    old_main = ctx.transport.api(ctx.repo, ctx.release_branch)[1]
    if not has_releasable(_messages(ctx, old_main, candidate)):
        _nothing_to_record(staging, NothingToRelease("nothing releasable in %s..%s" % (ctx.release_branch, candidate)))
    backup, unavailable = protection(ctx, staging)
    rec.log(staging, "prepared candidate " + candidate, ctx.now())
    return Prepared(backup, unavailable, old_main, required)


def lift(ctx, staging, backup, branch=None):
    """Lift the release branch's protection for the release push; nothing when the forge could not protect it, or
    when the protection holds nothing to lift."""
    branch = branch or ctx.release_branch
    if backup is None or prot.nothing_to_lift(backup):
        return
    ctx.transport.put_protection(ctx.repo, branch, prot.lift_payload(backup))
    rec.log(staging, "lifted protection on " + branch, ctx.now())


def restore(ctx, staging, backup, branch=None):
    """Put the backup back (nothing when it held nothing to lift), read the protection back, compare it and raise
    ``RestoreMismatch`` on any difference; for a branch the forge could not protect, log that the check is
    vacuous. Returns the record's word for what became of the protection."""
    branch = branch or ctx.release_branch
    if backup is None:
        rec.log(staging, "nothing restored: protection was unavailable; the read-back equal check is vacuous "
                "(match=True)", ctx.now())
        return "unavailable"
    if prot.nothing_to_lift(backup):
        state, line = "nothing to lift", "nothing to lift; protection read back after the release"
    else:
        ctx.transport.put_protection(ctx.repo, branch, prot.restore_payload(backup))
        rec.write_json(staging, rec.RESTORE, prot.restore_payload(backup))
        state, line = "restored", "restored protection"
    after = ctx.transport.get_protection(ctx.repo, branch)
    rec.write_json(staging, rec.AFTER, after)
    matched, field = prot.restored_matches(backup, after)
    rec.log(staging, "%s; match=%s%s" % (line, matched, "" if matched else " diff=" + field), ctx.now())
    if not matched:
        raise RestoreMismatch("protection not restored; first differing field: " + field)
    return state


def publish(ctx, candidate, staging):
    """Merge the candidate with ``--no-ff``, check the history and push; returns the merge SHA."""
    old_main = ctx.transport.api(ctx.repo, ctx.release_branch)[1]
    merge_sha = rgit.merge(candidate, ctx.git, rgit.merge_message(ctx.integration_branch, ctx.release_branch))
    rgit.require_two_parents(merge_sha, ctx.git)
    rgit.require_originals(old_main, candidate, ctx.git)
    rgit.push(merge_sha, ctx.remote, ctx.release_branch, ctx.git)
    rec.log(staging, "published merge " + merge_sha, ctx.now())
    return merge_sha


def _git_ok(result, what):
    if result.returncode != 0:
        raise ReleaseError(what + " failed: " + (result.stderr or result.stdout))
    return result.stdout


def verify(ctx, expected_assets, staging):
    """Observe the ``chore(release)`` bot commit and tag; run the post checks. Raises on a partial release."""
    _git_ok(ctx.git(["fetch", ctx.remote, ctx.release_branch]), "fetch " + ctx.release_branch)
    match = BOT.match(_git_ok(ctx.git(["log", "-1", "--format=%s", ctx.release_ref]), "log " + ctx.release_ref))
    if not match:
        raise ReleaseError("merge pushed but no chore(release) commit on %s: partial release; "
                           "re-run the Release workflow, then restore, before retrying" % ctx.release_branch)
    version, tag = match.group(1), "v" + match.group(1)
    if ctx.transport.tag_sha(ctx.repo, tag) != _git_ok(ctx.git(["rev-parse", ctx.release_ref]),
                                                       "rev-parse " + ctx.release_ref):
        raise ReleaseError("tag %s does not point at the release commit" % tag)
    decision = release_verify.verify_after(ctx.repo, tag, version, expected_assets, ctx.transport)
    if not decision.allowed:
        raise ReleaseError("post-release verification failed: " + decision.reason)
    rec.log(staging, "verified " + tag, ctx.now())
    return version, tag


def _finish(ctx, staging, prepared, candidate, outcome, version):
    """Always restore (what there is to restore), seal and finalize the record; return (final path, restore error
    or None). The seal's observed facts say what became of the protection."""
    restore_error = None
    state = "not reached"  # prepare refused: nothing was lifted
    if prepared is not None:
        try:
            state = restore(ctx, staging, prepared.backup)
        except RestoreMismatch as error:
            restore_error, state = error, "mismatch"
        except Exception as error:  # noqa: BLE001 - still seal and finalize; surface as a mismatch (exit 6)
            rec.log(staging, "restore FAILED: " + str(error), ctx.now())
            restore_error, state = RestoreMismatch("restore failed: " + str(error)), "mismatch"
    rec.seal(staging, {"candidate": candidate, "outcome": outcome, "protection": state}, outcome)
    final = rec.finalize(staging, "v" + version if version else None, outcome, ctx.now())
    return final, restore_error


def cut(ctx, candidate, expected_assets, wait):
    """Run the full release and always restore, seal and finalize. Raises on refusal or a restore mismatch. A release
    with nothing to release raises ``NOTHING_TO_RELEASE`` with no record left: prepare removed the staging one."""
    staging = rec.start(ctx.attempts, candidate[:12], ctx.now())
    prepared, outcome, version = None, "failed", None
    kept = True  # the staging record is there to seal and rename; a release with nothing to release removes it
    try:
        try:
            prepared = prepare(ctx, candidate, staging)
        except NOTHING_TO_RELEASE:
            kept = False  # prepare removed it (nothing was read, lifted or pushed): nothing is left to seal
            raise
        lift(ctx, staging, prepared.backup)
        merge_sha = publish(ctx, candidate, staging)
        wait(merge_sha)
        version = verify(ctx, expected_assets, staging)[0]
        outcome = "released"
    finally:
        # Runs on success, on any failure and on an interrupt (BaseException), so protection is always
        # restored and the record sealed. Re-raising a restore mismatch here deliberately replaces any
        # in-flight failure, so exit 6 dominates.
        if kept:
            final, restore_error = _finish(ctx, staging, prepared, candidate, outcome, version)
            if restore_error is not None:
                raise restore_error
    return final


class RunFailed(ReleaseError):
    """The Release run ended failed or cancelled (not a timeout or an interrupt): the one wait result a resume reruns."""


def _failed_run(ctx, tip):
    """The id (digits, as a string) of the failed or cancelled Release run on ``tip``; a ReleaseError when there is
    none or the forge's answer cannot be read."""
    try:
        runs = [r for r in ctx.transport.release_runs(ctx.repo, tip) if str(r.get("name")).lower() == "release"]
    except (TransportError, AttributeError, TypeError) as error:
        raise ReleaseError("run state of %s is unreadable: %s" % (tip, error)) from None
    failed = [r for r in runs if r.get("status") == "completed" and r.get("conclusion") in ("failure", "cancelled")]
    if not failed:
        raise ReleaseError("no failed or cancelled Release run on %s: nothing to rerun" % tip)
    run_id = str(failed[0].get("id"))
    if not re.fullmatch(r"[0-9]+", run_id):
        raise ReleaseError("run state of %s is unreadable: run id %r is not digits" % (tip, run_id))
    return run_id


def _stranded(ctx):
    """The tip of the release branch when it holds commits after the last tag and no release commit; else a
    ReleaseError naming why not."""
    rgit.require_worktree(ctx.git, ctx.remote, ctx.integration_branch, ctx.release_branch)
    _git_ok(ctx.git(["fetch", "-q", "--tags", ctx.remote]), "fetch --tags")
    tip = _git_ok(ctx.git(["rev-parse", ctx.release_ref]), "rev-parse " + ctx.release_ref).strip()
    tag = _git_ok(ctx.git(["describe", "--tags", "--abbrev=0", "--match", "v*", ctx.release_ref]), "describe").strip()
    if not TAG.fullmatch(tag):
        raise ReleaseError("the last tag %r is not vN.N.N" % tag)
    after = _git_ok(ctx.git(["log", "--format=%s", "%s..%s" % (tag, ctx.release_ref)]), "log " + tag).splitlines()
    if any(BOT.match(subject) for subject in after):
        raise ReleaseError("%s already holds a release commit after %s: nothing to resume" % (ctx.release_branch, tag))
    if not after:
        raise ReleaseError("no commit after %s on %s: nothing to resume" % (tag, ctx.release_branch))
    return tip


def resume(ctx, expected_assets, wait):
    """Finish a release that stopped after the merge to the release branch: refuse unless the branch holds commits
    after the last tag and no release commit, and its tip has a failed or cancelled Release run; lift protection as
    ``cut`` does, rerun the failed jobs (at most ``RERUNS``, one per failed wait), wait, verify, and always
    restore, seal and finalize. Returns (record path, tag)."""
    if not os.path.isdir(ctx.attempts):
        raise ReleaseError("the attempts folder %s does not exist: nothing to resume" % ctx.attempts)
    _require_no_pending(ctx, None)
    tip = _stranded(ctx)
    run_id = _failed_run(ctx, tip)  # every refusal comes before the record starts
    staging = rec.start(ctx.attempts, tip[:12], ctx.now())
    prepared, outcome, version = None, "failed", None
    try:
        backup, unavailable = protection(ctx, staging)
        prepared = Prepared(backup, unavailable, tip, [])
        lift(ctx, staging, backup)
        for attempt in range(RERUNS):
            ctx.transport.rerun_failed(ctx.repo, run_id)
            rec.log(staging, "reran the failed jobs of run %s (%d)" % (run_id, attempt + 1), ctx.now())
            try:
                wait(tip)
                break
            except RunFailed:
                if attempt == RERUNS - 1:
                    raise
        version = verify(ctx, expected_assets, staging)[0]
        outcome = "released"
    finally:
        final, restore_error = _finish(ctx, staging, prepared, tip, outcome, version)
        if restore_error is not None:
            raise restore_error
    return final, "v" + version
