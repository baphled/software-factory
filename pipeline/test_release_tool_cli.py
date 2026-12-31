"""Behavioural specs for release_cli: the release assets, the Release-workflow wait, the dry run, the restore
from a record and the exit codes (ported from the first project's release tool; the profile replaces the
project's own configuration, the dry run prints what would be merged and pushed, and a forge that cannot protect
a branch is new here; so is a protection that holds nothing to lift, this repository's own main's shape, which the
dry run names and the release reads back without a put; and so is a pending record of a release that did not end,
which refuses a release and a dry run alike until ``--restore`` puts its protection back and closes it: a restore
that reads back equal seals the record as restored and renames it off the pending name, one that does not (exit 6)
leaves it pending).

The wait is driven with an injected sleep and clock and a fake transport that returns pending then completed
runs, so the polling, the failure conclusion and the timeout are all exercised without real time or signals.
Dry-run runs the prepare checks over a real temporary record directory and writes the lift payload without
touching protection. ``main`` is driven with ``build_context`` replaced by a context over fakes, so nothing
reaches GitHub, a real home or a real evidence folder."""
import contextlib
import dataclasses
import errno
import fcntl
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import signal
import stat
import subprocess
import sys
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
from release_record import AFTER, BACKUP, LOG, RESTORE, SEAL, UNAVAILABLE, read_json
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
        with self.assertRaises(rc.RunFailed):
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

    def test_a_dry_run_with_nothing_to_release_keeps_no_record(self):
        """A candidate already on main, or a range with no releasable commit: the dry run has nothing to validate and
        keeps no record (before, a `-release-dryrun-failed-` one)."""
        for git in (FakeGit(on_main=True), FakeGit(messages="docs: only\x00")):
            with self.subTest(git=git.messages, on_main=git.on_main):
                ctx = self._ctx(git=git)
                with self.assertRaises(rc.NOTHING_TO_RELEASE):
                    self._dry(ctx)
                self.assertEqual((ctx.transport.puts, os.listdir(self.attempts)), ([], []))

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


class RestorePendingRecordSpec(unittest.TestCase):
    """--restore of a record still on the pending name, the record of a release that did not end: once the protection
    reads back equal the record is closed (sealed with the outcome restored, renamed `<day>-release-restored-<sha12>`),
    so it refuses no longer; a read-back that differs leaves it pending as it was. A record that ended, or was
    closed already, is restored as before and left as it is."""

    PENDING = "2026-11-29-release-pending-" + TIP[:12]
    CLOSED = "2026-11-29-release-restored-" + TIP[:12]
    SEALED = {"record": PENDING, "outcome": "restored"}  # the seal names the record it closed, and what became of it

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.attempts = os.path.join(self.tmp, "attempts")

    def _fresh(self):
        shutil.rmtree(self.attempts, ignore_errors=True)

    def _pending(self, files=(BACKUP,), body=None):
        """A pending record as a crash after the lift leaves it, under the attempts folder; each of `files` holds
        `body`, the strict backup unless given."""
        path = os.path.join(self.attempts, self.PENDING)
        os.makedirs(path)
        for name in files:
            write_json(os.path.join(path, name), body if body is not None else _backup())
        return path

    def _closed(self, suffix=""):
        return os.path.join(self.attempts, self.CLOSED + suffix)

    def _ctx(self, read_back):
        transport = FakeTransport(read_back=read_back)
        transport.get_protection = lambda repo, branch: read_back
        return context(transport, FakeGit(), self.attempts), transport

    def _assert_closed(self, pending, protection, kept, suffix=""):
        """The pending name is gone; the record is at its restored name with exactly `kept` and the seal, the seal's
        digests are the files' bytes and it names the pending record and the state of the protection."""
        self.assertFalse(os.path.exists(pending))
        closed = self._closed(suffix)
        self.assertEqual(sorted(os.listdir(closed)), sorted(list(kept) + [SEAL]))
        self.assertEqual(read_json(closed, SEAL), {"files": self._digests(closed, kept),
                                                   "observed": dict(self.SEALED, protection=protection),
                                                   "outcome": "restored"})

    @staticmethod
    def _digests(record, names):
        """The sha256 of each of a record's files: what its seal lists."""
        digests = {}
        for name in names:
            with open(os.path.join(record, name), "rb") as handle:
                digests[name] = hashlib.sha256(handle.read()).hexdigest()
        return digests

    def _lines(self, record):
        with open(os.path.join(record, LOG), encoding="utf-8") as handle:
            return handle.read().splitlines()

    def test_the_seal_of_a_closed_record_names_the_candidate_its_log_prepared(self):
        """Like every other seal, the restored one names the candidate, read from the pending record's own log."""
        pending = self._pending()
        with open(os.path.join(pending, LOG), "w", encoding="utf-8") as handle:
            handle.write("2026-11-29T10:00:00Z prepared candidate " + TIP + "\n")
        ctx, _ = self._ctx(_backup())
        cli.restore_from_record(ctx, pending)
        self.assertEqual(read_json(self._closed(), SEAL)["observed"].get("candidate"), TIP)

    def test_a_pending_record_is_closed_by_a_restore_that_reads_back_equal(self):
        """The record of a release that did not end: its backup is put back and read back equal, and the record is
        closed: what was put and what was read back are kept in it, the restore is logged, it is sealed with the
        outcome restored (the seal of any record: every other file's digest and the observed facts) and renamed
        `<day>-release-restored-<sha12>`. The line printed names both names."""
        pending = self._pending()
        ctx, transport = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, pending),
                         "protection restored from %s; record closed as %s" % (pending, self._closed()))
        self.assertEqual([body for _, body in transport.puts], [prot.restore_payload(_backup())])
        self._assert_closed(pending, "restored", [AFTER, BACKUP, RESTORE, LOG])
        self.assertEqual((read_json(self._closed(), RESTORE), read_json(self._closed(), AFTER)),
                         (prot.restore_payload(_backup()), _backup()))
        self.assertEqual(self._lines(self._closed()), ["2026-11-30T18:00:00Z restored protection; match=True"])

    def test_a_pending_record_whose_log_ends_at_the_lift_keeps_that_line_and_takes_the_restore_s(self):
        pending = self._pending()
        with open(os.path.join(pending, LOG), "w", encoding="utf-8") as handle:
            handle.write("2026-11-29T18:00:01Z lifted protection on main\n")
        ctx, _ = self._ctx(_backup())
        cli.restore_from_record(ctx, pending)
        self.assertEqual(self._lines(self._closed()), ["2026-11-29T18:00:01Z lifted protection on main",
                                                      "2026-11-30T18:00:00Z restored protection; match=True"])

    def test_a_pending_record_that_does_not_read_back_equal_stays_pending_as_it_was(self):
        """A read-back that differs in a field, is not a protection body, or cannot be read at all (404): a
        RestoreMismatch, and the record is left on the pending name, unsealed, with the files it had."""
        drift = _backup()
        drift["enforce_admins"] = {"enabled": False}
        for read_back in (drift, []):
            with self.subTest(read_back=read_back):
                self._fresh()
                pending = self._pending()
                ctx, _ = self._ctx(read_back)
                with self.assertRaises(rc.RestoreMismatch):
                    cli.restore_from_record(ctx, pending)
                self.assertEqual((sorted(os.listdir(pending)), os.listdir(self.attempts)), ([BACKUP], [self.PENDING]))
        self._fresh()
        pending = self._pending()
        ctx, _ = self._ctx(_backup())
        ctx.transport.get_protection = mock.Mock(side_effect=ProtectionUnavailable("main: the forge answers 404: x"))
        with self.assertRaises(rc.RestoreMismatch):
            cli.restore_from_record(ctx, pending)
        self.assertEqual((sorted(os.listdir(pending)), os.listdir(self.attempts)), ([BACKUP], [self.PENDING]))

    def test_a_pending_record_with_nothing_to_lift_or_no_protection_is_closed_the_same_way(self):
        """A backup that held nothing to lift is put back as it was and read back; a record that says the protection
        was unavailable has nothing to restore, puts nothing and says so. Both are closed, and each seal says which."""
        pending = self._pending(body=LIGHT)
        ctx, transport = self._ctx(LIGHT)
        self.assertEqual(cli.restore_from_record(ctx, pending), "protection restored from %s; record closed as %s"
                         % (pending, self._closed()))
        self.assertEqual([body for _, body in transport.puts], [prot.restore_payload(LIGHT)])
        self._assert_closed(pending, "restored", [AFTER, BACKUP, RESTORE, LOG])
        self._fresh()
        pending = self._pending(files=(UNAVAILABLE,), body={"branch": "main", "reason": "main: " + UPGRADE})
        ctx, transport = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, pending), "nothing to restore from %s: protection was "
                         "unavailable (main: %s); record closed as %s" % (pending, UPGRADE, self._closed()))
        self.assertEqual(transport.puts, [])
        self._assert_closed(pending, "unavailable", [UNAVAILABLE, LOG])
        self.assertEqual(self._lines(self._closed()), ["2026-11-30T18:00:00Z nothing restored: protection was "
                                                      "unavailable; the read-back equal check is vacuous (match=True)"])

    def test_a_pending_record_named_with_a_trailing_slash_is_closed_and_a_second_close_of_one_name_is_2(self):
        """A shell's completion adds the slash: the record is still the one closed. When the restored name is taken
        already (an earlier close of a record of that day and candidate), that one is kept and this one is `-2`."""
        pending = self._pending()
        ctx, _ = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, pending + os.sep), "protection restored from %s; record "
                         "closed as %s" % (pending, self._closed()))
        pending = self._pending()
        ctx, _ = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, pending), "protection restored from %s; record closed as %s"
                         % (pending, self._closed("-2")))
        self.assertEqual(sorted(os.listdir(self.attempts)), sorted([self.CLOSED, self.CLOSED + "-2"]))

    def _bytes(self, record):
        """Every file of a record with its bytes."""
        files = {}
        for name in sorted(os.listdir(record)):
            with open(os.path.join(record, name), "rb") as handle:
                files[name] = handle.read()
        return files

    def test_an_oserror_part_way_through_the_close_leaves_the_record_pending_and_unchanged(self):
        """The protection was put back and read back equal; then the close fails writing its seal (a full disk). The
        record is as the crash left it, on the pending name, byte for byte, with no copy beside it, and the error is
        the OSError's. Before, the files the close wrote first were left in the pending record."""
        pending = self._pending()
        with open(os.path.join(pending, LOG), "w", encoding="utf-8") as handle:
            handle.write("2026-11-29T18:00:01Z lifted protection on main\n")
        before = self._bytes(pending)
        real = rec.write_json

        def failing(record, name, body):
            if name == SEAL:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(record, name, body)

        ctx, transport = self._ctx(_backup())
        with mock.patch.object(rec, "write_json", failing), self.assertRaises(OSError) as caught:
            cli.restore_from_record(ctx, pending)
        self.assertEqual(caught.exception.errno, errno.ENOSPC)
        # The protection is back:
        self.assertEqual([body for _, body in transport.puts], [prot.restore_payload(_backup())])
        self.assertEqual((self._bytes(pending), os.listdir(self.attempts)), (before, [self.PENDING]))

    def test_a_file_of_the_record_that_cannot_be_read_leaves_it_pending_and_unchanged_naming_the_file(self):
        """The copy the close makes needs every file of the record: one the account cannot read (a stray file of
        another hand) stops the close before anything is written, and the error names it."""
        pending = self._pending(files=(BACKUP, "notes.json"))
        os.chmod(os.path.join(pending, "notes.json"), 0)
        ctx, transport = self._ctx(_backup())
        with self.assertRaises(OSError) as caught:
            cli.restore_from_record(ctx, pending)
        self.assertIn("notes.json", str(caught.exception))
        self.assertEqual((sorted(os.listdir(pending)), os.listdir(self.attempts)),
                         (sorted([BACKUP, "notes.json"]), [self.PENDING]))

    def test_a_folder_that_cannot_be_written_in_leaves_the_record_pending_and_unchanged(self):
        """The attempts folder read-only: no temporary name can be made beside the record and nothing can be renamed
        (a real failure, nothing mocked). The protection is back, the record is as it was, and the same command
        closes it once the folder is writable again."""
        pending = self._pending()
        before = self._bytes(pending)
        os.chmod(self.attempts, 0o500)
        ctx, transport = self._ctx(_backup())
        try:
            with self.assertRaises(OSError):
                cli.restore_from_record(ctx, pending)
        finally:
            os.chmod(self.attempts, 0o700)
        self.assertEqual([body for _, body in transport.puts], [prot.restore_payload(_backup())])
        self.assertEqual((self._bytes(pending), os.listdir(self.attempts)), (before, [self.PENDING]))
        ctx, _ = self._ctx(_backup())
        self.assertEqual(cli.restore_from_record(ctx, pending),
                         "protection restored from %s; record closed as %s" % (pending, self._closed()))

    def test_a_record_that_ended_or_was_closed_is_restored_and_left_as_it_was(self):
        """A released record, a failed one and one closed already are sealed: the protection is put back as before,
        no file of it is written and nothing is renamed."""
        for name in ("2026-11-29-release-v1.15.0", "2026-11-29-release-failed-" + TIP[:12], self.CLOSED):
            with self.subTest(name=name):
                self._fresh()
                record = os.path.join(self.attempts, name)
                os.makedirs(record)
                write_json(os.path.join(record, BACKUP), _backup())
                write_json(os.path.join(record, SEAL), {"outcome": "sealed before"})
                ctx, transport = self._ctx(_backup())
                self.assertEqual(cli.restore_from_record(ctx, record), "protection restored from " + record)
                self.assertEqual([body for _, body in transport.puts], [prot.restore_payload(_backup())])
                self.assertEqual((sorted(os.listdir(record)), read_json(record, SEAL)),
                                 ([BACKUP, SEAL], {"outcome": "sealed before"}))
                self.assertEqual(os.listdir(self.attempts), [name])


def write_json(path, body):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(body, handle)


class _MainBase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.attempts = os.path.join(self.tmp, "attempts")
        os.makedirs(self.attempts)
        self.work = os.path.join(self.tmp, "work")  # the profile's paths.work: made by the lock when missing

    def _fake(self, transport=None, git=None):
        self.transport, self.git = transport or FakeTransport(), git or FakeGit()
        return cli.with_work(context(self.transport, self.git, self.attempts), self.work)

    def _main(self, argv, ctx, cut_result="/record", cut_error=None, loader=None, real=False):
        """main() with the context given in place of the loaded one; unless `real`, cut and dry_run are replaced
        so that only what main() does around them is exercised."""
        out, err = io.StringIO(), io.StringIO()
        if isinstance(ctx, mock.Mock):
            ctx.work, ctx.sets = self.work, ""
            ctx.repo = ctx.repo if isinstance(ctx.repo, str) else "o/r"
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


class MainExitSpec(_MainBase):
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

    NOTHING = ((FakeGit(on_main=True), "candidate is already on refs/remotes/origin/main: " + CANDIDATE),
               (FakeGit(messages="docs: only\x00chore: nope\x00"), "nothing releasable in main.." + CANDIDATE))

    def test_nothing_to_release_exits_0_says_so_and_keeps_no_record_in_a_release_and_a_dry_run(self):
        """A candidate already on main, or a range with no releasable commit: neither is a refusal. The tool says so
        and exits 0, nothing is lifted, merged or pushed, and no record is kept (none named failed); the dry run
        likewise, so running either again finds nothing in the way."""
        for git, reason in self.NOTHING:
            with self.subTest(reason=reason):
                for argv in ([], ["--dry-run"]):
                    ctx = self._fake(git=git)
                    code, _, out, err = self._main(argv, ctx, real=True)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(out, "release: nothing to release: %s\n" % reason)
                    self.assertEqual((ctx.transport.puts, os.listdir(self.attempts)), ([], []))

    def test_nothing_to_release_from_either_module_is_exit_0_with_its_reason_on_stdout(self):
        """Only the family exit 0: cut raising either error is not caught as a refusal (exit 2, stderr) and is never
        a traceback (exit 1)."""
        for error in (rc.NothingToRelease("nothing releasable in main..x"), rgit.NothingToMerge("already on main")):
            with self.subTest(error=type(error).__name__):
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(cli, "build_context", return_value=self._fake()), \
                        mock.patch.object(cli.rc, "cut", side_effect=error), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(cli.main([]), 0)
                self.assertEqual((out.getvalue(), err.getvalue()), ("release: nothing to release: %s\n" % error, ""))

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
        self.assertIn("release record: " + os.path.join(self.attempts, "2026-11-30-release-v1.16.0") + "\n", err)
        self.assertEqual(read_json(os.path.join(self.attempts, "2026-11-30-release-v1.16.0"), SEAL)["observed"],
                         {"candidate": CANDIDATE, "outcome": "released", "protection": "mismatch"})

    def test_restore_does_not_read_the_candidate(self):
        ctx = mock.Mock(work=self.work, repo="o/r")
        with mock.patch.object(cli, "build_context", return_value=ctx), \
                mock.patch.object(cli, "restore_from_record", return_value="restored"):
            self.assertEqual(cli.main(["--restore", "/r"]), 0)
        ctx.git.assert_not_called()

    def test_restore_closes_the_pending_record_that_refused_the_release_and_the_release_goes_on(self):
        """End to end over the fakes: the pending record refuses the release (exit 2, naming the command); --restore
        puts its protection back, reads it back equal and closes it (exit 0); the release then proceeds."""
        pending = os.path.join(self.attempts, "2026-11-29-release-pending-" + TIP[:12])
        os.makedirs(pending)
        write_json(os.path.join(pending, BACKUP), _backup())
        code, _, _, err = self._main([], self._fake(), real=True)
        self.assertEqual(code, 2)
        self.assertIn("make release-restore RECORD=" + pending, err)
        code, _, out, err = self._main(["--restore", pending], self._fake(), real=True)
        self.assertEqual((code, err), (0, ""))
        closed = os.path.join(self.attempts, "2026-11-29-release-restored-" + TIP[:12])
        self.assertEqual(out, "protection restored from %s; record closed as %s\n" % (pending, closed))
        self.assertEqual(read_json(closed, SEAL)["outcome"], "restored")
        code, _, out, err = self._main([], self._fake(), real=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "release record: %s\n" % os.path.join(self.attempts, "2026-11-30-release-v1.16.0"))
        self.assertEqual(sorted(os.listdir(self.attempts)),
                         sorted([os.path.basename(closed), "2026-11-30-release-failed-" + CANDIDATE[:12],
                                 "2026-11-30-release-v1.16.0"]))

    def test_a_restore_that_fails_part_way_exits_2_and_the_record_still_refuses_the_release(self):
        """The close fails writing the seal (exit 2, the OSError's text, no traceback): the record is pending and
        unchanged, so the release is still refused over it until the same command closes it."""
        pending = os.path.join(self.attempts, "2026-11-29-release-pending-" + TIP[:12])
        os.makedirs(pending)
        write_json(os.path.join(pending, BACKUP), _backup())
        real = rec.write_json

        def failing(record, name, body):
            if name == SEAL:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(record, name, body)

        with mock.patch.object(rec, "write_json", failing):
            code, _, _, err = self._main(["--restore", pending], self._fake(), real=True)
        self.assertEqual((code, "Traceback" in err), (2, False))
        self.assertIn("release-restore failed: [Errno 28] No space left on device", err)
        self.assertEqual((os.listdir(pending), os.listdir(self.attempts)), ([BACKUP], [os.path.basename(pending)]))
        code, _, _, err = self._main([], self._fake(), real=True)
        self.assertEqual(code, 2)
        self.assertIn("make release-restore RECORD=" + pending, err)
        code, _, out, err = self._main(["--restore", pending], self._fake(), real=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("record closed as", out)

    def test_restore_of_a_pending_record_that_does_not_read_back_equal_exits_6_and_leaves_it_pending(self):
        """The record's backup is the strict protection and the forge reads back a lighter one: the restore does not
        match (exit 6), the record stays pending as it was and goes on refusing the release."""
        pending = os.path.join(self.attempts, "2026-11-29-release-pending-" + TIP[:12])
        os.makedirs(pending)
        write_json(os.path.join(pending, BACKUP), _backup())
        ctx = self._fake(FakeTransport(backup=LIGHT, read_back=LIGHT))
        code, _, _, err = self._main(["--restore", pending], ctx, real=True)
        self.assertEqual(code, 6)
        self.assertIn("RESTORE MISMATCH (exit 6): restore did not match; first differing field: enforce_admins", err)
        self.assertEqual((os.listdir(pending), os.listdir(self.attempts)), ([BACKUP], [os.path.basename(pending)]))
        code, _, _, err = self._main([], ctx, real=True)
        self.assertEqual(code, 2)
        self.assertIn("unfinished release: a release that did not end may have left main lifted", err)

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
        ctx = mock.Mock(work=self.work, repo="o/r")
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


HOLDER = """
import sys, time
import release_cli as cli
with cli.run_lock(sys.argv[1], sys.argv[2]):
    print("held", flush=True)
    time.sleep(60)
"""
LOCK_LINE = re.compile(r"release: another release is running \(pid (\d+) since (\d{4}-\d\d-\d\dT[\d:]+Z)\): nothing done\n")


class ResumeFlagSpec(_MainBase):
    def test_resume_runs_rc_resume_and_prints_the_live_checkout_command(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "build_context", return_value=self._fake()), \
                mock.patch.object(cli.rc, "resume", return_value=("/record", "v1.16.0")) as resume, \
                mock.patch.object(cli, "expected_assets", return_value=["a"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--resume"])
        self.assertEqual((code, err.getvalue()), (0, ""))
        resume.assert_called_once()
        self.assertIn("python3 -B pipeline/live_sync.py --tag v1.16.0", out.getvalue())

    def test_a_refused_resume_exits_2_with_its_reason(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "build_context", return_value=self._fake()), \
                mock.patch.object(cli.rc, "resume", side_effect=rc.ReleaseError("no failed run")), \
                mock.patch.object(cli, "expected_assets", return_value=[]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--resume"])
        self.assertEqual(code, 2)
        self.assertIn("release refused: no failed run", err.getvalue())

    def test_resume_with_dry_run_boundary_or_restore_exits_2_and_runs_nothing(self):
        for extra in (["--dry-run"], ["--boundary", "a" * 40], ["--boundary", ""], ["--restore", "/r"]):
            with self.subTest(extra=extra), mock.patch.object(cli, "build_context", return_value=self._fake()) as build, \
                    mock.patch.object(cli.rc, "resume") as resume, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    cli.main(["--resume"] + extra)
                self.assertEqual(raised.exception.code, 2)
                resume.assert_not_called()
                build.assert_not_called()


class RunLockSpec(_MainBase):
    """One release run at a time per project: a release, a dry run and a restore share an exclusive, non-blocking
    flock on ``<paths.work>/<slug>-release.lock``, taken before anything is read and released on every path."""

    def setUp(self):
        super().setUp()
        self.lock = os.path.join(self.work, "o-r-release.lock")
        self.holders = []
        self.addCleanup(self.stop_holders)

    def stop_holders(self):
        for holder in self.holders:
            holder.kill()
            holder.wait()
            holder.stdout.close()

    def hold(self):
        """A second process that takes the lock and keeps it; returns it once it says it holds it."""
        holder = subprocess.Popen([sys.executable, "-B", "-c", HOLDER, self.work, "o/r"], stdout=subprocess.PIPE,
                                  text=True, cwd=os.path.dirname(os.path.abspath(__file__)))
        self.holders.append(holder)
        self.assertEqual(holder.stdout.readline(), "held\n")
        return holder

    def free(self):
        """True iff the lock can be taken now (and is given back)."""
        fd = os.open(self.lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        finally:
            os.close(fd)
        return True

    def test_a_second_run_while_a_first_holds_the_lock_is_refused_with_no_record_and_exit_2(self):
        holder = self.hold()
        code, cut, out, err = self._main([], self._fake(), real=True)
        self.assertEqual((code, out), (2, ""))
        found = LOCK_LINE.fullmatch(err)
        self.assertTrue(found, err)
        self.assertEqual(int(found.group(1)), holder.pid)
        self.assertEqual(os.listdir(self.attempts), [])
        self.assertEqual((self.transport.puts, self.git.calls), ([], []))  # nothing was read, let alone lifted

    def test_a_dry_run_and_a_restore_take_the_same_lock(self):
        self.hold()
        for argv in (["--dry-run"], ["--restore", self.tmp]):
            with self.subTest(argv=argv):
                with mock.patch.object(cli, "restore_from_record") as restore:
                    code, _, _, err = self._main(argv, self._fake(), real=True)
                    restore.assert_not_called()
                self.assertEqual(code, 2)
                self.assertRegex(err, LOCK_LINE)
                self.assertEqual((os.listdir(self.attempts), self.git.calls), ([], []))

    def test_a_holder_killed_by_sigterm_or_sigkill_frees_the_lock(self):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(signal=sig.name):
                holder = self.hold()
                self.assertEqual(self._main([], self._fake(), real=True)[0], 2)
                holder.send_signal(sig)
                holder.wait()
                self.assertTrue(self.free())
                self.attempts = os.path.join(self.tmp, "attempts-" + sig.name)  # a version is released once
                os.makedirs(self.attempts)
                self.assertEqual(self._main([], self._fake(), real=True)[0], 0)

    def test_a_stale_lock_file_with_no_holder_is_taken_whatever_it_says(self):
        os.makedirs(self.work)
        with open(self.lock, "w") as handle:
            handle.write("pid 1 since 2020-01-01T00:00:00Z\n")
        self.assertEqual(self._main([], self._fake(), real=True)[0], 0)

    def test_the_lock_holds_the_pid_and_start_time_and_is_never_deleted(self):
        self.assertEqual(self._main([], self._fake(), real=True)[0], 0)
        self.assertTrue(os.path.exists(self.lock))
        self.assertTrue(self.free())
        with cli.run_lock(self.work, "o/r"):
            with open(self.lock, encoding="utf-8") as handle:
                self.assertRegex(handle.read(), r"\Apid %d since \d{4}-\d\d-\d\dT[\d:]+Z\n\Z" % os.getpid())
        self.assertTrue(os.path.exists(self.lock))

    def test_the_lock_is_released_on_success_refusal_exception_and_a_second_interrupt(self):
        for name, error in (("success", None), ("refusal", rc.ReleaseError("red ci")),
                            ("restore mismatch", rc.RestoreMismatch("drift")),
                            ("second interrupt", rc.ReleaseError("second interrupt during the release wait"))):
            with self.subTest(path=name):
                self._main([], self._fake(), cut_error=error)
                self.assertTrue(self.free())
        with self.subTest(path="exception"):
            with self.assertRaises(RuntimeError):
                self._main([], self._fake(), cut_error=RuntimeError("boom"))
            self.assertTrue(self.free())
        with self.subTest(path="restore"):
            self._main(["--restore", "/r"], self._fake(), real=True)
            self.assertTrue(self.free())

    def test_the_lock_is_held_while_the_release_runs_and_released_after_the_seal_and_the_restore(self):
        events, held = [], []
        real_flock = fcntl.flock
        transport = FakeTransport()
        real_put = transport.put_protection

        def put(repo, branch, payload):
            held.append(not self.free())
            events.append("put")
            return real_put(repo, branch, payload)

        def flock(fd, how):
            if how & fcntl.LOCK_UN:
                events.append("unlock after seal" if os.path.isdir(os.path.join(
                    self.attempts, "2026-11-30-release-v1.16.0")) else "unlock")
            elif how & fcntl.LOCK_EX and not events:
                events.append("lock")
            return real_flock(fd, how)

        transport.put_protection = put
        with mock.patch.object(cli.fcntl, "flock", flock):
            self.assertEqual(self._main([], self._fake(transport), real=True)[0], 0)
        self.assertEqual(events, ["lock", "put", "put", "unlock after seal"])  # lift, restore, seal, unlock
        self.assertEqual(held, [True, True])

    def test_the_lock_is_taken_before_the_pending_record_is_looked_for(self):
        os.makedirs(os.path.join(self.attempts, "2026-11-29-release-pending-" + TIP[:12]))
        self.hold()
        code, _, _, err = self._main([], self._fake(), real=True)
        self.assertEqual(code, 2)
        self.assertRegex(err, LOCK_LINE)  # the held lock is what is said, not the pending record

    def _failing_cut(self, name):
        """A cut that leaves the release record `name` and a delivery's folder beside it, then refuses."""
        def cut(ctx, candidate, assets, wait):
            record = os.path.join(self.attempts, name)
            os.makedirs(record, exist_ok=True)
            os.utime(record, ns=(2 * 10 ** 18, 2 * 10 ** 18))
            os.makedirs(os.path.join(self.attempts, "zz-feature-other-delivery"))  # sorts after every dated record
            os.makedirs(os.path.join(self.attempts, "2026-11-30-release-gate"), exist_ok=True)  # the gate's log folder
            raise rc.ReleaseError("red")
        return cut

    def test_a_failed_run_names_the_release_record_it_made_never_a_deliverys_folder(self):
        name = "2026-11-30-release-failed-" + CANDIDATE[:12]
        with mock.patch.object(cli.rc, "cut", self._failing_cut(name)):
            code, _, _, err = self._main([], self._fake(), real=True)
        self.assertEqual(code, 2)
        self.assertIn("release record: " + os.path.join(self.attempts, name) + "\n", err)
        self.assertNotIn("zz-feature-other-delivery", err)
        self.assertNotIn("release-gate", err)

    def test_a_record_replaced_in_place_by_a_second_failed_run_is_named_again(self):
        name = "2026-11-30-release-dryrun-failed-" + CANDIDATE[:12]
        os.makedirs(os.path.join(self.attempts, name))
        os.utime(os.path.join(self.attempts, name), ns=(10 ** 18, 10 ** 18))
        with mock.patch.object(cli.rc, "cut", self._failing_cut(name)):
            code, _, _, err = self._main([], self._fake(), real=True)
        self.assertIn("release record: " + os.path.join(self.attempts, name) + "\n", err)

    def test_a_missing_work_folder_is_made(self):
        self.assertFalse(os.path.exists(self.work))
        self.assertEqual(self._main([], self._fake(), real=True)[0], 0)
        self.assertTrue(os.path.isfile(self.lock))
        self.assertEqual(stat.S_IMODE(os.stat(self.lock).st_mode) & 0o077, 0)

    def test_an_unwritable_work_folder_exits_2_before_anything_is_read(self):
        with open(self.work, "w") as handle:  # a file where the folder should be
            handle.write("x")
        code, _, out, err = self._main([], self._fake(), real=True)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("release: cannot take the release lock", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((os.listdir(self.attempts), self.git.calls, self.transport.puts), ([], [], []))

    def test_a_slug_outside_the_pattern_is_refused_before_anything_is_read(self):
        for repo in ("o/r s", "o/r;x", "", "o/\u00e9", "o/r\n"):
            with self.subTest(repo=repo):
                ctx = self._fake()
                ctx = cli.with_work(rc.Context(**dict({f.name: getattr(ctx, f.name) for f in
                                    dataclasses.fields(rc.Context)}, repo=repo)), self.work)
                code, _, _, err = self._main([], ctx, real=True)
                self.assertEqual(code, 2)
                self.assertIn("release: cannot take the release lock", err)
                self.assertEqual((self.git.calls, self.transport.puts, os.listdir(self.attempts)), ([], [], []))

    def test_a_symlink_at_the_lock_path_is_refused_and_its_target_is_left_alone(self):
        os.makedirs(self.work)
        target = os.path.join(self.tmp, "victim")
        with open(target, "w") as handle:
            handle.write("keep")
        os.symlink(target, self.lock)
        code, _, _, err = self._main([], self._fake(), real=True)
        self.assertEqual(code, 2)
        self.assertIn("release: cannot take the release lock", err)
        with open(target) as handle:
            self.assertEqual(handle.read(), "keep")
        self.assertEqual((self.git.calls, os.listdir(self.attempts)), ([], []))

    def test_a_folder_at_the_lock_path_is_refused(self):
        os.makedirs(self.lock)
        code, _, _, err = self._main([], self._fake(), real=True)
        self.assertEqual(code, 2)
        self.assertIn("release: cannot take the release lock", err)
        self.assertEqual(self.git.calls, [])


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
        self.assertEqual(ctx.work, self.project.load()["paths.work"])
        evidence = self.project.values["evidence"]
        self.assertEqual(ctx.sets, self.project.evidence_path(evidence["plans"] + "/" + evidence["release_sets"]))
        self.assertEqual(ctx.records, self.project.load()["records"])
        self.assertEqual(ctx.git(["rev-parse", "--show-toplevel"]).stdout, self.project.worktree)
        self.assertEqual(ctx.now().utcoffset(), timedelta(0))

    def test_a_worktree_without_a_profile_is_the_loader_s_refusal(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        with self.assertRaises(profile.Refusal):
            cli.build_context(project.worktree, project.home)


RECORDS = {"delivery_type": "packet-delivery-v1", "delivery_file": "delivery.json"}
RELEASE_REF = "refs/remotes/origin/main"
D1, D2, D3 = "1" * 40, "2" * 40, "3" * 40
def delivery(packet, commit):
    return {"record_type": RECORDS["delivery_type"], "packet_id": packet, "commit": commit}


PAIR = [{"id": "pair", "packets": ["p1", "p2"]}]
ONE, BOTH = {"p1": delivery("p1", D1)}, {"p1": delivery("p1", D1), "p2": delivery("p2", D2)}


class SetGit(FakeGit):
    """FakeGit whose merge-base answers from `at` ({commit: its refs}), 128 for `unknown`; a fetch exits `fetch_rc`."""

    def __init__(self, at=(), unknown=(), fetch_rc=0):
        super().__init__()
        self.at, self.unknown, self.fetch_rc = dict(at), set(unknown), fetch_rc

    def __call__(self, args):
        fetch = args[0] == "fetch" and self.fetch_rc
        if not fetch and not (args[0] == "merge-base" and args[2] in self.unknown | set(self.at)):
            return super().__call__(args)
        self.calls.append(args)
        code = self.fetch_rc if fetch else 128 if args[2] in self.unknown else int(args[3] not in self.at[args[2]])
        return rgit.Result(code, "", "fatal: no remote" if fetch else "fatal: bad object")


class _SetsBase(_MainBase):
    def sets_ctx(self, sets, delivered=(), at=(), raw=None, **git):
        """A context over `sets` (`raw` text if given; no file if None; a dangling link) with a `delivered` folder."""
        shutil.rmtree(self.attempts, ignore_errors=True)
        path = os.path.join(self.tmp, "sets.json")
        pathlib.Path(path).unlink(missing_ok=True)
        if sets == "dangling":
            os.symlink("nowhere", path)
        elif sets is not None:
            pathlib.Path(path).write_text(json.dumps({"sets": sets}) if raw is None else raw)
        if delivered is not None:
            os.makedirs(self.attempts)
        for folder, body in dict(delivered or {}).items():
            os.makedirs(os.path.join(self.attempts, folder))
            text = body if isinstance(body, str) else json.dumps(body)
            pathlib.Path(self.attempts, folder, "delivery.json").write_text(text)
        self.transport, self.git = FakeTransport(), SetGit(at, **git)
        return cli.with_work(context(self.transport, self.git, self.attempts), self.work, path, RECORDS)


class HalfSetMainSpec(_SetsBase):
    def test_a_cut_that_would_leave_a_release_set_half_merged_is_refused_and_leaves_nothing(self):
        ctx = self.sets_ctx(PAIR, ONE, {D1: [CANDIDATE]})
        for argv in ([], ["--dry-run"]):
            with self.subTest(argv=argv):
                code, _, out, err = self._main(argv, ctx, real=True)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err, "release refused: release set pair would be left half-merged: p1 without p2; "
                                      "deliver the rest of the set first\n")
                self.assertEqual([call for call in self.git.calls if call[0] in ("merge", "push")], [])
                self.assertEqual((self.transport.puts, os.listdir(self.attempts)), ([], ["p1"]))
        sealed = os.path.join(self.attempts, "2026-11-29-release-v1.15.0")
        os.makedirs(sealed)
        write_json(os.path.join(sealed, BACKUP), _backup())
        self.assertEqual(self._main(["--restore", sealed], ctx, real=True)[::3], (0, ""))
        code, _, out, err = self._main([], self.sets_ctx(PAIR, BOTH, {D1: [CANDIDATE], D2: [CANDIDATE]}), real=True)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("release record:", out)


class RequireWholeSetsSpec(_SetsBase):
    HALF = "release set %s would be left half-merged: %s without %s; deliver the rest of the set first"

    def test_only_a_cut_that_splits_a_set_is_refused(self):
        two = [{"id": "a", "packets": ["p1", "p2"]}, {"id": "b", "packets": ["p3", "p4"]}]
        trio = [{"id": "trio", "packets": ["p1", "p2", "p3", "p4", "p5"]}]
        bad = {p: delivery(p, c) for p, c in zip(trio[0]["packets"], ("--output=x", D2, 5, D3, D1))}
        pair, fetch = self.HALF % ("pair", "p1", "p2"), ["fetch", "-q", "origin", "next", "main"]
        refused = (("its partner is undelivered", PAIR, ONE, {D1: [CANDIDATE]}, pair),
                   ("its partner is not at the candidate", PAIR, BOTH, {D1: [CANDIDATE], D2: []}, pair),
                   ("two sets are split", two, {"p1": delivery("p1", D1), "p3": delivery("p3", D3)},
                    {D1: [CANDIDATE], D3: [CANDIDATE]},
                    "; ".join((self.HALF % ("a", "p1", "p2"), self.HALF % ("b", "p3", "p4")))),
                   ("a commit not a SHA", trio, bad, {D2: [CANDIDATE], D3: [CANDIDATE], D1: [CANDIDATE, RELEASE_REF]},
                    self.HALF % ("trio", "p2, p4", "p1, p3")))
        for name, sets, delivered, at, message in refused:
            with self.subTest(refused=name):
                ctx = self.sets_ctx(sets, delivered, at)
                with self.assertRaises(rc.ReleaseError) as raised:
                    cli.require_whole_sets(ctx, CANDIDATE)
                self.assertEqual((str(raised.exception), self.git.calls[0]), (message, fetch))
                self.assertEqual([arg for call in self.git.calls for arg in call if "--output" in arg], [])
        passes = (("it is already on main", ONE, {D1: [CANDIDATE, RELEASE_REF]}),
                  ("no packet is at the candidate", ONE, {D1: []}),
                  ("both are at the candidate", BOTH, {D1: [CANDIDATE], D2: [CANDIDATE]}),
                  ("one is released", BOTH, {D1: [CANDIDATE, RELEASE_REF], D2: [CANDIDATE]}))
        for name, delivered, at in passes:
            with self.subTest(passes=name):
                self.assertIsNone(cli.require_whole_sets(self.sets_ctx(PAIR, delivered, at), CANDIDATE))
        small = [{"id": "solo", "packets": ["p1"]}, {"id": "none", "packets": []}]
        quiet = (("sets of one packet or none", small, ONE, CANDIDATE), ("no sets file", None, ONE, CANDIDATE),
                 ("a link to no file", "dangling", ONE, CANDIDATE), ("no attempts folder", PAIR, None, CANDIDATE),
                 ("no record is read", small, {"p1": "oops"}, CANDIDATE), ("a candidate not a SHA", PAIR, ONE, "HEAD"),
                 ("no delivered packet", PAIR, {"x": delivery("x", D1)}, CANDIDATE))
        for name, sets, delivered, candidate in quiet:  # nothing here reaches git, whatever the records say
            with self.subTest(quiet=name):
                ctx = self.sets_ctx(sets, delivered, {D1: [CANDIDATE]})
                self.assertIsNone(cli.require_whole_sets(ctx, candidate))
                self.assertEqual(self.git.calls, [])

    def test_what_the_set_check_cannot_read_or_ask_is_a_refusal(self):
        read, ask = "^release sets cannot be read: ", "^release sets cannot be checked: "
        no_id = {"commit": D1, "record_type": RECORDS["delivery_type"]}
        cases = (("not JSON", dict(sets=[], raw="{not json"), read + "Expecting"),
                 ("no sets", dict(sets=[], raw="{}"), read + "'sets'$"),
                 ("an entry not an object", dict(sets=["p1"]), read + "string indices"),
                 ("no id", dict(sets=[{"packets": []}]), read + "'id'$"),
                 ("no packets", dict(sets=[{"id": "x"}]), read + "'packets'$"),
                 ("packets not a list", dict(sets=[{"id": "x", "packets": "p1p2"}]), read + "a set's packets"),
                 ("a packet not a string", dict(sets=[{"id": "x", "packets": ["p1", 2]}]), read + "a set's packets"),
                 ("a record not JSON", dict(sets=PAIR, delivered={"p1": "oops"}), read + "Expecting"),
                 ("a record not an object", dict(sets=PAIR, delivered={"p1": "[]"}), read + "'list' object"),
                 ("a record without packet_id", dict(sets=PAIR, delivered={"p1": no_id}), read + "'packet_id'$"),
                 ("a failed fetch", dict(sets=PAIR, delivered=ONE, fetch_rc=1), ask + "fetch failed: fatal: no"),
                 ("a commit git does not know", dict(sets=PAIR, delivered=ONE, unknown=[D1]),
                  ask + "p1 " + D1[:12] + ": fatal: bad object$"))
        for name, arguments, message in cases:
            with self.subTest(case=name), self.assertRaisesRegex(rc.ReleaseError, message):
                cli.require_whole_sets(self.sets_ctx(**arguments), CANDIDATE)
        ctx = self.sets_ctx(PAIR, ONE)
        with self.assertRaisesRegex(rc.ReleaseError, read + r"\[Errno 21\]"):  # a sets file that is a folder
            cli.require_whole_sets(dataclasses.replace(ctx, sets=self.tmp), CANDIDATE)
        record = os.path.join(self.attempts, "p1", "delivery.json")
        os.remove(record)
        for target, errno_text in (("nowhere", "2"), (self.tmp, "21")):  # a record that is a dangling link, a folder
            os.symlink(target, record)
            with self.assertRaisesRegex(rc.ReleaseError, read + r"\[Errno %s\]" % errno_text):
                cli.require_whole_sets(ctx, CANDIDATE)
            os.remove(record)


class HalfSetPromiseSpec(unittest.TestCase):
    def test_the_release_page_and_the_tool_s_docstring_promise_the_half_set_refusal(self):
        page = " ".join(pathlib.Path(__file__).parent.parent.joinpath("stages", "07-release.md").read_text().split())
        step, check = page.split(" 5. A dry run")[0].split(" 4. The tool")[1], page.split("## Check")[1]
        for where, text in (("step 4", step), ("the Check", check), ("the docstring", " ".join(cli.__doc__.split()))):
            with self.subTest(where=where):
                self.assertIn("leave a release set half-merged", text)


if __name__ == "__main__":
    unittest.main()
