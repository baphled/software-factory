"""release_due.py on a temporary project: the bump from the commits between the release and integration refs, the four
conditions beside it (CI, a pending record, half-merged release sets, an unreadable pull list), every path's exit code
and what the program never does (fetch, write, call the forge offline, trust a commit message). The forge is a fake
`gh` on PATH that records its calls; nothing here reaches GitHub or a real evidence folder."""
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import time
import unittest
from unittest import mock

import release_due
from test_profile_home import Project

FAKE_GH = """#!/usr/bin/env python3
import json, os, sys, time
with open(os.path.join(os.environ["FAKE_GH_DIR"], "calls.log"), "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
mode, url = os.environ.get("FAKE_GH", "ok"), sys.argv[2]
if mode == "sleep":
    time.sleep(30)
if mode == "fail":
    sys.exit("boom: HTTP 500")
if url.endswith("/protection"):
    sys.exit("Branch not protected (HTTP 404)")
if "/status" in url:
    if mode == "badstatus":
        print(json.dumps({"state": "x", "statuses": ["unit"]}))
    else:
        print(json.dumps({"state": "x", "statuses": [{"context": "unit", "state": os.environ.get("FAKE_CI", "success")}]}))
elif "/check-runs" in url:
    print(json.dumps({"check_runs": []}))
elif "/pulls?" in url:
    print(json.dumps([{"number": n} for n in range(int(os.environ.get("FAKE_PULLS", "0")))]))
else:
    sys.exit("unexpected " + url)
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def snapshot(folder):
    """Every path under a folder with its size and mtime: what a write would change."""
    found = {}
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            path = os.path.join(root, name)
            found[path] = (os.path.getsize(path), os.stat(path).st_mtime_ns)
    return found


class DueCase(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.repo = self.project.worktree
        evidence = self.project.values["evidence"]
        self.attempts = self.project.evidence_path(evidence["attempts"])
        self.sets = self.project.evidence_path(evidence["plans"] + "/" + evidence["release_sets"])
        os.makedirs(self.attempts)
        git(self.repo, "branch", "-m", "main", "stable")
        git(self.repo, "switch", "-q", "-c", "trunk")
        self.sync()
        self.bin = os.path.join(self.project.tmp, "bin")
        os.makedirs(self.bin)
        self.path = os.path.join(self.bin, "gh")
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(FAKE_GH)
        os.chmod(self.path, 0o755)
        self.calls = os.path.join(self.bin, "calls.log")

    def sync(self):
        for name in ("trunk", "stable"):
            git(self.repo, "update-ref", "refs/remotes/origin/" + name, name)

    def commit(self, *messages, branch=None):
        args = [a for message in messages for a in ("-m", message)]
        git(self.repo, "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
            "--allow-empty", *args)
        self.sync()
        return git(self.repo, "rev-parse", "HEAD")

    def reset(self):
        git(self.repo, "reset", "-q", "--hard", "stable")
        self.sync()

    def run_due(self, *argv, path=None, **env):
        out, err = io.StringIO(), io.StringIO()
        env.setdefault("FAKE_GH_DIR", self.bin)
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("FACTORY_HOME", None)
            os.environ["PATH"] = path or (self.bin + os.pathsep + os.environ["PATH"])
            code = release_due.main(["--worktree", self.repo, *argv])
        return code, out.getvalue(), err.getvalue()

    def report(self, *argv, **env):
        code, out, err = self.run_due("--json", *argv, **env)
        return code, json.loads(out), err

    def states(self, report):
        return {c["name"]: c["state"] for c in report["checks"]}

    def called(self):
        return bool(self.logged())

    def logged(self):
        if not os.path.exists(self.calls):
            return ""
        with open(self.calls, encoding="utf-8") as handle:
            return handle.read()

    def deliver(self, packet, commit, name=None):
        folder = os.path.join(self.attempts, name or packet.replace("/", "-"))
        os.makedirs(folder)
        with open(os.path.join(folder, "delivery.json"), "w", encoding="utf-8") as handle:
            json.dump({"record_type": "blank-packet-delivery-v1", "packet_id": packet, "commit": commit}, handle)

    def put_sets(self, *sets):
        os.makedirs(os.path.dirname(self.sets), exist_ok=True)
        with open(self.sets, "w", encoding="utf-8") as handle:
            json.dump({"sets": [{"id": "S%d" % i, "packets": list(s)} for i, s in enumerate(sets, 1)]}, handle)


class BumpTest(DueCase):
    def bump(self, *commits):
        self.reset()
        for message in commits:
            self.commit(*([message] if isinstance(message, str) else message))
        code, report, _ = self.report("--offline")
        self.assertEqual(code, 0)  # offline: CI and pulls are unknown, so never due
        return report["bump"], report["commits"]

    def test_the_bump_table(self):
        table = [(["feat!: drop it"], "major"), ([("fix: x", "BREAKING CHANGE: the API")], "major"),
                 ([("fix: x", "BREAKING-CHANGE: the API")], "major"), (["feat(cli): new"], "minor"),
                 (["fix: a"], "patch"), (["perf: a"], "patch"), (["refactor: a"], "patch"),
                 (["docs: a", "test: b", "ci: c", "chore: d"], "none"), (["fix: a", "feat: b"], "minor"),
                 (["fix: a", "feat: b", "fix(x)!: c"], "major"), (["docs: a", "fix: b"], "patch"), ([], "none"),
                 (["not conventional"], "none")]
        for commits, want in table:
            self.assertEqual(self.bump(*commits)[0], want, commits)

    def test_merge_commits_and_the_release_bot_commit_are_skipped_not_counted(self):
        self.reset()
        self.commit("docs: before")
        git(self.repo, "switch", "-q", "-c", "side")
        self.commit("docs: side")
        git(self.repo, "switch", "-q", "trunk")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "--no-ff", "side", "-m",
            "feat!: a merge is not a change")
        self.commit("chore(release): 9.9.9 [skip ci]", "BREAKING CHANGE: the notes quote it")
        self.sync()
        code, report, _ = self.report("--offline")
        self.assertEqual((report["bump"], report["commits"]), ("none", 2))  # docs: before, docs: side

    def test_the_rules_are_the_integration_refs_own_releaserc_and_a_broken_one_is_unknown(self):
        self.reset()
        self.project.put(".releaserc.json", json.dumps({"plugins": [["@semantic-release/commit-analyzer", {
            "releaseRules": [{"breaking": True, "release": "minor"}, {"type": "docs", "release": "patch"},
                             {"type": "feat", "release": False}]}]]}))
        git(self.repo, "add", ".releaserc.json")
        self.commit("docs: now counts")
        self.commit("feat: now does not")
        self.assertEqual(self.report("--offline")[1]["bump"], "patch")
        self.commit("fix!: breaking is only minor here")
        self.assertEqual(self.report("--offline")[1]["bump"], "minor")
        self.project.put(".releaserc.json", "{not json")
        git(self.repo, "add", ".releaserc.json")
        self.commit("fix: a")
        code, report, _ = self.report("--offline")
        self.assertEqual((code, report["bump"], self.states(report)["bump"]), (0, "unknown", "unknown"))
        self.assertIn(".releaserc.json cannot be read", report["reasons"][0])

    def test_commit_messages_are_data_never_a_command(self):
        marker = os.path.join(self.project.tmp, "pwned")
        self.reset()
        self.commit("fix: $(touch %s) `touch %s`\nsecond $(touch %s) line" % ((marker,) * 3))
        self.assertEqual(self.report("--offline")[1]["bump"], "patch")
        self.assertEqual(self.run_due("--offline")[0], 0)
        self.assertEqual([n for n in os.listdir(self.project.tmp) if n.startswith("pwned")], [])


class ChecksTest(DueCase):
    def setUp(self):
        super().setUp()
        self.fix = self.commit("fix: something")
        self.put_sets(["P/A", "P/B"])

    def test_every_condition_passing_is_due_and_the_line_says_so(self):
        code, out, err = self.run_due()
        lines = out.splitlines()
        self.assertEqual((code, err), (10, ""))
        self.assertEqual(lines[0], "release due: yes (patch, 1 commits): every check passes")
        self.assertEqual([l.split(":")[0] for l in lines[1:]],
                         ["commits", "bump", "ci", "pending", "pulls", "sets", "latest"])
        self.assertIn("ci: pass - green on [unit]", lines)
        code, report, _ = self.report()
        self.assertEqual((code, report["due"], report["reasons"]), (10, True, []))

    def not_due(self, name, *argv, **env):
        code, out, err = self.run_due(*argv, **env)
        self.assertEqual((code, err), (0, ""), name)
        self.assertTrue(out.startswith("release due: no ("), out)
        self.assertIn("%s " % name, out.splitlines()[0], name)
        self.assertIn("%s: fail - " % name, out)
        return out

    def test_red_ci_alone_is_not_due_and_names_the_check(self):
        self.assertIn("ci not green on [unit]", self.not_due("ci", FAKE_CI="failure"))

    def test_open_pull_requests_are_a_reported_line_and_an_unreadable_list_is_no_go(self):
        code, out, err = self.run_due(FAKE_PULLS="2")
        self.assertEqual((code, err), (10, ""), out)
        self.assertIn("pulls: info - 2 open into trunk", out)
        code, report, _ = self.report(FAKE_PULLS="x")
        self.assertEqual((code, report["due"]), (0, False))
        self.assertEqual([reason.split(":")[0] for reason in report["reasons"]], ["pulls"], report["reasons"])

    def test_a_pending_record_alone_is_not_due_and_is_named(self):
        os.makedirs(os.path.join(self.attempts, "2026-12-16-release-pending-abc"))
        self.assertIn("release-pending-abc", self.not_due("pending"))

    def test_a_half_merged_set_alone_is_not_due(self):
        self.deliver("P/A", self.fix)
        self.not_due("sets")

    def test_nothing_releasable_alone_is_not_due(self):
        self.reset()
        self.commit("docs: a")
        self.assertIn("bump none", self.not_due("bump"))

    def test_a_complete_set_and_a_set_already_released_are_not_half_merged(self):
        self.deliver("P/A", self.fix)
        self.deliver("P/B", self.fix, "b")
        self.assertEqual(self.run_due()[0], 10)
        self.put_sets(["P/A", "P/C"])
        git(self.repo, "branch", "-f", "stable", "trunk")
        self.sync()
        self.commit("fix: more")
        self.assertEqual(self.run_due()[0], 10)  # P/A is on stable: nothing of the set waits

    def test_half_merged_names_the_set_and_an_absent_sets_file_is_no_sets(self):
        self.deliver("P/A", self.fix)
        code, out, _ = self.run_due()
        self.assertEqual(code, 0)
        self.assertIn("sets: fail - half-merged: S1 (P/A unreleased)", out)
        os.remove(self.sets)
        code, out, _ = self.run_due()
        self.assertEqual(code, 10)
        self.assertIn("sets: pass - no sets file: no sets", out)

    def test_a_broken_sets_file_is_unknown_and_not_due(self):
        with open(self.sets, "w", encoding="utf-8") as handle:
            handle.write("not json")
        code, report, _ = self.report()
        self.assertEqual((code, self.states(report)["sets"], report["due"]), (0, "unknown", False))

    def test_a_delivery_record_that_is_not_an_object_is_unknown_not_a_crash(self):
        folder = os.path.join(self.attempts, "odd")
        os.makedirs(folder)
        for body in ("[]", "null"):
            with open(os.path.join(folder, "delivery.json"), "w", encoding="utf-8") as handle:
                handle.write(body)
            code, report, err = self.report()
            self.assertEqual((code, err, self.states(report)["sets"]), (0, "", "unknown"), body)

    def test_a_malformed_forge_answer_makes_ci_unknown_not_a_crash(self):
        code, report, err = self.report(FAKE_GH="badstatus")
        self.assertEqual((code, err, self.states(report)["ci"], report["due"]), (0, "", "unknown", False))

    def test_an_absent_evidence_store_makes_pending_and_sets_unknown(self):
        shutil.rmtree(self.attempts)
        code, report, _ = self.report()
        states = self.states(report)
        self.assertEqual((code, states["pending"], states["sets"], states["latest"]), (0, "unknown", "unknown", "unknown"))
        self.assertIn("pending: no attempts folder", " ".join(report["reasons"]))

    def test_the_newest_release_record_is_reported_and_is_not_a_condition(self):
        for name in ("2026-12-10-release-v1.0.0", "2026-12-12-release-failed-abc", "2026-12-11-release-dryrun-abc"):
            os.makedirs(os.path.join(self.attempts, name))
        code, report, _ = self.report()
        latest = next(c for c in report["checks"] if c["name"] == "latest")
        self.assertEqual((code, latest["state"], latest["detail"]), (10, "info", "failed (2026-12-12-release-failed-abc)"))

    def test_gh_failing_or_missing_makes_ci_and_pulls_unknown_and_not_due_with_exit_0(self):
        bare = os.path.join(self.project.tmp, "nogh")
        os.makedirs(bare)
        os.symlink(shutil.which("git"), os.path.join(bare, "git"))
        for kwargs in ({"FAKE_GH": "fail"}, {"path": bare}):
            code, report, err = self.report(**kwargs) if "path" not in kwargs else self.run_json_path(bare)
            states = self.states(report)
            self.assertEqual((code, err, states["ci"], states["pulls"], report["due"]), (0, "", "unknown", "unknown", False))

    def run_json_path(self, path):
        code, out, err = self.run_due("--json", path=path)
        return code, json.loads(out), err

    def test_a_gh_that_hangs_ends_as_unknown_at_its_timeout(self):
        started = time.monotonic()
        with mock.patch.object(release_due, "GH_TIMEOUT", 0.5):
            code, report, _ = self.report(FAKE_GH="sleep")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual((code, self.states(report)["ci"], self.states(report)["pulls"]), (0, "unknown", "unknown"))
        self.assertIn("no answer", report["checks"][2]["detail"])

    def test_offline_makes_no_gh_call_and_marks_ci_and_pulls_unknown(self):
        code, report, _ = self.report("--offline")
        states = self.states(report)
        self.assertEqual((code, states["ci"], states["pulls"], report["due"], report["offline"]),
                         (0, "unknown", "unknown", False, True))
        self.assertFalse(self.called())
        self.run_due()
        self.assertTrue(self.called())

    def test_only_get_calls_reach_the_forge(self):
        self.run_due()
        for call in self.logged().splitlines():
            self.assertTrue(call.startswith("api repos/example/blank/"), call)
            self.assertNotIn("--method", call)
        for bad in (["api", "--method", "PUT", "x"], ["api", "-X", "POST", "x"], ["pr", "merge"], ["api", "x", "--input", "-"]):
            with mock.patch.object(release_due.subprocess, "run") as ran, self.assertRaises(release_due.TransportError):
                release_due.gh_get(bad)
            ran.assert_not_called()
        with self.assertRaises(release_due.TransportError):
            release_due.gh_get(["api", "x"], stdin="{}")


class RefusalTest(DueCase):
    def test_a_missing_ref_exits_2_with_one_line_and_prints_no_report(self):
        self.commit("fix: a")
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/trunk")
        code, out, err = self.run_due()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("refs/remotes/origin/trunk is missing", err)
        self.assertEqual(self.run_due("--json")[:2], (2, ""))

    def test_a_branch_ref_profile_is_read_without_a_fetch(self):
        self.commit("fix: a")
        self.project.put(".factory/source.toml", 'ref = "refs/remotes/origin/trunk"\n', absolute=False)
        with mock.patch.object(release_due.profile, "git", wraps=release_due.profile.git) as seen:
            code, report, _ = self.report("--offline")
        self.assertEqual((code, report["bump"]), (0, "patch"))
        self.assertNotIn("fetch", [c.args[0] for c in seen.call_args_list if c.args])

    def test_a_missing_profile_ref_exits_2_with_one_line(self):
        self.project.put(".factory/source.toml", 'ref = "refs/remotes/origin/nowhere"\n', absolute=False)
        code, out, err = self.run_due("--offline")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("never fetches", err)

    def test_a_failure_part_way_prints_one_refusal_line_and_no_partial_table(self):
        self.commit("fix: a")
        with mock.patch.object(release_due, "sets_check", side_effect=release_due.Cannot("git broke")):
            code, out, err = self.run_due()
        self.assertEqual((code, out, err), (2, "", "release due: git broke\n"))

    def test_an_unsafe_branch_name_is_refused_before_any_git_or_gh_call(self):
        self.commit("fix: a")
        with mock.patch.object(release_due.profile, "safe_branch", return_value=False):
            code, out, err = self.run_due()
        self.assertEqual((code, out), (4, ""))  # the profile load refuses it first
        self.assertTrue(err)
        self.assertFalse(self.called())

    def test_no_profile_exits_4_naming_the_fix(self):
        project = Project(with_profile=False)
        self.addCleanup(project.remove)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("FACTORY_HOME", None)
            code = release_due.main(["--worktree", project.worktree])
        self.assertEqual((code, out.getvalue()), (4, ""))
        self.assertIn("has no factory.toml at %s" % project.head, err.getvalue())

    def test_a_run_changes_nothing_under_the_attempts_folder_or_in_the_refs(self):
        self.commit("fix: a")
        os.makedirs(os.path.join(self.attempts, "2026-12-16-release-pending-abc"))
        self.put_sets(["P/A"])
        before = (snapshot(self.attempts), git(self.repo, "for-each-ref"), git(self.repo, "status", "--porcelain"),
                  snapshot(os.path.dirname(self.sets)))
        for argv in ((), ("--json",), ("--offline",)):
            self.run_due(*argv)
            self.run_due(*argv, FAKE_GH="fail")
        after = (snapshot(self.attempts), git(self.repo, "for-each-ref"), git(self.repo, "status", "--porcelain"),
                 snapshot(os.path.dirname(self.sets)))
        self.assertEqual(before, after)

    def test_the_record_log_the_release_tool_writes_is_muted_and_restored(self):
        saved = release_due.rec.log
        with release_due.mute_log():
            self.assertIsNone(release_due.rec.log("nowhere", "x", None))
        self.assertIs(release_due.rec.log, saved)


if __name__ == "__main__":
    unittest.main()
