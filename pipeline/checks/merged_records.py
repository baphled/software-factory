#!/usr/bin/env python3
"""merged_records.py --worktree DIR [--jobs DIR] [--offline] : name each merged packet the next-packet answer still
lists on a `next:`, `ready:`, `started:`, `refused:`, `refused at start:` or `blocked:` line, with every pull request
and commit the merged-packet reader gives for it, in the reader's order.

A report that nothing reads to stop a delivery. Exit 0 with one line, `merged records: none missing, N merged packets
read` (N: the packets the reader names, letter case folded); 1 with `merged records: <PLAN/ID> merged with no record:
pull request N <commit>` per packet, the id as the answer prints it and `; pull request M <commit>` for a further pull
request of the same packet; 2 when the answer raises Unreadable, the profile is refused or the ref cannot be read,
with one line of its own, after the reader's fetch line when the fetch failed. Everything is collected before a line
is printed. The check itself writes nothing, a bytecode cache included; the answer's own child process, started without
-B, may write one in its own checkout when the next packet has its plan approval: that is the answer's code, not this
check's."""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True  # set before anything of the pipeline is loaded: the check writes nothing, a cache included
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the pipeline is beside this folder

import merged_packets  # noqa: E402
import next_packet  # noqa: E402
import profile  # noqa: E402

LISTED = re.compile(r"(?:next|ready|started|refused|refused at start|blocked): (\S+) -- ")  # a line of the answer's own output; its rule is not copied here
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def plain(text):
    """TEXT without a control character: a folder name or a subject cannot put one on a terminal."""
    return CONTROL.sub("", str(text))


def _collect(worktree, jobs, fetch):
    """({id as the answer prints it: [(pull request, commit), ...] in the reader's order}, the packets the reader names,
    letter case folded). The ref is fetched (unless FETCH) and read before the answer is compared."""
    entries = merged_packets.named(worktree, profile.load(worktree).values, fetch)
    listed = {match.group(1).casefold(): match.group(1) for match in map(LISTED.match, next_packet.answer(worktree, jobs, None)) if match}
    found = {}
    for ident, number, commit in entries:
        if ident.casefold() in listed:
            found.setdefault(listed[ident.casefold()], []).append((number, commit))
    return found, {ident.casefold() for ident, _, _ in entries}


def missing(worktree, jobs, fetch):
    """[(id as the answer prints it, [(pull request, commit), ...] in the reader's order)]: the merged packets the answer
    still prints."""
    return list(_collect(worktree, jobs, fetch)[0].items())


def main(argv):
    """Exit status: 0 none missing, 1 packets named, 2 the answer, the profile or the ref cannot be read."""
    parser = argparse.ArgumentParser(prog="merged_records.py", allow_abbrev=False)
    for flag in ("--worktree", "--jobs"):
        parser.add_argument(flag, required=flag == "--worktree")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(profile.load(args.worktree).values["evidence"]["root"])
        found, read = _collect(args.worktree, args.jobs or os.path.join(root, "jobs"), not args.offline)
    except (next_packet.Unreadable, profile.Refusal, OSError) as error:
        sys.stderr.write(plain("merged_records: %s" % " ".join(str(error).split())) + "\n")
        return 2
    lines = ["merged records: %s merged with no record: %s" % (ident, "; ".join("pull request %d %s" % entry for entry in entries))
             for ident, entries in found.items()] or ["merged records: none missing, %d merged packets read" % len(read)]
    sys.stdout.write("\n".join(plain(line) for line in lines) + "\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
