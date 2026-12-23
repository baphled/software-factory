#!/usr/bin/env python3
"""backfill_merge_records.py --worktree DIR [--jobs DIR] [--write] [--packet PLAN/ID --pr N] : write the records the merged-records
check finds missing, each with the writer (record_merge.py, in process); a dry run by default.

The packets are the check's (checks/merged_records.py, with the fetch), in its order, the id as the check prints it and control
characters removed. A dry run prints `would write: <PLAN/ID> pull request N <commit> slug <slug>` for a packet with an attempt, else
`... job <job>`. Not written, dry or not: `ambiguous: <PLAN/ID> pull request N <commit>; pull request M <commit>` (two merged pull
requests; written when --packet and --pr name that pair, which limits the run to it), `refused: <PLAN/ID> is named by K job folders:
<job>, <job>`, `no target: <PLAN/ID> has no attempt and no job folder`. With --write the writer's own lines are printed as it printed
them, then `written: <PLAN/ID> pull request N <commit>`, or `not written: <PLAN/ID> pull request N: writer exit E`, or, when it exits
0 with a `no record:` line, `...: <that line>`. JOBS is --jobs, else FACTORY_PLAN_HOME, else the evidence root, plus /jobs. Exit 0 a
dry run, and a --write run that wrote every packet or had none (`backfill: nothing to write`); 1 a packet a --write run leaves
unwritten, and a pair the check does not list (`backfill: not missing: <PLAN/ID> pull request N`, the one line on stderr); 2 a bad
call (one of --packet and --pr alone, or a malformed value) or the store, the profile or the ref cannot be read: one line on stderr,
nothing written. Everything is planned before a line is printed."""
import argparse
import contextlib
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "checks")]

import merged_records  # noqa: E402
import next_packet  # noqa: E402
import profile  # noqa: E402
import record_merge  # noqa: E402

CONTROL, plain = r"[\x00-\x1f\x7f]", merged_records.plain


def _plan(found, jobs, values):
    """Per packet of FOUND, in the check's order: (id, entries, target, why): TARGET, ("slug" or "job", name), is the writer's target
    of a packet to write; WHY, else None, is the line that says what keeps the other unwritten."""
    evidence, records = values["evidence"], values["records"]
    tree = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"])
    states = next_packet.attempts_of(os.path.join(tree, evidence["attempts"]), records)[0]
    validator = next_packet.load(os.path.join(tree, evidence["plans"], evidence["plan_validator"]), "installed_validate_plan")
    named = next_packet.named_by_jobs(jobs, validator)
    plan = []
    for ident, entries in found:
        target = why = None
        if len(entries) > 1:
            why = "ambiguous: %s " % ident + "; ".join("pull request %d %s" % pair for pair in entries)
        elif ident in states:
            target = "slug", states[ident][1]
        else:
            hits = sorted(job for job, ids in named.items() if ident in ids)
            target, why = (("job", hits[0]), None) if len(hits) == 1 else (None, "refused: %s is named by %d job folders: %s" % (
                ident, len(hits), ", ".join(hits)) if hits else "no target: %s has no attempt and no job folder" % ident)
        plan.append((ident, entries, target, why))
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(prog="backfill_merge_records.py", allow_abbrev=False)
    parser.error = lambda message: sys.exit(_stop(2, message))  # a usage fault is a bad call too: one line, exit 2
    for flag in ("--worktree", "--jobs", "--packet", "--pr"):
        parser.add_argument(flag, required=flag == "--worktree")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if (args.packet is None) != (args.pr is None) or args.pr is not None and not re.fullmatch(r"[0-9]{1,10}", args.pr) \
            or args.packet is not None and re.search(r"^$|" + CONTROL + r"|/\.\.|^-", args.packet):
        return _stop(2, "--packet and --pr are given together and are plain text (not empty, no /.., no leading -); --pr is a number")
    try:
        values = profile.load(args.worktree).values
        jobs = args.jobs or os.path.join(os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(values["evidence"]["root"]), "jobs")
        found = merged_records.missing(args.worktree, jobs, True)
        if args.packet is not None:  # this packet's and this pull request's run alone
            found = [(ident, [pair]) for ident, pairs in found for pair in pairs if (ident.casefold(), pair[0]) == (args.packet.casefold(), int(args.pr))]
            if not found:
                return _stop(1, "not missing: %s pull request %d" % (args.packet, int(args.pr)))
        plan = _plan(found, jobs, values)
    except (next_packet.Unreadable, profile.Refusal, OSError) as error:
        return _stop(2, error)
    if not plan:
        print(plain("backfill: nothing to write"))
        return 0
    left = 0  # what a --write run leaves unwritten
    for ident, entries, target, why in plan:
        number, commit = entries[0]
        if why:
            print(plain(why))
            left += args.write
        elif not args.write:
            print(plain("would write: %s pull request %d %s %s %s" % (ident, number, commit, *target)))
        else:
            echo = io.StringIO()  # the writer's own lines, printed as it printed them
            with contextlib.redirect_stdout(echo):
                code = record_merge.main(["--worktree=" + args.worktree, "--pr=%d" % number, "--commit=" + commit, "--jobs=" + jobs, "--%s=%s" % target])
            sys.stdout.write(echo.getvalue())
            fault = "writer exit %d" % code if code else next((text for text in echo.getvalue().splitlines() if text.startswith("no record:")), None)
            print(plain("not written: %s pull request %d: %s" % (ident, number, fault) if fault else "written: %s pull request %d %s" % (ident, number, commit)))
            left += bool(fault)
    return 1 if left else 0


def _stop(code, message):
    sys.stderr.write(plain("backfill: %s" % " ".join(str(message).split())) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
