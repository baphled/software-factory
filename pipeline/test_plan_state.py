"""Specs for plan_state.py, the plan state rule (the plan state rule packet, decisions 1 to 5): one entry per
plan file, in name order, each with a word of PLAN_STATES and its line; in force only where the installed check
returns; every saved review holding the file's sha256 weighed; a fault is `unknown: <why>`, never an exception;
nothing written, nothing started, nothing stored. Every case builds its own scratch folders with `put` and
`table`, and reads no live store."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plan_rows  # noqa: E402
import profile  # noqa: E402
from test_plan_installed import A, B, C, D, INDEX, OTHER, VALIDATOR, plan_text, put, table  # noqa: E402
from test_plans_install import PACKET, Project, git_env, standard_plan  # noqa: E402

REVIEW_TAIL = "jobs/j1/r1-whole-plan-review.out"
OTHER_PLAN = "PLAN-SF-010-r1-second-plan.md"
HERE = os.path.dirname(os.path.abspath(__file__))
X, Y, X2 = ("PLAN-SF-00%d-r%d-feature-%s.md" % item for item in ((1, 1, "x"), (2, 1, "y"), (1, 2, "x")))
TWO = standard_plan("PLAN-SF-001", "r1", [("WM%d" % n, "Packet %d" % n, "none", PACKET[3]) for n in (1, 2)])


def answer(plans, jobs, index=INDEX, validator=VALIDATOR):
    """plan_state.answer on the scratch folders; imported here, so the base, with no module, reads red."""
    import plan_state
    return plan_state.answer(plans, index, validator, jobs)


def states(plans, jobs, index=INDEX, validator=VALIDATOR):
    """The answer mapped file to line."""
    return {item["file"]: item["line"] for item in answer(plans, jobs, index, validator)["plans"]}


def review(job, name, digest, verdict="ACCEPT"):
    """A saved review in JOB, making the job folder: the digest in a sentence, the VERDICT and FINDINGS pair, then
    the next: line."""
    os.makedirs(job, exist_ok=True)
    lines = ["I quoted the given digest in full, `%s`, and did not hash the file myself.\n" % digest,
             "VERDICT: %s\n" % verdict, "FINDINGS: []\n",
             "next: session 01a2aad0 ran in /tmp; pass --slug SLUG to save it with a delivery\n"]
    Path(job, name).write_text("".join(lines), encoding="utf-8")


class Scratch(unittest.TestCase):
    """A plans folder as a store leaves it, and a jobs folder beside it, in a temporary folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plan-state.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plans = os.path.join(self.tmp, "plans")
        self.jobs = os.path.join(self.tmp, "jobs")
        os.mkdir(self.plans)
        os.mkdir(self.jobs)
        put(self.plans, VALIDATOR, "PLAN = 'X'\n")
        table(self.plans, [])
        with open(os.path.join(self.plans, INDEX), "a") as handle:
            handle.write("\nInstalled by: a fixture.\n")  # after the blank line that ends the table

    def test_a_candidate_with_an_accepting_review_reads_reviewed_waiting_for_signing(self):
        a = put(self.plans, A, plan_text(A))
        review(os.path.join(self.jobs, "j1"), "r1-whole-plan-review.out", a)
        self.assertEqual(states(self.plans, self.jobs), {A: "reviewed, waiting for signing: " + REVIEW_TAIL})

    def test_b_a_pinned_r1_with_a_newer_unpinned_r2_reads_r1_in_force(self):
        a, b, c = put(self.plans, A, plan_text(A)), put(self.plans, B, plan_text(B)), put(self.plans, C, plan_text(C))
        table(self.plans, [(A, a)])
        review(os.path.join(self.jobs, "j1"), "r1-whole-plan-review.out", b)
        lines = states(self.plans, self.jobs)  # two unpinned revisions above A at one number: the first name is named
        self.assertEqual(lines[A], "installed and in force; newer: %s reviewed, waiting for signing: %s" % (B, REVIEW_TAIL))
        self.assertEqual(lines[B], "reviewed, waiting for signing: " + REVIEW_TAIL)
        import plan_state
        spec = importlib.util.spec_from_file_location("plan_installed_spec_b", plan_state.CHECK)
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        for name, digest in ((A, a), (B, b), (C, c)):
            try:
                check.check(self.plans, INDEX, VALIDATOR, name, digest)
                judged = True
            except ValueError:
                judged = False
            self.assertEqual("installed and in force" in lines[name], judged, name)

    def test_c_two_pinned_revisions_read_the_older_superseded_and_the_newer_in_force(self):
        a, b, c = put(self.plans, A, plan_text(A)), put(self.plans, B, plan_text(B)), put(self.plans, C, plan_text(C))
        table(self.plans, [(A, a), (B, b)])
        self.assertEqual(states(self.plans, self.jobs),
                         {A: "superseded by " + B, B: "installed and in force", C: "waiting for review"})
        table(self.plans, [(A, a), (B, b), (C, c)])  # two pinned at one number: the first name in sorted order
        self.assertEqual(states(self.plans, self.jobs)[A], "superseded by " + B)

    def test_d_an_unpinned_older_revision_reads_superseded(self):
        c = put(self.plans, C, plan_text(C))
        put(self.plans, B, plan_text(B))
        put(self.plans, A, plan_text(A))
        self.assertEqual(states(self.plans, self.jobs)[A], "superseded by " + B)  # one number, none pinned: first name
        table(self.plans, [(C, c)])  # one number: a pinned file before an unpinned one; A itself has no pin row
        self.assertEqual(states(self.plans, self.jobs)[A], "superseded by " + C)
        d = put(self.plans, D, plan_text(D))
        lines = states(self.plans, self.jobs)
        self.assertEqual([lines[n] for n in (A, D)], ["superseded by " + D, "waiting for review"])  # both unpinned
        table(self.plans, [(D, d)])  # the newest revision pinned, A unpinned beside it: a state, never an exception
        self.assertEqual(states(self.plans, self.jobs)[A], "superseded by " + D)
        os.remove(os.path.join(self.plans, D))  # pinned, absent from the folder: the pin table alone decides
        self.assertEqual(states(self.plans, self.jobs)[A], "superseded by " + D)

    def test_e_every_review_of_the_bytes_is_weighed(self):
        a = put(self.plans, A, plan_text(A))
        job = os.path.join(self.jobs, "j1")
        review(job, "another-plan-review.out", OTHER)
        review(job, "no-such-bytes-review.out", "b" * 64)
        sentence = ("End your reply with exactly two plain lines, never in a code block: `VERDICT: ACCEPT` or "
                    "`VERDICT: REVISE`, then `FINDINGS:` and the list on the same line\n")
        Path(job, "r1-whole-plan-review-prompt.md").write_text(  # a prompt: the pair in a sentence, a FINDINGS line after
            "The digest `%s`.\n%sFINDINGS: each finding names its id, packet and severity.\n" % (a, sentence))
        Path(job, "r1-bare-review.txt").write_text(a + "\n")
        self.assertEqual(states(self.plans, self.jobs), {A: "waiting for review"})
        review(job, "r1-whole-plan-review.out", a)
        review(job, "r1-packet-one-review.out", a, verdict="REVISE")
        self.assertEqual(states(self.plans, self.jobs)[A],
                         "unknown: a review asks for a revision: jobs/j1/r1-packet-one-review.out")
        review(job, "plan-review-r9.md", a)
        review(job, "plan-review-r10.md", a, verdict="REVISE")
        self.assertEqual(states(self.plans, self.jobs)[A],
                         "unknown: a review asks for a revision: jobs/j1/plan-review-r10.md")  # the first such

    def test_f_a_broken_pin_row_or_a_missing_index_makes_every_file_unknown(self):
        put(self.plans, A, plan_text(A))
        put(self.plans, B, plan_text(B))
        for label, act in (("broken row", lambda: put(self.plans, INDEX, plan_rows.HEADER + "\n" + plan_rows.RULE
                                                      + "\n| `%s` | `sh\u00f6rt` |\n" % A)),
                           ("missing", lambda: os.remove(os.path.join(self.plans, INDEX)))):
            with self.subTest(index=label):
                act()
                lines = states(self.plans, self.jobs)
                self.assertEqual(sorted(lines), [A, B])
                self.assertEqual(set(lines.values()), {lines[A]})  # one shared why
                self.assertTrue(lines[A].startswith("unknown: ") and "\u00f6" not in lines[A])  # the why passes `shown`

    def test_g_a_wrong_or_doubled_pin_row_reads_unknown_not_installed(self):
        a = put(self.plans, A, plan_text(A))
        table(self.plans, [(A, OTHER)])
        self.assertTrue(states(self.plans, self.jobs)[A].startswith("unknown: not installed: "))
        table(self.plans, [(A, a), (A, a)])
        self.assertTrue(states(self.plans, self.jobs)[A].startswith("unknown: not installed: "))

    def test_h_hostile_inputs_give_a_state(self):
        a = put(self.plans, A, b"\xff\xfe")
        pipe = "PLAN-ZZ-r1-a-pipe.md"  # a pipe under a plan name of its own
        os.mkfifo(os.path.join(self.plans, pipe))
        lines = states(self.plans, self.jobs)
        self.assertEqual(lines[A], "waiting for review")  # the bytes are hashed, never decoded
        self.assertEqual(lines[pipe], "unknown: not a regular file")  # never opened: no block
        pair, head = b"VERDICT: ACCEPT\nFINDINGS: []\n", (a + "\n").encode("utf-8")
        job = Path(self.jobs, "j1")
        job.mkdir()
        job.joinpath("r1-huge-review.out").write_bytes(head + b"x" * (3000000 - len(head) - len(pair) - 1)
                                                       + b"\n" + pair)  # the pair sits past the cap
        self.assertEqual(states(self.plans, self.jobs)[A], "waiting for review")  # a verdict past the cap is none
        job.joinpath("r1-binary-review.out").write_bytes(head + pair + b"\xff\xfe")
        self.assertEqual(states(self.plans, self.jobs)[A],
                         "reviewed, waiting for signing: jobs/j1/r1-binary-review.out")  # non-UTF-8: no raise

    def test_i_missing_empty_or_unreadable_folders(self):
        os.mkdir(os.path.join(self.tmp, "empty"))
        self.assertEqual([states(os.path.join(self.tmp, n), self.jobs) for n in ("empty", "gone")], [{}, {}])
        a = put(self.plans, A, plan_text(A))
        shutil.rmtree(self.jobs)
        self.assertEqual(states(self.plans, self.jobs), {A: "waiting for review"})  # no jobs folder: no reviews
        os.mkdir(self.jobs)
        Path(self.jobs, "a-file").write_text("no folder\n")
        review(os.path.join(self.tmp, "real-jobs"), "r1-whole-plan-review.out", a)
        os.symlink(os.path.join(self.tmp, "real-jobs"), os.path.join(self.jobs, "a-link"))
        self.assertEqual(states(self.plans, self.jobs), {A: "waiting for review"})  # a file and a link: skipped
        review(os.path.join(self.jobs, "j1"), "r1-whole-plan-review.out", a)
        os.chmod(os.path.join(self.jobs, "j1"), 0)
        if os.getuid() == 0:  # root reads a mode-0 folder, so nothing is skipped and the review counts
            self.assertEqual(states(self.plans, self.jobs)[A], "reviewed, waiting for signing: " + REVIEW_TAIL)
        else:
            self.assertTrue(states(self.plans, self.jobs)[A].startswith("unknown"))

    def test_j_writes_nothing_starts_nothing_and_repeats(self):
        a = put(self.plans, A, plan_text(A))
        table(self.plans, [(A, a)])
        review(os.path.join(self.jobs, "j1"), "r1-whole-plan-review.out", a)

        def snap():
            """Every file under the temporary folder, its bytes and its mtime."""
            return {os.path.join(base, name): (Path(base, name).read_bytes(),
                                               os.lstat(os.path.join(base, name)).st_mtime_ns)
                    for base, dirs, names in os.walk(self.tmp) for name in names}
        before = snap()
        with mock.patch("subprocess.Popen", side_effect=AssertionError("the rule starts a process")):
            first, second = answer(self.plans, self.jobs), answer(self.plans, self.jobs)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(snap(), before)

    def test_k_jobs_of_and_of(self):
        import plan_state
        home = os.path.join(self.tmp, "home")
        a = put(self.plans, A, plan_text(A))
        put(self.plans, OTHER_PLAN, plan_text(OTHER_PLAN))  # a second plan, no review: its own entry
        review(os.path.join(home, "jobs", "j1"), "r1-whole-plan-review.out", a)  # the home's jobs hold the review
        evidence = {"root": self.tmp, "vault": self.tmp, "tree": "", "plans": "plans", "plan_index": INDEX,
                    "plan_validator": VALIDATOR, "jobs": "never-read"}
        values = {"evidence": evidence}
        with mock.patch.dict(os.environ, {"FACTORY_PLAN_HOME": home, "HOME": self.tmp}):
            self.assertEqual(plan_state.jobs_of(values), os.path.join(home, "jobs"))
            for unset in ("", None):  # empty or removed: the profile's root, `~` expanded, plus the literal `jobs`
                if unset is None:
                    del os.environ["FACTORY_PLAN_HOME"]
                else:
                    os.environ["FACTORY_PLAN_HOME"] = unset
                self.assertEqual(plan_state.jobs_of({"evidence": dict(evidence, root="~/store")}),
                                 os.path.join(self.tmp, "store", "jobs"))
            os.environ["FACTORY_PLAN_HOME"] = home

            def snap():
                """Every file under the temporary folder, its bytes and its mtime."""
                return {os.path.join(base, name): (Path(base, name).read_bytes(),
                                                   os.lstat(os.path.join(base, name)).st_mtime_ns)
                        for base, dirs, names in os.walk(self.tmp) for name in names}
            before = snap()
            with mock.patch("subprocess.Popen", side_effect=AssertionError("the rule starts a process")):
                got = plan_state.of(values)
            self.assertEqual(snap(), before)  # no file written, none touched
            self.assertEqual(got, plan_state.answer(self.plans, INDEX, VALIDATOR, os.path.join(home, "jobs")))
            self.assertEqual([(item["file"], item["line"]) for item in got["plans"]],
                             [(A, "reviewed, waiting for signing: " + REVIEW_TAIL), (OTHER_PLAN, "waiting for review")])
            self.assertEqual(states(self.plans, self.jobs)[A], "waiting for review")  # root + jobs would read this
            os.environ["FACTORY_PLAN_HOME"] = os.path.join(self.tmp, "no-such-home")
            self.assertEqual({item["line"] for item in plan_state.of(values)["plans"]}, {"waiting for review"})

    def test_l_a_check_that_cannot_load(self):
        put(self.plans, A, plan_text(A))
        import plan_state
        with mock.patch.object(plan_state, "CHECK", os.path.join(self.tmp, "no-such-check.py")):
            lines = states(self.plans, self.jobs)
        self.assertEqual(sorted(lines), [A])
        self.assertTrue(lines[A].startswith("unknown"))


class Counts(unittest.TestCase):
    """`of` on an installed project (the installer's own run): X holds two packets, WM1 and WM2."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        patch = mock.patch.dict(os.environ, {"FACTORY_PLAN_HOME": self.project.tmp})
        patch.start()
        self.addCleanup(patch.stop)
        self.install(X, TWO)

    def install(self, name, text):
        run = self.project.install(self.project.source(name, text))
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)

    def values(self):
        return profile.load(self.project.worktree, self.project.home).values

    def lines(self):
        """{file: line} of `of`."""
        import plan_state
        return {item["file"]: item["line"] for item in plan_state.of(self.values())["plans"]}

    def attempts(self):
        evidence = self.values()["evidence"]
        return os.path.join(self.project.tmp, evidence["tree"], evidence["attempts"])

    def deliver(self, ident):
        """An attempt at state 3 for X's packet IDENT."""
        folder = os.path.join(self.attempts(), "a-" + ident.lower())
        os.makedirs(folder)
        Path(folder, "packet.json").write_text(json.dumps({"packet_id": "PLAN-SF-001/" + ident}))
        Path(folder, "delivery.json").write_text("{}\n")

    def job(self, ident, title):
        """A landed job whose first line is TITLE, naming X's packet IDENT."""
        folder = os.path.join(self.project.tmp, "jobs", "j-" + ident.lower())
        os.makedirs(folder)
        Path(folder, "decide.md").write_text("# %s PLAN-SF-001 packet %s\n" % (title, ident))
        Path(folder, "landed.md").write_text("# Landed\n")

    def run_tool(self, tool, *args):
        env = git_env(self.project.user_home)
        env.update(FACTORY_HOME=self.project.home, FACTORY_PLAN_HOME=self.project.tmp)
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        argv = [sys.executable, "-I", os.path.join(HERE, tool), "--worktree", self.project.worktree, *args]
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)

    def test_a_plan_with_every_packet_landed_reads_done(self):
        import plan_state
        self.deliver("WM1")
        self.job("WM2", "chore: landed")
        got = plan_state.of(self.values())["plans"]
        self.assertEqual([(i["state"], i["line"]) for i in got], [("done", "done: 2 landed, 0 archived of 2")])
        self.assertEqual([(i["landed"], i["archived"], i["total"]) for i in got], [(2, 0, 2)])

    def test_b_one_landed_and_one_archived_reads_done_with_both_counts(self):
        self.deliver("WM1")
        self.job("WM2", "chore-archive: archived")
        self.assertEqual(self.lines(), {X: "done: 1 landed, 1 archived of 2"})

    def test_c_one_open_packet_keeps_the_plan_in_force_with_its_counts(self):
        import plan_state
        self.deliver("WM1")
        got = plan_state.of(self.values())["plans"][0]
        self.assertEqual((got["state"], got["line"]),
                         ("installed and in force", "installed and in force; 1 landed, 0 archived of 2"))
        self.assertEqual(self.lines(), {X: "installed and in force; 1 landed, 0 archived of 2"})

    def test_d_no_attempts_folder_reads_zero_counts(self):
        self.assertFalse(os.path.exists(self.attempts()))
        self.assertEqual(self.lines(), {X: "installed and in force; 0 landed, 0 archived of 2"})

    def test_e_a_file_in_place_of_the_attempts_folder_reads_counts_unknown_and_both_commands_exit_0(self):
        os.makedirs(os.path.dirname(self.attempts()))
        Path(self.attempts()).write_text("no folder\n")
        self.assertRegex(self.lines()[X], r"^installed and in force; counts unknown: Unreadable: .*attempts")
        for tool in ("plan_list.py", "plan_rows.py"):
            run = self.run_tool(tool)
            self.assertEqual((run.returncode, run.stderr), (0, ""), tool)
            self.assertIn("counts unknown: ", run.stdout)

    def test_f_a_newer_unpinned_revision_names_itself_after_the_counts_and_after_done(self):
        put(self.project.plans_dir(), X2, standard_plan("PLAN-SF-001", "r2", [PACKET]))
        wanted = "; newer: %s waiting for review" % X2
        self.assertEqual(self.lines()[X], "installed and in force; 0 landed, 0 archived of 2" + wanted)
        self.deliver("WM1")
        self.job("WM2", "chore: landed")
        self.assertEqual(self.lines()[X], "done: 2 landed, 0 archived of 2" + wanted)

    def test_g_plan_states_holds_done_and_importing_plan_state_loads_no_next_packet(self):
        import plan_state
        self.assertIn("done", plan_state.PLAN_STATES)
        code = "import sys; sys.path.insert(0, %r); import plan_state; print('next_packet' in sys.modules)" % HERE
        run = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual((run.returncode, run.stdout.strip()), (0, "False"), run.stderr)

    def test_h_any_exception_of_packet_states_reads_counts_unknown_and_the_bytecode_flag_is_held_then_restored(self):
        import next_packet
        import plan_state
        put(self.project.plans_dir(), X2, standard_plan("PLAN-SF-001", "r2", [PACKET]))
        for before in (False, True):
            seen = []

            def raises(*args):
                seen.append(sys.dont_write_bytecode)
                raise TypeError("a b\u00fcg")
            with self.subTest(before=before), mock.patch.object(next_packet, "packet_states", raises), \
                    mock.patch.object(sys, "dont_write_bytecode", before):
                got = self.lines()
                self.assertEqual((seen, sys.dont_write_bytecode), ([True], before))
            self.assertEqual(got[X], "installed and in force; counts unknown: TypeError: a b\\u00fcg; newer: "
                             + X2 + " waiting for review")
            self.assertEqual(got[X2], "waiting for review")  # a waiting file never reads in force or unknown

    def test_i_an_unavailable_dependency_changes_no_file_starts_nothing_and_reads_the_same_twice(self):
        import next_packet
        import plan_state

        def snap():
            return {os.path.join(base, name): Path(base, name).read_bytes()
                    for base, _, names in os.walk(self.project.tmp) for name in names}
        values, before = self.values(), snap()
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a process")), \
                mock.patch.object(next_packet, "packet_states", wraps=next_packet.packet_states) as called:
            first, second = plan_state.of(values), plan_state.of(values)
        self.assertEqual((first == second, snap() == before, called.call_count), (True, True, 2))
        self.assertEqual(called.call_args.args, (values, os.path.join(self.project.tmp, "jobs"), None))
        self.assertEqual(first["plans"][0]["total"], 2)
        os.remove(os.path.join(self.project.plans_dir(), X))  # nothing in force: packet_states is never called
        with mock.patch.object(next_packet, "packet_states") as called:
            plan_state.of(values)
        self.assertEqual(called.call_count, 0)

    def test_j_a_superseded_file_gets_no_counts_and_a_file_next_judges_no_packet_of_keeps_its_line(self):
        import plan_state
        self.install(Y, standard_plan("PLAN-SF-002", "r1", [PACKET]))
        index = Path(self.project.plans_dir(), self.values()["evidence"]["plan_index"])
        index.write_text(index.read_text().replace("WHERE schema\n", 'WHERE schema AND id != "PLAN-SF-002"\n', 1))
        put(self.project.plans_dir(), "PLAN-SF-003-r1-a.md", "a\n")
        put(self.project.plans_dir(), "PLAN-SF-003-r2-a.md", "b\n")
        got = {item["file"]: item for item in plan_state.of(self.values())["plans"]}
        self.assertEqual(got[Y]["line"], "installed and in force")  # next judges no packet of it
        self.assertEqual(got[X]["line"], "installed and in force; 0 landed, 0 archived of 2")
        self.assertEqual(got["PLAN-SF-003-r1-a.md"]["line"], "superseded by PLAN-SF-003-r2-a.md")
        for name in (Y, "PLAN-SF-003-r1-a.md"):
            self.assertFalse({"landed", "archived", "total"} & set(got[name]), name)

    def test_k_run_without_dash_b_the_commands_leave_no_bytecode_in_the_plans_folder(self):
        for tool in ("plan_list.py", "plan_rows.py"):
            run = self.run_tool(tool)
            self.assertEqual((run.returncode, run.stderr), (0, ""), tool)
            self.assertIn("0 landed, 0 archived of 2", run.stdout)
            found = [base for base, folders, names in os.walk(self.project.plans_dir()) if "__pycache__" in folders]
            self.assertEqual(found, [], tool)


if __name__ == "__main__":
    unittest.main()
