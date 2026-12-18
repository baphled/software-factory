"""approve.sh on the stub harness: it signs the fixture packet's plan approval with the home's virtualenv Python
and the session id the plan-review turn saved, and it refuses before the signer when that session file is missing
or empty. Nothing reaches GitHub, the real ~/.cache, a real evidence folder or a key; the signer is a stub in the
virtualenv path that records its argv and its environment.
"""
import os
import subprocess
import unittest

import test_support
from test_support import HarnessTest, write_executable

SESSION_ID = "01a217ce-07d3-738b-9863-28a360afef28"
STUB = ('#!/bin/bash\n# Stub for the signer\'s Python: records the signer\'s argv and environment, exits 0.\n'
        'NAME=python\n' + test_support.LOG + 'log "$@"\n'
        'printf \'%s\\0\' "$@" > "$STUB_STATE/signer.argv"\n'  # NUL-separated: an argument may hold a newline
        'env | sort > "$STUB_STATE/signer.env"\n'
        'pwd -P > "$STUB_STATE/signer.cwd"\n'
        'echo "signed"\n')


class ApproveTest(HarnessTest):
    def signer_argv(self):
        with open(os.path.join(self.h.state, "signer.argv"), "rb") as handle:
            return handle.read().decode().split("\0")[:-1]  # the last split is the empty tail after the final NUL

    def signer_env(self):
        with open(os.path.join(self.h.state, "signer.env")) as handle:
            return handle.read().splitlines()

    def install_stub_signer(self):
        write_executable(os.path.join(self.h.factory, "venv", "bin", "python"), STUB)

    def save_session(self, text=SESSION_ID + "\n"):
        path = os.path.join(self.h.pipeline, test_support.SLUG + "-plan-review.session")
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def test_the_signer_runs_on_the_packet_with_the_session_id_and_no_source_worktree(self):
        """(a) The signer's argv: --packet is the attempt's packet.json under the profile's records name; the
        environment holds the profile's facts but no FACTORY_SOURCE_WORKTREE: the project's commands run from the
        home's trusted-src at the integration tip, never from the delivering worktree."""
        self.install_stub_signer()
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        # exported by the caller too: whatever the environment held, the signer must not see it
        run = self.h.run("approve.sh", self.h.wt, test_support.SLUG, findings, FACTORY_SOURCE_WORKTREE="/decoy")
        self.assertEqual((run.code, run.stdout), (0, "signed\n"), run.pin())
        self.assertEqual(run.stderr, "approve: signed in signer session implementer-session-0001\n", run.pin())
        argv = self.signer_argv()
        packet = os.path.join(self.h.attempt, "packet.json")
        self.assertEqual([argv[0], argv[argv.index("--packet") + 1], argv[argv.index("--reviewer-session") + 1],
                          argv[argv.index("--verdict") + 1], argv[argv.index("--findings") + 1],
                          argv[argv.index("--delivered-commit") + 1], argv[argv.index("plan-approval")]],
                         [os.path.join(self.h.tool, "signers", "attest.py"), packet, SESSION_ID, "ACCEPT",
                          findings, "", "plan-approval"])
        env = self.signer_env()
        self.assertFalse([line for line in env if line.startswith("FACTORY_SOURCE_WORKTREE=")],
                         "FACTORY_SOURCE_WORKTREE reached the signer")
        self.assertTrue([line for line in env if line.startswith("FACTORY_HOME=")], "the profile did not load")

    def test_the_signer_runs_in_the_worktree_when_the_caller_is_in_another_repository(self):
        """(a) The signer finds the project from the working folder's repository (runner/common.py): called from
        another git repository, approve.sh still runs it in the worktree, and a relative FINDINGS is resolved against
        the caller's folder before that."""
        self.install_stub_signer()
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        other = os.path.join(self.h.home, "other-repo")  # beside the fixture: a second repository
        os.makedirs(other)
        subprocess.check_call(["git", "init", "-q"], cwd=other, env=self.h.env())
        os.symlink(findings, os.path.join(other, "findings.json"))  # relative to the caller's folder
        try:
            done = subprocess.run([os.path.join(self.h.pipeline, "approve.sh"), self.h.wt, test_support.SLUG,
                                   "findings.json"], cwd=other, env=self.h.env(), capture_output=True, text=True)
        finally:
            os.remove(os.path.join(other, "findings.json"))
        argv = self.signer_argv()
        with open(os.path.join(self.h.state, "signer.cwd")) as handle:
            folder = handle.read().strip()
        self.assertEqual((done.returncode, done.stdout, argv[argv.index("--findings") + 1], os.path.realpath(folder)),
                         (0, "signed\n", os.path.join(other, "findings.json"), os.path.realpath(self.h.wt)), done.stderr)

    def test_a_slug_that_could_leave_its_folders_is_a_usage_error(self):
        """(b) A slug names one delivery: with a slash or a dot-dot it would read a session file or a packet outside
        the work folder and the attempts folder, so it is refused before anything is read."""
        outside = os.path.join(self.h.pipeline, os.pardir, "outside-plan-review.session")
        with open(outside, "w") as handle:
            handle.write("leaked-session-from-outside")
        self.addCleanup(os.remove, outside)
        self.install_stub_signer()
        for slug in ("../outside", "a/b", "-bad", "", "."):
            with self.subTest(slug=slug):
                run = self.h.run("approve.sh", self.h.wt, slug, os.path.join(self.h.attempt, "findings.json"))
                self.assertEqual((run.code, "slug" in run.stderr), (2, True), run.pin())
        self.assertFalse(os.path.exists(os.path.join(self.h.state, "signer.argv")), "the signer ran")

    def test_a_session_file_holding_no_session_id_is_refused_before_the_signer(self):
        self.install_stub_signer()
        for text in ("\n", "not-a-session-id\n", SESSION_ID + "\n" + SESSION_ID + "\n"):
            with self.subTest(text=text):
                self.save_session(text)
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG, os.path.join(self.h.attempt, "findings.json"))
                self.assertEqual((run.code, run.stdout), (1, ""), run.pin())
                self.assertIn("--slug " + test_support.SLUG + " --role plan-review", run.stderr)

    def test_no_signer_session_refuses_before_the_signer(self):
        """AS8: approve.sh runs in a signer turn, whose session id is PI_SESSION_ID; without it nothing is signed and
        the fix is named (pi-review.sh --turn --role sign factory-signer)."""
        self.install_stub_signer()
        self.save_session()
        for value in ("",):
            with self.subTest(value=value):
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG,
                                 os.path.join(self.h.attempt, "findings.json"), PI_SESSION_ID=value)
                self.assertEqual((run.code, run.stdout), (1, ""), run.pin())
                self.assertIn("--role sign factory-signer", run.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.h.state, "signer.argv")), "the signer ran")

    def test_a_missing_session_file_refuses_before_the_signer(self):
        """(b) No session id, nothing signed: the fix is named (run the plan-review turn) and the signer never
        runs. An empty file is the same refusal."""
        self.install_stub_signer()
        for session in (None, ""):
            with self.subTest(session=session):
                if session is not None:
                    self.save_session(session)
                argv = os.path.join(self.h.state, "signer.argv")
                if os.path.exists(argv):
                    os.remove(argv)
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG,
                                 os.path.join(self.h.attempt, "findings.json"))
                session_file = os.path.join(self.h.pipeline, test_support.SLUG + "-plan-review.session")
                self.assertEqual(run.code, 1, run.pin())
                self.assertIn("no plan-review session id in %s" % run.normalised(session_file), run.stderr)
                self.assertIn("plan-review turn", run.stderr)
                self.assertEqual([line for line in run.trace if line.startswith("python ")], [], run.pin())
                self.assertFalse(os.path.exists(argv), "the signer ran")
                self.assertEqual(sorted(os.listdir(os.path.join(self.h.attempt))),
                                 ["body.md", "findings.json", "packet.json"], run.pin())


if __name__ == "__main__":
    unittest.main()
