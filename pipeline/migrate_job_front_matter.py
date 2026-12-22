#!/usr/bin/env python3
"""migrate_job_front_matter.py --jobs DIR [--worktree DIR] [--write] : add front matter to the job documents that
have none. A dry run unless --write. Standard library and `git`.
One line per `.md` file directly in a job folder, in path order: `would add: PATH KEYS` (`added:` with --write),
`unchanged: PATH` (it has a block), `skipped: PATH WHY` or `refused: PATH WHY`; a landed note with no `commit` gets
a second `skipped:` line. After them: `no final newline: PATH`, `plan copy: PATH` and `abandoned: JOB` lines. A
claimed or in-flight job is skipped whole. Only decide.md is `kind: decide`, any other name a listed kind or `note`.
`commit` needs --worktree: the one pull request number of a note (after `pull request`, `PR` or `/pull/`, or any
`#N`) must end exactly one commit subject of the worktree's HEAD as `(#N)` or start it as `Merge pull request #N `.
Exit 0 clean; 1 something refused, or a write failed (the run stops there); 2 the jobs folder or, with --worktree,
the repository cannot be read, before anything is written."""
import argparse
import datetime
import importlib.util
import os
import re
import stat
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True  # nothing is written outside the jobs folder
_SPEC = importlib.util.spec_from_file_location(
    "front_matter", os.path.join(os.path.dirname(os.path.realpath(__file__)), "front_matter.py"))
front_matter = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(front_matter)

WINDOW_SECONDS = 120 * 60  # the status script's staleness window
GIT_TIMEOUT = 60
NUMBER = re.compile(r"(?:\bpull requests?|\bPRs?\b|/pull(?=/))\s*[:/]?\s*(#?\d+(?:\s*(?:,|and|to|&|\+|/|-)\s*#?\d+)*)"
                    r"|#(\d+)", re.IGNORECASE)
NAMED = re.compile(r"\b(PLAN-[A-Z]+-\d+) packet ([A-Za-z]+[A-Za-z0-9-]*)\b")
DATE = re.compile(r"(\d{4}-\d\d-\d\d)-")
KINDS = ("change", "check", "landed", "scout", "plan", "qualification", "stopped", "superseded")
FINISHED = ("landed.md", "stopped.md", "superseded.md")


def _shown(path):
    return path if path.isprintable() else repr(path)


def _hostile(name):
    return name.startswith("-") or ".." in name or "\\" in name or bool(front_matter.CONTROL.search(name))


def _merges(worktree):
    """{number: [full commit, ...]} of the merge subjects on WORKTREE's HEAD."""
    out = subprocess.run(["git", "-C", worktree, "log", "--format=%H%x09%s", "HEAD", "--"], capture_output=True,
                         timeout=GIT_TIMEOUT, check=True).stdout.decode("utf-8", "replace")
    found = {}
    for line in out.split("\n"):
        commit, _, subject = line.partition("\t")
        match = re.search(r"\(#(\d+)\)$", subject) or re.match(r"Merge pull request #(\d+) ", subject)
        if match:
            found.setdefault(match[1], []).append(commit)
    return found


def _state(folder, names, now):
    """(why the job is skipped whole or "", whether it is abandoned)."""
    def age(name):
        return now - os.lstat(os.path.join(folder, name)).st_mtime

    if "claim.md" in names and age("claim.md") < WINDOW_SECONDS:
        return "claimed", False
    ids = {kind: {m[1] for m in (re.fullmatch(kind + r"-(.+)\.md", n) for n in names) if m}
           for kind in ("change", "landed")}
    if any(n in names for n in FINISHED) or (ids["change"] | ids["landed"]) and not ids["change"] - ids["landed"]:
        return "", False
    if not ("change.md" in names and "check.md" not in names or ids["change"] - ids["landed"]):
        return "", False
    changes = ["change-%s.md" % i for i in ids["change"]] + [n for n in names if n == "change.md"]
    if all(age(n) >= WINDOW_SECONDS for n in changes):
        return "", True
    return "in flight", False


def _kind(stem):
    words = stem.split("-")
    if "review" in words:
        return "review"
    if stem == "claim-note" or stem.startswith("claim-note-"):
        return "claim-note"
    return words[0] if words[0] in KINDS else "note"


def _keys(job, name, text, mtime, merges):
    """(the keys NAME of JOB gains, why a landed note gains no commit or "")."""
    kind = "decide" if name == "decide.md" else _kind(name[:-3].lower())
    date = DATE.match(job)
    keys = {"tags": ["job" if name == "decide.md" else "job-record"], "job": job, "kind": kind}
    if name == "decide.md":
        heading = re.search(r"^#+[ \t]+(.*?)[ \t\r]*$", text, re.MULTILINE)
        title = front_matter.CONTROL.sub(" ", heading[1]).lstrip("- ") if heading else ""
        keys["title"] = title or job[date.end() if date else 0:]
    keys["created"] = date[1] if date else datetime.date.fromtimestamp(mtime).isoformat()
    if name == "decide.md":
        named = NAMED.search(text.split("\n", 1)[0])
        if named:
            keys["plan"], keys["packet"] = named[1], named[2]
    why = ""
    if kind == "landed":
        numbers = sorted({n for run, one in NUMBER.findall(text) for n in re.findall(r"\d+", run or one)})
        if merges is None:
            why = "no --worktree"
        elif len(numbers) != 1:
            why = "%s pull request numbers" % (len(numbers) or "no")
        elif len(merges.get(numbers[0], [])) != 1:
            why = "%s merge commit%s of #%s" % (len(merges.get(numbers[0], [])) or "no",
                                              "s" if merges.get(numbers[0]) else "", numbers[0])
        else:
            keys["commit"] = merges[numbers[0]][0]
        if name.startswith("landed-"):
            keys["packet"] = name[len("landed-"):-3]
    return keys, why


def _write(path, data, mode):
    handle, temporary = tempfile.mkstemp(prefix=".front-matter-", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "wb") as out:
            os.fchmod(out.fileno(), mode)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


class _Run:
    def __init__(self, write, merges):
        self.write, self.merges, self.refused, self.current = write, merges, False, ""
        self.merged = {commit: "#" + number for number, commits in (merges or {}).items() for commit in commits}
        self.tails = {"no final newline": [], "plan copy": [], "abandoned": []}

    def say(self, verb, path, rest=""):
        self.refused = self.refused or verb == "refused"
        print("%s: %s%s" % (verb, _shown(path), " " + rest if rest else ""))

    def job(self, folder, job):
        try:
            with os.scandir(folder) as entries:
                found = sorted((e.name, e.is_symlink(), e.is_dir()) for e in entries)
            skip, abandoned = _state(folder, {name for name, _, _ in found}, time.time())
        except OSError as error:
            return self.say("refused", job, "cannot be read (%s)" % error.strerror)
        if abandoned:
            self.tails["abandoned"].append(job)
        for name, link, is_dir in found:
            if name.lower().endswith(".md") and (link or not is_dir):
                self.document(os.path.join(folder, name), job, name, link, skip)

    def document(self, full, job, name, link, skip):
        path = job + "/" + name
        if _hostile(name):
            return self.say("refused", path, "a hostile name")
        if not front_matter.is_job_document(name):
            return self.say("skipped", path, "exempt")
        if link:
            return self.say("refused", path, "a symbolic link")
        if skip:
            return self.say("skipped", path, skip)
        try:
            info = os.lstat(full)
            if not stat.S_ISREG(info.st_mode):
                return self.say("refused", path, "not a regular file")
            with open(full, "rb") as handle:
                data = handle.read()
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            return self.say("refused", path, "cannot be read (%s)" % type(error).__name__)
        keys, body = front_matter.split(text)
        if body != text:
            if "schema" in keys:
                self.tails["plan copy"].append(path)
            return self.say("unchanged", path)
        keys, why = _keys(job, name, text, info.st_mtime, self.merges)
        try:
            block = front_matter.render(keys).encode("utf-8")
        except ValueError as error:
            return self.say("refused", path, str(error))
        if self.write:
            self.current = full
            _write(full, block + data, stat.S_IMODE(info.st_mode))
        found = " %s=%s" % (self.merged[keys["commit"]], keys["commit"]) if "commit" in keys else ""
        self.say("added" if self.write else "would add", path, ",".join(keys) + found)
        if why:
            self.say("skipped", path, why)
        if data and not data.endswith(b"\n"):
            self.tails["no final newline"].append(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="add front matter to job documents; a dry run unless --write")
    parser.add_argument("--jobs", required=True)
    parser.add_argument("--worktree")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    merges = None
    try:
        if args.worktree is not None:
            merges = _merges(args.worktree)
    except (OSError, subprocess.SubprocessError) as error:
        print("cannot read the repository: git log failed (%s)" % type(error).__name__, file=sys.stderr)
        return 2
    try:
        with os.scandir(args.jobs) as entries:
            jobs = sorted((e.name, e.is_symlink()) for e in entries if e.is_dir())
    except OSError as error:
        print("cannot read the jobs folder: %s" % error.strerror, file=sys.stderr)
        return 2
    run = _Run(args.write, merges)
    stopped = False
    for job, link in jobs:
        if link or _hostile(job):
            run.say("refused", job, "a symbolic link" if link else "a hostile name")
            continue
        try:
            run.job(os.path.join(args.jobs, job), job)
        except OSError as error:  # only a write raises this far
            print("stopped: cannot write %s (%s)" % (_shown(os.path.relpath(run.current, args.jobs)), error))
            stopped = True
            break
    for label, paths in run.tails.items():
        for path in paths:
            print("%s: %s" % (label, _shown(path)))
    return 1 if run.refused or stopped else 0


if __name__ == "__main__":
    sys.exit(main())
