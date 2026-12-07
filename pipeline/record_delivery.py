"""Write the flowstate-packet-delivery-v1 note for a merged packet: record_delivery.py ATTEMPT_DIR COMMIT.
The packet id and digest come from the attempt's packet.json; an existing note naming another commit is refused."""
import hashlib
import json
import os
import re
import sys


def main(argv):
    attempt, commit = argv
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        print("record_delivery: not a full commit SHA: %r" % commit, file=sys.stderr)
        return 2
    raw = open(os.path.join(attempt, "packet.json"), "rb").read()
    note = {"commit": commit, "packet_id": json.loads(raw)["packet_id"],
            "packet_sha256": hashlib.sha256(raw).hexdigest(), "record_type": "flowstate-packet-delivery-v1"}
    path = os.path.join(attempt, "delivery.json")
    if os.path.exists(path):
        old = json.load(open(path, encoding="utf-8"))
        if old.get("commit") not in ("", commit):
            print("record_delivery: %s already names %s" % (path, old["commit"]), file=sys.stderr)
            return 3
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(note, handle, indent=2, sort_keys=True)
    print("delivery %s %s" % (note["packet_id"], commit))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
