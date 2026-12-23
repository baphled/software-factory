#!/usr/bin/env python3
"""plan_installed.py: a packet's plan file is the newest installed revision of its plan, or nothing starts.

  plan_installed.py --plans DIR --index INDEX --validator VALIDATOR --plan NAME --sha256 HEX

The index is DIR/INDEX, the profile's `evidence.plan_index`, read through `plan_rows.pins`, the one reader of its pin table, so no second pattern exists here; VALIDATOR is the profile's `evidence.plan_validator`, the row an install writes first.
A plan file is `<plan>-rN-<label>.md`: the plan part is the text before the first `-r`, digits, `-`, N is compared as a number, and two names with one plan part are revisions of one plan, whatever follows N; a name with no such part is a plan of its own: its row is its newest installed revision.
The check holds no file name and no plan prefix; it lists no folder, starts no process and writes nothing: it reads the index and DIR/NAME alone.

Exit 0: `installed: NAME` on stdout: the pin table holds exactly one row of NAME with HEX, the file DIR/NAME has those bytes now, and no row holds a later revision of the same plan.
Exit 1, one line on stderr, `not installed: <fault>; ...`, for one of six faults: no row for NAME; two rows for NAME, whatever their digests; a row with another sha256, both digests printed;
the file's bytes differ from its row, or the file is missing or no regular file; NAME is INDEX or VALIDATOR; a row holds a later revision of the same plan. Two names with the same revision of one plan are each judged by their own row.
The line ends with the newest installed revision of that plan, its name and sha256, or with `no revision of this plan is installed`.
Exit 2, one line: the check cannot judge. The index is missing, is a symbolic link or no regular file, or holds no pin table `pins` reads whole; `plan_rows.py` cannot be imported from beside the checks folder; or an argument is refused before any file is opened:
NAME is empty, holds a slash or `..` or starts with a dash, or HEX is not 64 lower-case hex digits. INDEX and VALIDATOR are not judged again: the profile's loader has judged both, and each caller passes the loader's values.
A name or a row is printed with every character outside printable ASCII escaped, so nothing of the index reaches a terminal as a command. Standard library only.
For a caller in this process: `check(plans, index, validator, name, digest)` returns on exit 0 and raises Refused (exit 1) or Cannot (exit 2), both ValueError, with the line.
"""
import argparse
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # pipeline/: plan_rows, under `python3 -I` as under new_packet.py

NAME = re.compile(r"(.+?)-r([0-9]+)-(.+)")  # <plan>-rN-<label>.md: the first `-r`, digits, `-` ends the plan part
HEX = re.compile(r"[0-9a-f]{64}")


class Refused(ValueError):
    """Exit 1: the plan is not the newest installed revision of its plan; the line names what is."""


class Cannot(ValueError):
    """Exit 2: the check cannot judge."""


def shown(text):
    """TEXT with every character outside printable ASCII escaped: a row or a name is never run, never printed raw."""
    return "".join(char if " " <= char <= "~" else "\\u%04x" % ord(char) for char in text)


def revision(name):
    """(plan part, N) of a plan file's name, or None when the name has no revision part."""
    found = NAME.fullmatch(name)
    return (found[1], int(found[2])) if found else None


def matches(plans, name, sha):
    """True when DIR/NAME is a regular file whose bytes have SHA; one that is missing or cannot be read is no match."""
    path = os.path.join(plans, name)
    if not os.path.isfile(path):  # never opened blind: a pipe in its place would block the read
        return False
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest() == sha
    except OSError:
        return False


def check(plans, index, validator, name, digest):
    """The one rule, for the command and for new_packet.py: Refused, Cannot, or a return on `installed: NAME`."""
    if not name or "/" in name or ".." in name or name.startswith("-"):
        raise Cannot("plan_installed cannot judge: --plan is empty, holds a slash or `..`, or starts with a dash")
    if not HEX.fullmatch(digest):
        raise Cannot("plan_installed cannot judge: --sha256 is not 64 lower-case hex digits")
    try:
        import plan_rows  # beside the checks folder: the one reader of the pin table
    except (ImportError, SyntaxError) as error:
        raise Cannot("plan_installed cannot judge: plan_rows.py cannot be imported from beside the checks folder (%s)" % error) from None
    path = os.path.join(plans, index)
    if os.path.islink(path) or (os.path.exists(path) and not os.path.isfile(path)):  # never opened blind: a pipe would block
        raise Cannot("plan_installed cannot judge: %s is a symbolic link or no regular file" % index)
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8", "replace")
    except OSError as error:
        raise Cannot("plan_installed cannot judge: %s cannot be read: %s" % (index, error.strerror or error)) from None
    try:
        rows = plan_rows.pins(text)
    except ValueError as error:
        raise Cannot("plan_installed cannot judge: %s holds %s" % (index, error)) from None
    own = [sha for row, sha in rows if row == name]
    plan = revision(name) or (name, 0)  # a name with no revision part is a plan of its own, at revision 0
    found = [(part[1], row, sha) for row, sha in rows for part in (revision(row) or (row, 0),) if part[0] == plan[0]]
    newest = max(found, key=lambda item: item[0]) if found else None
    if name in (index, validator):
        fault = "%s is the %s" % (name, "index" if name == index else "validator")
    elif not own:
        fault = "%s has no row in the pin table" % name
    elif len(own) > 1:
        fault = "%s has %d rows in the pin table" % (name, len(own))
    elif own[0] != digest:
        fault = "the row of %s holds %s, not %s" % (name, own[0], digest)
    elif not matches(plans, name, own[0]):
        fault = "%s is missing from the plans folder, unreadable, or its bytes differ from its row %s" % (name, own[0])
    elif newest and newest[0] > plan[1]:
        fault = "a later revision of this plan is installed"
    else:
        return
    tail = ("the newest installed revision of this plan is %s (%s)" % newest[1:] if newest
            else "no revision of this plan is installed")
    raise Refused(shown("not installed: %s; %s" % (fault, tail)))


def main(argv):
    """Exit status: 0 installed, 1 not installed, 2 cannot judge or usage."""
    parser = argparse.ArgumentParser(prog="plan_installed.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    for flag in ("--plans", "--index", "--validator", "--plan", "--sha256"):
        parser.add_argument(flag, required=True)
    args = parser.parse_args(argv)
    try:
        check(args.plans, args.index, args.validator, args.plan, args.sha256)
    except (Refused, Cannot) as error:
        sys.stderr.write(" ".join(str(error).split()) + "\n")
        return 1 if isinstance(error, Refused) else 2
    print("installed: " + shown(args.plan))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
