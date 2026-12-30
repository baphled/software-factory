#!/usr/bin/env python3
"""plans_install.py WORKTREE PLAN... --review PLAN=SID... --author PLAN=SID... [--ack-validator] [--as-written NAME]:
install a project's plan validator, plans and index.

Run by an agent in a signer turn of `pipeline/pi-review.sh --turn --role sign` (stages/00-plan-approval.md, "Installing
a plan"): three different persisted Pi sessions per plan, the same rule as plan approval. PLAN of --review and
--author is the plan file's base name. For each plan the reviewer's session was launched as a profile
`review.plan_reviewers` agent, holds the plan's sha256, and its last assistant message ends `VERDICT: ACCEPT` then a
`FINDINGS:` line; the author's is a persisted Pi session a model ran; the running session (`PI_SESSION_ID`) was
launched as a `review.signers` agent, holds every plan's sha256, and is none of those authors or reviewers. Every
refusal but two comes before the first write. --ack-validator also needs this checkout's validate_plan.py to equal the
one at pipeline/validate_plan.py in the profile's reviewed commit; --as-written NAME also needs a line `AS-WRITTEN:
NAME` in that plan's reviewer's last message. The index gains an `Installed by:` line per plan naming the three
sessions of its first install, which its record holds.

It reads the profile through profile.load of WORKTREE and the policy file
the profile's `admission.policy` names from the profile's reviewed commit. The grammar comes from the policy's
`plan` table exactly as validate_plan.py's docstring defines: PLAN and PACKET are the inner text of the FIRST
capture group of `plan.id` and `plan.heading` -- a plain `(` group whose text carries no inline flag such as `(?m)`
and compiles bare; anything off that shape is refused and nothing is written. SECTION is `plan.section` verbatim.

Then, under `<evidence.root>/<evidence.tree>/<evidence.plans>`, it writes validate_plan.py (the checkout's copy
with the three `None` constants replaced), one copy of every PLAN named, one record of each PLAN named,
and PLAN-INDEX.md: the signer's table
(signers/plan_approval.py reads the `validate_plan.py` row through _pinned_validator_sha256) with one row per plan,
then a Dataview block that lists each plan page of the plans folder from its front matter (and the install is
refused, before the first write, when that block would match no page, the plans of the run counted), then
plan_list.py's table of every plan in the folder and in the run (made again for each write of the index). The block's
folder is the plans folder relative to the vault, which is `evidence.vault` or, unset, the nearest ancestor of
`evidence.root` holding `.obsidian`, else the root; a vault that cannot be resolved, a plans folder outside it
and a path inside it that the query cannot carry are refused before the first write.
A plan of more than four packets (a large plan) installs only when its reviewer's session also holds the first line
of templates/plan-review-structure.txt, searched for as a literal as the digest is. The count is made with the validator
this run judges by (pipeline/checks/review_turns.py, as approve.sh counts); a prompt file that cannot be read refuses
a large plan only. The refusal comes before the first write.
A plan of four packets or fewer installs only when the reviewer's last message, the one read above, also weighs every
path of its packets' records in a `WEAKENS/STRENGTHENS:` section (pipeline/checks/review_weighs.py, in this process,
as approve.sh judges a packet's review); the refusal, one line naming the plan, comes before the first write. A large
plan is not judged here: its review is the structure review, which weighs no path, and each of its packets' reviews
is judged at approve.sh. A plan created before the cut of 2026-12-26 is not judged.
With a method named and its `[method] breaker_revisions` N above 0, a new plan of the run (no row of the index names
it) whose front-matter revision is past N is refused before the first write: it is re-pitched as a new plan with a new
number, or split, and not revised again. A new plan whose name says one revision and whose front matter another is
refused the same way, whatever the cap: the circuit breaker cannot tell its revision.
Before the first write too, the attempts folder is read (pipeline/checks/live_deliveries.py): a plan of the run that an
approved attempt, whatever its state, cites at other bytes is refused, and so is a new revision of a plan with a live
delivery (approved, neither merged nor closed): it merges or is closed first, or the change becomes a new plan; a
record that cannot be judged refuses the run naming it.
A record is a JSON file `<plan>.json` in a folder beside the plans folder (a dot, the plans folder's name, `-installs`),
linked into place whole and never rewritten; the index is made from the rows it keeps and the records, so a plan the
index lost, which has a record, gets its row and line back at the next install, by install time then name among the
rows the index lacks, and as written when the installed validator's AS_WRITTEN holds its digest. A records folder
that cannot be listed, a record that is no record (its keys, its time, a backtick, a pipe or a control character in
it, its name), a record whose plan file is missing or changed, and a plan of the run the index cannot hold are
refused, one line, before the first write.
The page is written whole, so an index that holds a block has it replaced and never gains a second. Every file
written in the plans and records folders goes to a temporary file moved or linked into place. After each write of the
index the records are read again and the index made again while any arrived meanwhile: after the fifth write with
records still arriving, or when that read refuses a record, the run exits 1 with its files and records written, and
the same command run again finishes.
A plan is installed only if the validator as installed passes it, and only once: a same-named file with other bytes
is refused -- a plan's bytes are never replaced. A validator that differs from the installed one moves the index's
pin only with --ack-validator; --as-written NAME (repeatable, a plan of the run) lists that plan's sha256 in the
validator's AS_WRITTEN and names it under the index table; the same bytes again need no ack. An install keeps the rows
of the plans it is not asked to install: a plan of the index not of the run keeps its row, its `Installed by:` line and
its `Accepted as written` name when its file still has its row's sha256 (and its digest stays in AS_WRITTEN), and a
file missing or changed, or a row twice, refuses the run naming it. Exit 0 installed, 1 refused, 2 usage. Standard library only.
Each plan's job gets the run's line (stage_note.py): `installed`, or `stopped:` when the circuit breaker refuses it.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import plan_list  # noqa: E402
import plan_rows  # noqa: E402
import profile  # noqa: E402
import stage_note  # noqa: E402


class Refused(Exception):
    """The installer writes nothing, but for the two refusals of its remake after the index is written: why."""


class Breaker(Refused):
    """A new plan past the circuit breaker (`plan`, its base name): the one refusal whose plan's job is told."""

    def __init__(self, plan, message):
        super().__init__(message)
        self.plan = plan


VALIDATOR_PATH = "pipeline/validate_plan.py"  # where a project's reviewed commit holds the validator it may acknowledge
PROMPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates",
                      "plan-review-structure.txt")  # the structure prompt of this checkout: its first line is the term
_SPEC = importlib.util.spec_from_file_location("review_turns", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "checks", "review_turns.py"))
review_turns = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(review_turns)  # the review-turn check, as approve.sh runs it: its LIMIT and `count`
_SPEC = importlib.util.spec_from_file_location("live_deliveries", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "checks", "live_deliveries.py"))
live_deliveries = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(live_deliveries)  # the states of the attempts folder, for the two refusals before the first write
shown = live_deliveries.plan_installed.shown
_SPEC = importlib.util.spec_from_file_location("review_weighs", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "checks", "review_weighs.py"))
review_weighs = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(review_weighs)  # the weighing check, as approve.sh runs it: `judge` and `scope`


def observation():
    """The signers' session_observation module, loaded by path (this script's sibling folder), as pi-review.sh does."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "signers",
                        "session_observation.py")
    spec = importlib.util.spec_from_file_location("session_observation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pi_session(so, role, name, sid):
    """Refuse unless SID is a persisted Pi session."""
    try:
        is_pi = so._store_for(sid) == "pi"
    except ValueError:
        is_pi = False
    if not is_pi:
        raise Refused("%s: the %s session %r is not a persisted Pi session" % (name, role, sid))


def reviewed(so, name, sid, plan_sha, agents):
    """The reviewer's last assistant message and its last lines, after the refusals: a plan reviewer's session
    holding the plan's digest, ending `VERDICT: ACCEPT` then a `FINDINGS:` line."""
    pi_session(so, "reviewer", name, sid)
    try:
        so.observe("reviewer", sid, [plan_sha])
        agent = so._session_agent(sid)
        text = so.last_assistant_text(sid)
    except ValueError as error:
        raise Refused("%s: reviewer session %s cannot be corroborated: %s" % (name, sid, error)) from None
    if agent not in agents:
        raise Refused("%s: reviewer session %s was launched as %r, not as %s" % (name, sid, agent,
                                                                                " or ".join(sorted(agents))))
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2 or lines[-2] != "VERDICT: ACCEPT" or not lines[-1].startswith("FINDINGS:"):
        raise Refused("%s: reviewer session %s does not end with 'VERDICT: ACCEPT' and a 'FINDINGS:' line"
                      % (name, sid))
    return text, lines


def check_sessions(values, args, raws):
    """Refuse unless every plan has a reviewer and an author, all different, and the running session is a signer's.
    Returns (signer, {name: (author, reviewer, the reviewer's last lines, the reviewer's last message)}); reads only
    sessions."""
    so = observation()
    named = {}
    for role, items in (("review", args.review), ("author", args.author)):
        for name, sid in items:
            if name not in raws:
                raise Refused("--%s names %s, which is not a plan of this run" % (role, name))
            if name in named.setdefault(role, {}):
                raise Refused("--%s names %s twice" % (role, name))
            named[role][name] = sid
    pairs = {}
    for name, raw in raws.items():
        reviewer, author = named.get("review", {}).get(name), named.get("author", {}).get(name)
        if not reviewer or not author:
            raise Refused("%s needs --review and --author sessions" % name)
        if reviewer == author:
            raise Refused("%s: the reviewer's session is also the author's" % name)
        text, lines = reviewed(so, name, reviewer, hashlib.sha256(raw).hexdigest(),
                               set(values["review"]["plan_reviewers"]))
        pi_session(so, "author", name, author)
        try:
            so.observe("author", author, [])
        except ValueError as error:
            raise Refused("%s: author session %s cannot be corroborated: %s" % (name, author, error)) from None
        pairs[name] = (author, reviewer, lines, text)
    signer = os.environ.get("PI_SESSION_ID", "")
    agents = set(values["review"]["signers"])
    if not signer.strip():
        raise Refused("PI_SESSION_ID is unset: install plans only in a signer turn (pipeline/pi-review.sh --turn "
                      "--role sign %s WORKTREE PROMPT_FILE)" % " or ".join(sorted(agents)))
    others = [sid for pair in pairs.values() for sid in pair[:2]]
    try:
        so.observe_signer(signer, agents, [hashlib.sha256(raw).hexdigest() for raw in raws.values()], others)
    except ValueError as error:
        raise Refused("signer session %s cannot install: %s" % (signer, error)) from None
    return signer, pairs


def session_pair(text):
    """(NAME, SID) of one `NAME=SID` argument."""
    name, _, sid = text.partition("=")
    if not name or not sid or "=" in sid:
        raise argparse.ArgumentTypeError("%r is not PLAN=SESSION_ID" % text)
    return name, sid


def first_group(pattern):
    """The inner text of PATTERN's first capture group: from the first `(` that is neither escaped nor `(?`, to its
    balanced `)` with escapes skipped; None when the pattern holds no such group."""
    depth, start, i = 0, None, 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            i += 1
        elif char == "(":
            if start is None and pattern[i + 1:i + 2] != "?":
                start = i + 1
            depth += start is not None
        elif char == ")" and start is not None:
            depth -= 1
            if depth == 0:
                return pattern[start:i]
        i += 1
    return None


def grammar(table):
    """(PLAN, PACKET): the first capture group's inner text of the policy plan table's `id` and `heading`, of the
    shape validate_plan.py embeds; anything off the shape is refused."""
    values = []
    for key in ("id", "heading"):
        pattern = table.get(key)
        inner = first_group(pattern) if isinstance(pattern, str) else None
        if inner is None:
            raise Refused("the policy's plan.%s holds no capture group" % key)
        if re.search(r"\(\?[aiLmsux]", inner):
            raise Refused("the policy's plan.%s carries an inline flag inside its capture group" % key)
        try:
            re.compile(inner)
        except re.error:
            raise Refused("the policy's plan.%s group text does not compile bare" % key) from None
        values.append(inner)
    return values


def rendered(source, plan_id, packet, section, as_written=()):
    """validate_plan.py's source with its three None constants replaced by the grammar's texts, and AS_WRITTEN by the
    sorted sha256s of the plans accepted as written."""
    values = {"PLAN": plan_id, "PACKET": packet, "SECTION": section}
    source = re.sub(r"^(PLAN|PACKET|SECTION) = None$", lambda m: "%s = %r" % (m[1], values[m[1]]), source, flags=re.M)
    return re.sub(r"^AS_WRITTEN = \(\)$", lambda _: "AS_WRITTEN = %r" % (tuple(sorted(as_written)),), source,
                  flags=re.M)


def passes(validator_raw, plan_raw):
    """(exit status, stderr) of the validator as rendered, run isolated on a temp copy of the plan bytes."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, raw in (("validate.py", validator_raw), ("plan.md", plan_raw)):
            write(os.path.join(tmp, name), raw)
        run = subprocess.run([sys.executable, "-I", "-B", os.path.join(tmp, "validate.py"),
                              os.path.join(tmp, "plan.md")], capture_output=True, text=True, check=False)
    return run.returncode, run.stderr


def read_or_none(path):
    """The file's bytes, or None when it is not there yet."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def structure_line():
    """The structure prompt's first line; Refused when the prompt cannot be read or holds no line."""
    try:
        with open(PROMPT, encoding="utf-8") as handle:
            line = handle.readline().rstrip("\n")
    except (OSError, UnicodeError) as error:
        raise Refused("plan-review-structure.txt: %s" % (getattr(error, "strerror", None) or error)) from None
    if not line:
        raise Refused("templates/plan-review-structure.txt holds no first line")
    return line


def write(path, raw):
    """RAW written whole to a temporary file and moved over PATH: no reader meets half a file."""
    tmp = temporary(path, raw)
    try:
        os.replace(tmp, path)
    except OSError:
        os.remove(tmp)
        raise


def temporary(path, raw):
    """RAW written whole to `.<base name>.<process id>.tmp` beside PATH: the temporary file's path."""
    tmp = os.path.join(os.path.dirname(path), ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    with open(tmp, "wb") as handle:
        handle.write(raw)
    return tmp


def record(folder, item):
    """ITEM, a plan's record, as `<name>.json` in FOLDER, linked into place whole; a record already there stays."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, item["name"] + ".json")
    tmp = temporary(path, (json.dumps(item, sort_keys=True) + "\n").encode("utf-8"))
    try:
        os.link(tmp, path)
    except FileExistsError:
        pass
    finally:
        os.remove(tmp)


PAGE_WRITES = 5  # the page writes of one install, its stop line saying "five"
ROW = re.compile(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$")
ACCEPTED = "Accepted as written (earlier checks only): "
# The index's Dataview block. Its lines hold no pipe and no backticked `.md` name, so the signer's pin reader and
# the next-packet answer read the page as they did before it.
BLOCK = ('```dataview\n'
         'TABLE WITHOUT ID file.name AS "file", id, revision, status, supersedes, created, scope\n'
         'FROM "%s"\n'
         'WHERE schema\n'
         'SORT file.name ASC\n'
         '```\n')
KEYS = ("name", "plan", "revision", "sha256", "signer", "author", "reviewer", "installed")  # a record's string keys
INSTALLED = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
UNPAGEABLE = re.compile(r"[`|\x00-\x1f\x7f]")  # what no index row or line may hold
UNQUOTABLE = re.compile(r'["`\\]|[\x00-\x1f\x7f]')  # what no FROM folder of the block may hold


def queried_folder(evidence, folder):
    """FOLDER, the plans folder, relative to the vault, its parts joined by `/`: the block's FROM.

    The vault is `evidence.vault`, resolved and required to be there, or, unset, the nearest ancestor of
    `evidence.root` holding an `.obsidian` folder, else the root, which an install may still have to make. A plans
    folder outside the vault, or a relative path the query cannot carry, is refused.
    """
    named = evidence["vault"]
    if named:
        try:
            vault = os.path.realpath(os.path.expanduser(named), strict=True)
        except OSError as error:
            raise Refused("the vault %s cannot be resolved: %s" % (named, error.strerror)) from None
    else:
        vault = plan_rows.vault(evidence)
    here = os.path.realpath(folder)
    if here != vault and not here.startswith(vault + os.sep):
        raise Refused("the plans folder %s is not inside the vault %s" % (here, vault))
    relative = "/".join(os.path.relpath(here, vault).split(os.sep))
    if UNQUOTABLE.search(relative):
        raise Refused("the plans folder is %r inside the vault, which no Dataview query can name" % relative)
    return relative


def installed_by(item):
    """The index's `Installed by:` line of a record."""
    return "Installed by: %s: signer %s, author %s, reviewer %s" % (item["name"], item["signer"], item["author"],
                                                                  item["reviewer"])


def flaw(item, name):
    """Why ITEM cannot be the record of plan NAME (read from its file, or the one a run would write), else None."""
    if not isinstance(item, dict) or not all(isinstance(item.get(key), str) for key in KEYS):
        return "it is not an object holding the string keys " + ", ".join(KEYS)
    if not INSTALLED.fullmatch(item["installed"]):
        return "its installed time is of the wrong form"
    if any(UNPAGEABLE.search(item[key]) for key in KEYS):
        return "it holds a backtick, a pipe or a control character, which the index cannot hold"
    if item["name"] != name:
        return "its name is %r, not %r" % (item["name"], name)
    return None


def read_records(folder, plans, evidence, raws):
    """{name: record} of the `.json` files of FOLDER, the records folder (none when it is not there). Refused, naming
    the folder or the file, for a folder that cannot be listed and a record that is no record, names the validator or
    the index, or whose plan is not in PLANS, the plans folder, or in RAWS, the run's plans, at its sha256."""
    try:
        files = [name for name in os.listdir(folder) if name.endswith(".json")]
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise Refused("%s cannot be read: %s" % (folder, error.strerror)) from None
    found = {}
    for file in files:
        path, name = os.path.join(folder, file), file[:-len(".json")]
        raw = read_or_none(path)
        try:
            item = json.loads(raw.decode("utf-8")) if raw is not None else None
        except (ValueError, RecursionError):
            item = None
        why = flaw(item, name)
        if why is None and name in (evidence["plan_validator"], evidence["plan_index"]):
            why = "its name is the validator's or the index's"
        if why:
            raise Refused("%s is no record: %s" % (path, why))
        held = [raws.get(name), read_or_none(os.path.join(plans, name))]
        if item["sha256"] not in [hashlib.sha256(raw).hexdigest() for raw in held if raw is not None]:
            raise Refused("%s: %s is missing from the plans folder or its bytes changed: restore it" % (path, name))
        found[name] = item
    return found


def revision_of(raw):
    """The digits of the plan's front-matter revision, as the validator's `check` reads them: the first `revision:`
    line between the first two `---` lines, its leading zeros gone (no revision at all, or zeros alone, read `0`)."""
    return front(raw).get("revision", "")[1:].lstrip("0") or "0"


def front(raw):
    """The plan's front-matter fields: the first `key: value` of each line between the first two `---` lines (none
    when the text opens with no `---` line)."""
    lines = raw.decode("utf-8", "replace").split("\n")
    body = lines[1:lines.index("---", 1)] if lines[:1] == ["---"] and "---" in lines[1:] else []
    fields = {}
    for line in body:
        if ": " in line:
            fields.setdefault(*line.split(": ", 1))
    return fields


def breaker(method, base, raw):
    """Refuse a new plan of the run past the method's circuit breaker: with a method named and its `[method]
    breaker_revisions` above 0, a front-matter revision past the cap. A name of the shape `-rN-` is read first and
    must agree with the front matter, whatever the cap: either number could hide an overrun. Reads no file, and
    raises nothing but its two refusals for a plan the validator passed, however long its revision."""
    cap = method["breaker_revisions"]
    if not method["name"] or not cap:
        return
    revision = revision_of(raw)
    found = plan_list.NAME.fullmatch(base)
    if found and (found[2].lstrip("0") or "0") != revision:
        raise Refused("%s: its name says r%s but its front matter says r%s: the circuit breaker cannot tell its "
                      "revision" % (base, found[2].lstrip("0") or "0", revision))
    if len(revision) > 6 or int(revision) > cap:  # above 6 digits it is past every cap: int() never sees it
        raise Breaker(base, "%s: revision r%s is past the circuit breaker ([method] breaker_revisions = %d): re-pitch it "
                      "as a new plan with a new number, or split it; do not revise it again" % (base, revision, cap))


def frozen(attempts, records, plans):
    """Refuse, before the first write, the plans of the run an approved attempt cites at other bytes (a merged
    delivery's citation is the record of what was built) and a new revision of a plan with a live delivery: one line
    names every cause; a record checks/live_deliveries.py cannot judge refuses the run naming it."""
    try:
        found, _ = live_deliveries.states(attempts, records)
    except live_deliveries.Cannot as error:
        raise Refused(str(error)) from None
    faults = []
    for base, raw, _ in plans:
        digest, ident = hashlib.sha256(raw).hexdigest(), front(raw).get("id")
        for state, slug, packet_id, cited, sha, approved in found:
            if approved and base == cited and digest != sha:
                faults.append("%s is cited by the approved packet of %s at %s, not %s: a cited plan's bytes are never "
                              "replaced" % (shown(base), shown(slug), shown(sha), digest))
            if state == "live" and base != cited and packet_id.rpartition("/")[0] == ident:
                faults.append("%s revises a plan with a live delivery: %s (%s, from %s): it merges or is closed first, or "
                              "the change becomes a new plan" % (shown(base), shown(slug), shown(packet_id), shown(cited)))
    if faults:
        raise Refused("; ".join(faults))


def kept_rows(folder, evidence, run):
    """The old index's signer-table rows of plans not in RUN, kept when the plan's file still has its row's sha256:
    ([(name, sha256)], {name: its `Installed by:` line}, the names on its `Accepted as written` line), and `seen`,
    the names of the table's rows, the validator's and the run's included: a plan of the run not in it is new.
    The validator row is skipped; no index is no kept row; a bad table line, or a kept file missing or changed, is
    refused."""
    raw = read_or_none(os.path.join(folder, evidence["plan_index"]))
    if raw is None:
        return [], {}, set(), set()
    lines = raw.decode("utf-8", "replace").splitlines()
    if "| name | sha256 |" not in lines:
        raise Refused("%s holds no `| name | sha256 |` table" % evidence["plan_index"])
    start = lines.index("| name | sha256 |")
    end = next((i for i in range(start, len(lines)) if not lines[i].strip()), len(lines))
    rows, seen = [], set()
    if lines[start + 1:start + 2] != ["| --- | --- |"]:
        raise Refused("%s holds no rule line under its table header" % evidence["plan_index"])
    for line in lines[start + 2:end]:
        found = ROW.match(line)
        if not found:
            raise Refused("%s holds a table line that is no row: %r" % (evidence["plan_index"], line))
        name, sha = found.groups()
        if name in seen:
            raise Refused("%s holds the row %r twice" % (evidence["plan_index"], name))
        seen.add(name)
        if name == evidence["plan_validator"] or name in run:
            continue
        if name != os.path.basename(name):
            raise Refused("%s holds the row %r off the plans folder" % (evidence["plan_index"], name))
        there = read_or_none(os.path.join(folder, name))
        if there is None:
            raise Refused("%s is kept by the index but is missing from %s: restore it" % (name, folder))
        if hashlib.sha256(there).hexdigest() != sha:
            raise Refused("%s is kept by the index but its bytes changed: restore it" % name)
        rows.append((name, sha))
    kept = {name for name, _ in rows}
    notes = {name: line for line in lines[end:] for name in kept if line.startswith("Installed by: %s: " % name)}
    accepted = set()
    for line in lines[end:]:
        if line.startswith(ACCEPTED):
            accepted |= kept & set(line[len(ACCEPTED):].split(", "))
    return rows, notes, accepted, seen


def written(raw):
    """The sha256s on the `AS_WRITTEN = ` line of an installed validator's bytes (none for no validator)."""
    lines = re.findall(r"^AS_WRITTEN = (.*)$", (raw or b"").decode("utf-8", "replace"), re.M)
    return set(re.findall(r"[0-9a-f]{64}", "".join(lines)))


def page(evidence, digest, kept, notes, items, accepted, block, listing):
    """The index's bytes: the validator's row with DIGEST, the KEPT rows in the page's order, then each record of ITEMS
    they lack by install time, then name; the `Installed by:` lines (a record's, else the page's NOTES); the
    ACCEPTED names; the BLOCK and the plan LISTING."""
    shas = dict(kept)
    names = [name for name, _ in kept]
    names += sorted(set(items) - set(names), key=lambda name: (items[name]["installed"], name))
    rows = ["| name | sha256 |", "| --- | --- |", "| `%s` | `%s` |" % (evidence["plan_validator"], digest)]
    rows += ["| `%s` | `%s` |" % (name, shas[name] if name in shas else items[name]["sha256"]) for name in names]
    text = "\n".join(rows) + "\n\n"
    text += "".join((installed_by(items[name]) if name in items else notes[name]) + "\n"
                    for name in names if name in items or name in notes)
    text = text.rstrip("\n") + "\n"
    if accepted:
        text += "\n%s%s\n" % (ACCEPTED, ", ".join(sorted(accepted)))
    return (text + "\n" + block + "\n" + listing).encode("utf-8")


def install(loaded, args, out=sys.stdout):
    """Read the policy, take the grammar, check the pin and every plan, then write; nothing before that."""
    values = loaded.values
    if not values["admission"]["policy"]:
        raise Refused("the profile names no [admission] policy: add one through a reviewed change")
    try:
        blob = profile.read_blob(loaded.common, loaded.commit, values["admission"]["policy"], values["name"])
        table = json.loads(blob.decode("utf-8"))["plan"]
    except (ValueError, KeyError, TypeError):
        raise Refused("%s holds no plan table" % values["admission"]["policy"]) from None
    plan_id, packet = grammar(table)
    try:
        section = table["section"]
        re.compile(section)
    except (KeyError, TypeError, re.error):
        raise Refused("the policy's plan.section is not a compiling pattern") from None
    bases = [os.path.basename(name) for name in args.plans]
    listed = set()
    for name in args.as_written:
        if name not in bases:
            raise Refused("%s is not a plan of this run" % name)
        raw = read_or_none(args.plans[bases.index(name)])
        if raw is None:
            raise Refused("cannot read %s" % name)
        listed.add(hashlib.sha256(raw).hexdigest())
    raws = {}
    for name, path in zip(bases, args.plans):
        raws[name] = read_or_none(path)
        if raws[name] is None:
            raise Refused("cannot read %s" % name)
    if len(set(bases)) != len(bases):
        raise Refused("two plans of this run share a base name")
    signer, pairs = check_sessions(values, args, raws)
    evidence = values["evidence"]
    folder = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])
    queried = queried_folder(evidence, folder)
    block = BLOCK % queried  # before any write
    kept, kept_notes, kept_accepted, seen = kept_rows(folder, evidence, bases)
    records = os.path.join(os.path.dirname(folder), ".%s-installs" % os.path.basename(folder))
    stored = read_records(records, folder, evidence, raws)
    shas = dict(kept)
    validator = os.path.join(folder, evidence["plan_validator"])
    there = read_or_none(validator)
    back = {name for name, item in stored.items()  # put back from a record
            if name not in shas and name not in bases and item["sha256"] in written(there)}
    listed |= {shas[name] for name in kept_accepted} | {stored[name]["sha256"] for name in back}
    for name in args.as_written:
        if "AS-WRITTEN: %s" % name not in pairs[name][2]:
            raise Refused("%s: the reviewer's last message holds no line 'AS-WRITTEN: %s'" % (name, name))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "validate_plan.py"), "rb") as handle:
        source_raw = handle.read()
    if args.ack_validator:
        try:
            merged = profile.read_blob(loaded.common, loaded.commit, VALIDATOR_PATH, values["name"])
        except profile.Refusal as error:
            raise Refused("--ack-validator needs the reviewed commit's %s: %s" % (VALIDATOR_PATH, error)) from None
        if merged != source_raw:
            raise Refused("--ack-validator: this validate_plan.py differs from the reviewed commit's %s: only "
                          "merged validator code moves the pin" % VALIDATOR_PATH)
    installed_raw = rendered(source_raw.decode("utf-8"), plan_id, packet, section, listed).encode("utf-8")
    if there is not None and there != installed_raw and not args.ack_validator:
        raise Refused("%s moves the pin only with --ack-validator" % evidence["plan_validator"])
    plans = []
    for name in args.plans:
        base = os.path.basename(name)
        if base in (evidence["plan_validator"], evidence["plan_index"]) or base in [item[0] for item in plans]:
            raise Refused("%s would overwrite the validator, the index or an earlier plan" % base)
        raw = raws[base]
        status, stderr = passes(installed_raw, raw)
        if status != 0:
            raise Refused("%s is not a plan the validator passes: %s" % (base, " ".join(stderr.split())))
        there_plan = read_or_none(os.path.join(folder, base))
        if there_plan not in (None, raw):
            raise Refused("%s is installed with other bytes: a plan's bytes are never replaced" % base)
        if base not in seen:  # a new plan of the run: past the method's circuit breaker, or of two revisions
            breaker(values["method"], base, raw)
        plans.append((base, raw, there_plan is not None))
    installed = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())  # one time for every record of the run
    mine = {}
    for base, raw, _ in plans:
        fields = front(raw)
        mine[base] = dict(name=base, plan=fields.get("id", ""), revision=fields.get("revision", ""),
                          sha256=hashlib.sha256(raw).hexdigest(), signer=signer, author=pairs[base][0],
                          reviewer=pairs[base][1], installed=installed)
        why = flaw(mine[base], base)
        if why:
            raise Refused("%s cannot be recorded: %s" % (base, why))
    # A large plan is reviewed one packet per turn, which its reviewer's session proves by holding the structure
    # prompt's first line (REQ-RG-03); counted with the validator this run judges by, as approve.sh counts.
    counted = installed_raw if args.ack_validator or there is None else there
    try:
        large = [base for base, raw, _ in plans if review_turns.count(counted, raw) > review_turns.LIMIT]
    except ValueError as error:  # the check's Cannot: the validator cannot count
        raise Refused(" ".join(str(error).split())) from None
    if large:
        line = structure_line()
        so = observation()
        for base in large:
            try:
                so.observe("reviewer", pairs[base][1], [line])
            except ValueError:
                raise Refused("%s holds more than %d packets and its reviewer session %s does not hold the first line "
                              "of templates/plan-review-structure.txt: a large plan is reviewed one packet per turn"
                              % (base, review_turns.LIMIT, pairs[base][1])) from None
    # A plan of four packets or fewer is installed on one review of its whole text, which must weigh every path of
    # its packets' records (pipeline/checks/review_weighs.py, as approve.sh judges a packet's review): the raw text
    # is judged, what approve.sh reads. A large plan's review is the structure review, which weighs no path.
    for base, raw, _ in plans:
        if base not in large:
            try:
                text = raw.decode("utf-8")
                review_weighs.judge(pairs[base][3], review_weighs.scope(text), [text])
            except (review_weighs.Refused, review_weighs.Cannot) as error:
                raise Refused("%s: the reviewer's last message is not weighed: %s" % (base, error)) from None
    attempts = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["attempts"])
    frozen(attempts, values["records"], plans)  # no revision over a live delivery, and no replaced citation: before any write
    held = {os.path.normpath("%s/%s" % (queried, base)): raw for base, raw, _ in plans}  # the plans as pages of the plans folder
    try:
        pages = plan_rows.matching(plan_rows.vault(evidence), block, held)  # before any write
    except plan_rows.Failed as error:
        raise Refused("the index block cannot be evaluated: %s" % error) from None
    if not pages:
        raise Refused("the index block matches no page of %s: nothing is written" % folder)
    os.makedirs(folder, exist_ok=True)
    for path, raw in ([(validator, installed_raw)] if there != installed_raw else []) + \
            [(os.path.join(folder, base), raw) for base, raw, exists in plans if not exists]:
        write(path, raw)
    for base, _, _ in plans:
        record(records, mine[base])
    stored = read_records(records, folder, evidence, raws)
    for _ in range(PAGE_WRITES):  # the page is made again while records keep arriving
        listing = plan_list.table(folder, attempts, installed_raw, {base: raw for base, raw, _ in plans},
                                  evidence["plan_validator"], values["records"]["plan_approval_file"])
        write(os.path.join(folder, evidence["plan_index"]),
              page(evidence, hashlib.sha256(installed_raw).hexdigest(), kept, kept_notes, {**mine, **stored},
                   set(args.as_written) | kept_accepted | back, block, listing))
        later = read_records(records, folder, evidence, raws)
        if later.keys() == stored.keys():
            break
        stored = later
    else:
        raise Refused("%s: records were added while this install wrote it five times: run it again"
                      % evidence["plan_index"])
    print("installed %s and %s in %s (%d plan(s))"
          % (evidence["plan_validator"], evidence["plan_index"], folder, len(plans)), file=out)
    return plans


def main(argv):
    """Exit status: 0 installed, 1 refused, 2 usage."""
    parser = argparse.ArgumentParser(description="install a project's plan validator, plans and index")
    parser.add_argument("worktree", help="a worktree of the project whose profile and policy are read")
    parser.add_argument("plans", nargs="+", metavar="PLAN", help="a plan file; installed under its basename")
    parser.add_argument("--review", action="append", default=[], type=session_pair, metavar="PLAN=SID",
                        help="the session of the plan reviewer who accepted PLAN (a base name); one per plan")
    parser.add_argument("--author", action="append", default=[], type=session_pair, metavar="PLAN=SID",
                        help="the persisted Pi session that wrote PLAN (a base name); one per plan")
    parser.add_argument("--ack-validator", action="store_true", help="install a validator that moves the pin")
    parser.add_argument("--as-written", action="append", default=[], metavar="NAME",
                        help="accept the named plan of this run by its exact bytes, with the earlier checks only")
    args = parser.parse_args(argv)
    start = time.strftime("%H:%M")  # the job of each plan gets the run's line: its id is its front matter's
    ident = lambda base, raw: next((line[4:] for line in raw.decode("utf-8", "replace").split("\n") if line.startswith("id: ")), base)
    try:
        plans = install(loaded := profile.load(args.worktree), args)
    except (profile.Refusal, Refused, OSError) as error:
        sys.stderr.write("plans_install: " + " ".join(str(error).split()) + "\n")
        if isinstance(error, Breaker):
            stage_note.note(loaded.values, "install", start, 1, plan=error.plan, finish="stopped: " + str(error))
        return 1
    for base, raw, _ in plans:
        stage_note.note(loaded.values, "install", start, 0, plan=base, finish="installed r%s %s (%s)" % (revision_of(raw), ident(base, raw), base))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
