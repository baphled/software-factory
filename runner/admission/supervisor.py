"""The publisher's supervisor: one long-lived worker process per project, kept alive by a heartbeat.

`python -B -m runner.admission.supervisor [--home DIR]` reads `projects.toml` in the service home (`[[project]]`
tables: name, repository, repository_id, branch, mode `off|shadow|live`, poll seconds) and runs
`... supervisor worker --home DIR --project NAME` as a child per project that is not `off`, with the checkout root as its
working directory. A worker touches `state/heartbeat` before every scan and at least every 30 s while it waits, so only a
hung scan goes silent. A worker silent for 300 s gets SIGTERM, then SIGKILL after 10 s, and is started again 5 s after it
exits. The supervisor never blocks on one child, so a hung project delays no other. In a worker SIGTERM becomes
`Terminated`, which `scan.process` answers by revoking its token; a SIGKILLed worker's token expires on its own within
10 minutes. SIGTERM or SIGINT to the supervisor goes to every worker, and the supervisor exits when they have.
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import threading
import time
import tomllib
from typing import NamedTuple

from runner.admission.metadata import AdmissionError
from runner.admission.notify import Notifier
from runner.admission.tip import valid_branch

HEARTBEAT, BEAT, SILENCE, GRACE, RESTART = "heartbeat", 30, 300, 10, 5
DEFAULT_HOME = os.path.expanduser("~/.local/share/software-factory/publisher")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
MODES = ("off", "shadow", "live")


class Entry(NamedTuple):
    """One `[[project]]` of `projects.toml`."""
    name: str
    repository: str
    repository_id: int
    branch: str
    mode: str
    poll: int


class Terminated(BaseException):
    """A worker was told to stop; a BaseException so `scan.process` revokes its token and publishes nothing further."""


def load_projects(home):
    """The `Entry` list of `<home>/projects.toml`; anything malformed, a repeated name included, is an AdmissionError."""
    try:
        with open(os.path.join(home, "projects.toml"), "rb") as handle:
            tables = tomllib.load(handle).get("project", [])
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise AdmissionError("projects.toml unreadable: " + type(error).__name__) from None
    entries = []
    for table in tables if isinstance(tables, list) else []:
        mode = table.get("mode")
        poll = table.get("poll", 60 if mode == "shadow" else 15)
        ints = (table.get("repository_id"), poll)
        if (not isinstance(table.get("name"), str) or not NAME.fullmatch(table["name"]) or mode not in MODES
                or any(type(n) is not int or n <= 0 for n in ints)
                or not isinstance(table.get("repository"), str) or not table["repository"]
                or not valid_branch(table.get("branch"))):
            raise AdmissionError("projects.toml: a [[project]] is malformed")
        entries.append(Entry(table["name"], table["repository"], table["repository_id"], table["branch"], mode, poll))
    if len({entry.name for entry in entries}) != len(entries):
        raise AdmissionError("projects.toml: a project name is repeated")
    return entries


def build_project(home, entry):
    """The scan's `Project` for an entry: its validated private config, which must be for the same repository and id."""
    from runner.admission.config import configuration
    from runner.admission.scan import Project
    folder = os.path.join(home, "projects", entry.name)
    path = os.path.join(folder, "config.json")
    config = configuration(path, entry.repository)
    if config["repository_id"] != entry.repository_id:
        raise AdmissionError("project config holds another repository id than projects.toml")
    return Project(entry.name, config, path, folder, home, entry.branch, entry.mode, entry.poll)


def heartbeat_path(home, name):
    return os.path.join(home, "projects", name, "state", HEARTBEAT)


def touch(path):
    """Create the file 0600 if needed and set its times to now."""
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
    os.utime(path)


def serve(worker, stop, beat=BEAT, monotonic=time.monotonic):
    """Scan, wait and beat until `stop` is set; the beat file is `state/heartbeat` of the worker's project."""
    path = os.path.join(worker.project.state, HEARTBEAT)
    while not stop.is_set():
        touch(path)
        deadline = monotonic() + worker.step()
        while not stop.is_set() and monotonic() < deadline:
            touch(path)
            stop.wait(min(beat, max(0.0, deadline - monotonic())))


def run_worker(worker, stop, beat=BEAT):
    """Serve with SIGTERM and SIGINT turned into `Terminated` (once); return 0 on a stop."""
    def on_signal(number, frame):
        signal.signal(number, signal.SIG_IGN)
        stop.set()
        raise Terminated()
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        serve(worker, stop, beat)
    except Terminated:
        pass
    return 0


def worker_command(home, name):
    return [sys.executable, "-B", "-m", "runner.admission.supervisor", "worker", "--home", home, "--project", name]


class Supervisor:
    """The children, one per entry. `spawn(entry)` returns a `Popen`; `wall` is epoch seconds (the heartbeat file's
    clock), `mono` a monotonic clock. `tick()` never waits on a child."""

    def __init__(self, home, entries, spawn, wall=time.time, mono=time.monotonic, silence=SILENCE, grace=GRACE,
                 restart=RESTART):
        self.home, self.spawn, self.wall, self.mono = home, spawn, wall, mono
        self.silence, self.grace, self.restart = silence, grace, restart
        self.children = {entry.name: {"entry": entry, "proc": None, "started": 0.0, "term": None, "exited": None}
                         for entry in entries if entry.mode != "off"}
        self.stopping = False

    def silent_for(self, name, child):
        try:
            beat = os.stat(heartbeat_path(self.home, name)).st_mtime
        except OSError:
            beat = 0.0
        return self.wall() - max(beat, child["started"])

    def tick(self):
        now = self.mono()
        for name, child in self.children.items():
            proc = child["proc"]
            if proc is not None and proc.poll() is not None:
                child.update(proc=None, term=None, exited=now)
                proc = None
            if proc is None:
                if not self.stopping and (child["exited"] is None or now - child["exited"] >= self.restart):
                    child.update(proc=self.spawn(child["entry"]), started=self.wall(), term=None)
            elif child["term"] is None:
                if self.silent_for(name, child) > self.silence:
                    self.terminate(child, now)
            elif now - child["term"] >= self.grace:
                proc.kill()

    def terminate(self, child, now):
        child["proc"].terminate()
        child["term"] = now

    def stop(self):
        """Forward SIGTERM to every live worker; `tick()` kills the ones that outlast the grace period."""
        self.stopping = True
        now = self.mono()
        for child in self.children.values():
            if child["proc"] is not None and child["term"] is None:
                self.terminate(child, now)

    def running(self):
        return any(child["proc"] is not None for child in self.children.values())


def main(argv=None):
    parser = argparse.ArgumentParser(prog="supervisor")
    parser.add_argument("command", nargs="?", choices=("worker",))
    parser.add_argument("--home", default=os.environ.get("FACTORY_HOME", DEFAULT_HOME))
    parser.add_argument("--project")
    args = parser.parse_args(argv)
    home = os.path.abspath(args.home)
    try:
        entries = load_projects(home)
        if args.command == "worker":
            from runner.admission.worker import Worker
            entry = next(e for e in entries if e.name == args.project)
            return run_worker(Worker(build_project(home, entry)), threading.Event())
    except (AdmissionError, StopIteration) as error:
        print("supervisor: " + (str(error) or "no such project"), file=sys.stderr)
        return 2
    stop = threading.Event()
    boss = Supervisor(home, entries, lambda e: subprocess.Popen(worker_command(home, e.name), cwd=ROOT))
    notifier = Notifier()

    def on_signal(*_):
        stop.set()
        boss.stop()
        notifier.stopping()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, on_signal)
    return supervise(boss, stop, notifier)


def supervise(boss, stop, notifier):
    """Tick until stopped and every worker has exited; READY once all have started, WATCHDOG while not stopping."""
    ready = False
    while not (stop.is_set() and not boss.running()):
        boss.tick()
        if not stop.is_set():
            if not ready and all(child["proc"] is not None for child in boss.children.values()):
                ready = True
                notifier.ready()
            notifier.watchdog()
        stop.wait(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
