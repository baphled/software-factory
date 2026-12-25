"""Record a merge: record_merge.py --worktree D --pr N --commit SHA (--job NAME | --slug NAME) [--jobs D] [--date W].

With --slug, a packet record in the attempt folder gets its delivery note first (record_delivery.write). The job is
--job, else the one whose decide.md first line names that packet, else the folder named as the slug; several packets
in that line: no landed file. Two such jobs or a refused note: exit 3. Attempt lock first, then job lock.
--worktree D --job NAME [--jobs D] --check-title TEXT writes nothing: exit 0 when the job's first line names no packet or
TEXT ends with `(<plan id> <packet id>)` of one it names, else 3 with the bracket wanted.
The file is JOBS/NAME/landed.md (lines of workflow/templates/landed.md); JOBS is --jobs, else FACTORY_PLAN_HOME, else
the profile's evidence root, plus /jobs. A new file is linked into place from a temporary one under a lock on the job
folder; one that holds the commit is `unchanged`; another merge adds one `Also merged:` line. Exits: 0 written or
unchanged, 1 write failed or no lock in 30 seconds, 2 bad call or no job folder, 3 a symlink, 4 no profile.
Run as a script, a job written on exit 0 gets the run's line and its finish line in its timing.md (stage_note.py).
"""
import argparse
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import next_packet  # noqa: E402
import profile  # noqa: E402
import record_delivery  # noqa: E402
import stage_note  # noqa: E402

CONTROL = r"[\x00-\x1f\x7f]"
LOCK_WAIT = 30
GIT_WAIT = 10
NOT_RECORDED = "not recorded by the pipeline"
BODY = ("# {name}: landed\n\nPull request: {pr}\n\nMerge commit: {commit}\n\nRelease (if one was cut): %s\n\n"
        "Installer result: %s\n\nDate: {date}\n\nWritten by pipeline/record_merge.py\n" % (NOT_RECORDED, NOT_RECORDED))


class Refused(Exception):
    """A symlink where a folder or the landed file belongs."""


def _bad(args):
    title = args.check_title
    if title is not None and (re.search(CONTROL, title) or title.startswith("-") or args.job is None):
        return "--check-title is not plain text or --job is missing"
    if title is None and (not re.fullmatch(r"[0-9]+", args.pr or "") or not re.fullmatch(r"[0-9a-fA-F]{40}", args.commit or "")):
        return "--pr is not a number or --commit is not a full SHA"
    if re.search(CONTROL, args.date or ""):
        return "--date is not plain text"
    names = [name for name in (args.job, args.slug) if name is not None]
    if not names or any(re.search(CONTROL + r"|/|\.\.|^-", n) or n in ("", ".") for n in names):
        return "--job or --slug is missing or not plain text"
    return None


def _date(worktree, commit):
    try:
        done = subprocess.run(["git", "-C", worktree, "show", "-s", "--format=%cs", commit], capture_output=True,
                              text=True, timeout=GIT_WAIT, check=False)
        return done.stdout.strip() or "not known" if done.returncode == 0 else "not known"
    except (OSError, subprocess.SubprocessError):
        return "not known"


def _lock(fd):
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            return fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB) or True
        except BlockingIOError:
            if time.monotonic() >= end:
                return False
            time.sleep(0.02)


def _temporary(folder, data):
    handle, path = tempfile.mkstemp(prefix=".landed.", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
    except BaseException:
        os.unlink(path)
        raise
    return path


def write(folder, job, pr, commit, date):
    """Write or extend FOLDER/landed.md under the lock; the line to print."""
    path = os.path.join(folder, "landed.md")
    if os.path.islink(folder):
        raise Refused("%s is a symlink" % folder)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = None
    try:
        if not _lock(fd):
            raise TimeoutError("no lock on %s in %s seconds" % (folder, LOCK_WAIT))
        if os.path.islink(path):
            raise Refused("%s is a symlink" % path)
        if not os.path.exists(path):
            name = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", job)
            temporary = _temporary(folder, BODY.format(name=name, pr=pr, commit=commit, date=date).encode("utf-8"))
            os.link(temporary, path)
            return "landed %s pull request %s %s" % (job, pr, commit)
        with open(path, "rb") as handle:
            old = handle.read()
        if commit.encode() in old.lower():
            return "unchanged %s" % path
        line = "Also merged: pull request %s at %s\n" % (pr, commit)
        temporary = _temporary(folder, old + b"\n" * (not old.endswith(b"\n")) + line.encode("utf-8"))
        os.replace(temporary, path)
        return "also merged %s pull request %s %s" % (job, pr, commit)
    finally:
        if temporary and os.path.lexists(temporary):
            os.unlink(temporary)
        os.close(fd)


def _locked(folder):
    """The descriptor of FOLDER, locked; a symlink is refused."""
    if os.path.islink(folder):
        raise Refused("%s is a symlink" % folder)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    if not _lock(fd):
        os.close(fd)
        raise TimeoutError("no lock on %s in %s seconds" % (folder, LOCK_WAIT))
    return fd


def _packet(folder, records):
    """The packet id of the attempt's packet record, or None when it holds none."""
    try:
        with open(os.path.join(folder, records["packet_file"]), encoding="utf-8") as handle:
            ident = json.load(handle)["packet_id"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return ident if isinstance(ident, str) else None


def _note(folder, commit, records):
    """Write the delivery note; the exit. An existing note that is no JSON object is exit 3 and is not touched."""
    path = os.path.join(folder, records["delivery_file"])
    if os.path.lexists(path):
        try:
            if os.path.islink(path):
                raise ValueError("a symlink")
            with open(path, encoding="utf-8") as handle:
                if not isinstance(json.load(handle), dict):
                    raise ValueError("not an object")
        except (OSError, ValueError):
            raise Refused("%s cannot be read as a note and is left as it is" % path) from None
    return record_delivery.write(folder, commit, records)


def _named(jobs, values):
    """{job folder: [PLAN/ID, ...]} for the jobs whose first line names a packet."""
    evidence = values["evidence"]
    plans = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])
    return next_packet.named_by_jobs(jobs, next_packet.load(
        os.path.join(plans, evidence["plan_validator"]), "installed_validate_plan"))


def _title_ok(jobs, job, title, values):
    """None when TITLE may be the title of JOB's pull request, else the bracket that is wanted."""
    wanted = ["(%s %s)" % tuple(ident.split("/", 1)) for ident in _named(jobs, values).get(job, [])]
    if not wanted or any(re.search(re.escape(bracket) + r"\Z", title, re.IGNORECASE | re.ASCII) for bracket in wanted):
        return None  # the reader's form and fold: the bracket closes the title
    return "the title of %s must end with %s" % (job, " or ".join(wanted))


def _packets(jobs, job, values):
    """The packets JOB's first line names; none when the plans cannot be read (the note is still written)."""
    try:
        return _named(jobs, values).get(job, [])
    except next_packet.Unreadable:
        return []


def _job(jobs, slug, ident, values):
    """(the job folder to write or None, the packets its first line names): the one naming IDENT, else the slug's."""
    named = {}
    try:
        named = _named(jobs, values)
    except next_packet.Unreadable:
        if ident:
            raise
    hits = sorted(job for job, ids in named.items() if ident in ids)
    if not hits:  # the folder named as the slug, unless its first line names another packet
        try:
            hits = sorted(job for job in os.listdir(jobs) if job not in named
                          and re.fullmatch(r"(\d{4}-\d{2}-\d{2}-)?%s" % re.escape(slug), job))
        except OSError:
            hits = []
    if len(hits) > 1:
        raise Refused("%d job folders name this packet: %s" % (len(hits), ", ".join(hits)))
    return (hits[0], named.get(hits[0], [])) if hits else (None, [])


def main(argv=None, stage=None):
    start = time.strftime("%H:%M")  # the run's line (stage_note.py) is written under STAGE, the __main__ line's
    parser = argparse.ArgumentParser(prog="record_merge.py", allow_abbrev=False)
    for flag in ("--worktree", "--pr", "--commit", "--job", "--slug", "--jobs", "--date"):
        parser.add_argument(flag, required=flag == "--worktree")
    parser.add_argument("--check-title")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    fault = _bad(args)  # a missing --pr or --commit is a bad call
    if fault:
        return _stop(2, fault)
    try:
        loaded = profile.load(args.worktree)
    except (profile.Refusal, OSError) as error:
        return _stop(profile.REFUSED, error)
    evidence = loaded.values["evidence"]
    home = os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(evidence["root"])
    jobs = args.jobs or os.path.join(home, "jobs")
    if args.jobs and not os.path.isdir(args.jobs) or args.job is not None and not os.path.isdir(
            os.path.join(jobs, args.job)) and not os.path.islink(os.path.join(jobs, args.job)):
        return _stop(2, "no job folder %s" % os.path.join(jobs, args.job or ""))
    if args.check_title is not None:
        try:
            wanted = _title_ok(jobs, args.job, args.check_title, loaded.values)
        except next_packet.Unreadable as error:
            return _stop(2, error)
        return _stop(3, wanted) if wanted else 0
    commit = args.commit.lower()
    try:
        with contextlib.ExitStack() as held:
            ident, attempt = None, args.slug and os.path.join(
                os.path.expanduser(evidence["root"]), evidence["tree"], evidence["attempts"], args.slug)
            if attempt and (os.path.isdir(attempt) or os.path.islink(attempt)):
                held.callback(os.close, _locked(attempt))
                ident = _packet(attempt, loaded["records"])
            job, ids = (args.job, _packets(jobs, args.job, loaded.values)) if args.job is not None else _job(
                jobs, args.slug, ident, loaded.values)
            if ident:
                code = _note(attempt, commit, loaded["records"])
                if code:
                    return code
            if job and len(ids) > 1:
                print("no record: %s names several packets, no landed file written" % job)
            elif job:
                print(write(os.path.join(jobs, job), job, args.pr, commit, args.date or _date(args.worktree, commit)))
                stage_note.note(loaded.values, stage, start, 0, slug=args.slug, pr=args.pr, merge=commit, finish="merged", folder=os.path.join(jobs, job))
            elif not ident:
                print("no record: no packet record and no job for %s" % args.slug)
    except next_packet.Unreadable as error:
        return _stop(2, error)
    except Refused as error:
        return _stop(3, error)
    except (OSError, ValueError) as error:
        return _stop(1, error)
    return 0


def _stop(code, message):
    print("record_merge: %s" % message, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(stage="record-merge"))
