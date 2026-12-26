#!/usr/bin/env python3
"""List the work that has stalled and its next command, from the files of the work and jobs folders alone.
Starts nothing.

    python3 -I pipeline/dispatcher.py list [--worktree DIR]

DIR is the worktree whose profile is read, the current folder by default. An item is a delivery the status tool
lists (pipeline/delivery_status.py: not finished, stale or of another project) or a job folder of the profile's
`evidence.jobs` whose state does not start with a finished one, read as workflow/tools/status.py reads it. It is
stalled when its newest file is older than `dispatch.stall_minutes` (default 30) and no live process names its
key: a process other than this one and its ancestors has an argument equal to the key, ending `-KEY` or `/KEY`, or
equal to `<the item's folder>/KEY-review.txt`; a job is live also while its claim is fresh. The list is one
tab-separated line per item in key order,
`key<TAB>kind<TAB>stage<TAB>age<TAB>why<TAB>next command<TAB>last line`, then the settings line. The age is whole
minutes since the newest file; the last line is the last non-empty line of the newest `*.out` of the item (the
later name breaks a tie), read from its last 256 KiB with control characters as spaces and cut to 120 columns, `-`
for none or a file that cannot be read. Without /proc the why ends `live=unknown`. A key that is not one plain
word is skipped with one stderr line. Exit 0; 2 for a usage error; 4 for the profile's refusal. Nothing is
written, anywhere. Standard library only, beside the pipeline's modules.
"""
import importlib.util
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import delivery_status  # noqa: E402
import pr_title  # noqa: E402
import profile  # noqa: E402
import stage_note  # noqa: E402

STATUS = os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, "workflow", "tools", "status.py")
PROC = "/proc"  # the process table
TAIL = 256 * 1024  # bytes at the end of a reply that are read
WIDTH = 120  # columns of the last line that is shown
KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")  # one plain word, as pipeline/pi-review.sh accepts a slug
USAGE = "usage: dispatcher.py list [--worktree DIR]"


def job_reader():
    """The repository's job reader, `workflow/tools/status.py` beside this folder, or None when it is not there."""
    if not os.path.isfile(STATUS):
        return None
    spec = importlib.util.spec_from_file_location("job_status", STATUS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tail(path, size):
    """The last SIZE bytes of a file as text."""
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(-min(size, handle.tell()), os.SEEK_END)
        return handle.read(size).decode("utf-8", "replace")


def last_line(files, folder):
    """The last non-empty line of the newest `*.out` of FILES ({name: time}) in FOLDER, control characters as
    spaces and cut to WIDTH; `-` for none or a file that cannot be read."""
    replies = sorted((files[name], name) for name in files if name.endswith(".out"))
    if not replies:
        return "-"
    try:
        text = tail(os.path.join(folder, replies[-1][1]), TAIL)
    except OSError:
        return "-"
    lines = [line.strip() for line in text.split("\n")]
    return pr_title.plain(next((line for line in reversed(lines) if line), "-"))[:WIDTH]


def ancestors(proc):
    """This process's pid and those of its ancestors: the parent pid in `<proc>/PID/stat`, after the command name."""
    found, pid = set(), os.getpid()
    while pid and pid not in found:
        found.add(pid)
        try:
            with open(os.path.join(proc, str(pid), "stat"), "rb") as handle:
                pid = int(handle.read().rpartition(b")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            return found
    return found


def live(key, proc, folder):
    """True when a process other than this one and its ancestors has an argument equal to KEY, ending `-KEY` or
    `/KEY`, or equal to `<FOLDER>/KEY-review.txt`; False when none does; None when PROC cannot be listed."""
    try:
        names = os.listdir(proc)
    except OSError:
        return None
    key, prompt, mine = key.encode(), os.path.join(folder, key + "-review.txt").encode(), ancestors(proc)
    for name in names:
        if not name.isdigit() or int(name) in mine:
            continue
        try:
            with open(os.path.join(proc, name, "cmdline"), "rb") as handle:
                arguments = handle.read().split(b"\0")
        except OSError:  # it ended between the listing and the read, or the entry is not a process
            continue
        if any(argument in (key, prompt) or argument.endswith((b"-" + key, b"/" + key)) for argument in arguments):
            return True
    return False


def stamps(folder):
    """{name: modification time} of the regular files directly in FOLDER; one that vanishes is skipped."""
    found = {}
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        try:
            seen = os.stat(os.path.join(folder, name))
        except OSError:
            continue
        if stat.S_ISREG(seen.st_mode):
            found[name] = seen.st_mtime_ns
    return found


def jobs(status, folder, now):
    """[(key, stage, next step, files, claimed)] of the job folders of FOLDER that are not finished, as the status
    tool reads them; one whose files vanish under it is skipped."""
    found = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:  # it cannot be read
        return found
    for name in names:
        job = Path(folder, name)
        if not job.is_dir():
            continue
        try:
            state, nxt = status.stage(job)
            claimed = status.claim(job, now).startswith("CLAIMED")
        except OSError:
            continue
        if not state.startswith(status.FINISHED):
            found.append((name, state, nxt, stamps(job), claimed))
    return found


def items(loaded, worktree, status, proc=PROC):
    """The stalled items, in key order, each (key, kind, stage, age, why, next command, last line)."""
    work, now, found = loaded["paths"]["work"], time.time(), []
    candidates = [(slug, "delivery", columns[1], columns[2], files, work, False)
                  for slug, columns, files in delivery_status.rows(loaded, worktree)[0]]
    folder = stage_note.jobs_folder(loaded.values)
    if status and folder:
        candidates += [(key, "job", state, nxt, files, os.path.join(folder, key), claimed)
                       for key, state, nxt, files, claimed in jobs(status, folder, now)]
    for key, kind, stage, nxt, files, home, claimed in sorted(candidates):
        if not KEY.fullmatch(key):
            print("dispatcher: %s is not a plain word: skipped" % key, file=sys.stderr)
            continue
        minutes = int((now - max(files.values()) / 1e9) / 60) if files else 0
        running = claimed or live(key, proc, home)
        if minutes > loaded["dispatch"]["stall_minutes"] and running is not True:
            found.append([key, kind, stage, "%dm" % minutes, stage + ("; live=unknown" if running is None else ""),
                          nxt, last_line(files, home)])
    return found


def main(argv):
    args = list(argv[1:])
    worktree = ""
    if "--worktree" in args:
        at = args.index("--worktree")
        if at + 1 >= len(args):
            print(USAGE, file=sys.stderr)
            return 2
        worktree = args[at + 1]
        del args[at:at + 2]
    if args != ["list"]:
        print(USAGE, file=sys.stderr)
        return 2
    worktree = worktree or "."  # the current folder, as the plan's contract defaults it
    try:
        loaded = profile.load(worktree)
    except (profile.Refusal, OSError) as error:
        print("dispatcher: %s" % error, file=sys.stderr)
        return profile.REFUSED
    status = job_reader()
    if status is None:
        print("dispatcher: workflow/tools/status.py is not beside pipeline/: no job is listed", file=sys.stderr)
    for line in items(loaded, worktree, status, PROC):
        print("\t".join(line))
    settings = loaded["dispatch"]
    print("settings: stall_minutes=%d retries=%d wait_minutes=%d"
          % (settings["stall_minutes"], settings["retries"], settings["wait_minutes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
