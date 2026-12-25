#!/usr/bin/env python3
"""review_weighs.py: a review weighs each path of its scope in a WEAKENS/STRENGTHENS: section, or it is refused.

  review_weighs.py --plan FILE... [--packet FILE... | --path [P...]] (--session SID | --newest SID | --text FILE)

Run by approve.sh once per run, after review_turns.py and before the first signature, with every slug's plan and
record. The header is the first line that is `WEAKENS/STRENGTHENS:` alone; the items are the `- ` lines after it,
each `- <path>: <word>: <what>; checked: <what was read or run>[; reason: <why>]` (backticks round the path are
dropped; the word is weakens, strengthens, both or neither). The scope is the `--path` list, else the union of the
`--packet` records' `allowed_paths`, else every json block's of the plans, each path once; an empty scope asks for
the header alone. A plan created before 2026-12-26 passes by the cut, and nothing else is read. `--session` reads the
session's last assistant message, `--newest` the newest one holding the header. Exit 0, one line on stdout:
`review-weighs: <N> path(s) weighed`, or the cut line. Exit 1, one line on stderr, the first fault: no section; an
item unreadable, outside the scope, weighed twice, of an unknown word, with an empty `checked:` or no reason for a
weakening (the items from the top); the first scope path not weighed; for `--newest`, no message holding the header.
Exit 2, one line: no `--plan`; `--packet` with `--path`; not one of the three sources; a `created:` missing or no
date; a plan, record or block unreadable or no JSON; a session that cannot be read. The check judges form, not
truth; it writes nothing, starts no process and prints no name raw. Standard library only. In this process,
`judge(text, paths, plans)` returns the line or raises Refused or Cannot; `scope(plan_text)` gives a plan's paths.
"""
import argparse
import importlib.util
import json
import os
import re
import sys
from datetime import date

observation = importlib.util.module_from_spec(importlib.util.spec_from_file_location(  # the session store's reader, loaded by path
    "session_observation", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "signers", "session_observation.py")))
observation.__spec__.loader.exec_module(observation)  # signers/ is not edited
HEADER, WORDS, WEAKENING = "WEAKENS/STRENGTHENS:", ("weakens", "strengthens", "both", "neither"), ("weakens", "both")
CUT = date(2026, 12, 26)  # a plan created before this day passes; the day is the factory's transition
PASS, REFUSED, CANNOT = "review-weighs: ", "review-weighs refused: ", "review-weighs cannot judge: "
CUT_LINE = PASS + "every plan was created before the cut of %s: nothing else is read" % CUT.isoformat()
CREATED = re.compile(r"\A---\r?\n(?:(?!---)[^\n]*\n)*?created: *([^\s]+)")  # the front matter's `created: ` value
shown = lambda text: "".join(char if " " <= char <= "~" else "\\u%04x" % ord(char) for char in str(text))  # noqa: E731 no name raw


class Refused(ValueError):
    """Exit 1: the review does not weigh every path; the message is the line and names what would be signed unweighed."""


class Cannot(ValueError):
    """Exit 2: the check cannot judge; the message is the line."""


def items(text):
    """The section's items, each (path, word, checked, reason), in order; Refused when TEXT holds no header, and at
    the first unreadable item reached (no `: ` after its path, or no word before `: `)."""
    lines = text.splitlines()
    if HEADER not in lines:
        raise Refused(REFUSED + "the review holds no %s section" % HEADER)
    for line in lines[lines.index(HEADER) + 1:]:
        if not line.startswith("- "):
            return
        path, colon, rest = line[2:].strip().partition(": ")
        word, colon2, _ = rest.split("; ")[0].partition(": ")
        if not (colon and colon2 and word.strip()):
            raise Refused(REFUSED + "%s: the item is unreadable" % shown(path.strip("`")))
        parts = dict((key.strip(), value.strip()) for key, _, value in (part.partition(":") for part in rest.split("; ")[1:]))
        yield path.strip("`"), word.strip(), parts.get("checked", ""), parts.get("reason", "")


def scope(plan_text, whole=False, what="a json block of the plan"):
    """A plan's paths: the `allowed_paths` of every json block of PLAN_TEXT (of the whole text, a record's, when
    WHOLE), each once, in order; a block or record holding none adds none; Cannot when it is no JSON."""
    try:
        return list(dict.fromkeys(path for block in ([plan_text] if whole else re.findall(r"(?ms)^```json[ \t]*\n(.*?)^```", plan_text))
                                  for path in (json.loads(block).get("allowed_paths") or []) + []))
    except (ValueError, AttributeError, TypeError):
        raise Cannot(CANNOT + "%s is no JSON holding allowed_paths" % shown(what)) from None


def cut(plans):
    """True when every plan text was created before the cut, else False; Cannot when no plan is given, or a
    front-matter `created:` is missing or no date (read as the validator reads it: its `created: ` line)."""
    if not plans:
        raise Cannot(CANNOT + "no plan is given")
    dates = []
    for plan_text in plans:
        found = CREATED.search(plan_text)
        try:
            dates.append(date.fromisoformat(found[1]) < CUT)  # no created: in the front matter: no date
        except (TypeError, ValueError):
            raise Cannot(CANNOT + "a plan's front matter holds no created: date") from None
    return all(dates)


def judge(text, paths, plans):
    """The pass line, or the cut line when every plan text of PLANS was created before the cut; Refused or Cannot
    (the message is the line). PATHS is the scope: each of its paths weighed once, each item inside it and well."""
    if cut(plans):
        return CUT_LINE
    seen = []
    for path, word, checked, reason in items(text):
        for fault, line in ((path not in paths, "it is outside the scope"), (path in seen, "it is weighed twice"),
                            (word not in WORDS, shown(word) + " is no known word"), (not checked, "its checked: part is empty"),
                            (reason.lower() == "none" or not reason and word in WEAKENING, "a weakening with no stated reason blocks the verdict")):
            if fault:
                raise Refused(REFUSED + "%s: %s" % (shown(path), line))
        seen.append(path)
    for path in paths:
        if path not in seen:
            raise Refused(REFUSED + "%s: it is not weighed" % shown(path))
    return PASS + "%d path(s) weighed" % len(paths)


def read(path, what):
    """The file's text as UTF-8; Cannot when WHAT is missing, is no regular file or cannot be read (never opened blind)."""
    if not os.path.isfile(path):
        raise Cannot(CANNOT + "%s is missing or no regular file" % shown(what))
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except (OSError, ValueError):
        raise Cannot(CANNOT + "%s cannot be read" % shown(what)) from None


def session_text(session, newest):
    """The last assistant message of the Pi session, or (NEWEST) the newest one holding the header; Refused when
    none holds it; Cannot when the session cannot be read (an id of no known shape is never globbed)."""
    try:
        if not newest:
            return observation.last_assistant_text(session)
        if observation._store_for(session) != "pi":
            raise ValueError("not a persisted Pi session")
        entries = observation._pi_entries(session)
    except ValueError as error:
        raise Cannot(CANNOT + "the session cannot be read: %s" % shown(" ".join(str(error).split()))) from None
    for entry in reversed(entries):
        content = entry.get("message", {}).get("content") if isinstance(entry, dict) and isinstance(entry.get("message"), dict) and entry["message"].get("role") == "assistant" else None
        text = content if isinstance(content, str) else "\n".join(block.get("text") for block in content or []
                                                                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str))
        if HEADER in text.splitlines():
            return text
    raise Refused(REFUSED + "no assistant message holds the %s header" % HEADER)


def main(argv):
    """Exit status: 0 weighed or before the cut, 1 refused, 2 cannot judge or usage."""
    parser = argparse.ArgumentParser(prog="review_weighs.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    for flag, options in (("--plan", {"action": "append"}), ("--packet", {"action": "append", "default": []}), ("--path", {"nargs": "*"}),
                          ("--session", {}), ("--newest", {}), ("--text", {})):
        parser.add_argument(flag, **options)  # --path given with no path is an empty scope, as an empty diff gives (None: not given)
    try:
        args = parser.parse_args(argv)
        if not args.plan or (args.packet and args.path is not None) or sum(s is not None for s in (args.session, args.newest, args.text)) != 1:
            raise Cannot(CANNOT + ("--plan is required" if not args.plan else "--packet with --path" if args.packet else "exactly one of --session, --newest and --text is required"))
        plans = [read(path, path) for path in args.plan]
        if cut(plans):
            print(CUT_LINE)
            return 0
        paths = args.path if args.path is not None else [path for source in args.packet or plans for path in
                 (scope(read(source, source), True, source) if args.packet else scope(source))]
        text = read(args.text, args.text) if args.text else session_text(args.session or args.newest, args.newest)
        print(judge(text, list(dict.fromkeys(paths)), plans))
    except (Refused, Cannot) as error:
        sys.stderr.write(shown(" ".join(str(error).split())) + "\n")
        return 1 if isinstance(error, Refused) else 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
