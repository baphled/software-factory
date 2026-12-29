"""design_verdict.py: does one saved design-review reply (`W/SLUG-design.out`, its `.session` and any `.exit`, as
`pi-review.sh --turn` saves them) say ACCEPT for one ADR?

`accepted(reply, key)` returns the UTC day (YYYY-MM-DD) of the `.session` when the turn finished and its last line
for KEY is ACCEPT. A line is for KEY when, leading spaces, `*`, `#` and `>` dropped, it starts `KEY:`; it is ACCEPT
when the text after the colon, leading spaces and `*` dropped, starts `ACCEPT` and what follows, `*` and spaces
dropped, is empty or starts `(`. Any other answer raises `Refused` with one line; a file that cannot be read or
decoded raises `ValueError`. It starts no process and writes nothing. A `.session` is not looked up."""
import datetime
import os
import re
import stat


class Refused(Exception):
    """The reply does not count, or does not say ACCEPT for KEY; the message is one line."""


def _stat(path, what, need=True):
    """The lstat of PATH when it is a regular file, None when absent and not NEEDed; else Refused (a link too)."""
    try:
        seen = os.lstat(path)
    except FileNotFoundError:
        if need:
            raise Refused("%s %s is missing" % (what, path))
        return None
    except OSError as error:
        raise ValueError("%s: %s" % (path, error.strerror)) from error
    if not stat.S_ISREG(seen.st_mode):
        raise Refused("%s %s is not a regular file" % (what, path))
    return seen


def _read(path):
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except OSError as error:
        raise ValueError("%s: %s" % (path, error.strerror)) from error


def accepted(reply, key):
    """The UTC day of REPLY's `.session` when REPLY counts and its last line for KEY is ACCEPT; see the module."""
    if not key:
        raise ValueError("no key to look for")
    if not reply.endswith("-design.out") or reply.endswith("-plan-design.out"):
        raise Refused("%s is not a saved design review: its name ends -design.out and not -plan-design.out" % reply)
    base = reply[:-len(".out")]
    seen, session = _stat(reply, "reply"), _stat(base + ".session", "session")
    ended = _stat(base + ".exit", "exit", False)
    if any(one is not None and one.st_mtime_ns > session.st_mtime_ns for one in (seen, ended)):
        raise Refused("%s is newer than its .session: a stopped turn" % reply)
    text = _read(reply)
    if not re.fullmatch(r"[A-Za-z0-9-]+\n?", _read(base + ".session")):
        raise Refused("%s.session is not one line of letters, digits and -" % base)
    lines = [line.rstrip("\r").lstrip(" *#>") for line in text.split("\n")]
    lines = [line[len(key) + 1:].lstrip(" *") for line in lines if line.startswith(key + ":")]
    if not lines:
        raise Refused("%s has no line for %s" % (reply, key))
    tail = lines[-1][len("ACCEPT"):].strip(" *")
    if not lines[-1].startswith("ACCEPT") or (tail and not tail.startswith("(")):
        raise Refused("%s: the last line for %s reads %r, not ACCEPT" % (reply, key, lines[-1]))
    return datetime.datetime.fromtimestamp(session.st_mtime_ns // 10**9, datetime.timezone.utc).strftime("%Y-%m-%d")
