#!/usr/bin/env python3
"""Signing service for a project's review and execution attestation.

Subcommands:
  attest.py review        -> builds + signs an agent-review record (the profile's records.agent_review_type)
  attest.py execution     -> builds + signs a review-execution receipt (records.review_execution_type)
  attest.py plan-approval -> signs a plan-approval receipt (records.plan_approval_type; plan_approval.py)
  attest.py activation    -> signs an activation record with the same key (records.activation_type)
  attest.py keygen        -> creates the dedicated plan-approval key if absent
  attest.py public-key    -> prints that key's public half (64 hex digits), for the admission policy

The signing itself runs in a third session, a signer turn (`pipeline/pi-review.sh --turn --role sign
factory-signer`): `PI_SESSION_ID` must be a persisted Pi session launched as one of the profile's `review.signers`,
holding the head sha and the PR number, or on a queue's re-attest alone the reviewed head that git proves
(`reviewed_head`) the head's clean rebase, and neither the reviewer's nor the implementer's. `review` and `execution`
refuse otherwise, before a signing key is read; the signer's id is checked and never written into a record.

Both identities are corroborated against a local harness session store (one of the
three agent harnesses session_observation.py knows) before any key touches data: a
claimed session that does not exist locally, or whose transcript never references the
candidate head SHA / PR number, fails loudly and nothing is signed (a queue's re-attest of a clean
rebase, and an implementer naming a head git proves the signed head an amend of, alone excepted: attest.py
observes the head that git proves). Records are
written into the attempts tree of the project's evidence root and must exist there
before admission runs.

The project's identity is its profile (pipeline/profile.py), which runner/common.py reads
from the reviewed commit of the repository the signer runs in: the record types, the
repository, the attempts tree and every evidence path come from it, and nothing names a
project here.

The keys are read from the folder the profile's paths.keys names (else the home's keys/), and config.json,
trusted-src/ and state/ from the project's home (FACTORY_HOME, else <project>/.factory of the repository the
signer runs in; install.sh --project makes it) and from nowhere else: without a home the
signer stops before anything is read, naming the home and the fix. A FACTORY_HOME that is another
repository's home is refused the same way, naming both repositories. The trusted
source (the home's trusted-src) is the project's latest integration-branch tip,
fetched every time the signer runs (runner/common.py, which names the commit as
SOURCE_COMMIT); nothing is signed against a stale or changed checkout.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the code folder: runner/, pipeline/ and signers/
sys.path.insert(0, os.path.join(BASE, "runner"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402  (finds the home and its profile, moves trusted-src to the integration tip, or stops)
import session_observation  # noqa: E402
from runner.admission.review import signature  # noqa: E402  (the factory's own, not the project's scripts.*)

REVIEW_KEY = os.path.join(common.KEYS_DIR, "review-attestor.pem")
EXECUTION_KEY = os.path.join(common.KEYS_DIR, "execution-authority.pem")
ATTEMPTS = common.ATTEMPTS  # <evidence root>/<tree>/<attempts>: the only tree records are written into
REVIEW_TYPE = common.PROFILE["records.agent_review_type"]
EXECUTION_TYPE = common.PROFILE["records.review_execution_type"]
SIGNER_AGENTS = frozenset(common.PROFILE["review"]["signers"])  # the agents a signing turn may be launched as
NAMED = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")  # a commit id a transcript names
RECORD_BOUND = 131072  # the bound of a record, in bytes, as the admission code reads it
SIGNATURE_DOMAIN = common.PROFILE["records.signature_domain"]  # empty: nothing is signed or verified


def canonical_payload(record):
    return signature.canonical_payload(record, SIGNATURE_DOMAIN)


def verify_signature(record, public_key):
    return signature.verify_signature(record, public_key, SIGNATURE_DOMAIN)


def ed25519_sign(record, key_path):
    from cryptography.hazmat.primitives import serialization
    with open(key_path, "rb") as handle:
        key = serialization.load_pem_private_key(handle.read(), password=None)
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
    if not out_path.startswith(ATTEMPTS + os.sep):
        raise SystemExit("refusing to write outside the attempts tree %s" % ATTEMPTS)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    blob = json.dumps(record, indent=2, sort_keys=True).encode("utf-8")
    if len(blob) > RECORD_BOUND:
        raise SystemExit("record exceeds the %d KiB bound" % (RECORD_BOUND // 1024))
    with open(out_path, "wb") as handle:
        handle.write(blob)
    print("wrote {0} ({1} bytes)".format(out_path, len(blob)))


def observe_signer(head_sha, pr_number, others, reviewed=None):
    """Refuse unless the running session (`PI_SESSION_ID`) is a signer turn: a persisted Pi session launched as one of
    the profile's `review.signers` agents, whose transcript holds the head sha and the pull request number (or, on a
    queue's re-attest alone, the reviewed head the implementer needed, REVIEWED, in its place), and which
    is neither of `others` (the reviewer and the implementer). Nothing it observes is written into a record."""
    session_id = os.environ.get("PI_SESSION_ID", "")
    if not session_id.strip():
        raise SystemExit("signer session unknown: PI_SESSION_ID is unset; run the signer in a pi-review.sh --turn "
                         "--role sign turn of {0}".format(" or ".join(sorted(SIGNER_AGENTS))))
    try:
        session_observation.observe_signer(session_id, SIGNER_AGENTS, [head_sha, str(pr_number)], others)
    except ValueError as error:
        if reviewed is not None:  # the queue's re-attest: the signer turn ended before the rebase
            try:
                session_observation.observe_signer(session_id, SIGNER_AGENTS, [reviewed, str(pr_number)], others)
                return
            except ValueError:
                pass
        raise SystemExit("signer session {0} cannot sign: {1}".format(session_id, error))


def load_json(path):
    with open(path, "rb") as handle:
        return json.loads(handle.read())


def reviewed_head(head, base, out):
    """Return the reviewed head that the rebased `head` on `base` is the clean rebase of, or None when no entry asks.
    The proof is `clean_rebase`'s: a refusal raises SystemExit naming the first fact that fails."""
    try:
        with open(os.path.join(os.path.dirname(out), "queue-entry.json"), "rb") as handle:
            entry = json.loads(handle.read(RECORD_BOUND))
        if not (isinstance(entry, dict) and entry.get("state") == "re-attesting" and entry.get("new") == head
                and all(isinstance(x, str) and common.COMMIT.fullmatch(x) for x in (head, base, entry.get("head")))):
            return None
    except (OSError, ValueError, RecursionError):  # absent, unreadable, not JSON, cut by the bound or too deep
        return None
    return clean_rebase(entry["head"], head, base)


def clean_rebase(reviewed, head, base):
    """Return `reviewed` when git proves `head` on `base` its clean rebase, in the working folder: one parent each, the
    base descending from the reviewed one, equal raw diffs. A refusal raises SystemExit naming the first fact that
    fails."""

    def run(*args, ok=(0,)):  # one git call, bounded: git that cannot run or fails is the refusal, naming git
        try:
            done = common.profile.git(*args, cwd=os.getcwd(), timeout=120)
        except (OSError, common.subprocess.TimeoutExpired):
            raise SystemExit("not a clean rebase: git cannot run")
        if done.returncode not in ok:
            raise SystemExit("not a clean rebase: a git call failed: " + common.profile.last_line(done.stderr))
        return done

    def parents(commit_id):  # read from the raw commit bytes, which no replace ref or graft changes
        header = run("cat-file", "commit", commit_id).stdout.split(b"\n\n")[0].decode("ascii", "replace")
        return [line[7:] for line in header.split("\n") if line.startswith("parent ")]

    reviewed_on, head_on = parents(reviewed), parents(head)
    if len(reviewed_on) != 1 or not common.COMMIT.fullmatch(reviewed_on[0]):
        raise SystemExit("not a clean rebase: the reviewed head is not one commit on one parent")
    if head_on != [base]:
        raise SystemExit("not a clean rebase: the head is not one commit on the base")
    if run("merge-base", "--is-ancestor", reviewed_on[0], base, ok=(0, 1)).returncode:
        raise SystemExit("not a clean rebase: the base does not descend from the reviewed parent")
    raw = ("diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--ignore-submodules=none")
    if run(*raw, reviewed_on[0], reviewed).stdout != run(*raw, base, head).stdout:
        raise SystemExit("not a clean rebase: the changes differ")
    return reviewed


def amended_head(head, base, session_id):
    """Return the commit id the session's transcript names that git proves `head` an amend of (the queue's proof,
    `clean_rebase`), else None: also when `head` or `base` is no commit id or the store cannot read the session.
    Each id is tried once, in order; a refusal is passed over, except git that cannot run."""
    if not all(isinstance(x, str) and common.COMMIT.fullmatch(x) for x in (head, base)):
        return None
    try:
        transcript = session_observation.session_transcript(session_id)
    except ValueError:  # the store cannot read it: the observation's own refusal stands
        return None
    for named in dict.fromkeys(NAMED.findall(transcript)):
        try:
            return clean_rebase(named, head, base)
        except SystemExit as refusal:
            if str(refusal).endswith("git cannot run"):
                raise
    return None


def observe_implementer(session_id, head, base, out):
    """The implementer observed with the head and None, or with the head git proves (the queue's reviewed head, or an
    amended one the transcript names) and, for the first alone, that head."""
    try:
        return session_observation.observe("implementer", session_id, [head]), None
    except ValueError as refusal:
        reviewed = reviewed_head(head, base, out)
        named = None if reviewed else amended_head(head, base, session_id)
        if not (reviewed or named):
            raise refusal
    implementer = session_observation.observe("implementer", session_id, [reviewed or named])
    implementer["identity_evidence"] += (
        "; git proves {0} the clean rebase of reviewed head {1}".format(head, reviewed) if reviewed
        else "; git proves {0} the amend of named head {1}".format(head, named))
    return implementer, reviewed


def cmd_review(args):
    now = int(time.time())
    pr_number = int(args.pr_number)
    if pr_number <= 0:
        raise SystemExit("invalid PR number")
    reviewer = session_observation.observe(
        "verifier", args.reviewer_session, [args.head_sha, str(pr_number)])
    implementer, reviewed = observe_implementer(args.implementer_session, args.head_sha, args.base_sha, args.out)
    if reviewer["session_id"] == implementer["session_id"]:
        raise SystemExit("reviewer and implementer sessions must differ")
    observe_signer(args.head_sha, pr_number, [reviewer["session_id"], implementer["session_id"]], reviewed)
    findings = load_json(args.findings)
    if not isinstance(findings, list):
        raise SystemExit("findings must be a JSON list")
    record = {
        "record_type": REVIEW_TYPE,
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
    implementer, reviewed = observe_implementer(
        review["implementer"]["session_id"], review["head_sha"], review["base_sha"], args.out)
    observe_signer(review["head_sha"], review["pr_number"],
                   [review["reviewer"]["session_id"], review["implementer"]["session_id"]], reviewed)
    record = {
        "record_type": EXECUTION_TYPE,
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
                          help="work-packet record in the attempts tree; the receipt is written beside it as "
                               "the profile's plan-approval file")
    approval.add_argument("--reviewer-session", required=True,
                          help="Pi session id of a plan-reviewer session (one of the profile's plan reviewers)")
    approval.add_argument("--verdict", required=True)
    approval.add_argument("--findings", required=True, help="JSON list of id, severity, status objects")
    approval.add_argument("--delivered-commit", default="")
    approval.add_argument("--source-worktree",
                          help="checkout holding the profile's source modules ([source].modules); "
                               "else FACTORY_SOURCE_WORKTREE, else the home's trusted-src (the project's "
                               "latest integration-branch tip, fetched)")
    approval.set_defaults(func=lambda args: _plan_approval().cmd_plan_approval(args))

    activation = sub.add_parser("activation")
    activation.add_argument("--exempt", help="JSON list of pr_number and head_sha pairs; default none")
    activation.add_argument("--out", required=True)
    activation.set_defaults(func=lambda args: _plan_approval().cmd_activation(args))

    sub.add_parser("keygen").set_defaults(func=lambda args: _plan_approval().cmd_keygen(args))
    sub.add_parser("public-key").set_defaults(func=lambda args: _plan_approval().cmd_public_key(args))

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
