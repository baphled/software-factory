"""One scan of one project, with fakes: publishing once, the failed fetch, the tip-only reads, the per-PR token and the pin."""
import contextlib
import io
import os
import stat
import unittest
from pathlib import Path

from runner.admission.metadata import AdmissionPending
from runner.admission.reconcile.config import ReconcileError
from runner.admission.scan import ClockSkew, reason, scan
from runner.admission.publish import PublishedRecords
from runner.admission.service.fakes import DIGEST, HEAD, OTHER_HEAD, POLICY, PROFILE, TIP, FakeDeps, project, scratch, write_pin

OTHER = "d" * 64


class Scan(unittest.TestCase):
    def setUp(self):
        self.folder, self.published = scratch(self), PublishedRecords()
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def run_scan(self, deps, **kwargs):
        return scan(project(self.folder, **kwargs), self.published, deps)

    def test_a_head_that_is_not_admitted_is_published_once_across_ten_scans(self):
        deps = FakeDeps()
        for _ in range(10):
            self.run_scan(deps)
        self.assertEqual([post[3] for post in deps.posts], ["pending", "failure"])

    def test_the_gate_is_given_the_projects_own_folder(self):
        deps = FakeDeps()
        self.run_scan(deps)
        self.assertEqual(deps.gate_homes, [self.folder])

    def test_a_failed_mirror_fetch_publishes_nothing_and_mints_nothing(self):
        deps = FakeDeps()
        deps.fail_fetch = True
        with self.assertRaises(AdmissionPending):
            self.run_scan(deps)
        self.assertEqual((deps.posts, deps.minted, deps.decided), ([], [], []))

    def test_every_read_of_the_tip_names_its_commit_id(self):
        deps = FakeDeps()
        self.run_scan(deps)
        self.assertEqual(deps.reads, [(TIP, ("factory.toml",)), (TIP, ("admission-policy.json",))])

    def test_a_clock_skew_over_sixty_seconds_publishes_nothing(self):
        deps = FakeDeps()
        deps.reader.offset = 61.0
        with self.assertRaises(ClockSkew):
            self.run_scan(deps)
        self.assertEqual((deps.posts, deps.minted), ([], []))

    def test_the_result_carries_the_quota_the_skew_and_both_hashes(self):
        result = self.run_scan(FakeDeps())
        self.assertEqual((result.remaining, result.skew, result.tip, result.policy_sha256), (4999, 0.0, TIP, DIGEST))

    def test_a_tip_profile_for_another_repository_is_refused(self):
        deps = FakeDeps()
        deps.files["factory.toml"] = PROFILE.replace(b"example/project", b"example/other")
        with self.assertRaisesRegex(Exception, "another repository"):
            self.run_scan(deps)


class Reason(unittest.TestCase):
    def test_a_reconcile_error_names_its_message_which_never_holds_a_secret(self):
        self.assertEqual(reason(ReconcileError("the policy file names no evidence_type")),
                         "policy refused: the policy file names no evidence_type")

    def test_any_other_exception_is_named_by_its_type_only(self):
        self.assertEqual(reason(KeyError("secret")), "internal admission error: KeyError")


class Token(unittest.TestCase):
    def setUp(self):
        self.folder, self.published = scratch(self), PublishedRecords()
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_each_token_is_minted_for_the_projects_own_repository_and_revoked(self):
        deps = FakeDeps(heads=(HEAD, OTHER_HEAD))
        scan(project(self.folder), self.published, deps)
        self.assertEqual((deps.minted, deps.closed), ([("example/project", 7)] * 2, 2))
        self.assertEqual({post[0] for post in deps.posts}, {"example/project"})

    def test_an_interrupt_revokes_the_token_and_propagates(self):
        deps = FakeDeps()
        deps.execute = lambda *args: (_ for _ in ()).throw(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            scan(project(self.folder), self.published, deps)
        self.assertEqual((deps.closed, [post[3] for post in deps.posts]), (1, ["failure"]))


class PolicyPin(unittest.TestCase):
    def setUp(self):
        self.folder, self.published = scratch(self), PublishedRecords()
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.deps = FakeDeps(heads=(HEAD, OTHER_HEAD), policy=POLICY.replace(b"policy", b"loosened"), admit=True)
        self.tip_hash = __import__("hashlib").sha256(self.deps.files["admission-policy.json"]).hexdigest()

    def test_a_tip_policy_with_another_hash_decides_nothing_and_names_both_hashes(self):
        result = scan(project(self.folder), self.published, self.deps)
        self.assertEqual(result.unacknowledged, {"pinned": DIGEST, "tip": self.tip_hash})
        self.assertEqual({post[3] for post in self.deps.posts}, {"pending"})
        self.assertTrue(all(DIGEST in post[4] and self.tip_hash in post[4] for post in self.deps.posts))
        self.assertEqual((self.deps.decided, self.deps.gated), ([], []))

    def test_after_the_pin_is_rewritten_to_the_tips_hash_the_next_scan_decides(self):
        held = project(self.folder)
        scan(held, self.published, self.deps)
        write_pin(held.config_path, self.tip_hash)
        result = scan(held, self.published, self.deps)
        self.assertIsNone(result.unacknowledged)
        self.assertEqual((self.deps.decided, self.deps.gated), ([HEAD, OTHER_HEAD], [self.deps.files["admission-policy.json"]]))
        self.assertEqual(self.deps.posts[-1][3], "success")

    def test_the_gate_reads_a_private_copy_of_the_verified_bytes(self):
        scan(project(self.folder, pin=self.tip_hash), self.published, self.deps)
        mode = os.stat(os.path.join(self.folder, "state", "policy", "reconcile.json")).st_mode
        self.assertEqual(stat.S_IMODE(mode), 0o600)

    def test_a_tip_that_moved_during_the_scan_leaves_the_head_pending(self):
        self.deps.gate_tip = "e" * 40
        scan(project(self.folder, pin=self.tip_hash), self.published, self.deps)
        self.assertNotIn("success", {post[3] for post in self.deps.posts})
        self.assertEqual(self.deps.posts[-1][3], "pending")

    def test_a_missing_pin_fails_closed(self):
        write_pin(project(self.folder).config_path, "not a digest")
        with self.assertRaisesRegex(Exception, "policy_sha256"):
            scan(project(self.folder, pin="not a digest"), self.published, self.deps)
        self.assertEqual(self.deps.posts, [])

    def test_a_policy_for_another_repository_or_branch_fails_closed(self):
        self.deps.files["admission-policy.json"] = b'{"repo": "example/other", "integration_branch": "next"}'
        self.deps.files["admission-policy.json"] += b"\n"
        digest = __import__("hashlib").sha256(self.deps.files["admission-policy.json"]).hexdigest()
        with self.assertRaisesRegex(Exception, "another repository or branch"):
            scan(project(self.folder, pin=digest), self.published, self.deps)


class DepsGateTest(unittest.TestCase):
    def test_the_gate_caches_under_the_project_home_whatever_the_profile_names(self):
        from unittest import mock
        from runner.admission.scan import Deps
        values = {"admission": {"gate_cache": "/nonexistent/readonly"}, "repository": {"slug": "example/x"}}
        with mock.patch("runner.admission.reconcile.runner.gate") as built:
            Deps().gate("rules", values, "/policy", "/service/projects/x")
        self.assertEqual(built.call_args.args, ("rules", values, "/policy", os.path.join("/service/projects/x", "gate-cache")))
        self.assertEqual(built.call_args.kwargs, {"fallback": "/nonexistent/readonly"})  # read-only: the hooks' folder
