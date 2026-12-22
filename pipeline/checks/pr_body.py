#!/usr/bin/env python3
"""pr_body.py: a pull request body must follow the template: every `## ` heading of it, in order, each with text.

  pr_body.py --file BODY [--template FILE]

The headings are the `## ` lines of --template (default: What, Why, How it is checked, Not in this change, the
headings of `.github/pull_request_template.md`). HTML comments are removed first, so an unfilled template fails.
A body that starts with a front-matter block (what `front_matter.split` reads as one) is refused: the body goes to the
forge as written.
Standard library only; no home, no network.

Exits: 0 the body follows the template; 1 a heading is missing, duplicated, out of order or empty, or the body starts
with a front-matter block (one line each on stderr); 2 the body or the template cannot be read, or the template has no headings.
"""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True  # the check writes nothing, not even a cache of the reader
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # python3 -I leaves it off
import front_matter  # noqa: E402  (the one reading of front matter)

DEFAULT = ("What", "Why", "How it is checked", "Not in this change")
COMMENT = re.compile(r"<!--.*?-->", re.S)
MAX_BYTES = 1 << 20


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(MAX_BYTES)
    except (OSError, ValueError) as error:
        print("pr_body: cannot read %s: %s" % (path, getattr(error, "strerror", None) or error), file=sys.stderr)
        sys.exit(2)


def headings(template):
    found = [line[3:].strip() for line in COMMENT.sub("", template).splitlines() if line.startswith("## ")]
    if not found:
        print("pr_body: the template has no `## ` headings", file=sys.stderr)
        sys.exit(2)
    return found


def problems(body, wanted):
    """`missing:`/`empty:` lines for a body against the wanted headings (in order)."""
    sections, current, dupes = {}, None, []
    for line in COMMENT.sub("", body).splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            if current in sections:
                dupes.append("duplicate: ## " + current)
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    out = list(dupes)
    order = [name for name in sections if name in wanted]
    for name in wanted:
        if name not in sections:
            out.append("missing: ## " + name)
        elif not "".join(sections[name]).strip():
            out.append("empty: ## " + name)
    if not out and order != list(wanted):
        out.append("out of order: expected " + ", ".join(wanted))
    return out


def starts_with_block(body):
    try:
        return front_matter.split(body)[1] != body
    except ValueError:  # only a block's values are parsed, so there is a block
        return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True)
    parser.add_argument("--template")
    args = parser.parse_args(argv)
    wanted = headings(read(args.template)) if args.template else list(DEFAULT)
    body = read(args.file)
    found = problems(body, wanted)
    if starts_with_block(body):
        found.insert(0, "front matter: the body starts with a front-matter block")
    for line in found:
        print(line, file=sys.stderr)
    if not found:
        print("PASS: the pull request body follows the template")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
