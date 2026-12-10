"""Validate claimed agent review; signed attestation is a separate qualification."""
import re
import unicodedata
from runner.admission.metadata import AdmissionError, AdmissionPending
from runner.admission.review.signature import verify_signature
from runner.admission.review.execution import validate_review_scope, validate_execution


def review_lookalike(trailer):
    """Anything that looks like the review line, however spelled: only the exact `<trailer>: <reference>` is valid.
    The trailer's words (split on - _ or space) may be joined by any one of them, in any case."""
    words = [re.escape(word) for word in re.split(r"[-_ ]+", trailer) if word]
    return re.compile(r"^[ \t]*" + "[-_ ]?".join(words) + r"[ \t]*:", flags=re.I | re.M)


def normalised(body):
    """Fold look-alikes to ASCII for DETECTION only: compatibility forms, any dash or minus to `-`,
    and invisible format characters (zero-width, soft hyphen) removed. Never used to accept a line."""
    text = unicodedata.normalize("NFKC", body)
    text = "".join("-" if unicodedata.category(c) == "Pd" or c == "\u2212" else c
                   for c in text if unicodedata.category(c) != "Cf")
    return text

def agent_review_reference(body, grammar):
    """Return the one valid review reference; pending only if nothing resembles a review line."""
    body = body if isinstance(body, str) else ""
    lookalikes = review_lookalike(grammar.trailer).findall(normalised(body))
    if not lookalikes:
        raise AdmissionPending("Awaiting an independent exact-head agent review")
    if len(lookalikes) != len(re.findall("^" + re.escape(grammar.trailer) + ":", body, flags=re.M)):
        raise AdmissionError(f"review line must be spelled exactly '{grammar.trailer}: <reference>' at the line start")
    refs = re.findall("^" + re.escape(grammar.trailer) + ": (.+)$", body, flags=re.M)
    if len(refs) != 1 or not grammar.reference.fullmatch(refs[0]):
        raise AdmissionError("one external agent-review record required in PR description")
    return refs[0]

def review_binding(review, reference, head_sha, number, grammar):
    if not isinstance(review, dict) or review.get("record_type") != grammar.agent_type:
        raise AdmissionError("missing or invalid independent agent review")
    if review.get("metadata_ref") != reference or review.get("head_sha") != head_sha:
        raise AdmissionError("agent review does not bind the exact candidate")
    if review.get("pr_number") != number or review.get("verdict") != "PASS":
        raise AdmissionError("agent review is not an accepted verdict for this PR")

def review_runs(review):
    reviewer, implementer = review.get("reviewer"), review.get("implementer")
    if not isinstance(reviewer, dict) or not isinstance(implementer, dict):
        raise AdmissionError("missing agent run identities")
    reviewer_run, implementer_run = reviewer.get("run_id"), implementer.get("run_id")
    if (reviewer.get("role") != "verifier" or
        not isinstance(reviewer_run, str) or not reviewer_run.strip() or
        not isinstance(implementer_run, str) or not implementer_run.strip() or
        reviewer_run == implementer_run or
        not reviewer.get("identity_evidence") or not implementer.get("identity_evidence")):
        raise AdmissionError("agent review does not establish separate observed runs")

def validate_agent_review(review, reference, head_sha, number, grammar):
    """Check claim structure; do not treat it as authenticated actor provenance."""
    review_binding(review, reference, head_sha, number, grammar)
    review_runs(review)
    oracle = review.get("negative_oracle")
    if (not isinstance(oracle, dict) or oracle.get("result") != "PASS" or
        not isinstance(oracle.get("evidence"), str) or not oracle["evidence"].strip()):
        raise AdmissionError("independent negative-oracle evidence required")
    if not isinstance(review.get("findings"), list) or not str(review.get("summary") or "").strip():
        raise AdmissionError("substantive agent findings and summary required")


def authenticate_agent_review(review, reference, candidate, public_key, authenticated_execution, now, grammar):
    """Require signature and an independently authenticated harness execution read.

    authenticated_execution must be a trusted adapter authenticating the harness
    authority, not Dropbox document claims. Absence fails closed. Caller owns
    durable one-use merge reservation and must recheck evidence at that boundary.
    """
    validate_agent_review(review, reference, candidate.get("head_sha"), candidate.get("pr_number"), grammar)
    verify_signature(review, public_key, grammar.domain)
    validate_review_scope(review, candidate, now)
    execution_ref = review.get("execution_ref")
    if not isinstance(execution_ref, str) or not grammar.reference.fullmatch(execution_ref):
        raise AdmissionError("missing trusted review execution reference")
    if not callable(authenticated_execution):
        raise AdmissionError("authenticated review execution authority unavailable")
    validate_execution(review, authenticated_execution(execution_ref), grammar)
