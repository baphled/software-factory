"""Specs for checks/merged_records.py: a scratch project (test_new_packet.Project) with the fixture plan installed, a
bare remote that "merges" and a jobs folder; the check runs as a command beside the answer and the reader."""
import contextlib
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "checks"))

import merged_packets  # noqa: E402
import merged_records  # noqa: E402
import next_packet  # noqa: E402
import profile  # noqa: E402
from test_new_packet import COMMIT, PLAN_TEXT, Project, git_env  # noqa: E402
from test_plans_install import LINE, fixture_sessions, standard_plan  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, "checks", "merged_records.py")
ANSWER, WRITER, READER = (os.path.join(HERE, name) for name in ("next_packet.py", "record_merge.py", "merged_packets.py"))
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
NONE, MISSING = "merged records: none missing, %d merged packets read", "merged records: %s merged with no record: %s"
JOB = "2026-12-21-fixture"


def packet(ident, deps=()):
    """One packet of the five-packet plan; its deliverable is its own file."""
    block = ('```json\n{"allowed_paths": ["%s.py"], "protected_paths": [], "deliverables_new": ["%s.py"], "watched": [], '
             '"depends_on": [%s]}\n```\n' % (ident.lower(), ident.lower(), ", ".join('"%s"' % d for d in deps)))
    return ident, "Packet %s: a title" % ident, ", ".join(deps) or "none", block


# the blocked packet is listed after the one it waits for: the validator wants an earlier packet for a dependency;
# the unmerged packet comes before the merged one with no record, so that the latter prints on a `ready: line
FIVE = standard_plan("PLAN-SF-001", "r1", [packet("M1"), packet("M2"), packet("M5"), packet("M3"), packet("M4", ["M5"])])


def files(*folders):
    return sorted(os.path.join(base, name) for folder in folders for base, _, names in os.walk(folder) for name in names)


class Fixture(unittest.TestCase):
    """The project, a bare remote fetched into its clone and an empty jobs folder; the plan TEXT is installed."""

    TEXT = PLAN_TEXT

    def setUp(self):
        self.enterContext(mock.patch.object(tempfile, "tempdir", "/var/tmp"))  # as test_next_packet: no dot folder, or the install refuses
        self.project = Project()
        self.addCleanup(self.project.remove)
        plan = pathlib.Path(self.project.tmp, "plan.md")
        plan.write_text(self.TEXT)
        with mock.patch("test_new_packet.fixture_sessions",  # more than four packets: the reviewer must hold LINE
                        lambda tmp, paths: fixture_sessions(tmp, paths, review_terms=[LINE])):
            run = self.project.install(str(plan))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.enterContext(mock.patch.dict(os.environ, FACTORY_HOME=self.project.home))
        self.remote, self.branch = (profile.load(self.project.worktree).values["repository"][k] for k in ("remote", "integration_branch"))
        self.bare, self.other, self.jobs = (os.path.join(self.project.tmp, name) for name in ("remote.git", "other", "jobs"))
        self.git(self.project.tmp, "init", "-q", "--bare", self.bare)
        self.git(self.project.tmp, "init", "-q", "-b", self.branch, self.other)
        self.git(self.other, "remote", "add", "origin", self.bare)
        self.merge("start")
        self.project.git("remote", "add", self.remote, self.bare)
        self.project.git("fetch", "-q", self.remote)
        os.mkdir(self.jobs)

    def git(self, where, *args):
        done = subprocess.run(["git", "-C", where, *args], env=git_env(self.project.user_home), capture_output=True, check=True)
        return done.stdout.decode().strip()

    def merge(self, subject):
        """A first-parent commit on the remote with SUBJECT; its full id."""
        self.git(self.other, *COMMIT, "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", subject)
        self.git(self.other, "push", "-q", "origin", self.branch)
        return self.git(self.other, "rev-parse", "HEAD")

    def tool(self, script, *extra, path="", flags=("-B",)):
        """(exit, stdout lines, stderr lines) of SCRIPT run on the project, as CI runs the pipeline."""
        env = git_env(self.project.user_home)
        env.update(FACTORY_HOME=self.project.home, PATH=path + os.pathsep + env["PATH"])
        done = subprocess.run([sys.executable, "-I", *flags, script, "--worktree", self.project.worktree, *extra], env=env,
                              capture_output=True, text=True, check=False, timeout=120)
        return done.returncode, done.stdout.splitlines(), done.stderr.splitlines()

    def check(self, *extra, **options):
        return self.tool(CHECK, "--jobs", self.jobs, *extra, **options)

    def landed(self, packet, pr, commit, name=JOB):
        """A job folder NAME whose decide.md names PACKET, with the landed file record_merge.py writes."""
        os.makedirs(os.path.join(self.jobs, name))
        pathlib.Path(self.jobs, name, "decide.md").write_text("%s: a job\n" % packet)
        self.assertEqual(self.tool(WRITER, "--pr", str(pr), "--commit", commit, "--job", name, "--jobs", self.jobs, "--date", "d")[0], 0)


class MergedRecords(Fixture):
    def test_a_merged_packet_with_no_record_is_named_and_is_not_once_the_writer_ran(self):
        commit = self.merge("feat(x): add it (PLAN-SF-001 WM1) (#12)")
        self.assertEqual(self.check(), (1, [MISSING % ("PLAN-SF-001/WM1", "pull request 12 " + commit)], []))
        self.landed("PLAN-SF-001 packet WM1", 12, commit)
        self.assertEqual(self.check(), (0, [NONE % 1], []))

    def test_a_symlinked_job_folder_holding_a_landed_file_delivers_for_both(self):
        self.landed("PLAN-SF-001 packet WM1", 1, self.merge("feat: one (PLAN-SF-001 WM1) (#1)"), name="real")
        os.symlink("real", os.path.join(self.jobs, "link"))
        self.assertEqual(self.check(), (0, [NONE % 1], []))

    def test_a_packet_of_a_plan_that_is_not_installed_is_not_listed_and_a_lower_case_title_is_named_as_printed(self):
        self.merge("feat: other (PLAN-SF-009 ZZ9) (#5)")
        self.assertEqual(self.check(), (0, [NONE % 1], []))
        commit = self.merge("fix: it (plan-sf-001 wm1) (#3)")
        self.assertEqual(self.check(), (1, [MISSING % ("PLAN-SF-001/WM1", "pull request 3 " + commit)], []))

    def test_two_pull_requests_for_one_packet_are_one_line_in_the_reader_s_order(self):
        first = self.merge("feat: a (PLAN-SF-001 WM1) (#1)")
        second = self.merge("feat: b (PLAN-SF-001 WM1) (#2)")
        self.assertEqual(self.check(), (1, [MISSING % ("PLAN-SF-001/WM1", "pull request 2 %s; pull request 1 %s" % (second, first))], []))

    def test_two_merges_of_one_packet_one_named_in_lower_case_are_one_merged_packet_read(self):
        self.landed("PLAN-SF-001 packet WM1", 1, self.merge("feat: a (PLAN-SF-001 WM1) (#1)"))
        self.merge("fix: b (plan-sf-001 wm1) (#2)")
        self.assertEqual(self.check(), (0, [NONE % 1], []))

    def test_a_plans_folder_that_cannot_be_read_is_exit_2_with_one_line(self):
        self.merge("feat: one (PLAN-SF-001 WM1) (#1)")
        shutil.rmtree(self.project.evidence_dir("plans"))
        code, out, err = self.check()
        self.assertEqual((code, out, len(err)), (2, [], 1))

    def test_a_fault_after_a_packet_is_found_prints_none_of_it(self):
        self.merge("feat: one (PLAN-SF-001 WM1) (#1)")
        os.unlink(os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md"))  # the reader names it; the answer cannot read
        code, out, err = self.check()
        self.assertEqual((code, out, len(err)), (2, [], 1))

    def test_the_fetch_and_the_answer_s_child_process_are_waited_for(self):
        commit = self.merge("feat: one (PLAN-SF-001 WM1) (#1)")
        self.project.deliver("started", "PLAN-SF-001/WM1", with_delivery=False)
        # the plan approval beside the packet record: state 2, where the answer runs its child (delivery_status.py)
        approval = pathlib.Path(self.project.evidence_dir("attempts"), "started",
                                self.project.values()["records"]["plan_approval_file"])
        approval.write_text("{}\n")
        self.project.git("fetch", "-q", self.remote)  # the local ref holds it: a hanging fetch leaves it to be read
        script = pathlib.Path(self.project.tmp, "bin", "git")  # a fetch that never ends; every other call reaches git
        script.parent.mkdir()
        script.write_text('#!/bin/sh\nfor a in "$@"; do [ "$a" = fetch ] && exec sleep 30; done\nexec %s "$@"\n' % shutil.which("git"))
        script.chmod(0o755)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(merged_packets, "FETCH_SECONDS", 1), mock.patch.dict(
                os.environ, PATH=str(script.parent) + os.pathsep + os.environ["PATH"]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), mock.patch.object(next_packet.subprocess, "run", wraps=subprocess.run) as run:
            code = merged_records.main(["--worktree", self.project.worktree, "--jobs", self.jobs])
        self.assertEqual((code, out.getvalue().splitlines(), err.getvalue().splitlines()),
                         (1, [MISSING % ("PLAN-SF-001/WM1", "pull request 1 " + commit)],
                          ["merged_packets: fetch failed (timed out after 1 s); reading the local ref"]))
        children = [call.args[0] for call in run.call_args_list if os.path.join(HERE, "delivery_status.py") in call.args[0]]
        self.assertEqual(len(children), 1)  # the answer's child ran once: every other wrapped call is git

    def test_nothing_is_written_in_the_store_or_the_jobs_folder_not_even_a_bytecode_cache(self):
        self.landed("PLAN-SF-001 packet WM1", 1, self.merge("feat: one (PLAN-SF-001 WM1) (#1)"))
        plans, before = self.project.evidence_dir("plans"), files(os.path.dirname(self.project.evidence_dir("plans")), self.jobs)
        self.assertEqual(self.check(flags=()), (0, [NONE % 1], []))
        self.assertEqual((files(os.path.dirname(plans), self.jobs), os.path.exists(os.path.join(plans, "__pycache__"))), (before, False))

    def test_the_ref_is_fetched_before_the_answer_is_compared(self):
        commit = self.merge("feat: late (PLAN-SF-001 WM1) (#9)")  # merged after the clone's fetch
        self.assertEqual(self.check("--offline"), (0, [NONE % 0], []))
        self.assertEqual(self.check(), (1, [MISSING % ("PLAN-SF-001/WM1", "pull request 9 " + commit)], []))

    def test_a_folder_name_or_a_subject_with_a_control_character_prints_none(self):
        commit = self.merge("fix: \x1b]0;t\x07 $(x) (PLAN-SF-001 WM1) (#5)")
        pathlib.Path(self.jobs, "bad\x1b[31mname").mkdir()  # the writer refuses such a name: the folder is made by hand
        pathlib.Path(self.jobs, "bad\x1b[31mname", "decide.md").write_text("PLAN-SF-001 packet WM2: a job\n")
        self.assertEqual(self.check(), (1, [MISSING % ("PLAN-SF-001/WM1", "pull request 5 " + commit)], []))
        plans = self.project.evidence_dir("plans")
        # a packet record names the plan the answer cannot read: attempts_of() adds its plan_ref to the plans judged however
        # the index is read (a bare backticked name needs its loose scan). \u0007 is six characters in the file: json.load
        # refuses a raw control character, and attempts_of() then skips the record
        attempt = pathlib.Path(self.project.evidence_dir("attempts"), "named")
        attempt.mkdir(parents=True)
        (attempt / "packet.json").write_text('{"packet_id": "PLAN-SF-001/WM2", "plan_ref": "bad\\u0007name.md"}')
        pathlib.Path(plans, "bad\x07name.md").write_text("")
        code, out, err = self.check()
        self.assertEqual((code, out, len(err), "badname.md" in err[0], CONTROL.search("".join(err))), (2, [], 1, True, None))


class FivePackets(Fixture):
    """The agreement case: one store of five packets, both commands run on it."""

    TEXT = FIVE

    def test_the_check_names_what_the_reader_and_the_answer_share(self):
        commits = [self.merge("feat: %s (PLAN-SF-001 M%d) (#%d)" % (word, n, n)) for n, word in enumerate(("one", "two", "three", "four"), 1)]
        self.project.deliver("one", "PLAN-SF-001/M1")  # delivered by a note
        self.landed("PLAN-SF-001 packet M2", 2, commits[1])  # delivered by a landed file
        _, reader, _ = self.tool(READER)
        _, answer, _ = self.tool(ANSWER, "--jobs", self.jobs)
        named = {line.split("\t")[0].casefold() for line in reader}
        printed = {line.split(" ", 1)[1].split(" -- ")[0].casefold() for line in answer if line.startswith(("next: ", "ready: ", "blocked: "))}
        self.assertEqual(named & printed, {"plan-sf-001/m3", "plan-sf-001/m4"})  # the fifth is not merged: printed, not read
        code, found, _ = self.check()
        self.assertEqual((code, {line.split(" ")[2].casefold() for line in found}), (1, named & printed))
        self.assertEqual(found, [MISSING % ("PLAN-SF-001/M%d" % n, "pull request %d %s" % (n, commits[n - 1])) for n in (4, 3)])  # the reader's order: newest first

    def test_a_merged_packet_the_answer_prints_started_or_refused_is_still_named(self):
        """Packets the answer prints `refused:`, `started:`, `refused at start:` and `ready:` are all still named."""
        commits = [self.merge("feat: x (PLAN-SF-001 M%d) (#%d)" % (n, n)) for n in (1, 2, 3, 4)]
        self.project.deliver("one", "PLAN-SF-001/M1", with_delivery=False)
        self.project.deliver("two", "PLAN-SF-001/M2", with_delivery=False)
        pathlib.Path(self.project.evidence_dir("attempts"), "two", self.project.values()["records"]["plan_approval_file"]).write_text("{}\n")
        self.landed("PLAN-SF-001 packet M5", 5, self.merge("feat: y (PLAN-SF-001 M5) (#5)"))
        _, answer, _ = self.tool(ANSWER, "--jobs", self.jobs)
        self.assertEqual([line.split(" -- ")[0] for line in answer if not line.startswith("run:")], [
            "next: PLAN-SF-001/M3", "started: PLAN-SF-001/M2", "refused: PLAN-SF-001/M1", "refused at start: PLAN-SF-001/M4"])
        self.assertEqual(self.check(), (1, [MISSING % ("PLAN-SF-001/M%d" % n, "pull request %d %s" % (n, commits[n - 1]))
                                            for n in (4, 3, 2, 1)], []))


if __name__ == "__main__":
    unittest.main()
