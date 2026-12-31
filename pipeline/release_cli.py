#!/usr/bin/env python3
"""Command-line entry for the release tool.

    python3 -B release_cli.py [--worktree DIR] [--boundary SHA] [--dry-run]
    python3 -B release_cli.py --restore RECORD
    python3 -B release_cli.py --resume

The project is the worktree's profile (pipeline/profile.py, read from the reviewed commit of the worktree's
repository): its repository (slug, branches, remote), its checks and the evidence folder the record is written
under. ``--worktree`` is the release worktree (the profile's ``repository.release_worktree``), the current
directory by default; it must be on the release branch, clean and at its remote tip. ``main`` resolves the
candidate (the integration tip the forge answers, or an explicit ``--boundary`` on it) and the expected release
assets (from ``.releaserc.json``), then runs ``release_cut.cut`` with a wait for the Release workflow. The wait
polls the workflow runs for the pushed merge and is interrupt-safe: the first SIGINT or SIGTERM is logged and the
wait continues, so restoring protection does not block the bot's release push; a second signal aborts the wait and
the cut's ``finally`` restores. ``--dry-run`` runs every prepare check, prints what would be merged and pushed and
writes the record with the lift payload it would apply, without lifting, merging or pushing (a protection that
holds nothing to lift, no review rule and admins not enforced, is named instead: nothing would be put, and it
would be read back after the release). A pending record of a release that did not end under the attempts folder
refuses a release and a dry run alike (exit 2), naming the record and the command that puts its protection back.
``--resume`` finishes a release whose Release workflow stopped after the merge (``release_cut.resume``): it refuses
unless the release branch holds commits after the last tag and no release commit, and its tip has a failed or
cancelled Release run; it lifts protection as a release does, reruns the failed jobs (twice at most), waits,
restores protection with the read-back on every exit and prints the live checkout command.
``--restore`` puts a record's protection backup back and reads it back, and closes a record still on the pending
name once the read-back equals the backup: what was put and read back is kept in it, it is sealed with the outcome
``restored`` and renamed ``<day>-release-restored-<sha12>``, so it refuses no longer; a read-back that differs
leaves it pending (exit 6). A record that ended is restored and left as it is. The token is gh's own (its login,
or GH_TOKEN in the environment); nothing here reads it.
A candidate already on the release branch, or a range with nothing releasable, is not a refusal: the tool prints
"release: nothing to release: <why>" and exits 0, and keeps no record, in a release as in a dry run (nothing was
read, lifted, merged or pushed, so a record would hold nothing, and one per such run would pile up). The close of
a pending record is all or nothing: what it adds is written into a copy of the record under a temporary name, and
the copy takes the record's place only once it is complete, so an OSError part-way leaves the record pending and
as it was.

A cut that would leave a release set half-merged is refused too, in a release and a dry run, before ``prepare``: exit 2,
one ``release refused:`` line, no record, nothing lifted, merged or pushed, the automatic policy not paused. It reads
the release sets file and the delivery records: a set is half-merged when a packet's delivered commit is at the
candidate and not on the release branch while another packet has none there. A set of one packet is never checked and,
with no such set, no git call is added; what it cannot read, a failed fetch and an ancestry git cannot answer are
refusals. ``--restore`` and ``--resume`` are not checked; no option skips the check.

One run at a time: a release, a dry run and a restore of one project share an exclusive, non-blocking ``flock`` on
``<paths.work>/<slug>-release.lock`` (the slug with ``/`` replaced by ``-``), taken once the profile has loaded and
before anything is read, and given back after the seal (after the restore of protection) on every path. The kernel
drops it when the process ends, so a killed run leaves no stale lock and a live one is never broken; the file is
never deleted and holds the holder's pid and start time for the refusal "release: another release is running (pid
N since T): nothing done" (exit 2, no record).

Exit codes: 0 a release, a dry run or nothing to release, 2 a refused release or a held lock, 4 no profile, 6 a
protection restore mismatch.
"""
import argparse
import contextlib
import dataclasses
import errno
import fcntl
import json
import os
import re
import shutil
import signal
import stat
import sys
import time
from datetime import datetime, timedelta, timezone

import profile
import release_cut as rc
import release_gate
import release_git as rgit
import release_protection as prot
import release_record as rec
from release_transport import ProtectionUnavailable, Transport, TransportError, gh_runner

RELEASE_RUN = "Release"
POLL_INTERVAL, POLL_TIMEOUT = 30, 2700
DRY_PUT = "dry-run-put.json"  # the lift payload a dry run would apply
LOCK_SLUG = re.compile(r"[A-Za-z0-9._-]+")  # what a slug may be once its "/" is a "-": one safe file name part


class LockError(RuntimeError):
    """The run lock cannot be taken: held by another run (``held``) or not takeable at all."""

    def __init__(self, message, held=False):
        super().__init__(message)
        self.held = held


@dataclasses.dataclass(frozen=True)
class LockedContext(rc.Context):
    """The release context with the run lock's folder (``paths.work``), the ``sets`` file and the ``records`` table."""
    work: str = ""
    sets: str = ""
    records: object = None


def with_work(ctx, work, sets="", records=None):
    """``ctx`` as a ``LockedContext`` over the folder ``work``, with the release sets file and records table."""
    return LockedContext(**{field.name: getattr(ctx, field.name) for field in dataclasses.fields(rc.Context)},
                         work=work, sets=sets, records=records)


def _holder(fd):
    """What the holder wrote into the lock file, for the refusal's message: "pid N since T" (unknown when unreadable)."""
    try:
        text = os.pread(fd, 200, 0).decode("utf-8", "replace")
    except OSError:
        text = ""
    found = re.fullmatch(r"pid (\d+) since (\S+)\n?", text)
    return "pid %s since %s" % found.groups() if found else "pid unknown since unknown"


@contextlib.contextmanager
def run_lock(work, slug):
    """Hold the project's run lock for the ``with`` block: ``<work>/<slug>-release.lock`` (``/`` of the slug a ``-``),
    made with its folder when missing, opened without following a symlink, taken exclusively without waiting.
    Raises ``LockError`` (``held`` when another run has it) before anything is read. Dropped on any exit; the file
    stays."""
    name = str(slug).replace("/", "-")
    if not LOCK_SLUG.fullmatch(name):
        raise LockError("cannot take the release lock: %r is not a project slug" % (slug,))
    path = os.path.join(work, name + "-release.lock")
    try:
        os.makedirs(work, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as error:
        raise LockError("cannot take the release lock %s: %s" % (path, error.strerror or error)) from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise LockError("cannot take the release lock %s: not a regular file" % path)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                raise LockError("cannot take the release lock %s: %s" % (path, error.strerror)) from None
            raise LockError("another release is running (%s): nothing done" % _holder(fd), held=True) from None
        try:
            started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            os.ftruncate(fd, 0)
            os.pwrite(fd, ("pid %d since %s\n" % (os.getpid(), started)).encode("ascii"), 0)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def expected_assets(worktree):
    """The basenames of the ``@semantic-release/github`` assets ``<worktree>/.releaserc.json`` declares; a file
    that declares none, or no file, is an empty list. A file that cannot be read is a ReleaseError."""
    path = os.path.join(worktree, ".releaserc.json")
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        for plugin in data.get("plugins") or []:
            if isinstance(plugin, list) and plugin and plugin[0] == "@semantic-release/github":
                options = plugin[1] if len(plugin) > 1 and isinstance(plugin[1], dict) else {}
                return [os.path.basename(asset["path"] if isinstance(asset, dict) else asset)
                        for asset in options.get("assets") or []]
        return []
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise rc.ReleaseError("%s cannot be read as a release configuration: %s" % (path, error)) from None


def wait_for_release(ctx, merge_sha, sleep, interval=POLL_INTERVAL, timeout=POLL_TIMEOUT, logger=None):
    """Poll the Release workflow run for ``merge_sha`` until it is terminal; interrupt-safe (see module docstring)."""
    note = logger or (lambda message: None)
    deadline = ctx.now() + timedelta(seconds=timeout)
    state = {"count": 0}

    def handler(signum, frame):
        state["count"] += 1
        note("interrupt %d; still waiting so the release push is not blocked" % state["count"])
        if state["count"] >= 2:
            raise rc.ReleaseError("second interrupt during the release wait")

    previous = [(sig, signal.getsignal(sig)) for sig in (signal.SIGINT, signal.SIGTERM)]
    for sig, _ in previous:
        signal.signal(sig, handler)
    try:
        while ctx.now() < deadline:
            run = next((r for r in ctx.transport.release_runs(ctx.repo, merge_sha)
                        if str(r.get("name")).lower() == RELEASE_RUN.lower()), None)
            if run and run.get("status") == "completed":
                if run.get("conclusion") == "success":
                    return "success"
                raise rc.RunFailed("Release workflow concluded " + str(run.get("conclusion")))
            sleep(interval)
        raise rc.ReleaseError("timed out waiting for the Release workflow on " + merge_sha)
    finally:
        for sig, original in previous:
            signal.signal(sig, original)


def build_context(worktree, home=None, now=None):
    """A release ``Context`` for the release worktree: its profile (the loader's refusal propagates, exit 4),
    the live transport over gh, the git runner bound to the worktree, the UTC clock, the lock's folder, the sets."""
    loaded = profile.load(worktree, home)
    clock = now or (lambda: datetime.now(timezone.utc))
    ctx = rc.Context.from_profile(loaded, Transport(gh_runner()), rgit.git_runner(worktree), clock)
    evidence = loaded["evidence"]
    sets = os.path.join(evidence["root"], evidence["tree"], evidence["plans"], evidence["release_sets"])
    return with_work(ctx, loaded["paths.work"], sets, loaded["records"])


def require_whole_sets(ctx, candidate):
    """Refuse (``rc.ReleaseError``) a cut of ``candidate`` that would leave a release set half-merged: a packet of a
    set of two or more has its delivered commit at the candidate and not on the release branch while another has none
    at the candidate. No sets file, no such set with a delivered packet, or a candidate that is not a full SHA adds no
    git call; what cannot be read or asked of git is a refusal. Writes nothing."""
    if not rc.COMMIT_SHA.fullmatch(candidate) or not os.path.exists(ctx.sets):  # no file, or a dangling link: no sets
        return
    try:
        with open(ctx.sets, encoding="utf-8") as handle:
            sets = [(entry["id"], entry["packets"]) for entry in json.load(handle)["sets"]]
        if not all(isinstance(names, list) and all(isinstance(name, str) for name in names) for _, names in sets):
            raise ValueError("a set's packets are not a list of names")
        sets = [(name, packets) for name, packets in sets if len(packets) > 1]
        found = release_gate.deliveries(ctx.attempts, ctx.records) if sets else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise rc.ReleaseError("release sets cannot be read: %s" % error) from None
    delivered = {p: c for p, c in found.items() if rc.COMMIT_SHA.fullmatch(str(c))}
    sets = [(name, packets) for name, packets in sets if any(p in delivered for p in packets)]
    if not sets:
        return
    fetched = ctx.git(["fetch", "-q", ctx.remote, ctx.integration_branch, ctx.release_branch])
    if fetched.returncode != 0:
        raise rc.ReleaseError("release sets cannot be checked: fetch failed: %s" % fetched.stderr.strip())

    def at(packet, ref):
        asked = ctx.git(["merge-base", "--is-ancestor", delivered[packet], ref])
        if asked.returncode not in (0, 1):
            raise rc.ReleaseError("release sets cannot be checked: %s %s: %s"
                                  % (packet, delivered[packet][:12], asked.stderr.strip()))
        return asked.returncode == 0

    half = []
    for name, packets in sets:
        reached = [p for p in packets if p in delivered and at(p, candidate)]
        entering = [p for p in reached if not at(p, ctx.release_ref)]
        if entering and len(reached) < len(packets):
            half.append("release set %s would be left half-merged: %s without %s; deliver the rest of the set first"
                        % (name, ", ".join(entering), ", ".join(p for p in packets if p not in reached)))
    if half:
        raise rc.ReleaseError("; ".join(half))


def _finalize_dry(ctx, staging, candidate, failed):
    """Seal the dry-run record and rename it off the pending name, replacing a prior dry-run of the same day."""
    outcome = "dry-run-failed" if failed else "dry-run"
    rec.seal(staging, {"candidate": candidate, "outcome": outcome}, outcome)
    suffix = "dryrun-failed" if failed else "dryrun"
    target = os.path.join(os.path.dirname(staging),
                          "%s-release-%s-%s" % (ctx.now().strftime("%Y-%m-%d"), suffix, candidate[:12]))
    if os.path.isdir(target):
        shutil.rmtree(target)
    os.rename(staging, target)
    return target


def dry_run(ctx, candidate):
    """Run every prepare check, print what would be merged and pushed, and write the record with the lift
    payload that would be applied (none for a protection with nothing to lift); no lift, merge or push."""
    staging = rec.start(ctx.attempts, candidate[:12], ctx.now())
    try:
        plan = rc.prepare(ctx, candidate, staging)
        lifted = plan.backup is not None and not prot.nothing_to_lift(plan.backup)
        if lifted:
            rec.write_json(staging, DRY_PUT, prot.lift_payload(plan.backup))
        print("release: dry run of %s into %s: nothing is lifted, merged or pushed"
              % (ctx.integration_branch, ctx.release_branch))
        print("$ git log --oneline %s..%s" % (ctx.release_ref, candidate))
        log = ctx.git(["log", "--oneline", ctx.release_ref + ".." + candidate])
        if log.returncode != 0:
            raise rc.ReleaseError("log --oneline failed: " + (log.stderr or log.stdout))
        print(log.stdout)
        print("$ git merge --no-ff -m '%s' %s" % (rgit.merge_message(ctx.integration_branch, ctx.release_branch),
                                                 candidate))
        print("$ git push --no-verify %s <merge>:refs/heads/%s" % (ctx.remote, ctx.release_branch))
        if plan.backup is None:
            print("protection on %s is unavailable (%s): nothing would be lifted or restored"
                  % (ctx.release_branch, plan.unavailable))
        elif not lifted:
            print("protection on %s holds nothing to lift (no review rule, admins not enforced): nothing would be "
                  "put; it would be read back after the release" % ctx.release_branch)
        else:
            print("protection on %s would be lifted (%s) and restored with a read-back" % (ctx.release_branch, DRY_PUT))
        rec.log(staging, "dry-run: candidate validated; no lift, merge or push", ctx.now())
    except rc.NOTHING_TO_RELEASE:  # prepare removed the empty record: there is nothing to seal
        raise
    except Exception:
        _finalize_dry(ctx, staging, candidate, failed=True)
        raise
    return _finalize_dry(ctx, staging, candidate, failed=False)


def _unavailable(record_dir):
    """Why a record says the forge could not protect its release branch, as the record notes it."""
    note = rec.read_json(record_dir, rec.UNAVAILABLE)
    reason = note.get("reason") if isinstance(note, dict) else None
    return reason or "no reason recorded"


def _backup_of(ctx, record_dir):
    """The protection body a record holds for the restore, or None when the record says its release had none
    (nothing was lifted, so nothing is put back). A backup that could not be safely put back is refused before
    any PUT, naming the branch."""
    marker, backup = os.path.join(record_dir, rec.UNAVAILABLE), os.path.join(record_dir, rec.BACKUP)
    if os.path.isfile(marker) and not os.path.isfile(backup):
        return None
    body = rec.read_json(record_dir, rec.BACKUP)
    try:  # a record's backup that is not a protection body the tool can read is refused, not sent
        prot.require_restorable(body)
    except prot.ProtectionError as error:
        raise prot.ProtectionError("protection of %s: %s" % (ctx.release_branch, error)) from None
    return body


def restore_from_record(ctx, record_dir):
    """Restore the release branch's protection from a record's backup, read it back and compare; a record whose
    release had no protection to lift has nothing to restore, and says so. A record still on the pending name (a
    release that did not end) is closed when the read-back equals the backup (``_close``); a read-back that
    differs is a RestoreMismatch and leaves it as it was. A record that ended is left as it is. Returns the line
    to print."""
    record_dir = os.path.normpath(record_dir)  # a trailing slash (a shell's completion) still names the record
    body = _backup_of(ctx, record_dir)
    if body is None:
        line = "nothing to restore from %s: protection was unavailable (%s)" % (record_dir, _unavailable(record_dir))
        state, kept = "unavailable", {}
    else:
        payload = prot.restore_payload(body)
        ctx.transport.put_protection(ctx.repo, ctx.release_branch, payload)
        try:
            after = ctx.transport.get_protection(ctx.repo, ctx.release_branch)
        except ProtectionUnavailable as error:  # the PUT was taken but the branch does not read back protected
            raise rc.RestoreMismatch("restore did not read back: %s" % error) from None
        matched, field = prot.restored_matches(body, after)
        if not matched:
            raise rc.RestoreMismatch("restore did not match; first differing field: " + field)
        line = "protection restored from " + record_dir
        state, kept = "restored", {rec.RESTORE: payload, rec.AFTER: after}
    if rec.is_pending(record_dir):
        line += "; record closed as " + _close(ctx, record_dir, state, kept)
    return line


# What the log of a closed record says of its restore: the words a release's own restore logs (release_cut.restore).
CLOSED_LOG = {"restored": "restored protection; match=True",
              "unavailable": "nothing restored: protection was unavailable; the read-back equal check is vacuous "
                             "(match=True)"}


PREPARED = re.compile(r" prepared candidate ([0-9a-f]{40})\s*$")


def _prepared_candidate(record_dir):
    """The candidate a pending record's log says was prepared, or None (a record that crashed before prepare)."""
    try:
        with open(os.path.join(record_dir, rec.LOG), encoding="utf-8", errors="replace") as handle:
            found = [m.group(1) for m in map(PREPARED.search, handle.read().splitlines()) if m]
    except FileNotFoundError:
        return None
    return found[-1] if found else None


def _close(ctx, record_dir, state, kept):
    """Close a pending record whose protection was just put back and read back equal, all or nothing: what was put
    and what was read back (``kept``: nothing, when there was no protection to restore), the restore's log line and
    the seal (outcome ``restored``: the seal of any record; its observed facts name the pending record and the state
    of the protection) are written into a copy of the record under a temporary name beside it
    (``release_record.copy``), and only once all of that is written does the copy take the record's place
    (``release_record.close``). An OSError part-way leaves the record pending and as the crash left it, and removes
    the copy; the protection is back either way. Returns the final path."""
    working = rec.copy(record_dir)
    try:
        for name, body in kept.items():
            rec.write_json(working, name, body)
        rec.log(working, CLOSED_LOG[state], ctx.now())
        observed = {"outcome": rec.RESTORED, "protection": state, "record": os.path.basename(record_dir)}
        candidate = _prepared_candidate(working)
        if candidate:
            observed["candidate"] = candidate
        rec.seal(working, observed, rec.RESTORED)
    except BaseException:  # nothing is closed, and no copy is left behind
        shutil.rmtree(working, ignore_errors=True)
        raise
    return rec.close(record_dir, working, ctx.now())


def _parser():
    parser = argparse.ArgumentParser(prog="release", description="Cut a release from the integration branch.")
    parser.add_argument("--worktree", default=os.getcwd(), help="the release worktree (default: the directory "
                        "the command runs in)")
    parser.add_argument("--boundary", help="an explicit candidate SHA on the integration tip (default: the tip)")
    parser.add_argument("--dry-run", action="store_true", help="run the prepare checks only; no lift/merge/push")
    parser.add_argument("--resume", action="store_true",
                        help="finish a release that stopped after the merge to the release branch: rerun its failed "
                             "Release workflow jobs and restore protection")
    parser.add_argument("--restore", metavar="RECORD",
                        help="restore the release branch's protection from a release record dir; a pending record "
                             "so restored is closed")
    return parser


def main(argv=None):
    """Resolve the candidate and the assets and run the release; returns the process exit code."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.resume and (args.dry_run or args.boundary is not None or args.restore):
        parser.error("--resume cannot be combined with --dry-run, --boundary or --restore")
    try:
        ctx = build_context(args.worktree)
    except (profile.Refusal, OSError) as error:
        print("release: %s" % error, file=sys.stderr)
        return profile.REFUSED
    try:
        with run_lock(getattr(ctx, "work", None) or "", ctx.repo):
            return _run(args, ctx)
    except LockError as error:
        print("release: %s" % error, file=sys.stderr)
        return 2


# A release or dry-run record is named <day>-release-<...>; the gate's own log folder <day>-release-gate and a
# delivery's folder are not records.
RELEASE_RECORD = re.compile(r"\d{4}-\d\d-\d\d-release-(?!gate$).+")


def _records(ctx):
    """The release records in the attempts folder with their modification times (empty when it cannot be listed)."""
    try:
        names = [name for name in os.listdir(ctx.attempts) if RELEASE_RECORD.fullmatch(name)]
        return {name: os.stat(os.path.join(ctx.attempts, name)).st_mtime_ns for name in names}
    except (OSError, TypeError):
        return {}


def _say_record(ctx, before):
    """A failed run's record is the release folder it made or replaced, however it ended up named: print it on stderr
    as the success path does on stdout, so the release gate's notice can name it. A delivery's folder, made beside
    the records by another run, is never named."""
    after = _records(ctx)
    made = sorted(name for name in after if before.get(name) != after[name])
    if made:
        print("release record:", os.path.join(ctx.attempts, made[-1]), file=sys.stderr)


def _run(args, ctx):
    """The restore, the dry run or the release, with the run lock held; returns the process exit code."""
    if args.restore is not None:
        if not args.restore:
            print("release-restore needs RECORD=<dir>", file=sys.stderr)
            return 2
        try:
            print(restore_from_record(ctx, args.restore))
        except rc.RestoreMismatch as error:
            print("RESTORE MISMATCH (exit 6):", error, file=sys.stderr)
            return 6
        except (OSError, ValueError, TransportError, rec.RecordError, rgit.ReleaseGitError) as error:
            print("release-restore failed:", error, file=sys.stderr)
            return 2
        return 0
    before = _records(ctx)
    try:
        assets = expected_assets(args.worktree)
        if args.resume:
            path, tag = rc.resume(ctx, assets, lambda sha: wait_for_release(ctx, sha, time.sleep))
            print("release record:", path)
            print("live checkout: python3 -B pipeline/live_sync.py --tag " + tag)
            return 0
        candidate = args.boundary or ctx.transport.api(ctx.repo, ctx.integration_branch)[1]
        require_whole_sets(ctx, candidate)
        if args.dry_run:
            path = dry_run(ctx, candidate)
        else:
            path = rc.cut(ctx, candidate, assets, lambda sha: wait_for_release(ctx, sha, time.sleep))
    except rc.NOTHING_TO_RELEASE as error:  # nothing was lifted, merged or pushed, and no record was kept
        print("release: nothing to release: %s" % error)
        return 0
    except rc.RestoreMismatch as error:
        print("RESTORE MISMATCH (exit 6):", error, file=sys.stderr)
        _say_record(ctx, before)
        return 6
    except (rc.ReleaseError, rgit.ReleaseGitError, prot.ProtectionError, rec.RecordError,
            TransportError) as error:
        print("release refused:", error, file=sys.stderr)
        _say_record(ctx, before)
        return 2
    print("release record:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
