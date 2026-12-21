"""Behavioural specs for release_cut: the pure guards, the always-run restore/seal/finalize and the full
orchestration, including a regression test for every guard that protects the release branch (ported from the
first project's release tool; the profile's contexts, the worktree gate and a forge that cannot protect a branch
are the additions).

The orchestration specs drive ``cut`` with a fake transport and a fake git runner over a real temporary record
directory. Each guard (integration tip, not already on the release branch, restorable backup, green CI,
something releasable, two-parent merge, push, tag matches the release commit, published assets) has a spec that
refuses when it is violated, and the protection-affecting refusals assert that nothing was lifted or that the
lift was restored. A branch the forge cannot protect (403, 404) is released without a lift or a restore, and the
record says so. A release branch whose protection holds nothing to lift (no review rule, admins not enforced: this
repository's own main) is released without a put, read back after the release, and the record names it; an
integration branch whose protection names no required check leaves the checks to the profile, as a forge that
cannot protect it does. A pending record of a release that did not end refuses prepare before anything is read or
kept, naming the record and the restore command. The version is read from the fake ``chore(release)`` commit,
never set.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import release_cut as rc
import release_protection as prot
import release_git as rgit
import release_record as rec
from release_cut import (Context, ReleaseError, RestoreMismatch, ci_green, cut, has_releasable, release_contexts,
                         restore)
from release_git import NothingToMerge, Result
from release_record import (AFTER, BACKUP, LOG, RESTORE, SEAL, UNAVAILABLE, log, read_json, seal, start)
from release_transport import ProtectionUnavailable, TransportError
from test_release_tool_forge import LIGHT, PR_REQUIRED

CLOCK = datetime(2026, 11, 30, 18, 0, 0, tzinfo=timezone.utc)
CANDIDATE = "a1b2c3d4" * 5  # 40 hex, the integration tip
OTHER = "b" * 40
OLD_MAIN, MERGE, BOT = "f" * 40, "e" * 40, "d" * 40
ASSETS = ["tool-linux-amd64"]
ADMISSION = "example/merge-admission"
UPGRADE = "the forge answers 403: upgrade to GitHub Pro or make the repository public"


def _backup():
    return {"required_status_checks": {"strict": True, "contexts": ["Build"]},
            "required_pull_request_reviews": {"required_approving_review_count": 1},
            "enforce_admins": {"enabled": True}, "restrictions": None,
            "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
            "required_conversation_resolution": {"enabled": True}, "required_linear_history": {"enabled": False}}


def context(transport, git, attempts, required=("Build",), pr_only=(), clock=lambda: CLOCK):
    return Context(repo="o/r", integration_branch="next", release_branch="main", remote="origin", attempts=attempts,
                   required=required, pr_only=pr_only, transport=transport, git=git, now=clock)


class FakeTransport:
    """Answers the integration branch with `contexts` and the release branch with the backup, then the read
    back; a branch named in `unavailable` is one the forge cannot protect; `contexts=None` answers the
    integration branch with LIGHT, a protection that names no required check. `assets` is what the release
    publishes; `put_fails` makes the n-th protection PUT raise; the Release workflow run on a pushed merge is
    completed, with `run_conclusion`."""

    def __init__(self, read_back=None, tag_ok=True, next_tip=CANDIDATE, backup=None, contexts=("Build",),
                 unavailable=(), assets=ASSETS, put_fails=None, run_conclusion="success"):
        self.read_back = read_back if read_back is not None else _backup()
        self.first = backup if backup is not None else _backup()
        self.calls = 0
        self.puts = []
        self.tag_ok = tag_ok
        self.next_tip = next_tip
        self.contexts = contexts
        self.unavailable = unavailable
        self.assets = assets
        self.put_fails = put_fails
        self.run_conclusion = run_conclusion

    def release_runs(self, repo, head_sha):
        return [{"name": "Release", "status": "completed", "conclusion": self.run_conclusion}]

    def get_protection(self, repo, branch):
        if branch in self.unavailable:
            raise ProtectionUnavailable("%s: %s" % (branch, UPGRADE))
        if branch == "next":
            return dict(LIGHT) if self.contexts is None else {
                "required_status_checks": {"contexts": list(self.contexts)}}
        self.calls += 1
        return self.first if self.calls == 1 else self.read_back

    def put_protection(self, repo, branch, body):
        self.puts.append((branch, body))
        if self.put_fails == len(self.puts):
            raise RuntimeError("gh: HTTP 500")

    def combined_status(self, repo, sha):
        return {"statuses": [{"context": "Build", "state": "success"}]}

    def check_runs(self, repo, sha):
        return []

    def api(self, repo, branch):
        return ("o/r", self.next_tip if branch == "next" else OLD_MAIN)

    def tag_sha(self, repo, tag):
        return BOT if self.tag_ok else "wrongsha"

    def release_assets(self, repo, tag):
        return list(self.assets)


class FakeGit:
    """A release worktree on main at OLD_MAIN: a merge makes HEAD MERGE, a push makes the remote's main BOT
    with the `bot` subject on top. `merge_rc`, `push_rc`, `on_main`, `branch` and `status` are the failures."""

    def __init__(self, messages="feat: a thing\x00fix: another\x00", bot="chore(release): 1.16.0",
                 merge_rc=0, parents="m o c", push_rc=0, on_main=False, branch="main", status=""):
        self.messages, self.bot, self.merge_rc = messages, bot, merge_rc
        self.parents, self.push_rc, self.on_main = parents, push_rc, on_main
        self.branch, self.status = branch, status
        self.merged = self.pushed = False
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        head, remote_main = (MERGE if self.merged else OLD_MAIN), (BOT if self.pushed else OLD_MAIN)
        if args[0] == "merge-base":
            commit, ref = args[2], args[3]
            if ref == "refs/remotes/origin/main" and commit == CANDIDATE:
                return Result(0 if self.on_main else 1, "", "")
            return Result(0, "", "")
        if args[0] == "merge":
            if args[1] == "--abort":
                return Result(0, "", "")
            if self.merge_rc:
                return Result(self.merge_rc, "", "conflict")
            self.merged = True
            return Result(0, "", "")
        if args[0] == "push":
            if self.push_rc:
                return Result(self.push_rc, "", "rejected")
            self.pushed = True
            return Result(0, "", "")
        if args[0] == "rev-parse":
            return Result(0, remote_main if args[1] == "refs/remotes/origin/main" else head, "")
        if args[0] == "rev-list":
            if args[1] == "--parents":
                return Result(0, self.parents, "")
            if args[1].startswith("--format"):
                return Result(0, self.messages, "")
            return Result(0, CANDIDATE, "")
        if args[0] == "log":
            return Result(0, self.bot if self.pushed else "Merge branch 'next' into main for release", "")
        if args[0] == "branch":
            return Result(0, self.branch, "")
        if args[0] == "status":
            return Result(0, self.status, "")
        return Result(0, "", "")


class GuardSpec(unittest.TestCase):
    def test_ci_green_requires_every_required_context_success(self):
        self.assertTrue(ci_green(["Build"], [{"context": "Build", "state": "success"}], []))
        self.assertFalse(ci_green(["Build", "Test"], [{"context": "Build", "state": "success"}], []))

    def test_ci_green_reads_check_runs_and_needs_at_least_one_required(self):
        self.assertTrue(ci_green(["Build"], [], [{"name": "Build", "conclusion": "success"}]))
        self.assertFalse(ci_green([], [], []))

    def test_releasable_detects_feat_fix_breaking_bang_and_footer(self):
        self.assertTrue(has_releasable(["feat: x"]))
        self.assertTrue(has_releasable(["fix(scope): y"]))
        self.assertTrue(has_releasable(["refactor!: z"]))
        self.assertTrue(has_releasable(["docs!: drop thing"]))
        self.assertTrue(has_releasable(["chore: bump\n\nBREAKING CHANGE: drops the old api"]))

    def test_non_releasable_only_is_false(self):
        self.assertFalse(has_releasable(["docs: d", "chore: c", "test: t"]))

    def test_a_mere_mention_of_breaking_change_is_not_releasable(self):
        self.assertFalse(has_releasable(["docs: explain the BREAKING CHANGE policy"]))


LIVE = ["Test (ubuntu-latest)", "Build", ADMISSION]


class ReleaseContextsSpec(unittest.TestCase):
    def test_only_the_exact_name_is_removed(self):
        self.assertEqual(release_contexts(["Build", "Build (macos-latest)", "build"], ("Build",)),
                         ["Build (macos-latest)", "build"])

    def test_the_admission_context_is_removed_by_exact_name(self):
        self.assertEqual(release_contexts(LIVE, (ADMISSION,)), ["Test (ubuntu-latest)", "Build"])

    def test_no_admission_context_leaves_the_protection_unchanged(self):
        self.assertEqual(release_contexts(LIVE, ()), LIVE)

    def test_an_admission_context_the_protection_does_not_require_leaves_every_context(self):
        self.assertEqual(release_contexts(["Build"], (ADMISSION,)), ["Build"])

    def test_a_prefix_case_variant_or_glob_never_excludes(self):
        for name in ("example/", "Example/merge-admission", "example/*"):
            with self.subTest(name=name):
                self.assertEqual(release_contexts(LIVE, (name,)), LIVE)


class _Staged(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.attempts = os.path.join(self.tmp, "attempts")
        os.makedirs(self.attempts)

    def _ctx(self, transport, git, **kwargs):
        return context(transport, git, self.attempts, **kwargs)

    def _record(self, name):
        return os.path.join(self.attempts, name)

    def _failed(self):
        return self._record("2026-11-30-release-failed-" + CANDIDATE[:12])

    def _released(self):
        return self._record("2026-11-30-release-v1.16.0")

    def _lines(self, record):
        with open(os.path.join(record, LOG), encoding="utf-8") as handle:
            return handle.read().splitlines()


class _ReadBack:
    def __init__(self, body):
        self.body = body

    def put_protection(self, repo, branch, body):
        pass

    def get_protection(self, repo, branch):
        return self.body


class RestoreSpec(_Staged):
    def test_a_matching_read_back_records_and_does_not_raise(self):
        staging = start(self.attempts, "abc", CLOCK)
        restore(self._ctx(_ReadBack(_backup()), FakeGit()), staging, _backup())
        self.assertTrue(os.path.exists(os.path.join(staging, AFTER)))

    def test_a_differing_read_back_raises_restore_mismatch(self):
        staging = start(self.attempts, "abc", CLOCK)
        drift = _backup()
        drift["enforce_admins"] = {"enabled": False}
        with self.assertRaises(RestoreMismatch):
            restore(self._ctx(_ReadBack(drift), FakeGit()), staging, _backup())

    def test_nothing_is_put_for_a_branch_the_forge_could_not_protect_and_the_vacuous_check_is_logged(self):
        staging = start(self.attempts, "abc", CLOCK)
        transport = FakeTransport()
        restore(self._ctx(transport, FakeGit()), staging, None)
        self.assertEqual(transport.puts, [])
        self.assertEqual(self._lines(staging), ["2026-11-30T18:00:00Z nothing restored: protection was "
                                                "unavailable; the read-back equal check is vacuous (match=True)"])


class CutHappySpec(_Staged):
    def test_happy_path_releases_restores_pushes_and_names_the_version(self):
        transport, git = FakeTransport(), FakeGit()
        final = cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")
        self.assertEqual([branch for branch, _ in transport.puts], ["main", "main"])  # lift then restore
        self.assertIs(transport.puts[0][1]["enforce_admins"], False)
        self.assertIs(transport.puts[1][1]["enforce_admins"], True)
        self.assertTrue(any(call[0] == "push" for call in git.calls))
        with open(os.path.join(final, SEAL), encoding="utf-8") as handle:
            seal_json = json.load(handle)
        self.assertEqual((seal_json["observed"], seal_json["outcome"]),
                         ({"candidate": CANDIDATE, "outcome": "released", "protection": "restored"}, "released"))
        self.assertEqual(sorted(os.listdir(final)), sorted([AFTER, LOG, BACKUP, RESTORE, SEAL]))

    def test_a_candidate_without_merge_admission_is_green_once_excluded(self):
        transport, git = FakeTransport(contexts=["Build", ADMISSION]), FakeGit()
        final = cut(self._ctx(transport, git, pr_only=(ADMISSION,)), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual(len(transport.puts), 2)
        self.assertTrue(any(line.endswith("required checks from the protection of next: [Build]")
                            for line in self._lines(final)))

    def test_a_project_that_declares_no_asset_is_released_on_its_bot_commit_and_tag_alone(self):
        transport = FakeTransport(assets=())
        final = cut(self._ctx(transport, FakeGit()), CANDIDATE, [], lambda s: None)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")


class CutUnavailableSpec(_Staged):
    """A forge that cannot protect a branch (a free private plan answers 403, an unprotected branch 404)."""

    def test_a_release_branch_the_forge_cannot_protect_is_released_without_a_lift_or_a_restore(self):
        transport, git = FakeTransport(unavailable=("main",)), FakeGit()
        final = cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")
        self.assertEqual(transport.puts, [])
        self.assertTrue(any(call[0] == "push" for call in git.calls))
        self.assertEqual(read_json(final, UNAVAILABLE), {"branch": "main", "reason": "main: " + UPGRADE})
        with open(os.path.join(final, SEAL), encoding="utf-8") as handle:
            observed = json.load(handle)["observed"]
        self.assertEqual(observed["protection"], "unavailable")
        self.assertNotIn(BACKUP, os.listdir(final))
        self.assertEqual(self._lines(final)[1:3], [
            "2026-11-30T18:00:00Z protection unavailable (main: %s): nothing is lifted or restored" % UPGRADE,
            "2026-11-30T18:00:00Z prepared candidate " + CANDIDATE])

    def test_a_failure_after_the_push_of_such_a_release_is_recorded_failed_with_the_protection_unavailable(self):
        transport, git = FakeTransport(unavailable=("main",), tag_ok=False), FakeGit()
        with self.assertRaises(ReleaseError):
            cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        failed = self._failed()
        with open(os.path.join(failed, SEAL), encoding="utf-8") as handle:
            observed = json.load(handle)["observed"]
        self.assertEqual((observed["outcome"], observed["protection"]), ("failed", "unavailable"))

    def test_when_the_integration_branch_cannot_be_protected_the_profile_s_checks_are_the_required_ones(self):
        transport, git = FakeTransport(unavailable=("main", "next")), FakeGit()
        transport.combined_status = lambda repo, sha: {"statuses": [{"context": "Build", "state": "success"},
                                                                     {"context": "Test (pipeline)", "state": "success"}]}
        final = cut(self._ctx(transport, git, required=("Build", "Test (pipeline)")), CANDIDATE, ASSETS, lambda s: None)
        self.assertTrue(any(line.endswith("required checks are the profile's [Build, Test (pipeline)]: protection "
                                          "unavailable (next: %s)" % UPGRADE) for line in self._lines(final)))
        self.assertTrue(os.path.basename(final).endswith("-release-v1.16.0"))

    def test_and_a_red_one_of_them_still_refuses_before_any_lift(self):
        transport, git = FakeTransport(unavailable=("next",)), FakeGit()
        transport.combined_status = lambda repo, sha: {"statuses": [{"context": "Build", "state": "failure"}]}
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("[Build]", str(caught.exception))
        self.assertEqual(transport.puts, [])
        self.assertEqual(os.listdir(self.attempts), [os.path.basename(self._failed())])

    def test_with_no_check_in_the_profile_the_candidate_is_refused_as_unchecked(self):
        transport, git = FakeTransport(unavailable=("next",)), FakeGit()
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, git, required=()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("no required checks configured", str(caught.exception))


class CutNothingToLiftSpec(_Staged):
    """A release branch whose protection holds nothing to lift (this repository's own main: no review rule, admins
    not enforced, no required checks): nothing is put, the protection is read back after the release and compared
    with the backup, and the record names it. A review rule, even one that asks for no approval, keeps the strict
    model. An integration branch whose protection names no required check leaves the checks to the profile."""

    LIFTED = ("2026-11-30T18:00:00Z protection present, nothing to lift (main: no review rule, admins not enforced): "
              "nothing is put; it is read back after the release")
    READ_BACK = "2026-11-30T18:00:00Z nothing to lift; protection read back after the release; match="

    def _light(self, **kwargs):
        return FakeTransport(backup=LIGHT, read_back=LIGHT, **kwargs)

    def _observed(self, record):
        with open(os.path.join(record, SEAL), encoding="utf-8") as handle:
            return json.load(handle)["observed"]

    def test_nothing_is_put_and_the_protection_is_read_back_after_the_release(self):
        transport, git = self._light(), FakeGit()
        final = cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")
        self.assertEqual(transport.puts, [])
        self.assertEqual((read_json(final, BACKUP), read_json(final, AFTER)), (LIGHT, LIGHT))
        self.assertEqual(sorted(os.listdir(final)), sorted([AFTER, BACKUP, LOG, SEAL]))  # no restore payload: none sent
        self.assertEqual(self._observed(final),
                         {"candidate": CANDIDATE, "outcome": "released", "protection": "nothing to lift"})
        self.assertTrue(any(call[0] == "push" for call in git.calls))
        self.assertEqual(self._lines(final), [
            "2026-11-30T18:00:00Z required checks from the protection of next: [Build]",
            self.LIFTED, "2026-11-30T18:00:00Z prepared candidate " + CANDIDATE,
            "2026-11-30T18:00:00Z published merge " + MERGE, "2026-11-30T18:00:00Z verified v1.16.0",
            self.READ_BACK + "True"])

    def test_a_drift_read_back_after_the_release_is_a_restore_mismatch_and_nothing_was_put(self):
        drift = dict(LIGHT, allow_deletions={"url": "https://api.github.com/...", "enabled": True})
        with self.assertRaises(RestoreMismatch) as caught:
            cut(self._ctx(FakeTransport(backup=LIGHT, read_back=drift), FakeGit()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("first differing field: allow_deletions", str(caught.exception))
        released = self._released()  # the release itself succeeded; the record says the read back drifted
        self.assertEqual(self._observed(released),
                         {"candidate": CANDIDATE, "outcome": "released", "protection": "mismatch"})
        self.assertEqual(read_json(released, AFTER), drift)
        self.assertEqual(self._lines(released)[-1], self.READ_BACK + "False diff=allow_deletions")

    def test_a_protection_that_vanishes_after_the_release_is_a_mismatch(self):
        transport = self._light()
        read = transport.get_protection

        def get(repo, branch):  # the backup was read; the next read of main finds no protection at all
            if branch == "main" and transport.calls:
                raise ProtectionUnavailable("main: the forge answers 404: the branch is not protected")
            return read(repo, branch)

        transport.get_protection = get
        with self.assertRaises(RestoreMismatch) as caught:
            cut(self._ctx(transport, FakeGit()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("restore failed: main: the forge answers 404", str(caught.exception))
        self.assertEqual(self._observed(self._released())["protection"], "mismatch")

    def test_a_failure_after_the_push_still_reads_it_back_and_records_nothing_to_lift(self):
        transport, git = self._light(tag_ok=False), FakeGit()
        with self.assertRaises(ReleaseError):
            cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual(transport.puts, [])
        failed = self._failed()
        self.assertEqual(self._observed(failed),
                         {"candidate": CANDIDATE, "outcome": "failed", "protection": "nothing to lift"})
        self.assertIn(AFTER, os.listdir(failed))

    def test_reviews_with_admins_not_enforced_are_still_lifted_and_restored(self):
        mixed = dict(LIGHT, required_pull_request_reviews=PR_REQUIRED)
        transport = FakeTransport(backup=mixed, read_back=mixed)
        final = cut(self._ctx(transport, FakeGit()), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual([branch for branch, _ in transport.puts], ["main", "main"])
        lift, restore = [body for _, body in transport.puts]
        self.assertIsNone(lift["required_pull_request_reviews"])
        self.assertIs(lift["enforce_admins"], False)
        self.assertEqual((restore, read_json(final, AFTER)), (prot.restore_payload(mixed), mixed))
        self.assertEqual(self._observed(final)["protection"], "restored")
        self.assertIn("2026-11-30T18:00:00Z lifted protection on main", self._lines(final))

    def test_an_integration_branch_whose_protection_names_no_check_leaves_the_checks_to_the_profile(self):
        transport = FakeTransport(contexts=None)
        final = cut(self._ctx(transport, FakeGit(), required=("Build",)), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual(self._lines(final)[0],
                         "2026-11-30T18:00:00Z required checks are the profile's [Build]: the protection of next "
                         "names no required check")
        self.assertEqual(len(transport.puts), 2)  # the release branch's own protection is strict: lifted and restored

    def test_and_a_red_one_of_the_profile_s_checks_still_refuses_before_any_put(self):
        transport = FakeTransport(contexts=None)
        transport.combined_status = lambda repo, sha: {"statuses": [{"context": "Build", "state": "failure"}]}
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, FakeGit(), required=("Build",)), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("candidate not green on required checks [Build]", str(caught.exception))
        self.assertEqual(transport.puts, [])

    def test_and_no_check_in_the_profile_refuses_the_candidate_as_unchecked(self):
        transport = FakeTransport(contexts=None)
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, FakeGit(), required=()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("no required checks configured", str(caught.exception))
        self.assertEqual(transport.puts, [])


class CutPendingRecordSpec(_Staged):
    """A pending record of a release that did not end (a crash after its lift, which no ``finally`` covers) refuses
    prepare first: that release may have left the release branch lifted, and the next release would read the lifted
    protection as its own backup. The refusal names the record and the command that puts its protection back, and
    leaves the record as it was. ``start`` refuses the same candidate the same day itself."""

    OTHER_DAY = "2026-11-29-release-pending-" + OTHER[:12]
    SAME_DAY = "2026-11-30-release-pending-" + OTHER[:12]

    def _pending(self, name):
        """A pending record as a crash after the lift leaves it: the backup and a log that ends at the lift."""
        path = self._record(name)
        os.makedirs(path)
        with open(os.path.join(path, BACKUP), "w", encoding="utf-8") as handle:
            json.dump(_backup(), handle)
        with open(os.path.join(path, LOG), "w", encoding="utf-8") as handle:
            handle.write("2026-11-29T18:00:01Z lifted protection on main\n")
        return path, sorted(os.listdir(path))

    def _refuses(self, *names):
        kept = [self._pending(name) for name in names]
        transport, git = FakeTransport(), FakeGit()
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual((transport.puts, transport.calls, git.calls), ([], 0, []))  # refused before anything ran
        for path, files in kept:  # named, with the command that puts its protection back, and left as it was
            self.assertIn("make release-restore RECORD=" + path, str(caught.exception))
            self.assertEqual(sorted(os.listdir(path)), files)
        names_left = sorted(os.listdir(self.attempts))
        self.assertEqual(names_left, sorted(list(names) + [os.path.basename(self._failed())]))  # a failed record
        self.assertNotIn(BACKUP, os.listdir(self._failed()))  # the lifted protection was not kept as a backup
        return str(caught.exception)

    def _fresh(self):
        shutil.rmtree(self.attempts, ignore_errors=True)
        os.makedirs(self.attempts)

    def test_a_pending_record_of_another_day_or_another_candidate_refuses_first_naming_the_restore_command(self):
        for name in (self.OTHER_DAY, self.SAME_DAY):
            with self.subTest(name=name):
                self._fresh()
                message = self._refuses(name)
                self.assertIn("unfinished release: a release that did not end may have left main lifted", message)
                self.assertIn("That command closes the record as restored when the read-back equals the backup, "
                              "and the release goes on; until then it refuses every release", message)
                self.assertNotIn("renamed", message)  # nobody renames a record by hand: the restore closes it

    def test_every_pending_record_is_named(self):
        message = self._refuses(self.SAME_DAY, self.OTHER_DAY)
        first = message.index("make release-restore RECORD=" + self._record(self.OTHER_DAY))
        second = message.index("make release-restore RECORD=" + self._record(self.SAME_DAY))
        self.assertLess(first, second)  # sorted, so the earliest comes first

    def test_released_failed_unsealed_and_dry_run_records_do_not_block(self):
        """The names a record ends with (released, failed, a second refusal's, a dry run's of this very candidate, a
        refused dry run's) and one renamed by hand as unsealed, as this workstation's attempts folder holds them."""
        for name in ("2026-11-29-release-v1.15.0", "2026-11-29-release-failed-" + OTHER[:12],
                     "2026-11-29-release-failed-" + OTHER[:12] + "-2", "2026-11-29-release-unsealed-" + OTHER[:12],
                     "2026-11-30-release-dryrun-" + CANDIDATE[:12],
                     "2026-11-30-release-dryrun-failed-" + CANDIDATE[:12]):
            os.makedirs(self._record(name))
        final = cut(self._ctx(FakeTransport(), FakeGit()), CANDIDATE, ASSETS, lambda s: None)  # its own pending
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")  # staging directory is not one


class CutRefusalSpec(_Staged):
    def _refuses(self, transport, git, assets=ASSETS, error=Exception, **kwargs):
        with self.assertRaises(error):
            cut(self._ctx(transport, git, **kwargs), CANDIDATE, assets, lambda s: None)

    def test_a_candidate_that_is_not_the_integration_tip_is_refused_before_lift(self):
        transport = FakeTransport(next_tip=OTHER)
        self._refuses(transport, FakeGit(), error=ReleaseError)
        self.assertEqual(transport.puts, [])

    def test_a_candidate_already_on_the_release_branch_is_nothing_to_release_before_lift_and_no_record(self):
        """The candidate is on main already: release_git's NothingToMerge, one of the two nothing-to-release errors;
        nothing is lifted, and the staging record is removed, so nothing refuses the next release."""
        transport = FakeTransport()
        self._refuses(transport, FakeGit(on_main=True), error=rgit.NothingToMerge)
        self.assertEqual((transport.puts, os.listdir(self.attempts)), ([], []))

    def _refuses_a_worktree(self, git):
        transport = FakeTransport()
        self._refuses(transport, git)
        self.assertEqual(transport.puts, [])
        self.assertEqual(os.listdir(self.attempts), [os.path.basename(self._failed())])

    def test_a_worktree_on_another_branch_is_refused_before_lift_and_recorded_failed(self):
        self._refuses_a_worktree(FakeGit(branch="feature/x"))

    def test_a_dirty_worktree_is_refused_before_lift_and_recorded_failed(self):
        self._refuses_a_worktree(FakeGit(status=" M README.md"))

    def test_an_unrestorable_backup_is_refused_before_lift(self):
        """One a restore could not reproduce: restrictions the PUT would drop, or no enforce_admins to read the lift
        decision from. A backup with no review rule is restorable (nothing to null), so it is not refused."""
        restricted = dict(_backup(), restrictions={"users": ["someone"]})
        unreadable = dict(_backup())
        del unreadable["enforce_admins"]
        for broken in (restricted, unreadable):
            with self.subTest(broken=sorted(broken)):
                transport = FakeTransport(backup=broken)
                self._refuses(transport, FakeGit())
                self.assertEqual(transport.puts, [])

    def test_red_ci_is_refused_before_lift_and_names_the_context(self):
        transport = FakeTransport()
        transport.combined_status = lambda repo, sha: {"statuses": [{"context": "Build", "state": "failure"}]}
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, FakeGit()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("Build", str(caught.exception))
        self.assertEqual(transport.puts, [])

    def test_a_forge_that_lists_no_statuses_refuses_as_unchecked_not_a_traceback(self):
        transport = FakeTransport()
        transport.combined_status = lambda repo, sha: {"statuses": None}
        transport.check_runs = lambda repo, sha: None
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, FakeGit()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("candidate not green on required checks [Build]", str(caught.exception))
        self.assertEqual(transport.puts, [])

    def test_excluding_every_context_is_refused_before_lift(self):
        transport = FakeTransport(contexts=[ADMISSION])
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, FakeGit(), pr_only=(ADMISSION,)), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("no required checks configured", str(caught.exception))
        self.assertEqual(transport.puts, [])

    def test_a_red_build_is_still_refused_after_exclusion(self):
        transport = FakeTransport(contexts=["Build", ADMISSION])
        transport.combined_status = lambda repo, sha: {"statuses": [{"context": "Build", "state": "failure"}]}
        with self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(transport, FakeGit(), pr_only=(ADMISSION,)), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("Build", str(caught.exception))
        self.assertEqual(transport.puts, [])

    def test_a_range_with_nothing_releasable_is_nothing_to_release_no_lift_and_no_record(self):
        """Only docs, chore and test commits since main: nothing is lifted, and the staging record the release
        started is removed, so no pending record refuses the next release and nothing is named failed (before, both
        were refusals recorded `-failed-`)."""
        transport = FakeTransport()
        self._refuses(transport, FakeGit(messages="docs: only\x00chore: nope\x00"), error=rc.NothingToRelease)
        self.assertEqual((transport.puts, os.listdir(self.attempts)), ([], []))

    def _answers(self, branch, malformed):
        """A transport whose answer for `branch` is `malformed`; the other branch's answer is the fixture's."""
        transport = FakeTransport()
        answers = {"next": {"required_status_checks": {"contexts": ["Build"]}}, "main": _backup()}
        answers[branch] = malformed
        transport.get_protection = lambda repo, asked: dict(answers[asked])
        return transport

    def test_a_protection_the_forge_answers_in_a_shape_the_tool_cannot_read_is_refused_naming_the_branch(self):
        """A required_status_checks that is not an object (or whose lists are not lists) on either branch, or a
        reviews rule on the release branch that is not one: a refusal naming the branch, before any lift (a
        restore built from it would have dropped the reviews), never an AttributeError."""
        not_an_object = ({"required_status_checks": "Build"}, {"required_status_checks": ["Build"]},
                         {"required_status_checks": {"contexts": "Build"}},
                         {"required_status_checks": {"checks": ["Build"]}})
        for branch in ("next", "main"):
            for malformed in not_an_object + (({"required_pull_request_reviews": ["none"]},) if branch == "main" else ()):
                with self.subTest(branch=branch, malformed=malformed):
                    transport = self._answers(branch, malformed)
                    with self.assertRaises(ReleaseError) as caught:
                        cut(self._ctx(transport, FakeGit()), CANDIDATE, ASSETS, lambda s: None)
                    self.assertIn("protection of " + branch + ": ", str(caught.exception))
                    self.assertEqual(transport.puts, [])
                    names = os.listdir(self.attempts)  # each refusal is a failed record of its own; none replaced
                    self.assertTrue(names and all(name.startswith(os.path.basename(self._failed()))
                                                  for name in names), names)


class CutNothingToReleaseSpec(_Staged):
    """Nothing to release: a range with no commit of a releasable type, or a candidate already on the release branch.
    Both are one family to the caller (``NOTHING_TO_RELEASE``), keep no record (nothing was read, lifted or pushed)
    and can be run again; every other refusal of prepare still leaves a failed record."""

    def _nothing(self, **git):
        with self.assertRaises(rc.NOTHING_TO_RELEASE):
            cut(self._ctx(FakeTransport(), FakeGit(**git)), CANDIDATE, ASSETS, lambda s: None)

    def test_the_two_errors_are_one_family_and_each_is_still_an_error_of_its_module(self):
        self.assertEqual(rc.NOTHING_TO_RELEASE, (rc.NothingToRelease, rgit.NothingToMerge))
        self.assertTrue(issubclass(rc.NothingToRelease, ReleaseError))
        self.assertTrue(issubclass(rgit.NothingToMerge, rgit.ReleaseGitError))

    def test_nothing_to_release_twice_leaves_no_staging_record_behind_either_time(self):
        """The pending name is free again: a second run of the same candidate the same day is not refused over a
        staging directory the first one left."""
        for _ in range(2):
            self._nothing(messages="docs: only\x00")
        self.assertEqual(os.listdir(self.attempts), [])

    def test_a_staging_record_that_cannot_be_removed_is_recorded_failed_like_any_refusal(self):
        """The removal is the one step that can fail (a full disk): then the error is a refusal, and the record ends
        `-failed-` as every refusal's does, so it refuses no release."""
        with mock.patch.object(rec.shutil, "rmtree", side_effect=OSError(28, "No space left on device")), \
                self.assertRaises(ReleaseError) as caught:
            cut(self._ctx(FakeTransport(), FakeGit(messages="docs: only\x00")), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("nothing to release (nothing releasable in main.." + CANDIDATE + "), but the empty record it "
                      "started could not be removed", str(caught.exception))
        self.assertEqual(os.listdir(self.attempts), [os.path.basename(self._failed())])
        with open(os.path.join(self._failed(), SEAL), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["outcome"], "failed")

    def test_any_other_refusal_of_prepare_still_leaves_a_failed_record(self):
        """A dirty worktree is a refusal still (release_git's error, not one of the family): recorded failed."""
        transport, git = FakeTransport(), FakeGit(status=" M README.md")
        with self.assertRaises(rgit.ReleaseGitError):
            cut(self._ctx(transport, git), CANDIDATE, ASSETS, lambda s: None)
        self.assertEqual((transport.puts, os.listdir(self.attempts)),
                         ([], [os.path.basename(self._failed())]))


class CutAfterLiftSpec(_Staged):
    """Refusals after the lift must still restore and record failed."""

    def _restores_after_lift(self, transport, git, assets=ASSETS):
        with self.assertRaises(Exception):
            cut(self._ctx(transport, git), CANDIDATE, assets, lambda s: None)
        self.assertEqual([branch for branch, _ in transport.puts], ["main", "main"])  # lifted then restored
        self.assertEqual(os.listdir(self.attempts), [os.path.basename(self._failed())])

    def test_a_one_parent_merge_is_refused_and_restored(self):
        self._restores_after_lift(FakeTransport(), FakeGit(parents="m o"))

    def test_a_merge_conflict_is_refused_and_restored(self):
        self._restores_after_lift(FakeTransport(), FakeGit(merge_rc=1))

    def test_a_push_failure_is_refused_and_restored(self):
        self._restores_after_lift(FakeTransport(), FakeGit(push_rc=1))

    def test_a_tag_at_the_wrong_commit_is_refused_and_restored(self):
        self._restores_after_lift(FakeTransport(tag_ok=False), FakeGit())

    def test_a_declared_asset_missing_from_the_release_is_refused_and_restored(self):
        self._restores_after_lift(FakeTransport(assets=("tool-linux-amd64",)), FakeGit(),
                                  assets=["tool-linux-amd64", "tool-windows-amd64.exe"])

    def test_a_pushed_merge_with_no_bot_commit_is_a_partial_release_failure(self):
        self._restores_after_lift(FakeTransport(), FakeGit(bot="Merge branch 'next' into main for release"))

    def test_a_restore_mismatch_after_a_good_release_still_fails(self):
        drift = _backup()
        drift["required_conversation_resolution"] = {"enabled": False}
        with self.assertRaises(RestoreMismatch):
            cut(self._ctx(FakeTransport(read_back=drift), FakeGit()), CANDIDATE, ASSETS, lambda s: None)

    def test_a_restore_that_fails_is_a_mismatch_and_the_record_says_so(self):
        with self.assertRaises(RestoreMismatch) as caught:
            cut(self._ctx(FakeTransport(put_fails=2), FakeGit()), CANDIDATE, ASSETS, lambda s: None)
        self.assertIn("restore failed", str(caught.exception))
        with open(os.path.join(self._released(), SEAL), encoding="utf-8") as handle:  # the release itself succeeded
            self.assertEqual(json.load(handle)["observed"], {"candidate": CANDIDATE, "outcome": "released",
                                                             "protection": "mismatch"})


TIP = "c" * 40
FAILED = {"id": 77, "name": "Release", "status": "completed", "conclusion": "cancelled"}


class ResumeGit(FakeGit):
    """A release worktree on main at TIP, two commits after the tag v1.15.0; `after` is their subjects."""

    def __init__(self, after="feat: a thing\nfix: another"):
        super().__init__()
        self.after = after

    def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["branch", "--show-current"]:
            return Result(0, "main", "")
        if args[0] == "describe":
            return Result(0, "v1.15.0", "")
        if args[0] == "log" and "-1" in args:
            return Result(0, "chore(release): 1.16.0", "")
        if args[0] == "log":
            return Result(0, self.after, "")
        if args[0] == "rev-parse":
            return Result(0, TIP, "")
        return Result(0, "", "")


class ResumeTransport(FakeTransport):
    def __init__(self, runs=(FAILED,), **kwargs):
        super().__init__(**kwargs)
        self.runs, self.reruns = (None if runs is None else list(runs)), []

    def release_runs(self, repo, head_sha):
        if self.runs is None:
            raise TransportError("gh: no runs")
        return self.runs

    def rerun_failed(self, repo, run_id):
        self.reruns.append(run_id)

    def tag_sha(self, repo, tag):
        return TIP


class CutResumeSpec(_Staged):
    def _resume(self, transport=None, git=None, wait=lambda sha: None):
        self.transport, self.git = transport or ResumeTransport(), git or ResumeGit()
        return rc.resume(self._ctx(self.transport, self.git), ASSETS, wait)

    def test_a_cancelled_release_is_lifted_rerun_waited_for_and_restored(self):
        waited = []
        final, tag = self._resume(wait=waited.append)
        self.assertEqual((tag, waited, self.transport.reruns), ("v1.16.0", [TIP], ["77"]))
        self.assertEqual([branch for branch, _ in self.transport.puts], ["main", "main"])
        self.assertIs(self.transport.puts[1][1]["enforce_admins"], True)
        self.assertEqual(os.path.basename(final), "2026-11-30-release-v1.16.0")

    def test_a_second_failed_wait_is_followed_by_one_more_rerun_and_no_more(self):
        def wait(sha):
            raise rc.RunFailed("Release workflow concluded failure")
        with self.assertRaises(ReleaseError):
            self._resume(wait=wait)
        self.assertEqual(self.transport.reruns, ["77", "77"])
        self.assertEqual(len(self.transport.puts), 2)  # restored on the failure too
        self.assertTrue(os.path.isdir(self._failed().replace(CANDIDATE[:12], TIP[:12])))

    def test_a_transport_error_from_the_rerun_still_restores(self):
        transport = ResumeTransport()

        def broken(repo, run_id):
            raise TransportError("gh: rerun refused")
        transport.rerun_failed = broken
        with self.assertRaises(TransportError):
            self._resume(transport=transport)
        self.assertEqual([branch for branch, _ in transport.puts], ["main", "main"])
        self.assertIs(transport.puts[1][1]["enforce_admins"], True)

    def test_an_interrupt_during_the_wait_still_restores(self):
        def wait(sha):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self._resume(wait=wait)
        self.assertEqual([branch for branch, _ in self.transport.puts], ["main", "main"])

    def _refused(self, match, **kwargs):
        before = os.listdir(self.attempts)
        with self.assertRaisesRegex(ReleaseError, match):
            self._resume(**kwargs)
        self.assertEqual((self.transport.puts, self.transport.reruns), ([], []))
        self.assertEqual(os.listdir(self.attempts), before)  # no record: it never pauses automatic releases

    def test_a_missing_attempts_folder_is_a_refusal_not_a_traceback(self):
        shutil.rmtree(self.attempts)
        with self.assertRaisesRegex(ReleaseError, "attempts folder"):
            self._resume()
        self.assertEqual((self.transport.puts, self.transport.reruns, os.path.exists(self.attempts)), ([], [], False))

    def test_a_timed_out_wait_does_not_rerun_and_restores(self):
        def wait(sha):
            raise ReleaseError("timed out waiting for the Release workflow on " + sha)
        with self.assertRaisesRegex(ReleaseError, "timed out"):
            self._resume(wait=wait)
        self.assertEqual(self.transport.reruns, ["77"])
        self.assertEqual([branch for branch, _ in self.transport.puts], ["main", "main"])

    def test_a_main_that_holds_the_release_commit_is_refused(self):
        self._refused("already holds a release commit", git=ResumeGit("fix: x\nchore(release): 1.16.0 [skip ci]"))

    def test_nothing_after_the_tag_is_refused(self):
        self._refused("no commit after", git=ResumeGit(""))

    def test_no_failed_or_cancelled_run_is_refused(self):
        run = {"id": 1, "name": "Release", "status": "completed", "conclusion": "success"}
        self._refused("no failed or cancelled Release run", transport=ResumeTransport(runs=[run]))

    def test_unreadable_run_state_is_refused(self):
        self._refused("run state", transport=ResumeTransport(runs=None))
        self._refused("run state", transport=ResumeTransport(runs=[dict(FAILED, id="7; rm")]))


class FromProfileSpec(unittest.TestCase):
    def test_the_context_is_the_profile_s_repository_checks_and_attempts_folder(self):
        loaded = {"repository": {"slug": "o/r", "integration_branch": "next", "release_branch": "main",
                                 "remote": "origin"},
                  "evidence": {"root": "/evidence", "tree": "project", "attempts": "Metadata/attempts"},
                  "checks": {"required": ("Test (pipeline)", "Test (signers)"), "admission_context": "o/admission"}}
        ctx = Context.from_profile(loaded, "transport", "git", "clock")
        self.assertEqual((ctx.repo, ctx.integration_branch, ctx.release_branch, ctx.remote),
                         ("o/r", "next", "main", "origin"))
        self.assertEqual((ctx.attempts, ctx.required, ctx.pr_only),
                         ("/evidence/project/Metadata/attempts", ("Test (pipeline)", "Test (signers)"), ("o/admission",)))
        self.assertEqual((ctx.integration_ref, ctx.release_ref),
                         ("refs/remotes/origin/next", "refs/remotes/origin/main"))
        loaded["checks"]["admission_context"] = ""
        self.assertEqual(Context.from_profile(loaded, None, None, None).pr_only, ())


class SealSpec(_Staged):
    def test_seal_digests_every_file_but_itself_and_names_the_observed_facts(self):
        path = start(self.attempts, "abc", CLOCK)
        log(path, "started", CLOCK)
        seal(path, {"candidate": "c" * 40, "protection": "restored"}, "released")
        with open(os.path.join(path, SEAL), encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual(list(record["files"]), [LOG])
        self.assertEqual((record["observed"]["protection"], record["outcome"]), ("restored", "released"))


if __name__ == "__main__":
    unittest.main()
