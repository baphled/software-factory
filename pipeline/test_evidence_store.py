"""delivery_status.py against the evidence store (PLAN-SF-010 B1), on shapes taken from the real work folder: `wm3` is
the short key of attempt `wm3-installer`, `pcg` of `profile-compat-gate` (found by its attest pointer), `e1` of
`e1-evidence-root`, `sf-venv` of `project-venv`; `evidence-to-dropbox` and `factory-polish-plan` are plan jobs whose
note names the pull request they continued as. Every run is offline and read-only; `--forge` runs a stand-in `gh`."""
import json
import os
import subprocess
import sys
import unittest

from test_support import HarnessTest, write_executable
import delivery_status
import evidence_store

MERGED_LOG = "admission=success ok\nMERGED " + "b" * 40 + "\n"
GH = """#!/bin/bash
echo "$*" >> "$HOME/gh.calls"
case "$*" in
  "pr view 11 "*) echo '{"state":"MERGED","mergedAt":"2026-12-10T00:00:00Z","mergeCommit":{"oid":"abc"}}';;
  "pr view 12 "*) echo '{"state":"OPEN","mergedAt":null,"mergeCommit":null}';;
  "pr view 13 "*) echo "HTTP 401: bad credentials" >&2; exit 1;;
  "pr view 14 "*) echo "HTTP 429: slow down" >&2; exit 1;;
  *) exit 1;;
esac
"""


class StoreTest(HarnessTest):
    def put(self, name, text="x\n"):
        with open(os.path.join(self.h.pipeline, name), "w") as handle:
            handle.write(text)

    def attempt(self, name, **records):
        """An attempt folder in the profile's store; each keyword is a file name (`_` for `-`) and its JSON object."""
        folder = os.path.join(self.h.tree, "Metadata", "attempts", name)
        os.makedirs(folder, exist_ok=True)
        for key, data in records.items():
            with open(os.path.join(folder, key.replace("_", "-") + ".json"), "w") as handle:
                json.dump(data, handle)
        return folder

    def status(self, *args):
        tool = os.path.join(self.h.tool, "pipeline", "delivery_status.py")
        done = subprocess.run([sys.executable, "-B", "-I", tool, "--worktree", self.h.wt, *args], env=self.h.env(),
                              capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return [row[:4] + row[5:] for row in (line.split("\t") for line in done.stdout.splitlines())]  # no title

    def row(self, slug, *args):
        [found] = [row for row in self.status("--all", *args) if row[0] == slug]
        return found

    def test_a_short_key_finds_its_attempt_by_alias_and_is_merged_not_attested(self):
        self.put("wm3-attest.log", MERGED_LOG)
        self.attempt("wm3-installer", agent_review_x={"pr_number": 120})
        row = self.row("wm3")
        self.assertEqual(row[1], "merged [merged, but no delivery record was saved]")
        self.assertNotIn("attested, not merged", row[1])
        self.assertIn("(alias)", row[4])

    def test_an_alias_several_deliveries_share_names_none_of_them(self):
        for name in ("fix-a", "fix-b"):
            self.attempt(name)
        self.put("fix-msg.txt")
        self.assertNotIn("store", " ".join(self.row("fix")[4:]))

    def test_an_attest_pointer_names_the_attempt_when_the_key_matches_none(self):
        folder = self.attempt("profile-compat-gate", delivery={"commit": "a" * 40})
        self.put("pcg-attest.log", "wrote %s/review-1.json (3 bytes)\n" % folder)
        row = self.row("pcg")
        self.assertEqual(row[1], "merged")
        self.assertIn("(attest pointer)", row[4])

    def test_a_date_prefixed_attempt_matches_the_key_with_its_hyphens_ignored(self):
        self.put("e1-evidence-root-msg.txt")
        self.attempt("2026-12-14-e1evidenceroot", delivery={"commit": "a" * 40})
        self.assertIn("(date-slug)", self.row("e1-evidence-root")[4])

    def test_a_review_record_s_pull_request_number_matches_an_attempt_of_another_name(self):
        self.attempt("project-venv", agent_review_x={"pr_number": 31}, delivery={"commit": "a" * 40})
        self.put("sf-venv.num", "31\n")
        self.put("sf-venv-review.out", "x\n")
        row = self.row("sf-venv")
        self.assertEqual(row[1][:6], "merged")
        self.assertIn("(pull request #31)", row[4])

    def test_the_newest_of_two_matches_answers(self):
        old = self.attempt("2026-12-01-a", delivery={"commit": "1" * 40})
        self.attempt("2026-12-02-a")
        os.utime(old, (1, 1))
        self.put("a-msg.txt")
        self.assertEqual(self.row("a")[1], "message written")

    def test_a_delivery_note_with_its_status_listed_live_is_flagged_by_the_forge(self):
        self.put("a-review.out", "**Verdict: APPROVE.**\n")
        self.put("a.num", "12\n")
        self.attempt("a", delivery={"commit": "a" * 40})
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        row = self.row("a", "--forge")
        self.assertEqual(row[1], "merged [delivery record exists, but the files look unfinished]")

    def test_the_forge_is_one_get_per_number_and_only_when_asked(self):
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        self.put("a-msg.txt")
        self.put("a.num", "11\n")
        calls = os.path.join(self.h.home, "gh.calls")
        self.status("--all")
        self.assertFalse(os.path.exists(calls))
        row = self.row("a", "--forge")
        self.assertEqual(row[1], "merged [merged on GitHub, no delivery record saved]")
        with open(calls) as handle:
            [call] = handle.read().splitlines()
        self.assertRegex(call, r"^pr view 11 --repo \S+/\S+ --json state,mergedAt,mergeCommit$")

    def test_a_forge_that_will_not_answer_says_so_once_and_changes_no_row(self):
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        self.put("a-msg.txt")
        self.put("a.num", "13\n")
        rows = self.status("--all", "--forge")
        self.assertEqual([row[1] for row in rows if row[0] == "a"], ["message written"])
        self.assertEqual(len([row for row in rows if row[0].startswith("gh is not logged in")]), 1)

    def test_a_rate_limited_forge_says_so_once_and_changes_no_row(self):
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        self.put("a-msg.txt")
        self.put("a.num", "14\n")
        rows = self.status("--all", "--forge")
        self.assertEqual([row[1] for row in rows if row[0] == "a"], ["message written"])
        self.assertEqual(len([row for row in rows if row[0].startswith("gh is rate limited (429)")]), 1)

    def test_a_suffix_alias_finds_the_attempt_that_ends_with_the_key(self):
        self.put("wm3-attest.log", MERGED_LOG)
        self.attempt("installer-wm3", delivery={"commit": "a" * 40})
        self.assertIn("(alias)", self.row("wm3")[4])

    def test_the_forge_helper_asks_only_for_digit_numbers_and_stops_on_a_hard_failure(self):
        asked = []

        def fake(argv, **_):
            asked.append(argv[3])
            return subprocess.CompletedProcess(argv, 0, b'{"state":"OPEN"}', b"")
        self.assertEqual(evidence_store.forge(["9", "7;ls", "10", ""], "o/n", fake), ({"9": "open", "10": "open"}, ""))
        self.assertEqual(asked, ["9", "10"])
        self.assertEqual(evidence_store.forge(["1"], "not a slug", fake), ({}, ""))
        self.assertEqual(asked, ["9", "10"])

    def test_a_gh_that_is_missing_or_times_out_gives_one_line_and_no_state(self):
        def missing(argv, **_):
            raise FileNotFoundError("gh")

        def slow(argv, **_):
            raise subprocess.TimeoutExpired(argv, 15)
        self.assertEqual(evidence_store.forge(["1", "2"], "o/n", missing),
                         ({}, "gh is not installed: the forge was not asked"))
        states, problem = evidence_store.forge(["1", "2"], "o/n", slow)
        self.assertEqual(states, {})
        self.assertIn("did not answer", problem)

    def test_a_ref_that_is_not_there_has_no_merged_numbers(self):
        self.assertIsNone(evidence_store.merged_numbers(self.h.home, "origin", "no-such-branch"))
        self.assertIsNone(evidence_store.merged_numbers(os.path.join(self.h.home, "nowhere"), "origin", "next"))

    def test_a_record_of_exactly_the_bound_is_read_and_one_byte_more_is_not(self):
        folder = self.attempt("edge")
        path = os.path.join(folder, "delivery.json")
        for size, want in ((evidence_store.MAX_RECORD, {}), (evidence_store.MAX_RECORD + 1, None)):
            with open(path, "w") as handle:
                handle.write("{}" + " " * (size - 2))
            self.assertEqual(evidence_store.read_json(path), want)

    def test_an_unreadable_record_is_skipped_and_the_later_ones_still_count(self):
        folder = self.attempt("w3", delivery={"commit": "a" * 40})
        with open(os.path.join(folder, "agent-review-1.json"), "w") as handle:
            handle.write("{not json")
        locked = os.path.join(folder, "agent-review-2.json")
        with open(locked, "w") as handle:
            handle.write("{}")
        os.chmod(locked, 0)
        with open(os.path.join(folder, "agent-review-3.json"), "w") as handle:
            json.dump({"repository": "someone/else"}, handle)
        self.put("w3-msg.txt")
        self.assertIn("other project", self.row("w3")[4])

    def test_an_attempt_folder_that_links_out_of_the_store_is_not_read(self):
        outside = os.path.join(self.h.home, "outside")
        os.makedirs(outside)
        attempts = os.path.join(self.h.tree, "Metadata", "attempts")
        os.makedirs(attempts, exist_ok=True)
        os.symlink(outside, os.path.join(attempts, "linked"))
        self.assertNotIn("linked", [found.name for found in evidence_store.Store(attempts, "x", "root").found])

    def test_a_pointer_with_dot_dot_is_ignored(self):
        values = {"evidence": {"root": self.h.home, "tree": "evidence", "attempts": "Metadata/attempts"}}
        base = os.path.join(self.h.home, "old", "..", "evidence")
        self.assertEqual(evidence_store.Evidence(values, [base]).stores, [])
        self.assertEqual(evidence_store.Evidence(values, [base]).foreign, set())

    def test_the_merged_numbers_are_the_subject_suffixes_of_the_local_ref_not_its_bodies(self):
        repo = os.path.join(self.h.home, "refrepo")
        subprocess.run(["git", "init", "-q", repo], check=True)
        env = dict(os.environ, GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@x", GIT_COMMITTER_NAME="a",
                   GIT_COMMITTER_EMAIL="a@x")
        for subject, body in (("fix: one (#105)", "Refs #107 and (#108)"), ("fix: two", "Closes (#109)")):
            subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty", "-m", subject, "-m", body],
                           check=True, env=env)
        subprocess.run(["git", "-C", repo, "update-ref", "refs/remotes/origin/next", "HEAD"], check=True)
        self.assertEqual(evidence_store.merged_numbers(repo, "origin", "next"), {"105"})

    def test_a_record_that_links_out_of_its_attempt_folder_is_not_read(self):
        folder = self.attempt("w4")
        outside = os.path.join(self.h.home, "elsewhere.json")
        with open(outside, "w") as handle:
            json.dump({"repository": "someone/else"}, handle)
        os.symlink(outside, os.path.join(folder, "agent-review-1.json"))
        self.put("w4-msg.txt")
        self.assertNotIn("other project", " ".join(self.row("w4")[4:]))

    def test_more_than_one_store_is_named_on_one_line_and_a_lone_root_is_not(self):
        self.put("a-msg.txt")
        self.assertFalse([row for row in self.status("--all") if row[0].startswith("evidence stores")])
        os.makedirs(os.path.join(self.h.home, "evidence", "example", "Dev", "attempts"))
        [line] = [row[0] for row in self.status("--all") if row[0].startswith("evidence stores")]
        self.assertIn("(root)", line)
        self.assertIn("(read root)", line)

    def test_a_pointer_to_a_store_that_is_gone_does_not_hide_the_delivery(self):
        self.put("a-attest.log", "wrote %s/gone/Metadata/attempts/a/agent-review-1.json (9 bytes)\n" % self.h.home)
        self.assertIn("a", [row[0] for row in self.status()])

    def test_a_row_matched_in_the_profile_store_is_never_another_project(self):
        self.attempt("a", agent_review_1={"pr_number": 5})
        self.put("a-msg.txt")
        other = os.path.join(self.h.home, "elsewhere", "Metadata", "attempts", "x")
        os.makedirs(other)
        self.put("a-attest.log", "wrote %s/agent-review-1.json (9 bytes)\n" % other)
        self.assertNotIn("other project", " ".join(self.row("a")[4:]))

    def test_a_flag_does_not_stop_an_old_missing_row_going_stale(self):
        self.put("a-body.md")
        self.put("a.num", "12\n")
        old = os.path.getmtime(os.path.join(self.h.pipeline, "a.num")) - 10 * 86400
        for name in ("a-body.md", "a.num"):
            os.utime(os.path.join(self.h.pipeline, name), (old, old))
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        self.assertEqual([row for row in self.status("--forge") if row[0] == "a"], [])

    def test_a_job_note_that_links_out_of_the_jobs_folder_is_not_read(self):
        folder = os.path.join(self.h.home, "evidence", "jobs", "2026-12-14-x")
        os.makedirs(folder)
        outside = os.path.join(self.h.home, "outside.txt")
        with open(outside, "w") as handle:
            handle.write("Pull request: #999\n")
        os.symlink(outside, os.path.join(folder, "landed.md"))
        self.put("x-msg.txt")
        self.assertNotIn("continued as", self.row("x")[1])

    def test_a_stale_duplicate_never_outranks_the_root_on_the_pull_request_number_path(self):
        folder = self.attempt("project-venv", delivery={"pr_number": 31})
        os.utime(folder, (1, 1))  # the root's attempt is the older one
        old = os.path.join(self.h.home, "old", "Metadata", "attempts")
        os.makedirs(os.path.join(old, "project-venv"))
        with open(os.path.join(old, "project-venv", "agent-review-1.json"), "w") as handle:
            json.dump({"pr_number": 31}, handle)
        self.put("sf-venv-msg.txt")
        self.put("sf-venv.num", "31\n")
        # another delivery's pointer is what registers the old store
        self.put("zz-attest.log", "wrote %s/Metadata/attempts/project-venv/agent-review-1.json (9 bytes)\n" % os.path.dirname(os.path.dirname(old)))
        self.assertEqual(self.row("sf-venv")[1], "merged")

    def test_a_nul_byte_in_a_pointer_or_a_fifo_record_does_not_stop_the_run(self):
        folder = self.attempt("w5")
        os.mkfifo(os.path.join(folder, "delivery.json"))
        self.put("w5-attest.log", "wrote /x\x00y/Metadata/attempts/w5/a.json\n")
        self.put("w5-msg.txt")
        self.assertEqual(self.row("w5")[0], "w5")

    def test_a_plan_job_whose_note_names_a_later_pull_request_is_continued_as_it(self):
        self.put("evidence-to-dropbox-plan-review.out", "x\n")
        self.put("evidence-to-dropbox-msg.txt")
        self.put("factory-polish-plan-findings.json", "[]")
        jobs = os.path.join(self.h.home, "evidence", "jobs")
        for folder, name, text in (("2026-12-14-evidence-to-dropbox", "change.md",
                                    "Superseded by jobs/2026-12-14-e1-evidence-root (#140, merged ec3da4c)\n"),
                                   ("2026-12-15-factory-polish", "landed.md", "Pull request: #145 (https://x)\n")):
            os.makedirs(os.path.join(jobs, folder))
            with open(os.path.join(jobs, folder, name), "w") as handle:
                handle.write(text)
        self.assertEqual(self.row("evidence-to-dropbox")[1], "continued as PR #140")
        self.assertEqual(self.row("factory-polish")[1], "continued as PR #145")

    def test_a_delivery_named_by_the_branch_of_a_merged_one_is_merged_under_that_alias(self):
        # real shape: PR #150 is the delivery `playbooks-pb4`; its review ran under the branch's own name
        self.put("playbooks-pb4.num", "11\n")
        self.put("playbooks-pb4-ship.log", "Plain labels OK: feat/playbooks-fixes-line\n")
        self.put("playbooks-fixes-line-review.txt", "Review the pull request branch of this worktree "
                 "(feat/playbooks-fixes-line, head d45d654) against origin/next.\n")
        self.put("playbooks-fixes-line-review.out", "01a27c2c\nAPPROVE\n\nThe change does what it says.\n")
        self.assertEqual(self.row("playbooks-fixes-line")[1].split(" [")[0], "review approved (PR 11)")
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        self.assertEqual(self.row("playbooks-fixes-line", "--forge")[1].split(" [")[0], "merged")

    def test_an_alias_whose_pull_request_has_a_delivery_note_is_merged_without_the_forge(self):
        self.put("playbooks-pb4.num", "11\n")
        self.put("playbooks-pb4-ship.log", "Plain labels OK: feat/playbooks-fixes-line\n")
        self.put("playbooks-fixes-line-review.txt", "x (feat/playbooks-fixes-line, head d45d654) y\n")
        self.put("playbooks-fixes-line-review.out", "APPROVE\n")
        self.attempt("playbooks-pb4", delivery={"pr_number": 11})
        self.assertEqual(self.row("playbooks-fixes-line")[1], "merged")

    def test_a_plan_review_file_belongs_to_its_delivery_not_to_a_row_of_its_own(self):
        # real shape: feature-evidence-store-checks-plan-review2.out made the row `...-checks-plan`, and its
        # `.session` file the row `feature`
        self.put("feature-evidence-store-checks.num", "11\n")
        self.put("feature-evidence-store-checks-plan-review2.out", "**ACCEPT**\n")
        self.put("feature-evidence-store-checks-plan-review.session", "01a27c08\n")
        self.put("feature-evidence-store-checks-plan-findings.json", "[]")
        self.put("feature-evidence-store-checks-plan-review.txt")
        write_executable(os.path.join(self.h.home, "bin", "gh"), GH)
        rows = [row[0] for row in self.status("--all", "--forge") if not row[0].startswith(("(", "stale dup"))]
        self.assertEqual(rows, ["feature-evidence-store-checks"])

    def test_an_older_revision_is_superseded_by_the_newest_one(self):
        for rev in ("", "-r2", "-r3"):
            self.put("ka5-adr-gate-on%s-body.md" % rev)
            self.put("ka5-adr-gate-on%s-task.txt" % rev)
            self.put("ka5-adr-gate-on%s-plan-review.session" % rev)
        rows = {row[0]: row for row in self.status("--all")}
        self.assertEqual(sorted(name for name in rows if name.startswith("ka5")),
                         ["ka5-adr-gate-on", "ka5-adr-gate-on-r2", "ka5-adr-gate-on-r3"])
        self.assertEqual(rows["ka5-adr-gate-on"][1:3], ["superseded by ka5-adr-gate-on-r3", "nothing"])
        self.assertEqual(rows["ka5-adr-gate-on-r2"][1:3], ["superseded by ka5-adr-gate-on-r3", "nothing"])
        self.assertEqual(rows["ka5-adr-gate-on-r3"][1], "ready to open the pull request")
        listed = [row[0] for row in self.status() if row[0].startswith("ka5")]
        self.assertEqual(listed, ["ka5-adr-gate-on-r3"])

    def test_revision_ten_is_newer_than_revision_two(self):
        for rev in ("", "-r2", "-r10"):
            self.put("ka5-adr-gate-on%s-body.md" % rev)
        self.assertEqual(self.row("ka5-adr-gate-on-r2")[1], "superseded by ka5-adr-gate-on-r10")
        self.assertEqual(self.row("ka5-adr-gate-on")[1], "superseded by ka5-adr-gate-on-r10")

    def test_a_key_with_plan_inside_it_keeps_its_text_and_json_files(self):
        self.put("x-plan-commands-fp3-records.json", "{}")
        self.put("x-plan-commands-fp3-gosec.txt")
        self.put("x-plan-commands-fp3-body.md")
        self.put("x-plan-commands-fp3-review.out", "APPROVE\n")
        rows = [row[0] for row in self.status("--all") if not row[0].startswith(("(", "stale dup"))]
        self.assertEqual(rows, ["x-plan-commands-fp3"])
        self.assertEqual(self.row("x-plan-commands-fp3")[1], "review approved")

    def test_a_later_revision_whose_number_cannot_be_read_does_not_fail_the_run(self):
        self.put("docs-wording-plan-review.out", "**ACCEPT**\n")
        self.put("docs-wording-plan-review.txt")
        os.mkdir(os.path.join(self.h.pipeline, "docs-wording-r2.num"))  # a folder where the number file should be
        self.put("docs-wording-r2-body.md")
        self.assertEqual(self.row("docs-wording")[1:3], ["superseded by docs-wording-r2", "nothing"])

    def test_a_branch_named_by_two_deliveries_takes_the_higher_pull_request_number(self):
        for name, num in (("one", "7"), ("two", "11")):
            self.put("playbooks-%s.num" % name, num + "\n")
            self.put("playbooks-%s-ship.log" % name, "Plain labels OK: feat/shared-branch\n")
        self.put("shared-branch-review.txt", "x (feat/shared-branch, head d45d654) y\n")
        self.put("shared-branch-review.out", "APPROVE\n")
        self.assertIn("PR 11", self.row("shared-branch")[1])

    def test_a_plan_job_whose_later_revision_has_a_pull_request_is_continued_as_it(self):
        # real shape: docs-release-and-labels-wording held only its plan turn; its r2 became PR #154
        self.put("docs-release-and-labels-wording-plan-review.out", "**ACCEPT**\n")
        self.put("docs-release-and-labels-wording-plan-review.txt")
        self.put("docs-release-and-labels-wording-r2.num", "154\n")
        self.assertEqual(self.row("docs-release-and-labels-wording")[1:3], ["continued as PR #154", "nothing"])

    def test_a_delivery_with_only_a_message_goes_stale(self):
        self.put("a-msg.txt")
        os.utime(os.path.join(self.h.pipeline, "a-msg.txt"), (1, 1))
        self.assertTrue(self.row("a")[1].startswith("stale ("))

    def test_a_stale_duplicate_store_is_named_and_left_alone(self):
        old = os.path.join(self.h.home, "old", "evidence", "Metadata", "attempts", "wm3-installer")
        os.makedirs(old)
        self.attempt("wm3-installer")
        self.put("wm3-attest.log", "wrote %s/agent-review-1.json (9 bytes)\n" % old)
        rows = self.status("--all")
        line = [row[0] for row in rows if row[0].startswith("stale duplicate store:")]
        self.assertEqual(len(line), 1)
        self.assertTrue(line[0].endswith("(1 pointers; read-only, nothing deleted)"))
        self.assertIn("evidence was saved in another folder", self.row("wm3")[1])
        self.assertEqual(os.listdir(old), [])

    def test_another_project_s_store_is_not_a_duplicate_and_its_rows_are_left_out_and_counted(self):
        other = os.path.join(self.h.home, "other", "Metadata", "attempts", "w1")
        os.makedirs(other)
        self.put("w1-attest.log", "wrote %s/agent-review-1.json (9 bytes)\n" % other)
        self.put("mine-msg.txt")
        rows = self.status()
        self.assertEqual([row[0] for row in rows if row[0] in ("w1", "mine")], ["mine"])
        self.assertIn(["(1 deliveries of other projects not listed; --all lists them)"], rows)
        self.assertFalse([row for row in rows if row[0].startswith("stale duplicate")])
        self.assertIn("other project", self.row("w1")[4])

    def test_a_record_naming_another_repository_makes_the_row_another_project_s(self):
        self.attempt("w2", agent_review_x={"repository": "someone/else"})
        self.put("w2-msg.txt")
        self.assertIn("other project", self.row("w2")[4])

    def test_a_profile_with_no_evidence_folder_says_so_and_still_answers(self):
        self.put("a-msg.txt")
        os.rename(os.path.join(self.h.home, "evidence"), os.path.join(self.h.home, "gone"))
        rows = self.status("--all")
        self.assertEqual(self.row("a")[1], "message written")
        self.assertTrue([row for row in rows if row[0].startswith("no evidence store")])

    def test_the_store_and_the_work_folder_are_left_untouched(self):
        self.put("a-attest.log", MERGED_LOG)
        self.attempt("a", delivery={"commit": "a" * 40})

        def state():
            return sorted((os.path.join(top, name), os.stat(os.path.join(top, name)).st_mtime_ns)
                          for folder in (self.h.pipeline, os.path.join(self.h.home, "evidence"))
                          for top, _, names in os.walk(folder) for name in names)
        before = state()
        self.status("--all", "--forge")
        self.assertEqual(state(), before)

    def test_the_record_reader_refuses_what_is_big_or_not_an_object(self):
        folder = self.attempt("big")
        with open(os.path.join(folder, "delivery.json"), "w") as handle:
            handle.write(" " * (evidence_store.MAX_RECORD + 1) + "{}")
        with open(os.path.join(folder, "agent-review-x.json"), "w") as handle:
            handle.write("[1]")
        self.assertIsNone(evidence_store.read_json(os.path.join(folder, "delivery.json")))
        self.assertIsNone(evidence_store.read_json(os.path.join(folder, "agent-review-x.json")))
        self.assertIsNone(evidence_store.read_json(os.path.join(folder, "missing.json")))

    def test_a_pull_request_number_is_digits_only(self):
        self.assertEqual([evidence_store.number_of(v) for v in (7, "7", True, "7;ls", "", None, "1" * 10)],
                         ["7", "7", "", "", "", "", ""])


if __name__ == "__main__":
    unittest.main()
