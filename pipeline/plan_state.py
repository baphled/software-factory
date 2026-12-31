#!/usr/bin/env python3
"""plan_state.py: the plan state rule -- one state for each plan file of the plans folder, from the records,
nothing stored. A file is `installed and in force` exactly where the installed check (`CHECK`, loaded by path
as `new_packet._installed` loads it) returns for it, a newer unpinned revision named beside it, never in its
place; `superseded by` the newest pinned revision when the check refuses and the pin table holds a higher one,
or, with no pin row, by the highest revision the pin table or the folder holds; `reviewed, waiting for signing:
jobs/<job>/<file>` when every saved review of its bytes accepts and one does; else `waiting for review`; every
fault `unknown: <why>` in place of a state, never an exception -- an index missing, a link, no regular file,
unreadable or no whole pin table; a check that cannot load; a plan file not regular or unreadable; a jobs
folder, job folder or review that cannot be read.

Reviews: each entry under the jobs folder that is a folder and not a link; in it, each regular file, not a link,
whose name holds `review` and ends `.md`, `.out` or `.txt`, to 1,048,576 bytes, UTF-8 with replacement. A review
counts for a file when it holds its sha256 as a 64-digit word; its verdict is its last `VERDICT: WORD` line
whose next non-blank line starts `FINDINGS:` (a prompt or template has none and is ignored). Counted reviews are
weighed in (job folder, file name) order: none reads waiting; all `ACCEPT`, naming the last; any other verdict
reads `unknown: a review asks for a revision`, naming the first. It lists the plans folder, the jobs folder and
each job folder, opens the index, each regular plan file and each review for reading, calls no `profile.load`
and no function of `subprocess`, writes no store file, starts no process, and has no command line.

`of` adds counts to the in-force entries (`landed`, `archived`, `total` from `next_packet.packet_states`, imported
there): `installed and in force; L landed, A archived of T`, or state `done` and `done: L landed, A archived of T`
when every packet is landed or archived, then any `; newer: ...`; `; counts unknown: WHY` when that call raises.
"""
import hashlib
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves the script's folder off sys.path

import plan_list  # noqa: E402
import plan_rows  # noqa: E402

CHECK = os.path.join(HERE, "checks", "plan_installed.py")
PLAN_STATES = ("waiting for review", "reviewed, waiting for signing", "installed and in force", "done",
               "superseded", "unknown")
FORCE = "installed and in force"
CAP = 1048576  # a review is read to this many bytes; a verdict past it is no verdict
DIGEST = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")  # a sha256 as a 64-digit word
VERDICT = re.compile(r"VERDICT: ([A-Z]+)")


def tidy(text, module):
    """TEXT through the check's `shown`, when the check is loaded; else as it is."""
    return module.shown(text) if module else text


def load_check():
    """The installed check, loaded by path from CHECK as new_packet._installed loads it; ValueError with one
    why when it cannot."""
    try:
        spec = importlib.util.spec_from_file_location("plan_installed", CHECK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (OSError, ImportError, SyntaxError) as error:
        raise ValueError("the check %s cannot be loaded (%s)" % (CHECK, error)) from None
    return module


def read_index(plans, index):
    """The index's pin rows, read as the check reads its own copy: a link or a pipe is never opened."""
    path = os.path.join(plans, index)
    if os.path.islink(path) or (os.path.exists(path) and not os.path.isfile(path)):
        raise ValueError("%s is a symbolic link or no regular file" % index)
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8", "replace")
    except OSError as error:
        raise ValueError("%s cannot be read: %s" % (index, error.strerror or error)) from None
    try:
        return plan_rows.pins(text)
    except ValueError as error:
        raise ValueError("%s holds %s" % (index, error)) from None


def verdict_of(text):
    """The review's verdict word, or None: its last `VERDICT: WORD` line whose next non-blank line starts `FINDINGS:`."""
    following = ""  # the first non-blank line after the one being read
    for line in reversed(text.splitlines()):
        found = VERDICT.fullmatch(line)
        if found and following.startswith("FINDINGS:"):
            return found[1]
        following = line if line.strip() else following
    return None


def read_reviews(jobs):
    """(reviews, fault): each counted review as (path from the jobs folder's parent, verdict, {digest}), in
    (job folder, file name) order; FAULT the first reading fault's why, or None. A missing jobs folder is no
    reviews and no fault; entries that are no folder or are links, and review entries that are links or no
    regular file, are skipped."""
    try:
        entries = sorted(os.listdir(jobs))
    except FileNotFoundError:
        return [], None
    except OSError as error:
        return [], "the jobs folder %s cannot be read: %s" % (jobs, error.strerror or error)
    parent = os.path.dirname(os.path.abspath(jobs))
    found, fault = [], None
    for job in entries:
        folder = os.path.join(jobs, job)
        if os.path.islink(folder) or not os.path.isdir(folder):
            continue
        try:
            names = sorted(os.listdir(folder))
        except OSError as error:
            fault = fault or "%s cannot be read: %s" % (folder, error.strerror or error)
            continue
        for name in names:
            if "review" not in name or not name.endswith((".md", ".out", ".txt")):
                continue
            path = os.path.join(folder, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as handle:
                    text = handle.read(CAP).decode("utf-8", "replace")
            except OSError as error:
                fault = fault or "%s cannot be read: %s" % (path, error.strerror or error)
                continue
            verdict = verdict_of(text)
            if verdict is not None:
                found.append((os.path.relpath(path, parent), verdict, set(DIGEST.findall(text))))
    return found, fault


def answer(plans, index, validator, jobs):
    """The rule's answer: {"schema": "plan-state-v1", "plans": [{"file", "state", "line"}]}, one entry per plan file of PLANS, in name order, whole before any caller prints."""
    try:
        names = sorted(name for name in os.listdir(plans) if plan_list.NAME.fullmatch(name))
    except OSError:
        names = []  # a plans folder that cannot be listed gives no entries either
    module = None
    try:
        module = load_check()
        rows = read_index(plans, index)
    except ValueError as error:
        line = "unknown: " + tidy(str(error), module)
        return {"schema": "plan-state-v1",
                "plans": [{"file": name, "state": "unknown", "line": line} for name in names]}
    reviews, fault = read_reviews(jobs)
    parts = {row: module.revision(row) or (row, 0) for row, _ in rows}  # the check's own name rule, no second
    folder = {name: module.revision(name) for name in names}
    pinned = {row for row, _ in rows}

    def review_line(sha):
        """The line the saved reviews give the file of SHA: every counted review weighed."""
        if fault:
            return "unknown: " + tidy(fault, module)
        counted = [item for item in reviews if sha in item[2]]
        if not counted:
            return "waiting for review"
        if all(item[1] == "ACCEPT" for item in counted):
            return "reviewed, waiting for signing: " + counted[-1][0]
        return "unknown: a review asks for a revision: " + next(item[0] for item in counted if item[1] != "ACCEPT")

    def line_of(name, top=True):
        """(state word, line) of one plan file; TOP: it may name a newer revision beside it."""
        part = folder[name]
        if not os.path.isfile(os.path.join(plans, name)):
            return "unknown", "unknown: not a regular file"
        try:
            with open(os.path.join(plans, name), "rb") as handle:
                sha = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            return "unknown", "unknown"
        above = [(parts[row][1], row, True) for row in parts  # (number, name, pinned): triples on every path below
                 if parts[row][0] == part[0] and parts[row][1] > part[1]]
        own = [row for row in rows if row[0] == name]
        if own:
            try:
                module.check(plans, index, validator, name, sha)
            except ValueError as error:  # Refused or Cannot: the check's line, already shown
                if above:  # the pin table holds a higher revision: superseded by the newest, at one N sorted
                    return "superseded", "superseded by " + min(above, key=lambda item: (-item[0], item[1]))[1]
                return "unknown", "unknown: " + tidy(str(error), module)
            if top:
                newer = [item for item in folder
                         if folder[item][0] == part[0] and folder[item][1] > part[1] and item not in pinned]
                if newer:  # the highest unpinned revision above it, named with its own state
                    best = min(newer, key=lambda item: (-folder[item][1], item))
                    return ("installed and in force",
                            "installed and in force; newer: %s %s" % (best, line_of(best, top=False)[1]))
            return "installed and in force", "installed and in force"
        higher = above + [(folder[item][1], item, item in pinned) for item in folder
                          if folder[item][0] == part[0] and folder[item][1] > part[1]]
        if higher:  # the pin table or the folder holds a higher revision: at one N, pinned first, then sorted
            best = min(higher, key=lambda item: (-item[0], not item[2], item[1]))[1]
            return "superseded", "superseded by " + best
        line = review_line(sha)
        return line.partition(":")[0], line

    return {"schema": "plan-state-v1",
            "plans": [{"file": name, "state": word, "line": line} for name in names for word, line in (line_of(name),)]}


def jobs_of(values):
    """The jobs folder, as next_packet.main takes it: FACTORY_PLAN_HOME, else the profile's evidence.root with `~`
    expanded, plus the literal folder name `jobs` (never the optional evidence.jobs key)."""
    return os.path.join(os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(values["evidence"]["root"]), "jobs")


def of(values):
    """answer for a project's already loaded profile VALUES: its plans folder, index, validator and jobs_of(VALUES).
    Each in-force entry then carries `landed`, `archived` and `total` (the packets of its file that
    `next_packet.packet_states` reads so), its line `installed and in force; L landed, A archived of T`; every
    packet landed or archived reads state `done`, line `done: L landed, A archived of T`; a `; newer: ...` tail
    stays last. A file `next` judges no packet of keeps its line. Any exception of that call gives
    `; counts unknown: WHY` in the counts' place. With no entry in force nothing is called. The call sets
    `sys.dont_write_bytecode` and restores it: no `__pycache__` in the store."""
    evidence, jobs = values["evidence"], jobs_of(values)
    found = answer(plan_rows.places(values)[1], evidence["plan_index"], evidence["plan_validator"], jobs)
    if not any(entry["state"] == FORCE for entry in found["plans"]):
        return found
    counts, why, module, flag = {}, None, None, sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # the validator loads by path from the store: no bytecode beside it
    try:
        module = load_check()
        import next_packet  # here only: it imports this module at its top, and `answer` alone starts no process
        for _, word, _, _, name, _, _ in next_packet.packet_states(values, jobs, None)[0]:
            counts.setdefault(name, [0, 0, 0])[2] += 1
            if word in ("landed", "archived"):
                counts[name][word == "archived"] += 1
    except Exception as error:  # the module's promise: never an exception
        why = tidy("%s: %s" % (type(error).__name__, error), module)
    finally:
        sys.dont_write_bytecode = flag
    for entry in found["plans"]:
        tail = entry["line"][len(FORCE):]  # "" or "; newer: ..."
        if entry["state"] != FORCE or not (why or entry["file"] in counts):
            continue
        if why:
            entry["line"] = "%s; counts unknown: %s%s" % (FORCE, why, tail)
            continue
        landed, archived, total = counts[entry["file"]]
        shown = "%d landed, %d archived of %d" % (landed, archived, total)
        entry.update(landed=landed, archived=archived, total=total)
        entry["state"], entry["line"] = ("done", "done: " + shown + tail) if landed + archived == total else (
            FORCE, "%s; %s%s" % (FORCE, shown, tail))
    return found
