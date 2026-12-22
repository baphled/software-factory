#!/usr/bin/env python3
"""Print where each job in jobs/ stands, who has it, and the next step, from the files alone. Changes nothing.

    python3 -I workflow/tools/status.py [--all] [ROOT]

ROOT is the workspace (default: $FACTORY_PLAN_HOME, else the folder above this if it has jobs/). Default output is the
short catalog: the jobs that are not finished, then one line counting the finished ones. `--all` lists every job.

A job is a folder under jobs/. A job with landed.md is landed whatever else it lacks, unless a Release or Installer line says `not recorded by the pipeline`:
then it shows `merged, landing not finished` and stays listed until the land stage completes the line. Its stage is read from its
files, in order: decide.md, change.md, check.md (first body line `pass` or `fail: <why>`), landed.md. A decide.md
that names an owner decision with no `Owner's answer` line after it
shows `waiting for the owner`. A job with a stopped.md (first body line `stopped: <what carries it>`) is finished. A job with per-packet files
change-<id>.md and landed-<id>.md is landed when every packet has its landed-<id>.md, else `N of M packets landed`.
A job whose work was delivered inside another job holds a superseded.md whose first line
says which; it shows that line.

A document may start with a front-matter block (`---` line, lines, `---` line). The four reads of a first line (the
title of decide.md, the pass word of check.md, superseded.md and stopped.md) read the first line of the body after
it, as a document with no block is read; a block's own lines never reach the board. The scans that read every line
of a note are not changed.

A job may hold claim.md (written by workflow/tools/claim.sh): `claimed-by:`, `since:` and a heartbeat (the file's own
modification time). An active claim shows `CLAIMED by X (N min ago)`; a claim not refreshed for STALE_MINUTES shows
`claim stale`. Another agent does not start a job someone else holds.

If _meta/live-checkout.txt names a folder, a warning line is printed when that checkout has uncommitted changes: the
live checkout is never edited in place, so a dirty one means someone is breaking that rule. Standard library only.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent
PAGES = [str(WORKFLOW / "stages" / n) for n in ("01-decide.md", "02-change.md", "03-check.md", "04-land.md")]
FILES = ["decide.md", "change.md", "check.md", "landed.md"]
DONE = ["decided", "changed", "checked", "landed"]
FINISHED = ("4 of 4 landed", "delivered inside", "stopped")
UNFINISHED = "merged, landing not finished"
NOT_RECORDED = "not recorded by the pipeline"
STALE_MINUTES = 120


def lines_of(path):
    """The lines of a text file, or an empty list when it cannot be read."""
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []


def body_of(text):
    """The body of a document: the text after a leading block, else all of it. A block is a first line `---` and the
    next line `---`, broken on newlines only (a carriage return before a newline is ignored on those two lines).
    This is the rule of `split` in pipeline/front_matter.py, held here because this tool runs with -I and imports
    nothing from the pipeline; the spec proves the two equal. It reads no key of the block."""
    lines = text.split("\n")
    if lines[0].rstrip("\r") != "---":
        return text
    for end in range(1, len(lines)):
        if lines[end].rstrip("\r") == "---":
            return "\n".join(lines[end + 1:])
    return text


def body_lines(path):
    """The lines of a document's body, or an empty list when it cannot be read. The four first-line reads use this."""
    try:
        return body_of(path.read_text(encoding="utf-8")).splitlines()
    except (OSError, UnicodeError):
        return []


def open_decision(decide):
    """None when no decision is open; else the default the agent proceeds on, or "" when the owner must answer.

    One `Owner's answer...:` line with text after the colon answers every decision above it; the last decision decides.
    A decision holding exactly one non-empty `Default:` line proceeds on it; `Owner-only: <kind>`, both lines or
    neither (old jobs) wait for the owner. The line format is AS2's, in pipeline/checks/owner_decision.py (not
    installed in the live checkout yet, and this tool runs with -I, so it is read here, not imported).
    """
    last, body = None, []
    for line in lines_of(decide):
        if line.startswith("Owner decision:"):
            words = line.split(":", 1)[1].strip().lower().split()
            none = not words or words[0].rstrip(".;,") == "none"  # "none", "none.", "none outstanding"
            last, body = (None, []) if none else (line, [])
        elif last is not None:
            body.append(line)
    if last is None or any(t.startswith("Owner's answer") and t.partition(":")[2].strip() for t in body):
        return None
    defaults = [t.split(":", 1)[1].strip() for t in body if t.startswith("Default:")]
    only = [t.split(":", 1)[1].strip() for t in body if t.startswith("Owner-only:")]
    if len(defaults) == 1 and defaults[0] and not only:
        return defaults[0]
    return ""


def waiting_for_owner(decide):
    """True when the open decision needs the owner (see open_decision)."""
    return open_decision(decide) == ""


def packets_landed(job):
    """(landed, total) per-packet files: a packet is an id in change-<id>.md or landed-<id>.md."""
    ids = {p.stem.split("-", 1)[1] for kind in ("change", "landed") for p in job.glob(f"{kind}-*.md")} - {""}
    return len([i for i in ids if (job / f"landed-{i}.md").is_file()]), len(ids)


def landing_unfinished(landed):
    """True when a Release or Installer line of landed.md still says the pipeline did not record it."""
    return any(line.lower().startswith(("release", "installer")) and NOT_RECORDED in line.lower()
               for line in lines_of(landed))


def stage(job):
    """(stage, next step) for one job folder, from its files alone."""
    note = job / "superseded.md"
    if note.is_file():
        first = next((line.strip() for line in body_lines(note) if line.strip()), "")  # first line of the body
        return "delivered inside another job" + (": " + first if first else ""), "nothing"  # always counts as finished
    if (job / "landed.md").is_file():
        if landing_unfinished(job / "landed.md"):  # decided before the finished state, so it is never hidden
            return UNFINISHED, PAGES[3]
        return "4 of 4 landed", "nothing"
    stopped = job / "stopped.md"
    if stopped.is_file():
        first = next((line.strip() for line in body_lines(stopped) if line.strip()), "")  # first line of the body
        return first if first.startswith("stopped") else "stopped: " + first, "nothing"
    done, total = packets_landed(job)
    if total and done == total:
        return "4 of 4 landed", "nothing"
    if not (job / "decide.md").is_file():
        return "not started", PAGES[0]
    if waiting_for_owner(job / "decide.md"):
        return "waiting for the owner", "the owner's answer in decide.md"
    if total:
        return f"{done} of {total} packets landed", PAGES[1]
    default = open_decision(job / "decide.md")
    note = f", on default: {default}" if default else ""
    for i, name in enumerate(FILES):
        if not (job / name).is_file():
            return f"{i} of 4 {DONE[i - 1]}{note}", PAGES[i]
        if name == "check.md":
            first = next((line.strip() for line in body_lines(job / name) if line.strip()), "")  # body, not block
            if not first.startswith("pass"):
                return f"2 of 4 check failed: {first}", PAGES[1]
    return "4 of 4 landed", "nothing"


def title_of(job):
    """The plain title: the text after `: ` on the first line of decide.md's body (after any front matter), tabs and
    control characters turned to spaces and cut to 80 columns. Empty when there is no such line."""
    first = next(iter(body_lines(job / "decide.md")), "")
    if not first.startswith("#") or ": " not in first:
        return ""
    text = "".join(c if c.isprintable() else " " for c in first.split(": ", 1)[1]).strip()
    return text if len(text) <= 80 else text[:79].rstrip() + "…"


def claim(job, now):
    """A short phrase about the job's claim, or an empty string when nobody holds it."""
    path = job / "claim.md"
    if not path.is_file():
        return ""
    holder = next((line.split(":", 1)[1].strip() for line in lines_of(path) if line.startswith("claimed-by:")), "?")
    minutes = int((now - path.stat().st_mtime) / 60)
    if minutes >= STALE_MINUTES:
        return f"claim stale ({holder}, {minutes} min)"
    return f"CLAIMED by {holder} ({minutes} min ago)"


def live_warning(root):
    """A warning line when the live checkout named in _meta/live-checkout.txt has uncommitted changes."""
    names = lines_of(root / "_meta" / "live-checkout.txt")
    if not names:
        return ""
    folder = Path(names[0].strip()).expanduser()
    try:
        out = subprocess.run(["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True,
                             timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    changed = len([line for line in out.splitlines() if line.strip()])
    if not changed:
        return ""
    return (f"WARNING live checkout {folder} has {changed} uncommitted change(s): it is never edited in place; "
            "find who is working in it before touching it")


def main(argv):
    args = [a for a in argv[1:] if a != "--all"]
    show_all = "--all" in argv[1:]
    home = os.environ.get("FACTORY_PLAN_HOME")
    root = Path(args[0] if args else home or WORKFLOW).expanduser().resolve()
    if not args and not (root / "jobs").is_dir() and not (home and root.is_dir()):
        print("no workspace: pass it as the argument or set FACTORY_PLAN_HOME", file=sys.stderr)
        return 2
    jobs = root / "jobs"
    folders = sorted(p for p in jobs.iterdir() if p.is_dir()) if jobs.is_dir() else []
    if not folders:
        print("no jobs: start one with " + PAGES[0])
    now = time.time()
    finished = 0
    for folder in folders:
        state, nxt = stage(folder)
        done = state.startswith(FINISHED)
        finished += done
        if done and not show_all:
            continue
        held = claim(folder, now)
        title = title_of(folder)
        print(f"{folder.name}\t{state}\t{nxt}" + (f"\t{held}" if held or title else "") + (f"\t{title}" if title else ""))
    if finished and not show_all:
        print(f"({finished} finished jobs not listed; --all lists them)")
    warning = live_warning(root)
    if warning:
        print(warning)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
