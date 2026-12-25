"""The method check of the plan lint: check(text, method, grammar) returns the `plan_method: ` fault lines of a plan.

plan_lint.py calls it last, and only once the validator has given no fault. METHOD is the profile's `[method]` table
and GRAMMAR the lint's plan, packet and section patterns. With no method named the result is no line. The rule holds
for a plan that declares a pitch (a `### Pitch` heading outside a code fence) or whose `created` date is on or after
`applies_from`; then, in this order: a missing pitch section, each missing pitch field in the profile's order, more
packets than `packets_max`, and each packet whose Budget line states more added and deleted lines than `lines_max`.
The pitch lines come only while `pitch_fields` is not empty (the default is empty): with no field named the pitch part
is skipped whole, and the caps follow. A field is a `- **Field.** text` line under the heading; a field line with
no text counts as missing, and fields are compared as text, never as patterns. The figure is the first run of 1 to 9
digits directly before ` added and deleted lines`; a Budget line that states none says so. A cap of 0 is no cap.

The check reads no file, runs no git, keeps no state between calls and raises on no plan text: one the validator
refuses (a fence never closed, no packet section found once) gives no line here, as the validator's line comes first.
It never calls validate_plan.packets. Standard library only.
"""
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in (os.path.dirname(HERE), HERE):
    sys.path.insert(0, folder)

import validate_plan  # noqa: E402

PITCH = re.compile(r" {0,3}### Pitch *")
HEADING = re.compile(r" {0,3}#{1,6} ")
LINE = re.compile(r"- \*\*(.+?)\.\*\*(?: (.*))?")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
BUDGET = "- **Budget:** "
FIGURE = re.compile(r"(?<![0-9])[0-9]{1,9}(?= added and deleted lines)")


def day(value):
    """VALUE as a date when it is written YYYY-MM-DD; None when it cannot be read."""
    try:
        return date.fromisoformat(value) if isinstance(value, str) and DAY.fullmatch(value) else None
    except ValueError:
        return None


def created(lines):
    """The front matter's `created` value; None with no front matter or no such line."""
    if lines[:1] != ["---"] or "---" not in lines[1:]:
        return None
    return next((line[9:] for line in lines[1:lines.index("---", 1)] if line.startswith("created: ")), None)


def pitch(plain):
    """{field: text} under the first `### Pitch` heading, to the next heading; None when the plan declares no pitch."""
    start = next((n for n, line in enumerate(plain) if PITCH.fullmatch(line)), None)
    if start is None:
        return None
    end = next((n for n in range(start + 1, len(plain)) if HEADING.match(plain[n])), len(plain))
    return {match[1]: match[2] or "" for match in map(LINE.fullmatch, plain[start + 1:end]) if match}


def packets(plain, text, method, grammar):
    """The count line, then one line per packet of the section over the line cap; no line from a cap of 0."""
    sections = list(re.finditer(grammar[2], text))
    if len(sections) != 1:
        return []
    first = text.count("\n", 0, sections[0].start())
    last = first + sections[0][0].count("\n")
    heading = re.compile(r"### (" + grammar[1] + r") — (.*)")
    marks = [n for n in range(first, last + 1) if heading.match(plain[n])]
    count, cap = len(marks), method["packets_max"]
    faults = ["plan_method: the plan holds %d packets; packets_max allows %d" % (count, cap)] \
        if cap and count > cap else []
    if not method["lines_max"]:
        return faults
    for n in marks:
        end = next((i for i in range(n + 1, last + 1) if plain[i].startswith(("## ", "### "))), last + 1)
        stated = next((FIGURE.search(plain[i]) for i in range(n + 1, end) if plain[i].startswith(BUDGET)), None)
        name = heading.match(plain[n])[1]
        if stated is None:
            faults.append("plan_method: packet %s: its Budget line states no figure of added and deleted lines" % name)
        elif int(stated[0]) > method["lines_max"]:
            faults.append("plan_method: packet %s states %s added and deleted lines; lines_max allows %d"
                          % (name, stated[0], method["lines_max"]))
    return faults


def check(text, method, grammar):
    """The `plan_method: ` fault lines of TEXT under the profile's METHOD table and GRAMMAR (PLAN, PACKET, SECTION)."""
    if not method["name"]:
        return []
    lines = text.split("\n")
    try:
        plain = validate_plan.unfenced(lines)
    except ValueError:  # the validator's line comes first
        return []
    found = pitch(plain)
    if found is None:
        since, made = day(method["applies_from"]), day(created(lines))
        if since is None or made is None or made < since:
            return []
        if not method["pitch_fields"]:  # no field named: no section line; the caps follow
            return packets(plain, text, method, grammar)
        faults = ["plan_method: the %s method holds the plan to a Pitch section, and the plan declares none"
                  % method["name"]]
    else:
        faults = ["plan_method: the Pitch lacks the %s field" % field
                  for field in method["pitch_fields"] if not found.get(field, "").strip()]
    return faults + packets(plain, text, method, grammar)
