#!/usr/bin/env python3
"""adr_accept.py: a design review's saved ACCEPT sets one numbered store ADR to accepted.

  adr_accept.py ADR_FILE REPLY

ADR_FILE is a `.md` file directly in a folder named `ADRs`, its front matter holding one `adr: ADR-NNNN` and one `status:`
line; REPLY is a saved design-review reply that `design_verdict.accepted` counts for that number. The file then gets
`status: accepted`, `review: design review DAY, ACCEPT (PATH)` (added after `status:` when absent), `updated: DAY` and
`* Status: accepted` (each only where its line exists); DAY is the reader's day, PATH is REPLY relative to the store root
(four folders above ADR_FILE) when under it, else absolute. Every other byte and the mode are kept. Exits: 0 accepted, or
already accepted (REPLY unread); 1 a condition fails, nothing written (not in `ADRs`, a status but `proposed`, `adr: none`,
two Status bullets or `review:` lines, REPLY refused); 2 an input is unusable (usage, link, not UTF-8, a `\r`, bad front
matter, `adr:` or REPLY path) or cannot be written, through a temporary file renamed over ADR_FILE and removed on any
error or interrupt. One stderr line each. Starts no process; reads no profile."""
import os
import re
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "checks")]

import adr  # noqa: E402  (the ADR gate: `status_lines`)
import design_verdict  # noqa: E402


class Stop(Exception):
    """A condition fails: args are the exit code and the one stderr line."""


def load(path):
    """(lines, {key: [line numbers]} of the front matter, mode bits) of ADR_FILE; Stop(2) when unusable."""
    seen = os.lstat(path)
    if not stat.S_ISREG(seen.st_mode) or not path.endswith(".md"):
        raise Stop(2, "%s is not a regular .md file" % path)
    with open(path, "rb") as handle:
        text = handle.read().decode("utf-8")
    lines = text.split("\n")
    end = lines.index("---", 1) if lines[0] == "---" and "---" in lines[1:] else 0
    keys = {key: [n for n in range(1, end) if lines[n].startswith(key + ":")] for key in ("adr", "status", "review", "updated")}
    if "\r" in text:
        raise Stop(2, "%s holds a carriage return" % path)
    if not end or len(keys["adr"]) != 1 or len(keys["status"]) != 1:
        raise Stop(2, "%s lacks front matter with one adr: and one status: line" % path)
    return lines, keys, stat.S_IMODE(seen.st_mode)


def write(path, text, mode):
    """TEXT over PATH through a temporary file beside it, removed on any error or interrupt."""
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".adr_accept.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def accept(path, reply):
    lines, keys, mode = load(path)
    number, status = (lines[keys[key][0]].split(":", 1)[1].strip() for key in ("adr", "status"))
    status = status.lower()
    if not re.fullmatch(r"ADR-[0-9]{4}|none", number):
        raise Stop(2, "adr: %s is neither none nor ADR-NNNN" % number)
    if any(ord(char) < 32 or ord(char) == 127 for char in reply):
        raise Stop(2, "the REPLY path holds a control character")
    if os.path.basename(folder := os.path.dirname(os.path.abspath(path))) != "ADRs":
        raise Stop(1, "%s is not directly in a folder named ADRs" % path)
    if status == "accepted":
        return "%s (%s) already accepted; ADRs/INDEX.md was not changed" % (os.path.basename(path), number)
    bullets = [n for n, _, _ in adr.status_lines(lines)]
    for fault, wrong in ((status != "proposed", "the status is %s, not proposed" % status),
                         (number == "none", "adr: none: the ADR has no number to accept"),
                         (len(bullets) > 1, "Status bullets on lines %s" % bullets),
                         (len(keys["review"]) > 1, "more than one review: line")):
        if fault:
            raise Stop(1, "%s: %s" % (path, wrong))
    try:
        day = design_verdict.accepted(reply, number)
    except design_verdict.Refused as refused:
        raise Stop(1, str(refused)) from None
    root, shown = os.path.dirname(os.path.dirname(os.path.dirname(folder))), os.path.abspath(reply)
    shown = os.path.relpath(shown, root) if shown.startswith(root + os.sep) else shown
    new, row = list(lines), "review: design review %s, ACCEPT (%s)" % (day, shown)
    for n, text in [(b - 1, "* Status: accepted") for b in bullets] + [(n, "updated: " + day) for n in keys["updated"]]:
        new[n] = text
    new[keys["status"][0]] = "status: accepted" + ("" if keys["review"] else "\n" + row)  # a new review: line follows it
    for n in keys["review"]:
        new[n] = row
    write(path, "\n".join(new), mode)
    return "%s accepted as %s; ADRs/INDEX.md was not changed" % (os.path.basename(path), number)


def main(argv):
    try:
        if len(argv) != 2:
            raise Stop(2, "usage: adr_accept.py ADR_FILE REPLY")
        print(accept(*argv))
        return 0
    except Stop as stop:
        code, message = stop.args
    except (OSError, ValueError) as error:  # a file that cannot be read or decoded (a UnicodeDecodeError is one)
        code, message = 2, error
    print("adr_accept.py: %s" % message, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
