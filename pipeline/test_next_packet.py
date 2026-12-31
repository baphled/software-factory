"""Specs for next_packet.py on a scratch project (test_new_packet.Project) with a fixture plan of three packets: WM2
depends on WM1 and WM3 on PLAN-SF-009/XX1, a packet of another plan. Each names what fails without the rule: a
dependency with a receipt but no delivery.json is not delivered (WM2 stays blocked); an unanswered `Owner-only:`
decision of a job is the named block; a delivered packet is never printed as next; a cross-plan dependency counts;
a packet with two attempts takes the furthest; the command never runs; an unreadable attempts folder exits 2; a
packet the title line of a landed job names is delivered, and nothing else of a job delivers one.

`Chooser` runs `chosen`, the one function that decides which plan files are judged and which are skipped, on a copy
of the live rows: the rows the index verb prints, one per shape of the `supersedes` cell, with `created` and `scope`
shortened. It needs no project and no store, so the rules are read in one place and a later live index changes
neither the rows below nor the skips the specs name."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import front_matter  # noqa: E402
import new_packet  # noqa: E402
import next_packet  # noqa: E402
import plan_state  # noqa: E402
from test_new_packet import COMMIT, Project, TOOL, git_env  # noqa: E402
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
SECOND = standard_plan("PLAN-SF-002", "r1", [  # the unstarted plan of the WIP limit specs: two packets, no dependency
    ("XX1", "a-thing: A packet of its own", "none", BLOCK % "[]"),
    ("XX2", "another-thing: Another packet of its own", "none", BLOCK % "[]")])
R1, R2 = "PLAN-SF-005-r1-a-plan.md", "PLAN-SF-005-r2-a-plan.md"  # two revisions the plan state rule reads: r1 superseded
OLDER = standard_plan("PLAN-SF-005", "r1", [("RV1", "older-thing: The older packet", "none", BLOCK % "[]")])
NEWER = standard_plan("PLAN-SF-005", "r2", [("RV2", "newer-thing: The newer packet", "none", BLOCK % "[]")])
IDS = r"PLAN-SF-[0-9]{3}"  # the installed validator's PLAN, which the strict form of a `supersedes` cell is built on
PIN, REC, NO = "a pin row and a packet record name it", "a packet record names it", "nothing names it"
LIVE = (  # (file, id, revision, supersedes, what names the file): the live rows, one per shape of the cell
    ("PLAN-SF-002-r11-adrs-records-plan-structure", "PLAN-SF-002", "r11",
     "plan-r10.md 536e149d1551daf8db01834aaf1d004e4bc0dfe05377691753c7de42e3200a6e", PIN),
    ("PLAN-SF-008-r1-factory-cli", "PLAN-SF-008", "r1", "none", REC),
    ("PLAN-SF-008-r2-factory-init", "PLAN-SF-008", "r2", "PLAN-SF-008 r1", REC),
    ("PLAN-SF-008-r3-factory-polish", "PLAN-SF-008", "r3", "PLAN-SF-008 r2", PIN),
    ("PLAN-SF-015-r1-feature-automatic-releases", "PLAN-SF-015", "r1", "none", REC),
    ("PLAN-SF-015-r2-feature-automatic-releases", "PLAN-SF-015", "r2",
     "PLAN-SF-015-r1 for AP1, LS1 and DR1 only; RS1, RD1 and LK1 stay approved against r1", PIN),
    ("PLAN-SF-019-r1-fix-install-from-live-checkout", "PLAN-SF-019", "r1", "none", REC),
    ("PLAN-SF-019-r2-fix-install-from-live-checkout", "PLAN-SF-019", "r2",
     "PLAN-SF-019-r1 for RM1 only; IL1 and IL2 stay approved against r1", PIN),
    ("PLAN-SF-021-r7-plain-names-everywhere", "PLAN-SF-021", "r7", "PLAN-SF-021-r6", PIN),
    ("PLAN-SF-021-r8-plain-names-everywhere", "PLAN-SF-021", "r8", "PLAN-SF-021-r7", REC),
    ("PLAN-SF-021-r9-plain-names-everywhere", "PLAN-SF-021", "r9", "PLAN-SF-021-r8", PIN),
    ("PLAN-SF-021-r12-plain-names-everywhere", "PLAN-SF-021", "r12", "PLAN-SF-021-r11", NO),
    ("PLAN-SF-021-r13-plain-names-everywhere", "PLAN-SF-021", "r13", "PLAN-SF-021-r12", PIN),
    ("plan", "PLAN-SF-001", "r2", None, REC))  # a page of three front-matter keys: three of its cells are no text


def row(file, ident, revision, supersedes):
    """One row of the block in its seven columns. `status` is one of the two values the live block holds and `created`
    and `scope` are shortened: no rule reads any of the three. A key the page lacks reaches the cell as None."""
    text = supersedes is not None
    return {"file": file, "id": ident, "revision": revision, "status": "review-candidate",
            "supersedes": supersedes, "created": "2026-12-15" if text else None,
            "scope": "shortened" if text else None}


ROWS = [row(*item[:4]) for item in LIVE]
PINNED = {item[0] + ".md" for item in LIVE if item[4] is PIN}
RECORDED = {item[0] + ".md" for item in LIVE if item[4] in (PIN, REC)}


def plain_tmp(test):
    """Make TEST's scratch projects under /var/tmp, as test_support does: the index block matches no page below a dot
    folder, and the scratch folder ship.sh sets TMPDIR to is one, so no project could be installed in it."""
    patch = mock.patch.object(tempfile, "tempdir", "/var/tmp")
    patch.start()
    test.addCleanup(patch.stop)


def unrow(project, name):
    """Drop the `schema` line of the installed plan NAME: the index block gives it no row, so `chosen` finds no
    supersession cell and the only thing that can retire its older revision is the plan state rule."""
    path = os.path.join(project.evidence_dir("plans"), name)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(re.sub(r"(?m)^schema: .*\n", "", text))


class Chooser(unittest.TestCase):
    """`chosen(rows, pinned, recorded, ids)` on the copy of the live rows: it opens no file and reads no store."""

    def chosen(self, rows=None, pinned=None, recorded=None):
        return next_packet.chosen(ROWS if rows is None else rows, PINNED if pinned is None else pinned,
                                  RECORDED if recorded is None else recorded, IDS)

    def test_the_live_shapes_skip_the_revisions_the_strict_reading_names_and_no_others(self):
        """Of the live shapes, only a cell that is a plan id, one hyphen or one space and a revision of an installed
        row skips anything: the two prose cells, the file name with a digest, `none` and the cell that is no text
        skip nothing, and every file they would have named stays judged."""
        names, lines = self.chosen()
        self.assertEqual(names, [
            "PLAN-SF-002-r11-adrs-records-plan-structure.md",
            "PLAN-SF-008-r3-factory-polish.md",
            "PLAN-SF-015-r1-feature-automatic-releases.md",
            "PLAN-SF-015-r2-feature-automatic-releases.md",
            "PLAN-SF-019-r1-fix-install-from-live-checkout.md",
            "PLAN-SF-019-r2-fix-install-from-live-checkout.md",
            "PLAN-SF-021-r13-plain-names-everywhere.md",
            "PLAN-SF-021-r9-plain-names-everywhere.md",
            "plan.md"])
        self.assertEqual(lines, [
            "superseded: PLAN-SF-008-r1-factory-cli.md -- PLAN-SF-008-r2-factory-init.md supersedes it",
            "superseded: PLAN-SF-008-r2-factory-init.md -- PLAN-SF-008-r3-factory-polish.md supersedes it",
            "superseded: PLAN-SF-021-r7-plain-names-everywhere.md -- "
            "PLAN-SF-021-r8-plain-names-everywhere.md supersedes it",
            "superseded: PLAN-SF-021-r8-plain-names-everywhere.md -- "
            "PLAN-SF-021-r9-plain-names-everywhere.md supersedes it"])

    def test_a_prefix_reading_of_the_two_prose_cells_would_hide_the_packets_they_keep_approved(self):
        """The guard against loosening the whole-string match: both prose cells open with a name the strict form would
        read, so a prefix match would skip the two revisions whose packets stay approved against them."""
        prose = [item[3] for item in LIVE if item[3] and item[3].endswith("approved against r1")]
        self.assertEqual(len(prose), 2, prose)
        for cell in prose:
            self.assertTrue(re.match(r"%s-r[1-9][0-9]*" % IDS, cell), cell)  # what a prefix match would read
        names, lines = self.chosen()
        for kept in ("PLAN-SF-015-r1-feature-automatic-releases.md",
                     "PLAN-SF-019-r1-fix-install-from-live-checkout.md"):
            self.assertIn(kept, names)
            self.assertEqual([line for line in lines if kept in line], [])

    def test_a_row_is_judged_when_a_pin_row_names_its_file_with_md_added_and_the_validator_names_no_row(self):
        pinned = {"validate_plan.py", "PLAN-SF-008-r3-factory-polish.md", "PLAN-SF-021-r7-plain-names-everywhere"}
        names, lines = self.chosen(pinned=pinned, recorded=set())
        self.assertEqual(names, ["PLAN-SF-008-r3-factory-polish.md"])  # the name without `.md` joined no row either
        self.assertEqual(lines, [])  # the one installed row names a revision no installed row holds

    def test_a_plan_a_packet_record_names_is_judged_with_no_row_and_names_no_supersession(self):
        """A plan file a packet record names and the plans folder holds is judged whether or not the block gives it a
        row; with no row it has no cell to read, so it supersedes nothing and no skip names it."""
        names, lines = self.chosen(recorded=RECORDED | {"PLAN-SF-021-r6-plain-names-everywhere.md"})
        self.assertIn("PLAN-SF-021-r6-plain-names-everywhere.md", names)  # named by r7's cell, and still judged
        self.assertEqual([line for line in lines if "-r6-" in line], [])

    def test_one_list_on_both_sides_of_the_skip_and_a_row_named_by_nothing_does_neither(self):
        """A row a packet record alone names is skipped by a pinned row and skips a pinned row itself, so neither side
        of the skip is the pinned rows alone; a row that is neither pinned nor recorded names nothing and is
        skipped by nothing, so a page installed nowhere retires no revision."""
        names, lines = self.chosen()
        self.assertNotIn("PLAN-SF-021-r8-plain-names-everywhere.md", names)  # recorded, skipped by the pinned r9
        self.assertNotIn("PLAN-SF-021-r7-plain-names-everywhere.md", names)  # pinned, skipped by the recorded r8
        self.assertNotIn("PLAN-SF-021-r12-plain-names-everywhere.md", names)  # named by nothing: never judged
        self.assertEqual([line for line in lines if "-r11-" in line or "-r12-" in line], [])

    def test_a_row_whose_id_or_revision_is_no_text_joins_nothing_and_names_nothing(self):
        """It carries no id and revision for another cell to name, and its own cell skips nothing; its plan is judged
        when a packet record names the file, and otherwise not."""
        odd = row("PLAN-SF-008-r3-factory-polish", None, None, "PLAN-SF-008 r2")
        rows = [item for item in ROWS if item["file"] != odd["file"]] + [odd]
        names, lines = self.chosen(rows=rows)
        self.assertIn("PLAN-SF-008-r3-factory-polish.md", names)  # a packet record names the file
        self.assertIn("PLAN-SF-008-r2-factory-init.md", names)  # the cell of a row that joins nothing skipped nothing
        self.assertEqual([line for line in lines if "-r2-factory-init.md --" in line], [])
        self.assertNotIn("PLAN-SF-008-r3-factory-polish.md", self.chosen(rows=rows, recorded=set())[0])

    def test_a_row_whose_file_name_holds_a_path_part_is_refused_and_joins_nothing(self):
        paths = ["../outside", "a/b", "..", "", "a\\b"]
        rows = ROWS + [row(name, "PLAN-SF-099", "r1", "PLAN-SF-021-r9") for name in paths]
        names, lines = self.chosen(rows=rows, pinned=PINNED | {name + ".md" for name in paths})
        self.assertEqual(names, self.chosen()[0])  # not one of them reached the plans folder, or named a skip
        self.assertEqual(lines, self.chosen()[1])


class NextPacket(unittest.TestCase):
    def setUp(self):
        plain_tmp(self)
        self.project = Project()
        self.addCleanup(self.project.remove)
        path = os.path.join(self.project.tmp, "plan.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(PLAN)
        run = self.project.install(path)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.jobs = os.path.join(self.project.tmp, "jobs")

    def attempt(self, slug, packet_id, *files, plan="plan.md"):
        folder = os.path.join(self.project.evidence_dir("attempts"), slug)
        os.makedirs(folder, exist_ok=True)
        record = {"packet_id": packet_id, "plan_ref": "local:/evidence/Knowledge/Plans/" + plan}
        path = os.path.join(self.project.evidence_dir("plans"), plan)
        if os.path.isfile(path):  # the digest approve.sh and the installed check read
            with open(path, "rb") as handle:
                record["plan_sha256"] = hashlib.sha256(handle.read()).hexdigest()
        with open(os.path.join(folder, "packet.json"), "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        for name in files:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write("{}\n")

    def amend(self, slug, **fields):  # set fields of a packet record (None drops one)
        path = os.path.join(self.project.evidence_dir("attempts"), slug, "packet.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({key: value for key, value in dict(record, **fields).items() if value is not None}, handle)

    def fresh(self, text, **settings):
        """A new project in place of the fixture's, with the plan TEXT installed as plan.md."""
        self.project = Project(**settings)
        self.addCleanup(self.project.remove)
        path = os.path.join(self.project.tmp, "plan.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        run = self.project.install(path)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)

    def in_process(self):
        """`answer` on the fixture in this process as under -B: profile loaded beforehand, a process an error."""
        loaded = next_packet.profile.load(self.project.worktree, self.project.home)
        with mock.patch.object(next_packet.profile, "load", return_value=loaded), mock.patch.object(
                subprocess, "Popen", side_effect=AssertionError("a process was started")), \
                mock.patch.object(sys, "dont_write_bytecode", True), contextlib.chdir(self.project.tmp):  # no relative path helps
            return next_packet.answer(self.project.worktree, self.jobs, None)

    def page(self, name, plan_id, ident="XX1"):
        """A plan page written straight into the plans folder: the block gives it a row, no pin row names it."""
        text = standard_plan(plan_id, "r1", [(ident, "a-thing: A packet of its own", "none", BLOCK % "[]")])
        with open(os.path.join(self.project.evidence_dir("plans"), name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def second(self, plan_id="PLAN-SF-002", ident="XX1"):
        """Install a second plan whose file name sorts before the fixture's `plan.md`; its base name."""
        name = "%s-r1-a-plan.md" % plan_id
        path = os.path.join(self.project.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(standard_plan(plan_id, "r1", [(ident, "a-thing: A packet of its own", "none", BLOCK % "[]")]))
        run = self.project.install(path)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        return name

    def listing(self):
        """(path, size, modified) of every file under the evidence tree, in order: what a read-only run leaves."""
        found = []
        for base, folders, files in os.walk(os.path.dirname(self.project.evidence_dir("plans"))):
            folders.sort()
            for name in sorted(files):
                stat = os.stat(os.path.join(base, name))
                found.append((os.path.join(base, name), stat.st_size, stat.st_mtime_ns))
        return found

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
        self.assertEqual(lines[2:], ["blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1 (no attempt records it)",
                                     "blocked: PLAN-SF-001/WM3 -- waits for PLAN-SF-009/XX1 (no attempt records it)"])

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
        self.assertIn("blocked: PLAN-SF-001/WM3 -- waits for PLAN-SF-009/XX1 (no attempt records it)",
                      run.stdout.splitlines())

    def test_the_index_block_holds_no_backticked_md_name(self):
        """The block the installer writes carries no backticked `.md` name, which is what keeps the pin table and the
        pin reader of the attestation untouched by it. A page with no block is no fallback: the answer exits 2,
        which the spec of the three unavailable inputs holds."""
        index = os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md")
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("```dataview", text)
        body = text[text.index("```dataview"):]
        block = body[:body.index("\n```", 3)] + "\n```\n"
        self.assertEqual(re.findall(r"`([^`/ ]+\.md)`", block), [])  # the readers of a backticked name on the page
        run = self.run_next()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertIn("next: PLAN-SF-001/WM1", run.stdout)

    def test_only_the_rows_a_pin_row_or_a_packet_record_names_are_judged(self):
        """Two plans are pinned, the fixture and one more, and two pages are written straight into the plans folder,
        so the block gives each a row and no pin row names either: only the two pinned are judged, until an attempt's
        packet record names one page, which then joins them."""
        self.second()  # PLAN-SF-002-r1-a-plan.md sorts before plan.md, so its packet is the next one
        self.page("PLAN-SF-007-r1-a-page.md", "PLAN-SF-007")
        self.page("PLAN-SF-009-r1-a-page.md", "PLAN-SF-009")
        lines = self.run_next().stdout.splitlines()
        self.assertEqual(lines[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")
        self.assertIn("ready: PLAN-SF-001/WM1 -- first-thing: The first packet", lines)  # the fixture, pinned too
        self.assertNotIn("PLAN-SF-007/", "\n".join(lines))
        self.assertNotIn("PLAN-SF-009/XX1 --", "\n".join(lines))  # WM3 still waits for it; no packet of it is judged
        self.attempt("a1", "PLAN-SF-009/XX1", plan="PLAN-SF-009-r1-a-page.md")
        lines = self.run_next().stdout.splitlines()
        self.assertNotIn("PLAN-SF-007/", "\n".join(lines))
        self.assertIn("refused: PLAN-SF-009/XX1 -- not installed: PLAN-SF-009-r1-a-page.md has no row in the pin table; "
                      "no revision of this plan is installed", lines)  # recorded, so judged; no pin row, so approve refuses

    def test_a_recorded_plan_file_whose_page_has_no_row_is_judged_as_today_and_names_no_supersession(self):
        """A plan file an attempt's packet record names and the plans folder holds is judged though the block gives it
        no row, here because its page carries no `schema` key: as today. It has no cell to read, so no skip names it
        and it names none."""
        name = "PLAN-SF-007-r1-a-page.md"
        text = re.sub(r"(?m)^schema: .*\n", "", standard_plan("PLAN-SF-007", "r1", [
            ("XX1", "a-thing: A packet of its own", "none", BLOCK % "[]")]))
        with open(os.path.join(self.project.evidence_dir("plans"), name), "w", encoding="utf-8") as handle:
            handle.write(text)
        self.assertNotIn("PLAN-SF-007/", self.run_next().stdout)  # no row, no pin row and no record: not judged
        self.attempt("a1", "PLAN-SF-007/XX1", plan=name)
        lines = self.run_next().stdout.splitlines()
        self.assertIn("refused: PLAN-SF-007/XX1 -- not installed: %s has no row in the pin table; no revision of this plan "
                      "is installed" % name, lines)  # judged, and no pin row for approve
        self.assertEqual([line for line in lines if line.startswith("superseded:")], [])

    def test_two_revisions_of_one_plan_judge_the_newer_alone_and_name_the_skip_once(self):
        """The `supersedes` cell of the newer revision, with the hyphen shape and with the space shape, takes the
        older revision's packets out of the answer and prints one line naming the skipped file and the row."""
        older = standard_plan("PLAN-SF-001", "r3", [("WM7", "older-thing: The older packet", "none", BLOCK % "[]")])
        newer = standard_plan("PLAN-SF-001", "r4", [("WM8", "newer-thing: The newer packet", "none", BLOCK % "[]")])
        for cell in ("PLAN-SF-001-r3", "PLAN-SF-001 r3"):
            with self.subTest(cell=cell):
                text = newer.replace("supersedes: initial", "supersedes: " + cell)
                self.assertNotEqual(text, newer)
                lines = self.next_for(("PLAN-SF-001-r3-a-plan.md", older), ("PLAN-SF-001-r4-a-plan.md", text))
                self.assertIn("next: PLAN-SF-001/WM8 -- newer-thing: The newer packet", lines)
                self.assertNotIn("WM7", "\n".join(lines))
                self.assertIn("superseded: PLAN-SF-001-r3-a-plan.md -- PLAN-SF-001-r4-a-plan.md supersedes it", lines)

    def test_a_dependency_no_attempt_records_says_so_and_one_with_an_attempt_reads_as_before(self):
        self.assertIn("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1 (no attempt records it)",
                      self.run_next().stdout.splitlines())
        self.attempt("a1", "PLAN-SF-001/WM1")
        self.assertIn("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1", self.run_next().stdout.splitlines())

    def test_an_index_that_cannot_be_read_whole_exits_2_with_nothing_printed(self):
        """No index page, a page with no block and a pin table holding a line that is no row: each is a refusal of
        one line, and none of them falls back to reading the page for backticked names."""
        index = os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md")
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        body = text[text.index("```dataview"):]
        block = body[:body.index("\n```", 3)] + "\n```\n"
        cases = (("no block", text.replace(block, ""), "an install run writes it"),
                 ("a pin row that is no row", re.sub(r"`[0-9a-f]{64}`", "`short`", text, count=1), "no row"),
                 ("no index page", None, "PLAN-INDEX.md"))
        for name, written, wanted in cases:
            with self.subTest(name):
                if written is None:
                    os.remove(index)
                else:
                    with open(index, "w", encoding="utf-8") as handle:
                        handle.write(written)
                run = self.run_next()
                self.assertEqual((run.returncode, run.stdout), (2, ""), run.stderr)
                self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
                self.assertIn(wanted, run.stderr)

    def test_a_plan_that_cannot_be_read_after_another_was_judged_leaves_stdout_empty(self):
        self.second()
        self.assertIn("PLAN-SF-002/XX1", self.run_next().stdout)
        with open(os.path.join(self.project.evidence_dir("plans"), "plan.md"), "a", encoding="utf-8") as handle:
            handle.write("\n### WM9 \u2014 a-thing: A heading under the last section\n")  # outside the packet section
        run = self.run_next()
        self.assertEqual((run.returncode, run.stdout), (2, ""), run.stderr)
        self.assertIn("plan.md", run.stderr)

    def test_the_plans_are_judged_in_file_name_order_with_a_plan_file_given_and_without(self):
        self.second()
        lines = self.run_next().stdout.splitlines()
        self.assertEqual(lines[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")  # it sorts before plan.md
        self.assertEqual([line.split()[1] for line in lines if line.startswith("blocked:")],
                         ["PLAN-SF-001/WM2", "PLAN-SF-001/WM3"])
        named = self.run_next("plan.md").stdout.splitlines()
        self.assertEqual(named[0], "next: PLAN-SF-001/WM1 -- first-thing: The first packet")
        self.assertNotIn("PLAN-SF-002", self.run_next("plan.md").stdout)

    def test_a_full_run_changes_nothing_under_the_evidence_tree(self):
        before = self.listing()
        self.assertEqual(self.run_next().returncode, 0)
        self.assertEqual(self.listing(), before)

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
        self.assertIn("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1 (no attempt records it)", lines)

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
                         ["blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1.1 (no attempt records it)"])

    def test_a_dependency_with_a_receipt_but_no_delivery_is_not_delivered(self):
        self.attempt("a1", "PLAN-SF-001/WM1", "plan-approval.json")
        lines = self.run_next().stdout.splitlines()
        self.assertTrue(lines[0].startswith("started: PLAN-SF-001/WM1 -- a1; run: "), lines)
        self.assertIn("ship.sh", lines[0])
        self.assertIn("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1", lines)

    def test_a_packet_with_a_record_and_no_receipt_names_the_review_turn_and_the_signer(self):
        self.attempt("a1", "PLAN-SF-001/WM1")
        line = self.run_next().stdout.splitlines()[0]
        self.assertTrue(line.startswith("started: PLAN-SF-001/WM1 -- a1; run: "), line)
        self.assertIn("plan-review turn", line)
        self.assertIn("approve.sh", line)

    def test_a_started_attempt_is_not_ready(self):
        """The weighing case: a record, then a plan approval, beside a second plan; the furthest attempt counts."""
        self.second()
        self.attempt("a0", "PLAN-SF-001/WM1")
        self.attempt("a1", "PLAN-SF-001/WM1", "plan-approval.json")
        lines = self.run_next().stdout.splitlines()
        self.assertEqual(lines[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")
        begun = [line for line in lines if line.startswith("started: PLAN-SF-001/WM1 -- a1; run: ")]
        self.assertEqual(len(begun), 1, lines)
        self.assertIn("ship.sh", begun[0])
        self.assertEqual([line for line in lines if line.startswith(("next: PLAN-SF-001", "ready: PLAN-SF-001/WM1"))], [])
        self.amend("a1", plan_sha256="0" * 64)  # signed already: no approve check, so a stale digest still reads started
        self.assertIn("started: PLAN-SF-001/WM1 -- a1; run: ", self.run_next().stdout)

    def test_an_attempt_approve_would_refuse_reads_refused(self):
        self.attempt("a1", "PLAN-SF-001/WM1")
        self.amend("a1", plan_sha256="0" * 64)
        lines = self.run_next().stdout.splitlines()
        self.assertTrue(lines[0].startswith("refused: PLAN-SF-001/WM1 -- not installed: the row of plan.md holds "), lines)
        self.assertEqual([line for line in lines if line.startswith(("next:", "ready:", "started:"))], [])

    def test_a_packet_record_is_read_as_approve_reads_it(self):
        """No plan, a dot name and no digest are refused; a `plan_ref` holding `../` is read by its base name."""
        none, digest, ok = ("refused: PLAN-SF-001/WM1 -- the packet record names no plan", "refused: PLAN-SF-001/WM1 -- "
                            "plan_installed cannot judge: --sha256", "started: PLAN-SF-001/WM1 -- a1; run: ")
        for name, fields, line in (("empty", {"plan_ref": ""}, none), ("no key", {"plan_ref": None}, none),
                                   ("a dot", {"plan_ref": "x/.plan.md"}, none), ("no text", {"plan_ref": 7}, none),
                                   ("no digest", {"plan_sha256": None}, digest), ("a number", {"plan_sha256": 7}, digest),
                                   ("a path", {"plan_ref": "../../elsewhere/plan.md"}, ok)):
            with self.subTest(name):
                self.attempt("a1", "PLAN-SF-001/WM1")
                self.amend("a1", **fields)
                self.assertTrue(self.run_next().stdout.splitlines()[0].startswith(line), name)
        self.attempt("a1", "PLAN-SF-001/WM1", plan="nowhere.md")  # a plan the folder lacks: no digest is written
        self.assertTrue(self.run_next().stdout.startswith(digest))

    def test_the_start_checks_keep_no_state_and_start_no_process(self):
        self.attempt("a1", "PLAN-SF-001/WM1")
        self.amend("a1", plan_sha256="0" * 64)
        before = self.listing()
        first = self.in_process()
        self.attempt("a1", "PLAN-SF-001/WM1")  # the record again, with its right digest
        second = self.in_process()
        self.assertTrue(first[0].startswith("refused: PLAN-SF-001/WM1 -- not installed: "), first)
        self.assertTrue(second[0].startswith("started: PLAN-SF-001/WM1 -- a1; run: "), second)
        self.assertEqual((self.in_process(), self.listing()), (second, before))

    def test_every_error_a_start_check_can_raise_is_a_refusal_with_its_message(self):
        for error in (new_packet.Refused("a"), new_packet.ReconcileError("b"), OSError("c"), ValueError("d\ne")):
            with self.subTest(error=error), mock.patch.object(new_packet, "make", side_effect=error):  # one line each
                self.assertEqual(self.in_process()[0], "refused at start: PLAN-SF-001/WM1 -- " + str(error).replace("\n", " "))

    def test_the_dry_run_judges_the_packet_not_the_suggested_slug(self):
        """A first title with no label suggests a slug the label check refuses: it is still `next:`, whatever the kinds."""
        plan = standard_plan("PLAN-SF-001", "r1", [("WM1", "A packet with no label in its title", "none", BLOCK % "[]"),
                                                   ("WM2", "second-thing: The second packet", "none", BLOCK % "[]")])
        for settings in ({}, {"kinds": "docs", "plain_names": "off"}):
            with self.subTest(settings):
                self.fresh(plan, **settings)
                self.attempt("a2", "PLAN-SF-001/WM2", "plan-approval.json")
                lines = self.run_next().stdout.splitlines()
                self.assertEqual(lines[0], "next: PLAN-SF-001/WM1 -- A packet with no label in its title")
                self.assertIn("wm1 WM1 plan.md", lines[1])
                self.assertTrue(lines[2].startswith("started: PLAN-SF-001/WM2 -- a2; run: "), lines)

    def test_the_plan_half_of_the_start_checks_refuses_a_plan_that_fails_the_plain_name_check(self):
        self.fresh(PLAN, plain_names="on")
        self.attempt("a1", "PLAN-SF-001/WM1")
        self.assertTrue(self.in_process()[0].startswith("refused: PLAN-SF-001/WM1 -- plain labels: plan.md: line "))
        shutil.rmtree(os.path.join(self.project.evidence_dir("attempts"), "a1"))
        self.assertTrue(self.in_process()[0].startswith("refused at start: PLAN-SF-001/WM1 -- plain labels: plan.md: line "))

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
        out = self.run_next().stdout  # a landed job is no delivered attempt: the packet command refuses WM2
        self.assertTrue(out.startswith("refused at start: PLAN-SF-001/WM2 -- dependency PLAN-SF-001/WM1 has no delivered "
                                       "attempt: no attempt's packet.json names it with a delivery.json beside it\n"), out)
        self.assertNotIn("WM1 --", out)
        self.attempt("a9", "PLAN-SF-009/XX1", "delivery.json")  # WM3 is met and its record refused: it prints first
        self.attempt("a3", "PLAN-SF-001/WM3")
        self.amend("a3", plan_sha256="0" * 64)
        self.assertEqual([line.split(" -- ")[0] for line in self.run_next().stdout.splitlines()],
                         ["refused: PLAN-SF-001/WM3", "refused at start: PLAN-SF-001/WM2"])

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

    def archive(self, ids, folder="j1", commit="none (archived, not delivered)"):
        """A landed job whose first line archives IDS (packet ids of the fixture plan) and whose landed.md reads
        `Merge commit: COMMIT`; the `job` helper writes `# Landed`, which holds no commit line."""
        named = " and ".join("PLAN-SF-001 packet " + ident for ident in ids.split())
        self.job("# chore-archive: %s archived (covered)\n" % named, folder)
        with open(os.path.join(self.jobs, folder, "landed.md"), "w", encoding="utf-8") as handle:
            handle.write("# Landed\n\nMerge commit: %s\n" % commit)

    def words(self):
        """{packet id: state word} of the fixture plan, from `packet_states`."""
        return {entry[0].split("/")[1]: entry[1] for entry in self.states()[0]}

    def test_an_archived_packet_holds_its_dependant(self):
        self.archive("WM1")
        before = self.listing()
        run = self.run_next()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(run.stdout.splitlines(), [
            "blocked: PLAN-SF-001/WM2 -- waits for archived PLAN-SF-001/WM1",
            "blocked: PLAN-SF-001/WM3 -- waits for PLAN-SF-009/XX1 (no attempt records it)"])
        self.assertEqual(self.listing(), before)
        self.assertEqual(self.run_next().stdout, run.stdout)

    def test_a_real_merge_commit_wins_over_the_word_archived_and_a_short_or_long_one_does_not(self):
        self.archive("WM1", "j1", "6ee8214f")
        self.archive("WM2", "j2")
        for commit in ("6ee8214f", "6ee821", "6" * 41, "6ee8214g"):
            with self.subTest(commit=commit):
                self.archive("WM3", "j3", commit)
                self.assertEqual(self.words(), {"WM1": "landed", "WM2": "archived",
                                                "WM3": "landed" if commit == "6ee8214f" else "archived"})

    def test_an_attempt_at_state_3_wins_over_an_archive_job_so_its_dependant_is_not_held(self):
        self.attempt("a1", "PLAN-SF-001/WM1", "plan-approval.json", "delivery.json")
        self.archive("WM1", "j1")
        self.archive("WM3", "j3")
        self.assertEqual(self.words(), {"WM1": "landed", "WM2": "ready", "WM3": "archived"})
        self.assertEqual(self.run_next().stdout.splitlines()[0], "next: PLAN-SF-001/WM2 -- second-thing: The second packet")

    def test_a_first_line_naming_no_packet_or_holding_unarchived_archives_nothing(self):
        self.archive("WM1", "j1")
        archived = self.run_next().stdout
        self.job("# chore-archive: nothing named, archived (covered)\n", "j2", landed=True)
        self.assertEqual(self.run_next().stdout, archived)
        self.job("# unarchived: PLAN-SF-001 packet WM3\n", "j3", landed=True)
        self.assertEqual(self.words(), {"WM1": "archived", "WM2": "blocked", "WM3": "landed"})

    def test_a_landed_note_that_cannot_be_read_keeps_the_packet_landed(self):
        self.archive("WM1", "j1")
        self.archive("WM3", "j3")
        with open(os.path.join(self.jobs, "j3", "landed.md"), "wb") as handle:
            handle.write(b"Merge commit: \xff\n")
        self.assertEqual(self.words(), {"WM1": "archived", "WM2": "blocked", "WM3": "landed"})
        if os.geteuid() == 0:
            self.skipTest("root reads a file of mode 0")
        self.archive("WM2", "j2")
        os.chmod(os.path.join(self.jobs, "j2", "landed.md"), 0)
        self.addCleanup(os.chmod, os.path.join(self.jobs, "j2", "landed.md"), 0o600)
        self.assertEqual(self.words(), {"WM1": "archived", "WM2": "landed", "WM3": "landed"})

    def test_every_packet_archived_prints_done_and_no_line(self):
        self.archive("WM1 WM2 WM3")
        self.assertEqual(self.words(), {"WM1": "archived", "WM2": "archived", "WM3": "archived"})
        self.assertEqual([entry[2] for entry in self.states()[0]], ["", "", ""])  # no reason: nothing waits
        self.assertEqual(self.run_next().stdout, "done: every packet delivered\n")

    def counted(self, text, landed=True):
        """Whether WM1 is delivered when the one job holds this decide note: then it is no longer the next packet."""
        self.job(text, "j9", landed=landed)
        run = self.run_next()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return not run.stdout.startswith("next: PLAN-SF-001/WM1")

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
        self.assertTrue(out.startswith("refused at start: PLAN-SF-001/WM2"), out)
        self.job("---\nk: v\n---\n# first-thing: PLAN-SF-001 packet WM1\n", "j2", landed=True)
        code, out, err = run()
        self.assertEqual((code, out, len(err.splitlines())), (2, "", 1))
        self.assertIn("Dataview reader cannot be loaded", err)
        os.remove(os.path.join(self.jobs, "j2", "landed.md"))  # unlanded: next_packet never read it
        code, out, err = run()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("refused at start: PLAN-SF-001/WM2"), out)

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

    def states(self, only=None):
        return next_packet.packet_states(self.project.values(), self.jobs, only)

    def test_packet_states_names_each_packet_once(self):
        """The first packet delivered and the second started: one entry per packet, in order, with its word, reasons,
        title, plan file, attempt state and slug; the delivered packet is `landed` and the third `blocked`."""
        self.attempt("a1", "PLAN-SF-001/WM1", "delivery.json")
        self.attempt("a2", "PLAN-SF-001/WM2")
        entries, extra = self.states()
        self.assertEqual(extra, [])
        self.assertEqual(entries, [
            ("PLAN-SF-001/WM1", "landed", "", "first-thing: The first packet", "plan.md", 3, "a1"),
            ("PLAN-SF-001/WM2", "started", "", "second-thing: The second packet", "plan.md", 1, "a2"),
            ("PLAN-SF-001/WM3", "blocked", "waits for PLAN-SF-009/XX1 (no attempt records it)",
             "third-thing: The third packet", "plan.md", 0, "third-thing")])

    def test_a_delivered_packet_is_landed_whatever_it_waits_for(self):
        self.attempt("a2", "PLAN-SF-001/WM2", "delivery.json")  # WM1, which it waits for, is not delivered
        entry = [entry for entry in self.states()[0] if entry[0] == "PLAN-SF-001/WM2"][0]
        self.assertEqual(entry[1:3], ("landed", ""))

    def test_packet_states_writes_nothing_and_next_prints_from_it(self):
        before = self.listing()
        entries, _ = self.states()
        self.assertEqual(self.listing(), before)
        self.assertEqual([entry[:2] for entry in entries], [("PLAN-SF-001/WM1", "ready"), ("PLAN-SF-001/WM2", "blocked"),
                                                           ("PLAN-SF-001/WM3", "blocked")])
        self.assertEqual(self.run_next().stdout.splitlines()[0], "next: PLAN-SF-001/WM1 -- first-thing: The first packet")

    def test_packet_states_is_unreadable_where_next_exits_2(self):
        with self.assertRaises(next_packet.Unreadable):
            self.states("missing.md")
        path = os.path.join(self.project.evidence_dir("plans"), "plan.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(re.sub(r"(?m)^### .*$", "no heading", text))
        with self.assertRaises(next_packet.Unreadable):
            self.states("plan.md")
        run = self.run_next("plan.md")
        self.assertEqual((run.returncode, run.stdout), (2, ""))
        self.assertTrue(run.stderr.startswith("next_packet: "))

    def test_a_packet_naming_itself_on_its_dependencies_line_waits_for_itself(self):
        path = os.path.join(self.project.evidence_dir("plans"), "plan.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        mine = text.replace("- **Dependencies:** none", "- **Dependencies:** PLAN-SF-001/WM1", 1)
        self.assertNotEqual(mine, text)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(mine)
        entries, _ = self.states("plan.md")
        self.assertEqual(entries[0][:3], ("PLAN-SF-001/WM1", "blocked",
                                          "waits for PLAN-SF-001/WM1 (no attempt records it)"))
        self.assertIn("blocked: PLAN-SF-001/WM1 -- waits for PLAN-SF-001/WM1 (no attempt records it)",
                      self.run_next("plan.md").stdout.splitlines())

    def revisions(self, *more):
        """A new scratch project in place of the fixture's, holding R1 and R2 with R2's row gone and each (file name,
        plan text) of MORE: `chosen` judges R1, and the plan state rule reads it superseded by R2."""
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.jobs = os.path.join(self.project.tmp, "jobs")
        for name, text in ((R1, OLDER), (R2, NEWER)) + more:
            path = os.path.join(self.project.tmp, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            run = self.project.install(path)
            self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        unrow(self.project, R2)

    def test_a_superseded_revision_gives_no_packet(self):
        """The rule reads R1 `superseded by` R2, so R1 gives no packet and one `not in force:` line names it; the
        answer is the same bytes twice and writes nothing. With the pin row of the fixture's plan removed by hand
        only the validator's row is left and nothing is judged, as today. With the rule's check unavailable every
        file reads `unknown:` and nothing is dropped, but the dry run loads the installed check by its own path and
        refuses the older revision at start; no `not in force:` line is printed."""
        index = os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md")
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        pinless = re.sub(r"(?m)^\| `plan\.md` \| `[0-9a-f]{64}` \|\n", "", text)
        self.assertNotEqual(pinless, text)
        with open(index, "w", encoding="utf-8") as handle:
            handle.write(pinless)
        self.assertEqual(self.run_next().stdout, "done: every packet delivered\n")
        self.revisions()
        before = self.listing()
        run = self.run_next()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertNotIn("PLAN-SF-005/RV1", run.stdout)  # the base prints it in a next: line
        self.assertEqual(run.stdout, "not in force: %s -- superseded by %s\n" % (R1, R2))  # and no done: line
        self.assertEqual(self.run_next().stdout, run.stdout)
        self.assertEqual(self.listing(), before)
        env = git_env(self.project.user_home)
        env["FACTORY_HOME"] = self.project.home
        with mock.patch.dict(os.environ, env), mock.patch.object(
                plan_state, "CHECK", os.path.join(self.project.tmp, "missing.py")), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = next_packet.main(["--worktree", self.project.worktree, "--jobs", self.jobs])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertTrue(out.getvalue().startswith("refused at start: PLAN-SF-005/RV1 -- not installed: a later revision"),
                        out.getvalue())
        self.assertNotIn("not in force", out.getvalue())

    def test_naming_a_superseded_revision_prints_the_not_in_force_line_and_no_packet(self):
        """The named-file route drops the file as the whole-index one does, and prints no `done:` line. A file `chosen`
        already skipped is named by its `superseded:` line alone."""
        self.revisions()
        run = self.run_next(R1)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(run.stdout, "not in force: %s -- superseded by %s\n" % (R1, R2))  # the base prints the packet
        older = standard_plan("PLAN-SF-001", "r3", [("WM7", "older-thing: The older packet", "none", BLOCK % "[]")])
        newer = standard_plan("PLAN-SF-001", "r4", [("WM8", "newer-thing: The newer packet", "none", BLOCK % "[]")])
        lines = self.next_for(("PLAN-SF-001-r3-a-plan.md", older), ("PLAN-SF-001-r4-a-plan.md", newer.replace(
            "supersedes: initial", "supersedes: PLAN-SF-001-r3")))
        self.assertEqual([line for line in lines if "PLAN-SF-001-r3-a-plan.md" in line],
                         ["superseded: PLAN-SF-001-r3-a-plan.md -- PLAN-SF-001-r4-a-plan.md supersedes it"])
        self.revisions(("PLAN-SF-001-r3-a-plan.md", older), ("PLAN-SF-001-r4-a-plan.md", newer.replace(
            "supersedes: initial", "supersedes: PLAN-SF-001-r3")))  # both kinds of line, the skip first
        self.assertEqual(self.run_next().stdout.splitlines()[2:], [
            "superseded: PLAN-SF-001-r3-a-plan.md -- PLAN-SF-001-r4-a-plan.md supersedes it",
            "not in force: %s -- superseded by %s" % (R1, R2)])


class WipLimit(unittest.TestCase):
    """`[method] wip_limit`: with a method named and the key above 0, a packet of an unstarted plan is a held
    `blocked:` line while as many plans as the key are in progress, unless an open packet of an in-progress plan
    needs it; with the hold off nothing changes. The store: the fixture plan, started (WM1 has a packet record), and
    PLAN-SF-002 in `second.md`, which sorts after `plan.md`, with two packets and no dependency. Each case that
    writes the key asserts exit 0, so none passes by the loader's refusal of an unknown key."""

    HELD = ("wip limit %d reached: %d plans in progress (%s); "
            "finish one, or withdraw every open packet of one, first")
    # the fixture's helpers: each needs only the project and its jobs folder
    attempt, job, listing, run_next = NextPacket.attempt, NextPacket.job, NextPacket.listing, NextPacket.run_next
    archive = NextPacket.archive

    def setUp(self):
        plain_tmp(self)
        self.store(("plan.md", PLAN), ("second.md", SECOND))
        self.attempt("a1", "PLAN-SF-001/WM1")

    def install(self, name, text):
        """Install a plan written to NAME in the scratch project."""
        path = os.path.join(self.project.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        run = self.project.install(path)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)

    def store(self, *plans):
        """A new scratch project with each (file name, plan text) installed and no attempt; its jobs folder."""
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.jobs = os.path.join(self.project.tmp, "jobs")
        for plan in plans:
            self.install(*plan)

    def method(self, **table):
        """Commit the `[method]` TABLE (in place of any) to the scratch profile and point source.toml at it."""
        path = os.path.join(self.project.worktree, "factory.toml")
        with open(path, encoding="utf-8") as handle:
            text = handle.read().split("\n[method]\n")[0]
        body = "".join("%s = %s\n" % (key, json.dumps(value)) for key, value in table.items())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text + ("\n[method]\n" + body if body else ""))
        self.project.git("add", "factory.toml")
        self.project.git(*COMMIT, "commit", "-q", "--allow-empty", "-m", "method")
        self.project.put(".factory/source.toml", 'ref = "%s"\n' % self.project.git("rev-parse", "HEAD"))

    def lines(self, *extra):
        """The output lines of a run: exit 0 and nothing on stderr."""
        run = self.run_next(*extra)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        return run.stdout.splitlines()

    def answer(self, *extra, **table):
        """The lines of a run with the method TABLE committed to the profile."""
        self.method(**table)
        return self.lines(*extra)

    def held(self, *ids):
        """The second plan's two packets, each held at a limit of 1 for the plans IDS in progress."""
        return ["blocked: PLAN-SF-002/%s -- " % name + self.HELD % (1, len(ids), ", ".join(ids))
                for name in ("XX1", "XX2")]

    def held_lines(self, lines):
        """The blocked lines that hold a packet for the limit."""
        return [line for line in lines if " -- wip limit " in line]

    def free(self, lines):
        """Nothing is in progress: the second plan's first packet is next and no line holds a packet."""
        self.assertEqual(lines[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")
        self.assertEqual(self.held_lines(lines), [])

    def test_a_held_packet_state_is_blocked_with_the_limit_reason(self):
        self.method(name="shaped-kanban", wip_limit=1)
        entries, _ = next_packet.packet_states(self.project.values(), self.jobs, None)
        held = {entry[0]: entry[1:3] for entry in entries if entry[0].startswith("PLAN-SF-002/")}
        self.assertEqual(held, {"PLAN-SF-002/XX1": ("blocked", self.HELD % (1, 1, "PLAN-SF-001")),
                                "PLAN-SF-002/XX2": ("blocked", self.HELD % (1, 1, "PLAN-SF-001"))})

    def test_packet_states_names_a_skip_only_when_no_plan_file_is_named_even_under_the_hold(self):
        name = "PLAN-SF-001-r2-a-plan.md"
        newer = standard_plan("PLAN-SF-001", "r2", [("WM9", "newest-thing: The newest packet", "none", BLOCK % "[]")])
        self.install(name, newer.replace("supersedes: initial", "supersedes: PLAN-SF-001-r1"))
        self.method(name="shaped-kanban", wip_limit=1)  # the hold reads the whole index, so the skip is found
        skip = ["superseded: plan.md -- %s supersedes it" % name]
        self.assertEqual(next_packet.packet_states(self.project.values(), self.jobs, None)[1], skip)
        self.assertEqual(next_packet.packet_states(self.project.values(), self.jobs, name)[1], [])

    def test_one_plan_in_progress_holds_the_unstarted_plan_at_limit_1(self):
        """Case 1: the count is 1 at a limit of 1, so both packets of PLAN-SF-002 name the limit, the count and the
        fixture's id once; the started plan's first packet is still next."""
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertTrue(lines[0].startswith("started: PLAN-SF-001/WM1 -- a1; run: "), lines)
        self.assertEqual(self.held_lines(lines), self.held("PLAN-SF-001"))

    def test_limit_2_holds_nothing_at_a_count_of_1(self):
        """Case 2: the boundary: the hold starts when the count is at the key, not under it."""
        lines = self.answer(name="shaped-kanban", wip_limit=2)
        self.assertEqual(self.held_lines(lines), [])
        self.assertEqual(lines[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")  # the started packet is not
        self.assertIn("ready: PLAN-SF-002/XX2 -- another-thing: Another packet of its own", lines)
        self.assertTrue(any(line.startswith("started: PLAN-SF-001/WM1 -- a1; run: ") for line in lines), lines)

    def test_a_started_plan_is_never_held(self):
        """Case 3: the fixture's blocked packets show their own reasons only."""
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertTrue(lines[0].startswith("started: PLAN-SF-001/WM1 -- a1; run: "), lines)
        for line in ("blocked: PLAN-SF-001/WM2 -- waits for PLAN-SF-001/WM1",
                     "blocked: PLAN-SF-001/WM3 -- waits for PLAN-SF-009/XX1 (no attempt records it)"):
            self.assertIn(line, lines)

    def test_a_landed_plan_leaves_the_count(self):
        """Case 4: every fixture packet delivered, so nothing is in progress and the second plan is next."""
        for number, name in enumerate(("WM1", "WM2", "WM3")):
            self.attempt("d%d" % number, "PLAN-SF-001/" + name, "delivery.json")
        self.free(self.answer(name="shaped-kanban", wip_limit=1))

    def archived_words(self):
        """The fixture plan's packet ids that `packet_states` reads `archived`."""
        entries, _ = next_packet.packet_states(self.project.values(), self.jobs, None)
        return sorted(entry[0].split("/")[1] for entry in entries if entry[1] == "archived")

    def test_a_started_plan_whose_open_packets_are_all_archived_holds_nothing(self):
        """The fixture plan's three packets archived, one of them with a packet record: the plan is closed for the
        count, so the second plan is next and held by nothing."""
        self.archive("WM1 WM2 WM3")
        self.free(self.answer(name="shaped-kanban", wip_limit=1))
        self.assertEqual(self.archived_words(), ["WM1", "WM2", "WM3"])

    def test_an_archive_job_alone_counts_its_plan_as_started(self):
        """No attempt: the job naming the third packet starts the fixture plan, which has two open packets, so the
        second plan's packets are held."""
        shutil.rmtree(os.path.join(self.project.evidence_dir("attempts"), "a1"))
        self.archive("WM3")
        self.assertEqual(self.held_lines(self.answer(name="shaped-kanban", wip_limit=1)), self.held("PLAN-SF-001"))
        self.assertEqual(self.archived_words(), ["WM3"])

    def test_a_withdraw_job_naming_every_open_packet_of_the_plan_ends_the_hold(self):
        """Case 5: a landed job whose decide.md first body line names all three fixture packets, two never started,
        delivers them: the plan is landed, so the second plan is next."""
        self.assertEqual(self.held_lines(self.answer(name="shaped-kanban", wip_limit=1)), self.held("PLAN-SF-001"))
        self.job("# all: PLAN-SF-001 packet WM1 and PLAN-SF-001 packet WM2 and PLAN-SF-001 packet WM3\n", landed=True)
        self.free(self.answer(name="shaped-kanban", wip_limit=1))

    def test_two_revisions_of_one_plan_id_are_counted_once(self):
        """Case 6: an r1 and an r2 of the fixture's id: the index skips the r1, or nothing skips it and only the
        newest revision is read; either way the count is 1 and the id is named once."""
        older = standard_plan("PLAN-SF-001", "r1", [("WM1", "first-thing: The first packet", "none", BLOCK % "[]")])
        newer = standard_plan("PLAN-SF-001", "r2", [
            ("WM1", "first-thing: The first packet", "none", BLOCK % "[]"),
            ("WM2", "second-thing: The second packet", "none", BLOCK % "[]")])
        for cell in ("PLAN-SF-001 r1", "initial"):
            with self.subTest(supersedes=cell):
                text = newer.replace("supersedes: initial", "supersedes: " + cell)
                self.store(("plan.md", older), ("PLAN-SF-001-r2-a-plan.md", text), ("second.md", SECOND))
                self.attempt("a1", "PLAN-SF-001/WM1")
                lines = self.answer(name="shaped-kanban", wip_limit=1)
                self.assertEqual(self.held_lines(lines), self.held("PLAN-SF-001"))

    def test_a_status_changed_after_install_is_still_counted(self):
        """Case 7: no digest check reads the page: `status: done` written after install leaves the plan in progress."""
        path = os.path.join(self.project.evidence_dir("plans"), "plan.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("status: draft\n", text)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("status: draft\n", "status: done\n", 1))
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertEqual(self.held_lines(lines), self.held("PLAN-SF-001"))

    def test_a_named_plan_file_is_held_too(self):
        """Case 8: the count reads the whole index, never the one named file."""
        self.assertEqual(self.answer("second.md", name="shaped-kanban", wip_limit=1), self.held("PLAN-SF-001"))

    def test_a_packet_an_in_progress_plan_waits_on_is_never_held(self):
        """Case 9: PLAN-SF-009 is installed and unstarted; the fixture's third packet waits on its packet, so that
        packet is not held, with no plan file named (the second plan's packets are) and with the ninth plan named."""
        ninth = "PLAN-SF-009-r1-a-plan.md"
        self.install(ninth, standard_plan("PLAN-SF-009", "r1", [
            ("XX1", "a-thing: The scheduler", "none", BLOCK % "[]")]))
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertEqual(self.held_lines(lines), self.held("PLAN-SF-001"))
        self.assertEqual(lines[0], "next: PLAN-SF-009/XX1 -- a-thing: The scheduler")  # its file sorts first
        named = self.answer(ninth, name="shaped-kanban", wip_limit=1)
        self.assertEqual(([named[0], named[1].split(" ")[0], len(named)]),
                         (["next: PLAN-SF-009/XX1 -- a-thing: The scheduler", "run:", 2]))

    def test_a_packet_needed_in_turn_is_not_held_either(self):
        """Case 10: the needed packet waits on another packet of the ninth plan, which is free too, while the second
        plan's packets are held in the same run."""
        self.install("PLAN-SF-009-r1-a-plan.md", standard_plan("PLAN-SF-009", "r1", [
            ("XX2", "another-thing: Its base", "none", BLOCK % "[]"),
            ("XX1", "a-thing: The scheduler", "XX2", BLOCK % '["XX2"]')]))
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertEqual(self.held_lines(lines), self.held("PLAN-SF-001"))
        self.assertEqual(lines[0], "next: PLAN-SF-009/XX2 -- another-thing: Its base")  # its file sorts first
        self.assertIn("blocked: PLAN-SF-009/XX1 -- waits for PLAN-SF-009/XX2 (no attempt records it)", lines)

    def test_the_hold_is_off_without_a_named_method_and_a_key_above_0(self):
        """Case 11: no table, a table with no name and the key 1, a named method with no key, and a named method
        with key 0 each give the lines of no table."""
        plain = self.answer()
        self.assertEqual(plain[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")  # WM1 is started
        self.assertTrue(any(line.startswith("started: PLAN-SF-001/WM1 -- a1; run: ") for line in plain), plain)
        for table in ({"wip_limit": 1}, {"name": "shaped-kanban"}, {"name": "shaped-kanban", "wip_limit": 0}):
            with self.subTest(table=table):
                self.assertEqual(self.answer(**table), plain)

    def test_an_indexed_plan_that_cannot_be_read_exits_2_only_with_the_hold_on(self):
        """Case 12: with the hold on under a named plan file the answer reads every installed plan, so one it cannot
        parse exits 2 with one stderr line naming it and nothing on stdout; with the hold off it exits 0 as today."""
        with open(os.path.join(self.project.evidence_dir("plans"), "plan.md"), "a", encoding="utf-8") as handle:
            handle.write("\n### WM9 \u2014 a-thing: A heading under the last section\n")  # outside the packet section
        self.assertEqual(self.answer("second.md")[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")
        self.method(name="shaped-kanban", wip_limit=1)
        run = self.run_next("second.md")
        self.assertEqual((run.returncode, run.stdout, len(run.stderr.splitlines())), (2, "", 1), run.stderr)
        self.assertTrue(run.stderr.startswith("next_packet: "), run.stderr)
        self.assertIn("plan.md", run.stderr)

    def test_held_packets_keep_their_order_and_the_plans_counted_are_sorted_by_id(self):
        """Case 13: a third plan in progress, in a file that sorts before the fixture's: its packet is next, the two
        held packets keep their order and the ids counted are sorted."""
        self.install("PLAN-SF-003-r1-a-plan.md", standard_plan("PLAN-SF-003", "r1", [
            ("XX9", "a-thing: A third packet", "none", BLOCK % "[]")]))
        self.attempt("a3", "PLAN-SF-003/XX9")
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertTrue(lines[0].startswith("started: PLAN-SF-003/XX9 -- a3; run: "), lines)
        self.assertEqual(self.held_lines(lines), self.held("PLAN-SF-001", "PLAN-SF-003"))

    def test_a_run_with_the_hold_on_changes_no_file(self):
        """Case 14: the store lists the same files, sizes and times before and after a run; the profile commits touch
        nothing under the evidence tree."""
        before = self.listing()
        self.assertEqual(self.held_lines(self.answer(name="shaped-kanban", wip_limit=1)), self.held("PLAN-SF-001"))
        self.assertEqual(self.listing(), before)

    def test_the_held_line_names_the_plan_id_never_its_file_name(self):
        """Case 15: the fixture's file is `plan.md`; the validator's plan pattern matched its id."""
        output = "\n".join(self.answer(name="shaped-kanban", wip_limit=1))
        self.assertEqual(self.held_lines(output.split("\n")), self.held("PLAN-SF-001"))
        self.assertNotIn("plan.md", output)


    def test_a_superseded_plan_leaves_the_count(self):
        """Case 16: the rule reads the older revision `superseded`, so its started packet holds no plan in progress
        and the second plan is neither held nor named for the limit; the older file is named as not in force."""
        self.store((R1, OLDER), (R2, NEWER), ("second.md", SECOND))
        unrow(self.project, R2)
        self.attempt("a1", "PLAN-SF-005/RV1", plan=R1)
        lines = self.answer(name="shaped-kanban", wip_limit=1)
        self.assertEqual(self.held_lines(lines), [])
        self.assertNotIn("wip limit", "\n".join(lines))
        self.assertEqual(lines[0], "next: PLAN-SF-002/XX1 -- a-thing: A packet of its own")
        self.assertEqual(lines[-1], "not in force: %s -- superseded by %s" % (R1, R2))


CLAIM = "candidate: delivered under a thing (PLAN-SF-002/XX1)"  # the claiming packet's Readiness line
NO_RECORD = "blocked: PLAN-SF-001/CL1 -- delivery claimed, no record"


class DeliveryClaim(unittest.TestCase):
    """A Readiness line `delivered under WORDS (PLAN/ID)` reads `landed` only when a record proves it. The plan: CL1,
    whose Readiness line is the claim, and CL2, which waits on it through its Dependencies line alone (`depends_on`
    empty), installed as plan.md; the claimed packet is XX1 of the plan `second` installs."""

    attempt, job, listing, run_next, second = (NextPacket.attempt, NextPacket.job, NextPacket.listing,
                                               NextPacket.run_next, NextPacket.second)
    states, install, method, lines = NextPacket.states, WipLimit.install, WipLimit.method, WipLimit.lines

    def setUp(self):
        plain_tmp(self)

    def build(self, readiness=CLAIM, depends_on="[]", only_one=False, dependant="candidate: the fixture"):
        """A new scratch project holding the claiming plan, CL1's Readiness line READINESS."""
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.jobs = os.path.join(self.project.tmp, "jobs")
        packets = [("CL1", "first-thing: The claiming packet", "none", BLOCK % "[]"),
                   ("CL2", "second-thing: The dependant packet", "CL1", BLOCK % depends_on)]
        text = standard_plan("PLAN-SF-001", "r1", packets[:1] if only_one else packets)
        for line in (readiness, dependant):
            text = text.replace("- **Readiness:** candidate: the fixture", "- **Readiness:** " + line, 1)
        self.install("plan.md", text)

    def words(self):
        return {entry[0].split("/")[1]: entry[1] for entry in self.states()[0] if entry[0].startswith("PLAN-SF-001/")}

    def deliver(self, name):
        """XX1 of the plan in file NAME delivered: an attempt at state 3."""
        self.attempt("x1", "PLAN-SF-002/XX1", "plan-approval.json", "delivery.json", plan=name)

    def test_a_proved_claim_reads_landed(self):
        self.build()
        self.deliver(self.second())
        lines = self.lines()
        self.assertEqual(self.words(), {"CL1": "landed", "CL2": "ready"})
        self.assertEqual([line for line in lines if "PLAN-SF-001/CL1" in line], [])
        self.assertTrue(lines[0].startswith("next: PLAN-SF-001/CL2 -- "), lines)

    def test_the_same_claim_with_no_record_reads_blocked(self):
        """No jobs folder either: the claim stays blocked with exit 0, nothing is written, and two runs agree."""
        self.build()
        self.second()
        before = self.listing()
        lines = self.lines()
        self.assertFalse(os.path.exists(self.jobs))
        self.assertEqual(lines[-2:], [NO_RECORD,
                                      "blocked: PLAN-SF-001/CL2 -- waits for PLAN-SF-001/CL1 (no attempt records it)"])
        self.assertEqual([line for line in lines if line.startswith(("next: PLAN-SF-001", "ready: PLAN-SF-001"))], [])
        self.assertEqual(self.lines(), lines)
        self.assertEqual(self.listing(), before)

    def test_an_unproved_claim_is_named_before_what_the_packet_waits_for(self):
        self.build(dependant="candidate: delivered in pull request #142")
        self.assertIn("blocked: PLAN-SF-001/CL2 -- delivery claimed, no record; waits for PLAN-SF-001/CL1 "
                      "(no attempt records it)", self.lines())

    def test_a_claim_proved_by_a_landed_job_reads_landed(self):
        self.build()
        self.second()
        self.job("# a-thing: PLAN-SF-002 packet XX1\n", landed=True)
        self.assertEqual(self.words(), {"CL1": "landed", "CL2": "ready"})

    def test_a_claim_whose_only_record_is_an_archive_job_stays_blocked(self):
        self.build()
        self.second()
        self.job("# chore-archive: PLAN-SF-002 packet XX1 archived (covered)\n", landed=True)
        with open(os.path.join(self.jobs, "j1", "landed.md"), "w", encoding="utf-8") as handle:
            handle.write("# Landed\n\nMerge commit: none (archived, not delivered)\n")
        self.assertIn(NO_RECORD, self.lines())
        self.assertEqual(self.words(), {"CL1": "blocked", "CL2": "blocked"})

    def test_a_pull_request_claim_with_no_record_of_the_packet_reads_blocked(self):
        self.build("candidate: delivered in pull request #142 at 6ee8214f under r1's approval")
        self.assertIn(NO_RECORD, self.lines())
        self.attempt("c1", "PLAN-SF-001/CL1", "plan-approval.json", "delivery.json")  # its own record settles it
        self.assertEqual(self.words(), {"CL1": "landed", "CL2": "ready"})

    def test_a_bracket_of_two_ids_or_text_or_no_bracket_is_not_a_claim(self):
        self.build()  # the contrast: one whole id in the one bracket is a claim, and no record blocks it
        self.second()
        self.assertIn(NO_RECORD, self.lines())
        for text in ("delivered under a thing (PLAN-SF-002/XX1 and PLAN-SF-002/XX2)",
                     "delivered under a thing (see PLAN-SF-002/XX1)",
                     "delivered under a thing (PLAN-SF-002/XX1) and (PLAN-SF-002/XX2)",
                     "delivered under revision r16 and merged as commit 6ee8214f"):
            with self.subTest(text):
                self.build("candidate: " + text)
                self.deliver(self.second())
                self.assertEqual(self.words(), {"CL1": "ready", "CL2": "blocked"})

    def test_a_claim_naming_the_packet_itself_or_a_plan_with_no_pin_row_stays_blocked(self):
        self.build("candidate: delivered under a thing (PLAN-SF-001/CL1)")
        self.assertIn(NO_RECORD, self.lines())
        self.build("candidate: delivered under a thing (PLAN-SF-009/XX1)")  # the unavailable plan: no record
        self.assertIn(NO_RECORD, self.lines())
        self.attempt("x9", "PLAN-SF-009/XX1", "plan-approval.json", "delivery.json")  # a record, and still no pin row
        self.assertIn(NO_RECORD, self.lines())
        other = standard_plan("PLAN-SF-009", "r1", [("XX1", "a-thing: A packet of its own", "none", BLOCK % "[]")])
        self.install("PLAN-SF-009-notes.md", other)  # a pin row of the plan, but its name is no revision's
        self.assertIn(NO_RECORD, self.lines())
        self.install("PLAN-SF-009-r1-a-plan.md", other)
        self.assertEqual(self.words()["CL1"], "landed")  # the pin row is the one thing that changed

    def test_an_archived_packet_with_a_claim_prints_no_line_and_a_started_one_follows_its_proof(self):
        self.build()
        name = self.second()
        self.attempt("c1", "PLAN-SF-001/CL1")
        self.assertIn(NO_RECORD, self.lines())  # a started packet with an unproved claim is blocked
        self.deliver(name)
        self.assertEqual(self.words(), {"CL1": "landed", "CL2": "ready"})  # proved: no line for CL1
        shutil.rmtree(os.path.join(self.project.evidence_dir("attempts"), "x1"))
        self.job("# chore-archive: PLAN-SF-001 packet CL1 archived (covered)\n", landed=True)
        self.assertEqual(self.words(), {"CL1": "archived", "CL2": "blocked"})
        self.assertEqual([line for line in self.lines() if line.startswith("blocked: PLAN-SF-001/CL1 ")], [])

    def test_a_dependant_through_depends_on_still_reads_refused_at_start(self):
        self.build(depends_on='["CL1"]')
        self.deliver(self.second())
        lines = self.lines()  # the start check runs here, not in `words`
        self.assertTrue(lines[0].startswith("refused at start: PLAN-SF-001/CL2 -- dependency PLAN-SF-001/CL1 has no "), lines)
        self.assertEqual(self.words()["CL1"], "landed")

    def test_a_pin_table_that_cannot_be_read_exits_2_only_when_a_claim_is_met(self):
        """A claim on a packet its own attempt delivered, or an archive job archived, is not met: nothing to prove."""
        for readiness, settled, code in ((CLAIM, "", 2), ("candidate: the fixture", "", 0), (CLAIM, "attempt", 0),
                                         (CLAIM, "archive", 0)):
            self.build(readiness)
            if settled == "attempt":
                self.attempt("c1", "PLAN-SF-001/CL1", "plan-approval.json", "delivery.json")
            if settled == "archive":
                self.job("# chore-archive: PLAN-SF-001 packet CL1 archived (covered)\n", landed=True)
            index = os.path.join(self.project.evidence_dir("plans"), "PLAN-INDEX.md")
            with open(index, encoding="utf-8") as handle:
                text = handle.read()
            with open(index, "w", encoding="utf-8") as handle:
                handle.write(re.sub(r"`[0-9a-f]{64}`", "`short`", text, count=1))
            run = self.run_next("plan.md")
            self.assertEqual((run.returncode, run.stdout == "", len(run.stderr.splitlines())),
                             (code, code == 2, 1 if code == 2 else 0), (readiness, settled, run.stdout, run.stderr))

    def test_a_proved_claim_closes_its_plan_for_the_hold_on_the_named_file_route_too(self):
        """CL1, the only packet of its plan, is started and its claim, on PLAN-SF-003's packet, is proved by a landed
        job: the plan has no open packet, so the hold counts none in progress and the named plan is not held."""
        self.build("candidate: delivered under a thing (PLAN-SF-003/XX1)", only_one=True)
        self.second("PLAN-SF-003")
        self.install("second.md", SECOND)
        self.attempt("c1", "PLAN-SF-001/CL1")
        self.job("# a-thing: PLAN-SF-003 packet XX1\n", landed=True)
        self.method(name="shaped-kanban", wip_limit=1)
        lines = self.lines("second.md")
        self.assertTrue(lines[0].startswith("next: PLAN-SF-002/XX1"), lines)
        self.assertEqual([line for line in lines if " -- wip limit " in line], [])

if __name__ == "__main__":
    unittest.main()
