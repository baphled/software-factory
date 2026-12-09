"""Exact-base failure control for PR candidates, on example data and the example profile's grammars."""
import hashlib
import re
import unittest

from runner.admission.candidate import candidate_snapshot, validate_candidate_state, verify_candidate, verify_commit_chain
from runner.admission.metadata import AdmissionError
from runner.admission.review.execution import ReviewGrammar
from runner.admission.test_metadata import GRAMMAR, PARENT, REF, record

HEAD = "2" * 40
BRANCH = "next"
REVIEW_REF = "local:/example/Metadata/attempts/example-01/agent-review.json"
REVIEW_GRAMMAR = ReviewGrammar(re.compile(r"local:/example/.*\.json$"), "Agent-Review", "example-agent-review-v1",
                               "example-review-execution-v1", "EXAMPLE-REVIEW-V1")
DEMO = b"demo"
DEMO_BLOB = hashlib.sha1(b"blob %d\0" % len(DEMO) + DEMO).hexdigest()


def demo_record(**updates):
    result = dict(record(), local_candidate={"paths": {"demo": {"sha256": hashlib.sha256(DEMO).hexdigest(), "bytes": len(DEMO)}}})
    result.update(updates)
    return result


def commit(message="chore: candidate\n\nExample-Evidence: " + REF, **updates):
    result = {"sha": HEAD, "parents": [{"sha": PARENT}], "commit": {"message": message}}
    result.update(updates)
    return result


def pr(**updates):
    result = {"number": 225, "body": "Agent-Review: " + REVIEW_REF, "state": "open", "draft": False,
              "base": {"ref": BRANCH, "sha": PARENT}, "head": {"sha": HEAD}, "user": {"login": "author"}}
    result.update(updates)
    return result


def review(**updates):
    result = {"record_type": REVIEW_GRAMMAR.agent_type, "metadata_ref": REVIEW_REF, "pr_number": 225, "head_sha": HEAD,
              "verdict": "PASS", "implementer": {"run_id": "implement-1", "identity_evidence": "run log"},
              "reviewer": {"role": "verifier", "run_id": "review-2", "identity_evidence": "separate run log"},
              "negative_oracle": {"result": "PASS", "evidence": "reproduced failing fixture"},
              "findings": [], "summary": "Reviewed exact source and failure behaviour"}
    result.update(updates)
    return result


class FakeGitHub:
    def __init__(self, files=None):
        self.files = [{"filename": "demo", "status": "added", "sha": DEMO_BLOB}] if files is None else files

    def commit_files(self, sha):
        return self.files

    def blob(self, sha):
        return DEMO


def verify(pr_value=None, review_value=None, commits=None, fetch=None, github=None, branch=BRANCH):
    return verify_candidate(pr_value or pr(), review_value or review(), commits or [commit()], fetch or (lambda _: demo_record()),
                            HEAD, github or FakeGitHub(), branch, GRAMMAR, REVIEW_GRAMMAR)


class CandidateSnapshot(unittest.TestCase):
    def test_same_head_description_change_changes_snapshot(self):
        initial = {"head": {"sha": "1" * 40}, "base": {"ref": "next", "sha": "2" * 40},
                   "state": "open", "draft": False, "body": "original"}
        self.assertNotEqual(candidate_snapshot(initial), candidate_snapshot(dict(initial, body="altered")))

    def test_every_admission_sensitive_field_changes_snapshot(self):
        initial = {"number": 225, "head": {"sha": "1" * 40}, "base": {"ref": "next", "sha": "2" * 40},
                   "state": "open", "draft": False, "body": "original", "user": {"login": "author"}}
        for field, value in [("head", {"sha": "3" * 40}), ("base", {"ref": "next", "sha": "4" * 40}),
                             ("base", {"ref": "main", "sha": "2" * 40}), ("state", "closed"),
                             ("draft", True), ("number", 226), ("user", {"login": "other"})]:
            with self.subTest(field=field, value=value):
                self.assertNotEqual(candidate_snapshot(initial), candidate_snapshot(dict(initial, **{field: value})))


class CandidateState(unittest.TestCase):
    def test_shared_commit_validation_rejects_wrong_parent_record(self):
        with self.assertRaisesRegex(AdmissionError, 'base SHA'):
            verify_commit_chain(PARENT, [commit()], lambda _: demo_record(base_sha=HEAD), FakeGitHub(), GRAMMAR)

    def test_draft_is_rejected(self):
        with self.assertRaisesRegex(AdmissionError, "not an open"):
            validate_candidate_state({"state": "open", "draft": True, "base": {"ref": "next"}, "head": {"sha": "1" * 40}},
                                     [{"sha": "1" * 40}], "1" * 40, "next")

    def test_the_target_is_the_profile_s_integration_branch(self):
        self.assertEqual(verify(branch="next"), HEAD)
        self.assertEqual(verify(pr_value=pr(base={"ref": "trunk", "sha": PARENT}), branch="trunk"), HEAD)

    def test_a_pr_aimed_at_another_branch_is_refused_whatever_the_name(self):
        for target, branch in (("main", "next"), ("next", "trunk")):
            with self.subTest(target=target, branch=branch), self.assertRaisesRegex(AdmissionError, "targeting " + branch):
                verify(pr_value=pr(base={"ref": target, "sha": PARENT}), branch=branch)

    def test_the_candidate_must_be_the_expected_head(self):
        with self.assertRaisesRegex(AdmissionError, "cannot be verified"):
            validate_candidate_state(pr(), [commit()], "9" * 40, BRANCH)

    def test_a_commit_list_that_does_not_end_at_the_head_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "commit list"):
            validate_candidate_state(pr(), [commit(sha="9" * 40)], HEAD, BRANCH)


class CommitChain(unittest.TestCase):
    def test_a_linear_chain_from_the_base_with_matching_evidence_is_accepted(self):
        self.assertEqual(verify(), HEAD)

    def test_a_commit_not_parented_on_the_base_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "linear chain"):
            verify(commits=[commit(parents=[{"sha": "9" * 40}])])

    def test_a_merge_commit_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "linear chain"):
            verify(commits=[commit(parents=[{"sha": PARENT}, {"sha": "9" * 40}])])

    def test_a_changed_path_the_evidence_omits_is_refused(self):
        github = FakeGitHub([{"filename": "demo", "status": "added", "sha": DEMO_BLOB},
                             {"filename": "extra", "status": "added", "sha": "a" * 40}])
        with self.assertRaisesRegex(AdmissionError, "changed-path"):
            verify(github=github)

    def test_a_deletion_the_evidence_does_not_attest_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "changed-path|deletion"):
            verify(github=FakeGitHub([{"filename": "demo", "status": "removed"}]))

    def test_a_review_that_binds_another_head_is_refused(self):
        with self.assertRaisesRegex(AdmissionError, "exact candidate"):
            verify(review_value=review(head_sha="9" * 40))

    def test_the_review_line_is_the_profile_s(self):
        with self.assertRaises(AdmissionError):
            verify(pr_value=pr(body="Other-Trailer: " + REVIEW_REF))


if __name__ == "__main__":
    unittest.main()
