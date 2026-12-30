#!/usr/bin/env python3
"""fix_plan.py FIELDS [WORKTREE]: print a one-packet fix plan, the fix-plan template filled from a bug's fields.

FIELDS is one JSON object, written from a found bug, with exactly eighteen keys: plan and packet (the ids, in the
policy's grammar; a packet id is capitals and digits); label (a label of the profile's kinds) and title (one line
saying what the fix does); job (the job folder's name: `YYYY-MM-DD-`, then letters, digits, `_`, `.` or `-`);
finding (a lower-case id of letters, digits and hyphens, or `none`) and base (40 hex digits); promise_path and
promise_words (the repository file holding the written promise, and the words quoted); fails and bounds (what happens
today; what the fix may change and what it leaves); command and exit (one command that shows the fault, and the exit
code it gave at the base, 1 to 255: the script never runs it); spec, case and negatives (the test file, the case
that fails first, the other failures proved); paths and lines (at most four literal repository paths, none in the
protected set but the profile file, `factory.toml`, when WORKTREE holds it, at most one absent from WORKTREE, one of
them spec; at most 200). exit and lines are integers, never a JSON boolean; paths is a list of strings; every other
value is a string: one line, no character of the Unicode .categories Cc, Cf, Zl or Zp (control, format, line and
paragraph separators), no `|`, no code fence, not empty and not a placeholder word (tbd, todo, n/a, unknown, none;
`none` only in finding).

The plan is templates/evidence/FIX-PLAN-TEMPLATE.md with each key in braces filled, and five derived slots: {created}
(the job's date), {requirement} (REQ-, the packet id, -01), {paths_text}, {count} and {block}, the packet's json block,
whose protected_paths names the profile file when paths does, else is empty, and whose deliverables_new is the one path
absent from WORKTREE. A value is never read as a slot. A line wider than the profile's docs.columns is wrapped two
spaces in, never inside a word, unless it is front matter, the title, a heading, a table row, a one-line field or the
json block; a word, a title or a heading still too wide is a fault. The validator and the label check of plan_lint.py
run on the text before it is printed, and each fault they give is a fault here; a note of theirs (a skipped label check)
goes to stderr.

Exits: 0, the plan on stdout. 1, one stderr line per fault and nothing on stdout (a fields file over 64 kilobytes,
not UTF-8, not JSON or not one object is a fault). 2, one stderr line: the fields file, the template, the profile or
the policy cannot be read, the policy's protected_globs is no list, the template names a slot the script does not
fill, WORKTREE holds no commit or `git` cannot run. WORKTREE defaults to `.`. The script writes no file, never runs
command and never reads promise_path; its only processes are the `git` calls of plan_lint.settings. Standard library
and `git` only.
"""
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # pipeline/: the lint
sys.path.insert(0, os.path.dirname(HERE))  # the repository root: runner.*

import evidence_tree  # noqa: E402
import plan_lint  # noqa: E402
import plan_labels  # noqa: E402  (in pipeline/checks, which plan_lint puts on sys.path)
import validate_plan  # noqa: E402
from runner.admission.reconcile import protect  # noqa: E402
from runner.admission.reconcile.config import ReconcileError  # noqa: E402
from runner.admission.reconcile.paths import is_literal_path  # noqa: E402

TEMPLATE_DIR = evidence_tree.TEMPLATE_DIR  # the folder of FIX-PLAN-TEMPLATE.md
KEYS = ("plan", "packet", "label", "title", "job", "finding", "base", "promise_path", "promise_words", "fails",
        "bounds", "command", "exit", "spec", "case", "negatives", "paths", "lines")
MOST = {"exit": 255, "lines": 200}  # the two integers, 1 at the least
# A string key with a grammar of its own: what a good value is, and its pattern. plan takes the policy's grammar,
# label the profile's kinds, promise_path the path grammar and spec its place in paths.
PATTERNS = {"packet": ("capitals and digits", r"[A-Z][A-Z0-9]*[0-9]+"),
            "job": ("a date, a hyphen, then letters, digits, `_`, `.` or `-`", r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[\w.-]+"),
            "finding": ("a lower-case id, or `none`", r"none|[a-z0-9]+(?:-[a-z0-9]+)*"),
            "base": ("40 hex digits", r"[0-9a-f]{40}")}
GRAMMARS = ("plan", "label", "promise_path", "spec") + tuple(PATTERNS)
DERIVED = {"created": "job", "requirement": "packet", "paths_text": "paths", "count": "paths", "block": "paths"}
PLACEHOLDERS = ("tbd", "todo", "n/a", "unknown", "none")  # the validator's, for a packet field
SLOT = re.compile(r"\{([a-z_]+)\}")
HEADING = re.compile(r"#{1,6} ")  # a Markdown heading: the title and a packet heading too
CATEGORIES = ("Cc", "Cf", "Zl", "Zp")  # control, format, line separator, paragraph separator
FENCE = re.compile(r"```|~~~")
PROFILE_FILE = "factory.toml"  # the profile file: a fix may change it, never make it; the block lists it as protected
SIZE = 1 << 16  # the most the fields file may hold, in bytes


def say(code, line):
    """Exit CODE after one stderr line."""
    sys.stderr.write("fix_plan: %s\n" % " ".join(str(line).split()))
    return code


def refuse(faults):
    """Exit 1: one stderr line per fault and nothing on stdout."""
    sys.stderr.write("".join(" ".join(str(fault).split()) + "\n" for fault in faults))
    return 1


def blank(text):
    """TEXT with every character of the categories Cc, Cf, Zl and Zp a space."""
    return "".join(" " if unicodedata.category(char) in CATEGORIES else char for char in text)


def shown(text):
    """TEXT as a fault line quotes it: its first 120 columns, every such character a space."""
    return blank(text)[:120]


def read_fields(path):
    """The fields: one dict. OSError when the file cannot be opened; ValueError when it is over 64 kilobytes, not
    UTF-8, not JSON or not one object."""
    with open(path, "rb") as handle:
        raw = handle.read(SIZE + 1)
    if len(raw) > SIZE:
        raise ValueError("the fields file is over 64 kilobytes")
    try:
        fields = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise ValueError("the fields file is not UTF-8 or JSON: %s" % error) from None
    if not isinstance(fields, dict):
        raise ValueError("the fields file is not one JSON object")
    return fields


def paths_faults(value, protected, worktree):
    """(faults, the sound paths absent from WORKTREE): `paths` is a list of at most four strings, each a literal
    repository path outside the protected set, the profile file in WORKTREE apart; at most one of the sound ones is
    absent."""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return ["paths is not a list of strings"], []
    faults = ["paths holds %d paths, at most four" % len(value)] if len(value) > 4 else []
    kept = []
    for path in value:
        changed = path == PROFILE_FILE and os.path.exists(os.path.join(worktree, path))
        if not is_literal_path(path):
            faults.append("paths: %s is not a literal repository path" % shown(path))
        elif not changed and protect.protects(protected, path):
            faults.append("paths: %s is in the protected set" % shown(path))
        else:
            kept.append(path)
    absent = [path for path in kept if not os.path.exists(os.path.join(worktree, path))]
    if len(absent) > 1:
        faults.append("paths: %d paths are absent from the working tree, at most one may be" % len(absent))
    return faults, absent


def text_faults(value, key):
    """The faults of the text of the string VALUE of KEY."""
    faults = []
    if blank(value) != value:
        faults.append("holds a control, format or separator character, a new line included")
    if "|" in value:
        faults.append("holds a pipe, which would break the plan's shape")
    if FENCE.search(value):
        faults.append("holds a code fence")
    if not value.strip():
        faults.append("is empty")
    if value.strip().lower() in PLACEHOLDERS and not (key == "finding" and value.strip().lower() == "none"):
        faults.append("is a placeholder word")
    return faults


def grammar_fault(key, value, grammar, kinds, paths):
    """What the string VALUE is not, when it is not of KEY's grammar; None when it is."""
    if key == "plan":
        return None if re.fullmatch(grammar[0], value) else "a plan id in the policy's grammar"
    if key == "label":
        return None if plan_labels.is_label(value, kinds) else "a label that starts with a kind of the profile"
    if key == "promise_path":
        return None if is_literal_path(value) else "a literal repository path"
    if key == "spec":
        return None if value in paths else "one of the paths"
    what, pattern = PATTERNS[key]
    return None if re.fullmatch(pattern, value) else what


def judge(fields, grammar, kinds, protected, worktree):
    """(faults, the sound paths absent from WORKTREE): every fault of FIELDS, one line each."""
    faults = ["%s is missing" % key for key in KEYS if key not in fields]
    faults += ["%s is not one of the eighteen keys" % key for key in fields if key not in KEYS]
    absent, paths = [], fields.get("paths")
    if "paths" in fields:
        found, absent = paths_faults(fields["paths"], protected, worktree)
        faults += found
    for key in KEYS:
        value = fields.get(key)
        if key == "paths" or key not in fields:
            continue
        if key in MOST:
            if type(value) is not int or not 1 <= value <= MOST[key]:
                faults.append("%s is not a whole number from 1 to %d" % (key, MOST[key]))
        elif not isinstance(value, str):
            faults.append("%s is not a string" % key)
        else:
            found = text_faults(value, key)
            faults += ["%s %s" % (key, fault) for fault in found]
            if not found and key in GRAMMARS:
                what = grammar_fault(key, value, grammar, kinds, paths if isinstance(paths, list) else [])
                if what:
                    faults.append("%s: %s is not %s" % (key, shown(value), what))
    return faults, absent


def slots(fields, absent):
    """Every slot the template names: each field as text, and the five derived ones."""
    values = dict((key, str(value)) for key, value in fields.items() if key != "paths")
    values["paths"] = values["paths_text"] = ", ".join("`%s`" % path for path in fields["paths"])
    values["count"] = str(len(fields["paths"]))
    values["created"] = fields["job"][:10]
    values["requirement"] = "REQ-%s-01" % fields["packet"]
    protected = [PROFILE_FILE] if PROFILE_FILE in fields["paths"] else []
    values["block"] = json.dumps({"allowed_paths": fields["paths"], "protected_paths": protected,
                                  "deliverables_new": absent, "watched": [], "depends_on": []})
    return values


def wrap(line, limit):
    """LINE in pieces of at most LIMIT columns, each but the first two spaces in. A word is never cut, so a word too
    wide for a line stays in a piece that is too wide."""
    pieces = []
    while len(line) > limit:
        start = len(line) - len(line.lstrip(" "))  # a cut is never the indent's own space
        cut = line.rfind(" ", start, limit + 1)
        if cut < 0:
            cut = line.find(" ", limit)  # the first word is too wide: it goes whole
        if cut < 0:
            break  # one word, too wide: it goes whole too
        pieces.append(line[:cut])
        line = "  " + line[cut + 1:]
    return pieces + [line]


def fill(template, values, limit):
    """(text, faults): TEMPLATE filled from VALUES in one pass, so a value is never read as a slot, each line wrapped
    to LIMIT columns unless it cannot be (front matter, the title, a heading, a table row, a one-line field, a fence).
    A wrapped line still too wide, or a title or a heading too wide, is a fault naming its fields, longest first.
    KeyError: a slot the script does not fill."""
    lines = template.split("\n")
    front = lines.index("---", 1) if lines[:1] == ["---"] and "---" in lines[1:] else 0
    out, faults, fenced = [], [], False
    for number, line in enumerate(lines):
        names = set(DERIVED.get(name, name) for name in SLOT.findall(line))
        text = SLOT.sub(lambda found: values[found[1]], line)
        if line.startswith("```"):
            fenced = not fenced
        field = validate_plan.FIELD.fullmatch(text)
        fixed = fenced or number <= front or bool(HEADING.match(text)) or text.startswith("|") \
            or bool(field and field[1] in validate_plan.ONE_LINE)
        pieces = [text] if fixed else wrap(text, limit)
        for piece in pieces:
            if len(piece) > limit and (not fixed or not fenced and HEADING.match(text)):
                named = sorted(names, key=lambda key: -len(values[key])) or ["the template"]
                faults.append("%s: a line is still %d columns wide, over docs.columns %d, and cannot wrap"
                              % (", ".join(named), len(piece), limit))
        out += pieces
    return "\n".join(out), faults


def plan(fields, worktree):
    """The exit of the run on FIELDS at WORKTREE. OSError, ValueError or ReconcileError: something cannot be read."""
    values, _, grammar, _ = plan_lint.settings(worktree)
    policy_path = os.path.join(worktree, values["admission"]["policy"])
    with open(policy_path, "rb") as handle:
        policy = json.loads(handle.read().decode("utf-8"))
    if not isinstance(policy, dict):
        raise ValueError("the policy is not one JSON object")
    # The protected set takes the profile's own name for the policy, never the joined path settings returns.
    protected = protect.effective_globs(policy.get("protected_globs", []), PROFILE_FILE,
                                        values["admission"]["policy"])
    with open(os.path.join(TEMPLATE_DIR, "FIX-PLAN-TEMPLATE.md"), encoding="utf-8") as handle:
        template = handle.read()
    faults, absent = judge(fields, grammar, plan_labels.parse_kinds(values["checks"]["label_kinds"]), protected,
                           worktree)
    if faults:
        return refuse(faults)
    text, faults = fill(template, slots(fields, absent), values["docs"]["columns"])
    if faults:
        return refuse(faults)
    notes = []
    faults = plan_lint.validator(text, grammar) \
        + plan_lint.labels(text.encode("utf-8"), values, policy_path, worktree, notes)
    sys.stderr.write("".join(note + "\n" for note in notes))
    if faults:
        return refuse(faults)
    sys.stdout.write(text)
    return 0


def main(argv):
    args = argv[1:]
    if not 1 <= len(args) <= 2:
        return say(2, "usage: fix_plan.py FIELDS [WORKTREE]")
    try:
        fields = read_fields(args[0])
    except OSError as error:
        return say(2, "the fields file %s cannot be opened: %s" % (args[0], error.strerror or error))
    except ValueError as error:
        return refuse([error])
    try:
        return plan(fields, args[1] if len(args) == 2 else ".")
    except KeyError as error:
        return say(2, "the template names a slot the script does not fill: %s" % error)
    except (OSError, ValueError, ReconcileError) as error:
        return say(2, error)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
