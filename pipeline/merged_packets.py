#!/usr/bin/env python3
"""merged_packets.py --worktree DIR [--offline] : fetches the profile's integration branch (not with --offline) and
prints, newest first, `<plan id>/<packet id>`, N and the commit (tab-separated) per first-parent subject ending
`(<plan id> <packet id>) (#N)`. A failed fetch is one stderr line, the local ref is read. Exit 0; 2 cannot. Stdlib."""
import argparse
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import next_packet  # noqa: E402
import profile  # noqa: E402

FETCH_SECONDS = 30


def fetch_ref(worktree, remote, branch, ref):
    """Why the fetch failed, else None. No pipe is held, so the timeout ends the wait even if a git helper lives on."""
    command = ["git", "-C", worktree, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--", remote, "+refs/heads/%s:%s" % (branch, ref)]
    env = {key: value for key, value in os.environ.items() if key not in profile.GIT_REDIRECTS}
    try:
        status = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env=dict(env, GIT_TERMINAL_PROMPT="0"), timeout=FETCH_SECONDS, check=False).returncode
    except subprocess.TimeoutExpired:
        return "timed out after %s s" % FETCH_SECONDS
    return "git exit %d" % status if status else None


def named(worktree, values, fetch):
    evidence, repository = values["evidence"], values["repository"]
    plans = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])
    validator = next_packet.load(os.path.join(plans, evidence["plan_validator"]), "installed_validate_plan")
    title = re.compile(r"\((?P<plan>%s) (?P<packet>%s)\) \(#(?P<number>[0-9]{1,10})\)\Z" % (validator.PLAN, validator.PACKET),
                       re.IGNORECASE | re.ASCII)
    remote, branch = repository["remote"], repository["integration_branch"]
    ref = "refs/remotes/%s/%s" % (remote, branch)
    why = fetch and fetch_ref(worktree, remote, branch, ref)
    if why:
        sys.stderr.write("merged_packets: fetch failed (%s); reading the local ref\n" % why)
    log = profile.git("log", "--first-parent", "-z", "--no-show-signature", "--format=%H %s", "--end-of-options", ref, "--",
                      cwd=worktree)
    if log.returncode:
        raise next_packet.Unreadable("git cannot read %s (exit %d)" % (ref, log.returncode))
    records = [record.partition(" ") for record in log.stdout.decode("utf-8", "replace").split("\0")]
    found = [(title.search(subject), commit) for commit, _, subject in records]
    return [("%s/%s" % (m["plan"], m["packet"]), int(m["number"]), commit) for m, commit in found if m]


def main(argv):
    parser = argparse.ArgumentParser(prog="merged_packets.py", allow_abbrev=False)
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    try:
        entries = named(args.worktree, profile.load(args.worktree).values, not args.offline)
    except (next_packet.Unreadable, profile.Refusal, OSError) as error:
        sys.stderr.write("merged_packets: " + " ".join(str(error).split()) + "\n")
        return 2
    sys.stdout.write("".join("%s\t%d\t%s\n" % entry for entry in entries))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
