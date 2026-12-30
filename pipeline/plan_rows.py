#!/usr/bin/env python3
"""plan_rows.py --worktree DIR [--format json|md]: print the rows of the plan index's Dataview block.

The index is a Dataview page: an install run writes one fenced `dataview` block into it, and this verb evaluates
that block outside Obsidian, so an agent reads the index by a command and never by opening the page. The page and
the pages the query selects are read from disk under the vault (`evidence.vault`, or, unset, the nearest ancestor
of `evidence.root` holding `.obsidian`), by
the one evaluator, `checks/dataview.py` in folder mode. Nothing is written.

`--format json`, the default, prints one line: a list of objects, one per row, keyed by the block's column labels.
`--format md` prints one markdown table, the evaluator's own cells. Only the page's first block is printed. Each
printed row gains a last `state`: the plan state rule's line (`plan_state.py`) for the row's `file` plus `.md`, `""`
when the row names no plan file; a block that has its own `state` column keeps it. The state is the rule's, worked
out from the records, apart from the page's own `status`. The output is built whole and then printed, so a failure
leaves stdout empty.

Exits: 0 the rows printed; 1 the page holds no block, or its query was refused; 2 usage, a profile that cannot be
read, or a store that cannot be read (no vault, no plans folder, no index page). Standard library only.

For a caller in this process: `rows(values)` returns the same rows, with no `state`, one dict per
row, from a profile's values.
`pins(text)` returns every row of TEXT's pin table, in page order, as `(name, sha256)` pairs, the validator's row
among them. It reads the text it is given and nothing else: it opens no file and hashes none, so pinned bytes that
drifted in the store change neither what it returns nor any exit. It raises ValueError on a pin table it cannot
read whole -- no header, no rule line under it, or a line before the first blank one that is no row. It never
guesses.
"""
import argparse
import importlib.util
import json
import os
import posixpath
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves the script's folder off sys.path

import profile  # noqa: E402

EVALUATOR = os.path.join(HERE, "checks", "dataview.py")
HEADER = "| name | sha256 |"
RULE = "| --- | --- |"
PIN = re.compile(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$")  # the row an install run writes, and only that
NO_BLOCK = "%s holds no dataview block: an install run writes it"
_LOADED = None


class Refused(Exception):
    """The verb cannot start: a profile or a store that cannot be read (exit 2)."""


class Failed(Exception):
    """The page holds no block, or its query was refused (exit 1)."""


def evaluator():
    """The `checks/dataview.py` module, loaded once: the one reader of a Dataview block in this tool."""
    global _LOADED
    if _LOADED is None:
        try:
            spec = importlib.util.spec_from_file_location("plan_rows_dataview", EVALUATOR)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except (OSError, ImportError, SystemExit) as error:
            raise Refused("the evaluator %s cannot be loaded (%s): this verb needs a whole checkout of the tool"
                          % (EVALUATOR, error)) from None
        _LOADED = module
    return _LOADED


def pins(text):
    """Every row of TEXT's pin table, in page order, as (name, sha256); ValueError on a table it cannot read whole."""
    lines = text.splitlines()
    if HEADER not in lines:
        raise ValueError("the text holds no %s table" % HEADER)
    start = lines.index(HEADER)
    if lines[start + 1:start + 2] != [RULE]:
        raise ValueError("the pin table holds no rule line under its header")
    out = []
    for line in lines[start + 2:]:
        if not line.strip():
            break
        found = PIN.match(line)
        if not found:
            raise ValueError("the pin table holds a line that is no row: %r" % line)
        out.append(found.groups())
    return out


def listable(folder):
    try:
        os.listdir(folder)
    except OSError:
        return False
    return True


def vault(evidence):
    """The project's vault, links resolved: `evidence.vault` when set; else the nearest ancestor of `evidence.root`
    (the root itself first) that holds an `.obsidian` folder, the search ending at the file system root; else the
    root. A link or a file named `.obsidian`, and an ancestor that cannot be read, are skipped."""
    root = os.path.realpath(os.path.expanduser(evidence["root"]))
    if evidence["vault"]:
        return os.path.realpath(os.path.expanduser(evidence["vault"]))
    here = root
    while True:
        marker = os.path.join(here, ".obsidian")
        if os.path.isdir(marker) and not os.path.islink(marker):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            return root
        here = parent


def matching(root, block, held):
    """How many pages the first Dataview BLOCK selects under ROOT, the pages on disk plus HELD ({name relative to ROOT
    with `/`: bytes}, which win over a file of the same name): the evaluator's own reading, nothing is written."""
    dataview = evaluator()
    try:
        links = dataview.icm.load_links()
        query = dataview.parse(dataview.icm.dataview_blocks(block)[0])
        folder = posixpath.normpath(query["folder"] or ".")
        names = sorted(name for name in set(dataview.disk_names(root, folder, links)) | set(held)
                       if name.endswith(".md") and (folder == "." or name.startswith(folder + "/"))
                       and not any(part.startswith(".") or part in links.SKIP for part in name.split("/")[:-1]))
        texts = [(name, held[name] if name in held else dataview.read_file(root, name, dataview.MAX_BYTES))
                 for name in names]
        pages = [(name, dataview.front(raw.decode("utf-8-sig", "replace"), links)) for name, raw in texts]
        return len(dataview.rows_of(query, pages, links)["rows"])
    except (dataview.icm.Cannot, dataview.icm.Start, dataview.Unsupported) as error:
        raise Failed(str(error)) from None


def places(values):
    """(vault, plans folder, index page) of a project, from its profile alone: no folder is read for this."""
    evidence = values["evidence"]
    root = os.path.expanduser(evidence["root"])
    vault_dir = vault(evidence)
    folder = os.path.join(root, evidence["tree"], evidence["plans"])
    return vault_dir, folder, os.path.join(folder, evidence["plan_index"])


def result(values):
    """The evaluator's reading of the first block of the project's plan index: {"columns": [...], "rows": [[...]]}."""
    dataview = evaluator()
    vault, folder, page = places(values)
    if not listable(vault):
        raise Refused("the vault %s cannot be read: the index's query is read from it" % vault)
    if not listable(folder):
        raise Refused("the plans folder %s cannot be read: an install run writes it" % folder)
    if not os.path.isfile(page):
        raise Refused("%s is not a readable file: an install run writes it" % page)
    here = os.path.realpath(page)
    if os.path.commonpath([vault, here]) != vault:
        raise Refused("%s lies outside the vault %s: no query of the vault can name it" % (here, vault))
    try:
        return dataview.evaluate(vault, os.path.relpath(here, vault), on_disk=True)[0]
    except dataview.icm.Start as error:
        raise Refused(str(error)) from None
    except dataview.icm.Cannot as error:
        raise Failed(NO_BLOCK % page if str(error).endswith("no dataview block") else str(error)) from None
    except dataview.Unsupported as error:
        raise Failed("unsupported clause: %s" % error) from None


def rows(values):
    """The rows of the project's plan index, one dict per row, keyed by the block's column labels."""
    found = result(values)
    return [dict(zip(found["columns"], row)) for row in found["rows"]]


def stated(found, lines):
    """FOUND (a result) with a last `state` column: LINES maps a plan file's name to its state line; a row whose
    `file` is no text or names no entry gets ""."""
    columns = found["columns"]
    at = columns.index("file") if "file" in columns else None
    names = [row[at] + ".md" if at is not None and isinstance(row[at], str) else None for row in found["rows"]]
    return {"columns": columns + ["state"],
            "rows": [list(row) + [lines.get(name, "")] for row, name in zip(found["rows"], names)]}


def main(argv):
    """Exit status: 0 the rows printed, 1 no block or a refused query, 2 usage, profile or store."""
    parser = argparse.ArgumentParser(prog="plan_rows.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--format", choices=("json", "md"), default="json")
    args = parser.parse_args(argv)
    try:
        import plan_state  # here only: the rule imports this module at its top
        values = profile.load(args.worktree).values
        found = result(values)
        if "state" not in found["columns"]:
            found = stated(found, {item["file"]: item["line"] for item in plan_state.of(values)["plans"]})
        out = evaluator().markdown([found]) if args.format == "md" else json.dumps(
            [dict(zip(found["columns"], row)) for row in found["rows"]]) + "\n"
    except profile.Refusal as error:
        sys.stderr.write("plan_rows cannot start: " + " ".join(str(error).split()) + "\n")
        return 2
    except Refused as error:
        sys.stderr.write("plan_rows cannot start: " + " ".join(str(error).split()) + "\n")
        return 2
    except Failed as error:
        sys.stderr.write("plan_rows failed: " + " ".join(str(error).split()) + "\n")
        return 1
    # a plan file whose name is not UTF-8 reaches a cell as a surrogate: it is escaped, never a traceback
    sys.stdout.write(out.encode("utf-8", "backslashreplace").decode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
