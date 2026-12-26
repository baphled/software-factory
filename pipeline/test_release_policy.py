"""release_policy.py on a temporary project: `off` never goes, each mode's rule with a fixed clock, the pause after a
failed or an unfinished release, what makes the answer "cannot tell", and that nothing is written or fetched. The
forge is the fake `gh` of test_release_due.py; nothing here reaches GitHub or a real evidence folder."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import release_policy
import test_release_due as base
from test_profile_home import PROFILE
import plans_install
from test_plans_install import POLICY
from test_release_plans import plan_text

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def dated(repo, when, *args):
    """git in repo with the commit and tag dated `when`."""
    env = dict(os.environ, GIT_COMMITTER_DATE=when.isoformat(), GIT_AUTHOR_DATE=when.isoformat())
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True, env=env)
    return done.stdout.strip()


class PolicyCase(base.DueCase):
    MODE = "on-merge"

    def setUp(self):
        super().setUp()
        self.set_mode(self.MODE)

    def set_mode(self, mode, table=None):
        """Commit the profile with `[release] auto = mode` on the integration ref and release it (the release ref
        moves to it), so the commits a test adds are the only unreleased ones."""
        text = self.project.text + (table if table is not None else '\n[release]\nauto = "%s"\n' % mode)
        self.project.put(PROFILE, text)
        base.git(self.repo, "add", "-A")
        self.commit("chore: set the release policy")
        self.profile_commit = base.git(self.repo, "rev-parse", "HEAD")
        self.project.put(".factory/source.toml", 'ref = "%s"\n' % self.profile_commit, absolute=False)
        self.release_all()

    def release_all(self):
        base.git(self.repo, "branch", "-f", "stable", "trunk")
        self.sync()

    def policy(self, now=NOW, path=None, **env):
        out, err = io.StringIO(), io.StringIO()
        env.setdefault("FAKE_GH_DIR", self.bin)
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("FACTORY_HOME", None)
            os.environ["PATH"] = path or (self.bin + os.pathsep + os.environ["PATH"])
            code = release_policy.main(["--worktree", self.repo], now=now)
        return code, (json.loads(out.getvalue()) if out.getvalue() else None), err.getvalue()

    def record(self, name, age=0):
        folder = os.path.join(self.attempts, name)
        os.makedirs(folder)
        stamp = NOW.timestamp() - age
        os.utime(folder, (stamp, stamp))
        return folder

    def make_tag(self, name, when):
        """A release commit and tag on the integration tip, dated `when`; everything before it is released."""
        dated(self.repo, when, "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "commit",
              "-q", "--allow-empty", "-m", "chore(release): %s [skip ci]" % name)
        base.git(self.repo, "tag", name)
        self.release_all()


class OffTest(PolicyCase):
    MODE = "off"

    def test_off_never_goes_even_when_everything_is_due_and_asks_nothing(self):
        self.commit("feat: a thing")
        code, answer, err = self.policy()
        self.assertEqual((code, err, answer["mode"], answer["go"]), (0, "", "off", False))
        self.assertIn("release.auto is off", answer["why"])
        self.assertFalse(self.called())

    def test_a_profile_with_no_release_table_is_off(self):
        self.set_mode(None, table="")
        self.commit("feat: a thing")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["mode"], answer["go"]), (0, "off", False))
        self.assertFalse(self.called())

    def test_the_same_commits_go_under_on_merge(self):
        self.commit("feat: a thing")
        self.set_mode("on-merge")
        self.commit("feat: another")
        self.assertEqual(self.policy()[0], 10)


class OnMergeTest(PolicyCase):
    def test_due_goes_and_the_line_names_the_mode_the_reason_and_the_policy_commit(self):
        self.commit("fix: something")
        code, answer, err = self.policy()
        self.assertEqual((code, err), (10, ""))
        self.assertEqual(answer, {"mode": "on-merge", "go": True, "policy_commit": self.profile_commit,
                                  "why": "on-merge: patch release, 1 unreleased commits"})

    def test_the_policy_commit_is_the_last_one_that_changed_the_profile_not_the_tip(self):
        tip = self.commit("fix: something")
        self.assertNotEqual(tip, self.profile_commit)
        self.assertEqual(self.policy()[1]["policy_commit"], self.profile_commit)

    def test_each_failed_condition_alone_is_no_go_and_names_the_reason(self):
        self.commit("fix: something")
        for name, env, word in (("red CI", {"FAKE_CI": "failure"}, "ci not green"),
                                ("pull list unreadable", {"FAKE_PULLS": "x"}, "pulls"),
                                ("gh failing", {"FAKE_GH": "fail"}, "ci: ")):
            with self.subTest(name):
                code, answer, err = self.policy(**env)
                self.assertEqual((code, err, answer["go"]), (0, "", False))
                self.assertIn("release not due: ", answer["why"])
                self.assertIn(word, answer["why"])
        code, answer, err = self.policy(FAKE_PULLS="2")  # open pull requests alone do not hold the same commit
        self.assertEqual((code, err, answer["go"]), (10, "", True), answer["why"])

    def test_nothing_releasable_is_no_go(self):
        self.commit("docs: a page")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("bump", answer["why"])

    def test_gh_missing_is_no_go_not_a_crash(self):
        self.commit("fix: something")
        bare = os.path.join(self.project.tmp, "nogh")
        os.makedirs(bare)
        os.symlink(shutil.which("git"), os.path.join(bare, "git"))
        code, answer, err = self.policy(path=bare)
        self.assertEqual((code, answer["go"], err), (0, False, ""))

    def test_a_half_merged_set_is_no_go(self):
        self.commit("fix: something")
        c = self.commit("fix: a packet")
        self.deliver("P/A", c)
        self.put_sets(["P/A", "P/B"])
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("sets half-merged", answer["why"])


class PauseTest(PolicyCase):
    def setUp(self):
        super().setUp()
        self.commit("fix: something")

    def test_a_failed_newest_record_pauses_and_a_later_released_record_clears_it(self):
        self.record("2026-12-14-release-failed-abc123", age=7200)
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("paused: the newest release record 2026-12-14-release-failed-abc123 is failed", answer["why"])
        self.assertFalse(self.called())  # the pause is decided before the forge is asked
        self.record("2026-12-15-release-v1.2.3", age=60)
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (10, True))

    def test_a_failure_older_than_a_release_does_not_pause(self):
        self.record("2026-12-10-release-failed-abc123", age=86400)
        self.record("2026-12-12-release-v1.2.3", age=3600)
        self.assertEqual(self.policy()[0], 10)

    def test_a_newer_failure_after_a_release_pauses_again(self):
        self.record("2026-12-12-release-v1.2.3", age=86400)
        self.record("2026-12-16-release-failed-abc123", age=60)
        self.assertEqual(self.policy()[0], 0)

    def test_a_pending_newest_record_pauses_in_every_mode(self):
        self.record("2026-12-16-release-pending-abc123def456", age=60)
        for mode in ("on-merge", "daily", "batch(1)"):
            with self.subTest(mode):
                self.set_mode(mode)
                self.commit("fix: more")
                code, answer, _ = self.policy()
                self.assertEqual((code, answer["go"]), (0, False))
                self.assertIn("is pending", answer["why"])

    def test_a_dry_run_record_and_the_gate_s_own_log_folder_are_not_release_records(self):
        self.record("2026-12-16-release-dryrun-failed-abc123", age=60)
        self.record("2026-12-16-release-gate", age=30)
        self.assertEqual(self.policy()[0], 10)

    def test_no_record_at_all_does_not_pause(self):
        self.assertEqual(self.policy()[0], 10)

    def test_an_absent_or_unreadable_records_folder_cannot_tell_and_prints_no_answer(self):
        os.rmdir(self.attempts)
        code, answer, err = self.policy()
        self.assertEqual((code, answer), (2, None))
        self.assertIn("release policy: release records cannot be read", err)
        with open(self.attempts, "w", encoding="utf-8") as handle:
            handle.write("not a folder")
        code, answer, err = self.policy()
        self.assertEqual((code, answer), (2, None))
        self.assertEqual(len(err.splitlines()), 1)


class DailyTest(PolicyCase):
    MODE = "daily"

    def setUp(self):
        super().setUp()
        self.commit("fix: something")

    def test_a_tag_a_day_old_or_older_goes(self):
        self.make_tag("v1.0.0", NOW - timedelta(hours=24))
        self.commit("fix: after the tag")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (10, True))
        self.assertEqual(answer["why"], "daily: patch release, 1 unreleased commits")

    def test_a_younger_tag_is_no_go_and_says_how_old(self):
        self.make_tag("v1.0.0", NOW - timedelta(hours=23, minutes=59))
        self.commit("fix: after the tag")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertEqual(answer["why"], "daily: the last release tag v1.0.0 is 23 hours old; 24 are needed")

    def test_no_release_tag_is_no_go_with_the_reason(self):
        code, answer, err = self.policy()
        self.assertEqual((code, err, answer["go"]), (0, "", False))
        self.assertIn("daily: no release tag on refs/remotes/origin/stable", answer["why"])

    def test_the_newest_tag_counts_not_an_older_one(self):
        self.make_tag("v1.0.0", NOW - timedelta(days=5))
        self.make_tag("v1.0.1", NOW - timedelta(hours=1))
        self.commit("fix: after the tags")
        self.assertEqual(self.policy()[0], 0)

    def test_the_clock_is_the_one_given(self):
        self.make_tag("v1.0.0", NOW)
        self.commit("fix: after the tag")
        self.assertEqual(self.policy(now=NOW + timedelta(hours=23))[0], 0)
        self.assertEqual(self.policy(now=NOW + timedelta(hours=25))[0], 10)

    def test_a_day_old_tag_still_needs_the_due_check(self):
        self.make_tag("v1.0.0", NOW - timedelta(days=2))
        self.commit("fix: after the tag")
        code, answer, _ = self.policy(FAKE_CI="failure")
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("ci not green", answer["why"])


class BatchTest(PolicyCase):
    MODE = "batch(3)"

    def test_fewer_than_n_releasable_commits_is_no_go_and_counts_only_releasable_ones(self):
        self.commit("fix: one")
        self.commit("docs: not releasable")
        self.commit("feat: two")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertEqual(answer["why"], "batch(3): 2 releasable commits; 3 are needed")

    def test_n_releasable_commits_goes(self):
        for message in ("fix: one", "docs: skip", "feat: two", "perf: three"):
            self.commit(message)
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (10, True))
        self.assertEqual(answer["why"], "batch(3): minor release, 4 unreleased commits")

    def test_a_breaking_commit_counts_as_one(self):
        self.commit("fix: one")
        self.commit("feat!: two")
        self.commit("fix: three")
        self.assertEqual(self.policy()[0], 10)

    def test_batch_one_goes_on_the_first_releasable_commit(self):
        self.set_mode("batch(1)")
        self.commit("fix: one")
        self.assertEqual(self.policy()[0], 10)

    def test_the_release_tool_s_own_commit_is_not_counted(self):
        self.commit("fix: one")
        self.commit("fix: two")
        self.commit("chore(release): 1.0.1 [skip ci]")
        self.assertEqual(self.policy()[0], 0)


class RefusalTest(PolicyCase):
    def test_an_invalid_mode_in_the_profile_exits_4_naming_the_key_and_prints_no_answer(self):
        self.set_mode(None, table='\n[release]\nauto = "weekly"\n')
        code, answer, err = self.policy()
        self.assertEqual((code, answer), (4, None))
        self.assertIn("release.auto", err)
        self.assertIn("batch(N)", err)
        self.assertFalse(self.called())

    def test_no_profile_exits_4_naming_the_fix(self):
        project = base.Project(with_profile=False)
        self.addCleanup(project.remove)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("FACTORY_HOME", None)
            code = release_policy.main(["--worktree", project.worktree], now=NOW)
        self.assertEqual((code, out.getvalue()), (4, ""))
        self.assertIn("has no factory.toml at %s" % project.head, err.getvalue())

    def test_a_missing_integration_ref_cannot_tell(self):
        base.git(self.repo, "update-ref", "-d", "refs/remotes/origin/trunk")
        code, answer, err = self.policy()
        self.assertEqual((code, answer), (2, None))
        self.assertIn("release policy: ", err)

    def test_an_unsafe_branch_name_is_refused_before_any_git_or_gh_call(self):
        loaded = mock.MagicMock()
        values = {"release": {"auto": "on-merge"},
                  "repository": {"integration_branch": "-x", "release_branch": "main", "remote": "origin"}}
        loaded.__getitem__.side_effect = values.__getitem__
        with self.assertRaises(release_policy.due.Cannot):
            release_policy.decide(loaded, self.repo, NOW)
        self.assertFalse(self.called())


class ReadOnlyTest(PolicyCase):
    def test_a_run_changes_nothing_under_the_attempts_folder_or_in_the_refs_and_fetches_nothing(self):
        self.commit("fix: something")
        self.record("2026-12-12-release-v1.2.3", age=3600)
        for mode in ("on-merge", "daily", "batch(1)", "off"):
            self.set_mode(mode)
            before = (base.snapshot(self.attempts), base.git(self.repo, "for-each-ref"),
                      base.git(self.repo, "status", "--porcelain"))
            self.policy()
            self.policy(FAKE_GH="fail")
            self.assertEqual(before, (base.snapshot(self.attempts), base.git(self.repo, "for-each-ref"),
                                      base.git(self.repo, "status", "--porcelain")), mode)

    def test_only_get_calls_reach_the_forge(self):
        self.commit("fix: something")
        self.policy()
        for line in self.logged().splitlines():
            self.assertTrue(line.startswith("api "), line)
            self.assertNotIn("--method", line)


class PlanTest(PolicyCase):
    """Mode `plan`: go only when a finished plan's commits earn a level; the level and the answer come from the
    commit types, never from a packet's kind."""
    MODE = "plan"

    def setUp(self):
        super().setUp()
        self.n = 0
        self.install("PLAN-SF-001", ("feat-a: First", "feat-b: Second"))

    def install(self, plan_id, titles, ids=("WM1", "WM2")):
        """Write the plan into the plans folder with the repository's validator and list it in the index."""
        self.extra(plan_id + ".md", plan_text(titles=titles, ids=ids, plan_id=plan_id))

    def extra(self, name, text):
        folder = os.path.dirname(self.sets)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "validate_plan.py"), encoding="utf-8") as src:
            plan_id, packet = plans_install.grammar(POLICY)
            rendered = plans_install.rendered(src.read(), plan_id, packet, POLICY["section"])
        with open(os.path.join(folder, "validate_plan.py"), "w", encoding="utf-8") as handle:
            handle.write(rendered)
        for file, mode, body in ((name, "w", text), ("PLAN-INDEX.md", "a", "\n| `%s` |\n" % name)):
            with open(os.path.join(folder, file), mode, encoding="utf-8") as handle:
                handle.write(body)

    def deliver(self, plan_id, packet, message=None, raw=None):
        folder = os.path.join(self.attempts, "%s-%s-%d" % (plan_id.lower(), packet.lower(), self.n))
        self.n += 1
        os.makedirs(folder)
        body = raw if raw is not None else json.dumps({"commit": self.commit(message)})
        for file, text in (("packet.json", json.dumps({"packet_id": "%s/%s" % (plan_id, packet)})),
                           ("delivery.json", body)):
            with open(os.path.join(folder, file), "w", encoding="utf-8") as handle:
                handle.write(text)

    def finished_p(self):
        self.deliver("PLAN-SF-001", "WM1", "feat: a (#1)")
        self.deliver("PLAN-SF-001", "WM2", "feat: b (#2)")

    def test_a_finished_plan_that_earns_a_level_goes_and_the_why_names_it(self):
        self.finished_p()
        code, answer, err = self.policy()
        self.assertEqual((code, err), (10, ""))
        self.assertEqual(answer["why"], "plan: PLAN-SF-001 finished (its commits earn minor), 2 packets delivered since "
                                        "the last release; minor release, 2 unreleased commits")
        self.assertEqual(answer["mode"], "plan")

    def test_a_finished_plan_goes_with_another_pull_request_open(self):
        self.finished_p()
        code, answer, err = self.policy(FAKE_PULLS="2")
        self.assertEqual((code, err, answer["go"]), (10, "", True), answer["why"])

    def test_a_finished_plan_earning_none_with_a_stray_fix_is_no_and_waits_for_none(self):
        self.install("PLAN-SF-002", ("docs-a: A", "docs-b: B"))
        self.deliver("PLAN-SF-002", "WM1", "docs: a (#1)")
        self.deliver("PLAN-SF-002", "WM2", "docs: b (#2)")
        self.commit("fix: hotfix (#9)")
        code, answer, err = self.policy()
        self.assertEqual((code, err, answer["go"]), (0, "", False))
        self.assertEqual(answer["why"], "plan: no finished plan earns a release (waiting: none)")

    def test_the_same_plan_with_no_stray_commit_is_not_due_and_the_plan_rule_is_not_reached(self):
        self.install("PLAN-SF-002", ("docs-a: A", "docs-b: B"))
        self.deliver("PLAN-SF-002", "WM1", "docs: a (#1)")
        self.deliver("PLAN-SF-002", "WM2", "docs: b (#2)")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("release not due: bump none", answer["why"])

    def test_the_answer_names_the_plan_that_earns_not_the_one_that_does_not(self):
        self.install("PLAN-SF-000", ("docs-a: A", "docs-b: B"))
        self.deliver("PLAN-SF-000", "WM1", "docs: a (#1)")
        self.deliver("PLAN-SF-000", "WM2", "docs: b (#2)")
        self.finished_p()
        code, answer, _ = self.policy()
        self.assertEqual(code, 10)
        self.assertIn("plan: PLAN-SF-001 finished", answer["why"])
        self.assertNotIn("PLAN-SF-000", answer["why"])

    def test_an_unfinished_plan_is_no_and_is_named_as_waiting(self):
        self.install("PLAN-SF-003", ("feat-a: A", "feat-b: B"))
        self.deliver("PLAN-SF-003", "WM1", "feat: a (#1)")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertEqual(answer["why"], "plan: no finished plan earns a release (waiting: PLAN-SF-003)")

    def test_several_waiting_plans_are_joined_with_a_comma_and_a_space_by_id(self):
        for plan_id in ("PLAN-SF-005", "PLAN-SF-004"):
            self.install(plan_id, ("feat-a: A", "feat-b: B"))
            self.deliver(plan_id, "WM1", "feat: a (#1)")
        self.assertEqual(self.policy()[1]["why"],
                         "plan: no finished plan earns a release (waiting: PLAN-SF-004, PLAN-SF-005)")

    def test_a_failed_release_record_and_a_red_forge_come_first(self):
        self.finished_p()
        self.record("2026-12-14-release-failed-abc123", age=7200)
        self.assertIn("paused", self.policy()[1]["why"])
        os.rmdir(os.path.join(self.attempts, "2026-12-14-release-failed-abc123"))
        code, answer, _ = self.policy(FAKE_CI="failure")
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("release not due: ci", answer["why"])

    def test_the_kind_does_not_decide_a_docs_titled_packet_delivered_by_feat_goes(self):
        self.install("PLAN-SF-002", ("docs-a: A", "docs-b: B"))
        self.deliver("PLAN-SF-002", "WM1", "feat: a (#1)")
        self.deliver("PLAN-SF-002", "WM2", "feat: b (#2)")
        self.assertEqual(self.policy()[0], 10)

    def test_the_kind_does_not_decide_a_feature_titled_packet_delivered_by_docs_does_not_go(self):
        self.install("PLAN-SF-002", ("feat-a: A", "feat-b: B"))
        self.deliver("PLAN-SF-002", "WM1", "docs: a (#1)")
        self.deliver("PLAN-SF-002", "WM2", "docs: b (#2)")
        self.commit("fix: hotfix (#9)")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("(waiting: none)", answer["why"])

    def test_a_fix_titled_packet_delivered_by_docs_alone_is_not_due_and_the_answer_has_four_keys(self):
        self.install("PLAN-SF-002", ("fix-a: A", "fix-b: B"))
        self.deliver("PLAN-SF-002", "WM1", "docs: a (#1)")
        self.deliver("PLAN-SF-002", "WM2", "docs: b (#2)")
        code, answer, _ = self.policy()
        self.assertEqual((code, sorted(answer)), (0, ["go", "mode", "policy_commit", "why"]))
        self.assertIn("release not due: bump none", answer["why"])

    def test_a_bad_rule_file_is_not_due_and_not_an_error(self):
        self.finished_p()
        self.project.put(".releaserc.json", "{not json")
        base.git(self.repo, "add", ".releaserc.json")
        self.commit("chore: rules")
        code, answer, err = self.policy()
        self.assertEqual((code, err, answer["go"]), (0, "", False))
        self.assertIn("release not due: bump: .releaserc.json cannot be read", answer["why"])

    def cannot(self):
        self.commit("feat: x (#9)")
        code, answer, err = self.policy()
        self.assertEqual((code, answer), (2, None))
        self.assertTrue(err.startswith("release policy: "), err)
        self.assertEqual(err.count("\n"), 1)

    def test_exit_two_a_plan_file_with_no_id(self):
        self.extra("noid.md", plan_text(plan_id="PLAN-SF-009").replace("id: PLAN-SF-009\n", ""))
        self.cannot()

    def test_exit_two_a_plan_file_with_no_revision(self):
        self.extra("norev.md", plan_text(plan_id="PLAN-SF-009").replace("revision: r1\n", ""))
        self.cannot()

    def test_exit_two_a_delivery_with_an_empty_commit(self):
        self.deliver("PLAN-SF-001", "WM1", raw='{"commit": ""}')
        self.cannot()

    def test_exit_two_a_delivery_whose_commit_the_repository_does_not_hold(self):
        self.deliver("PLAN-SF-001", "WM1", raw=json.dumps({"commit": "a" * 40}))
        self.cannot()

    def test_exit_two_a_plan_the_validator_cannot_parse(self):
        self.extra("broken.md", "---\nid: PLAN-SF-002\nrevision: r1\n---\nno packets\n")
        self.cannot()


class ValveTest(PolicyCase):
    """Mode `plan`, plan R unfinished (R/A delivered, R/B not): an old unreleased commit or a breaking fix goes
    anyway; the commits decide, never a kind."""
    MODE = "plan"
    install, extra, deliver = PlanTest.install, PlanTest.extra, PlanTest.deliver

    def setUp(self):
        super().setUp()
        self.n = 0
        self.install("PLAN-SF-001", ("feat-a: First", "feat-b: Second"))

    def old(self, message, days, plan="PLAN-SF-001"):
        """A delivery of R/A by a commit dated `days` before NOW."""
        when = NOW - timedelta(days=days)
        dated(self.repo, when, "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "commit",
              "-q", "--allow-empty", "-m", message)
        self.sync()
        head = base.git(self.repo, "rev-parse", "HEAD")
        self.deliver(plan, "WM1", raw=json.dumps({"commit": head}))
        return head

    def fresh(self, mode="plan"):
        """Back to the released state with no delivery, the plan R still installed."""
        self.reset()
        for name in os.listdir(self.attempts):
            if name.startswith("plan-sf-"):
                shutil.rmtree(os.path.join(self.attempts, name))
        self.set_mode(mode)

    def with_age(self, days):
        self.set_mode("plan", '\n[release]\nauto = "plan"\nmax_age_days = %d\n' % days)

    def test_a_commit_older_than_the_ceiling_goes_and_the_why_says_how_old(self):
        self.old("feat: a (#1)", 15)
        code, answer, err = self.policy()
        self.assertEqual((code, err), (10, ""))
        self.assertIn("plan: the oldest unreleased commit is 15 days old; 14 are allowed", answer["why"])

    def test_fourteen_days_waits_and_names_the_waiting_plan(self):
        self.old("feat: a (#1)", 14)
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertEqual(answer["why"], "plan: no finished plan earns a release (waiting: PLAN-SF-001)")

    def test_a_partial_day_over_the_ceiling_is_not_a_day(self):
        self.old("feat: a (#1)", 14)
        self.assertEqual(self.policy(now=NOW + timedelta(hours=23))[0], 0)
        self.assertEqual(self.policy(now=NOW + timedelta(days=1))[0], 10)

    def test_the_ceiling_is_the_profiles(self):
        self.with_age(30)
        self.old("feat: a (#1)", 15)
        self.assertEqual(self.policy()[0], 0)
        self.with_age(7)
        self.old("feat: b (#2)", 10)
        self.assertEqual(self.policy()[0], 10)

    def test_a_commit_that_earns_nothing_is_not_counted_for_its_age(self):
        self.old("docs: a (#1)", 20)
        self.commit("feat: new (#2)")
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("waiting: PLAN-SF-001", answer["why"])

    def test_a_date_in_the_future_is_age_zero(self):
        self.old("feat: a (#1)", -1)
        self.assertEqual(self.policy()[0], 0)

    def test_a_git_log_that_fails_is_exit_two_naming_the_policy(self):
        self.old("feat: a (#1)", 15)
        wrapper = os.path.join(self.project.tmp, "wrap")
        os.makedirs(wrapper)
        real = shutil.which("git")
        with open(os.path.join(wrapper, "git"), "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\ncase "$*" in *%%ct*) exit 1;; esac\nexec %s "$@"\n' % real)
        os.chmod(os.path.join(wrapper, "git"), 0o755)
        code, answer, err = self.policy(path=wrapper + os.pathsep + self.bin + os.pathsep + os.environ["PATH"])
        self.assertEqual((code, answer), (2, None))
        self.assertTrue(err.startswith("release policy:"), err)

    def test_a_date_that_is_not_a_number_is_exit_two_naming_the_commit(self):
        from unittest import mock as m
        head = self.old("feat: a (#1)", 15)
        real = release_policy.due.git

        def bad(where, *args):
            out, err, code = real(where, *args)
            return (out.replace(" %s" % int((NOW - timedelta(days=15)).timestamp()), " soon"), err, code)
        with m.patch.object(release_policy.due, "git", bad):
            code, answer, err = self.policy()
        self.assertEqual((code, answer), (2, None))
        self.assertIn(head[:12], err)

    def test_a_breaking_fix_goes_by_bang_or_by_footer_and_a_breaking_feat_waits(self):
        for message, want in (("fix!: a (#1)", 10), ("fix: a (#1)\n\nBREAKING CHANGE: it changes", 10),
                              ("feat!: a (#1)", 0)):
            with self.subTest(message):
                self.fresh()
                head = self.old(message, 1, plan="PLAN-SF-001")
                code, answer, err = self.policy()
                self.assertEqual(code, want)
                if want == 10:
                    self.assertEqual((err, answer["why"].split(";")[0]), ("", "plan: breaking fix " + head[:7]))

    def test_the_kinds_never_matter_either_way(self):
        self.install("PLAN-SF-002", ("feature-a: A", "feature-b: B"))
        self.old("fix!: a (#1)", 1, plan="PLAN-SF-002")
        code, answer, err = self.policy()
        self.assertEqual((code, err), (10, ""))
        self.assertIn("plan: breaking fix", answer["why"])
        self.fresh()
        self.install("PLAN-SF-003", ("docs-a: A", "docs-b: B"))
        self.old("feat: a (#1)", 15, plan="PLAN-SF-003")
        code, answer, err = self.policy()
        self.assertEqual((code, err), (10, ""))
        self.assertIn("oldest unreleased commit is 15 days old", answer["why"])

    def test_a_valve_never_skips_the_paused_record_or_a_red_forge(self):
        self.old("fix!: a (#1)", 1)
        code, answer, _ = self.policy(FAKE_CI="failure")
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("release not due: ci", answer["why"])
        self.record("2026-12-14-release-failed-abc123", age=7200)
        code, answer, _ = self.policy()
        self.assertEqual((code, answer["go"]), (0, False))
        self.assertIn("paused", answer["why"])

    def test_the_other_modes_do_not_read_the_age(self):
        for mode in ("daily", "batch(3)"):
            with self.subTest(mode):
                self.fresh(mode)
                if mode == "daily":
                    self.make_tag("v1.0.0", NOW - timedelta(hours=1))
                self.old("feat: a (#1)", 15)
                self.assertEqual(self.policy()[0], 0)


if __name__ == "__main__":
    unittest.main()
