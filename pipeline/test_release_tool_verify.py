"""release_verify: the candidate check (the profile's repository and branch, the API's tip), the version check
and the published-assets check, each a Decision naming its reason; a transport failure blocks and carries the
error, and a project that declares no assets verifies its tag and nothing else. Fakes only: nothing reaches
GitHub."""
import unittest

from release_verify import (OK, Decision, check_candidate, check_published, check_version, verify_after)

SHA = "a" * 40


class FakeTransport:
    def __init__(self, identity="o/r", tip=SHA, assets=("a.bin",), fail=None):
        self.identity, self.tip, self.assets, self.fail = identity, tip, assets, fail
        self.calls = []

    def api(self, repo, branch):
        self.calls.append(("api", repo, branch))
        if self.fail:
            raise self.fail
        return self.identity, self.tip

    def release_assets(self, repo, tag):
        self.calls.append(("release_assets", repo, tag))
        if self.fail:
            raise self.fail
        return list(self.assets)


class CandidateSpec(unittest.TestCase):
    def test_the_api_tip_of_the_integration_branch_in_the_profile_s_repository_is_allowed(self):
        transport = FakeTransport()
        self.assertEqual(check_candidate("o/r", "next", SHA, transport), OK)
        self.assertEqual(transport.calls, [("api", "o/r", "next")])

    def test_any_other_commit_is_refused(self):
        decision = check_candidate("o/r", "next", "b" * 40, FakeTransport())
        self.assertEqual(decision, Decision(False, "candidate-not-tip"))

    def test_another_repository_s_identity_is_refused(self):
        decision = check_candidate("o/r", "next", SHA, FakeTransport(identity="someone/else"))
        self.assertEqual(decision, Decision(False, "repository-identity-mismatch"))

    def test_a_malformed_candidate_or_branch_is_refused_before_any_call(self):
        transport = FakeTransport()
        self.assertEqual(check_candidate("o/r", "next", "HEAD", transport).reason, "candidate-malformed")
        self.assertEqual(check_candidate("o/r", "-bad", SHA, transport).reason, "branch-invalid")
        self.assertEqual(transport.calls, [])

    def test_a_transport_failure_blocks_and_names_it(self):
        decision = check_candidate("o/r", "next", SHA, FakeTransport(fail=RuntimeError("gh: HTTP 502")))
        self.assertEqual(decision, Decision(False, "tip-unresolved: gh: HTTP 502"))


class VersionSpec(unittest.TestCase):
    def test_the_tag_matches_the_version_with_or_without_its_v(self):
        self.assertEqual(check_version("v1.2.3", "1.2.3"), OK)
        self.assertEqual(check_version("1.2.3-rc.1", "1.2.3-rc.1"), OK)

    def test_another_version_or_a_malformed_one_is_refused(self):
        self.assertEqual(check_version("v1.2.3", "1.2.4").reason, "tag-version-mismatch")
        self.assertEqual(check_version("v1.2.3", "next").reason, "computed-version-malformed")
        self.assertEqual(check_version("v1.2.3.4", "1.2.3").reason, "tag-malformed")


class PublishedSpec(unittest.TestCase):
    def test_every_declared_asset_on_the_release_is_allowed(self):
        transport = FakeTransport(assets=("a.bin", "b.tar.gz"))
        self.assertEqual(check_published("o/r", "v1.2.3", ["b.tar.gz", "a.bin"], transport), OK)
        self.assertEqual(transport.calls, [("release_assets", "o/r", "v1.2.3")])

    def test_a_missing_asset_is_named(self):
        decision = check_published("o/r", "v1.2.3", ["b.tar.gz", "c.zip"], FakeTransport(assets=("a.bin", "b.tar.gz")))
        self.assertEqual(decision, Decision(False, "asset-missing: c.zip"))

    def test_no_declared_asset_is_a_block_and_nothing_is_asked_of_the_forge(self):
        transport = FakeTransport()
        for expected in ([], (), "a.bin", [1]):
            with self.subTest(expected=expected):
                self.assertEqual(check_published("o/r", "v1.2.3", expected, transport).reason,
                                 "expected-assets-unconfigured")
        self.assertEqual(transport.calls, [])

    def test_a_transport_failure_or_a_malformed_answer_blocks(self):
        self.assertEqual(check_published("o/r", "v1.2.3", ["a"], FakeTransport(fail=RuntimeError("x"))).reason,
                         "release-unresolved: x")
        self.assertEqual(check_published("o/r", "v1.2.3", ["a"], FakeTransport(assets=[1])).reason,
                         "release-assets-malformed")


class VerifyAfterSpec(unittest.TestCase):
    def test_the_tag_is_checked_then_every_declared_asset(self):
        transport = FakeTransport(assets=("a.bin",))
        self.assertEqual(verify_after("o/r", "v1.2.3", "1.2.3", ["a.bin"], transport), OK)
        self.assertEqual(verify_after("o/r", "v1.2.4", "1.2.3", ["a.bin"], transport).reason,
                         "tag-version-mismatch")
        self.assertEqual(transport.calls, [("release_assets", "o/r", "v1.2.3")])

    def test_a_project_that_declares_no_asset_verifies_its_tag_and_asks_nothing_of_the_release(self):
        transport = FakeTransport(fail=RuntimeError("no release for this tag"))
        self.assertEqual(verify_after("o/r", "v1.2.3", "1.2.3", [], transport), OK)
        self.assertEqual(transport.calls, [])


if __name__ == "__main__":
    unittest.main()
