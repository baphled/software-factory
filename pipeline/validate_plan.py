"""Check a plan file: validate_plan.py PLAN. Exit 0 if its layout is the one the gate reads, else exit 1 with one line
on stderr.

PLAN, PACKET and SECTION are None here, so this source names no project and, run as it is, refuses everything ("not
installed"). The installer writes them into the installed copy from the policy's `plan` table, exactly so:
PLAN is the inner text of the FIRST CAPTURE GROUP of `plan.id`, PACKET the inner text of the first capture group of
`plan.heading` (neither carries the policy's inline flags such as `(?m)`: they are bare patterns), and SECTION is
`plan.section` verbatim. Copying `plan.id` or `plan.heading` whole breaks: the flags land mid-pattern. The signer
reads PLAN, PACKET and `unfenced`; `packets(text)` is for the tools that read the packet blocks.

Checked: front matter (`id` matching PLAN, `revision: rN`, `status`); SECTION found once; at least one
`### <ID> — <title>` heading inside it and none outside; unique ids; no heading inside a code fence; exactly one json
block per packet, with the five keys, each a list of at most 32 strings; `depends_on` naming earlier ids only.
A `### <ID> — ` line is a heading wherever it is (the gate's reading); an empty or space-led title is refused, and so
is any `\r`, which the gate's line patterns cannot read. Lines split on `\n` only, as the gate's `^` does.
Standard library only.
"""
import json
import re
import sys

PLAN = None
PACKET = None
SECTION = None

KEYS = ("allowed_paths", "protected_paths", "deliverables_new", "watched", "depends_on")
LIST_MAX = 32
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _fences(lines, base=0):
    """(first, last, info) of each fenced block, by line index; an unclosed fence is a ValueError. BASE is the
    file line index of LINES[0], for the error."""
    found, opened = [], None
    for number, line in enumerate(lines):
        match = FENCE.match(line)
        if opened is None and match and not (match[1][0] == "`" and "`" in match[2]):
            opened = (number, match[1], match[2].strip())
        elif opened and match and match[1][0] == opened[1][0] and len(match[1]) >= len(opened[1]) \
                and not match[2].strip():
            found.append((opened[0], number, opened[2]))
            opened = None
    if opened:
        raise ValueError("line {0}: code fence never closed".format(base + opened[0] + 1))
    return found


def unfenced(lines):
    """LINES with every line of a fenced block, markers included, blanked: the same length, so indexes hold."""
    kept = list(lines)
    for first, last, _ in _fences(kept):
        kept[first:last + 1] = [""] * (last - first + 1)
    return kept


def _section_lines(text):
    """The (first, last) line indexes of the SECTION match, refused unless it is found once."""
    found = list(re.finditer(SECTION, text))
    if len(found) != 1:
        raise ValueError("the packet section is found {0} times, not once".format(len(found)))
    first = text.count("\n", 0, found[0].start())
    return first, first + found[0][0].count("\n")


def _block(name, body, lines):
    """The decoded json block of one packet's BODY (line indexes into LINES)."""
    blocks = [fence for fence in _fences(lines[body[0]:body[1]], body[0]) if fence[2] == "json"]
    if len(blocks) != 1:
        raise ValueError("packet {0} has {1} json blocks, not one".format(name, len(blocks)))
    start = body[0] + blocks[0][0] + 1
    try:
        block = json.loads("\n".join(lines[start:body[0] + blocks[0][1]]))
    except ValueError as error:
        raise ValueError("packet {0} json block: {1}".format(name, error)) from None
    except RecursionError:
        raise ValueError("packet {0} json block: nested too deeply".format(name)) from None
    if not isinstance(block, dict) or set(block) != set(KEYS):
        raise ValueError("packet {0} block keys are not exactly {1}".format(name, ", ".join(KEYS)))
    for key in KEYS:
        value = block[key]
        if not (isinstance(value, list) and len(value) <= LIST_MAX and all(isinstance(item, str) for item in value)):
            raise ValueError("packet {0} {1} is not a list of at most {2} strings".format(name, key, LIST_MAX))
    return block


def packets(text):
    """[(id, title, block)] of the plan's packets in order; a layout the gate would read otherwise is a ValueError."""
    if None in (PLAN, PACKET, SECTION):
        raise ValueError("not installed: the plan, packet and section patterns are unset")
    if "\r" in text:
        raise ValueError("line {0}: carriage return, which the gate's line patterns cannot read".format(
            text.count("\n", 0, text.index("\r")) + 1))
    lines = text.split("\n")
    plain = unfenced(lines)
    first, last = _section_lines(text)
    heading = re.compile(r"### (" + PACKET + r") — (.*)")
    marks = []
    for number, (raw, line) in enumerate(zip(lines, plain)):
        match = heading.match(line)
        if heading.match(raw) and not line:
            raise ValueError("line {0}: a packet heading inside a code fence".format(number + 1))
        if match and (not match[2] or match[2][0].isspace()):
            raise ValueError("line {0}: packet {1} has an empty or space-led title".format(number + 1, match[1]))
        if match and not first <= number <= last:
            raise ValueError("line {0}: packet {1} is outside the packet section".format(number + 1, match[1]))
        if match:
            marks.append((number, match[1], match[2]))
    if not marks:
        raise ValueError("the packet section holds no packet heading")
    found = []
    for index, (number, name, title) in enumerate(marks):
        end = next((i for i in range(number + 1, last + 1) if plain[i].startswith(("## ", "### "))), last + 1)
        if name in [item[0] for item in found]:
            raise ValueError("packet id {0} is used twice".format(name))
        found.append((name, title, _block(name, (number + 1, end), lines)))
    return found


def check(text):
    """Refuse (ValueError) a plan whose layout, front matter or packet blocks are wrong."""
    packets_found = packets(text)
    lines = text.split("\n")
    front = lines[1:lines.index("---", 1)] if lines[:1] == ["---"] and "---" in lines[1:] else None
    if front is None:
        raise ValueError("no front matter")
    fields = {}
    for line in front:
        if ": " in line:
            fields.setdefault(*line.split(": ", 1))
    if not re.fullmatch(PLAN, fields.get("id", "")):
        raise ValueError("front-matter id does not match the plan id pattern")
    if not re.fullmatch(r"r[0-9]+", fields.get("revision", "")):
        raise ValueError("front-matter revision is not rN")
    if not fields.get("status"):
        raise ValueError("front-matter status is missing")
    earlier = []
    for name, _, block in packets_found:
        for dependency in block["depends_on"]:
            if dependency not in earlier:
                raise ValueError("packet {0} depends on {1}, which is not an earlier packet".format(name, dependency))
        earlier.append(name)


def main(argv):
    """Exit status of the command: 0 for a valid plan, 1 with one stderr line otherwise."""
    try:
        if len(argv) != 2:
            raise ValueError("usage: validate_plan.py PLAN")
        with open(argv[1], "rb") as handle:
            check(handle.read().decode("utf-8"))
    except (OSError, ValueError, re.error) as error:
        sys.stderr.write("validate_plan: " + " ".join(str(error).split()) + "\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
