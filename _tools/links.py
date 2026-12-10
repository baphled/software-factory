#!/usr/bin/env python3
"""List every relative link and input path that does not resolve. Exit 1 if there are any.

Copy to _tools/ in a workspace and run from anywhere:
    python -I _tools/links.py [ROOT] [--skip FOLDER ...] [--graph FILE]
ROOT defaults to the folder that holds _tools/. Standard library only.
Copied from the ICM skill (RinDig/icm-architect, https://github.com/RinDig/icm-architect), MIT license. One change:
a `$VAR` placeholder (a shell variable in a path, such as `$W/$K.sid`) is skipped like a {placeholder}.

Checks every .md file outside dot-folders, node_modules/, _archive/, _templates/, raw/ and any
folder named with --skip:
  - markdown links [text](path), .md paths in consumes: / produces: frontmatter, and import
    lines such as @AGENTS.md (the one-line pointers CLAUDE.md and GEMINI.md hold).
    Web links, #anchors, {placeholders}, $VARs and [[wikilinks]] are not checked.
  - backticked paths in list items under an Inputs heading, relative to the file or to ROOT.
    A reference (every-run) input must exist; any other input passes if its folder exists,
    since this run's output may not be made yet.
Fenced code blocks are skipped.

--graph FILE also writes the graph it walked, one JSON object per line: first the root (relative
to FILE), then each file (path, type, title, description, tags) and each link between .md files.
viz.py draws it.
"""
import json
import os
import re
import sys
import urllib.parse
from collections import namedtuple
from pathlib import Path

Scan = namedtuple("Scan", "files checked broken nodes edges")
SKIP = {"node_modules", "_archive", "_templates", "raw"}
LINK = re.compile(r"\[[^\]]*\]\((<[^>]+>|[^)\s]+)\)")
TICK = re.compile(r"`([^`\s]+)`")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LINK_KEYS = re.compile(r"^(?:consumes|produces):\s*(.+)$", re.M)
IMPORT = re.compile(r"^@(\S+\.md)\s*$")


def front_matter(text):
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[3:end], text[end + 4:]
    return "", text


def field(front, name):
    m = re.search(rf"^{name}:\s*(.+)$", front, re.M)
    if not m:
        return ""
    v = m.group(1).strip()
    if v[:1] not in "\"'":
        v = re.split(r"\s+#", v, maxsplit=1)[0]  # drop a YAML comment
    if len(v) > 1 and v[0] == v[-1] == '"':
        try:
            return json.loads(v)  # YAML double quotes allow \u escapes
        except ValueError:
            return v[1:-1]
    return v[1:-1] if len(v) > 1 and v[0] == v[-1] == "'" else v


def lines_outside_fences(body):
    fence = None
    for line in body.splitlines():
        s = line.lstrip()
        if s.startswith("```") or s.startswith("~~~"):
            mark = s[:3]
            fence = None if fence == mark else (fence or mark)
            continue
        if fence is None:
            yield line


def looks_like_path(s):
    if any(c in s for c in "{}<>*?|$") or re.match(r"^[a-z]+:", s):
        return False
    return "/" in s or bool(re.search(r"\.\w{1,5}$", s))


def scan(root, skip=(), tracked=None):
    """Walk the .md files under root and return Scan(files, checked, broken, nodes, edges); prints nothing.

    tracked=None reads the folder as the command line always has. With tracked (a set of root-relative POSIX paths,
    as `git ls-files` lists them) the pages are the tracked .md files; a target exists only if it is tracked or is a
    folder holding a tracked file; one that resolves outside root is broken "(leaves the root)" and an existing but
    untracked one "(not tracked)"; `@/x.md` and `@~/x.md` imports are checked, not skipped.
    """
    root, skip = Path(root).resolve(), set(SKIP) | set(skip)

    def skipped(parts):
        return any(p.startswith(".") or p in skip for p in parts[:-1])

    if tracked is None:
        found = [f for f in root.rglob("*.md") if not skipped(f.relative_to(root).parts)]
    else:
        found = [root / t for t in tracked if t.endswith(".md") and not skipped(Path(t).parts)]
    files = sorted(found)
    broken, nodes, edges, checked = [], [], [], 0

    def where(path):
        """The root-relative POSIX path of path, or None when it is outside root."""
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            return None

    def present(rel, folder_ok=False):
        """Tracked mode: rel is tracked, or a folder holding a tracked file (folder_ok: or its folder does)."""
        if rel == "." or rel in tracked or any(t.startswith(rel + "/") for t in tracked):
            return True
        return folder_ok and (lambda d: d in (".", "") or any(t.startswith(d + "/") for t in tracked))(
            rel.rpartition("/")[0] or ".")

    def link(f, rel, target):
        nonlocal checked
        if re.match(r"^[a-z]+:", target) or target.startswith("#") or "{" in target or "$" in target:
            return  # web link, anchor, or a template's {placeholder} or $VAR
        checked += 1
        path = (f.parent / urllib.parse.unquote(target.split("#")[0])).resolve()
        if tracked is None:
            exists, inside = path.exists(), True
        else:
            inside = where(path)
            exists = inside is not None and present(inside)
        if not exists:
            note = ""
            if tracked is not None:
                note = " (leaves the root)" if inside is None else " (not tracked)" if path.exists() else ""
            broken.append(f"{rel}: {target}{note}")
        elif path.suffix == ".md" and path != f.resolve():
            try:
                edges.append((rel, Path(os.path.relpath(path, root)).as_posix()))
            except ValueError:  # another drive
                pass

    for f in files:
        rel = f.relative_to(root).as_posix()
        front, body = front_matter(f.read_text(encoding="utf-8-sig", errors="replace"))
        for m in LINK_KEYS.finditer(front):
            for target in re.findall(r"[^\s\[\],\"']+\.md\b", m.group(1)):
                link(f, rel, target)
        title = field(front, "title")
        in_inputs = False
        for line in lines_outside_fences(body):
            h = HEADING.match(line)
            if h:
                in_inputs = h.group(2).strip().lower() == "inputs"
                title = title or (h.group(2) if h.group(1) == "#" else "")
                continue
            imp = IMPORT.match(line.strip())
            if imp and tracked is not None and re.match(r"^(~|/|[A-Za-z]:)", imp.group(1)):
                checked += 1
                broken.append(f"{rel}: {imp.group(1)} (leaves the root)")
            elif imp and not re.match(r"^(~|/|[A-Za-z]:)", imp.group(1)):  # home or absolute paths aren't the tree's
                link(f, rel, imp.group(1))
            for m in LINK.finditer(line):
                link(f, rel, m.group(1)[1:-1] if m.group(1).startswith("<") else m.group(1))
            if in_inputs and re.match(r"\s*[-*]\s", line):
                strict = "reference" in line.lower()  # every-run inputs must already exist
                for m in TICK.finditer(line):
                    p = m.group(1)
                    if not looks_like_path(p):
                        continue
                    checked += 1
                    hits = [(f.parent / p).resolve(), (root / p).resolve()]
                    if tracked is None:
                        if not any(h.exists() or (not strict and h.parent.is_dir()) for h in hits):
                            broken.append(f"{rel}: input `{p}`")
                    elif not any(where(h) is not None and present(where(h), not strict) for h in hits):
                        out = " (leaves the root)" if all(where(h) is None for h in hits) else ""
                        broken.append(f"{rel}: input `{p}`{out}")
        nodes.append({"node": rel, "type": field(front, "type"), "title": title or f.stem,
                      "description": field(front, "description"), "tags": field(front, "tags")})

    return Scan([f.relative_to(root).as_posix() for f in files], checked, broken, nodes, edges)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    args, skip, graph_out = sys.argv[1:], set(), None
    while "--skip" in args:
        i = args.index("--skip")
        skip.add(args[i + 1])
        del args[i:i + 2]
    if "--graph" in args:
        i = args.index("--graph")
        graph_out = Path(args[i + 1]).resolve()
        del args[i:i + 2]
    root = Path(args[0]).resolve() if args else Path(__file__).resolve().parent.parent
    files, checked, broken, nodes, edges = scan(root, skip)
    if graph_out:
        try:
            where = Path(os.path.relpath(root, graph_out.parent)).as_posix()
        except ValueError:  # another drive
            where = root.as_posix()
        with graph_out.open("w", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({"root": where}) + "\n")
            for n in nodes:
                out.write(json.dumps(n, ensure_ascii=False) + "\n")
            for a, b in dict.fromkeys(edges):
                out.write(json.dumps({"edge": [a, b]}, ensure_ascii=False) + "\n")

    for b in broken:
        print(b)
    print(f"{len(files)} files, {checked} links and inputs checked, {len(broken)} broken")
    sys.exit(1 if broken else 0)


if __name__ == "__main__":
    main()
