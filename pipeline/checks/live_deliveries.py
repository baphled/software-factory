#!/usr/bin/env python3
"""live_deliveries.py [--worktree DIR]: one line per open or live attempt of the attempts folder, exit 1 when it
prints any.

An attempt is a real folder of <evidence.root>/<evidence.tree>/<evidence.attempts> whose packet record
(`records.packet_file`) is a regular file. Its state is the first that holds: `merged`, the delivery record
(`records.delivery_file`) is present; `closed`, a `closed.md` is beside the packet record (the agent that closes a pull
request unmerged writes it; no command writes it and its content is not read); `live`, the approval
(`records.plan_approval_file`) is present; else `open`. Every record is judged by `os.lstat`, never followed, and no
state reads a time. Each line is `STATE<TAB>SLUG<TAB>PACKET_ID<TAB>PLAN_FILE<TAB>PLAN_SHA256`: the attempt cites
PLAN_FILE, the base name of its packet record's `plan_ref` (text, never opened as a path; a field that is no string
reads `""`), at PLAN_SHA256, every field through plan_installed.shown. A symlinked entry, or a name off
evidence_store.NAME or holding `..`, is skipped and named on stderr; any other entry that is no folder, or a folder
with no packet record, is no attempt; a missing folder is none. Exit 0 none printed, 1 one or more printed, 2 cannot
judge (one stderr line, nothing on stdout, everything judged before a line is printed): a folder that cannot be listed,
a record that is a symlink, a folder or a pipe, or a packet record that is unreadable, over 64 KiB or no JSON object
-- never a guessed state.

`main` loads the profile with `profile.load(DIR)`, or `profile.load()` (the home FACTORY_HOME names), so it runs the
loader's git and may fetch; a refused profile is one line, exit 2. `states` reads files only and starts no process; the
installer (plans_install.py) calls it on the profile it has already loaded. Arguments are read by hand: none, or
`--worktree DIR`; anything else is `usage: live_deliveries.py [--worktree DIR]`, exit 2. Writes nothing, a bytecode cache
included. Standard library only.
"""
import importlib.util
import os
import stat
import sys

sys.dont_write_bytecode = True  # set before anything of the pipeline is loaded: the check writes nothing
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # pipeline/: evidence_store, profile

import evidence_store  # noqa: E402
import profile  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("plan_installed", os.path.join(  # `shown`, reached by path as
    os.path.dirname(os.path.abspath(__file__)), "plan_installed.py"))  # new_packet.py reaches it: checks/ is never on sys.path
plan_installed = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(plan_installed)

CLOSED = "closed.md"
USAGE = "usage: live_deliveries.py [--worktree DIR]"
LISTED = ("open", "live")


class Cannot(ValueError):
    """Exit 2: the check cannot judge; the message names the folder, the slug and the file."""


def judged(path):
    """PATH's `os.lstat` result, None when it is absent; Cannot on any other error. Never followed."""
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Cannot("%s cannot be judged: %s" % (plan_installed.shown(path), error.strerror or error)) from None


def present(path):
    """True when PATH is a regular file, False when absent; Cannot for anything else, a symlink wherever it points,
    a folder or a pipe included."""
    info = judged(path)
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise Cannot("%s is not a regular file: it cannot be judged" % plan_installed.shown(path))
    return info is not None


def states(folder, records):
    """([(state, slug, packet_id, plan_file, plan_sha256, approved)], [the skipped names]): every attempt of the
    attempts folder FOLDER in slug order, its state the first that holds of merged, closed, live and open, and
    `approved` the approval's presence whatever the state. A missing folder is no attempt; one that cannot be listed,
    a record that cannot be judged, or a packet record evidence_store.read_json gives None for, is Cannot."""
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        return [], []
    except OSError as error:
        raise Cannot("%s cannot be listed: %s" % (plan_installed.shown(folder), error.strerror or error)) from None
    found, skipped = [], []
    for slug in names:
        path = os.path.join(folder, slug)
        info = judged(path)
        if ".." in slug or not evidence_store.NAME.fullmatch(slug) or (info is not None and stat.S_ISLNK(info.st_mode)):
            skipped.append(slug)  # never followed
        elif info is not None and stat.S_ISDIR(info.st_mode) and present(os.path.join(path, records["packet_file"])):
            record = evidence_store.read_json(os.path.join(path, records["packet_file"]))
            if record is None:
                raise Cannot("%s/%s cannot be judged: unreadable, over 64 KiB or not a JSON object"
                             % (plan_installed.shown(slug), plan_installed.shown(records["packet_file"])))
            approved = present(os.path.join(path, records["plan_approval_file"]))
            merged = present(os.path.join(path, records["delivery_file"]))
            closed = present(os.path.join(path, CLOSED))
            state = "merged" if merged else "closed" if closed else "live" if approved else "open"
            ref, sha, ident = (value if isinstance(value, str) else "" for value in
                               (record.get("plan_ref"), record.get("plan_sha256"), record.get("packet_id")))
            found.append((state, slug, ident, os.path.basename(ref), sha, approved))
    return found, skipped


def main(argv):
    """Exit status: 0 none open or live, 1 one or more printed, 2 cannot judge or usage."""
    if argv and (len(argv) != 2 or argv[0] != "--worktree" or not argv[1]):
        sys.stderr.write("live_deliveries: " + USAGE + "\n")
        return 2
    try:
        loaded = profile.load(argv[1] if argv else None)
        evidence = loaded.values["evidence"]
        folder = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["attempts"])
        found, skipped = states(folder, loaded.values["records"])
    except (Cannot, profile.Refusal, OSError) as error:
        sys.stderr.write("live_deliveries: %s\n" % plan_installed.shown(" ".join(str(error).split())))
        return 2
    for name in skipped:
        sys.stderr.write("live_deliveries: skipped %s\n" % plan_installed.shown(name))
    lines = ["\t".join(plan_installed.shown(field) for field in row[:5]) for row in found if row[0] in LISTED]
    sys.stdout.write("".join(line + "\n" for line in lines))
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
