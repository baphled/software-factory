"""Plan-approval and activation signing for FlowState work packets (D-SDLC-07).

`plan-approval` signs a `flowstate-plan-approval-v1` receipt and `activation` signs a
`flowstate-activation-v1` record. Both use one dedicated Ed25519 key,
`keys/plan-approval.pem`, which `keygen` creates and which is never the review
or execution key. A receipt is signed only after every input is corroborated;
every refusal names its reason and writes nothing:

  - plan bytes: read live from the file the packet's `plan_ref` names, run
    through the pinned `validate_plan.py` on a temp copy (exit 0 required), where
    the validator's own sha256 must equal the pin in `PLAN-INDEX.md`;
  - packet record: loaded through FlowState's `scripts/reconcile_records.py`,
    imported read-only from the home's `trusted-src`, which runner/common.py
    fetched to the project's latest origin/next before this module was imported
    (`common.SOURCE_COMMIT` names the commit); `--flowstate-src` or the
    `FLOWSTATE_SRC` variable names another worktree instead; bound to the
    validated plan bytes;
  - reviewer: a persisted Pi session whose store entry carries the agent name
    `plan-reviewer` or `QA-Engineer`, whose transcript contains the plan and
    packet digests as literal terms and which differs from the packet's author
    session, itself a persisted Pi session;
  - key: present, readable by its owner only, and distinct from the review and
    execution keys.

The valid packet ids are taken from the plan bytes with the pinned validator's own
grammar. The signed receipt is then loaded and verified through the same FlowState
module before it is written, so a receipt the gate would refuse is never emitted.
The `review` and `execution` subcommands are unchanged.

The plan-approval key is read from the project's home (`<home>/keys`), as the review
and execution keys are (runner/common.py finds the home, or stops naming it).
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

import session_observation

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the code folder: paths are shown relative to it
sys.path.insert(0, os.path.join(BASE, "runner"))
import common  # noqa: E402  (the home; attest.py has imported it already)

KEYS = common.KEYS_DIR
APPROVAL_KEY = os.path.join(KEYS, "plan-approval.pem")
PUBLIC_KEY_HEX = os.path.join(KEYS, "plan-approval.pub.hex")
PLANS_DIR = os.path.expanduser("~/Dropbox/FlowState/Knowledge/Plans")
VALIDATOR = os.path.join(PLANS_DIR, "validate_plan.py")
PLAN_INDEX = os.path.join(PLANS_DIR, "PLAN-INDEX.md")
# The trusted source: the home's trusted-src, which runner/common.py moved to the project's latest origin/next
# before this module was imported. It has held the RECORDS1 module since origin/next 70f84ef5; a worktree without
# it is refused, naming that remedy.
FLOWSTATE_SRC = common.PINNED_SRC
FLOWSTATE_MODULES = ("scripts/reconcile_records.py", "scripts/review_signature.py")
REVIEWER_AGENTS = frozenset(("plan-reviewer", "QA-Engineer"))
MAX_READ = 1024 * 1024
EVIDENCE_BOUND = 200
RECORD_TYPE, ACTIVATION_TYPE = "flowstate-plan-approval-v1", "flowstate-activation-v1"
RECEIPT_NAME = "plan-approval.json"
COMMIT = re.compile(r"[0-9a-f]{40}")

# Each program runs under the signer's interpreter in isolated mode (-I -B): one import
# root, no environment, and no bytecode written into Dropbox or into the worktree.
_PACKET_IDS_PROGRAM = r"""
import importlib.util, json, re, sys
spec = importlib.util.spec_from_file_location("pinned_validate_plan", sys.argv[1])
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)
text = open(sys.argv[2], "rb").read().decode("utf-8")

plan_id = re.search(r"^id: (" + validator.PLAN + r")$", text, re.M)[1]
ids, packets = {plan_id}, False
for line in validator.unfenced(text.splitlines()):
    if line.startswith("## "):
        packets = line.startswith("## 9. ")
    heading = re.fullmatch(r"### (" + validator.PACKET + r") — (\S.*)", line)
    if packets and heading:
        ids.add(plan_id + "/" + heading[1])
print(json.dumps(sorted(ids)))
"""

_FLOWSTATE_PROGRAM = r"""
import json, sys
root, verb = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
from scripts.admission_metadata import AdmissionError
from scripts.reconcile_config import ReconcileError
from scripts.reconcile_records import load_approval, load_packet
from scripts.review_signature import verify_signature
raw = sys.stdin.buffer.read()
try:
    if verb == "load-packet":
        result = {"packet": load_packet(raw, json.loads(sys.argv[3]))}
    elif verb == "check-approval":
        receipt = load_approval(raw, json.loads(sys.argv[3]))
        verify_signature(receipt, sys.argv[4])
        result = {"key_id": receipt["attestation"]["key_id"]}
    else:
        raise ReconcileError("unknown verb " + verb)
except (ReconcileError, AdmissionError) as error:
    sys.exit(str(error))
sys.stdout.write(json.dumps(result))
"""


def _last_line(raw):
    lines = [line for line in raw.decode("utf-8", "replace").splitlines() if line.strip()]
    return lines[-1] if lines else "no diagnostic"


def _read(path, label):
    """Read one bounded input file; a missing or oversized file refuses naming it."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_READ + 1)
    except OSError as error:
        raise SystemExit("{0} {1} is unreadable: {2}".format(label, path, error))
    if len(raw) > MAX_READ:
        raise SystemExit("{0} {1} exceeds the 1 MiB read bound of the gate".format(label, path))
    return raw


def _read_json(path, label):
    try:
        return json.loads(_read(path, label))
    except ValueError as error:
        raise SystemExit("{0} {1} is not JSON: {2}".format(label, path, error))


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _display(path):
    """A path as the signer names it: under the home, relative to the home (`keys/plan-approval.pem`), so no
    absolute key path reaches a transcript; under the code folder, relative to it; any other path as it is."""
    home = common.PROJECT_HOME
    if path.startswith(home + os.sep):
        return os.path.relpath(path, home)
    return os.path.relpath(path, BASE) if path.startswith(BASE + os.sep) else path


def refuse_existing(path):
    """Signed records are never rewritten; a re-approval is a new record in a new attempt directory."""
    if os.path.lexists(path):
        raise SystemExit("refusing to overwrite existing signed record {0}; "
                         "signed records are never rewritten".format(path))


def resolve_source_root(explicit):
    """The FlowState worktree whose modules the signer imports: a flag, the environment, or the home's trusted-src."""
    root = os.path.abspath(os.path.expanduser(explicit or os.environ.get("FLOWSTATE_SRC") or FLOWSTATE_SRC))
    for name in FLOWSTATE_MODULES:
        if not os.path.isfile(os.path.join(root, name)):
            raise SystemExit(
                "FlowState worktree {0} has no {1}; point --flowstate-src or FLOWSTATE_SRC at a "
                "worktree that contains the RECORDS1 module (on origin/next since 70f84ef5)".format(root, name))
    return root


def flowstate(root, verb, raw, *args):
    """Run one FlowState-module verb in an isolated interpreter inside the worktree; return its result.

    The worktree is the only import root, so the module and everything it imports come
    from one checkout and nothing is written into it.
    """
    run = subprocess.run(
        [sys.executable, "-I", "-B", "-c", _FLOWSTATE_PROGRAM, root, verb, *args],
        input=raw, capture_output=True, cwd=root, check=False)
    if run.returncode != 0:
        raise SystemExit("refused by FlowState {0}: {1}".format(
            FLOWSTATE_MODULES[0], _last_line(run.stderr)))
    return json.loads(run.stdout)


def _pinned_validator_sha256(index_raw):
    for line in index_raw.decode("utf-8").splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 2 and cells[1] == "`validate_plan.py`":
            if re.fullmatch(r"`[0-9a-f]{64}`", cells[2]):
                return cells[2].strip("`")
            raise SystemExit("PLAN-INDEX.md pins a malformed validate_plan.py digest")
    raise SystemExit("PLAN-INDEX.md pins no validate_plan.py digest")


def check_validator_pin(validator_path, index_path):
    """Refuse unless the validator's bytes hash to the digest pinned in the index; return its path."""
    actual = hashlib.sha256(_read(validator_path, "plan validator")).hexdigest()
    pinned = _pinned_validator_sha256(_read(index_path, "plan index"))
    if actual != pinned:
        raise SystemExit("validate_plan.py sha256 {0} differs from its PLAN-INDEX.md pin {1}".format(
            actual, pinned))
    return validator_path


def admit_plan(plan_raw, validator_path):
    """Run the pinned validator on a temp copy of the plan bytes; return (sha256, valid packet ids)."""
    digest = hashlib.sha256(plan_raw).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "plan.md")
        with open(copy, "wb") as handle:
            handle.write(plan_raw)
        run = subprocess.run([sys.executable, "-I", "-B", validator_path, copy],
                             capture_output=True, check=False)
        if run.returncode != 0:
            raise SystemExit("plan bytes fail the pinned validator: {0}".format(_last_line(run.stderr)))
        run = subprocess.run([sys.executable, "-I", "-B", "-c", _PACKET_IDS_PROGRAM, validator_path, copy],
                             capture_output=True, check=False)
        if run.returncode != 0:
            raise SystemExit("pinned validator yielded no packet ids: {0}".format(_last_line(run.stderr)))
        return digest, json.loads(run.stdout)


def _pi_session(role, session_id):
    try:
        store = session_observation._store_for(session_id)
    except ValueError:
        store = None
    if store != "pi":
        raise SystemExit("{0} session {1!r} is not a persisted Pi session".format(role, session_id))


def _reviewer_identity(observed, session_id, models):
    """The receipt's reviewer triple: the observed actor and session, plus the observation's evidence.

    RECORDS1 bounds `actor` to 64 and `evidence` to 200 printable characters and admits
    no colon, so the observed `user:<name>:<agent>` is written with dots and the
    observation's evidence line is condensed to what the receipt binds: the store, the
    session, the two digests and as many of the answering models as fit.
    """
    evidence = "local pi harness store: session {0} transcript references the plan and packet digests".format(
        session_id)
    while models:
        answered = "; answered by " + ", ".join(models)
        if len(evidence) + len(answered) <= EVIDENCE_BOUND:
            return {"actor": observed["actor_id"].replace(":", "."), "session": session_id,
                    "evidence": evidence + answered}
        models = models[:-1]
    return {"actor": observed["actor_id"].replace(":", "."), "session": session_id, "evidence": evidence}


def observe_reviewer(session_id, terms):
    """Corroborate the reviewer and return the receipt's reviewer triple, or refuse.

    The session must be a persisted Pi session whose transcript contains every term as a
    literal, that a model answered, and whose latest recorded session name is one of the
    review roles; a session whose agent name cannot be read is refused.
    """
    _pi_session("reviewer", session_id)
    try:
        observed = session_observation.observe("reviewer", session_id, terms)
        agent = session_observation._session_agent(session_id)
        models = session_observation._pi_models(session_observation._pi_entries(session_id))
    except ValueError as error:
        raise SystemExit("reviewer session {0} cannot be corroborated: {1}".format(session_id, error))
    if agent not in REVIEWER_AGENTS:
        raise SystemExit("reviewer session {0} was launched as {1!r}, not as {2}".format(
            session_id, agent, " or ".join(sorted(REVIEWER_AGENTS))))
    return _reviewer_identity(observed, session_id, models)


def observe_author(session_id):
    """Corroborate the packet's author: a persisted Pi session that a model ran."""
    _pi_session("author", session_id)
    try:
        session_observation.observe("author", session_id, [])
    except ValueError as error:
        raise SystemExit("author session {0} cannot be corroborated: {1}".format(session_id, error))


def packet_reference(packet_path):
    """The Dropbox reference of a packet record that sits directly in an attempt directory."""
    import attest
    path = os.path.abspath(packet_path)
    if not path.startswith(attest.META_ATTEMPTS + os.sep):
        raise SystemExit("work-packet record {0} must sit in the Metadata attempts tree".format(path))
    relative = os.path.relpath(path, attest.META_ATTEMPTS)
    if os.sep in os.path.dirname(relative):
        raise SystemExit("work-packet record {0} must sit directly in an attempt directory".format(path))
    return "dropbox:/FlowState/Metadata/attempts/" + relative


def _located_plan_ref(packet_raw):
    """The untrusted `plan_ref` of the packet bytes, used only to locate the plan file."""
    try:
        record = json.loads(packet_raw)
    except ValueError as error:
        raise SystemExit("work-packet record is not JSON: {0}".format(error))
    plan_ref = record.get("plan_ref") if isinstance(record, dict) else None
    if not isinstance(plan_ref, str) or not plan_ref:
        raise SystemExit("work-packet record names no plan_ref")
    return plan_ref


def _inputs(verdict, findings_path, delivered_commit):
    """The reviewer's verdict, findings and delivered commit; RECORDS1 re-checks their grammar."""
    if not isinstance(verdict, str) or not verdict.strip():
        raise SystemExit("verdict is required")
    findings = _read_json(findings_path, "findings file")
    if not isinstance(findings, list) or len(findings) > 64 or not all(
            isinstance(item, dict) and set(item) == {"id", "severity", "status"}
            and all(isinstance(value, str) and value for value in item.values()) for item in findings):
        raise SystemExit("findings must be a list of at most 64 objects with exactly id, severity and status")
    # Refuse to sign what the gate would refuse: a non-ACCEPT verdict or an unresolved P0 to P2 finding.
    if verdict.strip() != "ACCEPT":
        raise SystemExit("the signer signs accepted packets only: verdict must be ACCEPT")
    if any(str(item.get("severity", "")).upper() in ("P0", "P1", "P2")
           and str(item.get("status", "")).lower() not in ("resolved",) for item in findings):
        raise SystemExit("refusing to sign: an unresolved P0 to P2 finding is present")
    if delivered_commit and not COMMIT.fullmatch(delivered_commit):
        raise SystemExit("delivered commit must be a 40-character commit or empty")
    return verdict, findings, delivered_commit


def build_receipt(packet, packet_ref, packet_sha, reviewer, verdict, findings, delivered_commit):
    """The closed key set of plan section 6, every packet-bound field copied from the loaded record."""
    return {
        "record_type": RECORD_TYPE,
        "packet_id": packet["packet_id"],
        "packet_ref": packet_ref,
        "packet_sha256": packet_sha,
        "plan_ref": packet["plan_ref"],
        "plan_sha256": packet["plan_sha256"],
        "reviewer": reviewer,
        "author_session": packet["author_session"],
        "protected_paths_approved": sorted(set(packet["protected_paths"])),
        "verdict": verdict,
        "findings": findings,
        "approved_at": _now(),
        "delivered_commit": delivered_commit,
    }


def _public_key(key_path):
    from cryptography.hazmat.primitives import serialization
    try:
        key = serialization.load_pem_private_key(_read(key_path, "key file"), password=None)
    except (ValueError, TypeError) as error:
        raise SystemExit("key file {0} is not an Ed25519 private key: {1}".format(_display(key_path), error))
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def public_key_hex(key_path):
    return _public_key(key_path).hex()


def approval_key():
    """The dedicated plan-approval key: present, owner-only, and never the review or execution key."""
    import attest
    if not os.path.isfile(APPROVAL_KEY):
        raise SystemExit("plan-approval key {0} is missing; create it with `attest.py keygen`".format(
            _display(APPROVAL_KEY)))
    mode = stat.S_IMODE(os.stat(APPROVAL_KEY).st_mode)
    if mode & 0o077:
        raise SystemExit("plan-approval key must be readable by its owner only (mode 0600), "
                         "found {0:04o}".format(mode))
    public = _public_key(APPROVAL_KEY)
    for other in (attest.REVIEW_KEY, attest.EXECUTION_KEY):
        if os.path.isfile(other) and _public_key(other) == public:
            raise SystemExit("plan-approval key {0} is the review or execution key; a dedicated key "
                             "is required".format(_display(APPROVAL_KEY)))
    return APPROVAL_KEY


def keys_folder(folder):
    """The folder keygen writes into, as the loader demands of it: the home's direct child, made mode 0700 when
    absent (a missing parent is the home's absence and is left to the loader to refuse, never made here); one that
    exists with another mode is refused, never used (the loader would refuse the keys written into it)."""
    if not os.path.lexists(folder):
        os.mkdir(folder, 0o700)
        os.chmod(folder, 0o700)  # the umask may narrow what mkdir was given; the keys are for the owner alone
        return
    if not os.path.isdir(folder):
        raise SystemExit("keys folder {0} is not a folder".format(_display(folder)))
    mode = stat.S_IMODE(os.stat(folder).st_mode)
    if mode != 0o700:
        raise SystemExit("keys folder {0} has mode {1:04o}: chmod 700 it (the keys are for the owner alone)".format(
            _display(folder), mode))


def generate_key(key_path, public_path):
    """Create the dedicated key if absent, with the signer's existing tooling and file layout.

    Same shape as the review and execution keys: an Ed25519 PKCS#8 PEM readable by its
    owner only, plus the raw public key as 64 hex digits, in a keys folder of mode 0700.
    An existing key is never replaced.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    keys_folder(os.path.dirname(key_path))
    if os.path.lexists(key_path):
        print("plan-approval key already exists at {0}; unchanged".format(_display(key_path)))
        return 0
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(pem)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    with open(public_path, "wb") as handle:
        handle.write(public.hex().encode("ascii"))
    print("generated {0} (mode 0600) and {1}".format(_display(key_path), _display(public_path)))
    return 0


def cmd_plan_approval(args):
    """Sign a plan-approval receipt beside the packet record, or refuse and write nothing."""
    import attest
    root = resolve_source_root(args.flowstate_src)
    key = approval_key()
    validator_path = check_validator_pin(VALIDATOR, PLAN_INDEX)
    packet_path = os.path.abspath(args.packet)
    out = os.path.join(os.path.dirname(packet_path), RECEIPT_NAME)
    refuse_existing(out)
    packet_raw = _read(packet_path, "work-packet record")
    packet_ref = packet_reference(packet_path)
    plan_ref = _located_plan_ref(packet_raw)
    plan_path = os.path.join(PLANS_DIR, os.path.basename(plan_ref))
    plan_raw = _read(plan_path, "plan bytes of {0} at".format(plan_ref))
    plan_sha, packet_ids = admit_plan(plan_raw, validator_path)
    packet = flowstate(root, "load-packet", packet_raw, json.dumps(packet_ids))["packet"]
    if packet["plan_sha256"] != plan_sha:
        raise SystemExit("work-packet record binds plan sha256 {0} but the plan bytes at {1} hash to {2}".format(
            packet["plan_sha256"], plan_path, plan_sha))
    packet_sha = hashlib.sha256(packet_raw).hexdigest()
    if packet["author_session"] == args.reviewer_session:
        raise SystemExit("reviewer session {0} is also the packet's author session".format(args.reviewer_session))
    reviewer = observe_reviewer(args.reviewer_session, [plan_sha, packet_sha])
    observe_author(packet["author_session"])
    verdict, findings, delivered_commit = _inputs(args.verdict, args.findings, args.delivered_commit)
    receipt = build_receipt(packet, packet_ref, packet_sha, reviewer, verdict, findings, delivered_commit)
    signed = attest.ed25519_sign(receipt, key)
    # The exact bytes write_record emits: they must load and verify through the gate's own
    # module before anything is written.
    blob = json.dumps(signed, indent=2, sort_keys=True).encode("utf-8")
    flowstate(root, "check-approval", blob, json.dumps(packet_ids), public_key_hex(key))
    attest.write_record(signed, out)
    return 0


def _exempt(path):
    """The activation list: `{pr_number, head_sha}` pairs, ordered by pull request, without duplicates."""
    exempt = _read_json(path, "exempt file") if path else []
    if not isinstance(exempt, list) or not all(
            isinstance(item, dict) and set(item) == {"pr_number", "head_sha"}
            and type(item["pr_number"]) is int and item["pr_number"] > 0
            and isinstance(item["head_sha"], str) and COMMIT.fullmatch(item["head_sha"]) for item in exempt):
        raise SystemExit("exempt must be a list of pr_number and head_sha pairs "
                         "(positive integer, 40-character commit)")
    unique = sorted({(item["pr_number"], item["head_sha"]) for item in exempt})
    return [{"pr_number": number, "head_sha": sha} for number, sha in unique]


def cmd_activation(args):
    """Sign an activation record with the plan-approval key, or refuse and write nothing."""
    import attest
    refuse_existing(args.out)
    record = {"record_type": ACTIVATION_TYPE, "exempt": _exempt(args.exempt), "issued_at": _now()}
    key = approval_key()
    signed = attest.ed25519_sign(record, key)
    attest.verify_signature(signed, public_key_hex(key))
    attest.write_record(signed, args.out)
    return 0


def cmd_keygen(args):
    return generate_key(APPROVAL_KEY, PUBLIC_KEY_HEX)
