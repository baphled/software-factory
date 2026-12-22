"""Write a job's landed file once: record_merge.py --worktree D --pr N --commit SHA --job NAME [--jobs D] [--date W].

The file is JOBS/NAME/landed.md (lines of workflow/templates/landed.md); JOBS is --jobs, else FACTORY_PLAN_HOME, else
the profile's evidence root, plus /jobs. A new file is linked into place from a temporary one under a lock on the job
folder; one that holds the commit is `unchanged`; another merge adds one `Also merged:` line. Exits: 0 written or
unchanged, 1 write failed or no lock in 30 seconds, 2 bad call or no job folder, 3 a symlink, 4 no profile.
"""
import argparse
import fcntl
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

CONTROL = r"[\x00-\x1f\x7f]"
LOCK_WAIT = 30
GIT_WAIT = 10
NOT_RECORDED = "not recorded by the pipeline"
BODY = ("# {name}: landed\n\nPull request: {pr}\n\nMerge commit: {commit}\n\nRelease (if one was cut): %s\n\n"
        "Installer result: %s\n\nDate: {date}\n\nWritten by pipeline/record_merge.py\n" % (NOT_RECORDED, NOT_RECORDED))


class Refused(Exception):
    """A symlink where a folder or the landed file belongs."""


def _bad(args):
    if not re.fullmatch(r"[0-9]+", args.pr) or not re.fullmatch(r"[0-9a-fA-F]{40}", args.commit):
        return "--pr is not a number or --commit is not a full SHA"
    if re.search(CONTROL, args.job + (args.date or "")) or args.job.startswith("-") or re.search(r"/|\.\.", args.job) \
            or args.job in ("", "."):
        return "--job or --date is not plain text"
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


def main(argv=None):
    parser = argparse.ArgumentParser(prog="record_merge.py", allow_abbrev=False)
    for flag in ("--worktree", "--pr", "--commit", "--job", "--jobs", "--date"):
        parser.add_argument(flag, required=flag in ("--worktree", "--pr", "--commit", "--job"))
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    fault = _bad(args)
    if fault:
        return _stop(2, fault)
    try:
        loaded = profile.load(args.worktree)
    except (profile.Refusal, OSError) as error:
        return _stop(profile.REFUSED, error)
    home = os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(loaded.values["evidence"]["root"])
    folder = os.path.join(args.jobs or os.path.join(home, "jobs"), args.job)
    if not os.path.isdir(folder) and not os.path.islink(folder):
        return _stop(2, "no job folder %s" % folder)
    commit = args.commit.lower()
    try:
        print(write(folder, args.job, args.pr, commit, args.date or _date(args.worktree, commit)))
    except Refused as error:
        return _stop(3, error)
    except (OSError, ValueError) as error:
        return _stop(1, error)
    return 0


def _stop(code, message):
    print("record_merge: %s" % message, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
