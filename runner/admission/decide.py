"""The order of one admission decision: authenticate the evidence, then ask a separate issuer for success."""
from typing import NamedTuple
from runner.admission.candidate import candidate_snapshot, verify_candidate
from runner.admission.checks import verify_required_checks
from runner.admission.github import Dropbox, record_readset
from runner.admission.metadata import (AdmissionError, Grammar, IN_PROGRESS, SHA, event_pr_number, refusal_state)
from runner.admission.review.agent import agent_review_reference
from runner.admission.review.authentication import authenticate_review
from runner.admission.review.execution import ReviewGrammar, validate_review_scope

SUCCESS = "Verified evidence and independent exact-head agent review"


class Trust(NamedTuple):
    """Trusted configuration, never PR data: the two public keys, the checks that must be green on the head, the
    integration branch and the profile's evidence and review grammars."""
    review_key: str
    execution_key: str
    required_checks: tuple
    branch: str
    grammar: Grammar
    review_grammar: ReviewGrammar


def unchecked(head, github, dropbox):
    """The default `extra_checks`: no further check, so the success names no tip."""
    return None


def execute(event, github, dropbox_token, publisher, clock, trust, extra_checks=unchecked):
    """Authenticate evidence before asking a separate trusted issuer for success.

    `extra_checks(head, github, dropbox)` runs after every check and before success (the reconcile gate): an
    `AdmissionPending` it raises publishes pending, any other error a failure, and the tip it returns is named in the
    success. A Dropbox that cannot be reached raises `AdmissionPending`, so the head stays pending. There is no
    merge-time reservation or exclusive merge capability.
    """
    if not all((callable(getattr(publisher, "status", None)), publisher is not github, callable(clock))):
        raise AdmissionError("separate qualified publisher and clock required")
    number = event_pr_number(event)
    pr = github.pr(number)
    initial = candidate_snapshot(pr)
    head = (pr.get("head") or {}).get("sha")
    if not SHA.fullmatch(str(head)):
        raise AdmissionError("invalid initial PR head")
    publisher.status(head, "pending", IN_PROGRESS)
    try:
        if pr.get("number") != number:
            raise AdmissionError("GitHub PR response number differs from requested candidate")
        dropbox = Dropbox(dropbox_token, trust.grammar.reference) if isinstance(dropbox_token, str) else dropbox_token
        commits = github.pages(f"/pulls/{number}/commits")
        read, recheck = record_readset(dropbox.record)
        reference = agent_review_reference(pr.get("body") or "", trust.review_grammar)
        review = read(reference)
        verify_candidate(pr, review, commits, read, head, github, trust.branch, trust.grammar, trust.review_grammar)
        candidate = {"repository": github.repository, "pr_number": number,
                     "head_sha": head, "base_sha": pr["base"]["sha"]}
        authenticate_review(review, reference, candidate, trust.review_key, trust.execution_key, read, int(clock()),
                            trust.review_grammar)
        recheck()
        if candidate_snapshot(github.pr(number)) != initial:
            raise AdmissionError("PR state changed during admission (head changed or other drift)")
        verify_required_checks(head, github, trust.required_checks)
        validate_review_scope(review, candidate, int(clock()))
        tip = extra_checks(head, github, dropbox)
    except AdmissionError as error:
        publisher.status(head, refusal_state(error), str(error))
        raise
    publisher.status(head, "success", SUCCESS if tip is None else f"{SUCCESS} (tip {tip})")
