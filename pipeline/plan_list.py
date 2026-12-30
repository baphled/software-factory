#!/usr/bin/env python3
"""plan_list.py PLANS_DIR ATTEMPTS_DIR | --worktree DIR [--format md|json]: print one table row per plan file.

A row is the file name, the plain title, the kind (the title label's first word, else `none`) and the status: the
plan's own `draft` or `review-candidate`, or `superseded by rN` when a later revision is in the folder, then
`N of M packets with a receipt`, or `not a plan` when the installed validator refuses the file. Receipts are counted,
not verified: a packet counts when some attempt folder holds a plan approval record naming it and the plan's sha256.
The worktree form adds a fifth cell, `state` (`--format json` prints the rule's whole answer instead): the
state is `plan_state.py`'s, worked out from the records, while the status cell stays the author's line and the
receipts, so one row may hold `superseded by r2` (status) and `installed and in force` (state); a rule that
cannot answer gives `unknown: <why>`. Only names of the shape PLAN-*-rN-*.md get a row.
The file and title cells hold no backtick (next_packet.py reads every
backticked .md token of PLAN-INDEX.md), no pipe, backslash, control character or line separator: one plan is one line.

Read-only, and a pure function of its inputs. A missing attempts folder means zero receipts; every other failure is a
cell or a note line (`unreadable`, `receipts unreadable`, `validator unavailable`, `malformed`), never an abort. The
validator is read from PLANS_DIR, or given by the caller as bytes (the installer's, and the plans of its run, which
may not be on disk yet). Exit 0 printed, 2 usage or a profile that cannot be read. Standard library only.
"""
import hashlib
import json
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import profile  # noqa: E402

USAGE = "usage: plan_list.py PLANS_DIR ATTEMPTS_DIR | --worktree DIR [--format md|json]"
NAME = re.compile(r"PLAN-(.+?)-r([0-9]+)-.+\.md")
TITLE = re.compile(r"(?m)^# [^\n]*? \u2014 (.*)$")
LABEL = re.compile(r"([a-z][a-z0-9]*)(?:-[a-z0-9]+)+: (.+)")
UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
HEADER = ["| file | title | kind | status (receipts counted, not verified) |", "| --- | --- | --- | --- |"]


def cell(text):
    """TEXT as one table cell: control characters and separators are spaces, backticks and backslashes are gone."""
    return " ".join(UNSAFE.sub(" ", text).replace("`", "").replace("\\", "").split()).replace("|", "\\|")


def load_validator(raw):
    """The validator module from its bytes, or None when it cannot run."""
    try:
        module = types.ModuleType("installed_validate_plan")
        exec(compile(raw.decode("utf-8"), "validate_plan.py", "exec"), module.__dict__)  # noqa: S102 the pinned validator
        return module if callable(module.check) and callable(module.packets) else None
    except (Exception, SystemExit):  # any failure to run it is "unavailable", never an abort
        return None


def receipts_of(folder, receipt_file):
    """(set of (packet id, plan sha256), malformed count), or (None, 0) when the folder cannot be read."""
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        return set(), 0
    except OSError:
        return None, 0
    found, malformed = set(), 0
    for name in names:
        try:
            with open(os.path.join(folder, name, receipt_file), encoding="utf-8") as handle:
                record = json.loads(handle.read(1000000))
            if not all(isinstance(record[key], str) for key in ("packet_id", "plan_sha256")):
                raise TypeError("a receipt names its packet and plan as strings")
            found.add((record["packet_id"], record["plan_sha256"]))
        except (FileNotFoundError, NotADirectoryError):
            continue  # not an attempt with a receipt
        except (OSError, ValueError, KeyError, TypeError, RecursionError):  # a deeply nested receipt is malformed too
            malformed += 1
    return found, malformed


def row_of(name, raw, validator, receipts, later):
    """The four cells of one plan file (RAW None: it could not be read)."""
    title, kind = "(no title)", "none"
    status = "unreadable" if raw is None else "validator unavailable" if validator is None else None
    text = None
    if raw is not None:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            pass
        found = TITLE.search(text or "")
        label = LABEL.fullmatch(found[1]) if found else None
        title, kind = (label[2], label[1]) if label else (found[1] if found else title, kind)
    if status is None:
        try:
            if text is None:
                raise ValueError("not UTF-8")
            validator.check(text)
            idents = [item[0] for item in validator.packets(text)]
            state = re.search(r"(?m)^status: (.*)$", text)
            state = "superseded by r%d" % later if later else state[1] if state else "no status"
            if receipts is None:
                status = "%s; receipts unreadable" % state
            else:
                sha = hashlib.sha256(raw).hexdigest()
                prefix = "PLAN-" + NAME.fullmatch(name)[1] + "/"
                counted = sum((prefix + ident, sha) in receipts for ident in idents)
                status = "%s; %d of %d packets with a receipt" % (state, counted, len(idents))
        except (ValueError, re.error):
            status = "not a plan"
        except (Exception, SystemExit):  # the validator broke on this file: nothing it says can be trusted
            status = "validator unavailable"
    return [cell(name), cell(title), cell(kind), cell(status)]


def table(plans_dir, attempts_dir, validator_raw=None, plans=None, validator_name="validate_plan.py",
          receipt_file="plan-approval.json"):
    """The table text. PLANS is {name: bytes} of plans not in PLANS_DIR yet or whose bytes are the caller's;
    VALIDATOR_RAW the validator's bytes, else PLANS_DIR's own copy."""
    notes, files = [], {}
    try:
        names = os.listdir(plans_dir)
    except FileNotFoundError:
        names = []
    except OSError:
        names = []
        notes.append("plans folder unreadable")
    for name in names:
        if NAME.fullmatch(name):
            try:
                with open(os.path.join(plans_dir, name), "rb") as handle:
                    files[name] = handle.read()
            except OSError:
                files[name] = None
    files.update({name: raw for name, raw in (plans or {}).items() if NAME.fullmatch(name)})
    if validator_raw is None:
        try:
            with open(os.path.join(plans_dir, validator_name), "rb") as handle:
                validator_raw = handle.read()
        except OSError:
            pass
    validator = load_validator(validator_raw) if validator_raw is not None else None
    receipts, malformed = receipts_of(attempts_dir, receipt_file)
    newest = {}
    for name in files:
        key, number = NAME.fullmatch(name)[1], int(NAME.fullmatch(name)[2])
        newest[key] = max(newest.get(key, 0), number)
    rows = []
    for name in sorted(files):
        key, number = NAME.fullmatch(name)[1], int(NAME.fullmatch(name)[2])
        rows.append(row_of(name, files[name], validator, receipts, newest[key] if newest[key] > number else 0))
    if malformed:
        notes.append("%d malformed receipt record(s) were not counted" % malformed)
    return "\n".join(HEADER + ["| %s |" % " | ".join(row) for row in rows] + notes) + "\n"


def stated(text, lines):
    """TEXT, a table, with a `state` cell: LINES maps cell(file) to that file's state line. A row is matched by its
    first cell and gets ` <cell(line)> |`, or ` |` with no entry; every other line (the notes) is passed unchanged."""
    out = []
    for line in text.splitlines():
        if line == HEADER[0]:
            line += " state |"
        elif line == HEADER[1]:
            line += " --- |"
        elif line.startswith("| ") and line.endswith(" |"):
            entry = lines.get(line[2:].split(" | ", 1)[0])
            line += " |" if entry is None else " %s |" % cell(entry)
        out.append(line)
    return "\n".join(out) + "\n"


def main(argv):
    """Exit status: 0 printed, 2 usage or a profile that cannot be read."""
    try:
        if len(argv) in (2, 4) and argv[0] == "--worktree" and argv[2:] in ([], ["--format", "md"],
                                                                         ["--format", "json"]):
            import plan_state  # here only: the rule imports this module at its top
            values = profile.load(argv[1]).values
            evidence = values["evidence"]
            base = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"])
            out = table(os.path.join(base, evidence["plans"]), os.path.join(base, evidence["attempts"]),
                        validator_name=evidence["plan_validator"], receipt_file=values["records"]["plan_approval_file"])
            answer = plan_state.of(values)
            out = json.dumps(answer) + "\n" if argv[2:] == ["--format", "json"] else stated(
                out, {cell(item["file"]): item["line"] for item in answer["plans"]})
        elif len(argv) == 2 and not argv[0].startswith("-"):
            out = table(argv[0], argv[1])
        else:
            sys.stderr.write(USAGE + "\n")
            return 2
    except profile.Refusal as error:
        sys.stderr.write("plan_list: " + " ".join(str(error).split()) + "\n")
        return 2
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
