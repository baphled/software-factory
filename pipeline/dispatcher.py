#!/usr/bin/env python3
"""List the work that has stalled and its next command, or the packets that can start now, from the files of the work,
store and jobs folders alone, restart one stopped turn, and start the first ready item. `list` and `ready` start
nothing.

    python3 -I pipeline/dispatcher.py list [--worktree DIR]
    python3 -I pipeline/dispatcher.py run KEY [--worktree DIR]
    python3 -I pipeline/dispatcher.py watch [--every SECONDS] [--status FILE] [--worktree DIR]
    python3 -I pipeline/dispatcher.py ready [--worktree DIR]
    python3 -I pipeline/dispatcher.py start [--worktree DIR]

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
written, anywhere (`run`, `watch`: lock files; `watch --status` also writes FILE; a restart writes what `run` and its
turn write; `start`: its lock file and what the project's start command writes; `ready`: only the refs the profile's own fetch of a branch
updates; no verb writes a bytecode cache).
`ready` lists the packets the next-packet answer calls ready, as it reads them with the start check
(pipeline/next_packet.py, `answer`): a packet the check refuses, or an attempt has begun, is not listed, nor is one
whose key has a delivery row, shown or hidden, however stale, or that a live process names (as `list` tests it).
One tab-separated line each, in the answer's order, `ready<TAB>packet<TAB>full id<TAB>key<TAB>attempt state<TAB>plan
file`, and `<TAB>live=unknown` after the last cell when /proc cannot be listed. Then, in name order, one line
`ready<TAB>job<TAB>FOLDER<TAB>FOLDER<TAB>0<TAB>-` (the same live cell) for each unfinished job, as `list` reads one,
whose first `Blocked by:` line names a job folder that holds a merged `landed.md`, or, with no such folder, a name B that
a landed job closes (a line `Closes: B` in its `decide.md` and a merged `landed.md`; the earliest landing counts, a link
or a name that is not one plain word closes nothing), which a live process that names the job hides. A job with a
fresh claim, a stage of `waiting for the owner` or a top-level file newer than that landing is not listed; files that cannot be listed give none newer. `ready` reads the jobs folder
`FACTORY_PLAN_HOME` or `evidence.root` names, plus `jobs`, not `evidence.jobs` as `list` does. A job folder that is a
link or not one plain word is skipped with one stderr line, and
with no job reader beside pipeline/ one stderr line says so and no job is listed. It starts nothing and takes no
lock. Exit 0 after the lines (none is fine); 2 for a usage error or a read that
fails, one stderr line `dispatcher: ready: <why>` last and nothing on stdout; 4 for the profile's refusal.
In store mode (`evidence.deliveries = "store"`) a delivery's records
are read from its own store folder
`<tree>/<attempts>/KEY/work` (`<tree>` the real path of `<evidence.root>/<evidence.tree>`, joined as
pipeline/delivery_dir.sh joins it and never made), not from paths.work: a missing folder gives no record, a record
of another key is skipped as unreadable and a folder whose real path is outside the tree with one stderr line,
`dispatcher: <path>: outside the evidence tree: skipped`. Standard library only, beside the pipeline's modules.
`run_bounded` (not called by `list`) runs a command with no shell in a new session under a bound over the turn tool's
tries and waits, and on expiry ends every process of that session; 124 on expiry, else its exit or 128 plus a signal.
`bind_words`, `start_command`, `pick_start` and `begin` are not called by `list`; `bind_words` leaves a `sh -c` script as
written, as pipeline/gates.py does.
`start` runs the profile's `dispatch.start`, bound by `start_command`, no shell, for the first entry `ready` reads
(`readiness`) that is startable (its liveness False, its key one plain word), in a new session and in the real path of
DIR, and waits for nothing:
it prints `start<TAB>KEY<TAB>started` and exits 0. Nothing startable prints `start: nothing ready`, exit 0. Refused
with nothing run and its line `dispatcher: ...` last on stderr: 2 for a usage error, a read that fails (any exception,
`start: <why>`), an unbound word (`dispatch.start: FACTORY_X is not bound`), a command that did not start
(`KEY: the start command did not start: <why>`), the start lock held (`a start is running for this project`) or not
opened or taken (`start: no lock: <why>`); 3 when `dispatch.start` is empty; 4 for the profile's refusal.
`start` holds `<paths.scratch>/dispatcher-start-ID.lock` (ID: a hash of the repository slug) from before the read to its exit.
`run KEY` restarts a stalled turn once: under a lock `<paths.scratch>/dispatch-KEY.lock` it takes KEY's line as `list`
prints it, and when its why is `turn stopped: ...` and its next command is this folder's `pi-review.sh --turn ...` it
runs that command, no shell, adding no argument or variable, through `run_bounded`, then prints `run KEY: exit N` and
exits 0 when N is 0, else 1, or 5 when N is 0, the role is review, rebase or plan-review and the saved reply holds no
verdict line (a line of the turn tool's own verdict pattern in its last 256 KiB) or cannot be read. Any other KEY
runs nothing: exit 2 (usage, bad REVIEW_TIMEOUT or REVIEW_CI_WAIT, no /proc,
no lock, lock held, not stalled, a signing turn, a turn that did not start), 3 (no counting record, next command not a
turn, prompt unreadable) or 4 (the profile), and its line `dispatcher: ...` is the last on stderr.
`watch` reports what stalls, as `list` decides it, and restarts a stalled, stopped turn through `run`: run it once a
project at each session start, its stdout a pipe read by whatever wakes the session on a line. It loads the profile once and prints, each line flushed at
once and each of tab-separated cells: `watch<TAB>started<TAB>every=N stall_minutes=M`; then each round, N seconds
(`--every`, 1 to 3600, default 30) after the last one ended, `stalled<TAB>` and the seven cells `list` prints for each
item new to the stalled list, in its order, and `moving<TAB>key<TAB>kind` for each item that has left it, in sorted
order; and `watch<TAB>stopped`. Before a round's stall lines it prints `step<TAB>job<TAB>line` once for each line the
`timing.md` of a job folder of the profile's `evidence.jobs` gains while it runs, its first file's lines included but
none written before the watch, and `stopped<TAB>job<TAB>line` for a line that records `exit=N` or `failed exit N` with
N not 0; jobs in name order, each line one plain line cut to 120 columns. A file is read only, never through a link,
256 KiB at most a round, and a part line waits for its newline. A `step` line says the step recorded its end, not that
its work was checked. The first round prints every item stalled then. A round starts the `git log` that `list` starts and
at most one `run`. After a round's stall lines it prints `ran<TAB>KEY<TAB>exit N` once its restart has ended (N as
`run_bounded` gives it), then, for the first stalled row in the list's order whose why is `turn stopped: ...` with a
next command that is not `-` and no `live=unknown`, and while no restart of its own runs,
`restart<TAB>KEY<TAB>try N of M` after it starts `run KEY --worktree DIR` in a new session, its input and output at the
null device and the watch's environment, or `ran<TAB>KEY<TAB>did not start: <why>` when it cannot start (the watch goes
on); M is `dispatch.retries`, N the tries of that turn (its key and command) from this watch, a failed start counted and
an exit of 0 forgetting them. A turn with M tries is never started again: `gave-up<TAB>KEY<TAB>M of M tries` names it
once, when its last restart has been reaped. No sign, attest, merge or signer turn is started, no
`dispatch.wait_minutes` is waited between tries and no item is stopped; a round whose read failed starts nothing. A
restart still running when the watch stops runs on, bounded by `run`, with no `ran` line. One watcher runs a project, under a lock `<paths.scratch>/dispatcher-watch.lock`: a second exits 2 with
`dispatcher: a watcher is running for this project`. A round whose read raises prints `failed<TAB><the error>` once for
each new text, and the watch goes on. SIGTERM, SIGINT and SIGHUP end it with its stop line, the lock freed and exit 0,
even when its reader has gone since the last round. After each round it polls stdout: a pipe with no reader, or a print
that fails, ends it with exit 1, `dispatcher: watch: stdout: the reader is gone` last on stderr, and stdout (stderr too,
if it is that pipe) at the null device. Exit 0 after the stop line; 1 after it for a fault outside the read,
`dispatcher: watch: <the fault>` last on stderr; 2 for a usage error or a lock it cannot take; 4 for the profile.
`--status FILE` makes `watch` rewrite FILE whole after each round and at its end, through a temporary `.<name>.tmp`
beside it (a link at either name is replaced, never followed), as JSON `{"beat": <UTC time>, "every": N, "stalled":
[the stalled keys], "watcher": W}`, W `running`, `failing` (the round's read failed) or `stopped` (also after a
signal). A first write that fails is exit 2 with nothing on stdout; a later one prints `failed<TAB>status: <why>` once
while its text lasts, after the round's lines; the last one's is `dispatcher: watch: FILE: cannot write: <why>` on
stderr.
"""
import sys

sys.dont_write_bytecode = True  # a read leaves no bytecode cache: set before every other import

import contextlib  # noqa: E402
import fcntl  # noqa: E402
import hashlib  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import select  # noqa: E402
import shlex  # noqa: E402
import signal  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import delivery_status  # noqa: E402
import gates  # noqa: E402
import next_packet  # noqa: E402
import plan_state  # noqa: E402
import pr_title  # noqa: E402
import profile  # noqa: E402
import stage_note  # noqa: E402

STATUS = os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, "workflow", "tools", "status.py")
PROC = "/proc"  # the process table
TAIL = 256 * 1024  # bytes of a file that are read: the end of a reply, the start of a job's note
WIDTH = 120  # columns of the last line that is shown
KEY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")  # one plain word, as pipeline/pi-review.sh accepts a slug
BLOCKED = re.compile(r"Blocked by:[ \t]+(%s)(?:[ \t]|\Z)" % KEY.pattern)  # a job's blocker: one plain word
CLOSES = re.compile(r"^Closes:[ \t]+(%s)(?:[ \t]|$)" % KEY.pattern, re.M)  # a job a landed job closes: one plain word
EXIT = re.compile(r"[1-9][0-9]{0,2}")  # a stopped turn's exit, as a rerun record's first line holds it: 1 to 255
WHOLE = re.compile(r"[1-9][0-9]*")  # whole seconds from 1
FAILED_STEP = re.compile(r"(?<!\S)(?:failed exit [1-9][0-9]*|exit=[1-9][0-9]*)(?!\S)")  # a line that records an error
VERDICT = re.compile(r"^[ \t\v\f\r*#>]*(?:[Vv][Ee][Rr][Dd][Ii][Cc][Tt]:|(?:APPROVE|REJECT|ACCEPT|REVISE)(?![A-Za-z]))",
                     re.M)  # a verdict line, as pipeline/pi-review.sh's `local verdict=` finds one
JUDGED_ROLES = ("review", "rebase", "plan-review")  # the turns whose reply holds a verdict
TRIES, WAIT, KILL_AFTER = 3, 30, 30  # pi-review.sh's tries, the wait (times the try) between them, the inner kill wait
LOADS, KILL_WAIT = 120, 30  # seconds for the loads and the session check of a try; between SIGTERM and SIGKILL
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)  # what ends a watch, as a stop
USAGE = ("usage: dispatcher.py list [--worktree DIR] | run KEY [--worktree DIR] | "
         "watch [--every SECONDS] [--status FILE] [--worktree DIR] | ready [--worktree DIR] | "
         "start [--worktree DIR]")


def job_steps(folder, name, old, listed):
    """([lines], entry) of the timing.md of job NAME in FOLDER, read from the (inode, offset) OLD holds: a job not held
    starts at its end unless LISTED, a different inode or a shorter file holds it at its new end; the entry keeps OLD
    when the file or folder cannot be read, and its inode is None for a file found gone."""
    home = fd = None
    try:
        home = os.open(os.path.join(folder, name), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        fd = os.open("timing.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=home)
        seen = os.fstat(fd)
        if not stat.S_ISREG(seen.st_mode):
            return [], old
        offset = seen.st_size if old is None and not listed else 0 if old is None else old[1]
        if old and (old[0] != seen.st_ino or seen.st_size < offset):
            offset = seen.st_size
        data = os.pread(fd, TAIL, offset)
    except FileNotFoundError:
        return [], (old and (None, old[1])) if home is not None else old
    except OSError:
        return [], old
    finally:
        for each in (fd, home):
            if each is not None:
                os.close(each)
    whole = data.rfind(b"\n") + 1
    plain = (pr_title.plain(line).strip() for line in data[:whole].decode("utf-8", "replace").split("\n"))
    return ([("stopped" if FAILED_STEP.search(line) else "step") + "\t%s\t%s" % (name, line[:WIDTH])
             for line in plain if line], (seen.st_ino, offset + (whole or len(data) * (len(data) >= TAIL))))


def steps(folder, held, listed):
    """(lines, held, listed): the `step` and `stopped` lines the timing.md files of the job folders of FOLDER (the
    profile's jobs folder, None for none) gained, in name order, the {job: (inode, offset)} map HELD moves on, and
    whether a round listed FOLDER; nothing changes when FOLDER is None or cannot be listed."""
    try:
        names = sorted(os.listdir(folder)) if folder is not None else None
    except OSError:
        names = None
    if names is None:
        return [], held, listed
    lines, found = [], {}
    for name in names:
        more, entry = job_steps(folder, name, held.get(name), listed) if KEY.fullmatch(name) else ([], None)
        lines += more
        if entry:
            found[name] = entry
    return lines, found, True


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


def head(path, size=TAIL):
    """The first SIZE bytes of the regular file PATH as text; an empty string for a link, a pipe or any file that
    cannot be read, and a pipe is never waited on."""
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        return os.read(fd, size).decode("utf-8", "replace") if stat.S_ISREG(os.fstat(fd).st_mode) else ""
    except OSError:
        return ""
    finally:
        if fd is not None:
            os.close(fd)


def blocker(text):
    """The job named by the first line of TEXT that starts `Blocked by:`, or None when that line names no plain word."""
    found = BLOCKED.match(next((line for line in text.split("\n") if line.startswith("Blocked by:")), ""))
    return found and found.group(1)


def landed_at(folder, name):
    """The time (ns) of the `landed.md` of the job folder NAME in FOLDER when it holds a merge commit line near its
    start, else None: also None for a NAME that is not one plain word and for a folder or a file that is a link."""
    if not KEY.fullmatch(name):
        return None
    try:
        if stat.S_ISLNK(os.lstat(os.path.join(folder, name)).st_mode):
            return None
        seen = os.lstat(os.path.join(folder, name, "landed.md"))
    except OSError:
        return None
    return seen.st_mtime_ns if next_packet.MERGED.search(head(os.path.join(folder, name, "landed.md"))) else None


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
    folder, inside = store_folder(loaded, key)
    if not inside:
        print("dispatcher: %s: outside the evidence tree: skipped" % folder, file=sys.stderr)
        return None, {}
    return folder, records(stamps(folder), folder, key)


def store_folder(loaded, key):
    """(`<tree>/<attempts>/KEY/work`, whether its real path is inside the tree), joined as store_records says."""
    tree = os.path.realpath(os.path.join(loaded["evidence"]["root"], loaded["evidence"]["tree"]))
    folder = os.path.join(tree, loaded["evidence"]["attempts"], key, "work")
    return folder, profile.under(os.path.realpath(folder), tree)


def reply_text(loaded, key, slug, role):
    """The last TAIL bytes of the saved reply `SLUG-ROLE.out` of delivery KEY, in the work folder or, in store mode, its
    store folder; None when it cannot be read or that folder's real path is outside the tree. Prints nothing."""
    folder, inside = store_folder(loaded, key) if loaded["evidence"]["deliveries"] == "store" \
        else (loaded["paths"]["work"], True)
    try:
        return tail(os.path.join(folder, "%s-%s.out" % (slug, role)), TAIL) if inside else None
    except OSError:
        return None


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


def reader():
    """The job reader, after one stderr line when it is not beside pipeline/."""
    status = job_reader()
    if status is None:
        print("dispatcher: workflow/tools/status.py is not beside pipeline/: no job is listed", file=sys.stderr)
    return status


def read(loaded, worktree):
    """The stalled items of `items`, after one stderr line when the job reader is not beside pipeline/."""
    return items(loaded, worktree, reader(), PROC)


def changes(seen, rows):
    """(lines, pairs) for ROWS against SEEN, the (key, kind) pairs of the last round: `stalled` and the row's cells for
    each row whose pair SEEN lacks, in the rows' order, then `moving`, the key and the kind for each pair of SEEN no
    row holds, sorted; PAIRS are the rows' own."""
    pairs = {(row[0], row[1]) for row in rows}
    return (["stalled\t" + "\t".join(row) for row in rows if (row[0], row[1]) not in seen]
            + ["moving\t%s\t%s" % pair for pair in sorted(seen - pairs)], pairs)


class Halted(BaseException):
    """A signal that ends the watch; not an `Exception`, so no read's catch can swallow it."""


def halt(number, frame):
    """The handler of SIGNALS: ignore them all, so a second one cannot cut the clean-up short, and end the watch."""
    for each in SIGNALS:
        signal.signal(each, signal.SIG_IGN)
    raise Halted


def plainly(error):
    """ERROR's text as one plain line cut to WIDTH, or its type's name when that is empty."""
    return (pr_title.plain(str(error)).strip() or type(error).__name__)[:WIDTH]


def lost():
    """True when stdout's descriptor polls POLLERR (a pipe with no reader) or POLLHUP (a socket whose peer is gone)."""
    with contextlib.suppress(OSError, ValueError):  # no descriptor: a StringIO, say
        poll = select.poll()
        poll.register(sys.stdout.fileno(), 0)
        return any(event & (select.POLLERR | select.POLLHUP) for _, event in poll.poll(0))
    return False


def vanish(say=True):
    """Say (if SAY) the reader is gone; stdout (stderr if its line fails) to the null device: no exit flush fails."""
    with open(os.devnull, "wb") as null:
        with contextlib.suppress(OSError):  # no descriptor: a StringIO, say
            os.dup2(null.fileno(), sys.stdout.fileno())
        try:
            if say:
                print("dispatcher: watch: stdout: the reader is gone", file=sys.stderr, flush=True)
        except OSError:
            with contextlib.suppress(OSError):
                os.dup2(null.fileno(), sys.stderr.fileno())


def beat(path, state, every, seen):
    """Rewrite the file PATH whole with STATE, EVERY and the keys of SEEN, through `.<name>.tmp` beside it: made new
    (what is at that name is removed, never followed), written in one `os.write`, closed, renamed onto PATH (a link
    there is replaced); OSError, the temporary file removed, when any step fails."""
    folder, name = os.path.split(path)
    temp = os.path.join(folder, ".%s.tmp" % name)
    data = (json.dumps({"beat": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "every": every,
                        "stalled": sorted({key for key, _ in seen}), "watcher": state}, sort_keys=True) + "\n").encode()
    try:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        try:
            if os.write(fd, data) != len(data):
                raise OSError("short write")
        finally:
            os.close(fd)
        os.replace(temp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def watch(loaded, worktree, every, rounds=None, sleep=time.sleep, beat_file=None):
    """Print the start line, each round's changes (EVERY seconds apart, ROUNDS rounds, for ever when None) and the stop
    line, under a lock, and keep BEAT_FILE (when given) with `beat`; 0 (also on a signal), 1 for a fault outside the
    read or a reader gone, 2 for no lock or a file that cannot be written at start."""
    if sys.stdout is None:
        return refuse(1, "watch: stdout: the reader is gone")
    status, seen, text, code, done, armed, wrote = reader(), set(), None, 0, 0, {}, None
    folder, held, listed = stage_note.jobs_folder(loaded.values), {}, False
    turns = {"child": None, "tries": {}, "spent": set()}  # the restart (its turn and process), tries and given up
    try:
        lock = os.open(os.path.join(loaded["paths"]["scratch"], "dispatcher-watch.lock"),
                       os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
    except OSError as error:
        return refuse(2, "watch: no lock: %s" % error)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        os.close(lock)
        if isinstance(error, BlockingIOError):  # held; any other fault of `flock` is none of the watch's
            return refuse(2, "a watcher is running for this project")
        raise
    try:
        if beat_file:
            beat(beat_file, "running", every, seen)
    except OSError as error:
        os.close(lock)
        return refuse(2, "watch: %s: cannot write: %s" % (beat_file, error))
    try:
        for number in SIGNALS:  # whatever they were: a background job comes with SIGINT ignored
            armed[number] = signal.signal(number, halt)
        print("watch\tstarted\tevery=%d stall_minutes=%d" % (every, loaded["dispatch"]["stall_minutes"]), flush=True)
        while rounds is None or done < rounds:
            if done:
                sleep(every)
            done += 1
            news = []
            try:  # the read alone: a fault in it is this round's and the next runs
                news, held, listed = steps(folder, held, listed)  # adopted only when it returns, as its lines print
                rows, fault = items(loaded, worktree, status, PROC), None
            except Exception as error:
                rows, fault = None, plainly(error)
            if fault is None:
                lines, seen = changes(seen, rows)
            else:
                lines = [] if fault == text else ["failed\t" + fault]
            lines = news + lines + ended(turns)
            if fault is None:
                lines += restarts(rows, turns, loaded["dispatch"]["retries"], worktree)
            text = fault
            for line in lines:
                print(line, flush=True)
            if beat_file:
                try:
                    beat(beat_file, "running" if fault is None else "failing", every, seen)
                    why = None
                except OSError as error:
                    why = plainly(error)
                if why not in (None, wrote):
                    print("failed\tstatus: " + why, flush=True)
                wrote = why
            if lost():
                raise BrokenPipeError
    except (Halted, KeyboardInterrupt):
        pass
    except OSError:  # a print, or the poll, found the reader gone
        code = 1
        vanish()
    except Exception as error:
        print("dispatcher: watch: %s" % error, file=sys.stderr)
        code = 1
    finally:
        for number in armed:  # a second signal is dropped from here to the restore
            signal.signal(number, signal.SIG_IGN)
        try:
            print("watch\tstopped", flush=True)
        except OSError:
            vanish(False)  # a reader gone since the last poll: stdout at the null device, or the exit flush fails
        try:
            if beat_file:
                beat(beat_file, "stopped", every, seen)
        except OSError as error:
            with contextlib.suppress(OSError):  # a stderr that is gone must not stop the clean-up
                print("dispatcher: watch: %s: cannot write: %s" % (beat_file, error), file=sys.stderr)
        for number, old in armed.items():
            signal.signal(number, old)
        os.close(lock)
    return code


def launch(argv, cwd=None):
    """Start ARGV, no shell, in a new session with the null device for stdin, stdout and stderr, in the folder CWD
    (the caller's own when None); the process."""
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, **({"cwd": cwd} if cwd else {}))


def bind_words(argv, words):
    """ARGV as a new list with each `$FACTORY_NAME` word replaced in one pass by WORDS[FACTORY_NAME], but the script
    `gates.shell_script` names, which is kept as written; ValueError `FACTORY_X is not bound` for any other word."""
    def value(found):
        if found.group(1) not in words:
            raise ValueError("%s is not bound" % found.group(1))
        return words[found.group(1)]
    script = gates.shell_script(argv)
    return [word if index == script else gates.VARIABLE.sub(value, word) for index, word in enumerate(argv)]


def start_command(loaded, entry, worktree):
    """The profile's `dispatch.start` argv for the ready-list ENTRY, bound; [] when the setting is empty."""
    kind, item, key, state, plan_file, _live = entry
    return bind_words(loaded["dispatch"]["start"], {
        "FACTORY_KIND": kind, "FACTORY_ITEM": item, "FACTORY_SLUG": key, "FACTORY_STATE": str(state),
        "FACTORY_PLAN_FILE": plan_file, "FACTORY_WORKTREE": os.path.realpath(worktree)})


def pick_start(entries):
    """The first of ENTRIES that is not live (False; True is running, None unknown) and whose key is one plain word."""
    return next((entry for entry in entries if entry[5] is False and KEY.fullmatch(entry[2])), None)


def begin(argv, cwd=None):
    """(child, "") for ARGV launched in CWD, or (None, why) on a failed start; it binds, writes, waits for nothing."""
    try:
        return launch(argv, cwd), ""
    except (OSError, ValueError) as error:  # a missing program; a NUL byte in an argument
        return None, plainly(error)


def ended(held):
    """[] unless HELD's restart has ended; else clear it and give its `ran` line, an exit of 0 forgetting its key's
    tries and given-up turns."""
    turn, child = held["child"] or (None, None)
    code = child.poll() if child else None
    if code is None:
        return []
    held["child"] = None
    if code == 0:
        held["tries"] = {each: count for each, count in held["tries"].items() if each[0] != turn[0]}
        held["spent"] = {each for each in held["spent"] if each[0] != turn[0]}
    return ["ran\t%s\texit %d" % (turn[0], code if code >= 0 else 128 - code)]


def restarts(rows, held, retries, worktree):
    """The round's `restart`, `ran` and `gave-up` lines for the stopped turns of ROWS, in order: a turn with RETRIES
    tries is named once, unless it is the restart's; else one `run` is started when none runs and none was tried."""
    lines, tried = [], False
    for key, _, _, _, why, nxt, _ in rows:
        turn = (key, nxt)
        if not why.startswith("turn stopped: ") or why.endswith("; live=unknown") or nxt == "-":
            continue
        if held["tries"].get(turn, 0) >= retries:
            if turn not in held["spent"] and (held["child"] or (None,))[0] != turn:
                held["spent"].add(turn)
                lines.append("gave-up\t%s\t%d of %d tries" % (key, retries, retries))
        elif held["child"] is None and not tried:
            tried = True
            held["tries"][turn] = held["tries"].get(turn, 0) + 1
            try:
                child = launch([sys.executable, "-B", "-I", os.path.realpath(__file__), "run", key, "--worktree",
                                worktree])
            except OSError as error:
                lines.append("ran\t%s\tdid not start: %s" % (key, plainly(error)))
            else:
                held["child"] = (turn, child)
                lines.append("restart\t%s\ttry %d of %d" % (key, held["tries"][turn], retries))
    return lines


def closers(folder):
    """{B: the earliest landing (ns)} over the job folders of FOLDER that hold a merged landing and whose decide.md has
    a line `Closes: B`; empty when FOLDER cannot be listed. A folder that is a link or not one plain word closes
    nothing."""
    found = {}
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        landing = landed_at(folder, name)
        for word in CLOSES.findall(head(os.path.join(folder, name, "decide.md"))) if landing is not None else ():
            found[word] = min(landing, found.get(word, landing))
    return found


def released(loaded, status):
    """The unfinished jobs, as `jobs` reads them, in name order, each (kind, item, key, state, plan file, live), whose
    first `Blocked by:` line names a job folder that holds a merged landing, or a job that a landed job closes (the
    earliest landing of those `closers` counts, read once a call and only when no folder of that name has landed), and
    that is not held: not claimed, not `waiting for the owner` and with no top-level file newer than that landing.
    STATUS is the job reader. A folder that is a link or whose name is not one plain word is skipped with one stderr
    line, and no file is opened through it."""
    folder, found, closing = plan_state.jobs_of(loaded.values), [], None
    for name, stage, _next, files, claimed in jobs(status, folder, time.time()):
        home = os.path.join(folder, name)
        if os.path.islink(home):
            print("dispatcher: %s is a link: skipped" % plainly(name), file=sys.stderr)
        elif not KEY.fullmatch(name):
            print("dispatcher: %s is not a plain word: skipped" % plainly(name), file=sys.stderr)
        else:
            held = blocker(head(os.path.join(home, "decide.md")))
            landing = None if held is None else landed_at(folder, held)
            if held is not None and landing is None:
                closing = closers(folder) if closing is None else closing
                landing = closing.get(held)
            if landing is not None and not claimed and not stage.startswith("waiting for the owner") \
                    and max(files.values(), default=0) <= landing:
                found.append(("job", name, name, 0, "-", live(name, PROC, home)))
    return found


def readiness(loaded, worktree, status=None):
    """The listed items, packets in the answer's order, then the jobs `released` gives, each (kind, item, key, state,
    plan file, live): the packets next_packet.packet_states still calls `ready` with the start check (LOADED, WORKTREE),
    as `answer` reads them, whose key has no delivery row (stale ones included); live is `live` of the key at PROC.
    STATUS is the job reader, or None when it is not beside pipeline/. A slug that is not one plain word is skipped with
    one stderr line."""
    values = loaded.values
    found = []
    started = {slug for slug, _columns, _files in delivery_status.rows(loaded, worktree, show_all=True)[0]}
    for full, word, _why, _title, plan_file, state, slug in next_packet.packet_states(
            values, plan_state.jobs_of(values), None, (loaded, worktree))[0]:
        if word != "ready":
            continue
        if not KEY.fullmatch(slug):
            print("dispatcher: %s is not a plain word: skipped" % plainly(slug), file=sys.stderr)
            continue
        if slug not in started:
            found.append(("packet", full, slug, state, plan_file, live(slug, PROC, loaded["paths"]["work"])))
    return found + (released(loaded, status) if status is not None else [])


def ready(loaded, worktree):
    """Print the lines of `readiness` once all are read; 0, or 2 with nothing printed when the read fails."""
    status = reader()
    try:
        lines = ["ready\t%s\t%s\t%s\t%s\t%s%s" % (kind, item, key, state, plan_file,
                                                     "\tlive=unknown" if running is None else "")
                 for kind, item, key, state, plan_file, running in readiness(loaded, worktree, status) if running is not True]
    except Exception as error:  # the store's validator is loaded code: whatever it raises is a failed read
        return refuse(2, "ready: " + plainly(error))
    for line in lines:
        print(line)
    return 0


def refuse(code, message):
    """CODE, after the line `dispatcher: MESSAGE` on stderr."""
    print("dispatcher: %s" % message, file=sys.stderr)
    return code


def start(loaded, worktree):
    """Start the first ready item with `dispatch.start` (`start_first`), under the project's start lock; 3 and nothing
    run if it is empty, 2 with no lock or with it held."""
    if not loaded["dispatch"]["start"]:
        return refuse(3, "dispatch.start is empty: nothing run")
    try:
        name = "dispatcher-start-%s.lock" % hashlib.sha256(loaded["repository.slug"].encode()).hexdigest()[:12]
        lock = os.open(os.path.join(loaded["paths"]["scratch"], name), os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
    except OSError as error:
        return refuse(2, "start: no lock: %s" % error)
    try:  # flock holds per open file; closing it frees it, and the file stays
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:  # held, or ENOLCK, or a filesystem with no locking
            return refuse(2, "a start is running for this project" if isinstance(error, BlockingIOError)
                          else "start: no lock: %s" % error)
        return start_first(loaded, worktree)
    finally:
        os.close(lock)


def start_first(loaded, worktree):
    """Read the ready list as `ready` does, run the command for its first startable entry, print `start<TAB>KEY<TAB>
    started`; 0, or 2 with nothing run and one stderr line when the read, the binding or the launch fails."""
    try:
        entry = pick_start(readiness(loaded, worktree, reader()))
    except Exception as error:  # the store's validator is loaded code: whatever it raises is a failed read
        return refuse(2, "start: " + plainly(error))
    if entry is None:
        print("start: nothing ready")
        return 0
    try:
        argv = start_command(loaded, entry, worktree)
    except ValueError as error:
        return refuse(2, "dispatch.start: %s" % error)
    child, why = begin(argv, os.path.realpath(worktree))
    if child is None:
        return refuse(2, "%s: the start command did not start: %s" % (entry[2], why))
    print("start\t%s\tstarted" % entry[2])
    return 0


def restart(key, loaded, worktree, timeout, ci_wait):
    """Run KEY's next command, as `list` prints it, when it is a stopped turn's `pi-review.sh --turn`."""
    row = next((row for row in read(loaded, worktree) if row[0] == key), None)  # a delivery's line before a job's
    if row is None:
        return refuse(2, "%s is not stalled" % key)
    if not row[4].startswith("turn stopped: "):
        return refuse(3, "%s has no counting rerun record; see list" % key)
    if row[5] == "-":
        return refuse(2, "%s's turn is a signing turn" % key)
    try:
        argv = shlex.split(row[5])
    except ValueError:
        argv = []
    tool = os.path.join(os.path.dirname(os.path.realpath(__file__)), "pi-review.sh")
    if len(argv) < 3 or argv[:2] != [tool, "--turn"]:
        return refuse(3, "%s's next command is not a turn; see list" % key)
    try:
        with open(argv[-1], encoding="utf-8", errors="replace") as handle:
            prompt = handle.read()
    except OSError:
        return refuse(3, "%s's prompt cannot be read; see list" % key)
    try:
        code = run_bounded(argv, bound(timeout, ci_wait if "@CI_RUN@" in prompt else 0), KILL_WAIT)
    except OSError as error:
        return refuse(2, "%s: pi-review.sh did not start: %s" % (key, error))
    print("run %s: exit %d" % (key, code))
    if code == 0 and len(argv) > 5 and argv[2] == "--slug" and argv[4] == "--role" and argv[5] in JUDGED_ROLES:
        reply = reply_text(loaded, key, argv[3], argv[5])  # read after the turn ends, never before
        if reply is None or not VERDICT.search(reply):
            return refuse(5, "%s: the turn exited 0 but its reply %s" % (
                key, "cannot be read" if reply is None else "holds no verdict line"))
    return 0 if code == 0 else 1


def run(key, loaded, worktree):
    """Restart KEY's stopped turn once, one run a key at a time (a lock held for the call); the checks in the order
    of the header, the first that fails stops it with nothing run."""
    try:
        timeout = seconds("REVIEW_TIMEOUT", loaded["review"]["review_timeout"])
        ci_wait = seconds("REVIEW_CI_WAIT", 1500)
    except ValueError as error:
        return refuse(2, error)
    try:
        os.listdir(PROC)
    except OSError:
        return refuse(2, "no /proc: nothing run")
    try:
        lock = os.open(os.path.join(loaded["paths"]["scratch"], "dispatch-%s.lock" % key),
                       os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
    except OSError as error:
        return refuse(2, "%s: no lock: %s" % (key, error))
    try:  # flock holds per open file; closing it frees it, and the file stays
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return restart(key, loaded, worktree, timeout, ci_wait)
    except BlockingIOError:
        return refuse(2, "%s is being run" % key)
    finally:
        os.close(lock)


def main(argv):
    args = list(argv[1:])
    worktree, every, beat_file = "", 30, None
    if "--worktree" in args:
        at = args.index("--worktree")
        if at + 1 >= len(args):
            print(USAGE, file=sys.stderr)
            return 2
        worktree = args[at + 1]
        del args[at:at + 2]
    if args[:1] == ["watch"] and "--every" in args:
        at = args.index("--every")
        value = args[at + 1] if at + 1 < len(args) else ""
        if not (WHOLE.fullmatch(value) and len(value) < 5 and int(value) <= 3600):
            print(USAGE, file=sys.stderr)
            return 2
        every = int(value)
        del args[at:at + 2]
    if args[:1] == ["watch"] and "--status" in args:
        at = args.index("--status")
        beat_file = args[at + 1] if at + 1 < len(args) and args[at + 1][:2] != "--" else ""
        if not beat_file:
            print(USAGE, file=sys.stderr)
            return 2
        del args[at:at + 2]
    if args not in (["list"], ["watch"], ["ready"], ["start"]) and not (
            len(args) == 2 and args[0] == "run" and KEY.fullmatch(args[1])):
        print(USAGE, file=sys.stderr)
        return 2
    worktree = worktree or "."  # the current folder, as the plan's contract defaults it
    try:
        loaded = profile.load(worktree)
    except (profile.Refusal, OSError) as error:
        print("dispatcher: %s" % error, file=sys.stderr)
        return profile.REFUSED
    if args[0] == "run":
        return run(args[1], loaded, worktree)
    if args[0] == "watch":
        return watch(loaded, worktree, every, beat_file=beat_file)
    if args[0] == "ready":
        return ready(loaded, worktree)
    if args[0] == "start":
        return start(loaded, worktree)
    for line in read(loaded, worktree):
        print("\t".join(line))
    settings = loaded["dispatch"]
    print("settings: stall_minutes=%d retries=%d wait_minutes=%d"
          % (settings["stall_minutes"], settings["retries"], settings["wait_minutes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
