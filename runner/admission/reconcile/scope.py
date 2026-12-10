"""Scope, dependency, duplicate-work and disposition checks for one admitted packet; pure and fail closed.

Each check returns None when the candidate is inside the approved packet and otherwise raises `ReconcileError`
naming the first defect. The caller supplies every input: `packet` and `receipt` are the decoded work-packet record
and the receipt `approval.verify_approval` returned, and `Live` holds the live facts. The module opens no
connection, reads no stored path and runs no git command of its own: repository facts come through the injected
`changes` source and stored bytes through the injected reader. Any exception but `ReconcileError`, an
exhausted matcher budget included, is re-raised as `ReconcileError` naming only its type. Each function states its
rule; `check_packet` runs them in the plan's fixed order.
"""
import hashlib
from dataclasses import dataclass
from runner.admission.metadata import DIGEST, AdmissionError, metadata_reference
from runner.admission.transport import strict_json
from runner.admission.reconcile.approval import verify_approval
from runner.admission.reconcile.changes import fail_closed
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.disposition import validate_disposition
from runner.admission.reconcile.glob import match
from runner.admission.reconcile.paths import Work
from runner.admission.reconcile.protect import effective_globs, protects
from runner.admission.reconcile.records import COMMIT, DEPENDENCY_ID, load_packet

MAX_BYTES = 128 * 1024
APPROVAL = "plan-approval.json"
LISTED = ("the packet's protected_paths", "the approval receipt")


@dataclass(frozen=True)
class Live:
    """The caller's live facts: the tip SHA, a `changes` source, a stored-byte reader and the pinned plan-approval
    public key. `plan_raw` and `packet_ids` are the candidate's plan bytes and ids, which the gate passes
    positionally; no dependency is ever verified against them. The profile supplies the rest: `grammar` (record
    types and reference patterns), `domain` (`records.signature_domain`), `delivery_type` (the delivery note's
    record type), `metadata` (the `admission.metadata.Grammar` of the commit trailer) and `ids_of`, which maps plan
    bytes to an iterable of packet ids, never a bare str (a plan layout is the project's)."""
    tip: str
    source: object
    read: object
    plan_raw: bytes
    public_key: bytes
    packet_ids: tuple
    grammar: object
    domain: str
    delivery_type: str
    ids_of: object
    metadata: object


def _text(pattern):
    """A predicate for one exact-format string field of a stored record."""
    return lambda value: isinstance(value, str) and pattern.fullmatch(value) is not None


def _delivery_spec(delivery_type):
    """The closed key set of a delivery note; its record type is the profile's, and an empty one matches nothing."""
    return {"record_type": lambda value: bool(delivery_type) and value == delivery_type,
            "packet_id": _text(DEPENDENCY_ID), "packet_sha256": _text(DIGEST), "commit": _text(COMMIT)}


def _decode(raw, label):
    """Decode at most 128 KiB of stored bytes as a strict JSON object, or refuse naming `label`."""
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ReconcileError("%s must be at most 128 KiB of bytes" % label)
    try:
        record = strict_json(raw)
    except AdmissionError as error:
        raise ReconcileError("%s is not strict JSON: %s" % (label, error)) from None
    if not isinstance(record, dict):
        raise ReconcileError("%s root must be a JSON object" % label)
    return record


def _load(raw, label, spec):
    """Decode a closed-key record: exactly the keys of `spec`, each value passing its predicate."""
    record = _decode(raw, label)
    if set(record) != set(spec):
        raise ReconcileError("%s keys must be exactly %s" % (label, ", ".join(spec)))
    for key, valid in spec.items():
        if not valid(record[key]):
            raise ReconcileError("%s %s is invalid" % (label, key))
    return record


def _change_defect(change, packet, receipt, globs, work):
    """Why one changed path is outside the approved packet, or None."""
    path = change.path
    if change.special:
        return "a symlink or gitlink change is not allowed: " + path
    if not any(match(pattern, path, work) for pattern in packet["allowed_paths"]):
        return "changed path outside allowed_paths: " + path
    if not protects(globs, path, work):
        return None
    listed = (path in packet["protected_paths"], path in receipt["protected_paths_approved"])
    if all(listed):
        return None
    missing = " and ".join(where for ok, where in zip(listed, LISTED) if not ok)
    return "changed protected path absent from " + missing + ": " + path


@fail_closed
def check_changes(packet, receipt, changes, protected_globs, protected_files):
    """Refuse the first changed path outside the approved packet; return None when every one is inside.

    Every path must match an `allowed_paths` pattern and a symlink or gitlink change is never allowed. The protected
    set is built from the configured `protected_globs` through `protect` with the project's `protected_files` (the
    profile file, then the policy file or ""), so a deficient configuration refuses the check; a path under it must
    be listed in the packet's and in the receipt's protected paths.
    """
    globs, work = effective_globs(protected_globs, *protected_files), Work()
    for change in changes:
        defect = _change_defect(change, packet, receipt, globs, work)
        if defect:
            raise ReconcileError("scope refused: " + defect)


def _refuse(failed, reason):
    """Raise when `failed`; one call per rule keeps each dependency check a readable line."""
    if failed:
        raise ReconcileError("dependency refused: " + reason)


def _approval_of(entry, live):
    """The dependency's packet bytes, the packet ids of its plan and its verified approval. The plan and the ids come
    from the dependency itself: the plan bytes are read at the `plan_ref` its own packet names, never the candidate's."""
    packet_raw = live.read(entry["packet_ref"])
    plan_ref = _decode(packet_raw, "work-packet record").get("plan_ref")
    _refuse(not _text(live.grammar.plan)(plan_ref), "the packet record names no grammatical plan_ref")
    plan_raw = live.read(plan_ref)
    ids = tuple(live.ids_of(plan_raw))
    approval = verify_approval(live.read(entry["packet_ref"].rpartition("/")[0] + "/" + APPROVAL), packet_raw,
                               plan_raw, live.public_key, ids, live.grammar, live.domain)
    return packet_raw, ids, approval


def _delivered(entry, packet_raw, receipt, live):
    """The commit of the dependency's delivery note, once it names the dependency's packet id and the approved digest."""
    delivery = _load(live.read(entry["delivery_ref"]), "delivery note", _delivery_spec(live.delivery_type))
    identified = (receipt["packet_id"], delivery["packet_id"], delivery["packet_sha256"])
    _refuse(identified != (entry["packet_id"], entry["packet_id"], hashlib.sha256(packet_raw).hexdigest()),
             "the approval or the delivery note does not name the dependency's packet and packet digest")
    return delivery["commit"]


def _check_commit(commit, directory, digest, receipt, live):
    """The rule for a delivery note naming a commit: it is reachable from the tip; its single `Project-Metadata` trailer
    resolves into the dependency's directory; and the admission record the trailer names binds the same packet digest or
    the signed approval names the commit as `delivered_commit`."""
    _refuse(not live.source.is_ancestor(commit, live.tip), "the delivery commit is not reachable from the live tip")
    try:
        trailer = metadata_reference(live.source.commit_message(commit), live.metadata)
    except AdmissionError as error:
        raise ReconcileError("dependency refused: the delivery commit has no single valid Project-Metadata trailer: %s"
                             % error) from None
    _refuse(trailer.rpartition("/")[0] != directory, "the delivery commit's Project-Metadata trailer resolves elsewhere")
    named = receipt["delivered_commit"] == commit  # signed evidence on its own: then no admission record is read
    _refuse(not named and _decode(live.read(trailer), "admission record").get("packet_sha256") != digest,
            "neither the admission record binds the packet digest nor the approval names the commit")


def _declares_nothing(packet, entries):
    """True when the dependency's packet declares nothing in the tree of the live tip: no allowed or new path has a
    first segment that is a top-level entry of `entries`, and no `allowed_paths` pattern matches a path of it."""
    top = {path for path in entries if "/" not in path}
    paths = packet["allowed_paths"] + packet["deliverables_new"]
    outside = top.isdisjoint(path.partition("/")[0] for path in paths)
    return outside and not any(match(pattern, path) for pattern in packet["allowed_paths"] for path in entries)


def _check_commitless(packet, receipt, live):
    """The rule for a delivery note whose commit is empty: the approval alone satisfies the dependency only when it names
    no `delivered_commit` and the packet declares nothing in this repository, so it proves what its reviewer saw at
    approval time and no later work. Any tree lookup error blocks."""
    _refuse(receipt["delivered_commit"] != "", "the delivery note carries no commit but the approval names one")
    _refuse(not _declares_nothing(packet, live.source.tree_entries(live.tip)),
            "the delivery note carries no commit but the dependency declares paths in this repository")


def _check_dependency(entry, live):
    """Apply the section 6 dependency rules to one dependency. Its signed approval, stored as `plan-approval.json` beside
    its `packet_ref`, verifies against the plan its own packet names; `delivery_ref` names a delivery note in that
    directory with the dependency's packet id and the approved packet digest. A note naming a commit must then satisfy
    `_check_commit`; a note with an empty commit must satisfy `_check_commitless`."""
    directory = entry["packet_ref"].rpartition("/")[0]
    _refuse(entry["delivery_ref"].rpartition("/")[0] != directory, "delivery_ref is outside the directory of packet_ref")
    packet_raw, ids, receipt = _approval_of(entry, live)
    commit = _delivered(entry, packet_raw, receipt, live)
    if commit == "":
        _check_commitless(load_packet(packet_raw, ids, live.grammar), receipt, live)
    else:
        _check_commit(commit, directory, hashlib.sha256(packet_raw).hexdigest(), receipt, live)


@fail_closed
def check_dependencies(packet, live):
    """Refuse the first dependency that does not satisfy the section 6 dependency rule; None when all are delivered."""
    for entry in packet["dependencies"]:
        _check_dependency(entry, live)


@fail_closed
def check_duplicates(deliverables_new, live):
    """Refuse the first new deliverable already in the tree of the live tip; a lookup error raises. Before merge only."""
    entries = live.source.tree_entries(live.tip)
    present = [path for path in deliverables_new if path in entries]
    if present:
        raise ReconcileError("duplicate work refused: deliverable already on the live target: " + ", ".join(present))


@fail_closed
def check_packet(packet, receipt, changes, protected_globs, protected_files, live, release_sensitive_paths=(), before_merge=False):
    """Run every packet check in the fixed order; `before_merge` says whether duplicate work is checked."""
    check_changes(packet, receipt, changes, protected_globs, protected_files)
    check_dependencies(packet, live)
    if before_merge:
        check_duplicates(packet["deliverables_new"], live)
    validate_disposition(packet["release_disposition"], packet["allowed_paths"], release_sensitive_paths)
