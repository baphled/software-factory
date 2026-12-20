"""Behavioural specs for release_transport: the exact gh calls, JSON parsing, the stdin PUT body, and the two
answers of a forge that cannot protect a branch (ported from the first project's release tool, with the
protection-unavailable answers added).

A fake runner records every gh argument list and the stdin it was given, and replays canned JSON. The specs pin
the endpoints the release tool uses and prove the protection PUT sends its body on stdin, never on the command
line, so a secret or a large body never reaches the process arguments. The real runner is exercised with a stub
gh on PATH: its stderr is what classifies a 403 or a 404 of the protection API. Nothing reaches GitHub."""
import json
import os
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from release_transport import (ProtectionUnavailable, Transport, TransportError, gh_runner, unavailable_reason)

UPGRADE = "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"
NOT_PROTECTED = "gh: Branch not protected (HTTP 404)"


class FakeRun:
    """Records (args, stdin) calls and replays canned stdout keyed by a substring of the arguments."""

    def __init__(self, replies, fail=None):
        self.replies = replies
        self.fail = fail or set()
        self.calls = []

    def __call__(self, args, stdin=None):
        self.calls.append((args, stdin))
        text = " ".join(args)
        for needle in self.fail:
            if needle in text:
                raise TransportError("gh failed on " + needle)
        for needle, body in self.replies.items():
            if needle in text:
                return body
        return "{}"


class ApiSpec(unittest.TestCase):
    def test_api_returns_the_full_name_and_branch_sha(self):
        run = FakeRun({"repos/o/r/branches/next": json.dumps({"commit": {"sha": "deadbeef"}}),
                       "repos/o/r": json.dumps({"full_name": "o/r"})})
        self.assertEqual(Transport(run).api("o/r", "next"), ("o/r", "deadbeef"))

    def test_release_assets_lists_the_asset_names(self):
        run = FakeRun({"releases/tags/v1.2.3": json.dumps({"assets": [{"name": "a"}, {"name": "b"}]})})
        self.assertEqual(Transport(run).release_assets("o/r", "v1.2.3"), ["a", "b"])

    def test_release_without_assets_is_an_empty_list(self):
        run = FakeRun({"releases/tags/v1.2.3": json.dumps({})})
        self.assertEqual(Transport(run).release_assets("o/r", "v1.2.3"), [])


class ProtectionSpec(unittest.TestCase):
    def test_get_protection_hits_the_protection_endpoint(self):
        run = FakeRun({"protection": json.dumps({"enforce_admins": {"enabled": True}})})
        body = Transport(run).get_protection("o/r", "main")
        self.assertEqual(body, {"enforce_admins": {"enabled": True}})
        self.assertEqual(run.calls[0][0], ["api", "repos/o/r/branches/main/protection"])

    def test_put_protection_sends_the_body_on_stdin_not_argv(self):
        run = FakeRun({})
        Transport(run).put_protection("o/r", "main", {"enforce_admins": False})
        args, stdin = run.calls[0]
        self.assertEqual(args, ["api", "--method", "PUT", "repos/o/r/branches/main/protection", "--input", "-"])
        self.assertEqual(json.loads(stdin), {"enforce_admins": False})
        self.assertNotIn("enforce_admins", " ".join(args))


class UnavailableSpec(unittest.TestCase):
    """A branch the forge cannot protect is reported, with the reason, as its own error; nothing else is."""

    def _transport(self, stderr):
        def run(args, stdin=None):
            raise TransportError("gh " + " ".join(args) + ": " + stderr, stderr)
        return Transport(run)

    def test_a_404_not_protected_is_protection_unavailable_naming_the_branch_and_the_reason(self):
        with self.assertRaises(ProtectionUnavailable) as caught:
            self._transport(NOT_PROTECTED).get_protection("o/r", "main")
        self.assertEqual(str(caught.exception), "main: the forge answers 404: the branch is not protected")
        self.assertIsInstance(caught.exception, TransportError)  # the callers' one catch

    def test_a_403_upgrade_to_pro_is_protection_unavailable(self):
        with self.assertRaises(ProtectionUnavailable) as caught:
            self._transport(UPGRADE).get_protection("o/r", "next")
        self.assertEqual(str(caught.exception),
                         "next: the forge answers 403: upgrade to GitHub Pro or make the repository public")

    def test_any_other_failure_is_raised_as_it_was(self):
        for stderr in ("gh: Bad credentials (HTTP 401)", "gh: Not Found (HTTP 404)", "gh: HTTP 500"):
            with self.subTest(stderr=stderr), self.assertRaises(TransportError) as caught:
                self._transport(stderr).get_protection("o/r", "main")
            self.assertNotIsInstance(caught.exception, ProtectionUnavailable)

    def test_the_reason_is_read_from_gh_s_stderr_or_the_message_of_a_fake(self):
        self.assertEqual(unavailable_reason(TransportError("x", UPGRADE)),
                         "the forge answers 403: upgrade to GitHub Pro or make the repository public")
        self.assertEqual(unavailable_reason(TransportError("gh: Branch not protected (HTTP 404)")),
                         "the forge answers 404: the branch is not protected")
        self.assertEqual(unavailable_reason(TransportError("gh: HTTP 500")), "")


class StatusAndRunsSpec(unittest.TestCase):
    def test_combined_status_is_returned(self):
        run = FakeRun({"commits/sha1/status": json.dumps({"state": "success", "statuses": []})})
        self.assertEqual(Transport(run).combined_status("o/r", "sha1")["state"], "success")

    def test_check_runs_are_unwrapped(self):
        run = FakeRun({"check-runs": json.dumps({"check_runs": [{"name": "Build", "conclusion": "success"}]})})
        self.assertEqual(Transport(run).check_runs("o/r", "sha1"), [{"name": "Build", "conclusion": "success"}])

    def test_release_runs_are_filtered_from_workflow_runs(self):
        run = FakeRun({"actions/runs": json.dumps({"workflow_runs": [{"name": "Release", "status": "completed"}]})})
        self.assertEqual(Transport(run).release_runs("o/r", "sha1"), [{"name": "Release", "status": "completed"}])

    def test_a_null_list_is_no_check_runs_and_no_runs(self):
        run = FakeRun({"check-runs": json.dumps({"check_runs": None}), "actions/runs": json.dumps({"workflow_runs": None})})
        self.assertEqual(Transport(run).check_runs("o/r", "sha1"), [])
        self.assertEqual(Transport(run).release_runs("o/r", "sha1"), [])

    def test_tag_sha_reads_the_tag_ref_object(self):
        run = FakeRun({"git/ref/tags/v1.2.3": json.dumps({"object": {"sha": "tagsha"}})})
        self.assertEqual(Transport(run).tag_sha("o/r", "v1.2.3"), "tagsha")


class RerunSpec(unittest.TestCase):
    def test_rerun_failed_reruns_only_the_failed_jobs_of_a_numeric_run(self):
        run = FakeRun({})
        Transport(run).rerun_failed("o/r", "77")
        self.assertEqual(run.calls, [(["run", "rerun", "77", "--failed", "--repo", "o/r"], None)])

    def test_a_run_id_that_is_not_digits_never_reaches_gh(self):
        for bad in ("7; rm", "--web", "", "1.5", 7):
            with self.subTest(bad=bad):
                run = FakeRun({})
                with self.assertRaises(TransportError):
                    Transport(run).rerun_failed("o/r", bad)
                self.assertEqual(run.calls, [])


class FailureSpec(unittest.TestCase):
    def test_a_gh_failure_is_raised(self):
        run = FakeRun({}, fail={"repos/o/r"})
        with self.assertRaises(TransportError):
            Transport(run).api("o/r", "next")

    def test_non_json_output_is_raised(self):
        run = FakeRun({"repos/o/r": "not json"})
        with self.assertRaises(TransportError):
            Transport(run).api("o/r", "next")

    def test_json_that_is_not_an_object_is_raised_not_a_traceback(self):
        run = FakeRun({"check-runs": "0", "branches/main/protection": "[]", "repos/o/r": '"x"'})
        for call in (lambda: Transport(run).check_runs("o/r", "sha1"),
                     lambda: Transport(run).get_protection("o/r", "main"),
                     lambda: Transport(run).api("o/r", "next")):
            with self.subTest(), self.assertRaises(TransportError) as caught:
                call()
            self.assertIn("no JSON object", str(caught.exception))


class RunnerSpec(unittest.TestCase):
    """The real runner, with a stub gh first on PATH: what it prints on a failed call classifies the failure."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", self.tmp]))
        self.gh = os.path.join(self.tmp, "gh")

    def stub(self, body, exit_code=0):
        """A stub gh first on PATH, and a HOME without a gh login or a token in the environment: were the stub not
        reached, the real gh could not reach GitHub either."""
        with open(self.gh, "w") as handle:
            handle.write("#!/bin/bash\nprintf '%%s' '%s'\nprintf '%%s\\n' '%s' >&2\nexit %d\n"
                         % (body["stdout"], body["stderr"], exit_code))
        os.chmod(self.gh, os.stat(self.gh).st_mode | stat.S_IXUSR)
        return mock.patch.dict(os.environ, {"PATH": self.tmp + os.pathsep + os.environ["PATH"],
                                             "HOME": self.tmp, "GH_TOKEN": "", "GITHUB_TOKEN": ""})

    def test_a_successful_call_returns_stdout_and_the_body_never_reaches_argv(self):
        with self.stub({"stdout": '{"ok": true}', "stderr": ""}):
            self.assertEqual(gh_runner()(["api", "repos/o/r"], stdin='{"a": 1}'), '{"ok": true}')

    def test_the_404_of_an_unprotected_branch_carries_gh_s_stderr(self):
        with self.stub({"stdout": '{"message": "Branch not protected", "status": "404"}', "stderr": NOT_PROTECTED},
                       1), self.assertRaises(TransportError) as caught:
            gh_runner()(["api", "repos/o/r/branches/main/protection"])
        self.assertEqual(caught.exception.stderr, NOT_PROTECTED + "\n")
        with self.stub({"stdout": '{"message": "Branch not protected", "status": "404"}', "stderr": NOT_PROTECTED},
                       1), self.assertRaises(ProtectionUnavailable):
            Transport(gh_runner()).get_protection("o/r", "main")

    def test_the_403_of_a_free_private_plan_is_unavailable_too(self):
        with self.stub({"stdout": '{"status": "403"}', "stderr": UPGRADE}, 1), \
                self.assertRaises(ProtectionUnavailable):
            Transport(gh_runner()).get_protection("o/r", "next")


if __name__ == "__main__":
    unittest.main()
