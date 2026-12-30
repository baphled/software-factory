#!/usr/bin/env python3
"""packet_scope.py --packet FILE --policy PATH --profile PATH --base SHA --worktree DIR : the changes of DIR that merge
admission would refuse for this packet, before ship. The changes are those from the merge base of SHA and HEAD to the
worktree (committed, uncommitted, new; not ignored), in admission's own rules and words (`scope._change_defect`). The
receipt is not read: a listed protected path passes with a line saying admission needs it there. Exit 0 nothing
refused, 1 a refusal (a line per path), 2 it cannot run (one stderr line; no --policy is that). Writes nothing.
"""
import argparse
import os
import re
import stat
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))  # runner.*

from runner.admission.transport import strict_json  # noqa: E402
from runner.admission.reconcile.changes import MAX_PATHS, ZERO_MODE, Change, _raw_changes  # noqa: E402
from runner.admission.reconcile.paths import Work, is_allowed_pattern  # noqa: E402
from runner.admission.reconcile.protect import effective_globs, protects  # noqa: E402
from runner.admission.reconcile.scope import MAX_BYTES, _change_defect  # noqa: E402


def read_object(path, limit):
    """The JSON object a regular file of at most `limit` bytes holds; anything else raises."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise ValueError("%s is not a regular file" % path)
    with open(path, "rb") as handle:
        raw = handle.read(limit + 1)
    record = strict_json(raw) if len(raw) <= limit else None
    if not isinstance(record, dict):
        raise ValueError("%s is not a JSON object of at most %d bytes" % (path, limit))
    return record


def git(folder, *args, data=None):
    env = {key: value for key, value in os.environ.items() if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    return subprocess.run(["git", "-C", folder, *args], env=env, input=data, check=True, capture_output=True, timeout=60).stdout


def unchanged(top, row, path):
    """True for a row diff-index lists only because the file's stat is stale: same mode, same content."""
    old_mode, mode, old_sha, new_sha, code = row
    if code != "M" or old_mode[1:] != mode or mode == "160000" or new_sha.strip("0"):
        return False
    if mode == "120000":
        return git(top, "hash-object", "--stdin", data=os.fsencode(os.readlink(os.path.join(top, path)))).strip() \
            == old_sha.encode("ascii")
    return git(top, "hash-object", "--", path).strip() == old_sha.encode("ascii")


def changes(worktree, base):
    """`{path: Change}` of everything that differs from the merge base of `base` and HEAD, renames off."""
    top = git(worktree, "rev-parse", "--show-toplevel").decode("utf-8")[:-1]
    commit = git(top, "rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode("ascii").strip()
    fork = git(top, "merge-base", commit, "HEAD").decode("ascii").strip()
    # Plumbing: `git diff` rewrites the index to refresh it, diff-index never writes.
    raw = git(top, "diff-index", "--raw", "-z", "--no-abbrev", "--no-renames", "--ignore-submodules=dirty", fork, "--")
    found = {change.path: change for change in _raw_changes(raw)}
    fields = raw.split(b"\0")[:-1]
    for attrs, name in zip(fields[0::2], fields[1::2]):
        if unchanged(top, attrs.decode("ascii").split(), name.decode("utf-8")):
            del found[name.decode("utf-8")]
    for name in git(top, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0")[:-1]:
        path = name.decode("utf-8")
        mode = "120000" if os.path.islink(os.path.join(top, path)) else "100644"
        if path.endswith("/"):  # an untracked repository: `git add` makes it a gitlink
            path, mode = path[:-1], "160000"
        new = Change(path, "A", mode, ZERO_MODE)
        if path not in found or new.special:
            found[path] = new
    return top, found


def check(args):
    """(refused, lines) for the worktree; raises when an input cannot be read."""
    if not args.policy:
        raise ValueError("the profile names no admission.policy")
    effective_globs([], args.profile, args.policy)  # both are literal repository paths, before the policy is opened
    packet = read_object(args.packet, MAX_BYTES)
    for key, valid in (("allowed_paths", is_allowed_pattern), ("protected_paths", lambda item: isinstance(item, str))):
        if not isinstance(packet.get(key), list) or not all(map(valid, packet[key])):
            raise ValueError("the packet record's %s is invalid" % key)
    top, found = changes(args.worktree, args.base)
    policy = read_object(os.path.join(top, args.policy), 1 << 20)
    globs, work = effective_globs(policy.get("protected_globs", []), args.profile, args.policy), Work()
    if len(found) > MAX_PATHS:
        return True, ["more than %d changed paths" % MAX_PATHS]
    refused, lines = False, []
    for path in sorted(found):
        # A receipt that approves the path leaves the packet's own listing as the one protected rule judged here.
        defect = _change_defect(found[path], packet, {"protected_paths_approved": [path]}, globs, work)
        refused = refused or bool(defect)
        if defect:
            lines.append(defect)
        elif protects(globs, path, work):
            lines.append("admission also needs it in the approval receipt: " + path)
    return refused, lines


def main(argv):
    parser = argparse.ArgumentParser()
    for name in ("packet", "policy", "profile", "base", "worktree"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    try:
        refused, lines = check(args)
    except Exception as error:  # fail closed: nothing that goes wrong here is a pass
        print("packet_scope: cannot run: " + " ".join(("%s: %s" % (type(error).__name__, error)).split()),
              file=sys.stderr)
        return 2
    for line in lines:
        line = re.sub(r"[\x00-\x1f\x7f]", lambda found: "\\x%02x" % ord(found[0]), line)  # one path, one line
        sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
