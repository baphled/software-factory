"""status.py and claim.sh over temporary workspaces."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import status

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "pipeline"))  # the spec only: the script itself imports nothing from there
import front_matter  # noqa: E402

BLOCK = "---\nstatus: open\nowner: [a, b]\n---\n"


def run(name, *args, home=None, cwd=None):
    """Run a script with FACTORY_PLAN_HOME set to `home` (unset when None). status.py has mode 644: it runs by interpreter."""
    env = {k: v for k, v in os.environ.items() if k != "FACTORY_PLAN_HOME"}
    env.update(PI_SESSION_ID="alice", **({"FACTORY_PLAN_HOME": str(home)} if home else {}))
    cmd = [sys.executable, "-I"] if name.endswith(".py") else []
    return subprocess.run([*cmd, str(Path(cwd or HERE) / name), *map(str, args)], env=env, cwd=cwd,
                          capture_output=True, text=True, timeout=30)


def make_job(root, name, **files):
    """Create jobs/<name>/ holding the given files (name -> text)."""
    folder = Path(root) / "jobs" / name
    folder.mkdir(parents=True)
    for file, text in files.items():
        (folder / file.replace("_", ".", 1)).write_text(text, encoding="utf-8")
    return folder


class TitleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def title(self, text):
        return status.title_of(make_job(self.root, "j", decide_md=text))

    def test_the_text_after_the_colon_is_the_title(self):
        self.assertEqual(self.title("# 2026-12-18-feature-x: show the title\n\nbody\n"), "show the title")

    def test_no_decide_or_no_colon_gives_no_title(self):
        self.assertEqual(status.title_of(make_job(self.root, "a")), "")
        self.assertEqual(self.title("# no colon here\n"), "")

    def test_a_tab_or_escape_becomes_a_space(self):
        self.assertEqual(self.title("# j: a\tb\x1b[31mc\n"), "a b [31mc")

    def test_a_long_title_is_cut_to_80_columns(self):
        self.assertEqual(len(self.title("# j: " + "w" * 200 + "\n")), 80)

    def test_the_list_keeps_stage_and_next_columns_and_adds_the_title(self):
        make_job(self.root, "j", decide_md="# j: hello\nOwner decision: none\n")
        make_job(self.root, "k")
        out = subprocess.run(["python3", "-I", str(HERE / "status.py"), self.root], capture_output=True, text=True,
                             check=True).stdout.splitlines()
        rows = [line.split("\t") for line in out]
        self.assertEqual(rows[0][0:2], ["j", "1 of 4 decided"])
        self.assertEqual(rows[0][4], "hello")
        self.assertEqual(len(rows[1]), 3)


class BodyRuleTest(unittest.TestCase):
    """The script's own body rule equals `split` of pipeline/front_matter.py, which breaks lines on newlines only."""

    TABLE = ("", "\n", "plain\n", "---", "---\n", "---\nx\n", "---\n---\n", BLOCK, BLOCK.rstrip("\n"),
             BLOCK + "\n\n# t: x\n", BLOCK + "a\n---\nb\n", "---\na: 1\n---\n---\nb\n", "--- \na: 1\n---\nb\n",
             "---\r\na: 1\r\n---\r\nb\r\nc\r\n", "---\ra: 1\r---\rb\r", "x\n---\na: 1\n---\ny\n",
             "---\na: 1\x0c---\nb\n", "---\na: 1\u2028---\nb\n", "---\na: 1\x85---\nb\n", "---\na: 1\x1c---\nb\n",
             "---\u2028a: 1\n---\nb\n", "---\na: 1\n---\x0cb\n", "---\na: 1\n---\nb\x0c---\nc\n")

    def test_the_body_is_the_body_split_gives(self):
        for text in self.TABLE:
            with self.subTest(text=text):
                self.assertEqual(status.body_of(text), front_matter.split(text)[1])


class FirstLineTest(unittest.TestCase):
    """The four first-line reads take the first line of the body, so a block changes nothing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.count = 0

    def job(self, **files):
        self.count += 1
        return make_job(self.root, "j%d" % self.count, **files)

    def test_a_decide_note_with_a_block_gives_the_title_it_gives_without(self):
        text = "# j: show the title\nOwner decision: none\n"
        self.assertEqual(status.title_of(self.job(decide_md=BLOCK + text)), "show the title")
        self.assertEqual(status.title_of(self.job(decide_md=text)), "show the title")

    def test_a_title_is_taken_from_the_first_body_line_only(self):
        for text in ("---\ntitle: x\n---\n", BLOCK + "no heading\n", BLOCK + "\n# j: late\n", "---\n# j: in\n---\n"):
            with self.subTest(text=text):
                self.assertEqual(status.title_of(self.job(decide_md=text)), "")
        self.assertEqual(status.title_of(self.job(decide_md="---\n# j: no end\n")), "")

    def test_a_check_note_with_a_block_gives_the_stage_it_gives_without(self):
        for note in ("pass\n", "pass: all green\n", "fail: a test\n", "\n\npass\n", "\n\nfail: x\n", "pass\n---\n"):
            with self.subTest(note=note):
                plain = status.stage(self.job(decide_md="Owner decision: none\n", change_md="x", check_md=note))
                held = status.stage(self.job(decide_md="Owner decision: none\n", change_md="x", check_md=BLOCK + note))
                self.assertEqual(held, plain)
        failed = status.stage(self.job(decide_md="Owner decision: none\n", change_md="x", check_md=BLOCK + "fail: why\n"))
        self.assertEqual(failed, ("2 of 4 check failed: fail: why", status.PAGES[1]))

    def test_a_check_note_that_is_only_a_block_or_starts_with_dashes_is_read_as_before(self):
        for note, first in (("---\npass\n---\n", ""), ("---\npass\n", "---"), ("---\n", "---"), ("---\n---\n", "")):
            with self.subTest(note=note):
                got = status.stage(self.job(decide_md="Owner decision: none\n", change_md="x", check_md=note))[0]
                self.assertEqual(got, "2 of 4 check failed: " + first)

    def test_a_stopped_or_superseded_note_with_a_block_shows_its_first_body_line(self):
        for name, text, shown in (("stopped_md", "stopped: carried by X\n", "stopped: carried by X"),
                                  ("stopped_md", "carried by X\n", "stopped: carried by X"),
                                  ("superseded_md", "delivered inside other\n", "delivered inside another job: delivered inside other")):
            for note in (text, BLOCK + text, BLOCK + "\n\n  " + text):
                with self.subTest(name=name, note=note):
                    self.assertEqual(status.stage(self.job(**{name: note}))[0], shown)
        self.assertEqual(status.stage(self.job(stopped_md=BLOCK))[0], "stopped: ")
        self.assertEqual(status.stage(self.job(superseded_md=BLOCK))[0], "delivered inside another job")
        self.assertEqual(status.stage(self.job(stopped_md="---\nstopped: x\n"))[0], "stopped: ---")

    def test_the_lines_of_a_block_never_reach_the_board(self):
        block = "---\nheading: # j: leaked\nword: pass\nnote: stopped: leaked\n---\n"
        self.assertEqual(status.title_of(self.job(decide_md=block + "# j: real\n")), "real")
        self.assertEqual(status.stage(self.job(decide_md="Owner decision: none\n", change_md="x",
                                               check_md=block + "fail: real\n"))[0], "2 of 4 check failed: fail: real")
        self.assertEqual(status.stage(self.job(stopped_md=block + "stopped: real\n"))[0], "stopped: real")
        self.assertEqual(status.stage(self.job(superseded_md=block + "real\n"))[0], "delivered inside another job: real")

    def test_a_default_in_a_block_still_reaches_the_board(self):
        text = "---\nOwner decision: which\nDefault: take it\n---\n# j: t\n"
        self.assertEqual(status.stage(self.job(decide_md=text))[0], "1 of 4 decided, on default: take it")

    def test_a_note_that_cannot_be_decoded_gives_what_it_gave_and_the_other_rows_print(self):
        bad = self.job(decide_md="x")
        (bad / "decide.md").write_bytes(BLOCK.encode() + b"# j: \xff\n")
        (bad / "stopped.md").write_bytes(BLOCK.encode() + b"stopped: \xff\n")
        self.assertEqual(status.title_of(bad), "")
        self.assertEqual(status.stage(bad)[0], "stopped: ")
        self.job(decide_md="# j: other\nOwner decision: none\n")
        done = run("status.py", "--all", self.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([line.split("\t")[0] for line in done.stdout.splitlines()], ["j1", "j2"])

    def test_a_control_character_or_escape_is_printed_as_before(self):
        text = "# j: a\x1b[31m\x07b\n"
        self.assertEqual(status.title_of(self.job(decide_md=BLOCK + text)), status.title_of(self.job(decide_md=text)))
        note = "stopped: \x1b[31mred\n"
        self.assertEqual(status.stage(self.job(stopped_md=BLOCK + note)), status.stage(self.job(stopped_md=note)))

    def test_a_symbolic_link_is_read_as_before(self):
        target = self.root / "target.md"
        target.write_text(BLOCK + "# j: linked\n", encoding="utf-8")
        folder = self.job()
        (folder / "decide.md").symlink_to(target)
        self.assertEqual(status.title_of(folder), "linked")
        (folder / "stopped.md").symlink_to(self.root / "missing.md")  # a dangling link is no note
        self.assertEqual(status.stage(folder)[0], "1 of 4 decided")

    def test_the_four_reads_start_no_process(self):
        folder = self.job(decide_md=BLOCK + "# j: t\nOwner decision: none\n", check_md=BLOCK + "pass\n", change_md="x")
        other = self.job(stopped_md=BLOCK + "stopped: x\n")
        third = self.job(superseded_md=BLOCK + "y\n")
        with mock.patch.object(status.subprocess, "run", side_effect=AssertionError("process")):
            status.title_of(folder), status.stage(folder), status.stage(other), status.stage(third)


class BoardTest(unittest.TestCase):
    """The board for a store is the same when every document gains a block; the script needs no pipeline folder."""

    DOCS = {"a": {"decide_md": "# a: first\nOwner decision: none\n"},
            "b": {"decide_md": "# b: second\nOwner decision: none\n", "change_md": "x", "check_md": "fail: no\n"},
            "c": {"decide_md": "# c: third\nOwner decision: x\nDefault: go\n"},
            "d": {"decide_md": "# d: fourth\nOwner decision: q\n"},
            "e": {"stopped_md": "stopped: carried\n"},
            "f": {"superseded_md": "inside g\n"},
            "g": {"decide_md": "no heading\n", "change_md": "x", "check_md": "pass\n"},
            "h": {"decide_md": "# h: five\n", "landed_md": "Release: not recorded by the pipeline\n"},
            "i": {"decide_md": "# i: six\n", "change_md": "x", "check_md": "\n\nfail: blank first\n"}}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)

    def store(self, name, prefix):
        root = self.t / name
        for job, files in self.DOCS.items():
            make_job(root, job, **{f: (prefix if f != "landed_md" else "") + text for f, text in files.items()})
        return root

    def test_the_board_is_byte_identical_when_every_document_gains_a_block(self):
        plain, held = self.store("plain", ""), self.store("held", BLOCK)
        for args in ((), ("--all",)):
            with self.subTest(args=args):
                a, b = run("status.py", *args, plain), run("status.py", *args, held)
                self.assertEqual((a.returncode, b.returncode), (0, 0))
                self.assertEqual(a.stdout, b.stdout)
                self.assertIn("first", a.stdout)

    def test_a_copy_with_no_pipeline_folder_prints_the_same_board_and_changes_nothing(self):
        held = self.store("held", BLOCK)
        make_job(held, "k").joinpath("claim.md").write_text("claimed-by: alice\n", encoding="utf-8")
        bare = self.t / "bare" / "tools"
        shutil.copytree(HERE, bare, ignore=shutil.ignore_patterns("__pycache__", "test_*"))
        self.assertFalse((bare.parent / "pipeline").exists())

        def listing():
            return sorted((str(p), p.stat().st_mtime_ns) for base in (held, bare) for p in [base, *base.rglob("*")])

        before = listing()
        done = run("status.py", "--all", held, cwd=bare)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines()[0], "a\t1 of 4 decided\t" + str(bare.parent / "stages" / "02-change.md") + "\t\tfirst")
        self.assertEqual(listing(), before)
        imports = [l for l in (HERE / "status.py").read_text(encoding="utf-8").splitlines() if l.startswith(("import ", "from "))]
        self.assertEqual(imports, ["import os", "import subprocess", "import sys", "import time", "from pathlib import Path"])

    def test_an_unreadable_jobs_folder_fails_as_before(self):
        root = self.store("held", BLOCK)
        (root / "jobs").chmod(0)
        self.addCleanup((root / "jobs").chmod, 0o755)
        done = run("status.py", root)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("PermissionError", done.stderr)


class StageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_a_job_with_nothing_is_not_started(self):
        folder = make_job(self.root, "j")
        self.assertEqual(status.stage(folder)[0], "not started")

    def test_an_unanswered_owner_decision_waits_for_the_owner(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: which name\n\nOwner's answer:\n")
        self.assertEqual(status.stage(folder)[0], "waiting for the owner")

    def test_a_failed_check_sends_the_job_back_to_change(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: none\n", change_md="x", check_md="fail: a test\n")
        self.assertEqual(status.stage(folder)[1], status.PAGES[1])

    def test_every_stage_page_exists_in_the_installed_workflow(self):
        self.assertEqual([p for p in status.PAGES if not Path(p).is_file()], [])

    def test_a_superseded_job_shows_the_line_and_counts_as_finished(self):
        folder = make_job(self.root, "j", superseded_md="delivered inside other\n")
        self.assertTrue(status.stage(folder)[0].startswith(status.FINISHED))

    def test_a_full_job_is_landed(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: none\n", change_md="x", check_md="pass\n",
                          landed_md="x")
        self.assertEqual(status.stage(folder)[0], "4 of 4 landed")

    def landed(self, text):
        self.count = getattr(self, "count", 0) + 1
        return status.stage(make_job(self.root, f"l{self.count}", landed_md=text))

    def test_a_landed_file_with_the_pipeline_words_is_not_finished(self):
        words = "not recorded by the pipeline"
        for text in (f"# j: landed\nPull request: 1\nRelease (if one was cut): {words}\nInstaller result: {words}\n",
                     f"Release (if one was cut): {words}\nInstaller result: done\n",
                     f"Release: x\nInstaller result: {words.upper()}\nAlso merged: pull request 2 at abc\n"):
            with self.subTest(text=text):
                self.assertEqual(self.landed(text), ("merged, landing not finished", status.PAGES[3]))
                self.assertFalse(self.landed(text)[0].startswith(status.FINISHED))

    def test_a_landed_file_without_the_words_is_landed(self):
        for text in ("Release: v1\nInstaller result: ok\n", "Date: today\nPull request: 3\n", "x"):
            self.assertEqual(self.landed(text), ("4 of 4 landed", "nothing"))

    def test_the_words_outside_the_release_and_installer_lines_do_not_count(self):
        self.assertEqual(self.landed("Date: not recorded by the pipeline\n")[0], "4 of 4 landed")

    def test_a_landed_folder_or_unreadable_file_is_as_before(self):
        folder = make_job(self.root, "k")
        (folder / "landed.md").mkdir()
        before = status.stage(folder)[0]
        self.assertNotIn("landing", before)
        bad = make_job(self.root, "m")
        (bad / "landed.md").write_bytes(b"Release: not recorded by the pipeline\xff\n")
        self.assertEqual(status.stage(bad)[0], "4 of 4 landed")

    def test_the_listing_shows_an_unfinished_landing_without_all(self):
        words = "Release: not recorded by the pipeline\n"
        make_job(self.root, "a", landed_md=words)
        make_job(self.root, "b", landed_md="Release: v1\n")
        (Path(self.root) / "jobs" / "c" / "landed.md").mkdir(parents=True)
        done = run("status.py", self.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[0], f"a\tmerged, landing not finished\t{status.PAGES[3]}")
        self.assertNotIn("b\t", done.stdout)
        self.assertIn("(1 finished jobs not listed", done.stdout)

    def test_a_landed_job_is_finished_whatever_other_files_it_lacks(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: none\n", check_md="pass\n", landed_md="x")
        self.assertEqual(status.stage(folder)[0], "4 of 4 landed")

    def test_one_later_answer_covers_several_decisions(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: a\n\nOwner decision: b\n\nOwner's answer: both\n")
        self.assertNotEqual(status.stage(folder)[0], "waiting for the owner")

    def test_an_answer_not_directly_under_the_decision_still_answers_it(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: a\n\nNotes.\n\nOwner's answer: yes\n")
        self.assertNotEqual(status.stage(folder)[0], "waiting for the owner")

    def test_a_decision_after_the_last_answer_still_waits(self):
        folder = make_job(self.root, "j", decide_md="Owner decision: a\nOwner's answer: yes\nOwner decision: b\n")
        self.assertEqual(status.stage(folder)[0], "waiting for the owner")

    def test_an_answer_line_with_a_date_or_decision_number_counts(self):
        text = "Owner decision: 3. size\n\nOwner's answer to decision 3 (1 Dec): \"1\"\n"
        folder = make_job(self.root, "j", decide_md=text)
        self.assertNotEqual(status.stage(folder)[0], "waiting for the owner")

    def test_an_answer_before_the_decision_does_not_answer_it(self):
        folder = make_job(self.root, "j", decide_md="Owner's answer: yes\nOwner decision: a\n")
        self.assertEqual(status.stage(folder)[0], "waiting for the owner")

    def stage_of(self, text, **files):
        self.count = getattr(self, "count", 0) + 1
        return status.stage(make_job(self.root, "d%d" % self.count, decide_md=text, **files))

    def test_a_defaulted_decision_proceeds_and_shows_its_default(self):
        state, nxt = self.stage_of("Owner decision: which name\nDefault: use the short one\n")
        self.assertEqual(state, "1 of 4 decided, on default: use the short one")
        self.assertEqual(nxt, status.PAGES[1])

    def test_an_owner_only_decision_waits(self):
        self.assertEqual(self.stage_of("Owner decision: the key\nOwner-only: secret\n")[0], "waiting for the owner")

    def test_an_old_decision_with_neither_line_still_waits(self):
        self.assertEqual(self.stage_of("Owner decision: which name\n")[0], "waiting for the owner")

    def test_an_answered_defaulted_decision_shows_no_default(self):
        state = self.stage_of("Owner decision: a\nDefault: x\nOwner's answer: y\n")[0]
        self.assertEqual(state, "1 of 4 decided")

    def test_an_answered_owner_only_decision_does_not_wait(self):
        text = "Owner decision: a\nOwner-only: login\nOwner's answer: done\n"
        self.assertNotEqual(self.stage_of(text)[0], "waiting for the owner")

    def test_a_decision_with_both_lines_or_an_empty_default_waits(self):
        self.assertEqual(self.stage_of("Owner decision: a\nDefault: x\nOwner-only: secret\n")[0],
                         "waiting for the owner")
        self.assertEqual(self.stage_of("Owner decision: a\nDefault:\n")[0], "waiting for the owner")

    def test_an_answer_line_with_no_colon_does_not_crash_the_board(self):
        self.assertEqual(self.stage_of("Owner decision: a\nOwner's answer yes\n")[0], "waiting for the owner")

    def test_a_decision_that_says_none_with_more_words_is_no_decision(self):
        for text in ("none.", "none outstanding", "none beyond the above; the owner sees the plan"):
            self.assertNotEqual(self.stage_of("Owner decision: %s\n" % text)[0], "waiting for the owner", text)

    def test_two_of_three_packets_landed_stays_unfinished(self):
        state = self.stage_of("Owner decision: none\n", **{"change-a1.md": "x"}, **{"change-b1.md": "x"}, **{"change-c1.md": "x"},
                              **{"landed-a1.md": "x"}, **{"landed-b1.md": "x"})[0]
        self.assertFalse(state.startswith(status.FINISHED))
        self.assertIn("2 of 3 packets landed", state)

    def test_all_packets_landed_is_finished(self):
        state = self.stage_of("Owner decision: none\n", **{"change-a1.md": "x"}, **{"change-b1.md": "x"}, **{"landed-a1.md": "x"}, **{"landed-b1.md": "x"})[0]
        self.assertTrue(state.startswith(status.FINISHED))

    def test_a_packet_landed_without_a_change_file_counts(self):
        self.assertTrue(self.stage_of("Owner decision: none\n", **{"landed-a1.md": "x"})[0].startswith(status.FINISHED))

    def test_an_answer_three_lines_down_answers_the_decision(self):
        text = "Owner decision: a\nOwner-only: login\n\nNotes.\n\nOwner's answer: yes\n"
        self.assertNotEqual(self.stage_of(text)[0], "waiting for the owner")

    def test_a_stopped_job_shows_its_line_and_counts_as_finished(self):
        state = self.stage_of("Owner decision: a\n", stopped_md="stopped: carried by PLAN-SF-009 packet X1\n")[0]
        self.assertEqual(state, "stopped: carried by PLAN-SF-009 packet X1")
        self.assertTrue(state.startswith(status.FINISHED))

    def test_a_packet_file_with_no_id_is_not_a_packet(self):
        state = self.stage_of("Owner decision: none\n", **{"landed-.md": "x"})[0]
        self.assertFalse(state.startswith(status.FINISHED))

    def test_a_default_belongs_to_its_own_decision_only(self):
        text = "Owner decision: a\nDefault: x\nOwner decision: b\n"
        self.assertEqual(self.stage_of(text)[0], "waiting for the owner")


class ClaimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "_tools").mkdir()
        script = self.root / "_tools" / "claim.sh"
        script.write_text((HERE / "claim.sh").read_text(encoding="utf-8"), encoding="utf-8")
        script.chmod(0o755)
        self.job = make_job(self.root, "j", decide_md="Owner decision: none\n")

    def run_claim(self, who, *args):
        env = {k: v for k, v in os.environ.items() if k != "FACTORY_PLAN_HOME"}
        env["PI_SESSION_ID"] = who
        return subprocess.run([str(self.root / "_tools" / "claim.sh"), *args], env=env, capture_output=True,
                              text=True, timeout=30)

    def test_a_claim_is_shown_with_its_holder(self):
        self.run_claim("alice", "j")
        self.assertIn("CLAIMED by alice", status.claim(self.job, time.time()))

    def test_another_session_is_refused_a_held_job(self):
        self.run_claim("alice", "j")
        self.assertEqual(self.run_claim("bob", "j").returncode, 1)

    def test_the_holder_may_refresh_its_claim(self):
        self.run_claim("alice", "j")
        self.assertEqual(self.run_claim("alice", "j").returncode, 0)

    def test_a_stale_claim_may_be_taken_over(self):
        self.run_claim("alice", "j")
        old = time.time() - 3 * 3600
        os.utime(self.job / "claim.md", (old, old))
        self.assertEqual(self.run_claim("bob", "j").returncode, 0)

    def test_a_stale_claim_is_marked_stale(self):
        self.run_claim("alice", "j")
        old = time.time() - 3 * 3600
        os.utime(self.job / "claim.md", (old, old))
        self.assertTrue(status.claim(self.job, time.time()).startswith("claim stale"))

    def test_release_removes_the_claim(self):
        self.run_claim("alice", "j")
        self.run_claim("alice", "--release", "j")
        self.assertFalse((self.job / "claim.md").exists())

    def test_an_unknown_job_is_refused(self):
        self.assertEqual(self.run_claim("alice", "nope").returncode, 2)


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.ws, self.other, self.bare, self.out = self.t / "ws", self.t / "other", self.t / "bare" / "tools", self.t / "out"
        self.job = make_job(self.ws, "j")
        make_job(self.other, "k")
        for dest in (self.ws / "tools", self.bare):  # a copy beside a jobs/ folder, and one with none beside it
            shutil.copytree(HERE, dest, ignore=shutil.ignore_patterns("__pycache__"))

    def first(self, *args, **kw):
        done = run("status.py", *args, **kw)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split("\t")[0]

    def test_lookup_order_and_a_home_with_no_jobs(self):
        self.assertEqual(self.first(cwd=self.ws / "tools"), "j")
        self.assertEqual(self.first(home=self.other, cwd=self.ws / "tools"), "k")
        self.assertEqual(self.first(self.ws, home=self.other), "j")
        self.assertTrue(self.first(home=self.t).startswith("no jobs:"))
        (self.t / "empty" / "jobs").mkdir(parents=True)
        self.assertTrue(self.first(home=self.t / "empty").startswith("no jobs:"))
        self.assertIn("claimed k", run("claim.sh", "k", home=self.other, cwd=self.bare).stdout)

    def test_no_workspace_or_a_bad_home_is_exit_2(self):
        for name, args in (("status.py", []), ("claim.sh", ["j"]), ("start-job.sh", ["j", "wt"])):
            for home in (None, "-x", self.t / "nowhere"):
                with self.subTest(name=name, home=home):
                    done = run(name, *args, home=home, cwd=self.bare)
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertIn("FACTORY_PLAN_HOME", done.stderr)

    def test_the_scripts_leave_no_process_running(self):
        cmd = f"python3 -I {HERE}/status.py; {HERE}/claim.sh j; {HERE}/claim.sh --release j"
        env = dict(os.environ, FACTORY_PLAN_HOME=str(self.ws), PI_SESSION_ID="alice")
        proc = subprocess.Popen(["bash", "-c", cmd], env=env, start_new_session=True, stdout=subprocess.DEVNULL)
        self.assertEqual(proc.wait(timeout=30), 0)
        with self.assertRaises(ProcessLookupError):  # any survivor keeps the process group alive
            os.killpg(proc.pid, 0)

    def test_an_unreadable_job_is_named_and_the_others_still_print(self):
        bad = make_job(self.ws, "bad")
        bad.chmod(0)
        self.addCleanup(bad.chmod, 0o755)
        done = run("status.py", self.ws)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([line.split("\t")[0] for line in done.stdout.splitlines()], ["bad", "j"])

    def test_start_job_by_a_relative_path_finds_claim_sh(self):
        subprocess.run(["git", "init", "-q", str(self.ws)], check=True)  # no origin: the fetch fails after the claim
        env = {k: v for k, v in os.environ.items() if k != "FACTORY_PLAN_HOME"}
        done = subprocess.run(["bash", "tools/start-job.sh", "j", "wt"], cwd=self.ws, env=dict(env, PI_SESSION_ID="a"),
                              capture_output=True, text=True, timeout=30)
        self.assertNotEqual(done.returncode, 0)
        self.assertTrue((self.job / "claim.md").is_file(), done.stderr)

    def test_bad_names_and_symlinks_are_refused_and_nothing_changes(self):
        self.out.mkdir()
        (self.out / "claim.md").write_text("keep", encoding="utf-8")
        (self.ws / "jobs" / "link").symlink_to(self.out)
        (self.job / "claim.md").symlink_to(self.out / "claim.md")
        before = sorted(self.ws.rglob("*"))
        bad = ("", ".", "..", "a/b", "../j", "a..b", "-x")
        runs = ([("claim.sh", n) for n in (*bad, "link", "j")] + [("claim.sh", "--release", n) for n in (*bad, "link", "j")]
                + [("start-job.sh", n, "wt") for n in bad] + [("claim.sh",), ("start-job.sh", "j", "")])
        for name, *args in runs:
            with self.subTest(name=name, args=args):
                done = run(name, *args, home=self.ws)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("refused", done.stderr)
        self.assertEqual(sorted(self.ws.rglob("*")), before)
        self.assertEqual((self.out / "claim.md").read_text(encoding="utf-8"), "keep")


class LiveCheckoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "ws"
        (self.root / "_meta").mkdir(parents=True)
        self.live = Path(self.tmp.name) / "live"
        self.live.mkdir()
        subprocess.run(["git", "init", "-q", str(self.live)], check=True)
        (self.root / "_meta" / "live-checkout.txt").write_text(str(self.live) + "\n", encoding="utf-8")

    def test_a_clean_live_checkout_gives_no_warning(self):
        self.assertEqual(status.live_warning(self.root), "")

    def test_a_dirty_live_checkout_is_warned_about(self):
        (self.live / "x.txt").write_text("x", encoding="utf-8")
        self.assertIn("WARNING live checkout", status.live_warning(self.root))

    def test_no_live_file_gives_no_warning(self):
        (self.root / "_meta" / "live-checkout.txt").unlink()
        self.assertEqual(status.live_warning(self.root), "")


if __name__ == "__main__":
    unittest.main()
