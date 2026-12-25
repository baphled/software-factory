#!/usr/bin/env python3
"""plan_adrs.py --plan FILE [--worktree DIR]: each ADR of the plan's `adrs:` line is a file of the ADR folder at HEAD.

The folder is the profile's `adr.dir` at WORKTREE's HEAD, listed by git at that commit (never the worktree); an entry
counts when it is a regular file named as the ADR gate names one. Only the front matter's `adrs:` line is read, and
only a value of the validator's form; another form gets no line here. Exits: 0 (one OK line, plus a note when the
profile names no ADR folder and a name is given), 1 for a fault (one stdout line per missing ADR), 2 when the plan,
commit or profile cannot be read or `git` cannot be run (one stderr line). Writes nothing.
"""
import argparse
import os
import re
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


def check(text, worktree, commit, folder):
    """(fault lines, skipped) of TEXT's `adrs:` line against FOLDER at COMMIT: one line per ADR the folder does not
    hold, in order and each once; skipped when no folder is named and a name is given; a failing git: ValueError."""
    names = named(text)
    if not names:
        return [], False
    if not folder:
        return [], True
    try:
        tree = adr.entries(worktree, commit, folder)
    except (adr.Start, adr.Cannot, OSError) as error:
        raise ValueError("git cannot list %s: %s" % (commit[:12], error)) from None
    kept = (name for name, (mode, _kind, _blob) in tree.items() if mode in adr.REGULAR)
    held = {match.group(1) for match in map(adr.NAME.fullmatch, kept) if match}
    return ["plan_adrs: adrs names ADR-%s, which %s does not hold at %s: write the ADR first, or name none"
            % (number, folder, commit[:12]) for number in names if number not in held], False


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
        faults, skipped = check(text, args.worktree, commit, folder)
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
