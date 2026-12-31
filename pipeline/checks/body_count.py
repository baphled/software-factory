#!/usr/bin/env python3
"""body_count.py: a pull request body must name no count of new or changed cases other than the checker's.

  body_count.py --file BODY --red N

N is the count `red_on_base.py --count` prints, the number of new or changed spec cases of the change; both options
are needed. N must be one or more ASCII digits, the whole value, with no upper bound, and it is checked before the
body is read, so a bad N gives its line whatever the body. The body is read as `pr_body.py` reads it: text, UTF-8,
its first 1 MiB. HTML comments are then removed in one pass, each `<!--` up to the first `-->` after it; an opener
with no closer after it ends the removal and the rest of the body stays.
A count is a run of ASCII digits (`[0-9]`, never `\\d`) with no word character, `.` or `,` just before it, then
whitespace, then `new or changed cases` in any case with whitespace between the words, and no word character after.
Counts are compared as digit strings with leading zeros dropped on both sides, never through `int`, so a count of
thousands of digits is a line and not a traceback; `05` after `5` is the same count. Every pattern is linear in the
body: a count cannot start inside a run of digits, and comments are found with `str.find`, not a lazy pattern.
This is a file of its own, not an option of `pr_body.py`, because stage 03's Inputs name `pr_body.py` and its bytes
count in that step. Standard library only; it reads no profile and no environment variable of its own (argparse reads
`COLUMNS` and, on Python 3.14, the colour variables, for its usage line only); it starts no process.

Exits: 0 and one `PASS:` line when no count but N is named; 1 and one stderr line `red: the body names M new or
changed cases, not N` for each other count, M as the body first wrote it, in order of first mention; 2 when an option
is missing (argparse's usage), N is not ASCII digits (`body_count: --red must be a count in ASCII digits`) or the body
cannot be read (`body_count: cannot read BODY: <why>`).
"""
import argparse
import re
import sys

MAX_BYTES = 1 << 20  # as pr_body.py: the first 1,048,576 characters, read in text mode
COUNT = re.compile(r"(?<![\w.,])([0-9]+)\s+new\s+or\s+changed\s+cases(?!\w)", re.I)


def uncommented(text):
    kept, at = [], 0
    while True:
        start = text.find("<!--", at)
        end = text.find("-->", start + 4) if start >= 0 else -1
        if end < 0:
            kept.append(text[at:])
            return "".join(kept)
        kept.append(text[at:start])
        at = end + 3


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(MAX_BYTES)
    except (OSError, ValueError) as error:
        print("body_count: cannot read %s: %s" % (path, getattr(error, "strerror", None) or error), file=sys.stderr)
        sys.exit(2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True)
    parser.add_argument("--red", required=True)
    args = parser.parse_args(argv)
    if not re.fullmatch("[0-9]+", args.red):
        print("body_count: --red must be a count in ASCII digits", file=sys.stderr)
        sys.exit(2)
    named = {}  # the value with leading zeros dropped -> the digits as the body first wrote them
    for digits in COUNT.findall(uncommented(read(args.file))):
        named.setdefault(digits.lstrip("0"), digits)
    lines = ["red: the body names %s new or changed cases, not %s" % (written, args.red)
             for value, written in named.items() if value != args.red.lstrip("0")]
    for line in lines:
        print(line, file=sys.stderr)
    if not lines:
        print("PASS: the body names no count of new or changed cases other than %s" % args.red)
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
