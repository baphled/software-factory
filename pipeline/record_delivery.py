"""Write the delivery note for a merged packet: record_delivery.py WORKTREE ATTEMPT_DIR COMMIT.

The note is ATTEMPT_DIR/<records.delivery_file>, of the profile's delivery type (pipeline/profile.py, read from the
reviewed commit of the worktree's repository); the packet id and digest come from the attempt's packet record under
the profile's packet file name. An existing note naming another commit is refused (exit 3, nothing written); a
commit that is no full SHA exits 2; a project without a profile exits 4, naming the fix.
"""
import hashlib
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

COMMIT = re.compile(r"[0-9a-f]{40}")
USAGE = "usage: record_delivery.py WORKTREE ATTEMPT_DIR COMMIT"


def note(attempt, commit, records):
    """The delivery note: the merge commit, the packet's id and the digest of the packet record's bytes."""
    with open(os.path.join(attempt, records["packet_file"]), "rb") as handle:
        raw = handle.read()
    return {"commit": commit, "packet_id": json.loads(raw)["packet_id"],
            "packet_sha256": hashlib.sha256(raw).hexdigest(), "record_type": records["delivery_type"]}


def write(attempt, commit, records):
    """Write the note unless an existing one names another commit; the exit is 0 written, 3 refused. No packet
    record is no error (attest.sh calls this after the merge): the message, exit 0, nothing written."""
    if not os.path.exists(os.path.join(attempt, records["packet_file"])):
        print("no packet record in %s: no delivery note" % attempt)
        return 0
    path = os.path.join(attempt, records["delivery_file"])
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            old = json.load(handle)
        named = old.get("commit") if isinstance(old, dict) else None
        if named not in ("", commit):
            print("record_delivery: %s already names %s" % (path, named or "no merge commit"), file=sys.stderr)
            return 3
    written = note(attempt, commit, records)
    # The temporary file is made by tempfile in the attempt folder (never named from the commit), so the rename stays
    # on one filesystem. The note's mode comes from tempfile (0600), not from the umask-based mode of a plain open.
    fd, temporary = tempfile.mkstemp(dir=attempt, prefix=".delivery-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(written, handle, indent=2, sort_keys=True)
            handle.flush()
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise
    print("delivery %s %s" % (written["packet_id"], commit))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3:
        print(USAGE, file=sys.stderr)
        return 2
    worktree, attempt, commit = argv
    if not COMMIT.fullmatch(commit):
        print("record_delivery: not a full commit SHA: %r" % commit, file=sys.stderr)
        return 2
    try:
        loaded = profile.load(worktree)
    except (profile.Refusal, OSError) as error:
        print("record_delivery: %s" % error, file=sys.stderr)
        return profile.REFUSED
    return write(attempt, commit, loaded["records"])


if __name__ == "__main__":
    sys.exit(main())
