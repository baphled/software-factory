"""Decide whether a release is due: a release set is due when every packet in it has a delivery record whose
commit is on the integration branch, and at least one of those commits is not yet on the release branch.

Release sets come from a JSON file ({"sets": [{"id": ..., "packets": [...]}]}), the one place that says which
packets ship together (Knowledge/Plans/RELEASE-SETS.json). Delivery records are the existing
flowstate-packet-delivery-v1 notes (attempts/*/delivery.json), written by the merge step. Prints one JSON line per
due set. Exit 0 nothing due, 10 at least one set due, 2 unreadable input.
"""
import argparse
import glob
import json
import os
import subprocess
import sys

DELIVERY_TYPE = "flowstate-packet-delivery-v1"


def deliveries(attempts):
    """packet_id -> commit, from every delivery record that names a commit."""
    found = {}
    for path in sorted(glob.glob(os.path.join(attempts, "*", "delivery.json"))):
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        if record.get("record_type") == DELIVERY_TYPE and record.get("commit"):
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sets", required=True)
    parser.add_argument("--attempts", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--integration", default="origin/next")
    parser.add_argument("--release", default="origin/main")
    args = parser.parse_args(argv)
    try:
        with open(args.sets, encoding="utf-8") as handle:
            sets = json.load(handle)["sets"]
        delivered = deliveries(args.attempts)
    except (OSError, ValueError, KeyError) as exc:
        print("release gate: unreadable input: %s" % exc, file=sys.stderr)
        return 2
    found = due(sets, delivered, args.repo, args.integration, args.release)
    for entry in found:
        print(json.dumps(entry, sort_keys=True))
    return 10 if found else 0


if __name__ == "__main__":
    sys.exit(main())
