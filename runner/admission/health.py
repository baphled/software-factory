"""`python -B -I -m runner.admission.health PROJECT [--home DIR]`: one line about one project's worker, no secret.
PROJECT is the project's name or its repository slug (owner/name).

Reads `projects.toml`, the worker's `state/health.json` and the mtime of its `state/heartbeat`, nothing else (never a
config or a key), and prints only validated fields: the status, the read quota, the skew, 64-hex hashes and a bounded
printable reason. The project's mode is not read: a shadow project that scans is `up`. A worker whose scans fail and
that is not yet down is `up` (exit 0) with ` failing N scans: <reason>` after the line.
Exit 0 up; 3 down (no health file, a silent worker of over 300 s, `down` in the file, mode `off`); 4
`policy_unacknowledged` (`down` wins when both); 2 unknown project or bad usage.
"""
import argparse
import json
import os
import re
import sys
import time

from runner.admission.metadata import AdmissionError
from runner.admission.supervisor import DEFAULT_HOME, HEARTBEAT, SILENCE, load_projects

DIGEST = re.compile(r"[0-9a-f]{64}")


def text(value, limit=200):
    """A bounded line of printable characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(value)).split())[:limit]


def number(value):
    return value if type(value) in (int, float) else "?"


def check(state, now):
    """`(exit code, line)` of the project whose state folder is `state`, judged at epoch seconds `now`."""
    try:
        with open(os.path.join(state, "health.json")) as handle:
            health = json.load(handle)
        beat = os.stat(os.path.join(state, HEARTBEAT)).st_mtime
    except (OSError, ValueError):
        return 3, "down: no readable health from the worker"
    if not isinstance(health, dict):
        return 3, "down: no readable health from the worker"
    if now - beat > SILENCE:
        return 3, "down: worker silent for %d s" % (now - beat)
    if health.get("status") != "up":
        return 3, "down: " + text(health.get("reason", ""))
    pin = health.get("policy_unacknowledged")
    if isinstance(pin, dict) and all(isinstance(pin.get(k), str) and DIGEST.fullmatch(pin[k]) for k in ("pinned", "tip")):
        return 4, "policy_unacknowledged: pinned %s tip %s" % (pin["pinned"], pin["tip"])
    if pin:
        return 4, "policy_unacknowledged"
    line = "up: remaining %s skew %s" % (number(health.get("remaining")), number(health.get("skew")))
    failures = health.get("failures")
    if type(failures) is int and failures > 0:  # not yet down, but no scan is getting through: say so, and why
        line += " failing %d scans: %s" % (failures, text(health.get("reason", "")))
    return 0, line


def main(argv=None, now=time.time):
    parser = argparse.ArgumentParser(prog="health")
    parser.add_argument("project")
    parser.add_argument("--home", default=os.environ.get("FACTORY_HOME", DEFAULT_HOME))
    args = parser.parse_args(argv)
    home = os.path.abspath(args.home)
    try:
        entry = next((e for e in load_projects(home) if args.project in (e.name, e.repository)), None)
    except AdmissionError as error:
        print("health: " + str(error), file=sys.stderr)
        return 2
    if entry is None:
        print("health: unknown project " + text(args.project, 40), file=sys.stderr)
        return 2
    code, line = (3, "down: mode off") if entry.mode == "off" else check(
        os.path.join(home, "projects", entry.name, "state"), now())
    print("%s %s" % (entry.name, line))
    return code


if __name__ == "__main__":
    sys.exit(main())
