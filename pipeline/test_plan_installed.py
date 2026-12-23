"""Specs for checks/plan_installed.py, the gate new_packet.py and approve.sh run before a packet is made or signed:
the plan file a packet names is the newest installed revision of its plan, or nothing happens. STATES, the one table of store states the three specs share, and `checks`, which applies a state to a plans folder, are imported by the other two specs; this one runs the check as a command on a scratch folder and adds the cases that are its own."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plan_rows  # noqa: E402
from test_plans_install import PACKET, standard_plan  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "pipeline", "checks", "plan_installed.py")
INDEX, VALIDATOR = "PLAN-INDEX.md", "validate_plan.py"
OTHER_INDEX, OTHER_VALIDATOR = "INDEX-OTHER.md", "check_plan.py"
REFUSED, INSTALLED = "not installed: ", "installed: "
NONE_INSTALLED, OTHER = "no revision of this plan is installed", "0" * 64  # OTHER: a digest no file has
A, B, C = "PLAN-SF-009-r1-first.md", "PLAN-SF-009-r2-second.md", "PLAN-SF-009-r2-twin.md"
D, E = "PLAN-SF-009-r3-third.md", "PLAN-SF-009-r2-r9-label.md"  # r2: what follows N is a label, not a revision
N9, N10, LONGER, BARE = "PLAN-SF-009-r9-ninth.md", "PLAN-SF-009-r10-tenth.md", "PLAN-SF-0091-r3-other.md", "PLAN-SF-009.md"
REVISION = re.compile(r"(.+?)-r([0-9]+)-")  # a plan file is <plan>-rN-<label>.md
IDENT = re.compile(r"PLAN-SF-[0-9]{3}")  # the plan ids the fixture project's policy admits (admission-policy.json)


def put(folder, name, raw):
    """Write NAME (bytes or text) under FOLDER; its sha256."""
    raw = raw.encode("utf-8") if isinstance(raw, str) else raw
    Path(folder, name).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def table(folder, rows, index=INDEX):
    """Add or replace ROWS [(name, sha256)] in the pin table of FOLDER/INDEX: a row of a name the table already holds takes its place, the other rows stay, a name given twice stays twice; the lines after the table stay."""
    path = Path(folder, index)
    lines = path.read_text(encoding="utf-8").split("\n") if path.exists() else []
    at = lines.index(plan_rows.HEADER) if plan_rows.HEADER in lines else len(lines)
    end = next((i for i in range(at + 2, len(lines)) if not lines[i].strip()), len(lines))
    kept = [] if at == len(lines) else [row for row in plan_rows.pins("\n".join(lines)) if row[0] not in {n for n, _ in rows}]
    path.write_text("\n".join([plan_rows.HEADER, plan_rows.RULE] + ["| `%s` | `%s` |" % row for row in kept + list(rows)]
                              + [""] + lines[end:]), encoding="utf-8")


def plan_text(name):
    """A plan the installed validator passes: the revision of its name and the plan id its name starts with, when the policy admits one (else PLAN-SF-001); the check itself reads bytes only."""
    found = REVISION.match(name)
    ident = IDENT.match(found[1] if found else name)
    return standard_plan(ident[0] if ident else "PLAN-SF-001", "r" + found[2] if found else "r1", [PACKET])


# STATES, the one table of store states the three specs share (PLAN-SF-045, fix-installed-plan-gate). A state is its
# name, the plan files written in order (a name twice: rewritten, a line added), the rows added to the index (a name
# alone: its own row at the file's first digest; a pair: that row) and its checks: the plan name, the sha256 a caller
# passes, the exit the check must give and the words its one line must hold. None is the bytes the file has now,
# (name,) the sha256 that file was first written with, and None among the words the check's own digest.
STATES = (
    ("installed", (A,), (A,), ((A, None, 0, (INSTALLED,)),)),  # a plan with its row and no later revision passes
    ("draft", (B,), (), ((B, None, 1, (REFUSED, NONE_INSTALLED)),)),  # the validator passes it; the index holds no row
    ("older_draft", (A, B), (A,), ((B, None, 1, (REFUSED, A, (A,))), (A, None, 0, (INSTALLED,)))),  # r1 installed, r2 a draft
    ("newer_installed", (A, B), (A, B), ((A, None, 1, (REFUSED, B, (B,))), (B, None, 0, (INSTALLED,)))),
    ("another_digest", (A,), ((A, OTHER),), ((A, None, 1, (REFUSED, OTHER, (A,))),)),  # both digests named
    ("rewritten", (A, A), (A,), ((A, None, 1, (REFUSED, "holds", None)), (A, (A,), 1, (REFUSED, "differ from its row", (A,))))),
    ("missing", (), ((A, OTHER),), ((A, OTHER, 1, (REFUSED, A)),)),  # the line names its own row as the newest installed
    ("twice_two_digests", (A,), (A, (A, OTHER)), ((A, None, 1, (REFUSED, "rows")),)),
    ("twice_one_digest", (A,), (A, A), ((A, None, 1, (REFUSED, "rows")),)),
    ("ten", (N9, N10), (N9, N10), ((N9, None, 1, (REFUSED, N10, (N10,))), (N10, None, 0, (INSTALLED,)))),  # r10 over r9
    ("longer_plan", (A, LONGER), (A, LONGER), ((A, None, 0, (INSTALLED,)), (LONGER, None, 0, (INSTALLED,)))),
    ("other_label", (D, E), (D, E), ((E, None, 1, (REFUSED, D, (D,))), (D, None, 0, (INSTALLED,)))),  # an `r9` in a label is no revision
    ("twins", (B, C), (B, C), ((B, None, 0, (INSTALLED,)), (C, None, 0, (INSTALLED,)))),
    ("bare", (B, BARE), (B, BARE), ((BARE, None, 0, (INSTALLED,)),)),  # no revision part: its own row alone
    ("bare_other_digest", (BARE,), ((BARE, OTHER),), ((BARE, None, 1, (REFUSED, "newest installed revision of this plan is " + BARE, OTHER)),)),  # its own row is named
)


def checks(state, folder, text):
    """Apply STATE to the plans folder FOLDER, as the comment above STATES reads it, and give its checks with every digest concrete."""
    first = {}
    for name in state[1]:
        raw = text(name) + ("rewritten after the install\n" if name in first else "")
        first.setdefault(name, put(folder, name, raw))
    table(folder, [(name, first[name]) if isinstance(name, str) else name for name in state[2]])
    done = []
    for name, sha, code, words in state[3]:
        digest = hashlib.sha256(Path(folder, name).read_bytes()).hexdigest() if sha is None else first[sha[0]] if isinstance(sha, tuple) else sha
        done.append((name, digest, code, [digest if word is None else first[word[0]] if isinstance(word, tuple) else word for word in words]))
    return done


class Judge(unittest.TestCase):
    """The check as a command on a scratch plans folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plan-installed.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.reset()

    def reset(self):
        """A plans folder as a store leaves it: the validator, an index with an empty table and a line after it."""
        self.plans = os.path.join(self.tmp, "plans")
        shutil.rmtree(self.plans, ignore_errors=True)
        os.mkdir(self.plans)
        put(self.plans, VALIDATOR, "PLAN = 'X'\n")
        table(self.plans, [])
        with open(os.path.join(self.plans, INDEX), "a") as handle:
            handle.write("\nInstalled by: a fixture.\n")  # after the blank line that ends the table, as an install leaves it

    def check(self, name, digest, index=INDEX, validator=VALIDATOR, plans=None, script=CHECK):
        return subprocess.run([sys.executable, "-I", "-B", script, "--plans", plans or self.plans, "--index", index,
                               "--validator", validator, "--plan=" + name, "--sha256=" + digest],
                              capture_output=True, text=True, timeout=60)  # a check that blocks on a pipe fails, never hangs

    def test_every_store_state(self):
        for state in STATES:
            with self.subTest(state=state[0]):
                self.reset()
                for name, digest, code, words in checks(state, self.plans, plan_text):
                    run = self.check(name, digest)
                    line = run.stderr if code else run.stdout
                    self.assertEqual((run.returncode, run.stdout if code else run.stderr), (code, ""), run.stderr)
                    self.assertEqual((len(line.splitlines()), line.startswith(REFUSED if code else INSTALLED)), (1, True), line)
                    for word in words:
                        self.assertIn(word, line)

    def test_an_index_it_cannot_read_is_exit_2_with_one_line_and_never_a_pass(self):
        a = put(self.plans, A, plan_text(A))
        table(self.plans, [(A, a)])
        path, real = os.path.join(self.plans, INDEX), os.path.join(self.plans, INDEX + ".real")
        os.rename(path, real)
        for make in (lambda: None, lambda: os.symlink(real, path), lambda: put(self.plans, INDEX, "no table here\n"),
                     lambda: put(self.plans, INDEX, plan_rows.HEADER + "\nno rule line\n"), lambda: os.mkfifo(path)):  # missing, a link, no table, a pipe
            with self.subTest(index=make):
                if os.path.lexists(path):
                    os.remove(path)
                make()
                run = self.check(A, a)
                self.assertEqual((run.returncode, run.stdout, len(run.stderr.splitlines())), (2, "", 1), run.stderr)
                self.assertNotIn("Traceback", run.stderr)

    def test_a_refused_argument_is_exit_2_before_any_file_is_opened(self):
        a = "a" * 64
        for name, digest in (("", a), ("a/b.md", a), ("../a.md", a), ("a/../b.md", a), ("-a.md", a), (A, a.upper()),
                             (A, a[:-1]), (A, a + "0"), (A, "plan")):
            with self.subTest(name=name, digest=digest):
                run = self.check(name, digest, plans=os.path.join(self.tmp, "no-such-folder"))
                self.assertEqual((run.returncode, len(run.stderr.splitlines()), "Traceback" in run.stderr), (2, 1, False),
                                 run.stderr)
                self.assertTrue("--plan" in run.stderr or "--sha256" in run.stderr, run.stderr)  # the argument, not the index

    def test_other_names_are_judged_by_their_own_index_and_validator(self):
        a, b = put(self.plans, A, plan_text(A)), put(self.plans, B, plan_text(B))
        v = put(self.plans, OTHER_VALIDATOR, "PLAN = 'X'\n")
        table(self.plans, [(A, OTHER), (B, OTHER)])  # PLAN-INDEX.md, beside them: contrary rows
        table(self.plans, [(A, a), (OTHER_VALIDATOR, v)], index=OTHER_INDEX)
        other = dict(index=OTHER_INDEX, validator=OTHER_VALIDATOR)
        run = self.check(A, a, **other)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, INSTALLED + A + "\n", ""))
        run = self.check(B, b, **other)  # a draft: INDEX-OTHER.md holds no row of it, and the line names r1
        self.assertEqual((run.returncode, run.stdout), (1, ""), run.stderr)
        for word in (REFUSED + B, A, a):
            self.assertIn(word, run.stderr)
        run = self.check(OTHER_VALIDATOR, v, **other)  # a plan named as the validator
        self.assertEqual((run.returncode, run.stdout, len(run.stderr.splitlines())), (1, "", 1), run.stderr)
        self.assertIn(REFUSED + OTHER_VALIDATOR + " is the validator", run.stderr)

    def test_a_control_character_is_never_printed(self):
        run = self.check("a\x1bb.md", OTHER)
        self.assertEqual((run.returncode, "\x1b" in run.stderr, len(run.stderr.splitlines())), (1, False, 1), run.stderr)
        table(self.plans, [("PLAN-X-r1-a\x07b.md", OTHER)])
        run = self.check("PLAN-X-r1-draft.md", OTHER)  # the line ends with that row, the newest installed revision
        self.assertEqual((run.returncode, "\x07" in run.stderr, "a\\u0007b.md" in run.stderr), (1, False, True), run.stderr)

    def test_it_writes_nothing_and_starts_no_process(self):
        a = put(self.plans, A, plan_text(A))
        table(self.plans, [(A, OTHER)])
        snap = lambda: {name: Path(self.plans, name).read_bytes() for name in os.listdir(self.plans)}
        before = snap()
        self.check(A, OTHER)
        self.check(A, a)
        self.assertEqual(snap(), before)  # no file is added, removed or changed
        for word in ("subprocess", "threading", "os.system", "popen"):  # no process is started, so none is left
            self.assertNotIn(word, Path(CHECK).read_text(encoding="utf-8"))

    def test_without_plan_rows_beside_the_checks_folder_it_refuses_in_one_line(self):
        a = put(self.plans, A, plan_text(A))
        table(self.plans, [(A, a)])
        lone = os.path.join(self.tmp, "tool", "pipeline", "checks")
        os.makedirs(lone)
        shutil.copy(CHECK, lone)
        run = self.check(A, a, script=os.path.join(lone, "plan_installed.py"))
        self.assertEqual((run.returncode, run.stdout, len(run.stderr.splitlines())), (2, "", 1), run.stderr)
        self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
