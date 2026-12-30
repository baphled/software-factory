#!/usr/bin/env python3
"""next_packet.py --worktree DIR [--jobs DIR] [PLAN_FILE]: name the next ready packet and its command, from files alone.

Reads the profile of DIR, the installed plans (PLAN_FILE, or the rows of the plan index's Dataview block whose file,
with `.md` added, a pin row of that page or an attempt's packet.json names, plus a plan the plans folder holds that
only a packet.json names), the installed validator's `packets`, the attempts folder and the jobs folder (`--jobs`,
else FACTORY_PLAN_HOME, else the evidence root, plus `/jobs`). A revision an installed row supersedes is skipped: see
`chosen`. A packet's state is its furthest attempt: no attempt,
packet.json, the plan approval, delivery.json (delivered). Only the highest revision of a plan id is read. A packet is also delivered when a job folder holds
`landed.md` and the first line of the body of its decide.md (the text after any front-matter block, by
front_matter.py) holds `<plan id> packet <ID>`; the rest of that file delivers nothing; `named_by_jobs` lists what
that line names. A job whose first line also holds the whole word `archived`, and whose landed.md holds no `Merge
commit:` line with a hexadecimal commit of 7 to 40 digits (or cannot be read: it stays landed), archives what it names
instead (`archived_by_jobs`): the packet reads `archived` and prints no line, it is closed for the hold's count and
counts its plan as started, and a dependant reads `blocked: ... waits for archived <PLAN/ID>`. A real merge commit, or
an attempt at state 3, wins: `landed`. A packet's own Readiness line may claim delivery: `delivered under WORDS
(PLAN/ID)`, one bracket holding one whole packet id and nothing else, or `delivered in pull request`, which names the
packet itself (`claim_of`). The claim reads `landed` only when the named packet has an attempt at state 3 or a
landed, not archived, job, and a pin row of the index names a file starting `<plan id>-r`; the pin table is read,
on both routes, when a claim is met (exit 2 when it cannot be). A proved claim is delivered (it wins over every
other word, closes the packet for the hold and meets a dependant's wait); an unproved one is
`blocked: ID -- delivery claimed, no record`, over the packet's other reasons, and an archived packet stays
archived. A dependant through `depends_on` alone still reads `refused at start:`: new_packet.py asks for the
dependency's own delivery record. It is ready when every `depends_on` id and every
`PLAN/ID` or bare id of another packet of the same plan (a whole token, not part of a longer id, name or path) of its
Dependencies line is delivered, and no job naming it holds an unanswered `Owner-only:`
decision (owner_decision.py's parser). A dependency no attempt records says so in its reason. Output:
`next: <plan id>/<ID> -- <label>`, `run: <command>`, then one `ready: <plan id>/<ID> -- <label>` per further ready
packet, then one `blocked: <ID> -- <reason>` per packet neither ready nor delivered; or `done: every packet
delivered`; then one `superseded:` line per skipped file, then one `not in force: FILE -- LINE` line per judged
file the plan state rule (plan_state.answer) reads `superseded`, which is dropped from the plans read and from the
count below, and then no `done:` line is printed. With `[method] name` set and `wip_limit` above 0, a packet
of a plan no attempt has started is a `blocked:` line naming the limit and the plans in progress (installed, started,
with an open packet) while that many or more are in progress, unless an open packet of an in-progress plan depends
on it, directly or through other open packets. The count reads every installed plan, a plan file named too, so a
plan it cannot read or parse is exit 2 as below. With the hold off nothing else is read. Read-only: it never runs
the command it prints. `packet_states(values, jobs, only, start)` gives each packet its state (`landed`, `archived`,
`blocked`, `started`, `refused` or `ready`), reasons, plan file, attempt state and slug; `answer` prints from it. With
START, the loaded profile and its worktree, a packet no reason blocks is checked afresh, in process, under a slug no
label check refuses: with no attempt by the packet command's dry run, with a packet record by approve.sh's `plan_check`.
A refusal prints `refused: ID -- WHY` (an attempt) or `refused at start: ID -- WHY`, a started packet `started: ID --
SLUG; run: COMMAND`; none is a `next:` or `ready:` line. Exit 0; 2
when the rows, the pin table, a plan, the validator or the attempts folder cannot be read, or a decide.md with a
front-matter block is met and the Dataview reader front_matter.py needs cannot be loaded: each with one line on stderr
and nothing on stdout. A page with no block is exit 2: the page is not read for names instead.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import front_matter  # noqa: E402
import plan_rows  # noqa: E402
import plan_state  # noqa: E402
import profile  # noqa: E402

USAGE = "usage: next_packet.py --worktree DIR [--jobs DIR] [PLAN_FILE]"
REVISION = r"r[1-9][0-9]*"  # a revision of the plan standard: `r` then N from 1, with no leading zero
MERGED = re.compile(r"(?m)^Merge commit:[ \t]*[0-9a-fA-F]{7,40}\b")  # a landed.md that records a real merge commit
ARCHIVED = re.compile(r"\barchived\b")  # the whole word, never the end of `unarchived`
NOBODY = "00000000-0000-0000-0000-000000000000"  # a session id by form: the dry run writes no record
HELD = ("wip limit %d reached: %d plans in progress (%s); "
        "finish one, or withdraw every open packet of one, first")  # the reason of a packet the WIP limit holds


class Unreadable(Exception):
    """A file the answer needs cannot be read: exit 2."""


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (OSError, SyntaxError, ValueError, AttributeError) as error:
        raise Unreadable("%s does not load: %s" % (path, error)) from None
    return module


def read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise Unreadable("%s cannot be read: %s" % (path, error)) from None


def attempts_of(folder, records):
    """({packet id: (state, slug)}, {plan file names}) from the attempts folder; the state is 1 packet.json, 2 the plan
    approval, 3 delivery.json, and the furthest attempt of a packet wins."""
    try:
        names = sorted(os.listdir(folder))
    except FileNotFoundError:
        names = []  # no delivery has begun
    except OSError as error:
        raise Unreadable("%s cannot be read: %s" % (folder, error)) from None
    states, plans = {}, set()
    for name in names:
        path = os.path.join(folder, name)
        try:
            with open(os.path.join(path, records["packet_file"]), encoding="utf-8") as handle:
                packet = json.load(handle)
            wanted, ref = packet["packet_id"], packet.get("plan_ref", "")
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not an attempt with a packet record
        state = 3 if os.path.isfile(os.path.join(path, records["delivery_file"])) else (
            2 if os.path.isfile(os.path.join(path, records["plan_approval_file"])) else 1)
        if isinstance(ref, str) and ref.endswith(".md"):
            plans.add(ref.rsplit("/", 1)[-1])
        if state > states.get(wanted, (0, ""))[0]:
            states[wanted] = (state, name)
    return states, plans


def joined(row):
    """The plan file name a row joins to, or "" for a row that joins nothing: one whose `file`, `id` or `revision`
    cell is no text, or whose file name holds a path part, which is never joined to the plans folder."""
    cell = row.get("file")
    if not all(isinstance(row.get(key), str) for key in ("file", "id", "revision")):
        return ""
    if cell in ("", ".", "..") or "/" in cell or "\\" in cell:
        return ""
    return cell + ".md"


def chosen(rows, pinned, recorded, ids):
    """(the plan file names to judge, in file-name order; one `superseded:` line per skip) from the index's ROWS, the
    file names its PINNED table holds, the names RECORDED by packet records, and IDS, the validator's plan pattern.

    The installed rows are those a pin row or a packet record names, and that one list is both sides of a skip: every
    installed row may name a supersession and may be skipped; a row that joins nothing does neither, and its plan is
    judged when a packet record names the file and otherwise not. A `supersedes` cell is read only when the whole of it,
    trimmed, is a plan id, one hyphen or one space and a revision, and an installed row carries that id and that
    revision; prose, a file name with a digest, `none`, an empty cell and a cell that is no text name nothing and skip
    nothing. A recorded plan with no row is judged, names nothing and is named by nothing.
    """
    strict = re.compile(r"(%s)[- ](%s)" % (ids, REVISION))
    installed = {}
    for row in rows:
        name = joined(row)
        if name and (name in pinned or name in recorded):
            installed[name] = row
    revisions = {}
    for name, row in sorted(installed.items()):
        revisions.setdefault((row["id"], row["revision"]), name)
    skipped = {}
    for name, row in sorted(installed.items()):
        cell = row.get("supersedes")
        found = strict.fullmatch(cell.strip()) if isinstance(cell, str) else None
        older = revisions.get(found.groups()) if found else None
        if older and older != name:
            skipped.setdefault(older, []).append(name)
    lines = ["superseded: %s -- %s supersedes it" % (older, name)
             for older in sorted(skipped) for name in skipped[older]]
    return sorted((set(installed) | set(recorded)) - set(skipped)), lines


def index_rows(values):
    """The rows of the plan index's block; Unreadable when the page, its block or its query cannot be read."""
    try:
        return plan_rows.rows(values)
    except (plan_rows.Refused, plan_rows.Failed) as error:
        raise Unreadable(str(error)) from None


def index_pins(page):
    """The file names the pin table of the index at PAGE holds; Unreadable when that table is not read whole."""
    try:
        return {name for name, _ in plan_rows.pins(read(page))}
    except ValueError as error:
        raise Unreadable("%s: %s" % (page, error)) from None


def dependency_lines(text, heading, field="Dependencies"):
    """{packet id: the text of its FIELD line (Dependencies, or Readiness)}."""
    found, current = {}, None
    for line in text.split("\n"):
        match = heading.match(line)
        if match:
            current = match.group(1)
        elif current and line.startswith("- **%s:**" % field):
            found[current] = line
    return found


def claim_of(line, full, validator):
    """The PLAN/ID a Readiness LINE claims delivered, or "": `delivered under WORDS (PLAN/ID)` with that one bracket
    holding one whole packet id and nothing else, or `delivered in pull request`, which names the packet FULL itself.
    The live form `delivered under revision r16 and merged as commit ...` holds no bracket and claims nothing."""
    found = re.search(r"\bdelivered under\b(.*)", line)
    if found:
        brackets = re.findall(r"\(([^()]*)\)", found.group(1))
        if len(brackets) == 1 and re.fullmatch(r"%s/%s" % (validator.PLAN, validator.PACKET), brackets[0]):
            return brackets[0]
    return full if re.search(r"\bdelivered in pull request\b", line) else ""


def claims_of(entries, plans, validator, heading, skip):
    """{PLAN/ID of a packet: the PLAN/ID its own Readiness line claims delivered} over ENTRIES (as `undelivered`
    gives them), leaving out each packet in SKIP, which a record or an archive job already settles."""
    claims, lines = {}, {}
    for full, ident, _, name, _, _ in entries:
        if full not in skip:
            if name not in lines:
                lines[name] = dependency_lines(read(os.path.join(plans, name)), heading, "Readiness")
            target = claim_of(lines[name].get(ident, ""), full, validator)
            if target:
                claims[full] = target
    return claims


def owner_only(jobs, plan_id, name, checker):
    """The job folders whose decide.md names the packet and holds an unanswered Owner-only: decision."""
    try:
        folders = sorted(os.listdir(jobs))
    except OSError:
        return []
    word, held = re.compile(r"\b%s\b" % re.escape(name)), []
    for folder in folders:
        try:
            with open(os.path.join(jobs, folder, "decide.md"), encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError):
            continue
        if plan_id in text and word.search(text) and any(
                message.startswith("an owner-only decision waits") for _, message in checker.faults_of(text.splitlines(), True)):
            held.append(folder)
    return held


def titled_jobs(jobs, validator, landed_only=False):
    """{job folder: (first body line, [PLAN/ID, ...])} for each job folder whose decide.md first body line names a
    packet, the ids in the line's order; only folders holding landed.md when LANDED_ONLY (such a folder's note is the
    only one read). Unreadable when a note read holds a front-matter block and the reader cannot be loaded."""
    try:
        folders = sorted(os.listdir(jobs))
    except OSError:
        return {}
    phrase, found = re.compile(r"\b(%s) packet (%s)\b" % (validator.PLAN, validator.PACKET)), {}
    for folder in folders:
        if landed_only and not os.path.isfile(os.path.join(jobs, folder, "landed.md")):
            continue
        try:
            with open(os.path.join(jobs, folder, "decide.md"), encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError):
            continue
        seen = io.StringIO()  # the reader may print to stderr before it leaves: that text joins the one line
        try:
            with contextlib.redirect_stderr(seen):
                title = front_matter.first_line(text)
        except RuntimeError as error:
            raise Unreadable(" ".join([str(error), seen.getvalue()])) from None
        ids = list(dict.fromkeys("%s/%s" % pair for pair in phrase.findall(title)))
        if ids:
            found[folder] = (title, ids)
    return found


def named_by_jobs(jobs, validator, landed_only=False):
    """{job folder: [PLAN/ID, ...]} for each job folder whose decide.md first body line names a packet, in the line's
    order; only folders holding landed.md when LANDED_ONLY. Unreadable as `titled_jobs`."""
    return {folder: ids for folder, (_, ids) in titled_jobs(jobs, validator, landed_only).items()}


def archive_jobs(jobs, validator):
    """{job folder: [PLAN/ID, ...]} for each landed job folder whose first body line holds the word `archived` and
    whose landed.md records no merge commit; a landed.md that cannot be read leaves the folder landed."""
    found = {}
    for folder, (title, ids) in titled_jobs(jobs, validator, True).items():
        if not ARCHIVED.search(title):
            continue
        try:
            with open(os.path.join(jobs, folder, "landed.md"), encoding="utf-8") as handle:
                merged = MERGED.search(handle.read())
        except (OSError, UnicodeDecodeError):
            continue
        if not merged:
            found[folder] = ids
    return found


def archived_by_jobs(jobs, validator):
    """{PLAN/ID} named by an archive job (`archive_jobs`)."""
    return {ident for ids in archive_jobs(jobs, validator).values() for ident in ids}


def landed_by_jobs(jobs, validator):
    """{PLAN/ID} named, as `<plan id> packet <ID>`, by the first body line of decide.md of a job folder holding landed.md
    that is not an archive job."""
    gone = archive_jobs(jobs, validator)
    return {ident for folder, ids in named_by_jobs(jobs, validator, True).items() if folder not in gone for ident in ids}


def command_for(state, slug, ident, plan_name, worktree):
    """The command a packet in STATE runs next."""
    if state == 0:
        return "python3 -I %s %s %s %s %s   (in an author turn of pi-review.sh --turn)" % (
            os.path.join(HERE, "new_packet.py"), worktree, slug, ident, plan_name)
    if state == 1:
        return ("the plan-review turn (pi-review.sh --turn --slug %s --role plan-review --plan PLAN_FILE), "
                "then %s %s %s FINDINGS in a signer turn" % (slug, os.path.join(HERE, "approve.sh"), worktree, slug))
    done = subprocess.run([sys.executable, "-I", os.path.join(HERE, "delivery_status.py"), "--worktree", worktree],
                          capture_output=True, text=True, check=False)
    for row in done.stdout.splitlines():
        cells = row.split("\t")
        if len(cells) > 2 and cells[0] == slug:
            return cells[2]
    return "%s %s %s MSGFILE SOURCE" % (os.path.join(HERE, "ship.sh"), worktree, slug)


def undelivered(names, plans, validator, heading, delivered, closed=False):
    """The todo entries (packet, id, title, file, dependencies, plan id) of every undelivered packet (with CLOSED, every
    packet) of the newest revision of each plan id among NAMES, in file order; Unreadable for a plan that cannot be read or parsed."""
    todo = []
    texts = {name: read(os.path.join(plans, name)) for name in names}
    newest = {}  # a superseded revision adds no packets: only the highest revision of a plan id is read
    for name, text in texts.items():
        found_id = re.search(r"(?m)^id: (%s)$" % validator.PLAN, text)
        found_rev = re.search(r"(?m)^revision: r(\d+)$", text)
        if found_id and found_rev and int(found_rev.group(1)) >= newest.get(found_id.group(1), (-1, ""))[0]:
            newest[found_id.group(1)] = (int(found_rev.group(1)), name)
    for name in names:
        text = texts[name]
        match = re.search(r"(?m)^id: (%s)$" % validator.PLAN, text)
        if match and newest.get(match.group(1), (0, name))[1] != name:
            continue
        try:
            found = validator.packets(text)
        except ValueError as error:
            raise Unreadable("%s: %s" % (name, error)) from None
        if not match:
            raise Unreadable("%s has no plan id" % name)
        lines = dependency_lines(text, heading)
        for ident, title, block in found:
            full = "%s/%s" % (match.group(1), ident)
            deps = [match.group(1) + "/" + d for d in block["depends_on"]]
            deps += [d for d in re.findall(r"%s/%s" % (validator.PLAN, validator.PACKET), lines.get(ident, "")) if d not in deps]
            for other, _, _ in found:  # a bare packet id of this plan in the Dependencies line is a dependency too
                local = "%s/%s" % (match.group(1), other)
                if other != ident and local not in deps and re.search(
                        r"(?<![\w/-])%s(?![\w./-])" % re.escape(other), lines.get(ident, "")):
                    deps.append(local)
            if closed or full not in delivered:
                todo.append((full, ident, title, name, deps, match.group(1)))
    return todo


def in_progress(indexed, plans, validator, heading, started, delivered):
    """(the plan ids, sorted, that are started and hold an open packet; NEEDED, every packet an open packet of one of
    them depends on, through the open packets so reached) over every installed plan INDEXED; a plan that cannot be
    read or parsed is Unreadable."""
    entries = undelivered(indexed, plans, validator, heading, delivered)
    open_by_id = {full: deps for full, _, _, _, deps, _ in entries}
    queue = [full for full, _, _, _, _, plan_id in entries if plan_id in started]
    busy = sorted({full.split("/", 1)[0] for full in queue})
    needed = set()
    while queue:
        for dep in open_by_id.get(queue.pop(), []):
            if dep not in needed:
                needed.add(dep)
                queue.append(dep)
    return busy, needed


def refusal(start, attempts, state, slug, ident, name):
    """Why the start check refuses a packet at STATE, or "": the dry run (no attempt), approve.sh's `plan_check` (a packet
    record), none (a plan approval). START is (loaded profile, worktree). Starts no process, writes nothing."""
    import new_packet  # not at the top: new_packet imports this module
    loaded, worktree = start
    values, evidence = loaded.values, loaded.values["evidence"]
    probe = values["checks"]["label_kinds"].split()[0] + "-next-dry-run"  # the loader refuses an empty `label_kinds`
    plans = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])
    try:
        if state == 0:
            new_packet.make(loaded, worktree, probe, ident, name, NOBODY, write=False)
        elif state == 1:
            try:
                with open(os.path.join(attempts, slug, values["records"]["packet_file"]), encoding="utf-8") as handle:
                    record = json.load(handle)
                planfile = os.path.basename(record["plan_ref"])  # its base name only, as approve.sh reads it
            except (KeyError, TypeError):  # no `plan_ref`, or one that is no text; a read fault is a refusal below
                planfile = ""
            if not planfile or planfile.startswith("."):
                return "the packet record names no plan (plan_ref)"
            load(os.path.join(HERE, "checks", "plan_installed.py"), "plan_installed").check(
                plans, evidence["plan_index"], evidence["plan_validator"], planfile, str(record.get("plan_sha256") or ""))
            new_packet._labels(values, worktree, plans, probe, new_packet._read(os.path.join(plans, planfile), "plan"), planfile)
    except (new_packet.Refused, new_packet.ReconcileError, OSError, ValueError) as error:
        return " ".join(str(error).split())
    return ""


def packet_states(values, jobs, only, start=None):
    """(ENTRIES, EXTRA) from the profile VALUES: ENTRIES one `(full id, word, why, title, plan file, attempt state,
    slug)` per packet of each judged plan, in file then packet order; the word is `landed` (delivered), `archived`
    (named by an archive job, and not delivered), `blocked` (WHY holds its reasons, joined by `; `), `started` (an
    attempt, no blocked reason), `refused` (START's check refuses it; WHY is the refusal) or `ready`. The slug is the
    attempt's or, with no attempt, the one `next` suggests. START is None (no start check) or (loaded profile, worktree).
    EXTRA is the `superseded:` and `not in force:` lines, in the order printed. Writes nothing; Unreadable where
    `answer` exits 2."""
    evidence, records = values["evidence"], values["records"]
    root = os.path.expanduser(evidence["root"])
    plans = os.path.join(root, evidence["tree"], evidence["plans"])
    attempts = os.path.join(root, evidence["tree"], evidence["attempts"])
    states, named = attempts_of(attempts, records)
    validator = load(os.path.join(plans, evidence["plan_validator"]), "installed_validate_plan")
    checker = load(os.path.join(HERE, "checks", "owner_decision.py"), "owner_decision")
    limit = values["method"]["wip_limit"] if values["method"]["name"] else 0  # the hold needs a named method
    indexed, skipped = [], []
    if limit or not only:  # under the hold the count reads the whole index, with a plan file named too
        index = os.path.join(plans, evidence["plan_index"])
        recorded = {n for n in named if n != evidence["plan_index"] and os.path.isfile(os.path.join(plans, n))}
        indexed, skipped = chosen(index_rows(values), index_pins(index), recorded, validator.PLAN)
    rule = plan_state.answer(plans, evidence["plan_index"], evidence["plan_validator"], jobs)["plans"]
    gone = {entry["file"]: entry["line"] for entry in rule if entry["state"] == "superseded"}
    judged = [only] if only else indexed  # a plan file named: its packets alone, and no skip line, as today
    names = [name for name in judged if name not in gone]
    dropped = ["not in force: %s -- %s" % (name, gone[name]) for name in judged if name in gone]
    indexed = [name for name in indexed if name not in gone]  # the hold counts no plan that is not in force
    heading = re.compile(r"### (%s) \u2014 " % validator.PACKET)
    delivered = {packet for packet, (state, _) in states.items() if state == 3} | landed_by_jobs(jobs, validator)
    archived = archived_by_jobs(jobs, validator)  # a packet in `delivered` too reads `landed`: that word is tested first
    todo = undelivered(names, plans, validator, heading, delivered, True)
    claims = claims_of(todo, plans, validator, heading, delivered | archived)
    if limit:  # the hold's count reads the whole index: its claims too, whichever route
        claims.update(claims_of(undelivered(indexed, plans, validator, heading, delivered, True),
                                plans, validator, heading, delivered | archived))
    proved = set()
    if claims:  # a claim is met: the pin table is read, on both routes
        pins = index_pins(os.path.join(plans, evidence["plan_index"]))
        proved = {full for full, target in claims.items()
                  if target in delivered and any(pin.startswith(target.split("/", 1)[0] + "-r") for pin in pins)}
    delivered |= proved  # a proved claim is delivered: it wins over every other word and meets a dependant's wait
    closed = delivered | archived  # the hold's count closes both
    busy, needed, started = [], set(), set()
    if limit:
        started = {packet.split("/", 1)[0] for packet in set(states) | closed}
        busy, needed = in_progress(indexed, plans, validator, heading, started, closed)
    entries = []
    for full, ident, title, name, deps, plan_id in todo:
        state, slug = states.get(full, (0, ""))
        label = title.split(":", 1)[0].strip()
        slug = slug or (label if re.fullmatch(r"[a-z][a-z0-9-]*", label) else ident.lower())
        reasons = []
        if full not in closed:
            reasons = ["waits for archived " + d if d in archived else
                       "waits for %s%s" % (d, "" if d in states else " (no attempt records it)")
                       for d in deps if d not in delivered]
            if full in claims:  # not proved, or it would be delivered
                reasons.insert(0, "delivery claimed, no record")
            reasons += ["owner-only decision in jobs/%s" % j for j in owner_only(jobs, plan_id, ident, checker)]
            if limit and plan_id not in started and full not in needed and len(busy) >= limit:
                reasons.append(HELD % (limit, len(busy), ", ".join(busy)))
        word = "landed" if full in delivered else "archived" if full in archived else ("blocked" if reasons else "ready")
        why = "; ".join(reasons)
        if word == "ready":
            fault = refusal(start, attempts, state, slug, ident, name) if start else ""
            word, why = ("refused", fault) if fault else ("started" if state else "ready", "")
        entries.append((full, word, why, title, name, state, slug))
    return entries, ([] if only else skipped) + dropped


def answer(worktree, jobs, only):
    """The output lines, printed from `packet_states`."""
    loaded = profile.load(worktree)
    entries, extra = packet_states(loaded.values, jobs, only, (loaded, worktree))
    out, ready, begun, refused, early, waiting = [], [], [], [], [], []
    for full, word, why, title, name, state, slug in entries:
        if word == "blocked":
            waiting.append("blocked: %s -- %s" % (full, why))
        elif word == "started":
            begun.append("started: %s -- %s; run: %s" % (full, slug, command_for(state, slug, full.split("/", 1)[1], name, worktree)))
        elif word == "refused":
            (refused if state else early).append("refused%s: %s -- %s" % ("" if state else " at start", full, why))
        elif word == "ready" and out:
            ready.append("ready: %s -- %s" % (full, title))
        elif word == "ready":
            out = ["next: %s -- %s" % (full, title),
                   "run: " + command_for(state, slug, full.split("/", 1)[1], name, worktree)]
    quiet = any(line.startswith("not in force:") for line in extra)
    return ((out + ready + begun + refused + early + waiting) or ([] if quiet else ["done: every packet delivered"])) + extra


def main(argv):
    """Exit status: 0 printed, 2 usage or a file that cannot be read."""
    opts, args = {}, list(argv)
    while args:
        item = args.pop(0)
        if item in ("--worktree", "--jobs") and args:
            opts[item] = args.pop(0)
        elif "only" not in opts and not item.startswith("-") and "/" not in item:
            opts["only"] = item
        else:
            opts = {}
            break
    worktree, jobs, only = opts.get("--worktree"), opts.get("--jobs"), opts.get("only")
    if worktree is None:
        sys.stderr.write(USAGE + "\n")
        return 2
    try:
        if jobs is None:
            home = os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(profile.load(worktree).values["evidence"]["root"])
            jobs = os.path.join(home, "jobs")
        lines = answer(worktree, jobs, only)
    except (Unreadable, profile.Refusal) as error:
        sys.stderr.write("next_packet: " + " ".join(str(error).split()) + "\n")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
