#!/usr/bin/env python3
"""merged_records.py --worktree DIR [--jobs DIR] [--offline]: name each packet a merged pull request names and the
next-packet answer still prints on a `next:`, `ready:` or `blocked:` line. A report: no gate reads its exit.
Exit 0 none missing; 1 one line per packet (further pull requests after `; `); 2 unreadable, one stderr line."""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True  # the plan validator is loaded from the evidence store: no cache beside it
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import merged_packets  # noqa: E402
import next_packet  # noqa: E402
import profile  # noqa: E402

LISTED = re.compile(r"(?:next|ready|blocked): (\S+) -- ")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def missing(worktree, jobs, fetch):
    """(merged packet count, [(id as the answer prints it, [(pull request, commit)])])."""
    merged = {}  # the fetch inside `named` comes before the answer is read
    for ident, number, commit in merged_packets.named(worktree, profile.load(worktree).values, fetch):
        merged.setdefault(ident.lower(), []).append((number, commit))
    lines = map(LISTED.match, next_packet.answer(worktree, jobs, None))
    listed = {found.group(1).lower(): found.group(1) for found in lines if found}
    return len(merged), [(listed[key], pulls) for key, pulls in merged.items() if key in listed]


def main(argv):
    parser = argparse.ArgumentParser(prog="merged_records.py", allow_abbrev=False)
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--jobs")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    try:  # ids follow the validator's patterns and numbers are digits: only the error text needs the control filter
        jobs = args.jobs or os.path.join(os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(
            profile.load(args.worktree).values["evidence"]["root"]), "jobs")
        count, found = missing(args.worktree, jobs, not args.offline)
    except (next_packet.Unreadable, profile.Refusal, OSError) as error:
        sys.stderr.write(CONTROL.sub("?", "merged records: " + " ".join(str(error).split())) + "\n")
        return 2
    if not found:
        sys.stdout.write("merged records: none missing, %d merged packets read\n" % count)
        return 0
    sys.stdout.write("".join("merged records: %s merged with no record: %s\n" % (
        ident, "; ".join("pull request %d %s" % pull for pull in pulls)) for ident, pulls in found))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
