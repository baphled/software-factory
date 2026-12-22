#!/usr/bin/env python3
"""pr_body.py: a pull request body must follow the template: every `## ` heading of it, in order, each with text,
and it must carry no front matter.

  pr_body.py --file BODY [--template FILE]

The headings are the `## ` lines of --template (default: What, Why, How it is checked, Not in this change, the
headings of `.github/pull_request_template.md`). HTML comments are removed first, so an unfilled template fails.
A body that starts with a front-matter block is refused: what counts as a block is what `split` of
`pipeline/front_matter.py` reads in the text as this check reads it (text mode, at most 1 MiB): a first line `---`
and any later line `---`, whatever stands between them.
Standard library and that reader, loaded by path; no home, no network.

Exits: 0 the body follows the template; 1 a front-matter block leads the body, or a heading is missing, out of order
or empty (one `front matter:`/`missing:`/`empty:` line each on stderr); 2 the body or the template cannot be read,
the template has no headings, or the front-matter reader cannot be loaded.
"""
import argparse
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = ("What", "Why", "How it is checked", "Not in this change")
COMMENT = re.compile(r"<!--.*?-->", re.S)
MAX_BYTES = 1 << 20
FRONT_MATTER = os.path.join(os.path.dirname(HERE), "front_matter.py")
BLOCK = "front matter: the body starts with a front-matter block; the pull request body carries none"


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


def leading_block(body):
    """True when the front-matter reader reads a leading block in BODY (its body is not the whole text)."""
    sys.dont_write_bytecode = True  # a check writes nothing, not even a bytecode cache beside itself
    try:
        # python3 -I keeps the folder off sys.path: the reader is loaded by its path
        spec = importlib.util.spec_from_file_location("front_matter", FRONT_MATTER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.split(body)[1] != body
    except (OSError, RuntimeError, SyntaxError) as error:
        print("pr_body: cannot read %s: %s" % (FRONT_MATTER, error), file=sys.stderr)
        sys.exit(2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True)
    parser.add_argument("--template")
    args = parser.parse_args(argv)
    wanted = headings(read(args.template)) if args.template else list(DEFAULT)
    body = read(args.file)
    found = ([BLOCK] if leading_block(body) else []) + problems(body, wanted)
    for line in found:
        print(line, file=sys.stderr)
    if not found:
        print("PASS: the pull request body follows the template")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
