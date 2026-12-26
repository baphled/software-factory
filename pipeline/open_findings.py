#!/usr/bin/env python3
"""open_findings.py ATTEMPTSDIR [--json]: list the findings that signed reviews left open, the owed ones apart.

Reads every `agent-review-*.json` in each delivery folder under ATTEMPTSDIR and prints each finding whose status is
`open`, as `delivery<TAB>severity<TAB>id`, unless the delivery's `findings-triage.json` closes it. That file is a list
of {"id", "state", "note"}; state is `fixed`, `wont-fix` or `owed` and the note must be text, else the line closes
nothing. An id open in two or more deliveries is shown first, with its count. A record or triage file that cannot be
parsed is named and counted, never dropped. A finding whose last closing line says `owed` is listed once per delivery
and id as `owed<TAB>delivery<TAB>severity<TAB>id`, after the untriaged lines and before the unreadable ones; a later
`fixed` or `wont-fix` line mends it. In the text every control character prints as one space; the JSON keeps it.
Writes nothing; changes no signed field. Exit 0 on a report, 2 on a usage error or a folder that does not exist.
Stdlib only."""
import glob
import json
import os
import re
import sys

STATES = ("fixed", "wont-fix", "owed")
UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")  # a control character: printed as one space


def _load(path):
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _line(*fields):
    """The fields joined by tabs, each control character as one space: one line per finding."""
    return "\t".join(UNSAFE.sub(" ", field) for field in fields)


def _closed(folder, unreadable):
    """{id: state} of the triage lines that close a finding; a later line for one id wins."""
    path = os.path.join(folder, "findings-triage.json")
    if not os.path.exists(path):
        return {}
    lines = _load(path)
    if not isinstance(lines, list):
        unreadable.append(path)
        return {}
    return {x["id"]: x["state"] for x in lines if isinstance(x, dict) and x.get("state") in STATES
            and isinstance(x.get("note"), str) and x["note"].strip() and isinstance(x.get("id"), str)}


def sweep(root):
    found, owed, unreadable, total = [], {}, [], 0
    for folder in sorted(glob.glob(os.path.join(root, "*"))):
        if not os.path.isdir(folder):
            continue
        closed = _closed(folder, unreadable)
        for path in sorted(glob.glob(os.path.join(folder, "agent-review-*.json"))):
            record = _load(path)
            if not isinstance(record, dict) or not isinstance(record.get("findings", []), list):
                unreadable.append(path)
                continue
            for item in record.get("findings", []):
                if not isinstance(item, dict) or item.get("status") != "open":
                    continue
                total += 1
                ident, delivery = item.get("id"), os.path.basename(folder)
                state = closed.get(ident) if isinstance(ident, str) else None  # a non-text id is never closed
                entry = (delivery, str(item.get("severity")), str(ident))
                if state is None:
                    found.append(entry)
                elif state == "owed":
                    owed.setdefault((delivery, str(ident)), entry)  # once per delivery and id: the first record wins
    deliveries = {}
    for delivery, _, ident in found:
        deliveries.setdefault(ident, set()).add(delivery)
    repeated = {i: len(d) for i, d in deliveries.items() if len(d) > 1}
    found.sort(key=lambda f: (-repeated.get(f[2], 0), f[0], f[2]))
    return {"open": total, "owed": sorted(owed.values(), key=lambda f: (f[0], f[2])), "untriaged": found,
            "repeated": repeated, "unreadable": unreadable}


def main(argv):
    args = [a for a in argv if a != "--json"]
    if len(args) != 1 or not os.path.isdir(args[0]):
        print("usage: open_findings.py ATTEMPTSDIR [--json]  (ATTEMPTSDIR must be a folder)", file=sys.stderr)
        return 2
    result = sweep(args[0])
    if "--json" in argv:
        print(json.dumps(result, indent=1, sort_keys=True))
        return 0
    for delivery, severity, ident in result["untriaged"]:
        count = result["repeated"].get(ident)
        print(_line(delivery, severity, ident) + ("\tx%d" % count if count else ""))
    for entry in result["owed"]:
        print(_line("owed", *entry))
    for path in result["unreadable"]:
        print(_line("unreadable", path))
    print("open %d, untriaged %d, repeated ids %d, unreadable %d" % (
        result["open"], len(result["untriaged"]), len(result["repeated"]), len(result["unreadable"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
