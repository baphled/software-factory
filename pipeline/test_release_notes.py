"""release_notes.py on a fixture repository and records: one entry per packet, a trailer to a missing record listed,
a commit without a trailer listed by subject, and no write to CHANGELOG.md, VERSION or a tag."""
import json
import os
import subprocess
import tempfile
import unittest

import release_notes

TRAILER = "Software-Factory-Metadata"


class ReleaseNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        self.evidence = os.path.join(self.tmp.name, "evidence")
        self.attempts = os.path.join(self.evidence, "Metadata", "attempts")
        os.makedirs(self.repo)
        os.makedirs(os.path.join(self.evidence, "Plans"))
        with open(os.path.join(self.evidence, "Plans", "PLAN-1.md"), "w") as handle:
            handle.write("intro\n# The first plan\n")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "a@b.c")
        self.git("config", "user.name", "n")
        self.commit("chore: start")
        self.git("tag", "v1.0.0")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo] + list(args), check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, subject, slug=None):
        message = subject + "\n\nbody\n"
        if slug:
            message += "\n%s: local:/evidence/Metadata/attempts/%s/admission.json\n" % (TRAILER, slug)
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def record(self, slug, title, ref="local:/evidence/Plans/PLAN-1.md"):
        os.makedirs(os.path.join(self.attempts, slug))
        with open(os.path.join(self.attempts, slug, "packet.json"), "w") as handle:
            json.dump({"title": title, "plan_ref": ref}, handle)

    def run_notes(self, start, end="HEAD"):
        out = os.path.join(self.tmp.name, "release-notes.md")
        code = release_notes.main([start, end, "--repo", self.repo, "--attempts", self.attempts,
                                   "--evidence", self.evidence, "--trailer", TRAILER, "--out", out])
        return code, out

    def notes(self, start="v1.0.0"):
        code, out = self.run_notes(start)
        self.assertEqual(code, 0)
        with open(out) as handle:
            return handle.read()

    def snapshot(self):
        files = []
        for name in ("CHANGELOG.md", "VERSION"):
            with open(os.path.join(self.repo, name)) as handle:
                files.append(handle.read())
        return files, self.git("tag"), self.git("status", "--porcelain")

    def test_a_packet_is_named_by_its_heading_and_plan_title(self):
        self.record("feat-a", "feat-a: the plain title")
        self.commit("feat: a", "feat-a")
        text = self.notes()
        self.assertIn("feat-a: the plain title (plan: The first plan;", text)
        self.assertNotIn("Without a packet", text)

    def test_two_commits_of_one_packet_are_one_entry(self):
        self.record("feat-a", "feat-a: the plain title")
        self.commit("feat: a", "feat-a")
        self.commit("fix: a again", "feat-a")
        self.assertEqual(self.notes().count("feat-a: the plain title"), 1)

    def test_a_trailer_to_a_missing_record_is_listed_not_dropped(self):
        self.commit("feat: gone", "feat-gone")
        text = self.notes()
        self.assertIn("## Packet record not found", text)
        self.assertIn("feat-gone: local:/evidence/Metadata/attempts/feat-gone/admission.json", text)

    def test_a_commit_without_a_trailer_is_listed_by_subject(self):
        self.commit("docs: loose words")
        text = self.notes()
        self.assertIn("## Without a packet", text)
        self.assertIn("- docs: loose words (", text)

    def test_a_project_that_names_its_tree_otherwise_still_gets_the_plan_title(self):
        self.record("feat-a", "feat-a: the plain title", ref="local:/example/Plans/PLAN-1.md")
        self.commit("feat: a", "feat-a")
        self.assertIn("(plan: The first plan;", self.notes())

    def test_a_trailer_or_plan_ref_that_leaves_its_folder_is_not_followed(self):
        os.makedirs(self.attempts)
        with open(os.path.join(self.evidence, "Metadata", "packet.json"), "w") as handle:
            json.dump({"title": "outside"}, handle)
        with open(os.path.join(self.tmp.name, "secret.md"), "w") as handle:
            handle.write("# Secret\n")
        self.commit("feat: dots", "..")
        self.record("feat-b", "feat-b: title", ref="local:/evidence/../secret.md")
        self.commit("feat: b", "feat-b")
        text = self.notes()
        self.assertNotIn("outside", text)
        self.assertNotIn("Secret", text)
        self.assertIn("plan: plan not found", text)

    def test_a_record_folder_that_is_a_link_out_is_not_followed(self):
        os.makedirs(os.path.join(self.tmp.name, "away"))
        with open(os.path.join(self.tmp.name, "away", "packet.json"), "w") as handle:
            json.dump({"title": "outside"}, handle)
        os.makedirs(self.attempts)
        os.symlink(os.path.join(self.tmp.name, "away"), os.path.join(self.attempts, "feat-s"))
        self.commit("feat: s", "feat-s")
        text = self.notes()
        self.assertNotIn("outside", text)
        self.assertIn("## Packet record not found", text)

    def test_an_empty_or_null_title_is_a_record_not_found(self):
        self.record("feat-a", "")
        self.commit("feat: a", "feat-a")
        self.assertIn("## Packet record not found", self.notes())

    def test_a_merge_commit_is_not_a_change(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("feat: side")
        self.git("checkout", "-q", "main")
        self.commit("feat: main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
        self.assertNotIn("Merge side", self.notes())

    def test_the_release_bot_commit_is_not_a_change(self):
        self.commit("chore(release): 1.0.1 [skip ci]")
        self.assertNotIn("chore(release)", self.notes())

    def test_the_first_release_has_no_start_tag(self):
        self.assertIn("chore: start", self.notes(start=""))

    def test_changelog_version_and_tags_are_never_written(self):
        for name in ("CHANGELOG.md", "VERSION"):
            with open(os.path.join(self.repo, name), "w") as handle:
                handle.write("x\n")
        self.git("add", "-A")
        self.commit("feat: files")
        before = self.snapshot()
        self.notes()
        self.assertEqual(before, self.snapshot())

    def test_an_unreadable_range_exits_2_and_writes_nothing(self):
        code, out = self.run_notes("nope")
        self.assertEqual((code, os.path.exists(out)), (2, False))


if __name__ == "__main__":
    unittest.main()
