"""front_matter.py: one reading of a document's front matter and first body line, and the one rule for which files
of a job folder are job documents. Text in, text out, no process. Standard library and the tool's own reader, which
is loaded once, on the first use.

split(text) -> (keys, body): a leading line `---`, the lines after it and the next line `---` are the block, broken
on newlines only. Its keys are read by the Dataview reader itself (checks/dataview.py, loaded by path on first use).
No leading or no closing `---` is no front matter and no error: no keys, the whole text as the body.
first_line(text): the body's first line, the same for both.
render(keys) -> text: the block, in the given order, a list inline. ValueError naming the key, before any text, for
a key that is not lower-case letters, a control character or newline, a text with a leading `-`, a number that would
not read back, or a value that is not text, number, boolean, null or a flat list. Text the reader would misread is
quoted; any value that would not read back is refused.
is_job_document(name): NAME, a path relative to its job folder, is a `.md` file directly in it whose lower-case name
is not claim.md (its mtime is the claim heartbeat), pr-body.md or body.md (sent to the forge as written) and holds
neither `prompt` nor `brief`. A separator, `..`, control character, non-text or empty stem is no."""
import importlib.util
import json
import math
import os
import re

CONTROL = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029]")
RENDER_KEY = re.compile(r"[a-z]+")
RESERVED = ",[]{}#&*!|>%@`'\""
EXEMPT = ("claim.md", "pr-body.md", "body.md")
_READER = []


class _Whole:
    """The `links` argument of the Dataview reader's `front`: the block is the text it is given."""

    @staticmethod
    def front_matter(text):
        return (text,)


def _keys(lines):
    """The Dataview reader's reading (checks/dataview.py, loaded by path from the real file's folder: the one reader)
    of the block LINES."""
    if not _READER:
        try:
            spec = importlib.util.spec_from_file_location("front_matter_dataview", os.path.join(
                os.path.dirname(os.path.realpath(__file__)), "checks", "dataview.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except (OSError, ImportError, SystemExit) as error:
            raise RuntimeError("front_matter: the Dataview reader cannot be loaded ({0!r})".format(error)) from None
        _READER.append(module)  # only a module that loaded whole is kept
    return _READER[0].front("\n".join(lines), _Whole)


def split(text):
    """(keys, body) of TEXT: the front-matter keys in file order, and the text after the block."""
    lines = text.split("\n")
    if lines[0].rstrip("\r") != "---":
        return {}, text
    for end in range(1, len(lines)):
        if lines[end].rstrip("\r") == "---":
            return _keys([line.rstrip("\r") for line in lines[1:end]]), "\n".join(lines[end + 1:])
    return {}, text


def first_line(text):
    """The first line of TEXT's body, without its line end."""
    body = split(text)[1]
    return body.split("\n", 1)[0].rstrip("\r")


def _reads_back(text, value, inline=False):
    """Whether the Dataview reader reads TEXT, written as a value, as VALUE (same type)."""
    line = "k: [{0}]".format(text) if inline else "k: {0}".format(text)
    got = _keys([line]).get("k")
    got = got[0] if inline and isinstance(got, list) and len(got) == 1 else got
    return type(got) is type(value) and got == value


def _atom(key, value, inline):
    """One value as one-line YAML that `split` reads back as VALUE; ValueError naming KEY when it cannot."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        try:
            text = repr(value)
        except ValueError:  # an int past Python's digit limit
            text = "-"
        if (isinstance(value, float) and not math.isfinite(value)) or not _reads_back(text, value):
            raise ValueError("front-matter {0}: the number {1} does not read back".format(key, text))
        return text
    if not isinstance(value, str):
        raise ValueError("front-matter {0}: a {1} is not a scalar or flat list".format(key, type(value).__name__))
    if value.startswith("-") or CONTROL.search(value):
        raise ValueError("front-matter {0} holds a control character or starts with -".format(key))
    plain = (value != "" and value == value.strip() and value[0] not in RESERVED and ": " not in value
             and not re.match(r"[-?:]( |$)", value)
             and " #" not in value and not value.endswith(":")
             and not (inline and re.search("[][{},'\"]", value)) and _reads_back(value, value, inline))
    return value if plain else json.dumps(value, ensure_ascii=False)


def render(keys):
    """The front-matter block of KEYS, in order; ValueError naming the key, with no text, when any is refused."""
    lines = ["---"]
    for key, value in keys.items():
        if not isinstance(key, str) or not RENDER_KEY.fullmatch(key):
            raise ValueError("front-matter key {0!r} is not lower-case letters".format(key))
        if isinstance(value, list):
            lines.append("{0}: [{1}]".format(key, ", ".join(_atom(key, item, True) for item in value)))
        else:
            lines.append("{0}: {1}".format(key, _atom(key, value, False)))
        if json.dumps(_keys(lines[-1:]).get(key, "missing")) != json.dumps(value):
            raise ValueError("front-matter {0} does not read back as written".format(key))
    return "\n".join(lines + ["---", ""])


def is_job_document(name):
    """True when NAME, a path relative to its job folder, is a job document; see the module docstring."""
    if not isinstance(name, str) or CONTROL.search(name) or re.search(r"[/\\]|\.\.", name):
        return False
    lower = name.lower()
    return lower.endswith(".md") and lower != ".md" and lower not in EXEMPT and not re.search("prompt|brief", lower)
