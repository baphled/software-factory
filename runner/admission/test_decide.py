"""The order and the outcomes of `execute()`, on example data. Signatures are tested in review/; here a recording fake
stands in for `authenticate_review`, so these specs run without the `cryptography` package."""
import unittest
from unittest.mock import patch

from runner.admission import decide
from runner.admission.decide import SUCCESS, Trust, execute as admission_execute
from runner.admission.metadata import AdmissionError, AdmissionPending
from runner.admission.test_candidate import (BRANCH, HEAD, PARENT, REVIEW_GRAMMAR, REVIEW_REF, FakeGitHub as CandidateGitHub,
                                              commit, demo_record, pr, review)
from runner.admission.test_metadata import GRAMMAR

EVENT = {"pull_request": {"number": 225}}


def signed_review():
    return review(repository="example/project", base_sha=PARENT, issued_at=100, expires_at=200,
                  execution_ref="local:/example/Metadata/attempts/example-01/execution.json")


class FakePublisher:
    def __init__(self, github):
        self.statuses = github.statuses

    def status(self, sha, state, description):
        self.statuses.append((sha, state, description))
        return state


def check_run(name, status="completed", conclusion="success", sha=HEAD):
    return {"name": name, "status": status, "conclusion": conclusion, "head_sha": sha}


class FakeGitHub(CandidateGitHub):
    def __init__(self, change_head=False):
        super().__init__()
        self.statuses, self.change_head, self.calls = [], change_head, 0
        self.repository = "example/project"
        self.checks = [check_run("Build"), check_run("Test")]

    def pr(self, number):
        self.calls += 1
        return pr(head={"sha": "9" * 40}) if self.change_head and self.calls > 1 else pr()

    def pages(self, path):
        return [commit()]

    def check_runs(self, sha, page):
        return self.checks if page == 1 else []


class FakeDropbox:
    def __init__(self, missing=False):
        self.missing = missing

    def record(self, reference):
        if self.missing:
            raise AdmissionError("Dropbox record missing")
        return signed_review() if reference == REVIEW_REF else demo_record()


def trust(checks=("Build", "Test")):
    return Trust("review-key", "execution-key", checks, BRANCH, GRAMMAR, REVIEW_GRAMMAR)


def run(github, dropbox, extra=decide.unchecked, checks=("Build", "Test"), clock=lambda: 150, auth=None):
    fake = auth or (lambda *args: None)
    with patch.object(decide, "authenticate_review", fake):
        return admission_execute(EVENT, github, dropbox, FakePublisher(github), clock, trust(checks), extra)


class Outcomes(unittest.TestCase):
    def states(self, gh):
        return [state for _, state, _ in gh.statuses]

    def test_success_only_after_every_check(self):
        gh = FakeGitHub()
        run(gh, FakeDropbox())
        self.assertEqual(gh.statuses, [(HEAD, "pending", decide.IN_PROGRESS), (HEAD, "success", SUCCESS)])

    def test_a_missing_record_is_a_failure(self):
        gh = FakeGitHub()
        with self.assertRaises(AdmissionError):
            run(gh, FakeDropbox(missing=True))
        self.assertEqual(self.states(gh), ["pending", "failure"])

    def test_an_unreachable_dropbox_is_pending_never_success(self):
        class Unreachable:
            def record(self, reference):
                raise AdmissionPending("Dropbox unreachable")
        gh = FakeGitHub()
        with self.assertRaises(AdmissionPending):
            run(gh, Unreachable())
        self.assertEqual(self.states(gh), ["pending", "pending"])

    def test_a_dropbox_that_vanishes_or_changes_before_the_decision_is_a_failure(self):
        for missing in (True, False):
            with self.subTest(missing=missing):
                db, seen, original = FakeDropbox(), set(), FakeDropbox().record

                def changing(reference):
                    if reference in seen:
                        if missing:
                            raise AdmissionError("Dropbox record missing")
                        return {"changed": True}
                    seen.add(reference)
                    return original(reference)
                db.record, gh = changing, FakeGitHub()
                with self.assertRaises(AdmissionError):
                    run(gh, db)
                self.assertEqual(gh.statuses[-1][1], "failure")

    def test_head_or_state_drift_during_the_decision_is_a_failure(self):
        gh = FakeGitHub(change_head=True)
        with self.assertRaisesRegex(AdmissionError, "head changed"):
            run(gh, FakeDropbox())
        self.assertEqual(self.states(gh), ["pending", "failure"])
        for changes in ({"body": "altered"}, {"base": {"ref": "next", "sha": "7" * 40}}, {"draft": True}, {"state": "closed"}):
            with self.subTest(changes=changes):
                gh = FakeGitHub()
                gh.pr = lambda number: pr(**changes) if gh.statuses else pr()
                with self.assertRaisesRegex(AdmissionError, "PR state changed"):
                    run(gh, FakeDropbox())

    def test_a_missing_token_fails_the_status(self):
        gh = FakeGitHub()
        with self.assertRaisesRegex(AdmissionError, "token"):
            run(gh, "")
        self.assertEqual(self.states(gh), ["pending", "failure"])

    def test_a_bad_event_posts_no_status(self):
        gh = FakeGitHub()
        with self.assertRaises(AdmissionError), patch.object(decide, "authenticate_review"):
            admission_execute({"pull_request": {"number": True}}, gh, FakeDropbox(), FakePublisher(gh), lambda: 150, trust())
        self.assertEqual(gh.statuses, [])

    def test_a_publisher_that_is_the_reader_or_a_missing_clock_fails_closed(self):
        gh = FakeGitHub()
        for publisher, clock in ((None, lambda: 1), (gh, lambda: 1), (FakePublisher(gh), None)):
            with self.subTest(publisher=publisher), self.assertRaises(AdmissionError):
                admission_execute(EVENT, gh, FakeDropbox(), publisher, clock, trust())

    def test_a_review_expiring_during_the_final_recheck_fails(self):
        gh, times = FakeGitHub(), iter([150, 200])
        with self.assertRaisesRegex(AdmissionError, "stale"):
            run(gh, FakeDropbox(), clock=lambda: next(times))
        self.assertEqual(gh.statuses[-1][1], "failure")

    def test_a_publisher_that_fails_leaves_no_success(self):
        gh = FakeGitHub()
        publisher = FakePublisher(gh)

        def failure(sha, state, description):
            raise AdmissionError("publication failed")
        publisher.status = failure
        with patch.object(decide, "authenticate_review"), self.assertRaisesRegex(AdmissionError, "publication failed"):
            admission_execute(EVENT, gh, FakeDropbox(), publisher, lambda: 150, trust())
        self.assertEqual(gh.statuses, [])


class Checks(unittest.TestCase):
    def test_a_skipped_failed_or_other_head_required_check_is_a_failure(self):
        for bad in (check_run("Build", conclusion="skipped"), check_run("Build", conclusion="failure"),
                    check_run("Build", sha="3" * 40)):
            with self.subTest(run=bad):
                gh = FakeGitHub()
                gh.checks = [bad, check_run("Test")]
                with self.assertRaises(AdmissionError):
                    run(gh, FakeDropbox())
                self.assertEqual(gh.statuses[-1][1], "failure")

    def test_an_unfinished_required_check_is_pending_not_failure(self):
        gh = FakeGitHub()
        gh.checks = [check_run("Build", status="queued", conclusion=None), check_run("Test")]
        with self.assertRaises(AdmissionPending):
            run(gh, FakeDropbox())
        self.assertEqual(gh.statuses[-1], (HEAD, "pending", "Waiting for required check Build"))

    def test_a_missing_review_line_is_pending_and_a_duplicate_is_a_failure(self):
        gh = FakeGitHub()
        gh.pr = lambda number: dict(pr(), body="no review yet")
        with self.assertRaises(AdmissionPending):
            run(gh, FakeDropbox())
        self.assertEqual(gh.statuses[-1][1], "pending")
        gh = FakeGitHub()
        gh.pr = lambda number: dict(pr(), body="Agent-Review: " + REVIEW_REF + "\nAgent-Review: " + REVIEW_REF)
        with self.assertRaises(AdmissionError):
            run(gh, FakeDropbox())
        self.assertEqual(gh.statuses[-1][1], "failure")

    def test_no_required_checks_configured_fails_closed(self):
        gh = FakeGitHub()
        with self.assertRaisesRegex(AdmissionError, "required checks"):
            run(gh, FakeDropbox(), checks=None)
        self.assertEqual(gh.statuses[-1][1], "failure")


class Order(unittest.TestCase):
    """The new specs: the decision order is pinned with a recording fake for every step."""

    def test_the_steps_run_in_the_documented_order(self):
        calls = []
        gh, db = FakeGitHub(), FakeDropbox()
        names = ("verify_candidate", "authenticate_review", "verify_required_checks", "validate_review_scope")
        originals = {name: getattr(decide, name) for name in names}

        def recording(name):
            def step(*args):
                calls.append(name)
                return originals[name](*args) if name != "authenticate_review" else None
            return step
        patches = [patch.object(decide, name, recording(name)) for name in names]
        for each in patches:
            each.start()
            self.addCleanup(each.stop)
        admission_execute(EVENT, gh, db, FakePublisher(gh), lambda: 150, trust(), lambda *a: calls.append("extra"))
        self.assertEqual(calls, list(names) + ["extra"])

    def test_the_injected_check_runs_last_sees_the_reader_and_names_its_tip(self):
        seen, gh, db = [], FakeGitHub(), FakeDropbox()

        def gate(head, github, reader):
            seen.append((head, github is gh, reader is db, [state for _, state, _ in gh.statuses], gh.calls))
            return "a" * 40
        run(gh, db, gate)
        self.assertEqual(seen, [(HEAD, True, True, ["pending"], 2)])
        self.assertEqual(gh.statuses[-1], (HEAD, "success", SUCCESS + " (tip " + "a" * 40 + ")"))

    def test_a_raised_check_refuses_after_the_marker(self):
        for error, state in ((AdmissionError("gate refused"), "failure"), (AdmissionPending("waiting"), "pending")):
            with self.subTest(state=state):
                gh = FakeGitHub()

                def gate(head, github, dropbox):
                    raise error
                with self.assertRaises(type(error)):
                    run(gh, FakeDropbox(), gate)
                self.assertEqual([s for _, s, _ in gh.statuses], ["pending", state])

    def test_an_authentication_refusal_publishes_failure_before_any_check(self):
        gh = FakeGitHub()
        called = []
        gh.check_runs = lambda sha, page: called.append(page) or []

        def refuse(*args):
            raise AdmissionError("not signed")
        with self.assertRaisesRegex(AdmissionError, "not signed"):
            run(gh, FakeDropbox(), auth=refuse)
        self.assertEqual((called, gh.statuses[-1][1]), ([], "failure"))


if __name__ == "__main__":
    unittest.main()
