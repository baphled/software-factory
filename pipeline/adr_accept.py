#!/usr/bin/env python3
"""adr_accept.py: a design review's saved ACCEPT sets one numbered store ADR to accepted.

  adr_accept.py ADR_FILE REPLY [--worktree DIR]

ADR_FILE is a `.md` file directly in a folder named `ADRs`, its front matter holding one `adr: ADR-NNNN` and one `status:`
line; REPLY is a saved design-review reply that `design_verdict.accepted` counts for that number. The file then gets
`status: accepted`, `review: design review DAY, ACCEPT (PATH)` (added after `status:` when absent), `updated: DAY` and
`* Status: accepted` (each only where its line exists); DAY is the reader's day, PATH is REPLY relative to the store root
(four folders above ADR_FILE) when under it, else absolute. A draft (`adr: none`, a file name of lower-case letters, digits
and `-`, a `# ` heading before the first `## `) is keyed by its file name and, once REPLY accepts it, takes `ADR-NNNN`, one
more than the highest number of: the `NNNN-*.md` names and the other files' `adr:` lines in its folder, and the
`NNNN-*.md` names of the profile's `adr.dir` at DIR's HEAD (DIR: the top level of a worktree); its `adr:` line and heading
carry it, its name stays. Every other byte and the mode are kept. Exits: 0 accepted, or already accepted (REPLY unread); 1 a
condition fails, nothing written (not in `ADRs`, a status but `proposed`, a draft without `--worktree`, a heading or a
valid name, 9999 taken, two Status bullets or `review:` lines, REPLY refused); 2 an input is unusable (usage, link, not
UTF-8, a `\r`, bad front matter, `adr:` or REPLY path, a folder file, DIR, `git` or the profile) or cannot be written, through
a temporary file renamed over ADR_FILE and removed on any error or interrupt. One stderr line each. Starts no process but
a draft's `git` reads."""
import os
import re
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "checks")]

import adr  # noqa: E402  (the ADR gate: `status_lines`, `entries`, `start`)
import design_verdict  # noqa: E402
import plan_adrs  # noqa: E402
import profile  # noqa: E402


class Stop(Exception):
    """A condition fails: args are the exit code and the one stderr line."""


def front(lines, names):
    """(the closing `---`'s index or 0, {name: [line numbers of its `name:` lines]}) of the front matter of LINES."""
    end = lines.index("---", 1) if lines[0] == "---" and "---" in lines[1:] else 0
    return end, {name: [n for n in range(1, end) if lines[n].startswith(name + ":")] for name in names}


def load(path):
    """(lines, {key: [line numbers]} of the front matter, mode bits) of ADR_FILE; Stop(2) when unusable."""
    seen = os.lstat(path)
    if not stat.S_ISREG(seen.st_mode) or not path.endswith(".md"):
        raise Stop(2, "%s is not a regular .md file" % path)
    with open(path, "rb") as handle:
        text = handle.read().decode("utf-8")
    lines = text.split("\n")
    end, keys = front(lines, ("adr", "status", "review", "updated"))
    if "\r" in text:
        raise Stop(2, "%s holds a carriage return" % path)
    if not end or len(keys["adr"]) != 1 or len(keys["status"]) != 1:
        raise Stop(2, "%s lacks front matter with one adr: and one status: line" % path)
    return lines, keys, stat.S_IMODE(seen.st_mode)


def write(path, text, mode):
    """TEXT over PATH through a temporary file beside it, removed on any error or interrupt."""
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".adr_accept.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def heading(lines):
    """The index of the first `# ` heading after the front matter and before the first `## ` heading, else None."""
    for n in range(lines.index("---", 1) + 1, len(lines)):
        if lines[n].startswith(("# ", "## ")):
            return n if lines[n][1] == " " else None


def stored(folder, skip):
    """The numbers FOLDER claims: its `NNNN-*.md` names, and the `adr:` line of every other regular `.md` but SKIP."""
    found = []
    for name in os.listdir(folder):
        full, number = os.path.join(folder, name), adr.NAME.fullmatch(name)
        if number:
            found.append(int(number.group(1)))
        elif name.endswith(".md") and name != skip and stat.S_ISREG(os.lstat(full).st_mode):
            try:
                with open(full, "rb") as handle:
                    lines = handle.read().decode("utf-8").split("\n")
            except (OSError, ValueError) as error:
                raise Stop(2, "%s: %s" % (full, error)) from None
            values = [lines[n][4:].strip() for n in front(lines, ("adr",))[1]["adr"]]
            if len(values) > 1 or not all(re.fullmatch(r"ADR-[0-9]{4}|none", value) for value in values):
                raise Stop(2, "%s: its adr: line is not one none or ADR-NNNN" % full)
            found += [int(value[4:]) for value in values if value != "none"]
    return found


def held(worktree):
    """The numbers of the profile's ADR folder at WORKTREE's HEAD (none when it names none); Stop(2) when it cannot be read."""
    try:
        adr.start(worktree)
        commit = plan_adrs.commit_of(worktree)
        try:
            folder = profile.load_at(worktree, commit)[0]["adr"]["dir"]
        except (profile.Refusal, OSError, KeyError, TypeError) as error:
            raise ValueError("the profile cannot be read: %s" % error) from None
        tree = adr.entries(worktree, commit, folder) if folder else {}
    except (adr.Start, adr.Cannot, OSError, ValueError) as error:
        raise Stop(2, error) from None
    return [int(number.group(1)) for number in (adr.NAME.fullmatch(name) for name, (mode, _, _) in tree.items() if mode in adr.REGULAR) if number]


def accept(path, reply, worktree=None):
    lines, keys, mode = load(path)
    number, status = (lines[keys[key][0]].split(":", 1)[1].strip() for key in ("adr", "status"))
    status = status.lower()
    if not re.fullmatch(r"ADR-[0-9]{4}|none", number):
        raise Stop(2, "adr: %s is neither none nor ADR-NNNN" % number)
    if any(ord(char) < 32 or ord(char) == 127 for char in reply):
        raise Stop(2, "the REPLY path holds a control character")
    if os.path.basename(folder := os.path.dirname(os.path.abspath(path))) != "ADRs":
        raise Stop(1, "%s is not directly in a folder named ADRs" % path)
    if status == "accepted":
        return "%s (%s) already accepted; ADRs/INDEX.md was not changed" % (os.path.basename(path), number)
    bullets, name = [n for n, _, _ in adr.status_lines(lines)], os.path.basename(path)[:-3]
    draft, top = number == "none", heading(lines)
    for fault, wrong in ((status != "proposed", "the status is %s, not proposed" % status),
                         (draft and not re.fullmatch("[a-z0-9-]+", name), "a draft's file name is not lower-case letters, digits and -"),
                         (draft and worktree is None, "a draft takes its number from the repository: give --worktree DIR"),
                         (draft and top is None, "a draft has no # heading before the first ## heading"),
                         (len(bullets) > 1, "Status bullets on lines %s" % bullets),
                         (len(keys["review"]) > 1, "more than one review: line")):
        if fault:
            raise Stop(1, "%s: %s" % (path, wrong))
    try:
        day = design_verdict.accepted(reply, name if draft else number)
    except design_verdict.Refused as refused:
        raise Stop(1, str(refused)) from None
    root, shown = os.path.dirname(os.path.dirname(os.path.dirname(folder))), os.path.abspath(reply)
    shown = os.path.relpath(shown, root) if shown.startswith(root + os.sep) else shown
    new, row = list(lines), "review: design review %s, ACCEPT (%s)" % (day, shown)
    if draft:
        taken = max(held(worktree) + stored(folder, os.path.basename(path)), default=0) + 1
        if taken > 9999:
            raise Stop(1, "%s: no ADR number is free, 9999 is taken" % path)
        number = "ADR-%04d" % taken
        new[keys["adr"][0]], new[top] = "adr: " + number, "# %s: %s" % (number, lines[top][2:])
    for n, text in [(b - 1, "* Status: accepted") for b in bullets] + [(n, "updated: " + day) for n in keys["updated"]]:
        new[n] = text
    new[keys["status"][0]] = "status: accepted" + ("" if keys["review"] else "\n" + row)  # a new review: line follows it
    for n in keys["review"]:
        new[n] = row
    write(path, "\n".join(new), mode)
    return "%s accepted as %s; ADRs/INDEX.md was not changed" % (os.path.basename(path), number)


def main(argv):
    try:
        worktree = argv[3] if len(argv) == 4 and argv[2] == "--worktree" else None
        if len(argv) != (4 if worktree is not None else 2):
            raise Stop(2, "usage: adr_accept.py ADR_FILE REPLY [--worktree DIR]")
        print(accept(*argv[:2], worktree))
        return 0
    except Stop as stop:
        code, message = stop.args
    except (OSError, ValueError) as error:  # a file that cannot be read or decoded (a UnicodeDecodeError is one)
        code, message = 2, error
    print("adr_accept.py: %s" % str(message).replace("\n", "\\n"), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
