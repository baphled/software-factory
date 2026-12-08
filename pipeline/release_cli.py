"""Command-line entry for the release tool.

    python3 -B release_cli.py [--worktree DIR] [--boundary SHA] [--dry-run]
    python3 -B release_cli.py --restore RECORD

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
``--restore`` puts a record's protection backup back and reads it back. The token is gh's own (its login, or
GH_TOKEN in the environment); nothing here reads it.

Exit codes: 0 success, 2 a refused release, 4 no profile, 6 a protection restore mismatch.
"""
import argparse
import json
import os
import shutil
import signal
import sys
import time
from datetime import datetime, timedelta, timezone

import profile
import release_cut as rc
import release_git as rgit
import release_protection as prot
import release_record as rec
from release_transport import ProtectionUnavailable, Transport, TransportError, gh_runner

RELEASE_RUN = "Release"
POLL_INTERVAL, POLL_TIMEOUT = 30, 2700
DRY_PUT = "dry-run-put.json"  # the lift payload a dry run would apply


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
                raise rc.ReleaseError("Release workflow concluded " + str(run.get("conclusion")))
            sleep(interval)
        raise rc.ReleaseError("timed out waiting for the Release workflow on " + merge_sha)
    finally:
        for sig, original in previous:
            signal.signal(sig, original)


def build_context(worktree, home=None, now=None):
    """A release ``Context`` for the release worktree: its profile (the loader's refusal propagates, exit 4),
    the live transport over gh, the git runner bound to the worktree and the UTC clock."""
    loaded = profile.load(worktree, home)
    clock = now or (lambda: datetime.now(timezone.utc))
    return rc.Context.from_profile(loaded, Transport(gh_runner()), rgit.git_runner(worktree), clock)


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
    except Exception:
        _finalize_dry(ctx, staging, candidate, failed=True)
        raise
    return _finalize_dry(ctx, staging, candidate, failed=False)


def restore_from_record(ctx, record_dir):
    """Restore the release branch's protection from a record's backup, read it back and compare; a record whose
    release had no protection to lift has nothing to restore, and says so. Returns the line to print."""
    marker, backup = os.path.join(record_dir, rec.UNAVAILABLE), os.path.join(record_dir, rec.BACKUP)
    if os.path.isfile(marker) and not os.path.isfile(backup):
        note = rec.read_json(record_dir, rec.UNAVAILABLE)
        reason = note.get("reason") if isinstance(note, dict) else None
        return "nothing to restore from %s: protection was unavailable (%s)" % (record_dir, reason or "no reason recorded")
    body = rec.read_json(record_dir, rec.BACKUP)
    try:  # a record's backup that is not a protection body the tool can read is refused, not sent
        prot.require_restorable(body)
    except prot.ProtectionError as error:
        raise prot.ProtectionError("protection of %s: %s" % (ctx.release_branch, error)) from None
    ctx.transport.put_protection(ctx.repo, ctx.release_branch, prot.restore_payload(body))
    try:
        after = ctx.transport.get_protection(ctx.repo, ctx.release_branch)
    except ProtectionUnavailable as error:  # the PUT was taken but the branch does not read back protected
        raise rc.RestoreMismatch("restore did not read back: %s" % error) from None
    matched, field = prot.restored_matches(body, after)
    if not matched:
        raise rc.RestoreMismatch("restore did not match; first differing field: " + field)
    return "protection restored from " + record_dir


def _parser():
    parser = argparse.ArgumentParser(prog="release", description="Cut a release from the integration branch.")
    parser.add_argument("--worktree", default=os.getcwd(), help="the release worktree (default: the directory "
                        "the command runs in)")
    parser.add_argument("--boundary", help="an explicit candidate SHA on the integration tip (default: the tip)")
    parser.add_argument("--dry-run", action="store_true", help="run the prepare checks only; no lift/merge/push")
    parser.add_argument("--restore", metavar="RECORD",
                        help="restore the release branch's protection from a release record dir")
    return parser


def main(argv=None):
    """Resolve the candidate and the assets and run the release; returns the process exit code."""
    args = _parser().parse_args(argv)
    try:
        ctx = build_context(args.worktree)
    except (profile.Refusal, OSError) as error:
        print("release: %s" % error, file=sys.stderr)
        return profile.REFUSED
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
    try:
        assets = expected_assets(args.worktree)
        candidate = args.boundary or ctx.transport.api(ctx.repo, ctx.integration_branch)[1]
        if args.dry_run:
            path = dry_run(ctx, candidate)
        else:
            path = rc.cut(ctx, candidate, assets, lambda sha: wait_for_release(ctx, sha, time.sleep))
    except rc.RestoreMismatch as error:
        print("RESTORE MISMATCH (exit 6):", error, file=sys.stderr)
        return 6
    except (rc.ReleaseError, rgit.ReleaseGitError, prot.ProtectionError, rec.RecordError,
            TransportError) as error:
        print("release refused:", error, file=sys.stderr)
        return 2
    print("release record:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
