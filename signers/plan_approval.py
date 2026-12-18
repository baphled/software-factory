"""Plan-approval and activation signing for a project's work packets.

`plan-approval` signs a plan-approval receipt (the profile's records.plan_approval_type) and `activation` signs an
activation record (records.activation_type). Both use one dedicated Ed25519 key, `keys/plan-approval.pem`, which
`keygen` creates and which is never the review or execution key. A receipt is signed only after every input is
corroborated; every refusal names its reason and writes nothing:

  - plan bytes: read live from the file the packet's `plan_ref` names under the profile's plans folder, run
    through the profile's plan validator on a temp copy (exit 0 required), where the validator's own sha256 must
    equal the pin in the profile's plan index;
  - packet record: loaded through the project's own code, read-only from the home's `trusted-src`, which
    runner/common.py fetched to the project's latest integration-branch tip before this module was imported
    (`common.SOURCE_COMMIT` names the commit); `--source-worktree` or the `FACTORY_SOURCE_WORKTREE` variable names
    another checkout instead (whatever is named is what runs); bound to the validated plan bytes. The project's
    code is the three commands of the profile's `source.packet_ids`, `source.load_packet` and
    `source.check_approval` (run by `run_command`, stages/00-plan-approval.md), or, while a profile names none and
    sets `source.modules`, the embedded programs below; a profile that names neither is off and refuses;
  - reviewer: a persisted Pi session whose store entry carries one of the profile's plan reviewers as its agent
    name, whose transcript contains the plan and packet digests as literal terms and which differs from the
    packet's author session, itself a persisted Pi session;
  - key: present, readable by its owner only, and distinct from the review and execution keys.

The valid packet ids come from the plan bytes: from the project's packet-ids command, or on the fallback with the
pinned validator's own grammar under the profile's packets heading. The signed receipt is then loaded and verified through the same records module before it is
written, so a receipt the gate would refuse is never emitted. The `review` and `execution` subcommands are
unchanged.

Every path, name, type and role is the project's profile (pipeline/profile.py), read by runner/common.py from the
reviewed commit of the repository the signer runs in: the plans folder, validator and index, the attempts tree and
reference prefix, the record types and file names, the reviewer roles and the source modules. The keys are read from
the folder the profile's paths.keys names (the loader resolved and checked it: mode 0700, outside every worktree),
else from `<home>/keys`, as the review and execution keys are (runner/common.py finds the home, or stops naming it).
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
import common  # noqa: E402  (the home and the profile; attest.py has imported it already)

PROFILE = common.PROFILE
common.require_records("signature_domain", "packet_type")  # plan approval loads a packet and signs: refuse at load
EVIDENCE, RECORDS = PROFILE["evidence"], PROFILE["records"]
KEYS = common.KEYS_DIR
APPROVAL_KEY = os.path.join(KEYS, "plan-approval.pem")
PUBLIC_KEY_HEX = os.path.join(KEYS, "plan-approval.pub.hex")
PLANS_DIR = os.path.join(EVIDENCE["root"], EVIDENCE["tree"], EVIDENCE["plans"])
VALIDATOR = os.path.join(PLANS_DIR, EVIDENCE["plan_validator"])
PLAN_INDEX = os.path.join(PLANS_DIR, EVIDENCE["plan_index"])
PACKETS_HEADING = EVIDENCE["packets_heading"]
REF_PREFIX = EVIDENCE["ref_prefix"]  # a reference is REF_PREFIX + "/" + a path under the tree
ATTEMPTS_NAME = EVIDENCE["attempts"]
# The source checkout must hold each of the profile's source modules; a checkout that lacks one is refused and
# named, with the remedy.
SOURCE_MODULES = tuple(PROFILE["source.modules"])
# The project's three work-model commands (argv lists; the first item is a .py file of the source checkout). All
# three set = the command path; all empty = the embedded programs below when SOURCE_MODULES is set, else plan
# approval is off. COMMAND_TIMEOUT bounds each run.
PACKET_IDS_COMMAND = tuple(PROFILE["source.packet_ids"])
LOAD_PACKET_COMMAND = tuple(PROFILE["source.load_packet"])
CHECK_APPROVAL_COMMAND = tuple(PROFILE["source.check_approval"])
COMMAND_TIMEOUT = 60
# The default source: the home's trusted-src, which runner/common.py moved to the project's latest
# integration-branch tip before this module was imported (common.SOURCE_COMMIT names the commit).
DEFAULT_SOURCE_WORKTREE = common.PINNED_SRC
SOURCE_VARIABLE = "FACTORY_SOURCE_WORKTREE"
REVIEWER_AGENTS = frozenset(PROFILE["review"]["plan_reviewers"])
SIGNER_AGENTS = frozenset(PROFILE["review"]["signers"])
MAX_READ = 1024 * 1024
EVIDENCE_BOUND = 200
RECORD_TYPE, ACTIVATION_TYPE = RECORDS["plan_approval_type"], RECORDS["activation_type"]
RECEIPT_NAME = RECORDS["plan_approval_file"]
COMMIT = re.compile(r"[0-9a-f]{40}")

# Each program runs under the signer's interpreter in isolated mode (-I -B): one import
# root, no environment, and no bytecode written into the evidence tree or into the checkout.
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
        packets = line.startswith(sys.argv[3])
    heading = re.fullmatch(r"### (" + validator.PACKET + r") — (\S.*)", line)
    if packets and heading:
        ids.add(plan_id + "/" + heading[1])
print(json.dumps(sorted(ids)))
"""

_RECORDS_PROGRAM = r"""
import json, sys
root, verb = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
from runner.admission.metadata import AdmissionError
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.records import RecordGrammar, load_approval, load_packet
from runner.admission.review.signature import verify_signature
grammar, domain = RecordGrammar.from_values(json.loads(sys.argv[-2])), sys.argv[-1]
raw = sys.stdin.buffer.read()
try:
    if verb == "load-packet":
        result = {"packet": load_packet(raw, json.loads(sys.argv[3]), grammar)}
    elif verb == "check-approval":
        receipt = load_approval(raw, json.loads(sys.argv[3]), grammar)
        verify_signature(receipt, sys.argv[4], domain)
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
    """A path as the signer names it: under the home, relative to the home (`keys/plan-approval.pem`), or under the
    profile's keys folder when that is elsewhere, relative to it with the same `keys/` in front, so no absolute key
    path reaches a transcript; under the code folder, relative to it; any other path as it is."""
    home = common.PROJECT_HOME
    if path.startswith(home + os.sep):
        return os.path.relpath(path, home)
    if path.startswith(KEYS + os.sep):
        return os.path.join("keys", os.path.relpath(path, KEYS))
    return os.path.relpath(path, BASE) if path.startswith(BASE + os.sep) else path


def refuse_existing(path):
    """Signed records are never rewritten; a re-approval is a new record in a new attempt directory."""
    if os.path.lexists(path):
        raise SystemExit("refusing to overwrite existing signed record {0}; "
                         "signed records are never rewritten".format(path))


def command_path():
    """Whether the profile names all three work-model commands (the command path)."""
    return all((PACKET_IDS_COMMAND, LOAD_PACKET_COMMAND, CHECK_APPROVAL_COMMAND))


def work_model():
    """"command" when the profile names all three work-model commands, "embedded" when it names none and sets
    source.modules; otherwise refuse: off (nothing named) or half set. Writes nothing and reads nothing else."""
    if command_path():
        return "command"
    if any((PACKET_IDS_COMMAND, LOAD_PACKET_COMMAND, CHECK_APPROVAL_COMMAND)):
        raise SystemExit("this project's profile sets some of source.packet_ids, source.load_packet and "
                         "source.check_approval and not all; set all three or none")
    if not SOURCE_MODULES:
        raise SystemExit("this project's profile names no work-model commands (source.packet_ids, "
                         "source.load_packet, source.check_approval): plan approval is off")
    return "embedded"


def resolve_source_root(explicit, check_modules=True):
    """The checkout the signer runs the project's code from: a flag, the environment, or the home's trusted-src.
    On the embedded path each of the profile's source modules must be in it; the first one missing is named with
    the remedy."""
    root = os.path.abspath(os.path.expanduser(explicit or os.environ.get(SOURCE_VARIABLE)
                                              or DEFAULT_SOURCE_WORKTREE))
    for name in SOURCE_MODULES if check_modules else ():
        if not os.path.isfile(os.path.join(root, name)):
            raise SystemExit(
                "source checkout {0} has no {1}; point --source-worktree or {2} at a checkout that holds the "
                "profile's source modules ([source].modules)".format(root, name, SOURCE_VARIABLE))
    return root


def confined_file(root, item):
    """The realpath of a command's first argv item: a regular file under the checkout's realpath, else refuse
    naming it (a missing file, or a symlink or path that leaves the checkout)."""
    real_root = os.path.realpath(root)
    path = os.path.realpath(os.path.join(real_root, item))
    if not path.startswith(real_root + os.sep):
        raise SystemExit("source command file {0} resolves outside the checkout {1}".format(item, root))
    if not os.path.isfile(path):
        raise SystemExit("source checkout {0} has no {1}; point --source-worktree or {2} at a checkout that holds "
                         "the profile's work-model commands ([source])".format(root, item, SOURCE_VARIABLE))
    return path


def _bad(item, reason):
    return SystemExit("refused by {0}: {1}".format(item, reason))


def run_command(root, argv, raw, *added):
    """Run one work-model command, return its decoded stdout object; refuse as `refused by <file>: <reason>`.

    `<this interpreter> -I -B <checkout>/<argv...> <added>` with the checkout as working directory, an environment
    of PATH and LC_ALL alone, RAW on stdin and COMMAND_TIMEOUT seconds. The checkout is the only code the
    command can import from (the script puts its own root on sys.path). Exit 0 with a JSON object is a pass; the
    caller checks the object's shape."""
    item = argv[0]
    path = confined_file(root, item)
    env = {"PATH": os.environ.get("PATH", ""), "LC_ALL": "C.UTF-8"}
    try:
        run = subprocess.run([sys.executable, "-I", "-B", path, *argv[1:], *added], input=raw, capture_output=True,
                             cwd=root, env=env, timeout=COMMAND_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise _bad(item, "timed out after {0} s".format(COMMAND_TIMEOUT))
    if run.returncode != 0:
        raise _bad(item, _last_line(run.stderr))
    try:
        result = json.loads(run.stdout)
    except (ValueError, RecursionError) as error:  # RecursionError: a deeply nested document
        raise _bad(item, "bad stdout: not JSON: {0}".format(error))
    if not isinstance(result, dict):
        raise _bad(item, "bad stdout: not a JSON object")
    return result


def _only_key(item, result, key):
    if set(result) != {key}:
        raise _bad(item, "bad stdout: keys are {0}, want exactly {1}".format(sorted(result), [key]))
    return result[key]


def _strings(value):
    return isinstance(value, list) and all(isinstance(entry, str) and entry for entry in value)


def _checked_ids(item, result):
    ids = _only_key(item, result, "packet_ids")
    if not _strings(ids) or not ids:
        raise _bad(item, "bad stdout: packet_ids must be a non-empty list of non-empty strings")
    if ids != sorted(set(ids)):
        raise _bad(item, "bad stdout: packet_ids must be sorted without duplicates")
    plans = [entry for entry in ids if "/" not in entry]
    if len(plans) != 1 or any(entry != plans[0] and not entry.startswith(plans[0] + "/") for entry in ids):
        raise _bad(item, "bad stdout: packet_ids must hold the plan id and only its items (PLAN-ID/ITEM)")
    return ids


def _checked_packet(item, result):
    packet = _only_key(item, result, "packet")
    if not isinstance(packet, dict):
        raise _bad(item, "bad stdout: packet must be an object")
    for key in ("packet_id", "plan_ref", "plan_sha256", "author_session"):
        if not isinstance(packet.get(key), str) or not packet[key]:
            raise _bad(item, "bad stdout: packet.{0} must be a non-empty string".format(key))
    paths = packet.get("protected_paths")
    if not isinstance(paths, list) or not all(isinstance(entry, str) for entry in paths):
        raise _bad(item, "bad stdout: packet.protected_paths must be a list of strings")
    return packet


def _checked_key_id(item, result):
    if not isinstance(_only_key(item, result, "key_id"), str):
        raise _bad(item, "bad stdout: key_id must be a string")
    return result


def commit_of(root):
    """The checkout's HEAD commit, or "unknown" when it is not a git checkout's top folder."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        run = subprocess.run(["git", "-C", root, "rev-parse", "--show-toplevel", "HEAD"], capture_output=True,
                             env=env, check=False)
    except OSError:
        return "unknown"  # no git on PATH is not a reason to refuse
    lines = run.stdout.decode("utf-8", "replace").split()
    if run.returncode or len(lines) != 2 or os.path.realpath(lines[0]) != os.path.realpath(root) \
            or not COMMIT.fullmatch(lines[1]):
        return "unknown"
    return lines[1]


def announce_commands(root):
    """Confine the three commands' files, then print the one stderr line that names them and the source commit."""
    for argv in (PACKET_IDS_COMMAND, LOAD_PACKET_COMMAND, CHECK_APPROVAL_COMMAND):
        confined_file(root, argv[0])
    print("plan-approval: command path; ids={0} load={1} check={2}; source commit {3}".format(
        PACKET_IDS_COMMAND[0], LOAD_PACKET_COMMAND[0], CHECK_APPROVAL_COMMAND[0], commit_of(root)), file=sys.stderr)


def command_records(root, verb, raw, *args):
    """`load-packet` or `check-approval` through the project's command; the checked result, as `records` gives it."""
    if verb == "load-packet":
        argv, check = LOAD_PACKET_COMMAND, _checked_packet
    else:
        argv, check = CHECK_APPROVAL_COMMAND, _checked_key_id
    result = run_command(root, argv, raw, *args)
    check(argv[0], result)
    return result


def records(root, verb, raw, *args):
    """Run one records verb (`load-packet`, `check-approval`) and return its result: through the project's command
    when the profile names it, else in an isolated interpreter running the embedded program inside the checkout.

    The checkout is the only import root, so the module and everything it imports come
    from one checkout and nothing is written into it.
    """
    if command_path():
        return command_records(root, verb, raw, *args)
    values = {"records": {k: RECORDS[k] for k in ("packet_type", "plan_approval_type")},
              "evidence": {k: EVIDENCE[k] for k in ("ref_prefix", "plans", "attempts")}}
    run = subprocess.run(  # the factory's own admission code is the only import root, never the checkout
        [sys.executable, "-I", "-B", "-c", _RECORDS_PROGRAM, common.BASE, verb, *args, json.dumps(values),
         RECORDS["signature_domain"]],
        input=raw, capture_output=True, cwd=root, check=False)
    if run.returncode != 0:
        raise SystemExit("refused by {0}: {1}".format(
            SOURCE_MODULES[0] if SOURCE_MODULES else "the project's records module", _last_line(run.stderr)))
    return json.loads(run.stdout)


def _pinned_validator_sha256(index_raw):
    for line in index_raw.decode("utf-8").splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 2 and cells[1] == "`%s`" % EVIDENCE["plan_validator"]:
            if re.fullmatch(r"`[0-9a-f]{64}`", cells[2]):
                return cells[2].strip("`")
            raise SystemExit("%s pins a malformed %s digest" % (EVIDENCE["plan_index"], EVIDENCE["plan_validator"]))
    raise SystemExit("%s pins no %s digest" % (EVIDENCE["plan_index"], EVIDENCE["plan_validator"]))


def check_validator_pin(validator_path, index_path):
    """Refuse unless the validator's bytes hash to the digest pinned in the index; return its path."""
    actual = hashlib.sha256(_read(validator_path, "plan validator")).hexdigest()
    pinned = _pinned_validator_sha256(_read(index_path, "plan index"))
    if actual != pinned:
        raise SystemExit("{0} sha256 {1} differs from its {2} pin {3}".format(
            EVIDENCE["plan_validator"], actual, EVIDENCE["plan_index"], pinned))
    return validator_path


def admit_plan(plan_raw, validator_path, root=None):
    """Run the pinned validator on a temp copy of the plan bytes; return (sha256, valid packet ids). The ids come
    from the project's packet-ids command run in ROOT when the profile names it, else from the embedded program."""
    digest = hashlib.sha256(plan_raw).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        copy = os.path.join(tmp, "plan.md")
        with open(copy, "wb") as handle:
            handle.write(plan_raw)
        run = subprocess.run([sys.executable, "-I", "-B", validator_path, copy],
                             capture_output=True, check=False)
        if run.returncode != 0:
            raise SystemExit("plan bytes fail the pinned validator: {0}".format(_last_line(run.stderr)))
        if command_path():
            result = run_command(root, PACKET_IDS_COMMAND, plan_raw)
            return digest, _checked_ids(PACKET_IDS_COMMAND[0], result)
        run = subprocess.run([sys.executable, "-I", "-B", "-c", _PACKET_IDS_PROGRAM, validator_path, copy,
                              PACKETS_HEADING], capture_output=True, check=False)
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

    The records module bounds `actor` to 64 and `evidence` to 200 printable characters and admits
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
    profile's plan reviewers; a session whose agent name cannot be read is refused.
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


def observe_verdict(session_id):
    """Refuse unless the reviewer's last assistant message ends with `VERDICT: ACCEPT` and then a `FINDINGS:` line.

    The verdict is read from what the reviewer said last, never from the prompt or the caller's `--verdict`;
    blank lines after the findings line are ignored.
    """
    try:
        lines = [line.rstrip() for line in session_observation.last_assistant_text(session_id).splitlines()
                 if line.strip()]
    except ValueError as error:
        raise SystemExit("reviewer session {0} holds no verdict: {1}".format(session_id, error))
    if len(lines) < 2 or lines[-2] != "VERDICT: ACCEPT" or not lines[-1].startswith("FINDINGS:"):
        raise SystemExit("reviewer session {0} does not end with 'VERDICT: ACCEPT' and a 'FINDINGS:' line".format(
            session_id))


def observe_signer(packet_sha, others):
    """Refuse unless the running session (`PI_SESSION_ID`) is a signer turn: a session launched as a profile
    `review.signers` agent, holding the packet's digest, that is neither of `others` (the author and the reviewer).
    Nothing it observes is written into the receipt."""
    session_id = os.environ.get("PI_SESSION_ID", "")
    if not session_id.strip():
        raise SystemExit("signer session unknown: PI_SESSION_ID is unset; run the signer in a pi-review.sh --turn "
                         "--role sign turn of {0}".format(" or ".join(sorted(SIGNER_AGENTS))))
    try:
        session_observation.observe_signer(session_id, SIGNER_AGENTS, [packet_sha], others)
    except ValueError as error:
        raise SystemExit("signer session {0} cannot sign: {1}".format(session_id, error))


def packet_reference(packet_path):
    """The reference of a packet record that sits directly in an attempt directory: the profile's prefix, its
    attempts folder, the attempt's name and the file's."""
    import attest
    path = os.path.abspath(packet_path)
    if not path.startswith(attest.ATTEMPTS + os.sep):
        raise SystemExit("work-packet record {0} must sit in the attempts tree {1}".format(path, attest.ATTEMPTS))
    relative = os.path.relpath(path, attest.ATTEMPTS)
    if os.sep in os.path.dirname(relative):
        raise SystemExit("work-packet record {0} must sit directly in an attempt directory".format(path))
    return "%s/%s/%s" % (REF_PREFIX, ATTEMPTS_NAME, relative)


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
    """The reviewer's verdict, findings and delivered commit; the records module re-checks their grammar."""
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
    """The closed key set of the plan's receipt, every packet-bound field copied from the loaded record."""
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
    model = work_model()
    root = resolve_source_root(args.source_worktree, check_modules=model == "embedded")
    if model == "command":
        announce_commands(root)
    validator_path = check_validator_pin(VALIDATOR, PLAN_INDEX)
    packet_path = os.path.abspath(args.packet)
    out = os.path.join(os.path.dirname(packet_path), RECEIPT_NAME)
    refuse_existing(out)
    packet_raw = _read(packet_path, "work-packet record")
    packet_ref = packet_reference(packet_path)
    plan_ref = _located_plan_ref(packet_raw)
    plan_path = os.path.join(PLANS_DIR, os.path.basename(plan_ref))
    plan_raw = _read(plan_path, "plan bytes of {0} at".format(plan_ref))
    plan_sha, packet_ids = admit_plan(plan_raw, validator_path, root)
    packet = records(root, "load-packet", packet_raw, json.dumps(packet_ids))["packet"]
    if packet["plan_sha256"] != plan_sha:
        raise SystemExit("work-packet record binds plan sha256 {0} but the plan bytes at {1} hash to {2}".format(
            packet["plan_sha256"], plan_path, plan_sha))
    packet_sha = hashlib.sha256(packet_raw).hexdigest()
    if packet["author_session"] == args.reviewer_session:
        raise SystemExit("reviewer session {0} is also the packet's author session".format(args.reviewer_session))
    reviewer = observe_reviewer(args.reviewer_session, [plan_sha, packet_sha])
    observe_verdict(args.reviewer_session)
    observe_author(packet["author_session"])
    observe_signer(packet_sha, [packet["author_session"], args.reviewer_session])
    key = approval_key()  # read last: every refusal above comes before the key is touched
    verdict, findings, delivered_commit = _inputs(args.verdict, args.findings, args.delivered_commit)
    receipt = build_receipt(packet, packet_ref, packet_sha, reviewer, verdict, findings, delivered_commit)
    signed = attest.ed25519_sign(receipt, key)
    # The exact bytes write_record emits: they must load and verify through the gate's own
    # module before anything is written.
    blob = json.dumps(signed, indent=2, sort_keys=True).encode("utf-8")
    records(root, "check-approval", blob, json.dumps(packet_ids), public_key_hex(key))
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


def cmd_public_key(args):
    """Print the dedicated key's public half (64 hex digits) and nothing else. It is derived from the key, after the
    checks every signature makes of it, so a stale `plan-approval.pub.hex` is never what is printed."""
    print(public_key_hex(approval_key()))
    return 0
