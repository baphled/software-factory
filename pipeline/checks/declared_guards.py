#!/usr/bin/env python3
"""declared_guards.py: print the guards a packet's approved plan declares, for the red-on-base check to free.

  declared_guards.py PACKET_FILE PLANS_DIR

The plan is PLANS_DIR/<last part of the record's `plan_ref`>; its bytes must match the record's `plan_sha256`. Its
fenced text is blanked first, markers included, as validate_plan.py blanks it. The packet is the `### <id> — `
heading (a form fixed here, as this factory's plan policy sets it) whose id is the last part of `packet_id`, up to
the next `## ` or `### ` line. After the `- **Test oracle:**` field line, up to the packet's next field line
(`- **Name:**`, as validate_plan.py reads one), each line that starts, after its indentation, with `Guards:` gives
its backquoted spans, each a guard `PATH::Class.method` in the form red_on_base.py accepts, with no `#` at the start
of its path and no byte-order mark in it (the check drops such a line as a comment); no other line is read. Exit 0
and the guards, one a line, in plan order, once every line is judged; a record with no `plan_ref`, or a packet with
no Test oracle, declares none. Exit 1, one stderr line `declared-guards: refused: WHY` and no output, on a record or
plan that is no regular file (a pipe, a folder, missing), cannot be opened or read, is no JSON object or not UTF-8;
a `plan_ref` (`null` too) or `packet_id` that is no string, ends in nothing or (for `plan_ref`) names a hidden file,
named in the line before the plan is opened; a plan that does not match `plan_sha256` (none too), or holds a code
fence never closed; no such packet; a `Guards:` line with no span or a span of another form.
Other arguments than two, none starting with `-`: the usage line on stderr, exit 2. It reads no profile."""
import hashlib, json, os, re, stat, sys, unicodedata  # on one line, as red_on_base.py, whose code this reader copies

PATH = re.compile(r"[^\s:][^:]*\.py")  # a spec path, as red_on_base.py reads it; spaces may be inside
SPAN = re.compile(r"`([^`]*)`")
FIELD = re.compile(r"- \*\*([^*]+):\*\*(?: (.*))?")  # a packet's field line, as validate_plan.py reads it
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")  # a fence line, as validate_plan.py reads it

class Refused(Exception): """The one stderr line's reason."""

def is_guard(text):  # as red_on_base.py's is_guard: `PATH::Class.method`, the method starting `test`
    path, _, rest = text.partition("::")
    cls, _, method = rest.partition(".")
    return (bool(PATH.fullmatch(path)) and cls.isidentifier() and method.isidentifier()
            and unicodedata.normalize("NFKC", method).startswith("test"))

def regular(path, what):
    """The bytes of PATH, a regular file only; a pipe is opened without blocking, judged by fstat and never read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise Refused("%s is not a regular file" % what)
            with os.fdopen(fd, "rb", closefd=False) as handle:
                return handle.read()
        finally:
            os.close(fd)
    except (OSError, ValueError) as why:  # missing, unreadable, a NUL byte, or a read that failed
        raise Refused("%s cannot be opened or read: %s" % (what, why)) from None

def unfenced(lines):  # as validate_plan.py blanks fenced text, markers included; a fence never closed is refused
    kept, block, mark = [], [], None
    for line in lines:
        fence = FENCE.match(line)
        if mark and fence and fence[1][0] == mark[1][0] and len(fence[1]) >= len(mark[1]) and not fence[2].strip():
            kept += [""] * len(block + [line]); mark = None
        elif mark:
            block.append(line)
        elif fence and not (fence[1][0] == "`" and "`" in fence[2]):
            mark, block = fence, []
        else:
            kept.append(line)
    if mark: raise Refused("plan has a code fence never closed")
    return kept

def guards(record_file, plans):
    """The declared guards, a list; Refused when the record, the plan or a line of guards cannot be used."""
    try:
        record = json.loads(regular(record_file, "packet record").decode("utf-8"))
    except (ValueError, RecursionError):  # not UTF-8, not JSON, too deep
        record = None
    if not isinstance(record, dict): raise Refused("packet record is not a JSON object")
    if "plan_ref" not in record: return []
    ref, packet, digest = record["plan_ref"], record.get("packet_id"), record.get("plan_sha256")
    name, wanted = (text.rsplit("/", 1)[-1] if isinstance(text, str) else "" for text in (ref, packet))
    for key, part in (("plan_ref", name), ("packet_id", wanted)):
        if not part or (key == "plan_ref" and part.startswith(".")):
            raise Refused("packet record %s is no string, ends in nothing or names a hidden file" % key)
    raw = regular(os.path.join(plans, name), "plan")
    if hashlib.sha256(raw).hexdigest() != digest: raise Refused("plan does not match the record's plan_sha256")
    try:
        lines = iter(unfenced(raw.decode("utf-8").split("\n")))
    except UnicodeDecodeError: raise Refused("plan is not UTF-8") from None
    if not any(line.startswith("### %s — " % wanted) for line in lines):  # leaves LINES at the packet's first line
        raise Refused("plan has no packet %r" % wanted)
    found, oracle = [], False
    for line in lines:
        if line.startswith(("## ", "### ")): break
        if field := FIELD.fullmatch(line): oracle = field[1] == "Test oracle"
        elif oracle and line.lstrip().startswith("Guards:"):
            spans = SPAN.findall(line)
            if not spans or not all(is_guard(span) and span[0] != "#" and "\ufeff" not in span for span in spans):
                raise Refused("guards line %r has no span or a span that is not a guard the check reads" % line.strip())
            found += spans
    return found

def main(argv):
    if len(argv) != 2 or any(arg.startswith("-") for arg in argv):
        print("usage: declared_guards.py PACKET_FILE PLANS_DIR", file=sys.stderr); return 2
    try:
        found = guards(*argv)
    except Refused as why:
        print("declared-guards: refused: %s" % why, file=sys.stderr); return 1
    sys.stdout.write("".join(guard + "\n" for guard in found))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
