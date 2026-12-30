"""The Decisions topic pages read into entries that say whether they count, and the entries that name an item.

A library: it reads only the regular `*.md` files directly in the folder it is given (not CONTEXT.md or register.md),
and writes, runs and prints nothing. An entry starts at a numbered bold line (`1. **`), a `## ` heading or a bold
bullet (`- **`) at the start of a line, and runs to the next start. It counts when its page has `status: active`, it is
not superseded or proposed, and it quotes the owner's words. Text is matched as text, never run or used as a path."""
import os
import re
import stat
from typing import NamedTuple

START = re.compile(r"([0-9]+)\. \*\*|## |- \*\*")
SKIP = ("CONTEXT.md", "register.md")
NONE = re.compile(r"\s*(?:- )?owner's words: none\b", re.I)
STATUS = re.compile(r"\s*(?:- )?Status:")
PROPOSED = re.compile(r"\bproposed\b", re.I)
WORDS = re.compile(r'owner.*"', re.I)
PHRASES = ("not bet", "not yet", "stays awaiting", "direction", "on hold", "exploration", "consider", "none adopted",
           "parked", "until weighed", "went to intake")


class Unreadable(Exception):
    """A decision page or folder that cannot be read; its text names it."""


class Entry(NamedTuple):
    page: str  # the page's file name
    name: str
    text: str
    counts: bool
    why_not: str | None


def _active(lines):
    if lines[0] != "---" or "---" not in lines[1:]:
        return False  # no front matter, or one that never closes
    return "status: active" in lines[:lines.index("---", 1)]


def _name(line, start, number):
    if start.group(1):
        return "entry %s, line %d" % (start.group(1), number)
    text = line[start.end():]
    if line.startswith("-"):
        text = text.split("**")[0]
        text = text[:-1] if text.endswith(".") else text
    return '"%s"' % " ".join(text.split())[:80]


def _why_not(lines, active):
    if "superseded by:" in "\n".join(lines).lower():
        return "superseded"
    if PROPOSED.search(lines[0]) or any(STATUS.match(x) and PROPOSED.search(x) for x in lines):
        return "proposed"
    if any(NONE.match(x) for x in lines) or not any(WORDS.search(x) for x in lines):
        return "no owner's words quoted"
    return None if active else "its page is not active"


def _page(folder, name):
    path = os.path.join(folder, name)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return []
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().split("\n")
    except (OSError, UnicodeDecodeError):
        raise Unreadable("the decision page %s" % name)
    active = _active(lines)
    starts = [(n, m) for n, line in enumerate(lines) if (m := START.match(line))]
    ends = [n for n, _ in starts[1:]] + [len(lines)]
    found = []
    for (n, m), end in zip(starts, ends):
        body = lines[n:end]
        why = _why_not(body, active)
        found.append(Entry(name, _name(lines[n], m, n + 1), "\n".join(body), why is None, why))
    return found


def entries(folder):
    """Every entry of every topic page, pages by file name, entries in file order; a missing folder gives []."""
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        return []
    except OSError:
        raise Unreadable("the decision folder %s" % folder)
    return [e for name in names if name.endswith(".md") and name not in SKIP for e in _page(folder, name)]


def naming(found, ident):
    """The entries whose text holds `ident`, or its part after the date when that part has three words or more,
    whole (bounded by the text's ends or a character outside a-z0-9-), case as written; each entry once."""
    if not ident:
        return []
    part = ident[11:] if re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-", ident) else ""  # the part after a date
    terms = [ident] + ([part] if part.count("-") >= 2 else [])
    found_in = re.compile(r"(?<![a-z0-9-])(?:%s)(?![a-z0-9-])" % "|".join(map(re.escape, terms)))
    return [entry for entry in found if found_in.search(entry.text)]


def doubt(entry):
    """The first doubt phrase (list order) held whole in the entry's text, case-free; or None."""
    text = " ".join(entry.text.lower().split())
    return next((p for p in PHRASES if re.search(r"\b%s\b" % p, text)), None)
