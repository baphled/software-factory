#!/usr/bin/env python3
"""release_notes.py FROM_TAG TO_REF --repo R --attempts DIR --evidence DIR --trailer NAME --out FILE

Release notes beside the changelog, never in it: each commit from FROM_TAG (empty: the first release) to TO_REF names its
packet through the metadata trailer; the trailer's folder is the packet's attempt, whose packet.json gives the packet
heading, and whose plan_ref file gives the plan title. One entry per packet (two commits of one packet are one entry);
a trailer to a missing or unreadable record is listed with its trailer, not dropped; a commit with no trailer is listed
by subject under "without a packet". Writes FILE (temp name, then rename) and nothing else: CHANGELOG.md, VERSION and
tags are never touched. Exit 0 written; 2 the commits could not be read or FILE could not be written.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

SEP, END = "<RN-FIELD>", "<RN-END>"  # printable, so a recorded command line reads


def commits(repo, start, end):
    rng = "%s..%s" % (start, end) if start else end
    out = subprocess.run(["git", "-C", repo, "log", "--no-merges", "--reverse", "--format=%h" + SEP + "%s" + SEP + "%B" + END, rng],
                         capture_output=True, text=True, errors="replace")
    if out.returncode:
        raise RuntimeError(out.stderr.strip() or "git log failed")
    for chunk in out.stdout.split(END):
        if chunk.strip():
            short, subject, body = chunk.strip("\n").split(SEP, 2)
            if not subject.startswith("chore(release):"):
                yield short, subject, body


def trailer_value(body, name):
    found = re.findall(r"^%s:[ \t]*(\S.*?)\s*$" % re.escape(name), body, re.M)
    return found[-1] if found else ""


def inside(root, path):
    root = os.path.realpath(root)
    return os.path.commonpath([root, os.path.realpath(path)]) == root


def plan_title(evidence, ref):
    """The plan's first heading; the file name when it has none; None when the file cannot be read. A plan_ref is
    `<scheme>:/<tree>/<path in the tree>` and the evidence folder is that tree, whatever the project names it."""
    parts = ref.split(":/", 1)[-1].strip("/").split("/", 1)
    path = os.path.join(evidence, parts[1] if len(parts) > 1 else "")
    try:
        if len(parts) < 2 or not inside(evidence, path):
            return None
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("# "):
                    return line[2:].strip()
    except (OSError, ValueError):
        return None
    return os.path.basename(path)


def packet(attempts, trailer, evidence):
    """(slug, heading, plan title) for the trailer, or (slug, None, None) when the record is missing or unreadable."""
    slug = os.path.basename(os.path.dirname(trailer)) or trailer
    try:
        if not inside(attempts, os.path.join(attempts, slug)) or slug in (".", ".."):
            raise ValueError(slug)
        with open(os.path.join(attempts, slug, "packet.json"), encoding="utf-8") as handle:
            record = json.load(handle)
        title = str(record["title"]).strip()
        if not isinstance(record["title"], str) or not title:
            raise ValueError("no title")
        return slug, title, plan_title(evidence, str(record.get("plan_ref", ""))) or "plan not found"
    except (OSError, ValueError, KeyError, TypeError):
        return slug, None, None


def build(args):
    entries, missing, bare = {}, {}, []
    for short, subject, body in commits(args.repo, args.from_tag, args.to_ref):
        trailer = trailer_value(body, args.trailer)
        if not trailer:
            bare.append("- %s (%s)" % (subject, short))
            continue
        slug, heading, plan = packet(args.attempts, trailer, args.evidence)
        if heading is None:
            missing.setdefault(slug, [trailer, []])[1].append(short)
        else:
            entries.setdefault(slug, [heading, plan, []])[2].append(short)
    lines = ["# Release notes: %s to %s" % (args.from_tag or "the start", args.to_ref), ""]
    for slug, (heading, plan, shorts) in entries.items():
        lines.append("- %s (plan: %s; packet record %s; %s)" % (heading, plan, slug, ", ".join(shorts)))
    if missing:
        lines += ["", "## Packet record not found", ""]
        lines += ["- %s: %s (%s)" % (slug, trailer, ", ".join(shorts)) for slug, (trailer, shorts) in missing.items()]
    if bare:
        lines += ["", "## Without a packet", ""] + bare
    return "\n".join(lines) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("from_tag", "to_ref"):
        parser.add_argument(name)
    for name in ("repo", "attempts", "evidence", "trailer", "out"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    tmp = None
    try:
        text = build(args)
        handle, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(args.out)), prefix=".release-notes.")
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, args.out)
    except (OSError, RuntimeError) as error:
        print("release notes: %s" % error, file=sys.stderr)
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
