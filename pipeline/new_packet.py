#!/usr/bin/env python3
"""new_packet.py WORKTREE SLUG PACKET_ID PLAN_FILE : make a delivery's work-packet record (packet.json).
new_packet.py WORKTREE PLAN_FILE SLUG=PACKET_ID... : the batch form, one record per pair, one plan: every pair is
checked first (a repeated slug, an existing record that is not moved aside, a plan or packet fault refuses with nothing written), then all
are written and each line printed. The batch form is the one whose arguments after the plan all hold `=`; no name holds `=` (a SLUG or PLAN_FILE
with one is a usage error), so four arguments whose last one has no `=` are always the one-packet form, a PACKET_ID
holding `=` then being refused as no packet of the plan, and a second plan file in a batch is a usage error.

The profile is read through profile.load of WORKTREE; the plan's live bytes come from the installed plans folder
(`<evidence.root>/<evidence.tree>/<evidence.plans>/PLAN_FILE`) and are refused unless the installed validator (the
copy in that folder, imported by path with its constants) passes them, with PACKET_ID one of its packet headings
(the validator's `packets` gives the title and block).
Before the validator is loaded, pipeline/checks/plan_installed.py judges the plan by its row in `evidence.plan_index`: the plan must be the newest installed revision of its plan (one row with its sha256, the file at those bytes, no later row), or nothing is written and the check's line is the refusal; the batch form is refused whole.
The record: record_type is the profile's records.packet_type, packet_id `<plan id>/<PACKET_ID>` from the front matter, title the heading's, plan_ref
`<ref_prefix>/<plans>/<PLAN_FILE>`, plan_sha256 of the plan bytes, author_session PI_SESSION_ID (refused when
unset or not a session id), the block's four path lists, one dependency entry per `depends_on` id -- the delivered
attempt whose packet.json names `<plan id>/<id>` and which holds a delivery.json beside it, refused otherwise
naming the id -- and release_disposition with every topic of disposition.TOPICS not-applicable under one fixed
statement. The bytes are checked through records.load_packet with the plan ids the gate's PlanLayout reads (from
the policy the profile's admission.policy names, read from the worktree) and written to
`<attempts>/SLUG/packet.json`, mode 0600, whole or not at all (a temporary sibling linked into place): the SLUG
folder is made when absent and must be a real folder directly inside the attempts folder (a symlink is refused), and
an existing record is refused with its bytes kept, unless it is the never-delivered record of another packet that a landed job of `<evidence.root>/jobs` names: that folder is moved to `<attempts>/_archived/SLUG` with a MOVED.md first. With `checks.label_kinds` set the slug and the plan must carry plain labels (pipeline/checks/plan_labels.py): the first
fault refuses, nothing written (the plan is read in full under checks.plain_names, bare_code_limit and not_codes of the
reviewed commit; `off` skips the plan); empty, no check. One stdout line: `packet <title> (<id>) packet_sha256=<hex> plan_sha256=<hex>`, the title
as written with control characters made spaces; a second line, `the PR needs open-pr.sh --title TEXT: <why>`, when
neither the heading words nor the label words fit the PR title limit measured with the longest allowed type, or
`checks.commit_policy` (read from WORKTREE, pr_title.py) cannot be used: advice only, the record and the exit are the
same. SLUG and PLAN_FILE carry no `/`, no `..` and no leading `-`. Exit 0 written, 1 refused, 2 usage, 4 no profile. Stdlib only.
On exit 0 the one-packet form appends its line to the slug's job (stage_note.py); the batch form and a child write none.
"""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # pipeline/: the profile loader
sys.path.insert(0, os.path.dirname(HERE))  # the repository root: runner.*

import next_packet  # noqa: E402
import pr_title  # noqa: E402
import profile  # noqa: E402
import stage_note  # noqa: E402
from runner.admission.reconcile.config import ReconcileError  # noqa: E402
from runner.admission.reconcile.disposition import TOPICS  # noqa: E402
from runner.admission.reconcile.gate import PlanLayout  # noqa: E402
from runner.admission.reconcile.records import SESSION, RecordGrammar, load_packet  # noqa: E402

STATEMENT = "This packet touches no release topic: it changes delivery tooling alone, so every topic is out of scope."
USAGE = ("usage: new_packet.py WORKTREE SLUG PACKET_ID PLAN_FILE\n"
         "       new_packet.py WORKTREE PLAN_FILE SLUG=PACKET_ID...")


class Refused(Exception):
    """Nothing is written: the message names why."""


def _read(path, label):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as error:
        raise Refused("%s %s is unreadable: %s" % (label, path, error)) from None


def _validator(folder, name):
    spec = importlib.util.spec_from_file_location("installed_validate_plan", os.path.join(folder, name))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (OSError, SyntaxError, ValueError, AttributeError) as error:
        raise Refused("%s does not load: %s" % (name, error)) from None
    return module


def _installed(plans, index, validator, name, raw):
    """The installed check (pipeline/checks/plan_installed.py), reached by path as `_labels` reaches the label check: the plan must be the newest installed revision of its plan, judged by the pin table of the plans folder's index (REQ-SG-01). Either of its refusals is a Refused with the check's line kept, so nothing is written."""
    spec = importlib.util.spec_from_file_location("plan_installed", os.path.join(HERE, "checks", "plan_installed.py"))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.check(plans, index, validator, name, hashlib.sha256(raw).hexdigest())
    except (OSError, SyntaxError, ValueError) as error:
        raise Refused(" ".join(str(error).split())) from None


def _labels(values, worktree, plans, slug, raw, plan_name):
    """With `checks.label_kinds` set: the first fault of the slug, then of the plan, is a Refused (REQ-LBL-03). The
    plan is read with the full rule under the settings of the reviewed profile (`checks.plain_names`,
    `bare_code_limit`, `not_codes`), beside the plans of PLANS; `off` skips the plan, never the slug. The check module
    is imported by path, so it is the one the gate runs."""
    checks = values["checks"]
    if not checks["label_kinds"].strip():
        return
    spec = importlib.util.spec_from_file_location("plan_labels", os.path.join(HERE, "checks", "plan_labels.py"))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        kinds = module.parse_kinds(checks["label_kinds"])
    except (OSError, SyntaxError, ValueError) as error:
        raise Refused("checks.label_kinds cannot be used: %s" % error) from None
    faults = module.check_name(slug, kinds)
    if faults:
        raise Refused("plain labels: the slug: line %d: %s" % faults[0])
    if checks["plain_names"] == "off":
        return
    policy = values["admission"].get("policy", "")
    if not policy:
        raise Refused("the profile names no [admission] policy")
    lower, commit_policy = False, checks["commit_policy"]
    if commit_policy:
        try:
            lower = module.lower_case_subjects(os.path.join(worktree, commit_policy))
        except ValueError:
            pass  # advice only below; an unusable commit policy keeps the stricter exact-case reading
    try:
        faults = module.check_plan_bytes(raw, kinds, os.path.join(worktree, policy), plans, checks["bare_code_limit"],
                                         checks["not_codes"].split(), lower)
    except ValueError as error:
        raise Refused("plain labels: %s: %s" % (plan_name, error)) from None
    if faults:
        raise Refused("plain labels: %s: line %d: %s" % ((plan_name,) + faults[0]))


def _delivered(attempts, packet_file, delivery_file, wanted):
    """The delivered attempt whose packet.json names WANTED and which holds a delivery.json beside it, or None."""
    try:
        names = sorted(os.listdir(attempts))
    except OSError:
        names = []
    for name in names:
        try:
            raw = _read(os.path.join(attempts, name, packet_file), "packet record")
            record = json.loads(raw.decode("utf-8"))
        except (Refused, ValueError, UnicodeDecodeError):
            continue  # a file in place of an attempt folder, or an unreadable packet record: not a match
        if isinstance(record, dict) and record.get("packet_id") == wanted \
                and os.path.isfile(os.path.join(attempts, name, delivery_file)):
            return name
    return None


def _check_folder(attempts, slug):
    """The attempt folder of SLUG (made or not) must be a real folder directly inside the attempts folder: a symlink
    is refused. The dry run and the write both call it, so a batch is refused whole. Returns the folder path."""
    folder = os.path.join(attempts, slug)
    if os.path.islink(folder):
        raise Refused("%s is a symbolic link: an attempt folder must be a real folder" % folder)
    if os.path.lexists(folder) and os.path.dirname(os.path.realpath(folder)) != os.path.realpath(attempts):
        raise Refused("%s is not a folder directly inside %s" % (folder, attempts))
    return folder


def _aside(root, attempts, slug, records, packet_id, validator):
    """(the old packet id, the landed jobs that name it) when the record under SLUG may be moved aside, else None (an
    existing record is then refused as before). It moves only when the record is a regular file holding an object with
    a string packet_id other than PACKET_ID, has no delivery.json beside it and is named by a landed job of
    `<root>/jobs`: an archived, never-built packet whose story was re-pitched under the same slug. A reader that
    cannot be loaded, or an `_archived` that is no real folder or already holds SLUG, is a Refused, before anything
    moves."""
    folder = os.path.join(attempts, slug)
    old = os.path.join(folder, records["packet_file"])
    if not os.path.isfile(old) or os.path.islink(old) \
            or os.path.lexists(os.path.join(folder, records["delivery_file"])):
        return None
    try:
        old_id = json.loads(_read(old, "packet record").decode("utf-8")).get("packet_id")
    except (Refused, ValueError, UnicodeDecodeError, AttributeError):
        return None  # not JSON, no object: refused as now
    if not isinstance(old_id, str) or old_id == packet_id:
        return None
    try:
        jobs = [job for job, ids in next_packet.named_by_jobs(os.path.join(root, "jobs"), validator, True).items()
                if old_id in ids]
    except next_packet.Unreadable as error:
        raise Refused(" ".join(str(error).split())) from None
    if not jobs:
        return None
    _archive_slot(attempts, slug)
    return old_id, jobs


def _archive_slot(attempts, slug):
    """`<attempts>/_archived/SLUG`: `_archived` is absent or a real folder, and SLUG is not in it, empty or not."""
    archived = os.path.join(attempts, "_archived")
    if os.path.lexists(archived) and (os.path.islink(archived) or not os.path.isdir(archived)):
        raise Refused("%s is not a real folder: the old packet is not moved into it" % archived)
    target = os.path.join(archived, slug)
    if os.path.lexists(target):
        raise Refused("%s exists: the old packet is not moved over it" % target)
    return target


def _move_aside(attempts, slug, old_id, new_id, jobs):
    """Move the attempt folder of SLUG to `_archived/SLUG`, its MOVED.md written whole first, so a folder never sits
    in `_archived` without its note; a fault leaves the folder in place or whole under `_archived`."""
    folder = os.path.join(attempts, slug)
    note = "moved %s\nfrom %s\nold packet %s\nnew packet %s\nlanded jobs that name the old packet:\n%s\n" % (
        time.strftime("%Y-%m-%d"), folder, old_id, new_id, "".join("- %s\n" % job for job in jobs))
    handle, temporary = tempfile.mkstemp(prefix=".MOVED.md.", dir=folder)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(note)
        os.replace(temporary, os.path.join(folder, "MOVED.md"))
    except BaseException:
        if os.path.lexists(temporary):
            os.unlink(temporary)
        raise
    os.makedirs(os.path.join(attempts, "_archived"), mode=0o700, exist_ok=True)
    os.rename(folder, _archive_slot(attempts, slug))


def _write_new(attempts, slug, name, payload):
    """Write PAYLOAD as <attempts>/SLUG/NAME, a new file: the attempt folder must be a real folder inside the attempts
    folder (a symlink there is refused, so nothing lands outside the evidence tree), and the record appears whole or not
    at all (written to a temporary sibling, then linked into place, which refuses an existing record)."""
    os.makedirs(attempts, exist_ok=True)
    folder = _check_folder(attempts, slug)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    _check_folder(attempts, slug)
    target = os.path.join(folder, name)
    if os.path.dirname(os.path.realpath(target)) != os.path.realpath(folder):
        raise Refused("%s is not a file directly inside %s" % (target, folder))
    handle, temporary = tempfile.mkstemp(prefix="." + name + ".", dir=folder)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        os.link(temporary, target)  # fails when the record exists: an existing record is never replaced
    except FileExistsError:
        raise Refused("%s exists: a packet record is never replaced" % target) from None
    finally:
        os.unlink(temporary)


def _dependencies(attempts, block, plan_id, prefix, attempts_name, packet_file, delivery_file):
    entries = []
    for dep in block["depends_on"]:
        wanted = plan_id + "/" + dep
        attempt = _delivered(attempts, packet_file, delivery_file, wanted)
        if attempt is None:
            raise Refused("dependency %s has no delivered attempt: no attempt's packet.json names it with a %s "
                          "beside it" % (wanted, delivery_file))
        where = "%s/%s/%s/" % (prefix, attempts_name, attempt)
        entries.append({"packet_id": wanted, "packet_ref": where + packet_file, "delivery_ref": where + delivery_file})
    return entries


def make(loaded, worktree, slug, heading, plan_name, session, write=True):
    """Build, check and write one packet record (with WRITE false: check only); the stdout line."""
    values, evidence = loaded.values, loaded.values["evidence"]
    root = os.path.expanduser(evidence["root"])
    plans = os.path.join(root, evidence["tree"], evidence["plans"])
    raw = _read(os.path.join(plans, plan_name), "plan")
    _installed(plans, evidence["plan_index"], evidence["plan_validator"], plan_name, raw)
    validator = _validator(plans, evidence["plan_validator"])
    try:
        text = raw.decode("utf-8")
        validator.check(text)
    except (UnicodeDecodeError, ValueError) as error:
        raise Refused("the installed validator refuses %s: %s" % (plan_name, error)) from None
    _labels(values, worktree, plans, slug, raw, plan_name)
    found = {name: (title, block) for name, title, block in validator.packets(text)}
    if heading not in found:
        raise Refused("packet %s is not a packet of %s" % (heading, plan_name))
    title, block = found[heading]
    policy_name = values["admission"].get("policy", "")
    if not policy_name:
        raise Refused("the profile names no [admission] policy")
    try:
        policy = json.loads(_read(os.path.join(worktree, policy_name), "policy").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Refused("%s is not JSON" % policy_name) from None
    try:
        plan_ids = PlanLayout.from_policy(policy).ids(raw)
    except ReconcileError as error:
        raise Refused(str(error)) from None
    packet_id = plan_ids[0] + "/" + heading
    records = values["records"]
    prefix, attempts_name = evidence["ref_prefix"].rstrip("/"), evidence["attempts"]
    attempts = os.path.join(root, evidence["tree"], attempts_name)
    record = {
        "record_type": records["packet_type"], "packet_id": packet_id, "title": title,
        "plan_ref": "%s/%s/%s" % (prefix, evidence["plans"], plan_name),
        "plan_sha256": hashlib.sha256(raw).hexdigest(), "author_session": session,
        "allowed_paths": block["allowed_paths"], "protected_paths": block["protected_paths"],
        "deliverables_new": block["deliverables_new"], "watched": block["watched"],
        "dependencies": _dependencies(attempts, block, plan_ids[0], prefix, attempts_name,
                                      records["packet_file"], records["delivery_file"]),
        "release_disposition": {topic: {"status": "not-applicable", "statement": STATEMENT} for topic in TOPICS},
    }
    payload = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8")
    load_packet(payload, plan_ids, RecordGrammar.from_values(values))  # a thin statement is refused here too
    # Advice only, decided before the write so that no fault follows a written record: the commit policy is the
    # worktree's, and one that cannot be used, or words that do not fit, only add the second line.
    commit_policy = values["checks"]["commit_policy"]
    advice = pr_title.advice(os.path.join(worktree, commit_policy) if commit_policy else "", title, packet_id)
    _check_folder(attempts, slug)
    moved = _aside(root, attempts, slug, records, packet_id, validator)
    if write:
        if moved:
            _move_aside(attempts, slug, moved[0], packet_id, moved[1])
        _write_new(attempts, slug, records["packet_file"], payload)
    else:
        if not moved and os.path.lexists(os.path.join(attempts, slug, records["packet_file"])):
            raise Refused("%s exists: a packet record is never replaced" % os.path.join(attempts, slug))
    line = "packet %s (%s) packet_sha256=%s plan_sha256=%s" % (pr_title.plain(title), packet_id,
                                                               hashlib.sha256(payload).hexdigest(),
                                                               hashlib.sha256(raw).hexdigest())
    return line if advice is None else line + "\n" + advice


def _plain(name):
    return bool(name) and "=" not in name and name not in (".", "..") and "/" not in name and ".." not in name and not name.startswith("-")


def main(argv):
    """Exit status: 0 written, 1 refused, 2 usage, 4 no profile."""
    start = time.strftime("%H:%M")
    batch = len(argv) >= 3 and "=" not in argv[1] and all("=" in a for a in argv[2:])
    if len(argv) != 4 and not batch:
        sys.stderr.write(USAGE + "\n")
        return 2
    if batch:
        worktree, plan_name = argv[0], argv[1]
        pairs = [tuple(a.split("=", 1)) for a in argv[2:]]
    else:
        worktree, slug, heading, plan_name = argv
        pairs = [(slug, heading)]
    if not _plain(plan_name) or not all(_plain(slug) for slug, _ in pairs) or (batch and not all(h for _, h in pairs)):
        sys.stderr.write("new_packet: SLUG and PLAN_FILE are plain names: no '/', no '.' or '..', no leading '-'\n%s\n"
                         % USAGE)
        return 2
    if len({slug for slug, _ in pairs}) != len(pairs):
        sys.stderr.write("new_packet: a slug is named twice: one record per slug\n%s\n" % USAGE)
        return 2
    session = os.environ.get("PI_SESSION_ID")
    if session is None or not SESSION.fullmatch(session):
        sys.stderr.write("new_packet: PI_SESSION_ID is unset or not a session id\n")
        return 1
    try:
        loaded = profile.load(worktree)
        for slug, heading in pairs:  # check every record before any is written
            make(loaded, worktree, slug, heading, plan_name, session, write=False)
        lines = [make(loaded, worktree, slug, heading, plan_name, session) for slug, heading in pairs]
    except profile.Refusal as error:
        sys.stderr.write("new_packet: " + " ".join(str(error).split()) + "\n")
        return 4
    except (Refused, OSError, ReconcileError) as error:
        sys.stderr.write("new_packet: " + " ".join(str(error).split()) + "\n")
        return 1
    print("\n".join(lines))
    if not batch:
        stage_note.note(loaded.values, "new-packet", start, 0, slug=slug)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
