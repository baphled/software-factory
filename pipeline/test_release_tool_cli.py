"""Behavioural specs for release_cli: the release assets, the Release-workflow wait, the dry run, the restore
from a record and the exit codes (ported from the first project's release tool; the profile replaces the
project's own configuration, the dry run prints what would be merged and pushed, and a forge that cannot protect
a branch is new here; so is a protection that holds nothing to lift, this repository's own main's shape, which the
dry run names and the release reads back without a put; and so is a pending record of a release that did not end,
which refuses a release and a dry run alike).

The wait is driven with an injected sleep and clock and a fake transport that returns pending then completed
runs, so the polling, the failure conclusion and the timeout are all exercised without real time or signals.
Dry-run runs the prepare checks over a real temporary record directory and writes the lift payload without
touching protection. ``main`` is driven with ``build_context`` replaced by a context over fakes, so nothing
reaches GitHub, a real home or a real evidence folder."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import profile
import release_cli as cli
import release_cut as rc
import release_git as rgit
import release_protection as prot
import release_record as rec
from release_record import AFTER, BACKUP, SEAL, UNAVAILABLE, read_json
from release_transport import ProtectionUnavailable, TransportError
from test_profile_home import Project
from test_release_tool_cut import CANDIDATE, UPGRADE, FakeGit, FakeTransport, _backup, context
from test_release_tool_forge import LIGHT

TIP = "a" * 40
MESSAGE = "Merge branch 'next' into main for release"
NOTHING_TO_LIFT = ("protection on main holds nothing to lift (no review rule, admins not enforced): "
                   "nothing would be put; it would be read back after the release")


class ResolveSpec(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def releaserc(self, plugins):
        with open(os.path.join(self.tmp, ".releaserc.json"), "w", encoding="utf-8") as handle:
            json.dump({"plugins": plugins}, handle)

    def test_expected_assets_are_the_github_plugin_basenames(self):
        self.releaserc([["@semantic-release/github",
                         {"assets": [{"path": "release-assets/tool-linux-amd64"},
                                     {"path": "release-assets/tool-windows-amd64.exe"}, "notes.md"]}]])
        self.assertEqual(cli.expected_assets(self.tmp),
                         ["tool-linux-amd64", "tool-windows-amd64.exe", "notes.md"])

    def test_no_github_plugin_no_assets_or_no_file_means_nothing_is_expected(self):
        self.releaserc([["@semantic-release/github", {}], ["@semantic-release/git", {}]])
        self.assertEqual(cli.expected_assets(self.tmp), [])
        self.releaserc(["@semantic-release/npm"])
        self.assertEqual(cli.expected_assets(self.tmp), [])
        os.remove(os.path.join(self.tmp, ".releaserc.json"))
        self.assertEqual(cli.expected_assets(self.tmp), [])

    def test_a_file_that_cannot_be_read_is_a_release_error_naming_it(self):
        self.releaserc([["@semantic-release/github", {"assets": [{"path": 3}]}]])
        with self.assertRaises(rc.ReleaseError) as caught:
            cli.expected_assets(self.tmp)
        self.assertIn(".releaserc.json cannot be read", str(caught.exception))
        with open(os.path.join(self.tmp, ".releaserc.json"), "w") as handle:
            handle.write("{not json")
        with self.assertRaises(rc.ReleaseError):
            cli.expected_assets(self.tmp)


class _Clock:
    """A clock that advances by a fixed step every time it is read."""

    def __init__(self, step=15):
        self.at = datetime(2026, 11, 30, 18, 0, 0, tzinfo=timezone.utc)
        self.step = timedelta(seconds=step)

    def __call__(self):
        now = self.at
        self.at += self.step
        return now


class _Ctx:
    def __init__(self, runs, clock):
        self.repo = "o/r"
        self.transport = type("T", (), {"release_runs": lambda s, repo, sha: runs.pop(0) if runs else []})()
        self.now = clock


class WaitSpec(unittest.TestCase):
    def test_it_returns_on_a_completed_successful_run(self):
        runs = [[{"name": "Release", "status": "in_progress"}],
                [{"name": "Release", "status": "completed", "conclusion": "success"}]]
        slept = []
        self.assertEqual(cli.wait_for_release(_Ctx(runs, _Clock()), "sha", slept.append, interval=5, timeout=600),
                         "success")
        self.assertEqual(slept, [5])

    def test_the_workflow_name_is_matched_without_regard_to_case(self):
        """This repository's own workflow is named `release`; a first release waited the full timeout for `Release`."""
        runs = [[{"name": "ci", "status": "completed", "conclusion": "failure"},
                 {"name": "release", "status": "completed", "conclusion": "success"}]]
        self.assertEqual(cli.wait_for_release(_Ctx(runs, _Clock()), "sha", lambda s: None, interval=5, timeout=600),
                         "success")

    def test_a_failed_conclusion_raises(self):
        runs = [[{"name": "Release", "status": "completed", "conclusion": "failure"}]]
        with self.assertRaises(rc.ReleaseError):
            cli.wait_for_release(_Ctx(runs, _Clock()), "sha", lambda s: None, interval=5, timeout=600)

    def test_a_timeout_raises(self):
        with self.assertRaises(rc.ReleaseError):
            cli.wait_for_release(_Ctx([], _Clock(step=400)), "sha", lambda s: None, interval=5, timeout=600)


class DryRunSpec(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.attempts = os.path.join(self.tmp, "attempts")
        os.makedirs(self.attempts)

    def _ctx(self, transport=None, git=None):
        return context(transport or FakeTransport(), git or FakeGit(), self.attempts)

    def _dry(self, ctx, candidate=CANDIDATE):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            final = cli.dry_run(ctx, candidate)
        return final, out.getvalue().splitlines()

    def test_dry_run_validates_and_writes_the_lift_payload_without_lifting(self):
        ctx = self._ctx()
        final, lines = self._dry(ctx)
        self.assertTrue(os.path.basename(final).endswith("-release-dryrun-" + CANDIDATE[:12]))
        payload = read_json(final, cli.DRY_PUT)
        self.assertIs(payload["enforce_admins"], False)
        self.assertEqual(ctx.transport.puts, [])  # nothing was lifted
        self.assertEqual(os.listdir(self.attempts), [os.path.basename(final)])  # no pending record left
        self.assertEqual(read_json(final, SEAL)["outcome"], "dry-run")
        self.assertEqual(lines, [
            "release: dry run of next into main: nothing is lifted, merged or pushed",
            "$ git log --oneline refs/remotes/origin/main.." + CANDIDATE,
            MESSAGE,
            "$ git merge --no-ff -m '%s' %s" % (MESSAGE, CANDIDATE),
            "$ git push --no-verify origin <merge>:refs/heads/main",
            "protection on main would be lifted (%s) and restored with a read-back" % cli.DRY_PUT])

    def test_dry_run_is_repeatable_for_the_same_candidate_and_day(self):
        ctx = self._ctx()
        first, _ = self._dry(ctx)
        final, _ = self._dry(ctx)  # must not crash on a leftover record
        self.assertEqual((final, os.listdir(self.attempts)), (first, [os.path.basename(final)]))

    def test_a_release_branch_the_forge_cannot_protect_is_reported_and_nothing_is_written_to_lift(self):
        ctx = self._ctx(FakeTransport(unavailable=("main",)))
        final, lines = self._dry(ctx)
        self.assertNotIn(cli.DRY_PUT, os.listdir(final))
        self.assertEqual(read_json(final, UNAVAILABLE)["reason"], "main: " + UPGRADE)
        self.assertEqual(lines[-1], "protection on main is unavailable (main: %s): nothing would be lifted or "
                                    "restored" % UPGRADE)

    def test_a_release_branch_with_nothing_to_lift_has_the_backup_written_no_lift_payload_and_is_named(self):
        """This repository's own main: nothing would be put, and the dry run says so instead of naming a payload."""
        ctx = self._ctx(FakeTransport(backup=LIGHT, read_back=LIGHT))
        final, lines = self._dry(ctx)
        self.assertEqual(sorted(os.listdir(final)), sorted([BACKUP, SEAL, "release.out"]))  # no dry-run-put.json
        self.assertEqual(read_json(final, BACKUP), LIGHT)
        self.assertEqual(lines[-2:], ["$ git push --no-verify origin <merge>:refs/heads/main", NOTHING_TO_LIFT])
        self.assertEqual(ctx.transport.puts, [])

    def test_a_refused_dry_run_leaves_a_failed_dry_run_record(self):
        with self.assertRaises((rc.ReleaseError, rgit.ReleaseGitError)):
            self._dry(self._ctx(git=FakeGit(status=" M README.md")))
        self.assertEqual(os.listdir(self.attempts), ["2026-11-30-release-dryrun-failed-" + CANDIDATE[:12]])
        record = os.path.join(self.attempts, os.listdir(self.attempts)[0])
        self.assertEqual(read_json(record, SEAL)["outcome"], "dry-run-failed")


class RestoreFromRecordSpec(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        write_json(os.path.join(self.tmp, BACKUP), _backup())

    def _ctx(self, read_back):
        transport = FakeTransport(read_back=read_back)
        transport.get_protection = lambda repo, branch: read_back
        return context(transport, FakeGit(), self.tmp), transport

    def test_restore_puts_the_backup_when_the_read_back_matches(self):
        ctx, transport = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, self.tmp), "protection restored from " + self.tmp)
        self.assertEqual([body for _, body in transport.puts], [cli.prot.restore_payload(_backup())])

    def test_restore_raises_on_a_read_back_mismatch(self):
        drift = _backup()
        drift["enforce_admins"] = {"enabled": False}
        ctx, _ = self._ctx(drift)
        with self.assertRaises(rc.RestoreMismatch):
            cli.restore_from_record(ctx, self.tmp)

    def test_a_record_whose_release_had_no_protection_has_nothing_to_restore_and_puts_nothing(self):
        os.remove(os.path.join(self.tmp, BACKUP))
        write_json(os.path.join(self.tmp, UNAVAILABLE), {"branch": "main", "reason": "main: " + UPGRADE})
        ctx, transport = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, self.tmp),
                         "nothing to restore from %s: protection was unavailable (main: %s)" % (self.tmp, UPGRADE))
        self.assertEqual(transport.puts, [])

    def test_restore_of_a_record_whose_protection_held_nothing_to_lift_puts_it_back_as_it_was(self):
        """The backup is put back as the record holds it: no required-check rule (the PUT's null), no review rule."""
        write_json(os.path.join(self.tmp, BACKUP), LIGHT)
        ctx, transport = self._ctx(LIGHT)
        self.assertEqual(cli.restore_from_record(ctx, self.tmp), "protection restored from " + self.tmp)
        self.assertEqual([body for _, body in transport.puts], [prot.restore_payload(LIGHT)])
        self.assertIsNone(transport.puts[0][1]["required_status_checks"])

    def test_a_read_back_that_the_forge_cannot_protect_is_a_mismatch(self):
        ctx, _ = self._ctx(_backup())
        ctx.transport.get_protection = mock.Mock(side_effect=ProtectionUnavailable("main: the forge answers 404: x"))
        with self.assertRaises(rc.RestoreMismatch) as caught:
            cli.restore_from_record(ctx, self.tmp)
        self.assertIn("restore did not read back: main: the forge answers 404: x", str(caught.exception))

    def test_a_backup_that_is_not_a_protection_body_is_refused_before_any_put(self):
        write_json(os.path.join(self.tmp, BACKUP), [])
        ctx, transport = self._ctx(_backup())
        with self.assertRaises(cli.prot.ProtectionError):
            cli.restore_from_record(ctx, self.tmp)
        self.assertEqual(transport.puts, [])

    def test_a_backup_in_a_shape_the_tool_cannot_read_is_refused_before_any_put(self):
        write_json(os.path.join(self.tmp, BACKUP), dict(_backup(), required_status_checks="Build"))
        ctx, transport = self._ctx(_backup())
        with self.assertRaises(cli.prot.ProtectionError) as caught:
            cli.restore_from_record(ctx, self.tmp)
        self.assertIn("protection of main: required_status_checks is not an object", str(caught.exception))
        self.assertEqual(transport.puts, [])

    def test_a_read_back_that_is_not_a_protection_body_is_a_mismatch(self):
        ctx, transport = self._ctx([])
        transport.get_protection = lambda repo, branch: []
        with self.assertRaises(rc.RestoreMismatch) as caught:
            cli.restore_from_record(ctx, self.tmp)
        self.assertIn("first differing field: body", str(caught.exception))

    def test_a_marker_without_a_reason_still_says_nothing_is_to_restore(self):
        os.remove(os.path.join(self.tmp, BACKUP))
        write_json(os.path.join(self.tmp, UNAVAILABLE), [])
        ctx, transport = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, self.tmp),
                         "nothing to restore from %s: protection was unavailable (no reason recorded)" % self.tmp)
        self.assertEqual(transport.puts, [])

    def test_a_record_without_a_backup_is_a_record_error(self):
        os.remove(os.path.join(self.tmp, BACKUP))
        ctx, _ = self._ctx(_backup())
        with self.assertRaises(rec.RecordError):
            cli.restore_from_record(ctx, self.tmp)


def write_json(path, body):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(body, handle)


class MainExitSpec(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.attempts = os.path.join(self.tmp, "attempts")
        os.makedirs(self.attempts)

    def _fake(self, transport=None, git=None):
        self.transport, self.git = transport or FakeTransport(), git or FakeGit()
        return context(self.transport, self.git, self.attempts)

    def _main(self, argv, ctx, cut_result="/record", cut_error=None, loader=None, real=False):
        """main() with the context given in place of the loaded one; unless `real`, cut and dry_run are replaced
        so that only what main() does around them is exercised."""
        out, err = io.StringIO(), io.StringIO()
        cut = mock.Mock(return_value=cut_result, side_effect=cut_error)
        dry_run = mock.Mock(return_value="/dry")
        with mock.patch.object(cli, "build_context", side_effect=loader, return_value=ctx), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if real:
                code = cli.main(argv)
            else:
                with mock.patch.object(cli.rc, "cut", cut), mock.patch.object(cli, "dry_run", dry_run), \
                        mock.patch.object(cli, "expected_assets", return_value=["a"]):
                    code = cli.main(argv)
        return code, cut, out.getvalue(), err.getvalue()

    def _run(self, cut_result=None, cut_error=None):
        return self._main([], self._fake(), cut_result, cut_error)[0]

    def test_a_failed_call_to_the_forge_exits_2_not_a_traceback(self):
        ctx = mock.Mock()
        ctx.transport.api.side_effect = TransportError("gh failed")
        code, cut, _, err = self._main([], ctx)
        self.assertEqual(code, 2)
        self.assertIn("release refused: gh failed", err)
        cut.assert_not_called()

    def test_the_candidate_is_the_forge_s_tip_of_the_profile_s_integration_branch(self):
        ctx = mock.Mock()
        ctx.repo, ctx.integration_branch = "o/r", "trunk"
        ctx.transport.api.return_value = ("o/r", TIP)
        _, cut, _, _ = self._main([], ctx)
        ctx.transport.api.assert_called_once_with("o/r", "trunk")
        cut.assert_called_once()
        self.assertEqual(cut.call_args.args[1], TIP)

    def test_a_non_sha_boundary_exits_2_and_never_reaches_git(self):
        for argv in (["--boundary=--output=x"], ["--boundary", "HEAD"], ["--boundary", "A" * 40]):
            with self.subTest(argv=argv):
                code, _, _, err = self._main(argv, self._fake(), real=True)
                self.assertEqual(code, 2)
                self.assertIn("candidate is not the integration tip: candidate-malformed", err)
                # The gate's own calls (fetch, branch, status, rev-parse) ran; nothing that takes the candidate did.
                self.assertEqual([call for call in self.git.calls
                                  if call[0] in ("merge-base", "rev-list", "log", "merge", "push")], [])
        self.assertEqual(self.transport.puts, [])

    def test_an_option_like_boundary_never_reaches_git(self):
        with self.assertRaises(SystemExit):
            self._main(["--boundary", "--output=x"], self._fake(), real=True)
        self.assertEqual(self.git.calls, [])

    def test_a_dry_run_prepares_and_lifts_nothing_then_a_release_prepares_again_and_lifts_and_restores(self):
        code, _, out, err = self._main(["--dry-run"], self._fake(), real=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[-2:], [
            "protection on main would be lifted (%s) and restored with a read-back" % cli.DRY_PUT,
            "release record: %s" % os.path.join(self.attempts, "2026-11-30-release-dryrun-" + CANDIDATE[:12])])
        self.assertEqual(self.transport.puts, [])
        code, _, out, err = self._main([], self._fake(), real=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "release record: %s\n" % os.path.join(self.attempts, "2026-11-30-release-v1.16.0"))
        self.assertEqual([branch for branch, _ in self.transport.puts], ["main", "main"])
        self.assertEqual(sorted(os.listdir(self.attempts)),
                         sorted(["2026-11-30-release-dryrun-" + CANDIDATE[:12], "2026-11-30-release-v1.16.0"]))

    def test_a_release_of_a_branch_with_nothing_to_lift_exits_0_and_puts_nothing(self):
        code, _, out, err = self._main([], self._fake(FakeTransport(backup=LIGHT, read_back=LIGHT)), real=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.transport.puts, [])
        self.assertEqual(out, "release record: %s\n" % os.path.join(self.attempts, "2026-11-30-release-v1.16.0"))
        final = os.path.join(self.attempts, "2026-11-30-release-v1.16.0")
        self.assertEqual(sorted(os.listdir(final)), sorted([AFTER, BACKUP, SEAL, "release.out"]))
        self.assertEqual(read_json(final, SEAL)["observed"]["protection"], "nothing to lift")
        self.assertEqual((read_json(final, BACKUP), read_json(final, AFTER)), (LIGHT, LIGHT))

    def test_a_pending_record_refuses_the_release_and_the_dry_run_with_exit_2_naming_the_restore_command(self):
        """A release that did not end (a crash after its lift) leaves its pending record: nothing is read, lifted or
        pushed over it, in a release or in a dry run, and each refusal is a failed record of its own."""
        pending = os.path.join(self.attempts, "2026-11-29-release-pending-" + TIP[:12])
        os.makedirs(pending)
        write_json(os.path.join(pending, BACKUP), _backup())
        for argv, refused in (([], "2026-11-30-release-failed-" + CANDIDATE[:12]),
                              (["--dry-run"], "2026-11-30-release-dryrun-failed-" + CANDIDATE[:12])):
            with self.subTest(argv=argv):
                code, _, _, err = self._main(argv, self._fake(), real=True)
                self.assertEqual((code, "Traceback" in err), (2, False))
                self.assertIn("release refused: unfinished release: a release that did not end may have left main "
                              "lifted; ", err)
                self.assertIn("make release-restore RECORD=" + pending, err)
                self.assertEqual(self.transport.puts, [])
        self.assertEqual(sorted(os.listdir(self.attempts)),
                         sorted([os.path.basename(pending), "2026-11-30-release-failed-" + CANDIDATE[:12],
                                 "2026-11-30-release-dryrun-failed-" + CANDIDATE[:12]]))
        self.assertEqual(os.listdir(pending), [BACKUP])  # left as it was

    def test_a_drift_in_one_of_the_four_newer_flags_of_a_branch_with_nothing_to_lift_exits_6(self):
        """required_signatures, block_creations, lock_branch and allow_fork_syncing are compared like the other
        flags: for a branch with nothing to lift the read-back is the release's only protection check."""
        for number, field in enumerate(("required_signatures", "block_creations", "lock_branch",
                                        "allow_fork_syncing")):
            with self.subTest(field=field):
                self.attempts = os.path.join(self.tmp, "attempts%d" % number)  # a version is released once
                os.makedirs(self.attempts)
                drift = dict(LIGHT, **{field: {"enabled": True}})
                code, _, _, err = self._main([], self._fake(FakeTransport(backup=LIGHT, read_back=drift)), real=True)
                self.assertEqual(code, 6)
                self.assertIn("RESTORE MISMATCH (exit 6): protection not restored; first differing field: " + field,
                              err)
                self.assertEqual(self.transport.puts, [])

    def test_a_drift_read_back_of_a_branch_with_nothing_to_lift_exits_6(self):
        drift = dict(LIGHT, allow_deletions={"url": "https://api.github.com/...", "enabled": True})
        code, _, out, err = self._main([], self._fake(FakeTransport(backup=LIGHT, read_back=drift)), real=True)
        self.assertEqual(code, 6)
        self.assertIn("RESTORE MISMATCH (exit 6): protection not restored; first differing field: allow_deletions", err)
        self.assertEqual(self.transport.puts, [])  # nothing was put, so nothing was put back either
        self.assertEqual(read_json(os.path.join(self.attempts, "2026-11-30-release-v1.16.0"), SEAL)["observed"],
                         {"candidate": CANDIDATE, "outcome": "released", "protection": "mismatch"})

    def test_restore_does_not_read_the_candidate(self):
        ctx = mock.Mock()
        with mock.patch.object(cli, "build_context", return_value=ctx), \
                mock.patch.object(cli, "restore_from_record", return_value="restored"):
            self.assertEqual(cli.main(["--restore", "/r"]), 0)
        ctx.git.assert_not_called()

    def test_a_successful_release_exits_0(self):
        self.assertEqual(self._run(cut_result="/record"), 0)

    def test_a_git_refusal_exits_2_not_a_traceback(self):
        self.assertEqual(self._run(cut_error=rgit.ReleaseGitError("already on main")), 2)

    def test_a_release_refusal_exits_2(self):
        self.assertEqual(self._run(cut_error=rc.ReleaseError("red ci")), 2)

    def test_a_restore_mismatch_exits_6(self):
        code, _, _, err = self._main([], self._fake(), cut_error=rc.RestoreMismatch("drift"))
        self.assertEqual(code, 6)
        self.assertIn("RESTORE MISMATCH (exit 6): drift", err)

    def test_an_empty_restore_record_exits_2_and_does_not_release(self):
        ctx = mock.Mock()
        with mock.patch.object(cli, "build_context", return_value=ctx), \
                mock.patch.object(cli.rc, "cut") as cut, mock.patch.object(cli, "restore_from_record") as restore, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--restore", ""]), 2)
        cut.assert_not_called()
        restore.assert_not_called()

    def test_no_profile_exits_4_with_the_loader_s_refusal(self):
        code, cut, _, err = self._main([], None, loader=profile.Refusal("no home: run install.sh --project DIR"))
        self.assertEqual((code, err), (4, "release: no home: run install.sh --project DIR\n"))
        cut.assert_not_called()

    def test_an_unreadable_release_configuration_exits_2_not_a_traceback(self):
        with open(os.path.join(self.tmp, ".releaserc.json"), "w") as handle:
            handle.write("{not json")
        cut = mock.Mock()
        with mock.patch.object(cli, "build_context", return_value=self._fake()), \
                mock.patch.object(cli.rc, "cut", cut), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["--worktree", self.tmp]), 2)
        self.assertIn("release refused: " + os.path.join(self.tmp, ".releaserc.json")
                      + " cannot be read as a release configuration: ", err.getvalue())
        cut.assert_not_called()

    def test_a_protection_the_forge_answers_in_a_shape_the_tool_cannot_read_exits_2_naming_the_branch(self):
        """Not a traceback (exit 1), and never a lift: the refusal names the branch and the record is sealed failed."""
        not_an_object = {"required_status_checks": "Build"}
        for branch, malformed in (("next", not_an_object), ("main", not_an_object),
                                  ("main", {"required_pull_request_reviews": ["none"]})):
            with self.subTest(branch=branch, malformed=malformed):
                answers = {"next": {"required_status_checks": {"contexts": ["Build"]}}, "main": _backup()}
                answers[branch] = malformed
                transport = FakeTransport()
                transport.get_protection = lambda repo, asked: dict(answers[asked])
                code, _, _, err = self._main([], self._fake(transport=transport), real=True)
                self.assertEqual(code, 2, err)
                self.assertIn("release refused: protection of %s: " % branch, err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.transport.puts, [])
                names = os.listdir(self.attempts)  # each refusal is a failed record of its own; none replaced
                self.assertTrue(names and all(name.startswith("2026-11-30-release-failed-" + CANDIDATE[:12])
                                              for name in names), names)

    def test_restore_of_a_backup_in_a_shape_the_tool_cannot_read_exits_2_not_a_traceback(self):
        write_json(os.path.join(self.tmp, "protection-backup.json"), dict(_backup(), required_status_checks="Build"))
        with mock.patch.object(cli, "build_context", return_value=self._fake()), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["--restore", self.tmp])
        self.assertEqual(code, 2)
        self.assertIn("release-restore failed: protection of main: required_status_checks is not an object",
                      err.getvalue())
        self.assertEqual(self.transport.puts, [])


class BuildContextSpec(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)

    def test_the_context_is_the_worktree_s_profile_with_the_live_forge_and_git_bound_to_the_worktree(self):
        ctx = cli.build_context(self.project.worktree, self.project.home)
        self.assertEqual((ctx.repo, ctx.integration_branch, ctx.release_branch, ctx.remote),
                         ("example/blank", "trunk", "stable", "origin"))
        self.assertEqual((ctx.required, ctx.pr_only), (("unit",), ("blank/admission",)))
        self.assertEqual(ctx.attempts, self.project.evidence_path(self.project.values["evidence"]["attempts"]))
        self.assertEqual(ctx.git(["rev-parse", "--show-toplevel"]).stdout, self.project.worktree)
        self.assertEqual(ctx.now().utcoffset(), timedelta(0))

    def test_a_worktree_without_a_profile_is_the_loader_s_refusal(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        with self.assertRaises(profile.Refusal):
            cli.build_context(project.worktree, project.home)


if __name__ == "__main__":
    unittest.main()
