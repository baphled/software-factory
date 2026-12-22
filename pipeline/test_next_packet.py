"""Specs for next_packet.py on a scratch project (test_new_packet.Project) with a fixture plan of three packets: WM2
depends on WM1 and WM3 on PLAN-SF-009/XX1, a packet of another plan. Each names what fails without the rule: a
dependency with a receipt but no delivery.json is not delivered (WM2 stays blocked); an unanswered `Owner-only:`
decision of a job is the named block; a delivered packet is never printed as next; a cross-plan dependency counts;
a packet with two attempts takes the furthest; the command never runs; an unreadable attempts folder exits 2; a
packet the title line of a landed job names is delivered, and nothing else of a job delivers one."""
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import front_matter  # noqa: E402
import next_packet  # noqa: E402
from test_new_packet import Project, TOOL, git_env  # noqa: E402
from test_plans_install import standard_plan  # noqa: E402

NEXT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "next_packet.py")
BLOCK = """```json
{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": [], "watched": [], "depends_on": %s}
```
"""
PLAN = standard_plan("PLAN-SF-001", "r1", [
    ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
    ("WM2", "second-thing: The second packet", "WM1", BLOCK % '["WM1"]'),
    ("WM3", "third-thing: The third packet", "PLAN-SF-009/XX1", BLOCK % "[]")])


class NextPacket(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        path = os.path.join(self.project.tmp, "plan.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(PLAN)
        run = self.project.install(path)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.jobs = os.path.join(self.project.tmp, "jobs")

    def attempt(self, slug, packet_id, *files):
        folder = os.path.join(self.project.evidence_dir("attempts"), slug)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "packet.json"), "w", encoding="utf-8") as handle:
            json.dump({"packet_id": packet_id, "plan_ref": "local:/evidence/Knowledge/Plans/plan.md"}, handle)
        for name in files:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write("{}\n")

    def job(self, text, folder="j1", landed=False):
        os.makedirs(os.path.join(self.jobs, folder), exist_ok=True)
        with open(os.path.join(self.jobs, folder, "decide.md"), "wb") as handle:
            handle.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        if landed:
            with open(os.path.join(self.jobs, folder, "landed.md"), "w", encoding="utf-8") as handle:
                handle.write("# Landed\n")

    def run_next(self, *extra):
        env = git_env(self.project.user_home)
        env["FACTORY_HOME"] = self.project.home
        return subprocess.run([sys.executable, "-I", "-B", NEXT, "--worktree", self.project.worktree, "--jobs", self.jobs,
                               *extra], env=env, capture_output=True, text=True, check=False)

    def test_no_attempt_names_the_first_packet_its_command_and_what_blocks_the_rest(self):
        run = self.run_next()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        lines = run.stdout.splitlines()
        self.assertEqual(lines[0], "next: PLAN-SF-001/WM1 -- first-thing: The first packet")
        self.assertIn("new_packet.py", lines[1])
        self.assertIn("first-thing WM1 plan.md", lines[1])
        self.assertIn("author turn", lines[1])
        self.assertEqual(lines[2:], ["blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1",
                                     "blocked: PLAN-SF-001/WM3 -- waits for PLAN-SF-009/XX1"])

    def test_a_plain_name_beside_a_dependency_id_waits_for_the_same_packet(self):
        """The reader takes each `PLAN/ID` token of a Dependencies line, so `the scheduler (PLAN-SF-009/XX1)` gives the
        same waits-for line as the bare id. Without the validator accepting the name, the install here is refused."""
        named = PLAN.replace("- **Dependencies:** PLAN-SF-009/XX1", "- **Dependencies:** the scheduler (PLAN-SF-009/XX1)")
        self.assertNotEqual(named, PLAN)
        other = Project()
        self.addCleanup(other.remove)
        path = os.path.join(other.tmp, "plan.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(named)
        run = other.install(path)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        env = git_env(other.user_home)
        env["FACTORY_HOME"] = other.home
        run = subprocess.run([sys.executable, "-I", "-B", NEXT, "--worktree", other.worktree,
                              "--jobs", os.path.join(other.tmp, "jobs")], env=env, capture_output=True, text=True,
                             check=False)
        self.assertEqual(run.stderr, "")
        self.assertEqual(run.stdout.replace(other.tmp, "TMP"), self.run_next().stdout.replace(self.project.tmp, "TMP"))
        self.assertIn("blocked: PLAN-SF-001/WM3 -- waits for PLAN-SF-009/XX1", run.stdout.splitlines())

    def test_the_index_block_adds_no_backticked_name_so_the_answer_is_the_same_without_it(self):
        """Spec (e) of the index block: the answer reads every backticked `.md` name of the page, so the block must
        hold none; the same reading with the block removed gives the same lines."""
        index = os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md")
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("```dataview", text)
        body = text[text.index("```dataview"):]
        block = body[:body.index("\n```", 3)] + "\n```\n"
        self.assertEqual(re.findall(r"`([^`/ ]+\.md)`", block), [])  # the reader of next_packet.py
        with_block = self.run_next()
        with open(index, "w", encoding="utf-8") as handle:
            handle.write(text.replace(block, ""))
        self.assertEqual((with_block.returncode, with_block.stderr), (0, ""))
        self.assertEqual(self.run_next().stdout, with_block.stdout)
        self.assertIn("next: PLAN-SF-001/WM1", with_block.stdout)

    def next_for(self, *plans):
        """The output of next on a scratch project holding each (file name, plan text)."""
        other = Project()
        self.addCleanup(other.remove)
        for name, text in plans:
            path = os.path.join(other.tmp, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            run = other.install(path)
            self.assertEqual((run.returncode, run.stderr), (0, ""))
        env = git_env(other.user_home)
        env["FACTORY_HOME"] = other.home
        run = subprocess.run([sys.executable, "-I", "-B", NEXT, "--worktree", other.worktree,
                              "--jobs", os.path.join(other.tmp, "jobs")], env=env, capture_output=True, text=True,
                             check=False)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return run.stdout.splitlines()

    def test_every_further_ready_packet_is_listed_not_hidden(self):
        lines = self.next_for(("plan.md", standard_plan("PLAN-SF-001", "r1", [
            ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
            ("WM2", "second-thing: The second packet", "none", BLOCK % "[]")])))
        self.assertTrue(lines[0].startswith("next: PLAN-SF-001/WM1"), lines)
        self.assertIn("ready: PLAN-SF-001/WM2 -- second-thing: The second packet", lines)

    def test_a_bare_packet_id_in_the_dependencies_line_blocks_even_when_depends_on_is_empty(self):
        lines = self.next_for(("plan.md", standard_plan("PLAN-SF-001", "r1", [
            ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
            ("WM2", "second-thing: The second packet", "WM1", BLOCK % "[]")])))
        self.assertIn("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1", lines)

    def test_a_superseded_revision_adds_no_packets(self):
        lines = self.next_for(
            ("plan.md", standard_plan("PLAN-SF-001", "r1", [
                ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
                ("WM2", "second-thing: The old second packet", "WM1", BLOCK % '["WM1"]')])),
            ("plan2.md", standard_plan("PLAN-SF-001", "r2", [
                ("WM1", "first-thing: The first packet", "none", BLOCK % "[]")])))
        self.assertEqual([l.split(" -- ")[0] for l in lines if not l.startswith("run:")], ["next: PLAN-SF-001/WM1"])

    def test_a_ready_line_comes_before_the_blocked_lines(self):
        lines = self.next_for(("plan.md", standard_plan("PLAN-SF-001", "r1", [
            ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
            ("WM2", "second-thing: The second packet", "none", BLOCK % "[]"),
            ("WM3", "third-thing: The third packet", "WM1", BLOCK % "[]")])))
        kinds = [l.split(":")[0] for l in lines]
        self.assertEqual(kinds, ["next", "run", "ready", "blocked"])

    def test_a_packet_id_followed_by_a_dot_suffix_is_not_the_bare_id(self):
        """WM1.1 is a valid packet id: a Dependencies line naming it waits for WM1.1 and not for WM1 as well."""
        lines = self.next_for(("plan.md", standard_plan("PLAN-SF-001", "r1", [
            ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
            ("WM1.1", "second-thing: The second packet", "none", BLOCK % "[]"),
            ("WM2", "third-thing: The third packet", "WM1.1", BLOCK % "[]")])))
        self.assertEqual([l for l in lines if l.startswith("blocked:")],
                         ["blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1.1"])

    def test_a_dependency_with_a_receipt_but_no_delivery_is_not_delivered(self):
        self.attempt("a1", "PLAN-SF-001/WM1", "plan-approval.json")
        lines = self.run_next().stdout.splitlines()
        self.assertTrue(lines[0].startswith("next: PLAN-SF-001/WM1"), lines)
        self.assertIn("ship.sh", lines[1])
        self.assertIn("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1", lines)

    def test_a_packet_with_a_record_and_no_receipt_names_the_review_turn_and_the_signer(self):
        self.attempt("a1", "PLAN-SF-001/WM1")
        line = self.run_next().stdout.splitlines()[1]
        self.assertIn("plan-review turn", line)
        self.assertIn("approve.sh", line)

    def test_a_delivered_packet_is_not_printed_again_and_unblocks_the_next(self):
        self.attempt("a1", "PLAN-SF-001/WM1", "plan-approval.json", "delivery.json")
        out = self.run_next().stdout
        self.assertTrue(out.startswith("next: PLAN-SF-001/WM2 -- "), out)
        self.assertNotIn("WM1", out.replace("waits for PLAN-SF-001/WM1", ""))

    def test_two_attempts_take_the_furthest_state_and_a_cross_plan_dependency_is_met_by_its_delivery(self):
        self.attempt("a1", "PLAN-SF-001/WM1")
        self.attempt("a2", "PLAN-SF-001/WM1", "plan-approval.json", "delivery.json")
        self.attempt("a3", "PLAN-SF-009/XX1", "delivery.json")
        out = self.run_next().stdout.splitlines()
        self.assertTrue(out[0].startswith("next: PLAN-SF-001/WM2"), out)
        self.assertEqual(out[2:], ["ready: PLAN-SF-001/WM3 -- third-thing: The third packet"])  # met, so listed ready

    def test_everything_delivered_prints_done(self):
        for number, name in enumerate(("WM1", "WM2", "WM3")):
            self.attempt("a%d" % number, "PLAN-SF-001/" + name, "delivery.json")
        self.assertEqual(self.run_next().stdout, "done: every packet delivered\n")

    def test_an_unanswered_owner_only_decision_is_the_named_block(self):
        self.job("PLAN-SF-001 WM1\nOwner decision: spend money?\nOwner-only: outward\n")
        out = self.run_next().stdout.splitlines()
        self.assertEqual(out[0], "blocked: PLAN-SF-001/WM1 -- owner-only decision in jobs/j1")
        self.job("PLAN-SF-001 WM1\nOwner decision: spend money?\nOwner-only: outward\nOwner's answer: yes, 2026-12-18\n")
        self.assertTrue(self.run_next().stdout.startswith("next: PLAN-SF-001/WM1"))

    def test_a_default_decision_does_not_block(self):
        self.job("PLAN-SF-001 WM1\nOwner decision: which name?\nDefault: the short one\n")
        self.assertTrue(self.run_next().stdout.startswith("next: PLAN-SF-001/WM1"))

    def test_a_landed_job_whose_title_names_a_packet_has_delivered_it(self):
        self.attempt("a1", "PLAN-SF-001/WM1")  # delivered wins over an earlier state
        self.job("# first-thing: PLAN-SF-001 packet WM1, the first packet\nChange: it.\n", landed=True)
        out = self.run_next().stdout
        self.assertTrue(out.startswith("next: PLAN-SF-001/WM2 -- "), out)
        self.assertNotIn("WM1", out)

    def test_landed_jobs_alone_deliver_every_packet_in_either_title_shape(self):
        self.job("# both: PLAN-SF-001 packet WM1 and PLAN-SF-001 packet WM2\n", landed=True)
        self.job("# third-thing: the third packet (PLAN-SF-001 packet WM3)\n", "j2", landed=True)
        run = self.run_next()
        self.assertEqual((run.stdout, run.stderr), ("done: every packet delivered\n", ""))

    def test_a_job_that_is_not_landed_or_names_the_packet_elsewhere_delivers_nothing(self):
        """Each case gives the answer of the project with no job: no landed.md; landed-1.md instead; the phrase in
        the body only; a longer packet id; another plan's id; a decide.md that is empty, missing or not text."""
        plain = self.run_next()
        self.assertEqual(plain.stderr, "")
        title = "# first-thing: PLAN-SF-001 packet WM1\n"
        self.job(title)
        self.job(title, "j2")
        with open(os.path.join(self.jobs, "j2", "landed-1.md"), "w", encoding="utf-8") as handle:
            handle.write("# Landed\n")
        self.job("# a plain title\nIt follows PLAN-SF-001 packet WM1.\n", "j3", landed=True)
        self.job("# longer: PLAN-SF-001 packet WM1a\n", "j4", landed=True)
        self.job("# other plan: PLAN-SF-009 packet WM1\n", "j5", landed=True)
        self.job("", "j6", landed=True)
        self.job(b"# PLAN-SF-001 packet WM1 \xff\n", "j7", landed=True)
        self.job(title, "j8", landed=True)
        os.remove(os.path.join(self.jobs, "j8", "decide.md"))
        run = self.run_next()
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, plain.stdout, ""))

    def counted(self, text, landed=True):
        """Whether WM1 is delivered when the one job holds this decide note: then the next packet is WM2."""
        self.job(text, "j9", landed=landed)
        run = self.run_next()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return run.stdout.startswith("next: PLAN-SF-001/WM2")

    def test_a_note_with_front_matter_is_read_from_its_first_body_line(self):
        """Red on the base, which reads the literal first line of the file: `---`."""
        title = "# first-thing: PLAN-SF-001 packet WM1, the first packet\n"
        for name, text in (("block", "---\ntitle: x\n---\n" + title), ("crlf", "---\r\ntitle: x\r\n---\r\n" + title),
                           ("none", title)):
            with self.subTest(name):
                self.assertTrue(self.counted(text), name)

    def test_a_blank_or_missing_first_body_line_delivers_nothing_and_a_note_is_read_as_today(self):
        phrase = "# first-thing: PLAN-SF-001 packet WM1\n"
        for name, text in (("blank first line", "\n" + phrase), ("only a block", "---\nk: v\n---\n"),
                           ("block then blank line", "---\nk: v\n---\n\n" + phrase),
                           ("phrase in the block only", "---\nt: PLAN-SF-001 packet WM1 | x\n---\nplain\n"),
                           ("dashes mid-body", "# x\n---\n" + phrase + "---\n"),
                           ("dashes first, no closing line", "---\n" + phrase),
                           ("a later byte that does not decode", b"---\na: 1\n---\n" + phrase.encode() + b"\xff")):
            with self.subTest(name):
                self.assertFalse(self.counted(text), name)

    def test_the_phrase_is_matched_wherever_it_stands_on_the_line_and_a_lone_return_ends_it(self):
        self.assertTrue(self.counted("---\nk: v\n---\n[a](../b.md) done: PLAN-SF-001 packet WM1 (x)\n"))
        self.assertFalse(self.counted("# first: x\rPLAN-SF-001 packet WM1\n"))
        self.assertTrue(self.counted("# first: PLAN-SF-001 packet WM1\rmore\n"))

    def test_an_unanswered_owner_only_decision_in_a_note_with_front_matter_is_still_found(self):
        self.job("---\nk: v\n---\nPLAN-SF-001 WM1\nOwner decision: spend money?\nOwner-only: outward\n")
        self.assertEqual(self.run_next().stdout.splitlines()[0],
                         "blocked: PLAN-SF-001/WM1 -- owner-only decision in jobs/j1")

    def test_a_reader_that_cannot_load_exits_2_with_one_line_only_for_a_note_with_a_block(self):
        env = git_env(self.project.user_home)
        env["FACTORY_HOME"] = self.project.home
        argv = ["--worktree", self.project.worktree, "--jobs", self.jobs]

        real = importlib.util.spec_from_file_location

        def refuse_reader(name, *args, **kwargs):
            if name == "front_matter_dataview":
                raise OSError("gone")
            return real(name, *args, **kwargs)

        def run():
            err = io.StringIO()
            with mock.patch.dict(os.environ, env), mock.patch.object(front_matter, "_READER", []), \
                    mock.patch.object(front_matter.importlib.util, "spec_from_file_location", side_effect=refuse_reader), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(err):
                return next_packet.main(argv), out.getvalue(), err.getvalue()
        self.job("# first-thing: PLAN-SF-001 packet WM1\n", landed=True)
        code, out, err = run()  # no block: the reader is never loaded
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("next: PLAN-SF-001/WM2"), out)
        self.job("---\nk: v\n---\n# first-thing: PLAN-SF-001 packet WM1\n", "j2", landed=True)
        code, out, err = run()
        self.assertEqual((code, out, len(err.splitlines())), (2, "", 1))
        self.assertIn("Dataview reader cannot be loaded", err)
        os.remove(os.path.join(self.jobs, "j2", "landed.md"))  # unlanded: next_packet never read it
        code, out, err = run()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("next: PLAN-SF-001/WM2"), out)

    def test_a_reader_that_fails_on_its_own_import_still_exits_2_with_one_line_of_stderr(self):
        """The reader prints its own line and exits 2: the script folds that text into its one line."""
        env = git_env(self.project.user_home)
        env["FACTORY_HOME"] = self.project.home
        self.job("---\nk: v\n---\n# first-thing: PLAN-SF-001 packet WM1\n", landed=True)
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(front_matter, "_READER", []), \
                mock.patch.dict(sys.modules, {"icm": None}), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(err):
            code = next_packet.main(["--worktree", self.project.worktree, "--jobs", self.jobs])
        err = err.getvalue()
        self.assertEqual((code, out.getvalue(), len(err.splitlines())), (2, "", 1), err)
        self.assertTrue(err.startswith("next_packet: "), err)
        self.assertIn("Dataview reader cannot be loaded", err)
        self.assertIn("dataview cannot start", err)

    def test_a_note_with_no_block_and_crlf_line_ends_is_read_as_before(self):
        self.assertTrue(self.counted("# first-thing: PLAN-SF-001 packet WM1\r\nmore\r\n"))

    def test_the_answer_creates_no_file(self):
        self.job("---\nk: v\n---\n# first-thing: PLAN-SF-001 packet WM1\n", landed=True)
        listing = lambda: sorted(os.path.join(base, n) for base, ds, fs in os.walk(self.project.tmp) for n in ds + fs)  # noqa: E731
        before = listing()
        self.run_next()
        self.assertEqual(listing(), before)

    def test_named_by_jobs_returns_every_job_that_names_a_packet_landed_or_not(self):
        validator = next_packet.load(os.path.join(self.project.evidence_dir("plans"), "validate_plan.py"), "v")
        self.job("# first-thing: PLAN-SF-001 packet WM1 and PLAN-SF-001 packet WM2\n", "j1")
        self.job("# a plain title\n", "j2")
        self.job("# x: PLAN-SF-001 packet WM3\n", "j3", landed=True)
        self.assertEqual(next_packet.named_by_jobs(self.jobs, validator),
                         {"j1": ["PLAN-SF-001/WM1", "PLAN-SF-001/WM2"], "j3": ["PLAN-SF-001/WM3"]})
        self.assertEqual(next_packet.landed_by_jobs(self.jobs, validator), {"PLAN-SF-001/WM3"})

    def test_a_named_plan_alone_and_it_writes_nothing(self):
        before = sorted(os.listdir(self.project.evidence_dir("plans")))
        run = self.run_next("plan.md")
        self.assertEqual(run.returncode, 0)
        self.assertEqual(sorted(os.listdir(self.project.evidence_dir("plans"))), before)
        self.assertFalse(os.path.exists(os.path.join(self.project.evidence_dir("attempts"), "first-thing")))

    def test_an_unreadable_plan_or_attempts_folder_exits_2_naming_it(self):
        run = self.run_next("missing.md")
        self.assertEqual(run.returncode, 2)
        self.assertIn("missing.md", run.stderr)
        attempts = self.project.evidence_dir("attempts")
        os.makedirs(os.path.dirname(attempts), exist_ok=True)
        with open(attempts, "w", encoding="utf-8") as handle:
            handle.write("not a folder")
        run = self.run_next()
        self.assertEqual(run.returncode, 2)
        self.assertIn("attempts", run.stderr)


if __name__ == "__main__":
    unittest.main()
