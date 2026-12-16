#!/usr/bin/env python3
"""Read the project's evidence store for delivery_status.py: offline, read-only, standard library only.

The store is the profile's `evidence.root` (its tree and attempts folder) and each `evidence.read_roots` entry. A
delivery is matched to its attempt folder by the exact slug, `<date>-<slug>` (hyphens ignored), a `<slug>-*` or
`*-<slug>` alias, an attest pointer (the `wrote <store>/<attempts>/<name>/...` line of an attest log) and last the
pull request number a review record holds; ties go to the newest folder by modification time, then by name. A store
an attest pointer names outside the profile's root, when it exists, is a stale duplicate: it is read after the
profile's stores, never written, and never removed.

A path is opened only when its real path lies inside the store's attempts folder (a job note, the jobs folder); a record over 64 KiB, not JSON or
unreadable is missing. `forge` is the one call that leaves the machine: `gh pr view N --json ...` (GET only), run
only when the caller asks. Nothing here writes a file.
"""
import collections
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

MAX_RECORD = 64 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
DATED = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-(.+)")
SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
NOTE_PR = re.compile(r"(?:superseded by|continued as|pull request:)[^\n#]{0,80}#([0-9]{1,9})", re.IGNORECASE)
SUBJECT_PR = re.compile(r"\(#([0-9]{1,9})\)$")
LOG_LIMIT = 5000  # the integration branch's newest subjects: a delivery waits days, not thousands of merges
GIT_TIMEOUT = 20
GH_TIMEOUT = 15

Found = collections.namedtuple("Found", "name path store role mtime")
Record = collections.namedtuple("Record", "delivery repos numbers")


def shown(path):
    """A path as the owner knows it: the home folder written `~`."""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def squash(text):
    return text.lower().replace("-", "")


def dated(name, slug):
    """True when the name is `<date>-<slug>`, hyphens and case ignored (`webw6a8` is `2026-12-10-web-w6a8`)."""
    found = DATED.fullmatch(name)
    return bool(found) and squash(found.group(1)) == squash(slug)


def read_json(path):
    """A record's object, or None when it is unreadable, over 64 KiB or not a JSON object."""
    try:
        if not os.path.isfile(path):  # a FIFO or a device would block the read
            return None
        with open(path, "rb") as handle:
            raw = handle.read(MAX_RECORD + 1)
        data = json.loads(raw) if len(raw) <= MAX_RECORD else None
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def number_of(value):
    """A pull request number as a string of digits, or ''."""
    text = str(value) if isinstance(value, int) and not isinstance(value, bool) else value
    return text if isinstance(text, str) and re.fullmatch(r"[0-9]{1,9}", text) else ""


class Store:
    """One attempts folder: its label, its role (root, read root, stale duplicate) and the attempt folders in it."""

    def __init__(self, path, label, role):
        self.label, self.role, self.found = label, role, []
        real = os.path.realpath(path)
        try:
            with os.scandir(real) as listing:
                entries = sorted(listing, key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            inside = profile.under(os.path.realpath(entry.path), real)
            try:
                if NAME.fullmatch(entry.name) and inside and entry.is_dir():
                    self.found.append(Found(entry.name, entry.path, label, role, entry.stat().st_mtime_ns))
            except OSError:
                continue


class Evidence:
    """The stores of one project, probed once; `stores` is empty when the project has none."""

    def __init__(self, values, pointers=()):
        evidence = values["evidence"]
        root = os.path.realpath(evidence["root"])
        self.stores, self.cache, self.numbers, self.own = [], {}, None, set()
        seen = set()
        if os.path.isdir(root):
            attempts = os.path.basename(evidence["attempts"])
            places = [(os.path.join(root, evidence["tree"], evidence["attempts"]), root, "root")]
            places += [(os.path.join(root, read.lstrip("/"), attempts), os.path.join(root, read.lstrip("/")),
                        "read root") for read in evidence.get("read_roots", ())]
            for path, label, role in places:
                self.add(path, label, role, seen, root)
        self.jobs = os.path.join(root, "jobs")
        mine = {found.name for store in self.stores for found in store.found}
        self.foreign = set()
        for base in sorted(set(pointers)):
            if not os.path.isabs(base) or ".." in base.split("/"):
                continue
            path = os.path.join(base, evidence["attempts"])
            if os.path.realpath(path) in self.own or not os.path.isdir(path):
                continue  # a store that is gone names no other project
            # a store that holds an attempt of this project's own is its stale duplicate; any other is another project's
            if any(found.name in mine for found in Store(path, base, "").found):
                self.add(path, base, "stale duplicate", seen, None)
            else:
                self.foreign.add(base)

    def add(self, path, label, role, seen, root):
        real = os.path.realpath(path)
        ok = os.path.isdir(real) and os.access(real, os.R_OK | os.X_OK)
        if real in seen or not ok or (root is not None and not profile.under(real, root)):
            return
        seen.add(real)
        if role != "stale duplicate":
            self.own.add(real)
        self.stores.append(Store(path, shown(label), role))

    def is_own(self, base, attempts):
        """True when a pointer's store is one of the profile's own."""
        return os.path.realpath(os.path.join(base, attempts)) in self.own

    def match(self, slug, numbers, names):
        """(Found, how) for a delivery, or None. `numbers` are its pull request numbers, `names` the attempt names its
        attest pointers gave."""
        quick = (("slug", lambda name: name == slug),
                 ("date-slug", lambda name: dated(name, slug)),
                 ("alias", lambda name: name.startswith(slug + "-") or name.endswith("-" + slug)),
                 ("attest pointer", lambda name: name in names))
        for how, test in quick:
            for store in self.stores:
                hits = [found for found in store.found if test(found.name)]
                if how == "alias" and len({re.sub(r"-r[0-9]+$", "", found.name) for found in hits}) > 1:
                    continue  # a word several deliveries start or end with names none of them
                if hits:
                    return max(hits, key=lambda found: (found.mtime, found.name)), how
        for number in numbers:
            hits = self.by_number().get(number)
            if hits:
                return max(hits, key=lambda found: (found.role != "stale duplicate", found.mtime, found.name)), \
                    "pull request #" + number
        return None

    def note_pr(self, slug):
        """The later pull request a plan job's note names (`Superseded by ... (#140`, `Pull request: #145`), or ''.
        The job folder is `<date>-<slug>` with a trailing `-plan` dropped; its notes are read, never written."""
        base = slug[:-5] if slug.endswith("-plan") else slug
        try:
            with os.scandir(self.jobs) as listing:
                folders = sorted(entry.path for entry in listing
                                 if entry.name == base or (DATED.fullmatch(entry.name) and dated(entry.name, base)))
        except OSError:
            return ""
        for folder in reversed(folders):
            if not profile.under(os.path.realpath(folder), os.path.realpath(self.jobs)):
                continue
            for name in ("landed.md", "change.md"):
                note = os.path.join(folder, name)
                if not profile.under(os.path.realpath(note), os.path.realpath(self.jobs)) or not os.path.isfile(note):
                    continue
                try:
                    with open(note, "rb") as handle:
                        text = handle.read(MAX_RECORD).decode("utf-8", "replace")
                except OSError:
                    continue
                found = NOTE_PR.findall(text)
                if found:
                    return found[-1]
        return ""

    def by_number(self):
        """{number: [Found]} over every record of every store, read once and only when a number has to be matched."""
        if self.numbers is None:
            self.numbers = {}
            for store in self.stores:
                for found in store.found:
                    for number in self.record(found).numbers:
                        self.numbers.setdefault(number, []).append(found)
        return self.numbers

    def record(self, found):
        """What an attempt folder holds: its delivery note, the repositories and pull request numbers of its records."""
        if found.path not in self.cache:
            repos, numbers, delivery = set(), [], False
            try:
                names = sorted(os.listdir(found.path))
            except OSError:
                names = []
            for name in names:
                if name != "delivery.json" and not (name.startswith("agent-review-") and name.endswith(".json")):
                    continue
                path = os.path.join(found.path, name)
                data = read_json(path) if profile.under(os.path.realpath(path), os.path.realpath(found.path)) else None
                if data is None:
                    continue
                delivery = delivery or name == "delivery.json"
                if isinstance(data.get("repository"), str) and SLUG.fullmatch(data["repository"]):
                    repos.add(data["repository"])
                if number_of(data.get("pr_number")) and number_of(data.get("pr_number")) not in numbers:
                    numbers.append(number_of(data["pr_number"]))
            self.cache[found.path] = Record(delivery, repos, numbers)
        return self.cache[found.path]


def merged_numbers(common, remote, branch):
    """The pull request numbers in the subjects of the integration branch's local ref (`... (#N)`), or None when the
    ref is missing or git does not answer. The ref is read as it is: nothing is fetched."""
    ref = "refs/remotes/%s/%s" % (remote, branch)
    try:
        done = subprocess.run(["git", "-C", common, "log", "-n", str(LOG_LIMIT), "--format=%s", ref],
                              capture_output=True, timeout=GIT_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    found = (SUBJECT_PR.search(line) for line in done.stdout.decode("utf-8", "replace").splitlines())
    return {match.group(1) for match in found if match}


def forge(numbers, slug, run=subprocess.run):
    """({number: 'merged'|'closed'|'open'}, problem): one `gh pr view N` per number, GET only, an argv list with a
    timeout, no shell. A missing, unauthenticated or rate-limited `gh` stops the calls and gives one line."""
    states = {}
    for number in sorted((n for n in numbers if number_of(n)), key=int) if SLUG.fullmatch(slug) else ():
        try:
            done = run(["gh", "pr", "view", number, "--repo", slug, "--json", "state,mergedAt,mergeCommit"],
                       capture_output=True, timeout=GH_TIMEOUT, check=False)
        except FileNotFoundError:
            return states, "gh is not installed: the forge was not asked"
        except (OSError, subprocess.SubprocessError):
            return states, "gh did not answer in %d seconds: the forge was not asked again" % GH_TIMEOUT
        said = done.stderr.decode("utf-8", "replace").lower()
        if done.returncode and ("http 401" in said or "gh auth login" in said):
            return states, "gh is not logged in (401): the forge was not asked"
        if done.returncode and ("http 429" in said or "rate limit" in said):
            return states, "gh is rate limited (429): the forge was not asked again"
        try:
            data = json.loads(done.stdout)
        except (ValueError, RecursionError):
            data = None
        if done.returncode or not isinstance(data, dict):
            continue
        state = data.get("state")
        if data.get("mergedAt") or state == "MERGED":
            states[number] = "merged"
        elif state in ("OPEN", "CLOSED"):
            states[number] = state.lower()
    return states, ""
