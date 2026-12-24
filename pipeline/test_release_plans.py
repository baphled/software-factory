"""Specs for release_plans.py on a scratch git project (test_new_packet.Project) with plan PLAN-SF-001 installed, a
release branch (origin/stable), an integration branch (origin/trunk) ahead of it and the repository's own
`.releaserc.json`: finished, due and waiting, the newest revision, the level from the commits and never from a kind,
and the six exit-2 cases, each with its own spec. `disagreements` runs on plain dicts, so no git runs."""
import json
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import plan_rows  # noqa: E402
import profile  # noqa: E402
import release_cut as rc  # noqa: E402
import release_due as due  # noqa: E402
import release_plans as rp  # noqa: E402
from test_new_packet import COMMIT, Project  # noqa: E402
from test_plans_install import standard_plan  # noqa: E402

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".releaserc.json")
BLOCK = ('```json\n{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": [], "watched": [], '
         '"depends_on": []}\n```\n')
P = "PLAN-SF-001"


def plan_text(revision="r1", titles=("fix-a: First", "fix-b: Second"), ids=("WM1", "WM2"), plan_id=P):
    return standard_plan(plan_id, revision, [(i, t, "none", BLOCK) for i, t in zip(ids, titles)])


class Scene(unittest.TestCase):
    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.where = self.project.worktree
        shutil.copy(RULES, os.path.join(self.where, ".releaserc.json"))
        self.commit("chore: rules (#1)")
        self.ref("stable")
        self.n = 1
        self.install(plan_text())

    def ref(self, branch):
        self.project.git("update-ref", "refs/remotes/origin/" + branch, "HEAD")

    def commit(self, message):
        self.project.git("add", "-A")
        self.project.git(*COMMIT, "commit", "-q", "--allow-empty", "-m", message)
        self.ref("trunk")
        return self.project.git("rev-parse", "HEAD")

    def install(self, text):
        plan = os.path.join(self.project.tmp, "plan.md")
        with open(plan, "w", encoding="utf-8") as handle:
            handle.write(text)
        run = self.project.install(plan)
        self.assertEqual((run.returncode, run.stderr), (0, ""))

    def extra(self, name, text):
        folder = self.project.evidence_dir("plans")
        for file, mode, body in ((name, "w", text), ("PLAN-INDEX.md", "a", "\n| `%s` |\n" % name)):
            with open(os.path.join(folder, file), mode, encoding="utf-8") as handle:
                handle.write(body)

    def deliver(self, packet, message=None, commit=None, raw=None):
        folder = os.path.join(self.project.evidence_dir("attempts"), packet.lower().replace("/", "-") + str(self.n))
        self.n += 1
        os.makedirs(folder)
        body = raw if raw is not None else json.dumps({"commit": commit or self.commit(message)})
        for file, text in (("packet.json", json.dumps({"packet_id": "%s/%s" % (P, packet)})), ("delivery.json", body)):
            with open(os.path.join(folder, file), "w", encoding="utf-8") as handle:
                handle.write(text)
        return folder

    def read(self):
        loaded = profile.load(self.where, self.project.home)
        return rp.plans(loaded, self.where, rc.Context.from_profile(loaded, None, None, None))

    def plan(self):
        return {p["id"]: p for p in self.read()}[P]

    def cannot(self, text=""):
        with self.assertRaises(due.Cannot) as caught:
            self.read()
        self.assertEqual(str(caught.exception).count("\n"), 0)
        self.assertIn(text, str(caught.exception))


class PlansTest(Scene):
    def test_one_of_two_delivered_waits_and_is_not_finished(self):
        self.deliver("WM1", "feat: a (#2)")
        plan = self.plan()
        self.assertEqual((plan["finished"], plan["due"], plan["waits"]), (False, False, True))
        self.assertEqual(plan["missing"], [P + "/WM2"])

    def test_both_delivered_after_the_tag_is_finished_and_due(self):
        self.deliver("WM1", "feat: a (#2)")
        self.deliver("WM2", "fix: b (#3)")
        plan = self.plan()
        self.assertEqual((plan["finished"], plan["due"], plan["waits"], plan["level"]), (True, True, False, "minor"))
        self.assertEqual([(p["unreleased"], p["type"]) for p in plan["packets"]], [(True, "feat"), (True, "fix")])

    def test_both_delivered_before_the_tag_is_finished_not_due_not_waiting(self):
        self.deliver("WM1", "feat: a (#2)")
        self.deliver("WM2", "fix: b (#3)")
        self.ref("stable")
        plan = self.plan()
        self.assertEqual((plan["finished"], plan["due"], plan["waits"], plan["level"]), (True, False, False, "none"))

    def test_the_newest_revision_alone_decides_and_r10_beats_r9(self):
        self.extra("old.md", plan_text(titles=("fix-a: A", "fix-b: B", "fix-c: C"), ids=("WM1", "WM2", "WM3")))
        self.deliver("WM1", "fix: a (#2)")
        self.deliver("WM2", "fix: b (#3)")
        self.assertFalse(self.plan()["finished"])  # r1 holds WM3, which is never delivered
        self.extra("r2.md", plan_text("r2"))  # r2 dropped WM3: it finishes the plan alone
        self.assertTrue(self.plan()["finished"])
        self.extra("r9.md", plan_text("r9"))
        self.extra("r10.md", plan_text("r10", ("fix-a: A",), ("WM1",)))
        plan = self.plan()
        self.assertEqual((plan["revision"], len(plan["packets"])), ("r10", 1))

    def test_a_delivery_not_yet_on_the_integration_ref_keeps_the_plan_open_and_is_named(self):
        self.deliver("WM1", "feat: a (#2)")
        self.project.git(*COMMIT, "commit", "-q", "--allow-empty", "-m", "feat: b (#3)")
        self.deliver("WM2", commit=self.project.git("rev-parse", "HEAD"))
        self.assertEqual((self.plan()["finished"], self.plan()["missing"]), (False, [P + "/WM2"]))


class LevelTest(Scene):
    def test_levels_come_from_the_commits(self):
        for message, level in (("feat: a", "minor"), ("fix: a", "patch"), ("refactor: a", "patch"), ("docs: a", "none"),
                               ("chore: a", "none"), ("test: a", "none"), ("feat!: a", "major"),
                               ("fix: a\n\nBREAKING CHANGE: no", "major"), ("wibble: a", "none"), ("no type", "none")):
            with self.subTest(message=message):
                self.setUp()
                self.deliver("WM1", message)
                self.deliver("WM2", "chore: x (#9)")
                self.assertEqual(self.plan()["level"], level)

    def test_the_highest_commit_wins_and_a_commit_behind_the_tag_is_not_counted(self):
        self.deliver("WM1", "feat!: a (#2)")
        self.ref("stable")
        self.deliver("WM2", "fix: b (#3)")
        self.assertEqual(self.plan()["level"], "patch")

    def test_the_kind_of_the_packet_is_not_read_for_the_level(self):
        self.deliver("WM1", "feat: a (#2)")
        self.deliver("WM2", "feat: b (#3)")
        self.assertEqual(self.plan()["level"], "minor")  # both packets are titled fix-: the commit says feat
        shutil.rmtree(self.project.evidence_dir("attempts"))
        self.extra("r2.md", plan_text("r2", ("feature-a: First", "feature-b: Second")))
        self.deliver("WM1", "docs: a (#4)")
        self.deliver("WM2", "docs: b (#5)")
        self.assertEqual(self.plan()["level"], "none")  # titled feature-: the commit says docs


class ExitTwoTest(Scene):
    def test_1_an_attempts_folder_that_cannot_be_read(self):
        folder = self.project.evidence_dir("attempts")
        os.makedirs(folder, mode=0)
        self.addCleanup(os.chmod, folder, 0o700)
        if os.access(folder, os.R_OK):
            self.skipTest("a mode-000 folder is readable here (root)")
        self.cannot(folder)

    def test_2_a_validator_that_raises_and_a_plan_that_makes_packets_raise(self):
        self.extra("broken.md", "---\nid: PLAN-SF-002\nrevision: r1\n---\nno packets\n")
        self.cannot("broken.md")
        validator = os.path.join(self.project.evidence_dir("plans"), "validate_plan.py")
        with open(validator, "w", encoding="utf-8") as handle:
            handle.write("raise RuntimeError('boom')\n")
        self.cannot("validate_plan.py")

    def test_3_a_plan_without_an_id_or_a_revision(self):
        for line, why in (("id: %s\n" % P, "id"), ("revision: r2\n", "revision")):
            self.extra("noid.md", plan_text("r2").replace(line, ""))
            self.cannot("noid.md has no plan " + why)

    def test_4_a_delivery_with_no_usable_commit(self):
        for raw in ('{"commit": ""}', '{"other": 1}', '{"commit": "abc"}', "{"):
            with self.subTest(raw=raw):
                folder = self.deliver("WM1", raw=raw)
                self.cannot("delivery.json")
                shutil.rmtree(folder)

    def test_5_a_commit_the_repository_does_not_hold(self):
        self.deliver("WM1", commit="0" * 40)
        self.cannot("000000000000")

    def test_6_a_rule_file_that_is_not_json(self):
        with open(os.path.join(self.where, ".releaserc.json"), "w", encoding="utf-8") as handle:
            handle.write("{")
        self.commit("chore: break the rules (#8)")
        self.cannot(".releaserc.json cannot be read")


def packet(kind, commit_type, unreleased=True):
    return {"id": "P/A", "kind": kind, "commit": "c" * 40, "on_integration": True, "unreleased": unreleased,
            "type": commit_type if unreleased else ""}


def report(kind, commit_type, change_kinds="", **more):
    plans = [{"id": "P", "level": "none", "packets": [packet(kind, commit_type, **more)]}]
    return rp.disagreements(plans, {"checks": {"change_kinds": change_kinds}})


class KindReportTest(unittest.TestCase):
    def test_a_kind_and_commit_that_differ(self):
        self.assertEqual(report("fix", "docs"), ["kind disagrees: P/A says fix, commit says docs"])
        self.assertEqual(report("feature", "fix"), ["kind disagrees: P/A says feature, commit says fix"])
        self.assertEqual(report("docs", "feat"), ["kind disagrees: P/A says docs, commit says feat"])

    def test_the_bang_does_not_count_and_the_fallbacks_agree(self):
        self.assertEqual((report("fix", "fix"), report("feature", "feat"), report("research", "docs")), ([], [], []))

    def test_change_kinds_map_the_kind(self):
        self.assertEqual(report("bugfix", "fix", "fix=bugfix"), [])
        self.assertEqual(report("bugfix", "docs", "fix=bugfix"), ["kind disagrees: P/A says bugfix, commit says docs"])

    def test_a_packet_with_no_kind_or_no_unreleased_commit_gives_no_line(self):
        self.assertEqual((report("", "docs"), report("fix", "docs", unreleased=False)), ([], []))

    def test_an_uncovered_kind_or_a_malformed_change_kinds_is_unchecked_and_raises_nothing(self):
        for lines, start in ((report("spike", "fix"), "kind unchecked: P/A no commit type for the kind 'spike': "),
                             (report("fix", "fix", "fix"), "kind unchecked: checks.change_kinds ")):
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith(start), lines)

    def test_kind_of_reads_the_first_word_of_the_label(self):
        self.assertEqual([rp.kind_of(x) for x in ("feature-a-b: x", "fix-a: x", "A title")], ["feature", "fix", ""])


class OwnReading(Scene):
    """The two readers of the index stay apart, which is what this module's docstring of `_files` now says."""

    def test_a_revision_the_next_packet_answer_skips_is_still_a_name_this_reader_returns(self):
        """With r2 installed beside r1 and its `supersedes` naming r1, the rows make the next-packet answer skip r1;
        this reader takes the backticked names of the page and returns both, as it did before."""
        text = plan_text("r2").replace("supersedes: initial", "supersedes: PLAN-SF-001-r1")
        self.assertNotIn("supersedes: initial", text)
        path = os.path.join(self.project.tmp, "PLAN-SF-001-r2-a-plan.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        self.assertEqual(self.project.install(path).returncode, 0)
        values = profile.load(self.where, self.project.home).values
        folder = self.project.evidence_dir("plans")
        self.assertEqual(rp._files(folder, values["evidence"], set()), ["PLAN-SF-001-r2-a-plan.md", "plan.md"])
        with open(os.path.join(folder, values["evidence"]["plan_index"]), encoding="utf-8") as handle:
            pinned = {name for name, _ in plan_rows.pins(handle.read())}
        judged, skips = rp.next_packet.chosen(plan_rows.rows(values), pinned, set(), r"PLAN-SF-[0-9]{3}")
        self.assertEqual(judged, ["PLAN-SF-001-r2-a-plan.md"])  # the other reader skips what this one keeps
        self.assertEqual(skips, ["superseded: plan.md -- PLAN-SF-001-r2-a-plan.md supersedes it"])


if __name__ == "__main__":
    unittest.main()
