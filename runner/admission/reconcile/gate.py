"""Run the plan's decision order for one checkpoint: exit 0 allow, 1 block, 2 usage.

The gate only orchestrates: every check is a call into a `reconcile` or admission module, and nothing on its import
path reaches an advisor. `decide(world, context)` decides over injected inputs; `main` builds them from the
reconcile configuration and the private admission configuration in the service home, the checkout and a local
evidence cache. The project's facts reach it as `Rules`, built from the profile's values and the policy file.

Decision order, fixed: (1) identity; (2) the live target, resolved twice in the checkpoint's context, a failing try
repeated at most `retry` times; (3) evidence freshness; (4) binding and approval; (5) to (8) scope, dependencies,
duplicate work and release disposition through `scope.check_packet`; (9) upstream drift, classified against the
packet's watched patterns; (10) the decision. `current` and `non_material` allow; `material` and `indeterminate`
block; the record is emitted and cached either way.

A cached record is never authority: every check runs again on every call, and the gate keeps no state between calls
but the cache file it writes. A head exempt through a valid activation record has no packet record, so only identity
and the resolved target are checked. The `ci` context, the release checkpoints and `session` (no packet, so no
reader or record) likewise run no stored-record check. A refused check raises ReconcileError naming its reason; an
admission failure keeps its message, any other exception is named by its type only, and `main` exits 1 on any
of them and 2 on a usage error.
"""
import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import NamedTuple
from runner.admission.dropbox import LocalDropbox
from runner.admission.metadata import AdmissionError, Grammar, metadata_reference
from runner.admission.transport import strict_json
from runner.admission.review.signature import verify_signature
from runner.admission.reconcile.approval import verify_approval
from runner.admission.reconcile.changes import GitSource
from runner.admission.reconcile.classify import classify
from runner.admission.reconcile.config import ReconcileError, load_config
from runner.admission.reconcile.evidence import canonical_bytes, load, seal
from runner.admission.reconcile.records import RecordGrammar, load_packet
from runner.admission.reconcile.scope import Live, check_packet
from runner.admission.reconcile.target import SHA, resolve_twice

MAX_BYTES = 128 * 1024
# checkpoint: (resolution context, configured branch, stored-record checks run, duplicate work is checked)
TABLE = {
    "dispatch": ("hook", "integration_branch", True, False), "resume": ("hook", "integration_branch", True, False),
    "pre-push": ("hook", "integration_branch", True, False), "closeout": ("hook", "integration_branch", True, False),
    "preflight": ("merge_script", "integration_branch", True, True), "pre-merge": ("runner", "integration_branch", True, True),
    "release-prepare": ("merge_script", "release_branch", False, False), "release-publish": ("merge_script", "release_branch", False, False),
    "release-verify": ("merge_script", "release_branch", False, False), "session": ("hook", "integration_branch", False, False),
}
ALLOWED, VERDICT = ("current", "non_material"), ("blocked", "allowed")
ACTIVATION_KEYS = frozenset(("record_type", "exempt", "issued_at", "attestation"))
MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|\+00:00)")


def _pattern(policy, key, groups):
    """The policy's regex text for `key`, compiled; a missing or invalid one, or one with another number of groups, is refused."""
    try:
        found = re.compile(policy["plan"][key])
    except (KeyError, TypeError, re.error):
        raise ReconcileError("the policy file's plan.%s is missing or not a regular expression" % key) from None
    if found.groups != groups:
        raise ReconcileError("the policy file's plan.%s must hold exactly %d group(s)" % (key, groups))
    return found


class PlanLayout(NamedTuple):
    """The project's plan layout, from the policy file's `plan` table: the front-matter plan id, the section that lists
    the packets and the heading of one packet (each a regex with inline flags; the id and heading have one group, which yields the id)."""
    plan_id: re.Pattern
    section: re.Pattern
    heading: re.Pattern

    @classmethod
    def from_policy(cls, policy):
        """Build it from a decoded policy file; a table missing a key is refused."""
        return cls(_pattern(policy, "id", 1), _pattern(policy, "section", 0), _pattern(policy, "heading", 1))

    def ids(self, plan_raw):
        """The valid packet ids of plan bytes: the plan id, then `<plan id>/<heading id>` per heading of the section."""
        text = plan_raw.decode("utf-8")
        plan, section = self.plan_id.search(text), self.section.search(text)
        if not (plan and section):
            raise ReconcileError("plan bytes carry no front-matter id or no packet section")
        return (plan[1],) + tuple(plan[1] + "/" + name for name in self.heading.findall(section[0]))


@dataclass(frozen=True)
class Rules:
    """The project's facts: record and metadata grammars, signature domain, record types, read roots, the protected
    files (profile file, policy file or "") and the plan layout; none of them is named in code."""
    grammar: RecordGrammar
    metadata: Grammar
    domain: str
    delivery_type: str
    activation_type: str
    evidence_type: str
    read_roots: tuple
    protected_files: tuple
    plan: PlanLayout

    @classmethod
    def from_values(cls, values, policy, profile_file):
        """Build the rules from the profile's `values` and the decoded `policy` file (`evidence_type`, `plan`)."""
        records, kind = values["records"], policy.get("evidence_type") if isinstance(policy, dict) else None
        if not isinstance(kind, str) or not kind:
            raise ReconcileError("the policy file names no evidence_type")
        if not records["signature_domain"]:
            raise ReconcileError("the profile names no records.signature_domain")
        return cls(RecordGrammar.from_values(values), Grammar.from_values(values), records["signature_domain"],
                   records["delivery_type"], records["activation_type"], kind, tuple(values["evidence"]["read_roots"]),
                   (profile_file, values["admission"].get("policy", "")), PlanLayout.from_policy(policy))


@dataclass(frozen=True)
class World:
    """One evaluation's inputs: configuration, the project's rules, checkpoint, packet id, candidate head, a `changes`
    source, a reader of stored references, the evidence cache directory (None disables it), the clock and a
    transport (None is live)."""
    config: object
    rules: Rules
    checkpoint: str
    packet_id: str
    candidate: str
    source: object
    read: object
    cache: object
    now: object
    transport: object = None
    fallback: object = None  # a second cache folder, read and never written (the hooks' folder, for the publisher)


def cache_folder(values, home, environ):
    """The gate's cache folder: `admission.gate_cache`, else a per-project folder under the user's XDG cache. A folder
    inside the service `home` is refused: hooks run the gate, and agents are denied that home."""
    configured = values.get("admission", {}).get("gate_cache", "")
    base = environ.get("XDG_CACHE_HOME", "")
    base = base if os.path.isabs(base) else os.path.expanduser("~/.cache")
    slug = values["repository"]["slug"].replace("/", "-")
    path = os.path.realpath(os.path.expanduser(configured) if configured else os.path.join(base, "software-factory", slug, "reconcile"))
    inside = os.path.realpath(home)
    if path == inside or path.startswith(inside + os.sep):
        raise ReconcileError("the gate cache must not be under the service home: " + path)
    return path


def _cached(world):
    """The bytes cached for this checkpoint and candidate in the own cache, else in the read-only fallback, or None; an
    unreadable file is as good as absent."""
    for folder in (world.cache, world.fallback):
        if not folder:
            continue
        try:
            with open(os.path.join(folder, world.checkpoint + "-" + world.candidate + ".json"), "rb") as handle:
                return handle.read(MAX_BYTES + 1)
        except OSError:
            continue
    return None


def _remember(world, record):
    """Cache the record under its checkpoint and candidate: in an owner-only directory, replaced atomically; a failure
    blocks and leaves no half-written file behind."""
    if not world.cache:
        return
    os.makedirs(world.cache, 0o700, exist_ok=True)
    path = os.path.join(world.cache, record["checkpoint"] + "-" + record["candidate_sha"] + ".json")
    try:
        with open(path + ".tmp", "wb") as handle:
            handle.write(canonical_bytes(record))
        os.replace(path + ".tmp", path)
    except OSError:
        if os.path.lexists(path + ".tmp"):
            os.remove(path + ".tmp")
        raise


def _target(world, context, branch):
    """Steps 1 and 2: a full-SHA candidate, then the configured branch resolved twice with `retry` more tries."""
    if not SHA.fullmatch(world.candidate):
        raise ReconcileError("candidate must be a full 40-character lowercase SHA")
    for _ in range(world.config.retry):
        try:
            return resolve_twice(world.config, context, world.transport, getattr(world.config, branch))
        except ReconcileError:
            pass
    return resolve_twice(world.config, context, world.transport, getattr(world.config, branch))


def _baseline(world, raw, target, digests):
    """Step 3: the SHA both the candidate diff and the drift are measured from: the cached record's `previous_sha` when
    `evidence.load` accepts it and it is bound to this repository, ref, checkpoint, candidate, packet and plan digests,
    and otherwise the live target. It never advances for one head, so re-measuring is cumulative and no refusal can be
    walked past; an older baseline can only widen the measured drift."""
    try:
        record = load(raw, world.rules.evidence_type)
        wanted = dict(digests, checkpoint=world.checkpoint, candidate_sha=world.candidate, packet_id=world.packet_id,
                      repository=target.repo, ref=target.ref)
        if any(record[key] != wanted[key] for key in wanted):
            return target.sha
    except ReconcileError:
        return target.sha
    return record["previous_sha"]


def _bound(world, read, key):
    """Step 4: the binding rule for the candidate commit, then its signed approval; returns the packet, receipt, plan, ids, digests."""
    rules = world.rules
    trailer = metadata_reference(world.source.commit_message(world.candidate), rules.metadata)
    admission, directory = strict_json(read(trailer)), trailer.rpartition("/")[0]
    packet_raw = read(directory + "/packet.json")
    wanted = {"packet_id": world.packet_id, "packet_ref": directory + "/packet.json",
              "approval_ref": directory + "/plan-approval.json", "packet_sha256": hashlib.sha256(packet_raw).hexdigest()}
    stored = admission if isinstance(admission, dict) else {}
    unbound = next((name for name, value in wanted.items() if stored.get(name) != value), None)
    if unbound:
        raise ReconcileError("the admission record's %s does not bind this packet to the candidate commit: %s" % (unbound, trailer))
    plan_raw = read(strict_json(packet_raw).get("plan_ref"))
    ids = rules.plan.ids(plan_raw)
    receipt = verify_approval(read(wanted["approval_ref"]), packet_raw, plan_raw, key, ids, rules.grammar, rules.domain)
    digests = {"packet_sha256": wanted["packet_sha256"], "plan_sha256": hashlib.sha256(plan_raw).hexdigest()}
    packet = load_packet(packet_raw, ids, rules.grammar)
    if packet["packet_id"] != world.packet_id:
        raise ReconcileError("the stored packet is %s, not the requested one" % packet["packet_id"])
    return packet, receipt, plan_raw, ids, digests


def _pair(entry):
    """True for one well-formed `exempt` entry; anything else raises, which makes the record invalid."""
    return all((set(entry) == {"pr_number", "head_sha"}, type(entry["pr_number"]) is int, entry["pr_number"] > 0, bool(SHA.fullmatch(entry["head_sha"]))))


def _exempt(world):
    """The activation-record rule: exempt only when the record at `activation_ref` holds exactly its four keys, is signed
    with the plan-approval key, lists a well-formed entry for the candidate and is dated in UTC, not in the future."""
    if not world.config.activation_ref:
        return False
    try:
        record = strict_json(world.read(world.config.activation_ref))
        verify_signature(record, world.config.plan_approval_public_key, world.rules.domain)
        heads = [entry["head_sha"] for entry in record["exempt"]]
        issued = datetime.fromisoformat(MOMENT.fullmatch(record["issued_at"])[0].replace("Z", "+00:00"))
        return all((set(record) == ACTIVATION_KEYS, record["record_type"] == world.rules.activation_type,
                    all(map(_pair, record["exempt"])), issued <= world.now(), world.candidate in heads))
    except Exception:
        return False


def _decide(world, context):
    table = TABLE[world.checkpoint]
    target = _target(world, context, table[1])
    raw = _cached(world)
    if not (table[2] and context != "ci"):
        return None, "no stored-record check applies at this checkpoint"
    if _exempt(world):
        return None, "the candidate head is exempt from binding and approval through the activation record"
    key = bytes.fromhex(world.config.plan_approval_public_key)
    packet, receipt, plan_raw, ids, digests = _bound(world, world.read, key)
    baseline = _baseline(world, raw, target, digests)
    rules = world.rules
    live = Live(target.sha, world.source, world.read, plan_raw, key, ids, rules.grammar, rules.domain,
                rules.delivery_type, rules.plan.ids, rules.metadata)
    check_packet(packet, receipt, world.source.changed_paths(baseline, world.candidate), world.config.protected_globs,
                 rules.protected_files, live, world.config.release_sensitive_paths, table[3])
    upstream = [] if baseline == target.sha else [c.path for c in world.source.changed_paths(baseline, target.sha)]
    outcome, reasons = classify(baseline, target.sha, upstream, packet["watched"])
    record = seal(dict(digests, checkpoint=world.checkpoint, repository=target.repo, ref=target.ref, previous_sha=baseline,
                       resolved_sha=target.sha, candidate_sha=world.candidate, packet_id=packet["packet_id"],
                       upstream_paths=upstream, outcome=outcome, reasons=reasons,
                       observed_at=world.now().isoformat(timespec="seconds")), rules.evidence_type)
    _remember(world, record)
    return record, ""


def decide(world, context=None):
    """Run the decision order and return `(record, "")`, or `(None, note)` when no record is written. A refused check
    raises ReconcileError; `context` defaults to the checkpoint's own."""
    try:
        return _decide(world, context or TABLE[world.checkpoint][0])
    except ReconcileError:
        raise
    except AdmissionError as error:
        raise ReconcileError("evidence refused: " + str(error)) from None
    except Exception as error:
        raise ReconcileError("decide failed: " + type(error).__name__) from None


def dropbox_reader(path, rules):
    """The reader of the command line: `LocalDropbox.read_bytes` over the root the private configuration at `path`
    names, keyed by stored references (the text after the first colon). With no root the gate fails closed naming it."""
    try:
        with open(path, "rb") as handle:
            local = LocalDropbox(strict_json(handle.read(MAX_BYTES))["dropbox_local_path"], rules.read_roots, rules.metadata.reference)
    except (OSError, KeyError, AdmissionError) as error:
        raise ReconcileError("evidence reads need the dropbox_local_path setting in " + path + ": " + str(error)) from None
    return lambda reference: local.read_bytes(reference.partition(":")[2])


def main(argv, rules, values, home, cwd=None):
    """The command line: `--checkpoint`, `--packet` and `--candidate` are required and `--config` defaults to
    `reconcile.json` in the service `home`; the private configuration is `admission.json` there. `rules` is the
    project's `Rules` and `values` the profile's values (for the cache folder). Returns 0 allow, 1 block or 2 usage; diagnostics go to stderr."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkpoint", required=True, help="one of " + ", ".join(TABLE))
    for name in ("packet", "candidate"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--config", default=os.path.join(home, "reconcile.json"), help="the reconcile configuration")
    args = parser.parse_args(argv)
    if args.checkpoint not in TABLE or bool(args.packet) == (args.checkpoint == "session"):
        parser.error("--checkpoint must be one of %s, with a --packet unless it is session, which takes none" % ", ".join(TABLE))
    try:
        private = os.path.join(home, "admission.json")
        world = World(load_config(args.config, rules.metadata.reference.pattern), rules, args.checkpoint, args.packet,
                      args.candidate, GitSource(cwd or os.getcwd()), lambda reference: dropbox_reader(private, rules)(reference),
                      cache_folder(values, home, os.environ), lambda: datetime.now(timezone.utc))
        record, note = decide(world)
    except Exception as error:  # the gate exits non-zero on any exception
        print("reconcile %s blocked: %s" % (args.checkpoint, error), file=sys.stderr)
        return 1
    if record is None:
        print("reconcile %s allowed: %s" % (args.checkpoint, note), file=sys.stderr)
        return 0
    sys.stdout.buffer.write(canonical_bytes(record))  # exactly the record's bytes, so a redirect stays loadable
    allowed = record["outcome"] in ALLOWED
    print("reconcile %s %s: %s %s" % (args.checkpoint, VERDICT[allowed], record["outcome"], ",".join(record["reasons"])), file=sys.stderr)
    return int(not allowed)
