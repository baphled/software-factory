"""red_on_base.py run as a command, `python3 SCRIPT BASE HEAD`, on a git repository of its own in a temporary
folder: what it prints, how it exits and what it leaves, case by case, as stages/02-ship.md states them; and the
`--count BASE HEAD` form, which prints how many cases the run would judge and runs none; and the `--guards=FILE` option,
which lets a listed new or changed case pass on the base, and stops the check on a FILE it cannot use."""
import os, signal, subprocess, sys, tempfile, time, unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "red_on_base.py")  # beside the spec, never in the repository
LEFT = ([], 1)  # an empty scratch folder and the repository's one worktree
OK = "red-on-base: ok: %d new or changed cases, none passed on the base, all passed on the head\n"
ONE = "red-on-base: refused: 1 of 1 new or changed cases\n"
TWO = "red-on-base: refused: 1 of 2 new or changed cases\n"
USAGE = "usage: red_on_base.py [--guards=FILE] BASE HEAD [SECONDS] | red_on_base.py --count BASE HEAD\n"
GUARDED = ("red-on-base: ok: %d new or changed cases, none passed on the base but %d declared guards, all passed on the head\n")
GUARD, GUARD_RED = "specs/test_a.py::ATest.test_guard", "specs/test_a.py::ATest.test_red"
COUNT = "red-on-base: count: %d new or changed cases\n"

def case(name, body=None):
    """A case of a spec class, as text appended to its body: passing unless `body` says otherwise; the default body names
    the case, so only a rename or a move shares a digest."""
    return "    def %s(self):\n        %s\n" % (name, body or 'self.assertTrue("%s")' % name)

def spec(cls, *names):
    """A spec file: the class `cls`, one passing case per name."""
    return "import unittest\n\n\nclass %s(unittest.TestCase):\n" % cls + "".join(case(name) for name in names)

NEEDS_NEW = 'self.assertTrue(__import__("os").path.exists("NEW"))'  # passes only where the head's file NEW is
RED = case("test_red", NEEDS_NEW)
GONE = 'self.assertFalse(__import__("os").path.exists("NEW"))'  # passes on the base, fails on a head that holds NEW

class RedOnBaseTest(unittest.TestCase):
    """The base commit holds `specs/test_a.py` with `ATest.test_old`; every head is a commit on it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home, self.root, self.scratch = [os.path.join(self.tmp.name, name) for name in ("home", "repo", "scratch")]
        for folder in (home, self.root, self.scratch):
            os.mkdir(folder)
        open(os.path.join(home, ".gitconfig"), "w").write("[user]\n\tname = Spec\n\temail = spec@example.invalid\n")  # the author
        self.env = {"PATH": os.environ["PATH"], "HOME": home, "TMPDIR": self.scratch, "LC_ALL": "C.UTF-8"}
        self.git("init", "-q", "-b", "main")
        self.put("specs/test_a.py", spec("ATest", "test_old"))
        self.base = self.commit()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def put(self, path, text):
        os.makedirs(os.path.dirname(os.path.join(self.root, path)), exist_ok=True)
        with open(os.path.join(self.root, path), "w", encoding="utf-8") as handle:
            handle.write(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def left(self):
        """What a run left: the scratch folder's entries and the count of `git worktree list` lines."""
        return sorted(os.listdir(self.scratch)), len(self.git("worktree", "list").splitlines())

    def seen(self, *args, leak=None):
        """A run on `args`, in the repository and under the environment of its own plus `leak`: exit code, stdout,
        stderr, what is left."""
        done = subprocess.run([sys.executable, SCRIPT, *args], cwd=self.root, env=dict(self.env, **(leak or {})),
                              capture_output=True, text=True, timeout=300)
        return done.returncode, done.stdout, done.stderr, self.left()

    def gone(self, pid):
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def sleeper(self):
        """The head whose new case writes its process id to `self.pid`, then sleeps for a minute: `self.head`."""
        self.pid = os.path.join(self.tmp.name, "pid")
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_sleep", "open(%r, 'w').write(str(__import__('os').getpid())); "
                                                                       "__import__('time').sleep(60)" % self.pid))
        self.head = self.commit()

    def sleeping(self, ignore=None):
        """The checker started on the sleeper's head and waited until the case has written its process id: the
        process. SIGHUP and SIGTERM start at their defaults in it, whatever the runner's own (a runner under nohup
        ignores SIGHUP), unless `ignore` names the signal: that one is ignored from the start, as under nohup. A
        checker still running when the case ends is sent SIGTERM, so its own cleanup runs."""
        start = {number: signal.SIG_IGN if number == ignore else signal.SIG_DFL for number in (signal.SIGHUP, signal.SIGTERM)}
        child = subprocess.Popen([sys.executable, SCRIPT, self.base, self.head], cwd=self.root, env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 preexec_fn=lambda: [signal.signal(number, how) for number, how in start.items()])

        def finish():
            if child.poll() is None:
                child.terminate()
            child.wait()
        self.addCleanup(finish)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not (os.path.exists(self.pid) and os.path.getsize(self.pid)):
            time.sleep(0.01)
        return child

    def test_a_mixed_file_is_refused_naming_only_its_green_case(self):
        self.put("specs/test_a.py", spec("ATest", "test_old") + RED + case("test_green"))
        self.put("NEW", "")
        self.assertEqual(self.seen(self.base, self.commit()), (1, "", "red-on-base: specs/test_a.py: ATest.test_green "
                         "passed on the base\n" + TWO, LEFT))

    def test_a_case_in_a_spec_file_new_at_the_head_that_passes_on_the_base_is_refused(self):
        self.put("specs/test_b.py", spec("BTest") + case("test_new", NEEDS_NEW) + case("test_any"))
        self.put("NEW", "")
        self.assertEqual(self.seen(self.base, self.commit()), (1, "", "red-on-base: specs/test_b.py: BTest.test_any "
                         "passed on the base\n" + TWO, LEFT))

    def test_a_case_in_a_spec_file_new_at_the_head_that_fails_on_the_base_passes_and_one_failing_on_the_head_is_refused(self):
        self.put("specs/test_a.py", spec("ATest", "test_old").replace("import unittest\n", "import unittest\n\nimport lib\n")
                 + RED + case("test_lib", "self.assertEqual(lib.answer(), 42)"))
        self.put("specs/lib.py", "def answer():\n    return 42\n")
        self.put("new/test_b.py", spec("BTest") + case("test_new", NEEDS_NEW))  # a folder the base lacks
        self.put("NEW", "")
        head = self.commit()
        self.assertEqual(self.seen(self.base, head), (0, OK % 3, "", LEFT))
        self.put("new/test_b.py", spec("BTest") + case("test_new", NEEDS_NEW) + case("test_broken", "self.assertFalse(True)"))
        self.assertEqual(self.seen(head, self.commit())[:3], (1, "", "red-on-base: new/test_b.py: BTest.test_broken "
                         "did not pass on the head (fail)\n" + ONE))

    def test_only_a_new_or_changed_body_is_judged(self):
        body = "self.assertEqual(2 + 2, 4)"
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_two", body))
        self.put("specs/test_c.py", spec("CTest", "test_moved"))
        base = self.commit()
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_second", body) + case("test_moved"))
        os.remove(os.path.join(self.root, "specs/test_c.py"))
        head = self.commit()
        self.assertEqual(self.seen(base, head), (0, "", "", LEFT))
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_second", "self.assertEqual(3 + 3, 6)")
                 + case("test_moved"))
        self.assertEqual(self.seen(head, self.commit())[:3], (1, "", "red-on-base: specs/test_a.py: ATest.test_second "
                         "passed on the base\n" + ONE))

    def test_odd_names_and_paths_are_named_exactly(self):
        for path, cls in (("odd dir/test_odd.py", "OddTest"), ("-dash/test_dash.py", "DashTest")):
            self.put(path, spec(cls, "test_here"))
        base = self.commit()
        self.put("odd dir/test_odd.py", spec("OddTest", "test_here") + case("test_naïve_ﬁle"))
        self.put("-dash/test_dash.py", spec("DashTest", "test_here") + case("test_dash"))
        self.assertEqual(self.seen(base, self.commit())[:3], (1, "", "red-on-base: -dash/test_dash.py: DashTest.test_dash "
                         "passed on the base\nred-on-base: odd dir/test_odd.py: OddTest.test_naïve_file passed on the base\n"
                         "red-on-base: refused: 2 of 2 new or changed cases\n"))

    def test_no_spec_change_prints_nothing_and_makes_no_scratch(self):
        heads = [("README only", {"README": "changed"}), ("a deleted spec", {"specs/test_a.py": None}),
                 ("a comment", {"specs/test_a.py": "# a comment\n" + spec("ATest", "test_old")}),
                 ("other names", {"specs/tests.py": spec("AnyTest", "test_here"), "specs/helper_test.py": spec("OtherTest", "test_here")})]
        for label, files in heads:
            with self.subTest(label):
                self.git("reset", "-q", "--hard", self.base)
                for path, text in files.items():
                    os.remove(os.path.join(self.root, path)) if text is None else self.put(path, text)
                self.assertEqual(self.seen(self.base, self.commit()), (0, "", "", LEFT))

    def test_a_time_limit_sigterm_or_sighup_kills_the_run_and_leaves_nothing(self):
        self.sleeper()
        self.assertEqual(self.seen(self.base, self.head, "2"), (2, "", "red-on-base: cannot check: specs/test_a.py timed out after 2 s\n", LEFT))
        self.gone(int(open(self.pid).read()))
        os.remove(self.pid)
        for number, code in ((signal.SIGTERM, 143), (signal.SIGHUP, 129)):
            child = self.sleeping()
            child.send_signal(number)
            out, err = child.communicate(timeout=30)
            self.assertEqual((child.returncode, out, err, self.left()), (code, "", "", LEFT), number)
            self.gone(int(open(self.pid).read()))
            os.remove(self.pid)

    def test_cannot_check_exits_2_with_one_line(self):
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_exit", "print('x'); __import__('os')._exit(3)"))
        head = self.commit()
        self.put("specs/test_a.py", "def (:\n")
        runs = [self.seen(*args) for args in ((self.base, head), ("0000000", head), (self.base, self.commit()),
                                              (self.base + "^{tree}", head), (), (self.base,), ("-x", head),
                                              (self.base, head, "ten"))]
        self.assertEqual([run[0] for run in runs], [2] * 8, runs)
        self.assertEqual(runs[0][:3], (2, "", "red-on-base: cannot check: specs/test_a.py stopped before its result (exit 3)\n"))
        self.assertTrue(runs[1][2].startswith("red-on-base: cannot check: git diff:"), runs[1])
        self.assertIn("does not parse at", runs[2][2])
        self.assertTrue(runs[3][2].startswith("red-on-base: cannot check: git worktree:"), runs[3])  # a tree is no commit
        self.assertEqual([run[2] for run in runs[4:]], [USAGE] * 4)
        self.assertEqual([run[1:2] + (len(run[2].splitlines()),) + run[3:] for run in runs], [("", 1, LEFT)] * 8)

    def test_the_file_runs_as_a_command(self):
        with open(SCRIPT, encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(os.stat(SCRIPT).st_mode & 0o111, "not executable")
        self.assertTrue(text.startswith("#!"), "no shebang")
        for banned in ("PLAN-SF", "shell=True", "os.system"):
            self.assertNotIn(banned, text)

    def test_a_case_skipped_on_the_base_is_refused_naming_the_skip(self):
        self.put("specs/test_a.py", spec("ATest", "test_old") + '    @unittest.skip("later")\n' + case("test_later"))
        self.assertEqual(self.seen(self.base, self.commit()), (1, "", "red-on-base: specs/test_a.py: ATest.test_later "
                         "was skipped on the base\n" + ONE, LEFT))

    def test_a_sighup_ignored_before_the_start_stays_ignored_as_under_nohup(self):
        self.sleeper()
        child = self.sleeping(signal.SIGHUP)
        child.send_signal(signal.SIGHUP)
        time.sleep(0.5)
        self.assertIsNone(child.poll())  # the hangup does not end it
        child.terminate()
        out, err = child.communicate(timeout=30)
        self.assertEqual((child.returncode, out, err, self.left()), (143, "", "", LEFT))
        self.gone(int(open(self.pid).read()))

    def test_the_child_gets_no_factory_or_git_variable(self):
        quiet = NEEDS_NEW + '; self.assertNotIn("FACTORY_LEAK", __import__("os").environ); '
        quiet += 'self.assertNotIn("GIT_LEAK", __import__("os").environ)'
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_quiet", quiet))
        self.put("NEW", "")
        self.assertEqual(self.seen(self.base, self.commit(), leak={"FACTORY_LEAK": "1", "GIT_LEAK": "1"}), (0, OK % 1, "", LEFT))

    def test_a_spec_folder_that_is_a_package_is_imported_as_one(self):
        self.put("specs/__init__.py", "")
        self.put("specs/test_a.py", spec("ATest", "test_old").replace("import unittest\n", "import unittest\n\nfrom . import lib\n")
                 + case("test_lib", "self.assertEqual(lib.answer(), 42)"))
        self.put("specs/lib.py", "def answer():\n    return 42\n")
        self.assertEqual(self.seen(self.base, self.commit()), (0, OK % 1, "", LEFT))

    def test_the_project_s_checkout_hook_does_not_run_on_a_throwaway_worktree(self):
        marker = os.path.join(self.tmp.name, "hook-ran")
        hook = os.path.join(self.root, ".git", "hooks", "post-checkout")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\n: > '%s'\n" % marker)
        os.chmod(hook, 0o755)
        self.put("specs/test_a.py", spec("ATest", "test_old") + RED)
        self.put("NEW", "")
        self.assertEqual(self.seen(self.base, self.commit()), (0, OK % 1, "", LEFT))
        self.assertFalse(os.path.exists(marker), "the hook ran")

    def marked(self, name):
        """A case body that creates a marker file of its own under the temporary folder when it runs."""
        return "open(%r, 'w').close()" % os.path.join(self.tmp.name, name)

    def guards(self, *lines, raw=None):
        """The option for a guards file of `lines` (or the bytes `raw`), kept under the temporary folder, not the scratch."""
        path = os.path.join(self.tmp.name, "guards")
        with open(path, "wb") as handle:
            handle.write("".join(line + "\n" for line in lines).encode() if raw is None else raw)
        return "--guards=" + path

    def test_a_declared_guard_green_on_the_base_is_accepted(self):
        self.put("specs/test_a.py", spec("ATest", "test_old") + RED + case("test_guard"))
        self.put("NEW", "")
        head = self.commit()
        self.assertEqual(self.seen(self.guards(GUARD, GUARD_RED), self.base, head), (0, GUARDED % (2, 1), "", LEFT))
        refused = (1, "", "red-on-base: specs/test_a.py: ATest.test_guard passed on the base\n" + TWO, LEFT)
        self.assertEqual(self.seen(self.base, head), refused)
        self.assertEqual(self.seen(self.guards(GUARD_RED), self.base, head), refused)
        self.git("reset", "-q", "--hard", self.base)
        self.put("specs/test_a.py", spec("ATest", "test_old") + RED)
        self.put("NEW", "")
        self.assertEqual(self.seen(self.guards(GUARD_RED), self.base, self.commit()), (0, OK % 1, "", LEFT))

    def test_an_undeclared_case_green_on_the_base_is_still_refused_beside_a_declared_guard(self):
        self.put("specs/test_a.py", spec("ATest", "test_old", "test_guard", "test_other"))
        head = self.commit()
        listed = self.guards("# a comment", "  # indented", "", "  " + GUARD + "\t", "specs/test_a.py::ATest.test_old", "specs/test_b.py::ATest.test_other")
        self.assertEqual(self.seen(listed, self.base, head), (1, "", "red-on-base: specs/test_a.py: ATest.test_other "
                         "passed on the base\n" + TWO, LEFT))
        self.assertEqual(self.seen(self.guards(raw=b""), self.base, head), (1, "", "red-on-base: specs/test_a.py: ATest.test_guard "
                         "passed on the base\nred-on-base: specs/test_a.py: ATest.test_other passed on the base\n"
                         "red-on-base: refused: 2 of 2 new or changed cases\n", LEFT))

    def test_a_declared_guard_at_a_path_with_a_space_is_accepted(self):
        self.put("odd dir/test_odd.py", spec("OddTest", "test_here"))
        base = self.commit()
        self.put("odd dir/test_odd.py", spec("OddTest", "test_here", "test_naïve_file"))
        self.assertEqual(self.seen(self.guards("odd dir/test_odd.py::OddTest.test_naïve_file", "t.py::TTest.test_x"), base, self.commit()),
                         (0, GUARDED % (1, 1), "", LEFT))

    def test_a_declared_guard_named_with_a_combining_mark_is_accepted(self):
        self.put("specs/test_a.py", spec("ATest", "test_old", "test_हि"))
        self.assertEqual(self.seen(self.guards("specs/test_a.py::ATest.test_हि"), self.base, self.commit()),
                         (0, GUARDED % (1, 1), "", LEFT))

    def test_a_declared_guard_spelled_as_the_source_does_matches_the_name_the_parser_gives(self):
        self.put("specs/test_a.py", spec("ATest", "test_old", "test_ﬁle"))  # the parser records test_file
        self.put("specs/test_ﬁ.py", spec("BTest", "test_b"))  # a path is not normalised: the file is named so
        listed = self.guards("specs/test_a.py::ATest.test_ﬁle", "specs/test_ﬁ.py::BTest.test_b")
        self.assertEqual(self.seen(listed, self.base, self.commit()), (0, GUARDED % (2, 2), "", LEFT))

    def test_a_declared_guard_whose_prefix_the_parser_normalises_is_accepted(self):
        self.put("specs/test_a.py", spec("ATest", "test_old", "ｔest_guard"))  # the parser records test_guard
        self.assertEqual(self.seen(self.guards("specs/test_a.py::ATest.ｔest_guard"), self.base, self.commit()),
                         (0, GUARDED % (1, 1), "", LEFT))

    def test_a_declared_guard_at_a_path_with_a_space_before_the_extension_is_accepted(self):
        self.put("specs/test_sp .py", spec("SpTest", "test_here"))
        self.assertEqual(self.seen(self.guards("specs/test_sp .py::SpTest.test_here"), self.base, self.commit()),
                         (0, GUARDED % (1, 1), "", LEFT))
        bom = self.guards(raw=b"\xef\xbb\xbfspecs/test_sp .py::SpTest.test_here\n")  # a byte order mark is no part of the path
        self.assertEqual(self.seen(bom, self.base, self.git("rev-parse", "HEAD")), (0, GUARDED % (1, 1), "", LEFT))

    def test_a_declared_guard_failing_on_the_head_or_skipped_on_the_base_is_refused(self):
        self.put("specs/test_a.py", spec("ATest", "test_old") + case("test_guard", GONE))
        self.put("NEW", "")
        self.assertEqual(self.seen(self.guards(GUARD), self.base, self.commit()), (1, "", "red-on-base: specs/test_a.py: "
                         "ATest.test_guard did not pass on the head (fail)\n" + ONE, LEFT))
        self.git("reset", "-q", "--hard", self.base)
        self.put("specs/test_a.py", spec("ATest", "test_old") + '    @unittest.skip("later")\n' + case("test_guard"))
        self.assertEqual(self.seen(self.guards(GUARD), self.base, self.commit()), (1, "", "red-on-base: specs/test_a.py: "
                         "ATest.test_guard was skipped on the base\n" + ONE, LEFT))

    def test_a_guards_file_that_cannot_be_used_stops_the_check_with_one_line(self):
        self.put("specs/test_a.py", spec("ATest", "test_old", "test_guard"))
        head = self.commit()
        missing = os.path.join(self.tmp.name, "missing")
        why = "red-on-base: cannot check: guards file %s" % os.path.join(self.tmp.name, "guards")
        for label, option, args, line in (
                ("missing", lambda: "--guards=" + missing, (self.base, head), "red-on-base: cannot check: guards file %s: No such file or directory" % missing),
                ("missing, unknown base", lambda: "--guards=" + missing, ("0000000", head), "red-on-base: cannot check: guards file %s: No such file or directory" % missing),
                ("a line of another form", lambda: self.guards("specs/test_a.py ATest.test_guard"), (self.base, head), why + " line 1 is not PATH::Class.method"),
                ("a method that is no test", lambda: self.guards("specs/test_a.py::ATest.helper"), (self.base, head), why + " line 1 is not PATH::Class.method"),
                ("a class that is no name", lambda: self.guards("specs/test_a.py::1Test.test_a"), (self.base, head), why + " line 1 is not PATH::Class.method"),
                ("a method with a dot", lambda: self.guards("specs/test_a.py::ATest.test_a.b"), (self.base, head), why + " line 1 is not PATH::Class.method"),
                ("blank and # lines count", lambda: self.guards("# a", "", "bad"), (self.base, head), why + " line 3 is not PATH::Class.method"),
                ("not UTF-8", lambda: self.guards(raw=b"\xff\n"), (self.base, head), why + ": not UTF-8")):
            with self.subTest(label):
                self.assertEqual(self.seen(option(), *args), (2, "", line + "\n", LEFT))
        for bad in ("specs/test_a.txt::ATest.test_guard", "specs/test_a.py.txt::ATest.test_guard", "specs/test_apy::ATest.test_guard",
                    "a:b.py::ATest.test_guard", ":a.py::ATest.test_guard",
                    "specs/test_a.py::ATest．test_guard", "specs/test_a.py::ATest.test_²",
                    ".py::ATest.test_guard", "specs/test_a.py::ATest.tes_a"):
            with self.subTest(bad):
                self.assertEqual(self.seen(self.guards(bad), self.base, head), (2, "", why + " line 1 is not PATH::Class.method\n", LEFT))
        for label, args in (("empty name", ("--guards=", self.base, head)), ("twice", ("--guards=" + missing, "--guards=" + missing, self.base, head)),
                            ("with --count", ("--guards=" + missing, "--count", self.base, head)),
                            ("after --count", ("--count", "--guards=" + missing, self.base, head)),
                            ("no equals sign", ("--guards" + missing, self.base, head)), ("alone", ("--guards=" + missing,)), ("one argument", ("--guards=" + missing, self.base))):
            with self.subTest(label):
                self.assertEqual(self.seen(*args), (2, "", USAGE, LEFT))

    def test_count_names_the_new_or_changed_cases_and_runs_none(self):
        self.put("specs/test_a.py", spec("ATest") + case("test_old", self.marked("old")) + case("test_new", self.marked("new")))
        self.put("specs/test_b.py", spec("BTest") + case("test_b", self.marked("b")))
        self.assertEqual(self.seen("--count", self.base, self.commit()), (0, COUNT % 3, "", LEFT))
        self.assertEqual([name for name in os.listdir(self.tmp.name) if name in ("old", "new", "b")], [])

    def test_count_is_zero_when_no_spec_case_is_new_or_changed(self):
        self.put("README", "changed")
        readme = self.commit()
        self.git("reset", "-q", "--hard", self.base)
        os.remove(os.path.join(self.root, "specs/test_a.py"))
        for label, head in (("README only", readme), ("the base itself", self.base), ("a deleted spec", self.commit())):
            with self.subTest(label):
                self.assertEqual(self.seen("--count", self.base, head), (0, COUNT % 0, "", LEFT))

    def test_count_takes_two_arguments_none_starting_with_a_dash(self):
        for args in ((), (self.base,), (self.base, "HEAD", "5"), ("-x", "HEAD"), (self.base, "-x")):
            with self.subTest(args):
                self.assertEqual(self.seen("--count", *args), (2, "", USAGE, LEFT))

    def test_count_cannot_count_is_one_line_and_exit_2(self):
        self.put("specs/test_a.py", "def (:\n")
        head = self.commit()
        for label, base, why in (("a spec that does not parse", self.base, "specs/test_a.py does not parse at " + head),
                                 ("an unknown base", "0000000", "git diff:")):
            with self.subTest(label):
                code, out, err, left = self.seen("--count", base, head)
                self.assertEqual((code, out, len(err.splitlines()), left), (2, "", 1, LEFT))
                self.assertTrue(err.startswith("red-on-base: cannot count: " + why), err)

    def test_git_that_cannot_start_is_one_cannot_line_for_the_count_and_the_run(self):
        nowhere = os.path.join(self.tmp.name, "nowhere")
        os.mkdir(nowhere)
        why = "git cannot start: No such file or directory\n"
        self.assertEqual(self.seen("--count", self.base, self.base, leak={"PATH": nowhere}), (2, "", "red-on-base: cannot count: " + why, LEFT))
        self.assertEqual(self.seen(self.base, self.base, leak={"PATH": nowhere}), (2, "", "red-on-base: cannot check: " + why, LEFT))


if __name__ == "__main__":
    unittest.main()
