#!/usr/bin/env python3
"""plans_install.py WORKTREE PLAN... [--ack-validator] : install a project's plan validator, plans and index.

Run by an agent in a signer turn of `pipeline/pi-review.sh --turn`. It reads the profile through profile.load of WORKTREE and the policy file
the profile's `admission.policy` names from the profile's reviewed commit. The grammar comes from the policy's
`plan` table exactly as validate_plan.py's docstring defines: PLAN and PACKET are the inner text of the FIRST
capture group of `plan.id` and `plan.heading` -- a plain `(` group whose text carries no inline flag such as `(?m)`
and compiles bare; anything off that shape is refused and nothing is written. SECTION is `plan.section` verbatim.

Then, under `<evidence.root>/<evidence.tree>/<evidence.plans>`, it writes validate_plan.py (the checkout's copy
with the three `None` constants replaced), one copy of every PLAN named, and PLAN-INDEX.md: the signer's table
(signers/plan_approval.py reads the `validate_plan.py` row through _pinned_validator_sha256) with one row per plan.
A plan is installed only if the validator as installed passes it, and only once: a same-named file with other bytes
is refused -- a plan's bytes are never replaced. A validator that differs from the installed one moves the index's
pin only with --ack-validator; --as-written NAME (repeatable, a plan of the run) lists that plan's sha256 in the
validator's AS_WRITTEN and names it under the index table; the same bytes again need no ack. Name every plan on
each run: the index lists the plans of the run. Exit 0 installed, 1 refused, 2 usage. Standard library only.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402


class Refused(Exception):
    """The installer writes nothing: the message names why."""


def first_group(pattern):
    """The inner text of PATTERN's first capture group: from the first `(` that is neither escaped nor `(?`, to its
    balanced `)` with escapes skipped; None when the pattern holds no such group."""
    depth, start, i = 0, None, 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            i += 1
        elif char == "(":
            if start is None and pattern[i + 1:i + 2] != "?":
                start = i + 1
            depth += start is not None
        elif char == ")" and start is not None:
            depth -= 1
            if depth == 0:
                return pattern[start:i]
        i += 1
    return None


def grammar(table):
    """(PLAN, PACKET): the first capture group's inner text of the policy plan table's `id` and `heading`, of the
    shape validate_plan.py embeds; anything off the shape is refused."""
    values = []
    for key in ("id", "heading"):
        pattern = table.get(key)
        inner = first_group(pattern) if isinstance(pattern, str) else None
        if inner is None:
            raise Refused("the policy's plan.%s holds no capture group" % key)
        if re.search(r"\(\?[aiLmsux]", inner):
            raise Refused("the policy's plan.%s carries an inline flag inside its capture group" % key)
        try:
            re.compile(inner)
        except re.error:
            raise Refused("the policy's plan.%s group text does not compile bare" % key) from None
        values.append(inner)
    return values


def rendered(source, plan_id, packet, section, as_written=()):
    """validate_plan.py's source with its three None constants replaced by the grammar's texts, and AS_WRITTEN by the
    sorted sha256s of the plans accepted as written."""
    values = {"PLAN": plan_id, "PACKET": packet, "SECTION": section}
    source = re.sub(r"^(PLAN|PACKET|SECTION) = None$", lambda m: "%s = %r" % (m[1], values[m[1]]), source, flags=re.M)
    return re.sub(r"^AS_WRITTEN = \(\)$", lambda _: "AS_WRITTEN = %r" % (tuple(sorted(as_written)),), source,
                  flags=re.M)


def passes(validator_raw, plan_raw):
    """(exit status, stderr) of the validator as rendered, run isolated on a temp copy of the plan bytes."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, raw in (("validate.py", validator_raw), ("plan.md", plan_raw)):
            write(os.path.join(tmp, name), raw)
        run = subprocess.run([sys.executable, "-I", "-B", os.path.join(tmp, "validate.py"),
                              os.path.join(tmp, "plan.md")], capture_output=True, text=True, check=False)
    return run.returncode, run.stderr


def read_or_none(path):
    """The file's bytes, or None when it is not there yet."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def write(path, raw):
    with open(path, "wb") as handle:
        handle.write(raw)


def install(loaded, args, out=sys.stdout):
    """Read the policy, take the grammar, check the pin and every plan, then write; nothing before that."""
    values = loaded.values
    if not values["admission"]["policy"]:
        raise Refused("the profile names no [admission] policy: add one through a reviewed change")
    try:
        blob = profile.read_blob(loaded.common, loaded.commit, values["admission"]["policy"], values["name"])
        table = json.loads(blob.decode("utf-8"))["plan"]
    except (ValueError, KeyError, TypeError):
        raise Refused("%s holds no plan table" % values["admission"]["policy"]) from None
    plan_id, packet = grammar(table)
    try:
        section = table["section"]
        re.compile(section)
    except (KeyError, TypeError, re.error):
        raise Refused("the policy's plan.section is not a compiling pattern") from None
    bases = [os.path.basename(name) for name in args.plans]
    listed = set()
    for name in args.as_written:
        if name not in bases:
            raise Refused("%s is not a plan of this run" % name)
        raw = read_or_none(args.plans[bases.index(name)])
        if raw is None:
            raise Refused("cannot read %s" % name)
        listed.add(hashlib.sha256(raw).hexdigest())
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "validate_plan.py"), "rb") as handle:
        installed_raw = rendered(handle.read().decode("utf-8"), plan_id, packet, section, listed).encode("utf-8")
    evidence = values["evidence"]
    folder = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])
    validator = os.path.join(folder, evidence["plan_validator"])
    there = read_or_none(validator)
    if there is not None and there != installed_raw and not args.ack_validator:
        raise Refused("%s moves the pin only with --ack-validator" % evidence["plan_validator"])
    plans = []
    for name in args.plans:
        base = os.path.basename(name)
        if base in (evidence["plan_validator"], evidence["plan_index"]) or base in [item[0] for item in plans]:
            raise Refused("%s would overwrite the validator, the index or an earlier plan" % base)
        raw = read_or_none(name)
        if raw is None:
            raise Refused("cannot read %s" % name)
        status, stderr = passes(installed_raw, raw)
        if status != 0:
            raise Refused("%s is not a plan the validator passes: %s" % (base, " ".join(stderr.split())))
        there_plan = read_or_none(os.path.join(folder, base))
        if there_plan not in (None, raw):
            raise Refused("%s is installed with other bytes: a plan's bytes are never replaced" % base)
        plans.append((base, raw, there_plan is not None))
    os.makedirs(folder, exist_ok=True)
    for path, raw in ([(validator, installed_raw)] if there != installed_raw else []) + \
            [(os.path.join(folder, base), raw) for base, raw, exists in plans if not exists]:
        write(path, raw)
    rows = ["| name | sha256 |", "| --- | --- |",
            "| `%s` | `%s` |" % (evidence["plan_validator"], hashlib.sha256(installed_raw).hexdigest())]
    rows += ["| `%s` | `%s` |" % (base, hashlib.sha256(raw).hexdigest()) for base, raw, _ in plans]
    text = "\n".join(rows) + "\n"
    if args.as_written:
        text += "\nAccepted as written (earlier checks only): %s\n" % ", ".join(sorted(set(args.as_written)))
    write(os.path.join(folder, evidence["plan_index"]), text.encode("utf-8"))
    print("installed %s and %s in %s (%d plan(s))"
          % (evidence["plan_validator"], evidence["plan_index"], folder, len(plans)), file=out)
    return 0


def main(argv):
    """Exit status: 0 installed, 1 refused, 2 usage."""
    parser = argparse.ArgumentParser(description="install a project's plan validator, plans and index")
    parser.add_argument("worktree", help="a worktree of the project whose profile and policy are read")
    parser.add_argument("plans", nargs="+", metavar="PLAN", help="a plan file; installed under its basename")
    parser.add_argument("--ack-validator", action="store_true", help="install a validator that moves the pin")
    parser.add_argument("--as-written", action="append", default=[], metavar="NAME",
                        help="accept the named plan of this run by its exact bytes, with the earlier checks only")
    args = parser.parse_args(argv)
    try:
        install(profile.load(args.worktree), args)
    except (profile.Refusal, Refused, OSError) as error:
        sys.stderr.write("plans_install: " + " ".join(str(error).split()) + "\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
