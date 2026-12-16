"""Decide whether a release is due: a release set is due when every packet in it has a delivery record whose
commit is on the integration branch, and at least one of those commits is not yet on the release branch.

    release_gate.py [--worktree DIR] [--sets FILE] [--attempts DIR] [--repo REPO] [--integration REF] [--release REF]

Release sets come from a JSON file ({"sets": [{"id": ..., "packets": [...]}]}), the one place that says which
packets ship together. Delivery records are the notes the merge step writes, of the profile's delivery type under
its delivery file name. The project's identity is its profile (pipeline/profile.py), read from the reviewed commit
of the repository the program is asked about: `--worktree`, else `--repo` when given, else the working directory
(which may be a bare repository). The sets file, the attempts folder, the repository, both branches and their
remote are the profile's unless an argument names another. Prints one JSON line per due set. Exit 0 nothing due,
10 at least one set due, 2 unreadable input or usage, 4 no profile. An absent sets file (a dangling link included)
is "no set is due": one note on standard error and exit 0; a file that is present but unreadable or malformed is 2.
"""
import argparse
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402


def deliveries(attempts, records):
    """packet_id -> commit, from every delivery record of the profile's type, under its file name, naming a commit."""
    found = {}
    for path in sorted(glob.glob(os.path.join(attempts, "*", records["delivery_file"]))):
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        if record.get("record_type") == records["delivery_type"] and record.get("commit"):
            found[record["packet_id"]] = record["commit"]
    return found


def on(repo, commit, ref):
    """True iff commit is an ancestor of ref in repo."""
    return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", commit, ref],
                          capture_output=True, check=False).returncode == 0


def due(sets, delivered, repo, integration, release):
    """The sets that are complete on the integration branch and not wholly on the release branch."""
    out = []
    for entry in sets:
        packets = entry["packets"]
        commits = [delivered.get(packet) for packet in packets]
        if not packets or None in commits or not all(on(repo, c, integration) for c in commits):
            continue
        pending = [p for p, c in zip(packets, commits) if not on(repo, c, release)]
        if pending:
            out.append({"set": entry["id"], "packets": packets, "unreleased": pending})
    return out


def parser():
    parse = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parse.add_argument("--worktree", help="the project worktree (or bare repository) whose profile is read; else "
                                          "--repo, else the working directory")
    parse.add_argument("--sets", help="the release sets file (default: the profile's)")
    parse.add_argument("--attempts", help="the attempts folder (default: the profile's)")
    parse.add_argument("--repo", help="the repository the deliveries are looked for in (default: the worktree)")
    parse.add_argument("--integration", help="the branch deliveries must be on (default: the profile's)")
    parse.add_argument("--release", help="the branch a release is cut from (default: the profile's)")
    return parse


def main(argv=None):
    args = parser().parse_args(argv)
    where = args.worktree or args.repo or os.getcwd()
    try:
        loaded = profile.load(where)
    except (profile.Refusal, OSError) as error:
        print("release gate: %s" % error, file=sys.stderr)
        return profile.REFUSED
    evidence, repository = loaded["evidence"], loaded["repository"]
    remote_ref = "refs/remotes/%s/%%s" % repository["remote"]
    defaults = {
        "sets": os.path.join(evidence["root"], evidence["tree"], evidence["plans"], evidence["release_sets"]),
        "attempts": os.path.join(evidence["root"], evidence["tree"], evidence["attempts"]),
        "repo": where,
        "integration": remote_ref % repository["integration_branch"],
        "release": remote_ref % repository["release_branch"],
    }
    for name, value in defaults.items():
        if getattr(args, name) is None:
            setattr(args, name, value)
    try:
        try:
            with open(args.sets, encoding="utf-8") as handle:
                sets = json.load(handle)["sets"]
        except FileNotFoundError:
            print("release gate: no release sets file at %s: no set is due" % args.sets, file=sys.stderr)
            return 0
        delivered = deliveries(args.attempts, loaded["records"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("release gate: unreadable input: %s" % exc, file=sys.stderr)
        return 2
    found = due(sets, delivered, args.repo, args.integration, args.release)
    for entry in found:
        print(json.dumps(entry, sort_keys=True))
    return 10 if found else 0


if __name__ == "__main__":
    sys.exit(main())
