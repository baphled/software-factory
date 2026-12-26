"""A queue re-attest of a clean rebase is signed with no turn: the queue's real writer (`merge_queue.run`) feeds the
real signer with the entry, the three Pi sessions are as the re-attest finds them and git proves the reviewed head."""
import argparse
from io import StringIO
from json import dumps
import os
import tempfile
import unittest
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402  (the signer fixture; skips this spec without trusted-src)
import test_record_pins as pins  # noqa: E402
import test_rebase_reproof as reproof  # noqa: E402
import attest  # noqa: E402
import merge_queue as mq  # noqa: E402
import session_observation as so  # noqa: E402

ENTRY, PR = "queue-entry.json", pins.PR_NUMBER
SIDS = dict(verifier=pins.VERIFIER, implementer=pins.IMPLEMENTER, signer=pins.REVIEW_SIGNER)
QUEUE = dict(target="next", depth=0, timeout=60, qualification="absent")  # one entry: no qualification record
PROOF = "git proves {head} the clean rebase of reviewed head {reviewed}"  # what the proof leaves in the evidence


class QueueReattestTest(pins.PinFixture, unittest.TestCase):
    def setUp(self):  # the pins' fixed inputs, then the proof's graph in a repository, changed into as attest.sh does
        super().setUp()
        self.enterContext(mock.patch.dict(so.DEFAULT_STORES, {"pi": self.sessions}))  # by absolute path: build chdirs
        self.enterContext(mock.patch.dict(QUEUE, attempts=self.attempts))
        self.enterContext(mock.patch("sys.stdout", new_callable=StringIO))  # the records' "wrote" lines
        self.review_out, self.receipt_out = [os.path.join(self.attempt, n) for n in ("review", "receipt")]
        self.build()

    def build(self, **flags):  # the proof's graph in a fresh repository (the moved base in another hunk: the flag)
        self.repo = tempfile.mkdtemp(dir=self.tmp)
        self.rebase = reproof.rebase_graph(self.repo, **flags)
        os.chdir(self.repo)

    def lacking(self, role, *terms):  # the observation's refusal: ROLE's session transcript does not reference TERMS
        return "{0} session {1} transcript does not reference candidate terms {2}".format(role, SIDS[role], [*terms])

    def found(self, **names):
        """The sessions as the re-attest finds them: the reviewer's names the new head and the PR, the implementer's the
        reviewed head, the signer turn's the reviewed head and the PR (the running turn); NAMES: the new head too."""
        g = self.rebase
        said = {role: g.head if names.get(role, role == "verifier") else g.reviewed for role in SIDS}
        for role, agent, text in (("verifier", "factory-reviewer", "Confirm head %s of PR %d"),
                                  ("implementer", "Senior-Engineer", "Shipped head %s, PR %d"),
                                  ("signer", "factory-signer", "Sign head %s of PR %d")):
            spec.write_session(self.sessions, SIDS[role], agent, [text % (said[role], PR)])
        os.environ["PI_SESSION_ID"] = pins.REVIEW_SIGNER

    def queue(self, *argv, event=None):  # one of merge_queue.run's own commands over this fixture's queue: exit 0
        self.assertEqual(mq.run(list(argv), QUEUE, out=StringIO(), now=lambda: 100, stdin=StringIO(dumps(event))), 0)

    def queued(self, rebased=True):  # the queue's real writer: enqueue, an observe event moving the tip, then a rebase
        g, enqueue = self.rebase, ["enqueue", "--attempt", spec.ATTEMPT, "--pr", str(PR)]
        self.queue(*enqueue, "--head", g.reviewed, "--base", g.reviewed_parent)
        if rebased:  # else the entry stays queued: not re-attesting
            self.queue("step", event={"kind": "observe", "tip": g.base, "now": 100})
            self.queue("step", event={"kind": "rebased", "pr": PR, "head": g.head, "exit": 0})

    def review(self, **changes):  # `attest.py review` as attest.sh runs it for the rebased head, over CHANGES
        g = self.rebase
        options = dict(metadata_ref=pins.METADATA_REF, head_sha=g.head, base_sha=g.base, pr_number=str(PR),
                       reviewer_session=pins.VERIFIER, implementer_session=pins.IMPLEMENTER, findings=self.findings,
                       summary=pins.SUMMARY, oracle_evidence=pins.ORACLE_EVIDENCE, execution_ref=pins.EXECUTION_REF,
                       ttl=3600, out=self.review_out)
        return attest.cmd_review(argparse.Namespace(**dict(options, **changes)))

    def refuses(self, run, error, text, git_calls=0, stand_in=None):
        """RUN refuses with TEXT, after GIT_CALLS git calls (STAND_IN for git), before the key, and writes nothing."""
        before = sorted(os.listdir(self.attempt))
        git = mock.patch.object(attest.common.profile, "git", **(stand_in or dict(wraps=attest.common.profile.git)))
        key = mock.patch.object(attest, "ed25519_sign", side_effect=AssertionError("the key was read"))
        with git as run_git, key, self.assertRaises(error) as raised:
            run()
        self.assertIn(text, str(raised.exception))
        self.assertEqual((run_git.call_count, sorted(os.listdir(self.attempt))), (git_calls, before))

    def test_a_clean_queue_rebase_is_signed_with_no_turn(self):
        """Both records signed for the rebased head over the sessions as they are; the evidence names the re-proof."""
        g = self.rebase
        self.queued()
        self.found()
        execution = lambda: attest.cmd_execution(argparse.Namespace(review_file=self.review_out, out=self.receipt_out))
        self.assertEqual((self.review(), execution()), (0, 0))
        review, receipt = spec.read_json(self.review_out), spec.read_json(self.receipt_out)
        spec.verify_signature(review, self.review_public)
        spec.verify_signature(receipt, self.execution_public)
        self.assertEqual((review["head_sha"], review["base_sha"]), (g.head, g.base))
        evidence = review["implementer"]["identity_evidence"]
        self.assertIn("transcript references %s;" % g.reviewed, evidence)
        self.assertTrue(evidence.endswith(PROOF.format(head=g.head, reviewed=g.reviewed)), evidence)
        # Then attest.sh's enqueue leaves the entry without `new`: the receipt refuses as today; both records stand.
        raw = spec.read_bytes(self.review_out), spec.read_bytes(self.receipt_out)
        self.queue("enqueue", "--attempt", spec.ATTEMPT, "--pr", str(PR), "--head", g.head, "--base", g.base)
        self.refuses(execution, ValueError, self.lacking("implementer", g.head))
        self.assertEqual((spec.read_bytes(self.review_out), spec.read_bytes(self.receipt_out)), raw)

    def test_without_an_entry_asking_for_the_proof_every_refusal_is_todays_before_git_and_the_key(self):
        """No entry, a queued entry or another new head: today's refusal, git never run. With a clean entry a reviewer
        lacking the new head is refused first, and one session as both roles at the sessions check, before the signer
        check (no PI_SESSION_ID) and the key."""
        g, entry = self.rebase, os.path.join(self.attempt, ENTRY)
        self.found()
        self.refuses(self.review, ValueError, self.lacking("implementer", g.head))  # no queue-entry.json
        self.queued(rebased=False)
        self.refuses(self.review, ValueError, self.lacking("implementer", g.head))  # queued: not re-attesting
        self.found(verifier=False)
        self.queued()
        self.refuses(self.review, ValueError, self.lacking("verifier", g.head))  # the reviewer first, clean entry
        self.found()
        os.environ.pop("PI_SESSION_ID")
        self.refuses(lambda: self.review(implementer_session=pins.VERIFIER), SystemExit,
                     "reviewer and implementer sessions must differ")  # at the sessions check: before the signer's
        self.found()
        spec.write(entry, dumps(dict(spec.read_json(entry), new="0" * 40)))
        self.refuses(self.review, ValueError, self.lacking("implementer", g.head))  # another new head

    def test_git_that_cannot_run_or_a_base_that_changed_the_delivery_file_is_refused_by_the_proof(self):
        """git that cannot run is named at its first call; a base that changed the delivery file in another hunk (the
        same patch-id, another raw diff) as the changes differing, after the proof's five calls. Before the key."""
        self.build(base_touches_delivery=True)
        self.queued()
        self.found()
        self.refuses(self.review, SystemExit, "not a clean rebase: git cannot run", git_calls=1,
                     stand_in=dict(side_effect=FileNotFoundError("git")))
        self.refuses(self.review, SystemExit, "not a clean rebase: the changes differ", git_calls=5)

    def test_the_signer_turn_is_checked_after_the_implementer_and_the_proof(self):
        """An implementer naming the new head signs as today (no clause, git never run), and a signer turn naming only
        the reviewed head is then refused as today. One that needed the proof: a signer turn naming the new head alone
        signs; naming neither head is refused with today's text, after the proof's five calls, before the key."""
        g = self.rebase
        self.queued()
        self.found(implementer=True, signer=True)
        with mock.patch.object(attest.common.profile, "git", wraps=attest.common.profile.git) as git:
            self.assertEqual(self.review(), 0)
        git.assert_not_called()
        self.assertNotIn("git proves", spec.read_json(self.review_out)["implementer"]["identity_evidence"])
        self.found(implementer=True)
        self.refuses(self.review, SystemExit, self.lacking("signer", g.head))
        self.found(signer=True)
        self.assertEqual(self.review(), 0)
        self.assertTrue(spec.read_json(self.review_out)["implementer"]["identity_evidence"].endswith(
            PROOF.format(head=g.head, reviewed=g.reviewed)))
        spec.write_session(self.sessions, pins.REVIEW_SIGNER, "factory-signer", ["Sign PR %d" % PR])
        self.refuses(self.review, SystemExit, self.lacking("signer", g.head), git_calls=5)
