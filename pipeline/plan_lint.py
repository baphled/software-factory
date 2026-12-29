#!/usr/bin/env python3
"""plan_lint.py [--ledger FILE]... PLAN [WORKTREE]: every plan check in one run, before the plan's review.

Runs the validator (validate_plan.py, its grammar taken from the policy's `plan` table as plans_install.py does), the
label check (checks/plan_labels.py, with the settings of the profile at WORKTREE's HEAD) and the sources check
(checks/plan_sources.py, with the jobs folder beside the plan's `evidence/` store and every --ledger FILE, which may
repeat, before PLAN). A plan that cites a ledger row id needs that ledger; a ledger row naming the plan must be cited.
The fourth is the ADR check (checks/plan_adrs.py): each ADR of the plan's `adrs:` line is a file of the profile's
`adr.dir` at WORKTREE's HEAD or one the store's `ADRs` folder holds as accepted; with no folder it skips, with a note.
The fifth, last and only after a clean validator, is the method check (checks/plan_method.py): under the profile's
`[method]` table, a plan that declares a pitch, or was created on or after `applies_from`, lacks a pitch field (only
while the method names `pitch_fields`; with none named the plan lint checks no pitch), holds more packets than
`packets_max` or states a packet over `lines_max`; with no method named it gives no line.
WORKTREE defaults to `.`. The first four run even when one fails; each fault is one stdout line,
`<check>: <fault>`. A profile with no label kinds, or with plain names off, skips the label check and says so in a
`plan_lint: note:` line beside the verdict. PLAN is always a path, even when it starts with `-`.

Exits: 0 (one OK line, plus a note line per skipped check), 1 for any fault, 2 when a profile, policy, ledger or plan
cannot be read or `git` cannot run (one stderr line). Writes no file. Standard library and `git` only; the profile and
policy come from the commit and worktree, never a home.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in (HERE, os.path.join(HERE, "checks")):
    sys.path.insert(0, folder)

import plan_adrs  # noqa: E402
import plan_labels  # noqa: E402
import plan_method  # noqa: E402
import plan_sources  # noqa: E402
import plans_install  # noqa: E402
import profile  # noqa: E402
import validate_plan  # noqa: E402


def settings(worktree):
    """(profile values, policy path, plan table, commit) of WORKTREE; ValueError when one cannot be read."""
    head = plan_adrs.commit_of(worktree)
    try:
        values = profile.load_at(worktree, head)[0]
    except (profile.Refusal, OSError) as error:
        raise ValueError("the profile cannot be read: %s" % error) from None
    name = values["admission"]["policy"]
    if not name:
        raise ValueError("the profile names no admission policy")
    path = os.path.join(worktree, name)
    try:
        with open(path, "rb") as handle:
            table = json.loads(handle.read().decode("utf-8"))["plan"]
        plan_id, packet = plans_install.grammar(table)
        re.compile(table["section"])
    except (OSError, ValueError, KeyError, TypeError, re.error, plans_install.Refused) as error:
        raise ValueError("the policy %s cannot be read: %s" % (path, error)) from None
    return values, path, (plan_id, packet, table["section"]), head


def validator(text, grammar):
    """The validator's one fault of TEXT, as a list, under GRAMMAR (PLAN, PACKET, SECTION)."""
    saved = (validate_plan.PLAN, validate_plan.PACKET, validate_plan.SECTION)
    validate_plan.PLAN, validate_plan.PACKET, validate_plan.SECTION = grammar
    try:
        validate_plan.check(text)
    except (ValueError, re.error) as error:
        return ["validate_plan: " + " ".join(str(error).split())]
    finally:
        validate_plan.PLAN, validate_plan.PACKET, validate_plan.SECTION = saved
    return []


def labels(raw, values, policy, worktree, notes):
    """The label check's faults of RAW; a profile that sets no kinds or turns it off skips it with a line in NOTES."""
    checks = values["checks"]
    if not checks["label_kinds"].split() or checks["plain_names"] == "off":
        notes.append("plan_lint: note: label check skipped, the profile sets no label kinds or turns plain names off")
        return []
    commit = os.path.join(worktree, checks["commit_policy"]) if checks["commit_policy"] else None
    lower = plan_labels.lower_case_subjects(commit) if commit and os.access(commit, os.R_OK) else False
    found = plan_labels.check_plan_bytes(raw, plan_labels.parse_kinds(checks["label_kinds"]), policy, None,
                                         checks["bare_code_limit"], plan_labels.parse_words(checks["not_codes"]), lower)
    return ["plan_labels: line %d: %s" % item for item in found]


def sources(plan, ledgers):
    """The sources check's faults of PLAN against LEDGERS, its jobs folder beside the plan's `evidence/` folder."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(plan)))))
    return ["plan_sources: " + fault for fault in plan_sources.check(plan, ledgers, os.path.join(root, "jobs"), None)]


def main(argv):
    args = argv[1:]
    if args[:1] == ["--"]:
        args = args[1:]
    ledgers = []
    while len(args) > 1 and args[0] == "--ledger":
        ledgers.append(args[1])
        args = args[2:]
    if args[:1] == ["--"]:
        args = args[1:]
    if not 1 <= len(args) <= 2:
        sys.stderr.write("usage: plan_lint.py [--ledger FILE]... PLAN [WORKTREE]\n")
        return 2
    plan, worktree = args[0], args[1] if len(args) == 2 else "."
    notes = []
    try:
        try:
            with open(plan, "rb") as handle:
                raw = handle.read()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise ValueError("the plan %s cannot be read: %s" % (plan, error)) from None
        values, policy, grammar, commit = settings(worktree)
        kept = validator(text, grammar)
        faults = kept + labels(raw, values, policy, worktree, notes)
        try:
            faults += sources(plan, ledgers)
            found, skipped = plan_adrs.check(text, worktree, commit, values["adr"]["dir"], plan_adrs.store_of(plan))
            faults += found
            if skipped:
                notes.append("plan_lint: note: " + plan_adrs.NOTE)
            if not kept:
                faults += plan_method.check(text, values["method"], grammar)
        except SystemExit:  # plan_sources.py says why on stderr and exits 2
            return 2
    except ValueError as error:
        sys.stderr.write("plan_lint: %s\n" % " ".join(str(error).split()))
        return 2
    lines = faults or ["plan_lint: OK %s" % os.path.basename(plan)]
    print("\n".join(lines + notes))
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
