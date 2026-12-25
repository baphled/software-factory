#!/usr/bin/env python3
"""owner_inbox.py [list]: print, for each line of the owner's inbox page that is not yet done, the intake.py
command an agent runs. Run in a worktree. Read only: it runs no command of its own and writes no file, the page
included; nothing is added or bet until an agent runs a printed command.
Page. `owner-inbox.md` in the intake folder, `Intake` beside the plans folder. Its front matter, a `---` block
closed from line 1, is skipped; a first line `---` that never closes is one fault, on line 1.
Grammar. After its trailing spaces are dropped, a line that starts `- add:` must be `- add: KIND: TITLE`, KIND and
TITLE by intake.py, the title with at least one of its words; a line that starts `- bet:` must be `- bet: ID ROUTE`,
two parts split on one space, ID and ROUTE by intake.py. Any other line is not read, so later verbs can be added.
Done, from the intake items. An add line is done when an item holds its title under its kind; the title under
another kind only is a fault. A bet line is done when its item is bet with that route; bet with another route is a
fault, never a re-bet; awaiting a bet, or bet with no route, it waits; an unknown id is a fault. Two lines of one
title, or of one id: the same words print once; other words are a fault on the later line.
Output. `run: python3 -I pipeline/intake.py add KIND TITLE` or `run: python3 -I pipeline/intake.py bet ID ROUTE` per
waiting line, in page order, the title quoted by shlex.quote; `inbox: nothing waiting` when none waits or there is
no page.
Exits. 0 printed. 1 a fault: one stderr line per fault, `owner_inbox: line N: <why>`, in page order, nothing on
stdout. 2 cannot run, one stderr line, nothing on stdout: usage, a profile that cannot load, a missing plans
folder, a malformed item file (named), a page that cannot be read or is not UTF-8."""
import os
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # pipeline/: the profile loader
sys.dont_write_bytecode = True  # a read leaves no bytecode cache

import intake  # noqa: E402
from plan_list import UNSAFE  # noqa: E402

USAGE = "usage: owner_inbox.py [list]"
PAGE = "owner-inbox.md"  # beside the plans folder; no item id, so intake.items never reads it
RUN = "run: python3 -I pipeline/intake.py "
NOTHING = "inbox: nothing waiting"


def tidy(text):  # a page's words on a fault line cannot move the terminal
    return UNSAFE.sub(" ", text)


def body(lines):
    """The (number, text) lines past a front matter block closed from line 1, and line 1's fault when none closes."""
    if lines[:1] != ["---"]:
        return list(enumerate(lines, 1)), []
    close = [n for n, line in enumerate(lines) if n and line == "---"]
    if not close:
        return [], [(1, "the front matter never closes")]
    return list(enumerate(lines[close[0] + 1:], close[0] + 2)), []


def parse(text):
    """A read line's (verb, key, parts); ("fault", None, why) for one off the grammar, its first defect; else None."""
    text = text.rstrip(" ")
    verb = "add" if text.startswith("- add:") else "bet" if text.startswith("- bet:") else None
    if verb is None:  # every other line is not read
        return None
    rest = text[7:] if text[6:7] == " " else ""  # one space after the colon
    parts = rest.split(": ", 1) if verb == "add" else rest.split(" ")
    if len(parts) != 2 or not all(parts):
        return "fault", None, 'not "- %s: %s"' % (verb, "KIND: TITLE" if verb == "add" else "ID ROUTE")
    first, second = parts
    if verb == "add":
        if first not in intake.KINDS:
            return "fault", None, "kind %s is not one of %s" % (first, ", ".join(intake.KINDS))
        if not intake.TITLE.fullmatch(second) or not intake.words(second):
            return "fault", None, "title off the grammar, or no word"
        return "add", second, (first, second)
    if not intake.ID.fullmatch(first):
        return "fault", None, "id %s is off the id grammar" % first
    if second not in intake.NEXT:
        return "fault", None, "route %s is not one of %s" % (second, ", ".join(intake.NEXT))
    return "bet", first, (first, second)


def state(verb, parts, found):
    """(run line, None) when the line waits, (None, None) when it is done, (None, why) at odds with the items."""
    if verb == "add":
        kind, title = parts
        theirs = [item["kind"] for item in found.values() if item["title"] == title]
        if theirs and kind not in theirs:  # held under another kind only
            return None, "the item titled %s is a %s, not a %s" % (title, theirs[0], kind)
        return (None, None) if theirs else (RUN + "add %s %s" % (kind, shlex.quote(title)), None)
    ident, route = parts
    item = found.get(ident)
    if item is None:
        return None, "no item %s" % ident
    if item["status"] == "bet" and item.get("route"):  # another route is a fault, never a re-bet
        if item["route"] == route:
            return None, None
        return None, "%s is bet as %s, not %s" % (ident, item["route"], route)
    return RUN + "bet %s %s" % (ident, route), None  # awaiting a bet, or bet with no route: waiting


def main(argv):
    try:
        if argv[1:] not in ([], ["list"]):
            raise intake.CannotRun(USAGE)
        folder = intake.folders()[2]
        found = intake.items(folder)  # before the page: a malformed item is exit 2 with no page too
        try:
            with open(os.path.join(folder, PAGE), encoding="utf-8") as handle:
                lines = handle.read().split("\n")
        except FileNotFoundError:  # no page: nothing waits
            lines = []
        rows, faults, seen, runs = *body(lines), {}, []
        for number, line in rows:
            verb, key, parts = parse(line) or (None, None, None)
            if verb == "fault":
                faults.append((number, parts))
            elif verb:
                first = seen.setdefault(key, (number, parts))
                if first[1] != parts:  # the same title or id in other words
                    faults.append((number, "conflicts with line %d" % first[0]))
                elif first[0] == number:  # a repeat in the same words prints once
                    run, why = state(verb, parts, found)
                    if why:
                        faults.append((number, why))
                    elif run:
                        runs.append(run)
    except (intake.CannotRun, intake.profile.Refusal, OSError, UnicodeDecodeError) as error:
        code, out, lines = 2, sys.stderr, ["owner_inbox: " + " ".join(tidy(str(error)).split())]
    else:
        code, out = (1, sys.stderr) if faults else (0, sys.stdout)
        lines = [tidy("owner_inbox: line %d: %s" % fault) for fault in faults] if faults else runs or [NOTHING]
    out.write("".join(line + "\n" for line in lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
