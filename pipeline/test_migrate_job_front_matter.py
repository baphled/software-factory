"""Spec of migrate_job_front_matter.py."""
import contextlib
import hashlib
import importlib.util
import io
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fm = _load("front_matter")
tool = _load("migrate_job_front_matter")

KINDS = ("change", "check", "landed", "scout", "plan", "qualification", "stopped", "superseded", "review",
         "claim-note", "note")  # PLAN-SF-033 r6 section 6: the ten kinds, else note
OLD = 24 * 3600
PLAN_COPY = "---\nschema: plan/v1\n---\n# Plan\n"
NO_NEWLINE = "# last line has no newline"
LANDED = "2026-01-01-feature-landed"
JOBS = {
    LANDED: {
        "decide.md": "# PLAN-SF-033 packet FMD1: a reader\n\nbody  \r\n",
        "change.md": "c\n", "landed.md": "# landed\n\nPull request: #7\n", "claim.md": "claimed-by: x\n",
        "pr-body.md": "p\n", "body.md": "b\n", "implprompt.md": "i\n", "brief-x.md": "b\n", "run.log": "l\n",
        "sub/inner.md": "s\n", "plan-copy.md": PLAN_COPY, "plan.md": "# a plan\n", "empty.md": "",
        "block.md": "---\nk: v\n---\n", "open.md": "---\nnot closed\n", "last.md": NO_NEWLINE,
        "plan-review-r1.md": "r\n", "decide-old.md": "d\n",
    },
    "2026-01-02-fix-fresh": {"decide.md": "# d\n", "claim.md": "x\n"},
    "2026-01-03-fix-stale": {"decide.md": "no heading\n", "claim.md": "x\n"},
    "2026-01-04-fix-flight": {"change.md": "c\n"},
    "2026-01-05-fix-landed-unchecked": {"change.md": "c\n", "landed.md": "PR #8 and PR #9\n"},
    "2026-01-06-fix-abandoned": {"decide.md": "# d\n", "change.md": "c\n"},
    "2026-01-07-fix-abandoned-claimed": {"decide.md": "# d\n", "change.md": "c\n", "claim.md": "x\n"},
    "2026-01-08-fix-superseded": {"change.md": "c\n", "superseded.md": "s\n"},
    "2026-01-09-fix-two-packets": {"change-A1.md": "c\n", "change-A2.md": "c\n", "landed-A1.md": "Pull request 99\n"},
    "2026-01-10-fix-finished-claimed": {"landed.md": "l\n", "claim.md": "x\n"},
    "no-date": {"landed.md": "no number\n", "note.txt": "n\n"},
}
FRESH_CHANGE = {"2026-01-04-fix-flight", "2026-01-09-fix-two-packets"}
FRESH_CLAIM = {"2026-01-02-fix-fresh", "2026-01-07-fix-abandoned-claimed", "2026-01-10-fix-finished-claimed"}
SKIPPED_JOBS = FRESH_CLAIM | FRESH_CHANGE


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True, timeout=30)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = temp.name
        self.jobs = os.path.join(self.top, "jobs")
        old = time.time() - OLD
        for job, files in JOBS.items():
            for name, text in files.items():
                path = self.put(job + "/" + name, text)
                fresh = (name.startswith("change") and job in FRESH_CHANGE) or (name == "claim.md" and job in FRESH_CLAIM)
                if not fresh:
                    os.utime(path, (old, old))
        self.repo = os.path.join(self.top, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q")
        for subject in ("one (#7)", "two (#8)", "three (#8)"):
            git(self.repo, "commit", "-q", "--allow-empty", "-m", subject)
        self.seven = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD~2"], check=True, timeout=30,
                                    capture_output=True, text=True).stdout.strip()

    def put(self, rel, data):
        path = os.path.join(self.jobs, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data if isinstance(data, bytes) else data.encode())
        return path

    def read(self, rel):
        with open(os.path.join(self.jobs, rel), "rb") as handle:
            return handle.read()

    def snapshot(self):
        found = {}
        for folder, _, names in os.walk(self.top):
            if folder.startswith(os.path.join(self.top, "repo")):
                continue
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as handle:
                    found[os.path.relpath(path, self.jobs)] = (hashlib.sha256(handle.read()).hexdigest(),
                                                               os.lstat(path).st_mtime_ns)
        return found

    def run_tool(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tool.main(["--jobs", self.jobs, *args])
        return code, out.getvalue().splitlines()

    def keys(self, rel):
        return fm.split(self.read(rel).decode())[0]


class Migration(Base):
    def test_dry_run_changes_nothing_and_prints_a_line_per_document(self):
        before = self.snapshot()
        code, lines = self.run_tool("--worktree", self.repo)
        self.assertEqual((code, self.snapshot()), (0, before))
        said = [line.split()[2 if line.startswith("would add:") else 1] for line in lines
                if line.startswith(("would add:", "unchanged:")) or line.endswith((" exempt", " claimed", " in flight"))]
        documents = sorted((job, name) for job, files in JOBS.items() for name in files
                           if name.endswith(".md") and "/" not in name)
        self.assertEqual(said, [job + "/" + name for job, name in documents])

    def test_write_keeps_every_body_claim_and_skipped_job(self):
        before = self.snapshot()
        old = {rel: self.read(rel) for rel in before}
        code, lines = self.run_tool("--worktree", self.repo, "--write")
        self.assertEqual(code, 0)
        after = self.snapshot()
        self.assertEqual(set(after), set(before))  # no temporary file, no copy, nothing outside
        written = {rel for rel in before if after[rel] != before[rel]}
        for rel in written:
            job, name = rel.split("/")
            self.assertTrue(fm.is_job_document(name), rel)
            self.assertNotIn(job, SKIPPED_JOBS)
            data = self.read(rel)
            self.assertTrue(data.endswith(old[rel]), rel)
            block = data[:len(data) - len(old[rel])].decode()
            self.assertEqual(hashlib.sha256(data[len(block.encode()):]).hexdigest(), before[rel][0])
            self.assertEqual(fm.split(block)[1], "", rel)
            self.assertEqual(self.keys(rel)["job"], job)
            self.assertIn(self.keys(rel)["kind"], ("decide",) + KINDS if name == "decide.md" else KINDS, rel)
        expected = {job + "/" + name for job, files in JOBS.items() if job not in SKIPPED_JOBS for name in files
                    if "/" not in name and fm.is_job_document(name) and name not in ("plan-copy.md", "block.md")}
        self.assertEqual(written, expected)
        for line in ("skipped: {}/pr-body.md exempt", "plan copy: {}/plan-copy.md", "unchanged: {}/plan-copy.md",
                     "no final newline: {}/last.md"):
            self.assertIn(line.format(LANDED), lines)
        self.assertEqual([x for x in lines if x.startswith("abandoned:")], ["abandoned: 2026-01-06-fix-abandoned"])
        self.assertFalse([line for line in lines if "sub/inner" in line or "run.log" in line or "note.txt" in line])

    def test_keys(self):
        self.run_tool("--worktree", self.repo, "--write")
        self.assertEqual(self.keys(LANDED + "/decide.md"), {
            "tags": ["job"], "job": LANDED, "kind": "decide", "title": "PLAN-SF-033 packet FMD1: a reader",
            "created": "2026-01-01", "plan": "PLAN-SF-033", "packet": "FMD1"})
        self.assertEqual(self.keys(LANDED + "/change.md"),
                         {"tags": ["job-record"], "job": LANDED, "kind": "change", "created": "2026-01-01"})
        self.assertEqual(self.keys("2026-01-03-fix-stale/decide.md")["title"], "fix-stale")
        self.assertEqual(self.keys(LANDED + "/plan.md")["kind"], "plan")
        self.assertEqual(self.keys(LANDED + "/plan-review-r1.md")["kind"], "review")
        self.assertEqual(self.keys(LANDED + "/open.md")["kind"], "note")
        self.assertEqual(self.keys(LANDED + "/decide-old.md")["kind"], "note")
        self.assertRegex(self.keys("no-date/landed.md")["created"], r"^\d{4}-\d\d-\d\d$")

    def test_commit_only_for_one_merge_commit(self):
        _, lines = self.run_tool("--worktree", self.repo, "--write")
        self.assertEqual(self.keys(LANDED + "/landed.md")["commit"], self.seven)
        self.assertTrue([line for line in lines if line.endswith("commit #7=" + self.seven)])
        self.run_tool("--write")
        for rel in ("2026-01-05-fix-landed-unchecked/landed.md", "no-date/landed.md"):
            self.assertNotIn("commit", self.keys(rel))
            self.assertTrue([line for line in lines if line.startswith("skipped: %s " % rel)], rel)
        self.put("2026-01-09-fix-two-packets/landed-A2.md", "PR #404\n")
        _, lines = self.run_tool("--worktree", self.repo, "--write")
        self.assertEqual(self.keys("2026-01-09-fix-two-packets/landed-A2.md")["packet"], "A2")
        self.assertIn("skipped: 2026-01-09-fix-two-packets/landed-A2.md no merge commit of #404", lines)

    def test_number_with_two_commits_names_none(self):
        self.put("2026-02-01-fix-twice/landed.md", "PR #8\n")
        _, lines = self.run_tool("--worktree", self.repo, "--write")
        self.assertNotIn("commit", self.keys("2026-02-01-fix-twice/landed.md"))
        self.assertIn("skipped: 2026-02-01-fix-twice/landed.md 2 merge commits of #8", lines)

    def test_a_note_naming_several_numbers_gains_no_commit(self):
        for index, text in enumerate(("PR #7 and #8", "PR #7 to #9", "PRs 7, 9", "PR #7, see #9",
                                      "PR %s and 7" % ("9" * 5000))):
            rel = "2026-02-%02d-fix-many/landed.md" % (index + 1)
            self.put(rel, text + "\n")
            _, lines = self.run_tool("--worktree", self.repo, "--write")
            self.assertNotIn("commit", self.keys(rel), text[:20])
            self.assertTrue([line for line in lines if line.startswith("skipped: %s 2 " % rel)], text[:20])

    def test_no_worktree_adds_no_commit_and_starts_no_process(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process")):
            code, lines = self.run_tool("--write")
        self.assertEqual(code, 0)
        self.assertNotIn("commit", self.keys(LANDED + "/landed.md"))
        self.assertIn("skipped: %s/landed.md no --worktree" % LANDED, lines)

    def test_second_run_writes_nothing(self):
        self.run_tool("--write")
        before, (code, lines) = self.snapshot(), self.run_tool("--write")
        self.assertEqual((code, self.snapshot()), (0, before))
        self.assertFalse([line for line in lines if line.startswith(("added:", "refused:", "would add:"))])


class Refusals(Base):
    def test_git_that_cannot_run_or_hangs_writes_nothing(self):
        before = self.snapshot()
        for failure in (FileNotFoundError("git"), subprocess.TimeoutExpired("git", 1)):
            with mock.patch.object(subprocess, "run", side_effect=failure):
                code, lines = self.run_tool("--worktree", self.repo, "--write")
            self.assertEqual(code, 2)
            self.assertIn("git log", lines[0])
        code, _ = self.run_tool("--worktree", self.jobs + "/absent", "--write")
        self.assertEqual((code, self.snapshot()), (2, before))
        self.jobs += "-absent"
        self.assertEqual(self.run_tool()[0], 2)

    def test_hostile_names_links_and_bytes_are_refused_and_the_run_goes_on(self):
        outside = os.path.join(self.top, "outside")
        os.mkdir(outside)
        with open(os.path.join(outside, "o.md"), "w") as handle:
            handle.write("o\n")
        os.symlink(outside, os.path.join(self.jobs, "2026-03-01-fix-link"))
        os.symlink(os.path.join(outside, "o.md"), os.path.join(self.jobs, LANDED, "link.md"))
        self.put("-hyphen/decide.md", "d\n")
        self.put("2026-03-02-a..b/decide.md", "d\n")
        self.put(LANDED + "/-x.md", "x\n")
        self.put(LANDED + "/a\nb.md", "x\n")
        self.put(LANDED + "/a\\b.md", "x\n")
        self.put(LANDED + "/latin.md", b"\xff\n")
        code, lines = self.run_tool("--write")
        self.assertEqual(code, 1)
        self.assertEqual(len([line for line in lines if line.startswith("refused:")]), 8, lines)
        for rel in ("-hyphen/decide.md", "2026-03-02-a..b/decide.md", LANDED + "/-x.md", LANDED + "/latin.md"):
            self.assertFalse(self.read(rel).startswith(b"---"), rel)
        with open(os.path.join(outside, "o.md")) as handle:
            self.assertEqual(handle.read(), "o\n")
        self.assertTrue(os.path.islink(os.path.join(self.jobs, LANDED, "link.md")))
        self.assertTrue(self.read("no-date/landed.md").startswith(b"---"))

    def test_failed_rename_stops_and_leaves_a_rerun_to_finish(self):
        real, calls = os.replace, []

        def replace(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("boom")
            real(source, target)
        names = set(self.snapshot())
        with mock.patch.object(os, "replace", replace):
            code, lines = self.run_tool("--write")
        self.assertEqual((code, len(calls), set(self.snapshot())), (1, 2, names))
        self.assertTrue([x for x in lines if x.startswith("stopped:") and os.path.relpath(calls[1], self.jobs) in x])
        self.assertIn("plan copy: %s/plan-copy.md" % LANDED, self.run_tool()[1])
        self.assertFalse(self.read(os.path.relpath(calls[1], self.jobs)).startswith(b"---"))
        self.assertEqual(self.run_tool("--write")[0], 0)


if __name__ == "__main__":
    unittest.main()
