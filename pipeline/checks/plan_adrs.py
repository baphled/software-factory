#!/usr/bin/env python3
"""plan_adrs.py --plan FILE [--worktree DIR]: each ADR of the plan's `adrs:` line is a file of the ADR folder at HEAD.

The folder is the profile's `adr.dir` at WORKTREE's HEAD, listed by git at that commit (never the worktree); an entry
counts when it is a regular file named as the ADR gate names one. Only the front matter's `adrs:` line is read, and
only a value of the validator's form; another form gets no line here. Exits: 0 (one OK line, plus a note when the
profile names no ADR folder and a name is given), 1 for a fault (one stdout line per missing ADR), 2 when the plan,
commit or profile cannot be read, `git` cannot be run or the store cannot be read (one stderr line). Writes nothing.

A name the folder lacks counts when the store (the folder `ADRs` beside the plan's folder) holds one file claiming it
as `accepted` in its front matter (`adr:` and `status:` lines); another status or two files is a fault. Only files are
read, and only then; an absent or empty store holds nothing, an unreadable one is a ValueError (exit 2).
"""
import argparse
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in (os.path.dirname(HERE), HERE):
    sys.path.insert(0, folder)

import adr  # noqa: E402  (the ADR gate: its NAME, REGULAR, git and entries)
import profile  # noqa: E402

VALUE = re.compile(r"ADR-[0-9]{4}(, ADR-[0-9]{4})*")
NUMBER = re.compile(r"ADR-([0-9]{4})")
NOTE = "ADR check skipped, the profile names no ADR folder"


def commit_of(worktree):
    """The 40-hex id of WORKTREE's HEAD; ValueError when `git` cannot be run or WORKTREE holds no commit."""
    try:
        done = profile.git("rev-parse", "--verify", "--quiet", "HEAD^{commit}", cwd=worktree)
    except OSError as error:
        raise ValueError("git cannot be run: %s" % error) from None
    if done.returncode:
        raise ValueError("%s is not a repository with a commit" % worktree)
    return done.stdout.decode().strip()


def named(text):
    """The numbers the front matter's `adrs:` line names, each once; no front matter or another form of value: none."""
    lines = text.split("\n")
    value = next((line[6:] for line in lines[1:lines.index("---", 1)] if line.startswith("adrs: ")), None) \
        if lines[:1] == ["---"] and "---" in lines[1:] else None
    return list(dict.fromkeys(NUMBER.findall(value))) if value and VALUE.fullmatch(value) else []


def plain(text):
    """TEXT with each character outside printable ASCII shown as `?`."""
    return re.sub(r"[^ -~]", "?", text)


def store_of(plan):
    """The ADR folder of the evidence store beside PLAN's folder."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(plan))), "ADRs")


def claims(store):
    """{number: [(file name, status)]} of the regular `.md` files of STORE, sorted by name; none for a missing or empty
    folder; ValueError naming what cannot be listed or read, or a front matter with two `adr:` or `status:` lines."""
    try:
        names = sorted(os.listdir(store))
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise ValueError("the ADR store %s cannot be listed: %s" % (store, plain(str(error)))) from None
    found = {}
    for name in (name for name in names if name.endswith(".md")):
        path = os.path.join(store, name)
        try:
            if not stat.S_ISREG(os.lstat(path).st_mode):
                continue
            with open(path, "rb") as handle:
                lines = handle.read().decode("utf-8").split("\n")
        except (OSError, UnicodeDecodeError) as error:
            raise ValueError("the ADR store file %s cannot be read: %s" % (plain(path), plain(str(error)))) from None
        front = lines[1:lines.index("---", 1)] if lines[:1] == ["---"] and "---" in lines[1:] else []
        adrs, states = ([line for line in front if line.startswith(key)] for key in ("adr:", "status:"))
        if len(adrs) > 1 or len(states) > 1:
            raise ValueError("the ADR store file %s has two adr: or status: lines in its front matter" % plain(path))
        match = NUMBER.fullmatch(adrs[0][5:].strip()) if adrs else None
        if match:
            state = states[0][7:].strip().lower() if states else ""
            found.setdefault(match.group(1), []).append((name, state or "no status"))
    return found


def check(text, worktree, commit, folder, store=None):
    """(fault lines, skipped) of TEXT's `adrs:` line against FOLDER at COMMIT, then the ADR files of STORE (none when
    None) for a name left: one line per ADR neither holds as accepted, in order and each once; skipped when no folder
    is named and a name no store file claims is given; a failing git or unreadable STORE: ValueError."""
    names = named(text)
    if not names:
        return [], False
    held = set()
    if folder:
        try:
            tree = adr.entries(worktree, commit, folder)
        except (adr.Start, adr.Cannot, OSError) as error:
            raise ValueError("git cannot list %s: %s" % (commit[:12], error)) from None
        kept = (name for name, (mode, _kind, _blob) in tree.items() if mode in adr.REGULAR)
        held = {match.group(1) for match in map(adr.NAME.fullmatch, kept) if match}
    left = [number for number in names if number not in held]
    filed = claims(store) if store and left else {}
    faults, skipped = [], False
    for number in left:
        files = filed.get(number, [])
        if len(files) == 1 and files[0][1] == "accepted":
            continue
        if len(files) == 1:
            faults.append("plan_adrs: adrs names ADR-%s, which %s holds as %s: only a design review's ACCEPT makes it "
                          "count" % (number, os.path.abspath(store), plain(files[0][1])))
        elif files:
            shown = [plain(name) for name, _state in files]
            faults.append("plan_adrs: adrs names ADR-%s, which %s and %s of %s all claim: keep one number per ADR"
                          % (number, ", ".join(shown[:-1]), shown[-1], os.path.abspath(store)))
        elif folder:
            faults.append("plan_adrs: adrs names ADR-%s, which %s does not hold at %s: "
                          "write the ADR first, or name none" % (number, folder, commit[:12]))
        else:
            skipped = True
    return faults, skipped


def main(argv):
    parser = argparse.ArgumentParser(prog="plan_adrs.py")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--worktree", default=".")
    args = parser.parse_args(argv[1:])
    try:
        with open(args.plan, "rb") as handle:
            text = handle.read().decode("utf-8")
        commit = commit_of(args.worktree)
        try:
            folder = profile.load_at(args.worktree, commit)[0]["adr"]["dir"]
        except (profile.Refusal, OSError, KeyError, TypeError) as error:
            raise ValueError("the profile cannot be read: %s" % error) from None
        faults, skipped = check(text, args.worktree, commit, folder, store_of(args.plan))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        sys.stderr.write("plan_adrs: %s\n" % " ".join(str(error).split()))
        return 2
    lines = faults or ["plan_adrs: OK %s" % os.path.basename(args.plan)]
    if skipped:
        lines.append("plan_adrs: note: " + NOTE)
    print("\n".join(lines))
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
