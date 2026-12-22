"""land-pr.sh, land-commits.sh and finish-job.sh over a scratch repository, a stub gh and stub sleeps."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECK = HERE.parent.parent / "pipeline" / "checks" / "pr_body.py"
READER = HERE.parent.parent / "pipeline" / "front_matter.py"  # the check loads it by path
BODY = "## What\na\n## Why\nb\n## How it is checked\nc\n## Not in this change\nd\n"
WRITER = """import os, sys
a = dict(x.lstrip("-").split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
a.update({k.lstrip("-"): v for k, v in zip(sys.argv[1:], sys.argv[2:]) if k.startswith("--") and "=" not in k})
if "check-title" in a:
    open(os.environ["STUB"] + "/log", "a").write("writer title\\n")
    if os.environ.get("OLD"): sys.stderr.write("record_merge.py: error: unrecognized arguments\\n"); sys.exit(2)
    if a["job"] == "pk" and not a["check-title"].endswith("(PLAN-1 P1)"):  # job pk names PLAN-1 P1
        sys.stderr.write("record_merge: the title of pk must end with (PLAN-1 P1)\\n"); sys.exit(3)
    sys.exit(0)
if os.environ.get("WRITER_EXIT"):
    sys.exit(int(os.environ["WRITER_EXIT"]))
open(os.environ["STUB"] + "/log", "a").write("writer record\\n")
path = os.path.join(a["jobs"], a["job"], "landed.md")
old = open(path).read() if os.path.exists(path) else ""
open(path, "w").write(old + ("Also merged: " if old else "Pull request: %s\\nMerge commit: " % a["pr"]) + a["commit"] + "\\n")
"""
STUBS = {
    "gh": """echo "gh $*" >>"$STUB/log"
case "$1 $2" in
 "pr list") echo "$EXISTING";; "pr create") echo https://forge/pull/7;;
 "pr view") if [[ $* == *body* ]]; then cat "$STUB/live"; elif [[ $* == *mergeCommit* ]]; then
   if [[ -n $LATE && ! -e $STUB/late ]]; then : >"$STUB/late"; else cat "$STUB/commit"; fi; else cat "$STUB/state" 2>/dev/null; fi;;
 "pr checks") printf '%b\\n' "$CHECKS";; "pr merge") [[ -z $REFUSE ]] || exit 1; echo MERGED >"$STUB/state"; printf '%040x\\n' $RANDOM$RANDOM >"$STUB/commit"; rm -f $GONE;;
 "run list") echo "$RUN";;
esac""",
    "sleep": 'echo "sleep $1" >>"$STUB/log"',
    "git": 'echo "git $*" >>"$STUB/log"; exec "$REALGIT" "$@"',
}
TOOLS = "bash cat python3 grep sed awk date dirname head stat rm seq".split()


class LandingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = t = Path(tmp.name)
        (t / "bin").mkdir()
        for tool in TOOLS:
            (t / "bin" / tool).symlink_to(shutil.which(tool))
        for name, text in STUBS.items():
            (t / "bin" / name).write_text("#!/bin/bash\n" + text + "\n")
            (t / "bin" / name).chmod(0o755)
        self.job = t / "ws" / "jobs" / "j"
        self.job.mkdir(parents=True)
        (self.job / "pr-body.md").write_text(BODY)
        (t / "live").write_text(BODY)
        self.env = {"PATH": str(t / "bin"), "HOME": str(t), "STUB": str(t), "REALGIT": shutil.which("git"),
                    "FACTORY_PLAN_HOME": str(t / "ws"), "PI_SESSION_ID": "alice", "GIT_CONFIG_NOSYSTEM": "1",
                    "EXISTING": "", "REFUSE": "", "GONE": "", "LATE": "", "CHECKS": r"ci\tpass", "RUN": "completed success"}
        self.env.update({f"GIT_{who}_{part}": "a@x" for who in ("AUTHOR", "COMMITTER") for part in ("NAME", "EMAIL")})
        seed, self.repo, self.wt = t / "seed", t / "factory.git", t / "factory.git" / "wt-x"
        (seed / "pipeline" / "checks").mkdir(parents=True)
        shutil.copy(CHECK, seed / "pipeline" / "checks")
        shutil.copy(READER, seed / "pipeline")
        (seed / "pipeline" / "record_merge.py").write_text(WRITER)
        (seed / "factory.toml").write_text('admission_context = "adm"\n')
        for step in (("init", "-q", "-b", "next"), ("add", "-A"), ("commit", "-qm", "base")):
            self.git(seed, *step)
        self.git(t, "clone", "-q", "--bare", seed, self.repo)
        self.git(self.repo, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        self.git(self.repo, "fetch", "-q", "origin")
        self.git(self.repo, "worktree", "add", "-q", "-b", "feat/x", self.wt, "origin/next")

    def git(self, cwd, *args):
        done = subprocess.run([self.env["REALGIT"], *map(str, args)], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True, timeout=30)
        return done.stdout

    def run_tool(self, name, *args, cwd=None, tools=HERE, **env):
        (self.t / "log").write_text("")
        done = subprocess.run([str(Path(tools) / name), *map(str, args)], cwd=cwd or self.wt,
                              env=dict(self.env, **env), capture_output=True, text=True, timeout=60)
        self.log = (self.t / "log").read_text().splitlines()
        self.assertEqual([], list(self.t.glob("ws/jobs/*/pr-body.md.live")))
        return done

    def land(self, title="title", job="j", **env):
        return self.run_tool("land-pr.sh", self.wt, "feat/x", title, job, **env)

    def count(self, prefix):
        return sum(line.startswith(prefix) for line in self.log)

    def test_clean_run_merges_and_pushes_before_it_opens_the_pull_request(self):
        done = self.land()
        self.assertEqual((0, "j #7 MERGED\nnext CI: completed success\n"), (done.returncode, done.stdout), done.stderr)
        calls = [" ".join(line.split()[:3]) for line in self.log]
        self.assertLess(calls.index("git push -q"), calls.index("gh pr create"))
        (self.t / "state").unlink()
        self.assertIn("j #3 MERGED", self.land(EXISTING="3").stdout)
        self.assertEqual(0, self.count("gh pr create"))

    def test_bad_body_stops_before_any_git_command_and_no_gh_before_any_push(self):
        for body in (None, "## What\n"):
            (self.job / "pr-body.md").unlink(missing_ok=True)
            if body:
                (self.job / "pr-body.md").write_text(body)
            done = self.land()
            self.assertEqual((1, []), (done.returncode, self.log), done.stdout)
        (self.job / "pr-body.md").write_text(BODY)
        (self.t / "bin" / "gh").unlink()
        self.assertEqual((1, 0), (self.land().returncode, self.count("git push")))

    def test_bad_live_body_and_failing_check_merge_nothing(self):
        done = self.land(CHECKS=r"ci\tfail")
        self.assertIn("j #7: CI failed\nci\tfail", done.stdout)
        self.assertEqual((1, 0), (done.returncode, self.count("gh pr merge")))
        (self.t / "live").write_text("## What\n")
        done = self.land()  # the body on the forge is checked too
        self.assertIn("PR body does not follow", done.stdout)
        self.assertEqual((1, 0), (done.returncode, self.count("gh pr merge")))

    def test_refused_merge_is_tried_three_times_and_each_loop_ends_at_its_count(self):
        done = self.land(REFUSE="1", CHECKS=r"ci\tpending", RUN="in_progress ")
        self.assertNotIn("MERGED", done.stdout)
        counts = [self.count(x) for x in ("gh pr merge", "gh pr checks", "gh run list", "sleep 15", "sleep 60")]
        self.assertEqual([3, 180, 60, 240, 3], counts)

    def test_hostile_job_name_or_title_is_refused_before_any_git_command(self):
        calls = [("land-pr.sh", self.wt, "feat/x", "a\nb", "j")]
        for job in ("a/b", "..", "-j", ""):
            calls += [("land-pr.sh", self.wt, "feat/x", "t", job), ("land-commits.sh", "x", job),
                      ("finish-job.sh", job, "x", "7")]
        for call in calls:
            done = self.run_tool(*call)
            self.assertEqual((2, []), (done.returncode, self.log), (call, done.stdout, done.stderr))
        for pr in ("-7", "seven", "7;id"):
            done = self.run_tool("finish-job.sh", "j", "x", pr)
            self.assertEqual((2, []), (done.returncode, self.log), (pr, done.stdout, done.stderr))

    def test_land_commits_lands_in_commit_order_and_stops_at_the_first_failure(self):
        for subject in ("first", "second"):
            self.git(self.wt, "commit", "-q", "--allow-empty", "-m", subject)
        for env, code, titles in (({"REFUSE": "1"}, 1, ["first"] * 3), ({}, 0, ["first", "second"])):
            done = self.run_tool("land-commits.sh", "x", "j", **env)
            made = [line.split("--title ")[1].split()[0] for line in self.log if line.startswith("gh pr create")]
            self.assertEqual((code, titles), (done.returncode, made), done.stdout + done.stderr)
            if env:
                self.git(self.repo, "worktree", "remove", self.repo / "wt-x-c1")

    def test_finish_job_from_an_installed_copy_writes_landed_releases_and_removes(self):
        for call in (("land-pr.sh", self.wt, "feat/x", "t", "j"), ("finish-job.sh", "j", "x", "7"), ("land-commits.sh", "x", "j")):
            done = self.run_tool(*call, FACTORY_PLAN_HOME="")  # neither the variable nor jobs/ above the script
            self.assertEqual((2, "no workspace: set FACTORY_PLAN_HOME\n"), (done.returncode, done.stderr))
        done = self.run_tool("land-commits.sh", "x", "j", FACTORY_PLAN_HOME=str(self.t / "none"))
        self.assertEqual((2, "no workspace: set FACTORY_PLAN_HOME\n"), (done.returncode, done.stderr))
        (self.job / "claim.md").write_text("claimed-by: alice\n")
        (self.t / "commit").write_text("%040x\n" % 77)
        tools = self.t / "ws" / "_tools"
        shutil.copytree(HERE, tools)
        done = self.run_tool("finish-job.sh", "j", "x", "7", tools=tools, FACTORY_PLAN_HOME="")
        self.assertEqual((0, "j finished\n"), (done.returncode, done.stdout), done.stderr)
        self.assertEqual(f"Pull request: 7\nMerge commit: {(self.t / 'commit').read_text()}", (self.job / "landed.md").read_text())
        self.assertFalse((self.job / "claim.md").exists() or self.wt.exists())
        self.assertNotIn("feat/x", self.git(self.repo, "branch"))

    def packet_job(self):
        (self.t / "ws" / "jobs" / "pk").mkdir()
        (self.t / "ws" / "jobs" / "pk" / "pr-body.md").write_text(BODY)

    def test_a_packet_job_needs_the_packets_bracket_in_the_title_before_any_rebase_or_push(self):
        self.packet_job()
        for title in ("bare title", "x (PLAN-1 P2)"):
            done = self.land(title, "pk")
            self.assertEqual((2, ["writer title"], ""), (done.returncode, self.log, done.stdout), (title, done.stderr))
            self.assertEqual(1, len(done.stderr.splitlines()))  # one line, with the bracket; the stub git logged no push
            self.assertIn("(PLAN-1 P1)", done.stderr)
        done = self.land("-x (PLAN-1 P1)", "pk")
        self.assertEqual((2, []), (done.returncode, self.log), done.stderr)
        done = self.land(OLD="1")  # a branch cut before the title mode: its cause is shown, not a refused title
        self.assertEqual((1, ["writer title"]), (done.returncode, self.log), done.stderr)
        self.assertIn("unrecognized", done.stderr)
        self.assertNotIn("refused title", done.stderr)
        done = self.land("a b 'c' (PLAN-1 P1)", "pk")  # the title reaches the writer as one argument
        self.assertEqual((0, "pk #7 MERGED"), (done.returncode, done.stdout.splitlines()[0]), done.stderr)

    def test_a_clean_run_leaves_landed_with_the_pull_request_and_merge_commit_after_the_fetch(self):
        for late in ("", "1"):
            (self.job / "landed.md").unlink(missing_ok=True)
            self.assertEqual(0, self.land(LATE=late).returncode)
            commit = (self.t / "commit").read_text()
            self.assertEqual(f"Pull request: 7\nMerge commit: {commit}", (self.job / "landed.md").read_text())
            self.assertEqual(1 if late else 0, self.count("sleep 5"))
            calls = [" ".join(x.split()[:3]) for x in self.log]
            self.assertLess(calls.index("writer title"), calls.index("git rebase -q"))  # checked before the rebase and the push
            fetched = len(calls) - 1 - calls[::-1].index("git fetch -q")
            self.assertTrue(calls.index("gh pr merge") < fetched < calls.index("writer record"), calls)
            (self.t / "state").unlink()

    def test_a_writer_that_fails_or_is_absent_after_the_merge_is_exit_9_after_the_merged_line(self):
        for env in ({"WRITER_EXIT": "3"}, {"GONE": str(self.wt / "pipeline" / "record_merge.py")}):
            done = self.land(**env)
            self.assertEqual(9, done.returncode, done.stderr)
            self.assertRegex(done.stdout, r"\Aj #7 MERGED\nj #7: record not written; run: .*record_merge\.py.*\n\Z")
            self.assertNotIn("backfill", done.stdout)  # the repair is the writer, never the backfill command
            self.assertFalse((self.job / "landed.md").exists())
            (self.t / "state").unlink()
            self.git(self.wt, "checkout", "-q", "--", ".")

    def test_land_commits_leaves_one_landed_file_with_one_also_merged_line_and_stops_at_exit_9(self):
        for subject in ("first", "second"):
            self.git(self.wt, "commit", "-q", "--allow-empty", "-m", subject)
        done = self.run_tool("land-commits.sh", "x", "j", WRITER_EXIT="3")
        self.assertEqual((9, 1), (done.returncode, self.count("gh pr merge")), done.stdout)
        self.assertIn("j #7 MERGED\nj #7: record not written", done.stdout)  # both lines pass the grep
        self.git(self.repo, "worktree", "remove", self.repo / "wt-x-c1")
        done = self.run_tool("land-commits.sh", "x", "j")
        text = (self.job / "landed.md").read_text()
        self.assertEqual((0, 1, 1), (done.returncode, text.count("Also merged: "), text.count("Pull request: ")), done.stdout)

    def test_finish_job_keeps_every_byte_of_a_landed_file_and_makes_an_absent_one_through_the_writer(self):
        self.git(self.repo, "worktree", "add", "-q", "-b", "feat/y", self.repo / "wt-y", "origin/next")
        (self.job / "claim.md").write_text("claimed-by: alice\n")
        (self.job / "landed.md").write_bytes(b"# mine\r\nno newline")
        done = self.run_tool("finish-job.sh", "j", "y", "7")
        self.assertEqual((0, b"# mine\r\nno newline", 0), (done.returncode, (self.job / "landed.md").read_bytes(),
                         self.count("gh ")), done.stderr)
        (self.t / "commit").write_text("%040x\n" % 5)
        (self.job / "landed.md").unlink()
        done = self.run_tool("finish-job.sh", "j", "x", "7", WRITER_EXIT="3")
        kept = (self.job / "claim.md").exists() and self.wt.exists()
        self.assertEqual((9, True, kept), (done.returncode, done.stdout.startswith("j #7: record not written"), kept), done.stderr)
        self.assertFalse((self.job / "landed.md").exists())  # exit 9: the claim and the worktree stay for a second run
        done = self.run_tool("finish-job.sh", "j", "x", "7")
        text = f"Pull request: 7\nMerge commit: {(self.t / 'commit').read_text()}"
        self.assertEqual((0, text, False), (done.returncode, (self.job / "landed.md").read_text(), self.wt.exists()), done.stderr)
        self.assertFalse((self.job / "claim.md").exists())

    def test_no_process_is_left_running(self):
        for env in ({}, {"WRITER_EXIT": "3"}):
            self.land(**env)
            files = [str(p) for p in Path("/proc").glob("[0-9]*/cmdline")]
            done = subprocess.run(["grep", "-la", "-f", "-", *files], input=str(self.t).encode(), capture_output=True)
            self.assertEqual(b"", done.stdout, done.stdout.decode())  # no command line names the scratch folder
