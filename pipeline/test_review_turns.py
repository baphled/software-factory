"""Specs for checks/review_turns.py, the gate approve.sh runs before its first signature: a plan of more than four
packets (a large plan) is signed one packet per plan-review turn, from its own session, or nothing is signed.

The check runs as a command on a scratch plans folder and a scratch attempts folder, with this repository's validator
as the installer renders it; one spec runs the installer on the same table of plans. Nothing reaches a real store."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_plans_install import Project, validator_bytes, wide  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "pipeline", "checks", "review_turns.py")
PROMPT = os.path.join(ROOT, "templates", "plan-review-structure.txt")
SESSION, OTHER = "01a217ce-07d3-738b-9863-28a360afef28", "01a4d5e6-aeaf-7061-9621-50a9cec592e3"
LIMIT = 4
REFUSED, CANNOT = "review-turns refused: ", "review-turns cannot judge: "
PLAN, RECORD, APPROVAL, VALIDATOR = "PLAN-SF-001-r1-fixture.md", "packet.json", "plan-approval.json", "validate_plan.py"
STUB = b'PLAN = "P"\nPACKET = "[a-z0-9]+"\n'  # a validator that loads and cannot count


def write(path, raw):
    """RAW (bytes or text) at PATH, its folders made; the file's sha256."""
    raw = raw.encode("utf-8") if isinstance(raw, str) else raw
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


# The plans the check and the installer are both held to: label, text and packet count; large is more than LIMIT.
TABLE = (
    ("one packet", wide(1), 1),
    ("four packets", wide(LIMIT), LIMIT),
    ("five packets", wide(LIMIT + 1), LIMIT + 1),
    ("a research packet counts", wide(LIMIT + 1).replace("**Kind:** implementation", "**Kind:** research"), LIMIT + 1),
)


class Judge(unittest.TestCase):
    """The check as a command on a scratch plans folder and a scratch attempts folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="review-turns.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans, self.attempts = os.path.join(self.tmp, "plans"), os.path.join(self.tmp, "attempts")
        write(os.path.join(self.plans, VALIDATOR), validator_bytes())

    def hold(self, slug, name=PLAN, what=1):
        """The plan NAME (WHAT: a packet count, or the plan's bytes) in the plans folder, and an attempt SLUG whose
        record names it, as new_packet.py writes one."""
        digest = write(os.path.join(self.plans, name), wide(what) if isinstance(what, int) else what)
        write(os.path.join(self.attempts, slug, RECORD), json.dumps({"packet_id": "PLAN-SF-001/P1",
                      "plan_ref": "local:/evidence/Knowledge/Plans/" + name, "plan_sha256": digest}))

    def approval(self, slug, session):
        """An approval beside SLUG's record whose reviewer session is SESSION (the receipt key `reviewer.session`)."""
        write(os.path.join(self.attempts, slug, APPROVAL), json.dumps({"reviewer": {"actor": "u", "session": session}}))

    def run_check(self, *slugs, session=SESSION, **names):
        """The check as a command; NAMES replace the profile's file names: record, approval, validator."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("FACTORY_")}
        env.update({"FACTORY_RECORDS_PACKET_FILE": names.get("record", RECORD),
                    "FACTORY_RECORDS_PLAN_APPROVAL_FILE": names.get("approval", APPROVAL),
                    "FACTORY_EVIDENCE_PLAN_VALIDATOR": names.get("validator", VALIDATOR)})
        return subprocess.run([sys.executable, "-I", "-B", CHECK, "--plans", self.plans, "--attempts", self.attempts,
                               "--session", session, *slugs], env=env, capture_output=True, text=True, check=False)

    def refused_or_cannot(self, run, code, *words):
        self.assertEqual((run.returncode, run.stdout, run.stderr.count("\n")), (code, "", 1), run.stderr)
        self.assertIn((REFUSED, CANNOT)[code == 2], run.stderr)
        for word in words:
            self.assertIn(word, run.stderr)
        self.assertNotIn("Traceback", run.stderr)

    def test_the_count_is_the_same_for_approve_and_the_installer_on_one_table_of_plans(self):
        """For each plan of the table: the check refuses a slug whose session another attempt's approval names exactly
        when the plan is large, and the installer, held to the sha256 alone, installs it exactly when it is not."""
        project = Project()
        self.addCleanup(project.remove)
        for index, (label, raw, packets) in enumerate(TABLE):
            large = packets > LIMIT
            with self.subTest(plan=label):
                name = "PLAN-SF-001-r1-table%d.md" % index
                run = project.install(project.source(name, raw))  # the review holds the sha256 alone
                self.assertEqual((run.returncode, run.stderr.count("\n"), os.path.basename(PROMPT) in run.stderr),
                                 (int(large), int(large), large), run.stderr)
                self.hold("slug%d" % index, name, raw)
                self.approval("earlier", SESSION)
                run = self.run_check("slug%d" % index)
                self.assertEqual((run.returncode, "earlier" in run.stderr), (int(large), large), run.stderr)
                self.assertEqual(run.stdout, "" if large else "review-turns: slug%d: %d packet(s)\n" % (index, packets))
        self.assertEqual(Path(project.plans_dir(), VALIDATOR).read_bytes(), validator_bytes())

    def test_a_batch_of_two_slugs_of_a_large_plan_is_refused_and_a_small_plan_signs_as_today(self):
        self.hold("one", PLAN, LIMIT)
        self.hold("one-two", "other " + PLAN, LIMIT + 1)  # a plan name with a space
        write(os.path.join(self.attempts, "one-two", RECORD), "{not json")  # a prefix slug reads its own record
        run = self.run_check("one")
        self.assertEqual((run.returncode, run.stderr, run.stdout), (0, "", "review-turns: one: 4 packet(s)\n"), run)
        self.hold("one-two", "other " + PLAN, LIMIT)
        run = self.run_check("one", "one-two")
        self.assertEqual((run.returncode, run.stderr, run.stdout),
                         (0, "", "review-turns: one: 4 packet(s)\nreview-turns: one-two: 4 packet(s)\n"), run.stderr)
        self.hold("one", PLAN, LIMIT + 1)
        self.refused_or_cannot(self.run_check("one", "one-two"), 1, "one", "5 packets", "2 slugs are given")

    def test_one_slug_of_a_large_plan_is_refused_when_a_closed_attempt_s_approval_names_its_session(self):
        self.hold("one", PLAN, LIMIT + 1)
        self.assertEqual(self.run_check("one").returncode, 0)  # no other attempt: the session is the slug's own
        self.approval("closed", OTHER)  # a closed attempt: only its approval remains
        self.assertEqual(self.run_check("one").returncode, 0)
        self.approval("closed", SESSION)
        self.refused_or_cannot(self.run_check("one"), 1, "one", "closed", SESSION)
        self.hold("one", PLAN, LIMIT)
        self.assertEqual(self.run_check("one").returncode, 0)  # a small plan signs as today, whatever its approvals say

    def test_what_cannot_be_read_or_judged_is_exit_2_in_one_line(self):
        at = lambda *parts: os.path.join(self.tmp, *parts)
        cases = (
            ("record", lambda: write(at("attempts", "one", RECORD), "{not json"), "one"),
            ("record with no plan", lambda: write(at("attempts", "one", RECORD), "{}"), "one"),
            ("plan", lambda: os.remove(at("plans", PLAN)), PLAN),
            ("validator", lambda: os.remove(at("plans", VALIDATOR)), VALIDATOR),
            ("validator that cannot count", lambda: write(at("plans", VALIDATOR), STUB), "cannot count"),
            ("attempts folder", lambda: os.chmod(self.attempts, 0o111), "attempts"),  # listed: no; its records: read
        )
        for label, break_, word in cases:
            with self.subTest(cannot_read=label):
                self.setUp()
                self.hold("one", PLAN, LIMIT + 1)
                break_()
                self.addCleanup(os.chmod, self.attempts, 0o755)
                self.refused_or_cannot(self.run_check("one"), 2, word)
        self.setUp()
        for session, slug in (("not-a-session", "one"), (SESSION, "../outside"), (SESSION, "a/b"), (SESSION, "")):
            with self.subTest(argument=slug or session):
                self.refused_or_cannot(self.run_check(slug, session=session), 2)

    def test_it_writes_nothing_and_starts_no_process(self):
        self.hold("one", PLAN, LIMIT + 1)
        self.approval("closed", SESSION)
        snap = lambda: {str(path): path.read_bytes() for folder in (self.plans, self.attempts)
                        for path in Path(folder).rglob("*") if path.is_file()}
        before = snap()
        self.run_check("one")
        self.assertEqual(snap(), before)  # no file is added, removed or changed
        for word in ("subprocess", "threading", "os.system", "popen"):  # no process is started, so none is left
            self.assertNotIn(word, Path(CHECK).read_text(encoding="utf-8"))


class Prompt(unittest.TestCase):
    def test_the_first_line_is_the_fixed_line_and_the_prompt_keeps_a_review_s_closing_lines(self):
        raw = Path(PROMPT).read_bytes()
        line, _, rest = raw.partition(b"\n")
        self.assertEqual(line, b"Whole-plan structure review: no packet is judged in this turn.")
        self.assertTrue(line.isascii() and b'"' not in line and b"\\" not in line)  # as a transcript's JSON holds it
        text = rest.decode("utf-8")
        for wanted in ("sections", "map between requirements and packets", "dependency order", "shared paths", "ids",
                       "No packet's steps, paths or oracle are judged in this turn", "VERDICT:", "FINDINGS:"):
            self.assertIn(wanted, text)


if __name__ == "__main__":
    unittest.main()
