"""checks/plan_method.py: with a method named, the plan lint holds a plan to its pitch fields and caps. Called
directly, the check reads no file and raises on no plan text; as a command it runs last, after a clean validator."""
import os
import subprocess
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "checks"))

import plan_method  # noqa: E402
import plans_install  # noqa: E402
import profile  # noqa: E402
from test_plan_lint import BLOCK, ROW  # noqa: E402
from test_plans_install import POLICY, Project, blank_text, git_env, set_key, standard_plan  # noqa: E402

LINT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_lint.py")
GRAMMAR = tuple(plans_install.grammar(POLICY)) + (POLICY["section"],)  # what plan_lint.settings returns
ORACLE = "- **Oracle.** A lacking plan is refused."
FIELDS = ("Problem", "Appetite", "Paths and turns", "Oracle", "No-gos")
PITCH = ("### Pitch\n\n- **Problem.** No lint holds a plan to a pitch.\n- **Appetite.** 400 lines.\n"
         "- **Paths and turns.** 6 paths.\n%s\n- **No-gos.** None.\n" % ORACLE)
FIGURE = "at most 400 added and deleted lines"  # what a packet's Budget line states in plan()
OVER = "at most 401 added and deleted lines"


SHAPED = {"name": "shaped-kanban", "packets_max": 2, "lines_max": 400, "pitch_fields": FIELDS, "applies_from": ""}


def method(**keys):
    """The method table as the loader hands it to the lint, with KEYS replaced."""
    return {**SHAPED, **keys}


def one(text, *words, **keys):
    """The check's one line on TEXT, which holds every word of WORDS; AssertionError when it is not."""
    lines = plan_method.check(text, method(**keys), GRAMMAR)
    assert len(lines) == 1 and all(word in lines[0] for word in words), lines
    return lines[0]


def plan(pitch=PITCH, figures=(FIGURE,), created="2026-01-02"):
    """A plan the lint passes with no method named: PITCH at the end of section 1 (none when empty), a packet per
    Budget text of FIGURES, and CREATED as its date."""
    packets = [("WM%d" % (n + 1), "feature-the-thing: Packet %d" % (n + 1), "none" if not n else "the first packet (WM1)",
                BLOCK if not n else BLOCK.replace('"depends_on": []', '"depends_on": ["WM1"]')) for n in range(len(figures))]
    text = standard_plan("PLAN-SF-001", "r1", packets).replace(
        "# PLAN-SF-001 \u2014 A fixture plan", "# PLAN-SF-001 \u2014 feature-plain-fixture: A plan").replace(
        ROW, "| ID | The requirement must hold | Sources |\n| --- | --- | --- |\n"
             "| REQ-XX-01 | feature-plain-behaviour: A behaviour | owner 2026-01-02 |").replace(
        "- **Requirements:** REQ-XX-01", "- **Requirements:** plain behaviour (REQ-XX-01)").replace(
        "created: 2026-01-02", "created: " + created)
    for figure in figures:
        text = text.replace("about 10 added lines", figure, 1)
    return text.replace("Text.\n\n## 2.", "Text.\n\n%s\n## 2." % pitch, 1) if pitch else text


THREE = plan(figures=(FIGURE,) * 3)
NO_PITCH = plan(pitch="")
FENCED = plan(pitch="```md\n" + PITCH + "```\n")
REFUSED = (plan().replace("## 9. Delivery packets\n\n", ""), plan() + "```\n")  # no section 9; a fence never closed
THREE_FAULTS = plan(pitch=PITCH.replace(ORACLE + "\n", ""), figures=(FIGURE, FIGURE, OVER))


class Check(unittest.TestCase):
    """check(text, method, grammar) called directly: its lines, in the order the plan's section 6 names."""

    def test_a_full_pitch_and_400_lines_give_no_line_and_401_the_packet_line(self):
        self.assertEqual(plan_method.check(plan(), method(), GRAMMAR), [])
        one(plan(figures=(OVER,)), "plan_method: ", "WM1", "401", "lines_max")

    def test_the_figure_is_the_digits_before_added_and_deleted_lines(self):
        one(plan().replace(FIGURE, "about 10 added lines"), "states no")  # no figure
        one(plan(figures=("at most " + "1" * 40 + " added and deleted lines",)), "states no")  # not 1 to 9 digits
        one(plan().replace(FIGURE, "at most 600 added lines and 610 added and deleted lines"), "610", lines_max=605)

    def test_a_pitch_without_a_field_or_with_it_and_no_text_gives_the_field_line(self):
        for pitch in (PITCH.replace(ORACLE + "\n", ""), PITCH.replace(ORACLE, "- **Oracle.**"),
                      PITCH.replace(ORACLE, "- **Oracle.**   ")):  # a field whose text is spaces only
            with self.subTest(pitch=pitch):
                one(plan(pitch), "plan_method: ", "Oracle")

    def test_a_third_packet_gives_the_count_line_and_two_none(self):
        self.assertEqual(plan_method.check(plan(figures=(FIGURE,) * 2), method(), GRAMMAR), [])
        one(THREE, "3 packets", "packets_max")

    def test_the_rule_holds_by_the_pitch_or_by_the_date_never_by_a_fenced_pitch_or_an_unreadable_date(self):
        for text, keys in ((NO_PITCH, {}), (NO_PITCH, {"applies_from": "2026-01-03"}),
                           (plan(pitch="", created="soon"), {"applies_from": "2026-01-02"}), (FENCED, {}),
                           (plan(pitch="", figures=(FIGURE,) * 3), {})):  # no pitch: three packets are not held
            with self.subTest(text=text[-40:], keys=keys):
                self.assertEqual(plan_method.check(text, method(**keys), GRAMMAR), [])
        for text, keys in ((NO_PITCH, {"applies_from": "2025-12-31"}), (NO_PITCH, {"applies_from": "2026-01-02"}),
                           (FENCED, {"applies_from": "2026-01-02"})):
            with self.subTest(text=text[-40:], keys=keys):
                one(text, "Pitch", "section", **keys)

    def test_the_keys_of_the_table_decide(self):
        self.assertEqual(plan_method.check(THREE, method(packets_max=3), GRAMMAR), [])
        self.assertEqual(plan_method.check(plan(figures=(OVER,)), method(lines_max=0), GRAMMAR), [])
        one(plan(), "Why", pitch_fields=["Why"])  # Why alone is asked, and is missing
        self.assertEqual(plan_method.check(plan(pitch=PITCH + "- **Why.** A reason.\n"), method(pitch_fields=["Why"]), GRAMMAR), [])
        scrum = profile.validate(tomllib.loads(blank_text() + '\n[method]\nname = "scrum"\n'), profile.SCHEMA)["method"]
        lines = plan_method.check(THREE_FAULTS, scrum, GRAMMAR)  # another name: the defaults
        self.assertEqual((len(lines), ["Oracle" in lines[0], "3 packets" in lines[1], "401" in lines[2]]), (3, [True] * 3))

    def test_two_calls_share_no_result_and_fields_are_compared_as_text_not_patterns(self):
        why = plan(pitch="### Pitch\n\n- **Why.** A reason.\n")  # a pitch of one field, not one of the five
        self.assertEqual(plan_method.check(why, method(pitch_fields=["Why"]), GRAMMAR), [])
        self.assertEqual(len(plan_method.check(why, method(), GRAMMAR)), 5)  # the five default fields, none present
        self.assertEqual(plan_method.check(why, method(pitch_fields=["Why"]), GRAMMAR), [])
        one(plan(), "Ora.*", pitch_fields=["Ora.*"])  # the loader refuses it; the check never matches a pattern


class Command(unittest.TestCase):
    """plan_lint.py on a scratch project whose committed profile names the method, until a test commits another."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.folder = os.path.join(self.project.tmp, "evidence", "Knowledge", "Plans")
        os.makedirs(self.folder)
        self.commit('\n[method]\nname = "shaped-kanban"\n')

    def commit(self, table=""):
        """Commit the blank profile with this repository's admission policy and label kinds, plus TABLE."""
        text = set_key(set_key(blank_text(), "admission", "policy", "admission-policy.json"), "checks", "label_kinds", "feature fix")
        self.project.reprofile(text + table)

    def lint(self, text):
        path = os.path.join(self.folder, "PLAN-SF-001.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return subprocess.run([sys.executable, "-I", "-B", LINT, path, self.project.worktree],
                              env=git_env(self.project.user_home), capture_output=True, text=True, check=False)

    def listing(self):
        return sorted(os.path.join(root, name) for root, folders, files in os.walk(self.project.tmp)
                      for name in files + folders)

    def test_a_full_pitch_prints_ok_and_three_packets_pass_only_with_no_method_and_no_file_is_written(self):
        done = self.lint(plan())
        self.assertEqual((done.returncode, done.stderr, done.stdout), (0, "", "plan_lint: OK PLAN-SF-001.md\n"))
        done = self.lint(THREE)
        self.assertEqual((done.returncode, done.stdout.count("\n")), (1, 1))
        self.assertIn("3 packets", done.stdout)
        self.commit()
        before = self.listing()
        for text in (THREE, NO_PITCH):
            done = self.lint(text)
            self.assertEqual((done.returncode, done.stdout), (0, "plan_lint: OK PLAN-SF-001.md\n"))
        self.assertEqual(self.listing(), before)

    def test_three_faults_print_three_lines_in_order_and_exit_1(self):
        done = self.lint(THREE_FAULTS)
        lines = done.stdout.splitlines()
        self.assertEqual((done.returncode, len(lines), [line.startswith("plan_method: ") for line in lines]), (1, 3, [True] * 3))
        self.assertEqual(["Oracle" in lines[0], "3 packets" in lines[1], "401" in lines[2]], [True] * 3)

    def test_three_packets_with_a_validator_fault_print_its_line_and_no_method_line(self):
        done = self.lint(THREE.replace("revision: r1", "revision: x1"))  # the method check waits for a clean validator
        self.assertEqual((done.returncode, "validate_plan:" in done.stdout, "plan_method:" in done.stdout), (1, True, False))

    def test_a_plan_the_validator_refuses_gives_its_line_no_method_line_and_no_raise(self):
        for text in REFUSED:
            with self.subTest(text=text[-40:]):
                self.assertEqual(plan_method.check(text, method(), GRAMMAR), [])
                done = self.lint(text)
                self.assertEqual((done.returncode, "validate_plan:" in done.stdout, "plan_method:" in done.stdout), (1, True, False))

    def test_a_committed_profile_with_a_negative_cap_exits_2_with_one_line_and_nothing_on_stdout(self):
        self.commit('\n[method]\nname = "shaped-kanban"\npackets_max = -1\n')
        done = self.lint(plan())
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertEqual((len(done.stderr.strip().split("\n")), "method.packets_max" in done.stderr), (1, True))


if __name__ == "__main__":
    unittest.main()
