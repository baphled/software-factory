"""Behavioural specs for release_record: the staging directory, append-only log, atomic JSON, seal and rename
(ported from the first project's release tool; the attempts folder is the profile's now, so nothing here reads a
private configuration, and read_json is new: --restore reads a record back; so is pending, the records a
release refuses over).

Each test works in its own temporary attempts directory with a fixed clock, so the names and timestamps are
deterministic. The record primitives are what the release tool uses to leave an auditable trail of every
protection change and the published release. A pending record whose protection ``--restore`` put back is finalized
as ``restored``: renamed with its own day and sha12, whatever day the restore runs, and never over an earlier one.
A release with nothing to release keeps no record (``discard``), and a close is all or nothing (``copy`` then
``close``): what the close adds is written into a private copy of the record under a temporary name beside it, and
the copy takes the record's place only once it is complete.
"""
import errno
import hashlib
import json
import os
import shutil
import stat
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import release_record as rec
from release_record import (FAILED, LOG, RESTORED, SEAL, RecordError, close, copy, discard, finalize, is_pending,
                             log, pending, read_json, seal, start, write_json)

CLOCK = datetime(2026, 11, 30, 14, 5, 9, tzinfo=timezone.utc)
SHA12 = "9f327ee0ae01"
# How this workstation's attempts folder named its records on 2026-12-08, none of them pending: a dry run's, a
# refused dry run's, a refused release's, one renamed by hand, a release's, the gate's log and a delivery's.
RENAMED = ("2026-12-08-release-dryrun-3861898f38fe", "2026-12-08-release-dryrun-failed-2fa0f8eae571",
           "2026-12-08-release-failed-22cb290ea1ad", "2026-12-08-release-unsealed-3861898f38fe",
           "2026-12-08-release-v1.1.1", "2026-12-08-release-gate", "2026-12-08-a-delivery")


def _new_attempts(case):
    """A fresh temporary attempts directory, removed when the test ends."""
    tmp = tempfile.mkdtemp()
    case.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    attempts = os.path.join(tmp, "attempts")
    os.makedirs(attempts)
    return tmp, attempts


class ReadJsonSpec(unittest.TestCase):
    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_a_written_file_is_read_back(self):
        path = start(self.attempts, SHA12, CLOCK)
        write_json(path, "protection-backup.json", {"enforce_admins": {"enabled": True}})
        self.assertEqual(read_json(path, "protection-backup.json"), {"enforce_admins": {"enabled": True}})

    def test_a_missing_or_unreadable_file_is_a_record_error_naming_it(self):
        with open(os.path.join(self.tmp, "broken.json"), "w") as handle:
            handle.write("{not json")
        for path, name in ((self.tmp, "missing.json"), (self.tmp, "broken.json")):
            with self.subTest(name=name), self.assertRaises(RecordError) as caught:
                read_json(path, name)
            self.assertIn(name, str(caught.exception))


class StartSpec(unittest.TestCase):
    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_start_creates_a_pending_staging_dir_named_for_the_day_and_sha(self):
        path = start(self.attempts, SHA12, CLOCK)
        self.assertEqual(os.path.basename(path), "2026-11-30-release-pending-" + SHA12)
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o700)

    def test_start_refuses_an_existing_staging_dir_naming_what_holds_it(self):
        path = start(self.attempts, SHA12, CLOCK)
        with self.assertRaises(RecordError) as caught:
            start(self.attempts, SHA12, CLOCK)
        self.assertEqual(str(caught.exception), "staging directory already exists: %s (an unfinished or running "
                                                 "release of this candidate; if none is running, its backup is what "
                                                 "--restore reads)" % path)

    def test_start_refuses_a_name_that_is_not_a_commit_id_and_makes_nothing(self):
        for name in ("../../../x", "a/b", "", "x" * 13, ".."):
            with self.subTest(name=name):
                with self.assertRaises(RecordError):
                    start(self.attempts, name, CLOCK)
        self.assertEqual(os.listdir(self.attempts), [])
        self.assertEqual(os.listdir(os.path.dirname(self.attempts)), [os.path.basename(self.attempts)])


class PendingSpec(unittest.TestCase):
    """The records a release refuses over: anything named as ``start`` names a staging directory, which a release
    that did not end holds (its lift may still be in place). Every name a record ends with, and a delivery's or the
    gate's folder beside them, is not one."""

    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def _record(self, name):
        path = os.path.join(self.attempts, name)
        os.makedirs(path)
        write_json(path, SEAL, {"outcome": "released"})
        return path

    def test_only_what_start_named_pending_is_pending(self):
        for name in RENAMED:
            self._record(name)
        self.assertEqual(pending(self.attempts), [])
        staging = start(self.attempts, SHA12, CLOCK)
        self.assertEqual(pending(self.attempts), [staging])

    def test_the_caller_s_own_staging_directory_is_left_out_and_the_others_are_listed_sorted(self):
        mine = self._record("2026-11-30-release-pending-" + SHA12)
        earlier = self._record("2026-11-29-release-pending-000000000000")
        later = self._record("2026-12-01-release-pending-ffffffffffff")
        self.assertEqual(pending(self.attempts), [earlier, mine, later])
        self.assertEqual(pending(self.attempts, exclude=mine), [earlier, later])

    def test_an_entry_of_that_name_counts_whether_a_folder_or_a_file(self):
        path = os.path.join(self.attempts, "2026-11-29-release-pending-000000000000")
        with open(path, "w") as handle:
            handle.write("not a record")
        self.assertEqual(pending(self.attempts), [path])

    def test_is_pending_is_true_of_a_directory_start_named_only(self):
        """What --restore closes: a record directory on the pending name. An entry of that name that is a file (it
        refuses a release all the same) is not one, nor is a record once finalize renamed it."""
        staging = start(self.attempts, SHA12, CLOCK)
        self.assertTrue(is_pending(staging))
        for ended in RENAMED + ("2026-11-29-release-restored-" + SHA12,):
            self.assertFalse(is_pending(self._record(ended)), ended)
        file = os.path.join(self.attempts, "2026-11-29-release-pending-000000000000")
        with open(file, "w") as handle:
            handle.write("not a record")
        self.assertFalse(is_pending(file))
        finalize(staging, None, RESTORED, CLOCK)
        self.assertFalse(is_pending(os.path.join(self.attempts, "2026-11-30-release-restored-" + SHA12)))
        self.assertEqual(pending(self.attempts), [file])  # and it refuses no longer


class DiscardSpec(unittest.TestCase):
    """A release with nothing to release keeps no record: its staging directory is removed, and nothing else ever is."""

    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_discard_removes_a_staging_directory_on_the_pending_name(self):
        path = start(self.attempts, SHA12, CLOCK)
        log(path, "required checks from the protection of next: [Build]", CLOCK)
        discard(path)
        self.assertEqual(os.listdir(self.attempts), [])

    def test_a_record_holding_a_protection_backup_is_never_discarded(self):
        """The backup is what --restore puts back: a record holding one is evidence. Nothing to release comes before
        the backup is read, so no such record arises; the guard holds even if the order of prepare's checks changes."""
        path = start(self.attempts, SHA12, CLOCK)
        write_json(path, "protection-backup.json", {"a": 1})
        with self.assertRaises(RecordError) as caught:
            discard(path)
        self.assertEqual(str(caught.exception), "not discarding a record that holds protection-backup.json: " + path)
        self.assertEqual(sorted(os.listdir(path)), ["protection-backup.json"])

    def test_anything_else_is_refused_by_name_and_nothing_is_deleted(self):
        names = ["2026-11-30-release-failed-" + SHA12, "2026-11-30-release-v1.16.0",
                 "2026-11-30-release-restored-" + SHA12, "a-delivery"]
        for name in names:
            os.makedirs(os.path.join(self.attempts, name))
            with self.subTest(name=name), self.assertRaises(RecordError) as caught:
                discard(os.path.join(self.attempts, name))
            self.assertEqual(str(caught.exception), "only a staging directory on the pending name is discarded: "
                                                 + os.path.join(self.attempts, name))
        self.assertEqual(sorted(os.listdir(self.attempts)), sorted(names))


class CopyAndCloseSpec(unittest.TestCase):
    """The all-or-nothing close of a pending record: ``copy`` makes a private copy of it under a temporary name beside
    it (never a name a release refuses over), where the close writes what it adds; ``close`` then swaps the copy in
    under the name ``finalize`` gives a restored record and removes the former files. An OSError before the swap
    leaves the record as it was."""

    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)
        self.addCleanup(os.umask, os.umask(0))  # a permissive umask: a plain open() would make 0666

    def modes(self, path):
        return {name: stat.S_IMODE(os.stat(os.path.join(path, name)).st_mode) for name in sorted(os.listdir(path))}

    def test_copy_is_a_private_copy_of_the_record_s_files_under_a_temporary_name(self):
        record = start(self.attempts, SHA12, CLOCK)
        log(record, "the crash's line", CLOCK)
        write_json(record, "protection-backup.json", {"a": 1})
        working = copy(record)
        self.assertEqual((os.path.dirname(working), os.path.basename(working)[:len(rec.WORKING)]),
                         (self.attempts, rec.WORKING))
        self.assertEqual(sorted(os.listdir(working)), sorted([LOG, "protection-backup.json"]))
        self.assertEqual(self.modes(working), {LOG: 0o600, "protection-backup.json": 0o600})
        self.assertEqual(stat.S_IMODE(os.stat(working).st_mode), 0o700)
        for name in (LOG, "protection-backup.json"):
            with open(os.path.join(record, name), "rb") as source, open(os.path.join(working, name), "rb") as target:
                self.assertEqual(target.read(), source.read())
        self.assertEqual(pending(self.attempts), [record])  # the copy is on no pending name: nothing refuses over it
        # A second copy is another name: two never share one.
        self.assertNotEqual(copy(record), working)

    def test_close_swaps_the_copy_in_under_the_restored_name_and_nothing_of_the_former_record_is_left(self):
        record = start(self.attempts, SHA12, CLOCK)
        log(record, "the crash's line", CLOCK)
        working = copy(record)
        write_json(working, "protection-after.json", {"b": 2})
        seal(working, {"outcome": "restored"}, RESTORED)
        final = close(record, working, CLOCK)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-restored-" + SHA12)
        self.assertEqual((os.path.exists(record), os.path.exists(working)), (False, False))
        self.assertEqual(os.listdir(self.attempts), [os.path.basename(final)])  # no former copy left beside it
        self.assertEqual(sorted(os.listdir(final)), sorted([LOG, "protection-after.json", SEAL]))
        self.assertEqual(stat.S_IMODE(os.stat(final).st_mode), 0o700)
        with open(os.path.join(final, LOG), encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), ["2026-11-30T14:05:09Z the crash's line"])

    def test_a_clash_takes_the_next_free_name_as_finalize_does(self):
        earlier = os.path.join(self.attempts, "2026-11-30-release-restored-" + SHA12)
        os.makedirs(earlier)
        record = start(self.attempts, SHA12, CLOCK)
        final = close(record, copy(record), CLOCK)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-restored-" + SHA12 + "-2")
        self.assertEqual((sorted(os.listdir(self.attempts)), os.listdir(earlier)),
                         (sorted([os.path.basename(earlier), os.path.basename(final)]), []))

    def test_when_the_copy_cannot_take_the_name_the_record_is_put_back_as_it_was_and_the_copy_removed(self):
        record = start(self.attempts, SHA12, CLOCK)
        log(record, "the crash's line", CLOCK)
        working = copy(record)
        write_json(working, SEAL, {"outcome": "restored"})
        real = os.rename

        def failing(source, target):
            if source == working:
                raise OSError(errno.EIO, "Input/output error")
            return real(source, target)

        with mock.patch.object(os, "rename", failing), self.assertRaises(OSError) as caught:
            close(record, working, CLOCK)
        self.assertEqual(caught.exception.errno, errno.EIO)
        self.assertEqual((os.listdir(self.attempts), sorted(os.listdir(record))), ([os.path.basename(record)], [LOG]))
        self.assertEqual(pending(self.attempts), [record])  # on its pending name still: it refuses releases as before
        with open(os.path.join(record, LOG), encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), ["2026-11-30T14:05:09Z the crash's line"])

    def test_a_former_copy_that_cannot_be_removed_after_the_swap_is_a_record_error_naming_both(self):
        """The record is closed by then; what is left is a copy of its former files, which the owner's rule forbids
        keeping: the error says where it is."""
        record = start(self.attempts, SHA12, CLOCK)
        working = copy(record)
        final = os.path.join(self.attempts, "2026-11-30-release-restored-" + SHA12)
        aside = os.path.join(self.attempts, os.path.basename(working) + rec.ASIDE)
        with mock.patch.object(shutil, "rmtree", side_effect=OSError(errno.EACCES, "Permission denied")), \
                self.assertRaises(RecordError) as caught:
            close(record, working, CLOCK)
        self.assertEqual(str(caught.exception), "record closed as %s, but its former files could not be removed "
                                                "from %s: [Errno 13] Permission denied; delete them by hand"
                         % (final, aside))
        self.assertEqual((os.path.isdir(record), os.path.isdir(final), sorted(os.listdir(self.attempts))),
                         (False, True, sorted([os.path.basename(final), os.path.basename(aside)])))


class LogSpec(unittest.TestCase):
    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_log_appends_a_utc_timestamped_line(self):
        path = start(self.attempts, SHA12, CLOCK)
        log(path, "lifting protection", CLOCK)
        log(path, "pushing to main", CLOCK)
        lines = open(os.path.join(path, LOG), encoding="utf-8").read().splitlines()
        self.assertEqual(lines, ["2026-11-30T14:05:09Z lifting protection",
                                 "2026-11-30T14:05:09Z pushing to main"])


class PrivateFilesSpec(unittest.TestCase):
    """Every file of a record is the owner's alone (0600), whatever the umask gave or an earlier write left: the
    log appended to, each JSON file replaced and the seal; the folder is 0700."""

    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)
        self.addCleanup(os.umask, os.umask(0))  # a permissive umask: a plain open() would make 0666

    def modes(self, path):
        return {name: stat.S_IMODE(os.stat(os.path.join(path, name)).st_mode) for name in sorted(os.listdir(path))}

    def test_the_log_the_json_files_and_the_seal_are_owner_only_whatever_the_umask(self):
        path = start(self.attempts, SHA12, CLOCK)
        log(path, "lifting protection", CLOCK)
        log(path, "pushing to main", CLOCK)  # appended: not re-made, still the owner's alone
        write_json(path, "restore-put.json", {"a": 1})
        write_json(path, "restore-put.json", {"a": 2})  # replaced: the new file is 0600 too
        seal(path, {}, "released")
        self.assertEqual(self.modes(path), {LOG: 0o600, "restore-put.json": 0o600, SEAL: 0o600})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o700)

    def test_a_log_file_made_by_another_hand_is_made_private_when_the_log_is_appended_to(self):
        path = start(self.attempts, SHA12, CLOCK)
        with open(os.path.join(path, LOG), "w") as handle:
            handle.write("an earlier line\n")
        os.chmod(os.path.join(path, LOG), 0o644)
        log(path, "lifting protection", CLOCK)
        self.assertEqual(self.modes(path), {LOG: 0o600})
        with open(os.path.join(path, LOG), encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines(), ["an earlier line", "2026-11-30T14:05:09Z lifting protection"])

    def test_a_file_whose_mode_cannot_be_set_is_closed_and_the_error_is_raised(self):
        """Nothing is left open behind a failure: the descriptor of a file whose mode could not be made 0600 is
        closed before the error propagates."""
        path = start(self.attempts, SHA12, CLOCK)
        opened = len(os.listdir("/proc/self/fd"))  # Linux: this process's open descriptors
        with mock.patch.object(os, "fchmod", side_effect=OSError("no mode")), self.assertRaises(OSError):
            log(path, "lifting protection", CLOCK)
        self.assertEqual(len(os.listdir("/proc/self/fd")), opened)


class WriteJsonSpec(unittest.TestCase):
    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_json_is_written_and_readable(self):
        path = start(self.attempts, SHA12, CLOCK)
        write_json(path, "main-protection-backup.json", {"enforce_admins": True})
        self.assertEqual(json.load(open(os.path.join(path, "main-protection-backup.json"))),
                         {"enforce_admins": True})

    def test_json_file_is_owner_only(self):
        path = start(self.attempts, SHA12, CLOCK)
        write_json(path, "restore-put.json", {"a": 1})
        mode = stat.S_IMODE(os.stat(os.path.join(path, "restore-put.json")).st_mode)
        self.assertEqual(mode, 0o600)

    def test_no_temporary_file_is_left_behind(self):
        path = start(self.attempts, SHA12, CLOCK)
        write_json(path, "restore-put.json", {"a": 1})
        self.assertEqual([n for n in os.listdir(path) if n.endswith(".tmp")], [])


class SealSpec(unittest.TestCase):
    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_seal_lists_a_sha256_for_every_file_except_itself(self):
        path = start(self.attempts, SHA12, CLOCK)
        log(path, "started", CLOCK)
        write_json(path, "main-protection-after.json", {"enforce_admins": True})
        seal(path, {"merge_sha": "c42f0ec3"}, "released")
        record = json.load(open(os.path.join(path, SEAL)))
        self.assertEqual(set(record["files"]), {LOG, "main-protection-after.json"})
        self.assertEqual(record["observed"], {"merge_sha": "c42f0ec3"})
        self.assertEqual(record["outcome"], "released")
        self.assertNotIn(SEAL, record["files"])

    def test_seal_digests_match_the_file_bytes(self):
        path = start(self.attempts, SHA12, CLOCK)
        write_json(path, "restore-put.json", {"a": 1})
        seal(path, {}, "released")
        record = json.load(open(os.path.join(path, SEAL)))
        raw = open(os.path.join(path, "restore-put.json"), "rb").read()
        self.assertEqual(record["files"]["restore-put.json"], hashlib.sha256(raw).hexdigest())


class FinalizeSpec(unittest.TestCase):
    def setUp(self):
        self.tmp, self.attempts = _new_attempts(self)

    def test_a_released_record_is_renamed_to_the_version(self):
        path = start(self.attempts, SHA12, CLOCK)
        final = finalize(path, "v1.16.0", "released", CLOCK)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")
        self.assertTrue(os.path.isdir(final))
        self.assertFalse(os.path.exists(path))

    def test_a_failed_record_is_renamed_with_the_sha(self):
        path = start(self.attempts, SHA12, CLOCK)
        final = finalize(path, None, FAILED, CLOCK)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-failed-" + SHA12)

    def test_finalize_refuses_an_existing_target(self):
        path = start(self.attempts, SHA12, CLOCK)
        os.makedirs(os.path.join(self.attempts, "2026-11-30-release-v1.16.0"))
        with self.assertRaises(RecordError):
            finalize(path, "v1.16.0", "released", CLOCK)

    def test_a_second_and_a_third_refusal_of_one_candidate_keep_the_earlier_records(self):
        """The pending name is free again once a record is sealed, and each refusal is a record of its own."""
        names = []
        for _ in range(3):
            names.append(os.path.basename(finalize(start(self.attempts, SHA12, CLOCK), None, FAILED, CLOCK)))
        self.assertEqual(names, ["2026-11-30-release-failed-" + SHA12, "2026-11-30-release-failed-" + SHA12 + "-2",
                                 "2026-11-30-release-failed-" + SHA12 + "-3"])
        self.assertEqual(sorted(os.listdir(self.attempts)), sorted(names))

    def test_a_restored_pending_record_keeps_its_own_day_and_sha_and_a_clash_takes_2_3(self):
        """A pending record whose protection --restore put back is closed as `restored`: the day and the sha12 of the
        name it held (the release it was started for, whatever day the restore runs), and `-2`, `-3`... when an earlier
        close of that record left one, as for a failed record: none is replaced."""
        later = CLOCK + timedelta(days=2, hours=3)
        final = finalize(start(self.attempts, SHA12, CLOCK), None, RESTORED, later)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-restored-" + SHA12)
        names = []
        for _ in range(2):
            names.append(os.path.basename(finalize(start(self.attempts, SHA12, CLOCK), None, RESTORED, later)))
        self.assertEqual(names, ["2026-11-30-release-restored-" + SHA12 + "-2",
                                 "2026-11-30-release-restored-" + SHA12 + "-3"])
        self.assertEqual(sorted(os.listdir(self.attempts)), sorted([os.path.basename(final)] + names))
        for name in names:  # the pending name is free again, as after a failed record
            self.assertNotIn("pending", name)

    def test_a_failed_record_keeps_the_day_of_its_refusal_as_before(self):
        """Only the restored outcome reads the day from the pending name: a refusal is named for its own day."""
        later = CLOCK + timedelta(days=2)
        final = finalize(start(self.attempts, SHA12, CLOCK), None, FAILED, later)
        self.assertEqual(os.path.basename(final), "2026-12-02-release-failed-" + SHA12)

    def test_only_a_pending_record_is_closed_as_restored(self):
        """A record that is not on the pending name is refused, named, and renamed nothing."""
        for name in ("2026-11-30-release-failed-" + SHA12, "2026-11-30-release-v1.16.0", "a-delivery"):
            path = os.path.join(self.attempts, name)
            os.makedirs(path)
            with self.assertRaises(RecordError) as caught:
                finalize(path, None, RESTORED, CLOCK)
            self.assertEqual(str(caught.exception), "only a pending record is closed as restored: " + path)
        self.assertEqual(sorted(os.listdir(self.attempts)),
                         sorted(["2026-11-30-release-failed-" + SHA12, "2026-11-30-release-v1.16.0", "a-delivery"]))


if __name__ == "__main__":
    unittest.main()
