#!/usr/bin/env python3
"""Signing service for FlowState review/execution attestation.

Subcommands:
  attest.py review        -> builds + signs a flowstate-agent-review-v1 record
  attest.py execution     -> builds + signs a flowstate-review-execution-v1 receipt
  attest.py plan-approval -> signs a flowstate-plan-approval-v1 receipt (plan_approval.py)
  attest.py activation    -> signs a flowstate-activation-v1 record with the same key
  attest.py keygen         -> creates the dedicated plan-approval key if absent

Both identities are corroborated against a local harness session store (FlowState, Pi, or legacy OpenCode)
before any key touches data: a claimed session that does not exist locally,
or whose transcript never references the candidate head SHA / PR number,
fails loudly and nothing is signed. Records are written into the Dropbox
Metadata attempts tree and must exist there before admission runs.

Keys, config.json, trusted-src/ and state/ are read from the project's home
(FACTORY_HOME, else <project>/.factory of the repository the signer runs in;
install.sh --project makes it) and from nowhere else: without a home the
signer stops before anything is read, naming the home and the fix. The trusted
source (the home's trusted-src) is the project's latest origin/next, fetched
every time the signer runs (runner/common.py, which names the commit as
SOURCE_COMMIT); nothing is signed against a stale or changed checkout.
"""
import argparse
import hashlib
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the code folder: runner/, pipeline/ and signers/
sys.path.insert(0, os.path.join(BASE, "runner"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402  (finds the home, moves its trusted-src to origin/next, puts it on the path, or stops here)
import session_observation  # noqa: E402
from scripts.review_signature import canonical_payload  # noqa: E402
from scripts.review_signature import verify_signature  # noqa: E402

REVIEW_KEY = os.path.join(common.KEYS_DIR, "review-attestor.pem")
EXECUTION_KEY = os.path.join(common.KEYS_DIR, "execution-authority.pem")
META_ATTEMPTS = os.path.join(common.META_ROOT, "FlowState", "Metadata", "attempts")


def ed25519_sign(record, key_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(open(key_path, "rb").read(), password=None)
    public = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    payload = canonical_payload(record)
    record["attestation"] = {
        "algorithm": "Ed25519",
        "key_id": hashlib.sha256(public).hexdigest(),
        "signature": key.sign(payload).hex(),
    }
    return record


def write_record(record, out_path):
    out_path = os.path.abspath(out_path)
    if not out_path.startswith(META_ATTEMPTS + os.sep):
        raise SystemExit("refusing to write outside the Metadata attempts tree")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    blob = json.dumps(record, indent=2, sort_keys=True).encode("utf-8")
    if len(blob) > 131072:
        raise SystemExit("record exceeds 128KiB Dropbox bound")
    with open(out_path, "wb") as handle:
        handle.write(blob)
    print("wrote {0} ({1} bytes)".format(out_path, len(blob)))


def load_json(path):
    with open(path, "rb") as handle:
        return json.loads(handle.read())


def cmd_review(args):
    now = int(time.time())
    pr_number = int(args.pr_number)
    if pr_number <= 0:
        raise SystemExit("invalid PR number")
    reviewer = session_observation.observe(
        "verifier", args.reviewer_session, [args.head_sha, str(pr_number)])
    implementer = session_observation.observe(
        "implementer", args.implementer_session, [args.head_sha])
    if reviewer["session_id"] == implementer["session_id"]:
        raise SystemExit("reviewer and implementer sessions must differ")
    findings = load_json(args.findings)
    if not isinstance(findings, list):
        raise SystemExit("findings must be a JSON list")
    record = {
        "record_type": "flowstate-agent-review-v1",
        "metadata_ref": args.metadata_ref,
        "repository": common.REPOSITORY,
        "pr_number": pr_number,
        "head_sha": args.head_sha,
        "base_sha": args.base_sha,
        "verdict": "PASS",
        "issued_at": now,
        "expires_at": now + min(args.ttl, 3600),
        "reviewer": reviewer,
        "implementer": implementer,
        "findings": findings,
        "summary": args.summary,
        "negative_oracle": {"result": "PASS", "evidence": args.oracle_evidence},
        "execution_ref": args.execution_ref,
    }
    write_record(ed25519_sign(record, REVIEW_KEY), args.out)
    return 0


def cmd_execution(args):
    review = load_json(args.review_file)
    verify_signature(review, common.load_config()["review_key"])
    now = int(time.time())
    session_observation.observe(
        "verifier", review["reviewer"]["session_id"],
        [review["head_sha"], str(review["pr_number"])])
    session_observation.observe(
        "implementer", review["implementer"]["session_id"], [review["head_sha"]])
    record = {
        "record_type": "flowstate-review-execution-v1",
        "metadata_ref": review["execution_ref"],
        "state": "completed",
        "verdict": "PASS",
        "issued_at": now,
        "completed_at": now,
        "review_payload_sha256": hashlib.sha256(canonical_payload(review)).hexdigest(),
        "reviewer": review["reviewer"],
        "implementer": review["implementer"],
        "observed_by": "local harness session store corroboration in signers/session_observation.py",
    }
    write_record(ed25519_sign(record, EXECUTION_KEY), args.out)
    return 0


def _plan_approval():
    """Imported on demand, so the review and execution subcommands never depend on it."""
    import plan_approval
    return plan_approval


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    review = sub.add_parser("review")
    review.add_argument("--metadata-ref", required=True)
    review.add_argument("--head-sha", required=True)
    review.add_argument("--base-sha", required=True)
    review.add_argument("--pr-number", required=True)
    review.add_argument("--reviewer-session", required=True)
    review.add_argument("--implementer-session", required=True)
    review.add_argument("--findings", required=True)
    review.add_argument("--summary", required=True)
    review.add_argument("--oracle-evidence", required=True)
    review.add_argument("--execution-ref", required=True)
    review.add_argument("--ttl", type=int, default=3600)
    review.add_argument("--out", required=True)
    review.set_defaults(func=cmd_review)

    execution = sub.add_parser("execution")
    execution.add_argument("--review-file", required=True)
    execution.add_argument("--out", required=True)
    execution.set_defaults(func=cmd_execution)

    approval = sub.add_parser("plan-approval")
    approval.add_argument("--packet", required=True,
                          help="work-packet record in the Metadata attempts tree; the receipt is "
                               "written beside it as plan-approval.json")
    approval.add_argument("--reviewer-session", required=True,
                          help="Pi session id of the plan-reviewer or QA-Engineer session")
    approval.add_argument("--verdict", required=True)
    approval.add_argument("--findings", required=True, help="JSON list of id, severity, status objects")
    approval.add_argument("--delivered-commit", default="")
    approval.add_argument("--flowstate-src",
                          help="FlowState worktree holding scripts/reconcile_records.py; "
                               "else FLOWSTATE_SRC, else the home's trusted-src (the project's latest "
                               "origin/next, fetched)")
    approval.set_defaults(func=lambda args: _plan_approval().cmd_plan_approval(args))

    activation = sub.add_parser("activation")
    activation.add_argument("--exempt", help="JSON list of pr_number and head_sha pairs; default none")
    activation.add_argument("--out", required=True)
    activation.set_defaults(func=lambda args: _plan_approval().cmd_activation(args))

    sub.add_parser("keygen").set_defaults(func=lambda args: _plan_approval().cmd_keygen(args))

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
