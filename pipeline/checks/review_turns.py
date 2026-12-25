#!/usr/bin/env python3
"""review_turns.py: a large plan (over LIMIT packets) is signed one packet per plan-review turn, or nothing is signed.

  review_turns.py --plans DIR --attempts DIR --session SID SLUG...

Run by approve.sh after the installed and label checks of every slug and before its first signature
(stages/00-plan-approval.md, "This repository"). Each slug's plan is the one its record ATTEMPTS/SLUG/RECORD names
(plan_ref), counted as `packets` of the installed validator returns it: DIR/VALIDATOR, the file the profile's
`evidence.plan_validator` names, loaded from its bytes as new_packet.py loads it, never the checkout's validator.
RECORD, APPROVAL and VALIDATOR are the profile's `records.packet_file`, `records.plan_approval_file` and
`evidence.plan_validator`, read from the environment as approve.sh's loader exports them (FACTORY_RECORDS_PACKET_FILE,
FACTORY_RECORDS_PLAN_APPROVAL_FILE, FACTORY_EVIDENCE_PLAN_VALIDATOR).

Exit 0, one line per slug on stdout: no plan is large, or one slug names a large plan and no approval of another
attempt (ATTEMPTS/*/APPROVAL, a closed attempt's among them; the receipt key `reviewer.session`) names SID.
Exit 1, one line on stderr: a large plan with more than one slug, or a session another attempt's approval names.
Exit 2, one line: the check cannot judge. SID or a slug off approve.sh's pattern (before any file is opened), a
validator, record or plan that cannot be read or cannot count (a packet heading inside a code fence), or, for a large
plan's slug, an attempts folder that cannot be listed. A missing, unreadable or malformed approval names nobody.
The check writes nothing, starts no process and prints no name raw. Standard library only. For a caller in this
process: `count(validator_raw, plan_raw)` is a plan's packet count, raising Cannot; plans_install.py imports it.
"""
import argparse
import json
import os
import re
import sys
import types

LIMIT = 4  # a plan of this many packets or fewer is signed as today; more is a large plan
TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")  # as approve.sh names a slug: it cannot leave the attempts folder
SID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")  # as approve.sh names a session id
KEYS = ("FACTORY_RECORDS_PACKET_FILE", "FACTORY_RECORDS_PLAN_APPROVAL_FILE", "FACTORY_EVIDENCE_PLAN_VALIDATOR")
RULE = "a large plan is signed one packet per plan-review turn"


class Refused(ValueError):
    """Exit 1: a signature would break the one-turn rule; the line names what would."""


class Cannot(ValueError):
    """Exit 2: the check cannot judge."""


def shown(text):
    """TEXT with every character outside printable ASCII escaped: a name is never printed raw."""
    return "".join(char if " " <= char <= "~" else "\\u%04x" % ord(char) for char in text)


def count(validator_raw, plan_raw):
    """The plan's packet headings of every Kind, as the validator's `packets` returns them for the plan text; the
    validator is loaded from its bytes as a fresh module. A validator that does not load or count is Cannot."""
    module = types.ModuleType("installed_validate_plan")
    try:
        exec(compile(validator_raw, "validate_plan.py", "exec"), module.__dict__)  # noqa: S102 the pinned validator
        return len(module.packets(plan_raw.decode("utf-8")))
    except (Exception, SystemExit) as error:  # any failure to run it is "cannot judge", never an abort
        raise Cannot("review-turns cannot judge: the validator cannot count the plan's packets: %s"
                     % shown(" ".join(str(error).split()))) from None


def read(path, what):
    """The file's bytes; Cannot when WHAT is missing, is no regular file or cannot be read (never opened blind)."""
    if not os.path.isfile(path):
        raise Cannot("review-turns cannot judge: %s is missing or no regular file" % shown(what))
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as why:
        raise Cannot("review-turns cannot judge: %s cannot be read: %s" % (shown(what), why.strerror or why)) from None


def plan_of(slug, raw):
    """The plan's file name as the record RAW of the slug's attempt names it: the base name of `plan_ref`, as
    approve.sh reads it; a record that is no JSON or names no plan is Cannot."""
    try:
        name = os.path.basename(json.loads(raw)["plan_ref"])
    except (ValueError, KeyError, TypeError, RecursionError):
        raise Cannot("review-turns cannot judge: the record of %s is no JSON or names no plan" % shown(slug)) from None
    if not name or name.startswith("."):
        raise Cannot("review-turns cannot judge: the record of %s names no plan" % shown(slug))
    return name


def named(attempts, own, approval, session):
    """The attempt, other than OWN, whose approval names SESSION as its reviewer (receipt key `reviewer.session`), None
    when none does; Cannot when the attempts folder cannot be listed. A missing or malformed approval names nobody."""
    try:
        names = sorted(os.listdir(attempts))
    except OSError as why:
        raise Cannot("review-turns cannot judge: the attempts cannot be listed: %s" % (why.strerror or why)) from None
    for name in names:
        path = os.path.join(attempts, name, approval)
        if name == own or not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as handle:
                found = json.loads(handle.read(1000000))["reviewer"]["session"]
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            continue
        if found == session:
            return name
    return None


def check(plans, attempts, session, slugs, names):
    """The one rule: Refused, Cannot, or a return after one line per slug on stdout; NAMES: the profile's file names."""
    if not SID.fullmatch(session):
        raise Cannot("review-turns cannot judge: --session is not a session id")
    for slug in slugs:
        if not TOKEN.fullmatch(slug):
            raise Cannot("review-turns cannot judge: a slug is off approve.sh's token: %s" % shown(slug))
    record, approval, validator = names
    validator_raw = read(os.path.join(plans, validator), validator)
    sizes = []
    for slug in slugs:
        name = plan_of(slug, read(os.path.join(attempts, slug, record), "%s/%s" % (slug, record)))
        sizes.append((slug, count(validator_raw, read(os.path.join(plans, name), name))))
    large = [(slug, size) for slug, size in sizes if size > LIMIT]
    if large and len(slugs) > 1:
        raise Refused("review-turns refused: %s: its plan holds %d packets, more than %d, and %d slugs are given: %s"
                      % (shown(large[0][0]), large[0][1], LIMIT, len(slugs), RULE))
    if large:
        slug, size = large[0]
        used = named(attempts, slug, approval, session)
        if used:
            raise Refused("review-turns refused: %s: its plan holds %d packets, more than %d, and the approval of %s "
            "already names session %s as its reviewer: %s" % (shown(slug), size, LIMIT, shown(used), session, RULE))
    for slug, size in sizes:
        print("review-turns: %s: %d packet(s)" % (shown(slug), size))


def main(argv):
    """Exit status: 0 pass, 1 refused, 2 cannot judge or usage."""
    parser = argparse.ArgumentParser(prog="review_turns.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    for flag in ("--plans", "--attempts", "--session"):
        parser.add_argument(flag, required=True)
    parser.add_argument("slugs", nargs="+")
    args = parser.parse_args(argv)
    try:
        check(args.plans, args.attempts, args.session, args.slugs, tuple(os.environ[key] for key in KEYS))
    except KeyError as error:  # the profile is not in the environment, as approve.sh's loader exports it
        sys.stderr.write("review-turns cannot judge: the profile is not in the environment: %s is unset\n" % error)
        return 2
    except (Refused, Cannot) as error:
        sys.stderr.write(" ".join(str(error).split()) + "\n")
        return 1 if isinstance(error, Refused) else 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
