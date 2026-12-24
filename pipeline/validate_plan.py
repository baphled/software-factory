"""Check a plan file: validate_plan.py PLAN. Exit 0 if its layout is the one the gate reads, else exit 1 with one line
on stderr. `validate_plan.py --cut-applies PLAN` is the plan-review turn's question about the plan's age (below).
PLAN, PACKET and SECTION are None here, so this source names no project and, run as it is, refuses everything ("not
installed"). The installer writes them into the installed copy from the policy's `plan` table, exactly so:
PLAN is the inner text of the FIRST CAPTURE GROUP of `plan.id`, PACKET the inner text of the first capture group of
`plan.heading` (neither carries the policy's inline flags such as `(?m)`: they are bare patterns), and SECTION is
`plan.section` verbatim. Copying `plan.id` or `plan.heading` whole breaks: the flags land mid-pattern. The signer
reads PLAN, PACKET and `unfenced`; `packets(text)` is for the tools that read the packet blocks.

Checked: front matter (`id` matching PLAN, `revision: rN`, `status`); SECTION found once; at least one
`### <ID> — <title>` heading inside it and none outside; unique ids; no heading inside a code fence; exactly one json
block per packet, with the five keys, each a list of at most 32 strings; `depends_on` naming earlier ids only.
Then the structure of stages/00-plan-approval.md: the ten keys, one title, a summary of 1 to 40 lines, the twelve
sections (section 9 the same lines by pattern and by headings), the requirement rows, and each packet's opening text,
fifteen fields (five of them one line) and block. An item of `Requirements` or `Dependencies` is an id, or a plain name
with its id in a trailing bracket, `<name> (<id>)`; the id is judged as a bare id is. A name holds no comma.
A `### <ID> — ` line is a heading wherever it is (the gate's reading); an empty or space-led title is refused, and so
is any `\r`, which the gate's line patterns cannot read. Lines split on `\n` only, as the gate's `^` does.
A plan whose front-matter `created` is on or after TWO_LINES_FROM is a new plan: each of its packets of Kind
`implementation` holds `Edge cases:` in its Test oracle field and `Doc impact:` in its Contract and failure
behaviour field, outside a code span, and the refusal names the packet and the line. A plan created before that day,
and a packet of another Kind, are judged without the two lines. `validate_plan.py --cut-applies PLAN` answers `no`
when the plan's `created` is before TWO_LINES_FROM and `yes` from that day on, and exits 2 with one line when it
cannot be read; it reads the front matter alone.
AS_WRITTEN is empty in this source; the installer writes into the installed copy the sha256 of each plan named
with --as-written. check() stops after the kept checks, before the standard's, on a text whose UTF-8 bytes hash
to one of them. Standard library only.
"""
import datetime
import hashlib
import json
import re
import sys


def _date(value):
    """VALUE as a date; ValueError unless it is a real YYYY-MM-DD calendar date."""
    match = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", value)
    if not match:
        raise ValueError("not a YYYY-MM-DD date")
    return datetime.date(*map(int, match.groups()))


PLAN = None
PACKET = None
SECTION = None
AS_WRITTEN = ()
# The cut date, the day the two-line rule was shipped: a plan created this day or later states its edge cases and its
# doc impact (_packet). One YYYY-MM-DD string; a constant that is no date does not load.
TWO_LINES_FROM = _date("2026-12-24").isoformat()

KEYS = ("allowed_paths", "protected_paths", "deliverables_new", "watched", "depends_on")
LIST_MAX = 32
SCHEMA = "software-factory-plan-v2"
# The first characters a plain YAML scalar may not start with; "-", "?" and ":" only before a space.
RESERVED = ",[]{}#&*!|>%@`"
META = ["schema", "id", "revision", "status", "created", "author", "scope", "base", "supersedes", "adrs"]
SECTIONS = ["Objective", "Scope and exclusions", "Discovery and evidence", "Requirements", "Decisions and assumptions",
            "Architecture and contracts", "Quality and acceptance targets", "Dependencies and sequencing",
            "Delivery packets", "Verification and quality gates", "Risks and recovery", "Admission and closeout"]
FIELDS = ["Kind", "Readiness", "Outcome", "Owner", "Requirements", "Dependencies", "Inputs", "Allowed paths", "Steps",
          "Contract and failure behaviour", "Test oracle", "Required checks", "Evidence", "Budget", "Stop and rollback"]
ONE_LINE = ("Kind", "Readiness", "Requirements", "Dependencies", "Budget")
FIELD = re.compile(r"- \*\*([^*]+):\*\*(?: (.*))?")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
BRACKETED = re.compile(r"([^()]*) \(([^()]+)\)")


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


def _created(text):
    """The front matter's `created` of TEXT as a YYYY-MM-DD string, read alone: nothing else of the plan is judged. A
    ValueError when there is no front matter or no calendar date in its `created`."""
    lines = text.split("\n")
    front = lines[1:lines.index("---", 1)] if lines[:1] == ["---"] and "---" in lines[1:] else []
    value = next((line[len("created: "):] for line in front if line.startswith("created: ")), "")
    try:
        return _date(value).isoformat()
    except ValueError:
        raise ValueError("front-matter created is not a YYYY-MM-DD date") from None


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
    if hashlib.sha256(text.encode("utf-8")).hexdigest() in AS_WRITTEN:
        return
    standard(text, packets_found)


def _same(found, expected, where, noun):
    """Refuse FOUND unless it is EXPECTED, naming the first unknown, repeated, missing or misplaced name."""
    for name in found:
        if name not in expected:
            raise ValueError("{0}: unknown {1} {2}".format(where, noun, name))
        if found.count(name) > 1:
            raise ValueError("{0}: {1} {2} is repeated".format(where, noun, name))
    for name in expected:
        if name not in found:
            raise ValueError("{0}: {1} {2} is missing".format(where, noun, name))
    for have, want in zip(found, expected):
        if have != want:
            raise ValueError("{0}: {1}s are out of order: {2} is where {3} belongs".format(where, noun, have, want))


def _yaml(key, value):
    """Refuse VALUE unless it is a one-line YAML scalar: matched against patterns, never evaluated."""
    if value[0] in "\"'":
        quoted = r'"(?:[^"\\]|\\.)*"' if value[0] == '"' else r"'(?:[^']|'')*'"
        ok = re.fullmatch(quoted, value)
    else:
        ok = not (value[0] in RESERVED or re.match(r"[-?:] ", value) or ": " in value or " #" in value
                  or value.endswith(":"))
    if not ok:
        raise ValueError("front-matter {0} is not valid one-line YAML".format(key))


def _front(front):
    """Refuse front-matter LINES that are not the ten keys of META, in order, with the values the standard asks; the
    keys' values as a dict."""
    parsed = [re.fullmatch(r"([a-z]+): (\S.*)", line) for line in front]
    if None in parsed:
        raise ValueError("front matter line {0} is not 'key: value'".format(parsed.index(None) + 1))
    _same([item[1] for item in parsed], META, "front matter", "key")
    meta = {item[1]: item[2] for item in parsed}
    for ok, fault in ((meta["schema"] == SCHEMA, "schema is not " + SCHEMA),
                      (re.fullmatch(r"r[1-9][0-9]*", meta["revision"]), "revision {0} is not rN with N from 1 and no "
                       "leading zero".format(meta["revision"])),
                      (meta["status"] in ("draft", "review-candidate"), "status is not draft or review-candidate"),
                      (re.fullmatch(r"ADR-[0-9]{4}(, ADR-[0-9]{4})*|none", meta["adrs"]),
                       "adrs is not ADR-NNNN, ADR-NNNN or none")):
        if not ok:
            raise ValueError("front-matter " + fault)
    try:
        _date(meta["created"])
    except ValueError:
        raise ValueError("front-matter created is not a YYYY-MM-DD date") from None
    for key in ("author", "scope", "base", "supersedes"):
        if meta[key].lower() in ("tbd", "todo", "unknown"):
            raise ValueError("front-matter {0} is a placeholder".format(key))
    for key in META:
        _yaml(key, meta[key])
    return meta


def _headings(plain, plan_id, lines):
    """The line indexes of the twelve section headings; refuse a title, summary or heading list the standard denies."""
    want = ["## {0}. {1}".format(number, name) for number, name in enumerate(SECTIONS, 1)]
    found = [(number, line) for number, line in enumerate(plain) if line.startswith("## ")]
    for number, expected in enumerate(want):
        if number >= len(found):
            raise ValueError("section {0} is missing: {1}".format(number + 1, expected))
        if found[number][1] != expected:
            raise ValueError("line {0}: found '{1}' where '{2}' belongs".format(found[number][0] + 1, found[number][1],
                                                                              expected))
    if len(found) > len(want):
        raise ValueError("line {0}: '{1}' is a heading beyond the twelve sections".format(
            found[12][0] + 1, found[12][1]))
    titles = [number for number, line in enumerate(plain) if line.startswith("# ")]
    prefix = "# {0} \u2014 ".format(plan_id)
    if len(titles) != 1:
        raise ValueError("the plan has {0} titles, not one".format(len(titles)))
    if not lines[titles[0]].startswith(prefix) or lines[titles[0]] == prefix:
        raise ValueError("line {0}: the title is not '{1}<title>'".format(titles[0] + 1, prefix))
    summary = sum(1 for line in lines[titles[0] + 1:found[0][0]] if line.strip())
    if titles[0] > found[0][0] or not 1 <= summary <= 40:
        raise ValueError("the summary holds {0} lines between the title and section 1, not 1 to 40".format(summary))
    for number, (start, _) in enumerate(found):
        stop = found[number + 1][0] if number + 1 < len(found) else len(plain)
        if not any(line.strip() for line in plain[start + 1:stop]):
            raise ValueError("section {0} is empty".format(number + 1))
    return [number for number, _ in found]


def _id(item):
    """The id of one Requirements or Dependencies ITEM. An item is `<plain name> (<id>)` only when it ends in `)`, holds
    one ` (` whose name is not blank and has no bracket, and the bracket text has no bracket: the id is that text.
    Any other item, `(X1)` and `x (a (X1))` among them, is its own id, judged whole."""
    match = BRACKETED.fullmatch(item)
    return match[2] if match and match[1].strip() else item


def _packet(name, span, lines, plain, block, names, requirements, created):
    """Refuse packet NAME unless its text, fields and block are the standard's, the two-line rule included for a plan
    CREATED on or after TWO_LINES_FROM; the requirement ids it names."""
    where, (start, stop) = "packet " + name, span
    opening = next((n for n in range(start, stop) if lines[n].strip()), None)
    if opening is None or lines[opening].startswith("- **") or FENCE.match(lines[opening]):
        raise ValueError("{0} opens with a field or a fence, or holds no text, not a line of plain text".format(where))
    marks = [(n, FIELD.fullmatch(plain[n])) for n in range(start, stop) if FIELD.fullmatch(plain[n])]
    _same([item[1][1] for item in marks], FIELDS, where, "field")
    values = {item[1][1]: (item[1][2] or "").strip() for item in marks}
    for number, match in marks:
        if not values[match[1]]:
            raise ValueError("{0}: {1} has no text on its own line".format(where, match[1]))
        after = next((n for n in range(number + 1, stop) if lines[n].strip()), number)
        if match[1] in ONE_LINE and not lines[after].startswith("- **"):
            raise ValueError("line {0}: {1}: {2} is one line and runs on to this one".format(
                after + 1, where, match[1]))
        if values[match[1]].lower() in ("tbd", "todo", "n/a", "unknown", "none") and match[1] != "Dependencies":
            raise ValueError("{0}: {1} is a placeholder".format(where, match[1]))
    if values["Kind"] not in ("research", "decision", "implementation", "qualification"):
        raise ValueError("{0}: Kind {1} is not research, decision, implementation or qualification".format(
            where, values["Kind"]))
    if not re.fullmatch(r"(candidate|blocked): \S.*", values["Readiness"]):
        raise ValueError("{0}: Readiness is not 'candidate: ...' or 'blocked: ...'".format(where))
    if values["Kind"] == "implementation" and not re.search(r"`[^`]+`", values["Allowed paths"]):
        raise ValueError("{0}: Allowed paths names no path in backticks on its first line".format(where))
    refs = [_id(item) for item in values["Requirements"].split(", ")]
    for ref in refs:
        if ref not in requirements:
            raise ValueError("{0}: Requirements names {1}, which section 4 lacks".format(where, ref))
    dependencies = [] if values["Dependencies"] == "none" else [
        _id(item) for item in values["Dependencies"].split(", ")]
    for dependency in dependencies:
        if dependency in names[:names.index(name)]:
            continue
        if dependency in names:
            raise ValueError("{0}: Dependencies names {1}, which is not an earlier packet".format(where, dependency))
        if not re.fullmatch("(?:" + PLAN + ")/(?:" + PACKET + ")", dependency):
            raise ValueError("{0}: unknown dependency {1}".format(where, dependency))
    for dependency in block["depends_on"]:
        if dependency not in dependencies:
            raise ValueError("{0}: the block's depends_on names {1}, which Dependencies lacks".format(
                where, dependency))
    budget = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\u2013([0-9]+(?:\.[0-9]+)?) agent-hours; \S.*", values["Budget"])
    if not budget:
        raise ValueError("{0}: Budget is not 'N\u2013M agent-hours; <limits>'".format(where))
    if float(budget[1]) <= 0 or float(budget[2]) < float(budget[1]):
        raise ValueError("{0}: Budget range {1}\u2013{2} is not valid".format(where, budget[1], budget[2]))
    opened = start + [fence for fence in _fences(lines[start:stop]) if fence[2] == "json"][0][0]
    if opened < marks[-1][0]:
        raise ValueError("{0}: the json block comes before the last field".format(where))
    if created >= TWO_LINES_FROM and values["Kind"] == "implementation":
        for label, words in (("Test oracle", "Edge cases:"), ("Contract and failure behaviour", "Doc impact:")):
            number = next(n for n, match in marks if match[1] == label)
            end = next((n for n, _ in marks if n > number), stop)  # the field's lines, up to the next field's
            field = "\n".join(re.sub(r"`[^`]*`", "", line) for line in lines[number:end])
            if words not in field:
                raise ValueError("{0}: {1} has no `{2}` (a plan created {3} or later asks it of a packet of Kind "
                                 "implementation)".format(where, label, words, TWO_LINES_FROM))
    return refs


def standard(text, found):
    """Refuse (ValueError) a plan not written to the standard of stages/00-plan-approval.md; FOUND is packets(text)."""
    lines = text.split("\n")
    plain = unfenced(lines)
    meta = _front(lines[1:lines.index("---", 1)])
    heads = _headings(plain, meta["id"], lines)
    if _section_lines(text) != (heads[8], heads[9]):
        raise ValueError("the packet section the policy's pattern finds is not section 9, line {0} to the heading "
                         "of section 10".format(heads[8] + 1))
    pattern = re.compile(r"\| (REQ-[A-Z0-9]+-[0-9]{2,3}) \| .+ \|")
    requirements = [item[1] for item in map(pattern.fullmatch, plain[heads[3]:heads[4]]) if item]
    if not requirements:
        raise ValueError("section 4 holds no requirement row")
    for ident in requirements:
        if requirements.count(ident) > 1:
            raise ValueError("requirement {0} is repeated".format(ident))
    marks = []
    for number in range(heads[8] + 1, heads[9]):
        if plain[number].startswith("### "):
            match = re.match(r"### (" + PACKET + r") \u2014 ", plain[number])
            if not match:
                raise ValueError("line {0}: a '### ' heading in section 9 that is not a packet's".format(number + 1))
            marks.append((number, match[1]))
    names, covered = [item[1] for item in marks], set()
    for (start, name), stop, (_, _, block) in zip(marks, [item[0] for item in marks[1:]] + [heads[9]], found):
        covered.update(_packet(name, (start + 1, stop), lines, plain, block, names, requirements, meta["created"]))
    for ident in requirements:
        if ident not in covered:
            raise ValueError("requirement {0} is named by no packet".format(ident))


def main(argv):
    """Exit status of the command: 0 for a valid plan, 1 with one stderr line otherwise. `--cut-applies PLAN` prints
    `no` when the plan's `created` is before TWO_LINES_FROM and `yes` from that day on, and exits 2 with one line
    when that date cannot be read."""
    cut = argv[1:2] == ["--cut-applies"]
    try:
        if cut:
            if len(argv) != 3:
                raise ValueError("usage: validate_plan.py --cut-applies PLAN")
            with open(argv[2], "rb") as handle:
                created = _created(handle.read().decode("utf-8"))
            print("no" if created < TWO_LINES_FROM else "yes")
            return 0
        if len(argv) != 2:
            raise ValueError("usage: validate_plan.py PLAN")
        with open(argv[1], "rb") as handle:
            check(handle.read().decode("utf-8"))
    except (OSError, ValueError, re.error) as error:
        sys.stderr.write("validate_plan: " + " ".join(str(error).split()) + "\n")
        return 2 if cut else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
