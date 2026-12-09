"""Own parent-bound commit metadata references and record validation.

The project's grammar (reference pattern, trailer, record type, required reads) is its profile's, passed in as a
`Grammar`; no value here names a project."""
import re
from itertools import starmap
from typing import NamedTuple
from runner.admission.manifest import manifest_entry_valid

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")


class Grammar(NamedTuple):
    """The profile's evidence grammar: reference pattern, commit trailer, record type, required Dropbox reads."""
    reference: re.Pattern
    trailer: str
    record_type: str
    required_reads: frozenset

    @classmethod
    def from_values(cls, values):
        """Build it from a profile's values (evidence.ref_pattern, records.metadata_trailer, ...); no trailer: refused."""
        trailer = values["records"]["metadata_trailer"]
        if not trailer:
            raise AdmissionError("the profile names no records.metadata_trailer")
        return cls(re.compile(values["evidence"]["ref_pattern"]), trailer,
                   values["records"]["project_metadata_type"], frozenset(values["evidence"]["required_reads"]))


IN_PROGRESS = "Checking external evidence and independent review"
WAITING_CHECK = "Waiting for required check "


class AdmissionError(Exception): pass


class AdmissionPending(AdmissionError):
    """Nothing to judge yet (review or CI still unfinished); never an admission."""


def refusal_state(error):
    """Publish only a waiting refusal as pending; every other error is a failure."""
    return "pending" if isinstance(error, AdmissionPending) else "failure"


def metadata_reference(message, grammar):
    """Extract the single neutral trailer, refusing duplicates or malformed paths."""
    refs = re.findall("^" + re.escape(grammar.trailer) + ": (.+)$", message, flags=re.M)
    if len(refs) != 1 or not grammar.reference.fullmatch(refs[0]):
        raise AdmissionError("one valid " + grammar.trailer + " reference required per commit")
    return refs[0]

def validate_parent(record, reference, parent_sha, grammar):
    """Validate externally downloaded record against the exact commit parent."""
    if not isinstance(record, dict):
        raise AdmissionError("Dropbox record must be a JSON object")
    if record.get("record_type") != grammar.record_type:
        raise AdmissionError("unsupported Dropbox metadata record")
    if record.get("metadata_ref") != reference:
        raise AdmissionError("Dropbox metadata reference mismatch")
    if record.get("base_sha") != parent_sha:
        raise AdmissionError("Dropbox metadata base SHA does not match commit parent")
    if not DIGEST.fullmatch(str(record.get("docs_pack_manifest_sha256", ""))):
        raise AdmissionError("invalid documentation pack digest")

def validate_record(record, reference, parent_sha, grammar):
    """Check parent-bound content, attribution, reads and source manifest."""
    validate_parent(record, reference, parent_sha, grammar)
    attribution = record.get("attribution")
    if not isinstance(attribution, dict) or any(
        not isinstance(attribution.get(k), str) or not attribution[k].strip()
        for k in ("agent", "provider", "model", "harness", "source")
    ):
        raise AdmissionError("missing observed/unverified attribution and source")
    reads = record.get("dropbox_reads")
    if not isinstance(reads, list):
        raise AdmissionError("missing Dropbox read observations")
    observed = set()
    for item in reads:
        if not isinstance(item, dict):
            raise AdmissionError("invalid Dropbox read observation")
        path = str(item.get("path", ""))
        path = re.sub(r"^ns:[0-9]+//", "/", path)
        if not DIGEST.fullmatch(str(item.get("sha256", ""))) or not item.get("file_id"):
            raise AdmissionError("unverified Dropbox read observation")
        observed.add(path)
    if not grammar.required_reads <= observed:
        raise AdmissionError("missing required current Dropbox source observations")
    manifest = (record.get("local_candidate") or {}).get("paths")
    if not isinstance(manifest, dict) or not manifest:
        raise AdmissionError("missing candidate source manifest")
    if not all(starmap(manifest_entry_valid, manifest.items())):
        raise AdmissionError("invalid candidate manifest entry")
    return manifest


def event_pr_number(event):
    """Use the PR number from trusted GitHub event payload, never an arbitrary URL."""
    number = (event.get("pull_request") or {}).get("number")
    if number is None and (event.get("issue") or {}).get("pull_request"):
        number = event["issue"].get("number")
    if number is None:
        number = (event.get("inputs") or {}).get("pull_request")
        if isinstance(number, str) and number.isascii() and number.isdecimal():
            number = int(number)
    if not isinstance(number, int) or isinstance(number, bool) or number <= 0:
        raise AdmissionError("event has no valid PR number")
    return number

