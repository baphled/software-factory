"""Specs for checks/review_weighs.py, the gate approve.sh runs after review_turns.py and before its first signature:
a plan review weighs each path of its scope in a WEAKENS/STRENGTHENS: section, or nothing is signed. Nothing reaches a real store."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_plans_install import VERDICT, session_id, standard_plan, write_session  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "pipeline", "checks", "review_weighs.py")
SPEC = importlib.util.spec_from_file_location("review_weighs", CHECK)
weigh = importlib.util.module_from_spec(SPEC)  # executed by the two cases that judge in this process
HEADER = "WEAKENS/STRENGTHENS:"
REFUSED, CANNOT = "review-weighs refused: ", "review-weighs cannot judge: "
NO_SECTION = REFUSED + "the review holds no " + HEADER + " section"
NO_REASON = "a weakening with no stated reason blocks the verdict"
SIX = ("pipeline/stage_note.sh", "pipeline/test_stage_note.py", "templates/evidence/RECORDS.md", "stages/00-plan-approval.md", "stages/05-attest.md", "pipeline/test_profile_home.py")  # the reviewed packet's paths
# An abridged excerpt of the review that accepted a packet removing the only sign of a missing stage writer: what it says of stage_note.sh, then its two verdict lines. It weighs nothing.
STAGE_WRITER_REVIEW = """Packet TF1 (the stage writer findings and the profile test helper) can go ahead: I found nothing at P2 or above, and three wording points at P3 that do not block.
   - In `stage_note.sh`: how `STAGE_NOTE_PY` is set, the `-n ${STAGE_NOTE_PY:-}` test and `|| true`.
VERDICT: ACCEPT
FINDINGS: [{"id":"TF1-01","packet":"TF1","severity":"P3","status":"open"}, {"id":"TF1-02","packet":"TF1","severity":"P3","status":"open"}, {"id":"TF1-03","packet":"TF1","severity":"P3","status":"open"}]
"""
write = lambda path, text: Path(path).write_text(text, encoding="utf-8")  # noqa: E731
section = lambda *items: HEADER + "\n" + "".join("- %s\n" % item for item in items)  # noqa: E731 the header, then each item


def plan(*paths, created="2026-12-26"):
    """A plan created CREATED whose packet's json block, wrapped as a plan's is, allows PATHS (none: no block)."""
    block = '```json\n{"allowed_paths": [%s],\n  "protected_paths": []}\n```\n' % ", ".join('"%s"' % path for path in paths)
    return standard_plan("PLAN-SF-001", "r1", [("WM1", "The packet", "none", block if paths else "No block.")]).replace(
        "created: 2026-01-02", "created: " + created)  # standard_plan's date is before the cut


def judged(text, paths, plans):
    """`judge(text, paths, plans)`'s line, or the message of the Refused or Cannot it raises."""
    try:
        return weigh.judge(text, paths, plans)
    except (weigh.Refused, weigh.Cannot) as error:
        return str(error)


class Weigh(unittest.TestCase):
    """The check as a command on a scratch folder of plans, records and text files, and a scratch Pi store."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="review-weighs.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.at = lambda *parts: os.path.join(self.tmp, *parts)
        self.store, self.review = self.at("pi-sessions"), self.at("review.txt")  # never a real store

    def hold(self, slug, *paths):
        """The plan `<slug>.md` (plan()) and the record `<slug>.json` (its `allowed_paths` PATHS; none: no key); their paths."""
        write(self.at(slug + ".md"), plan(*paths))
        write(self.at(slug + ".json"), json.dumps({"packet_id": "PLAN-SF-001/WM1", **({"allowed_paths": list(paths)} if paths else {})}))
        return self.at(slug + ".md"), self.at(slug + ".json")

    def check(self, code, *argv, lines=()):
        """The check on ARGV: exit CODE and one line holding each of LINES (a pass or the cut on stdout; a fault on stderr with stdout empty), never a traceback; the scratch Pi store, and no FACTORY_ variable of this process."""
        run = subprocess.run([sys.executable, "-I", "-B", CHECK, *argv], capture_output=True, text=True, check=False, env=dict(
            {key: value for key, value in os.environ.items() if not key.startswith("FACTORY_")}, FACTORY_SESSION_STORE_PI=self.store))
        out = run.stdout if code == 0 else run.stderr
        self.assertEqual((run.returncode, run.stdout == "", run.stderr == ""), (code, code != 0, code == 0), out)
        self.assertTrue(out.startswith("review-weighs") and out.count("\n") == 1 and "Traceback" not in out, out)
        for line in lines:
            self.assertIn(line, out)

    def test_the_review_that_accepted_the_stage_writer_guard_is_refused(self):
        """The stored review holds no section: refused; `reason: none` on the guard: refused; the guard's path not weighed: it is named; the plan dated the day before the cut: the cut line, and the missing text file is not opened."""
        planfile, record = self.hold("writer", *SIX)
        guard = "pipeline/stage_note.sh: weakens: a missing writer prints nothing; checked: stage_end at the base; reason: none"
        rest = ["%s: neither: a page or a spec; checked: read" % path for path in SIX[1:]]
        for text, line in ((STAGE_WRITER_REVIEW, NO_SECTION), (section(guard, *rest), REFUSED + "pipeline/stage_note.sh: " + NO_REASON),
                           (section(*rest), REFUSED + "pipeline/stage_note.sh: it is not weighed")):
            with self.subTest(line=line):
                write(self.review, text)
                self.check(1, "--plan", planfile, "--packet", record, "--text", self.review, lines=[line])
        write(planfile, plan(*SIX, created="2026-12-25"))
        self.check(0, "--plan", planfile, "--text", self.at("absent.txt"), lines=["review-weighs: every plan was created before the cut of 2026-12-26: nothing else is read"])

    def test_judge_names_each_fault_in_order(self):
        """`judge` on a scope of a.py and b.py and a plan after the cut: no section first; then the items from the top, each at its first fault (unreadable, outside the scope, weighed twice, an unknown word, an empty `checked:`, a weakening with no reason), so the upper of two faulty items is named; then the first path not weighed."""
        SPEC.loader.exec_module(weigh)
        neither = "a.py: neither: a fixture path; checked: read"
        rows = (  # (the fault, the items, the line after `review-weighs refused: `)
            ("unreadable, before the scope", ("c.py",), "c.py: the item is unreadable"),
            ("unreadable: no word", ("a.py: : what; checked: read",), "a.py: the item is unreadable"),
            ("outside the scope, before the word", ("c.py: maybe: what; checked: read",), "c.py: it is outside the scope"),
            ("weighed twice, before the word", (neither, "a.py: maybe: what; checked: read"), "a.py: it is weighed twice"),
            ("unknown word", ("a.py: maybe: what; checked: read",), "a.py: maybe is no known word"),
            ("empty checked:", ("a.py: neither: what; checked:",), "a.py: its checked: part is empty"),
            ("weakens with no reason", ("a.py: weakens: what; checked: read",), "a.py: " + NO_REASON),
            ("both with no reason", ("a.py: both: what; checked: read",), "a.py: " + NO_REASON),
            ("reason: none on strengthens", ("a.py: strengthens: what; checked: read; reason: none",), "a.py: " + NO_REASON),
            ("two faulty items: the upper one's", ("a.py: maybe: w; checked: r", "c.py: neither: w; checked: r"), "a.py: maybe is no known word"),
            ("not weighed", (neither,), "b.py: it is not weighed"),
        )
        for fault, items, line in rows:
            with self.subTest(fault=fault):
                self.assertEqual(judged(section(*items), ["a.py", "b.py"], [plan()]), REFUSED + line)
        self.assertEqual(judged(STAGE_WRITER_REVIEW, list(SIX), [plan(*SIX)]), NO_SECTION)
        good = section("`a.py`: neither: what: with: colons; checked: read", "b.py: strengthens: good; checked: read; reason: the plan says why")
        self.assertEqual(judged(good, ["a.py", "b.py"], [plan()]), "review-weighs: 2 path(s) weighed")  # a backticked path; colons in the what
        self.assertEqual(judged(good.replace("\n- b.py", "\n\n- b.py"), ["a.py", "b.py"], [plan()]), REFUSED + "b.py: it is not weighed")  # a blank line ends it
        self.assertEqual(judged(HEADER + "\n", [], [plan()]), "review-weighs: 0 path(s) weighed")  # an empty scope: the header alone
        self.assertEqual(judged(good, ["a.py", "b.py"], [plan(created="2026-12-25"), plan()]), "review-weighs: 2 path(s) weighed")  # mixed dates

    def test_two_records_are_weighed_as_their_union(self):
        """Two records sharing a path: the scope is their union, a shared path once; one record's paths alone leave the other's path named; a record with no `allowed_paths` adds none; an empty `--path` asks for the header alone; `scope` reads a plan's blocks (none: none)."""
        one, first = self.hold("one", "a.py", "shared.py")
        two, second = self.hold("two", "b.py", "shared.py")
        both = ("--plan", one, "--plan", two, "--packet", first, "--packet", second)
        for scope, paths, code, line in (("the union", ("a.py", "shared.py", "b.py"), 0, "review-weighs: 3 path(s) weighed"),
                                         ("one record's paths", ("a.py", "shared.py"), 1, REFUSED + "b.py: it is not weighed")):
            with self.subTest(scope=scope):
                write(self.review, section(*["%s: neither: a fixture path; checked: read" % path for path in paths]))
                self.check(code, *both, "--text", self.review, lines=[line])
        write(second, '{"packet_id": "PLAN-SF-001/WM2"}')  # no allowed_paths: adds none
        self.check(0, *both, "--text", self.review, lines=["review-weighs: 2 path(s) weighed"])
        write(self.review, HEADER + "\n")
        self.check(0, "--plan", one, "--path", "--text", self.review, lines=["review-weighs: 0 path(s) weighed"])
        SPEC.loader.exec_module(weigh)
        self.assertEqual((weigh.scope(plan(*SIX)), weigh.scope(plan())), (list(SIX), []))

    def test_the_command_exits_2_when_it_cannot_judge(self):
        """Exit 2, one line: no --plan; no `created:`; a text file missing; a session id no store holds or of no known shape; --packet with --path. The check starts no thread or process."""
        good, record = self.hold("good", "a.py")
        write(self.review, HEADER + "\n")
        write(self.at("no-date.md"), plan("a.py").replace("created: 2026-12-26\n", ""))
        text = ("--text", self.review)
        rows = (  # (why it cannot judge, the arguments). A created: that is no date, a record no JSON and the source count are the second packet's
            ("no --plan", text),
            ("no created:", ("--plan", self.at("no-date.md"), *text)),
            ("text file missing", ("--plan", good, "--text", self.at("absent.txt"))),
            ("session no store holds", ("--plan", good, "--session", session_id(3))),
            ("not a session", ("--plan", good, "--session", "not-a-session")),
            ("--packet with --path", ("--plan", good, "--packet", record, "--path", "a.py", *text)),
        )
        for why, argv in rows:
            with self.subTest(cannot_judge=why):
                self.check(2, *argv, lines=[CANNOT])
        for word in ("subprocess", "threading", "os.system", "popen"):  # no thread exists, no process is started
            self.assertNotIn(word, Path(CHECK).read_text(encoding="utf-8"))

    def test_the_last_or_the_newest_message_is_read(self):
        """--session reads the last assistant message; --newest the newest holding the header, past a later reply without it and an older one that would be refused; no reply holding it: --newest is refused; an id no store holds: exit 2."""
        good, _ = self.hold("good", "a.py")
        fresh = section("a.py: neither: a fixture path; checked: read") + VERDICT
        stale = section("b.py: neither: a stale reply; checked: read") + VERDICT
        write_session(self.store, session_id(1), "plan-reviewer", ["review"], [stale, fresh, VERDICT])
        write_session(self.store, session_id(2), "plan-reviewer", ["review"], [VERDICT, VERDICT])
        args = ("--plan", good, "--path", "a.py")
        self.check(0, *args, "--newest", session_id(1), lines=["review-weighs: 1 path(s) weighed"])
        self.check(1, *args, "--session", session_id(1), lines=[NO_SECTION])
        self.check(1, *args, "--newest", session_id(2), lines=[REFUSED + "no assistant message holds the " + HEADER + " header"])
        self.check(2, *args, "--newest", session_id(3), lines=[CANNOT])


class Files(unittest.TestCase):
    """The two reviewer files and the template the check only reads: each tells the section's form."""

    def test_the_reviewers_and_the_template_tell_the_form_and_the_severity(self):
        """Each file names the header, the literal form of an item and the severity (P1) of a weakening with no
        reason; the template keeps its first line and its findings table last, and the three kept-out words stay out."""
        files = {name: Path(ROOT, "templates", *parts).read_text(encoding="utf-8") for name, parts in (
            ("factory-reviewer.md", ("pi", "agents", "factory-reviewer.md")),
            ("factory-plan-reviewer.md", ("pi", "agents", "factory-plan-reviewer.md")),
            ("PLAN-REVIEW-TEMPLATE.md", ("evidence", "PLAN-REVIEW-TEMPLATE.md")))}
        form = "- <path>: <word>: <what>; checked: <the code read or command run>[; reason: <the plan's stated reason>]"
        for name, text in files.items():
            with self.subTest(file=name):
                for wanted in (HEADER, form, "(P1)"):
                    self.assertIn(wanted, text)
        template = files["PLAN-REVIEW-TEMPLATE.md"].rstrip("\n").split("\n")
        self.assertEqual((template[0], template[-1].startswith("| "), "| Finding |" in "\n".join(template[-4:])), (
            "verdict: ACCEPT or REVISE", True, True))
        self.assertEqual([word for word in ("APPROVE", "REQUEST-CHANGES", "blocker") if word in "\n".join(template)], [])


if __name__ == "__main__":
    unittest.main()
