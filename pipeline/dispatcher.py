#!/usr/bin/env python3
"""List the work that has stalled and its next command, from the files of the work, store and jobs folders alone.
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
for none or a file that cannot be read. A stalled delivery whose work folder holds a rerun record that counts lists
instead `turn stopped: exit N: <line>` for its why and the command that runs the turn again for its next command;
the record is pipeline/pi-review.sh's `SLUG-ROLE.rerun` for a stopped turn (the exit, its flags and values, the
agent, the worktree and the prompt, one a line). A record counts when it parses, its name is exactly
`<slug>-<role>.rerun` for the slug and role written inside it (never a split of its name), and its reply
`<slug>-<role>.out` beside it is missing or not newer than it; of a key's records the newest counts. A row's age
counts from the newer of its newest file and that record, and the row is listed only while that age passes the
stall time. `<line>` is the first line of that reply holding `error`, else its last line, `-` for a reply that is
missing, empty or unreadable.
The command names this folder's pi-review.sh and the record's lines after the exit, control characters as spaces,
shown whole and never cut, and is `-` for a role of `sign`, `attest` or `merge` or an agent in `review.signers`.
One that cannot be read, does not parse or is not its name is skipped with one stderr line,
`dispatcher: <path>: rerun record unreadable: skipped`. Without /proc the why ends `live=unknown`. A key that is not
one plain word is skipped with one stderr line. Exit 0; 2 for a usage error; 4 for the profile's refusal. Nothing is
written, anywhere. In store mode (`evidence.deliveries = "store"`) a delivery's records are read from its own store
folder `<tree>/<attempts>/KEY/work` (`<tree>` the real path of `<evidence.root>/<evidence.tree>`, joined as
pipeline/delivery_dir.sh joins it and never made), not from paths.work: a missing folder gives no record, a record
of another key is skipped as unreadable and a folder whose real path is outside the tree with one stderr line,
`dispatcher: <path>: outside the evidence tree: skipped`. Standard library only, beside the pipeline's modules.
`run_bounded` (not called by `list`) runs a command with no shell in a new session under a bound over the turn tool's
tries and waits, and on expiry ends every process of that session; 124 on expiry, else its exit or 128 plus a signal.
"""
import importlib.util
import os
import re
import shlex
import signal
import stat
import subprocess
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
EXIT = re.compile(r"[1-9][0-9]{0,2}")  # a stopped turn's exit, as a rerun record's first line holds it: 1 to 255
WHOLE = re.compile(r"[1-9][0-9]*")  # whole seconds from 1
TRIES, WAIT, KILL_AFTER = 3, 30, 30  # pi-review.sh's tries, the wait (times the try) between them, the inner kill wait
LOADS, KILL_WAIT = 120, 30  # seconds for the loads and the session check of a try; between SIGTERM and SIGKILL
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


def shown(path, word=""):
    """The first line of the last TAIL bytes of PATH holding WORD in any case, else its last non-empty line; each line
    stripped, control characters as spaces and cut to WIDTH; `-` for a file that is empty or cannot be read."""
    try:
        lines = [line.strip() for line in tail(path, TAIL).split("\n")]
    except OSError:
        return "-"
    order = [line for line in lines if word and word in line.lower()] or list(reversed(lines))
    return pr_title.plain(next((line for line in order if line), "-"))[:WIDTH]


def last_line(files, folder):
    """The last non-empty line of the newest `*.out` of FILES ({name: time}) in FOLDER, control characters as
    spaces and cut to WIDTH; `-` for none or a file that cannot be read."""
    replies = sorted((files[name], name) for name in files if name.endswith(".out"))
    return shown(os.path.join(folder, replies[-1][1])) if replies else "-"


def parsed(text):
    """The lines of a rerun record's text, or None when it is not one: the exit, `--slug` and `--role` each with a
    value, `--plan` and `--branch` likewise in that order when given, then exactly three lines; no line stripped."""
    lines = text[:-1].split("\n") if text.endswith("\n") and not text.endswith("\n\n") else []
    names = lines[1:-3:2]
    if (len(lines) < 8 or len(lines) % 2 or not EXIT.fullmatch(lines[0]) or int(lines[0]) > 255
            or names != ["--slug", "--role"] + [flag for flag in ("--plan", "--branch") if flag in names]):
        return None
    return lines


def records(files, folder, key=None):
    """{slug: (time, name, lines)} of the newest record that counts for each key among the `*.rerun` of FILES in FOLDER;
    one that cannot be read, does not parse, is not its name or, given KEY, of another key: one stderr line."""
    found = {}
    for name in sorted(name for name in files if name.endswith(".rerun")):
        path = os.path.join(folder, name)
        try:
            lines = parsed(tail(path, TAIL))
        except OSError:
            lines = None
        if not lines or key not in (None, lines[2]) or name != "%s-%s.rerun" % (lines[2], lines[4]):
            print("dispatcher: %s: rerun record unreadable: skipped" % path, file=sys.stderr)
        elif not files.get(name[:-len(".rerun")] + ".out", 0) > files[name]:
            found.setdefault(lines[2], []).append((files[name], name, lines))
    return {slug: max(held) for slug, held in found.items()}


def stopped(lines, folder, signers):
    """(why, next command) of a counting record's LINES: the first line of its reply holding `error`, else its last
    line; and the command that runs the turn again, `-` for a signing or merging turn."""
    why = "turn stopped: exit %s: %s" % (lines[0], shown(os.path.join(folder, "%s-%s.out" % (lines[2], lines[4])),
                                                                "error"))
    tool = os.path.join(os.path.dirname(os.path.realpath(__file__)), "pi-review.sh")
    signing = lines[4] in ("sign", "attest", "merge") or lines[-3] in signers
    return why, "-" if signing else pr_title.plain(shlex.join([tool, "--turn", *lines[1:]]))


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


def seconds(name, default):
    """The environment variable NAME when set and not empty, else DEFAULT, as an int; ValueError when not whole seconds
    from 1."""
    value = str(os.environ.get(name) or default)
    if not WHOLE.fullmatch(value):
        raise ValueError("%s is not whole seconds from 1" % name)
    return int(value)


def bound(timeout, ci_wait):
    """Seconds that cover the turn tool's TRIES tries, each its TIMEOUT, kill wait, CI_WAIT and loads, and its waits."""
    return TRIES * (timeout + KILL_AFTER + ci_wait + LOADS) + WAIT * TRIES * (TRIES - 1) // 2


def session(sid, proc=PROC):
    """The pids under PROC whose session is SID and that are not zombies; one that cannot be read is skipped."""
    try:
        names = os.listdir(proc)
    except OSError:
        return []
    found = []
    for name in names:
        try:
            with open(os.path.join(proc, name, "stat"), "rb") as handle:
                fields = handle.read().rpartition(b")")[2].split()  # state, ppid, pgrp, session
            if name.isdigit() and fields[0] != b"Z" and int(fields[3]) == sid:
                found.append(int(name))
        except (OSError, ValueError, IndexError):
            continue
    return found


def run_bounded(argv, seconds, kill_wait, proc=PROC):
    """Run ARGV with no shell, in a new session and the caller's environment; its exit (128 plus N when ended by signal
    N). After SECONDS, SIGTERM to its session and it, SIGKILL to what is left after KILL_WAIT; reaped, then 124."""
    child = subprocess.Popen(argv, start_new_session=True)
    try:
        code = child.wait(timeout=seconds)
        return 128 - code if code < 0 else code
    except subprocess.TimeoutExpired:
        pass
    for number, wait in ((signal.SIGTERM, kill_wait), (signal.SIGKILL, 0)):
        for pid in {child.pid, *session(child.pid, proc)}:
            try:
                os.kill(pid, number)
            except (ProcessLookupError, PermissionError):  # it ended in between
                pass
        time.sleep(wait)
    child.wait()
    return 124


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


def store_records(loaded, key):
    """(folder, records()) of a stalled delivery KEY in store mode: its own store folder `<tree>/<attempts>/KEY/work`
    (`<tree>` the real path of `<evidence.root>/<evidence.tree>`, joined as pipeline/delivery_dir.sh joins it and never
    made); (None, {}) when its real path is outside the tree, after one stderr line."""
    tree = os.path.realpath(os.path.join(loaded["evidence"]["root"], loaded["evidence"]["tree"]))
    folder = os.path.join(tree, loaded["evidence"]["attempts"], key, "work")
    if not profile.under(os.path.realpath(folder), tree):
        print("dispatcher: %s: outside the evidence tree: skipped" % folder, file=sys.stderr)
        return None, {}
    return folder, records(stamps(folder), folder, key)


def items(loaded, worktree, status, proc=PROC):
    """The stalled items, in key order, each (key, kind, stage, age, why, next command, last line); a delivery's
    rerun record that counts gives its why and its next command."""
    work, now, found = loaded["paths"]["work"], time.time(), []
    store = loaded["evidence"]["deliveries"] == "store"
    held = {} if store else records(stamps(work), work)  # work mode: read once a run, whatever rows list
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
            at, mine = store_records(loaded, key) if store and kind == "delivery" else (work, held)
            counted = kind == "delivery" and key in mine
            if counted:  # the age counts from the newer of the newest file and the record
                minutes = min(minutes, int((now - mine[key][0] / 1e9) / 60))
            if minutes > loaded["dispatch"]["stall_minutes"]:
                why, nxt = stopped(mine[key][2], at, loaded["review"]["signers"]) if counted else (stage, nxt)
                found.append([key, kind, stage, "%dm" % minutes, why + ("; live=unknown" if running is None else ""),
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
