"""factory.sh (`factory software VERB`): the one entry that loads the factory into a session. Each verb on a scratch
HOME and a stub plan folder (FACTORY_PLAN_HOME), so nothing reads the real workspace. `resume` names the files to read
and prints the job and delivery status; an unknown verb or no `software` word exits 2; `install` links the command, the
`/factory` prompt and the skill under HOME, changes nothing on a second run and refuses a file that differs."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from plans_install import BLOCK  # noqa: E402
from test_factory_project import SLUG, Scratch  # noqa: E402
from test_plan_list import plan, validator_bytes  # noqa: E402
from test_support import HarnessTest  # noqa: E402

ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "factory.sh")
PLAN_ROWS = os.path.join(HERE, "plan_rows.py")
STAGE = os.path.join(ROOT, "stages", "00-plan-approval.md")
PI = os.path.join(ROOT, "templates", "pi")


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def files(folder):
    """The files under FOLDER, by relative path; a `__pycache__` folder and the files in it are left out."""
    found = []
    for base, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name != "__pycache__"]
        found += [os.path.relpath(os.path.join(base, name), folder) for name in names]
    return sorted(found)


# Stubs for a copy of the tree: the delivery table prints its arguments as one row and exits TABLE; the merged-records
# check writes its arguments to a file, pauses, adds a last line (there only once it has ended), prints LINES on stdout,
# a line on stderr, and exits CODE.
TABLE = "import sys\nprint('delivery table', *sys.argv[1:]); sys.exit(%d)\n"
CHECK = """import sys, time
with open(%r, "w") as handle:
    handle.write(" ".join(sys.argv[1:]) + "\\n")
time.sleep(1)
with open(%r, "a") as handle:
    handle.write("finished\\n")
sys.stdout.write(%r)
sys.stderr.write("the check's stderr\\n")
sys.exit(%d)
"""


class FactoryCliTest(Scratch):
    def setUp(self):
        super().setUp()
        self.plan = os.path.join(self.tmp, "plan")
        os.makedirs(os.path.join(self.plan, "_tools"))
        self.repo = self.plain()
        with open(os.path.join(self.plan, "_tools", "status.py"), "w", encoding="utf-8") as handle:
            handle.write("print('job-one\\t1 of 4 decided')\n")

    def run_cli(self, *args, cwd=None, **extra):
        return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, env=self.env(**extra),
                              cwd=cwd or self.repo)

    def env(self, **extra):
        return super().env(**dict(dict(FACTORY_PLAN_HOME=self.plan, FACTORY_HOME=os.path.join(self.tmp, "none"),
                                   FACTORY_INSTALL_ALLOW_WORKTREE="1"), **extra))

    def nowhere(self):
        return os.makedirs(os.path.join(self.tmp, "nowhere"), exist_ok=True) or os.path.join(self.tmp, "nowhere")

    def test_no_software_word_or_an_unknown_verb_exits_2_with_the_usage(self):
        for args in ((), ("resume",), ("software", "bogus")):
            run = self.run_cli(*args)
            self.assertEqual(run.returncode, 2, args)
            self.assertIn("factory software VERB", run.stderr)

    def test_a_leading_repeated_software_word_is_dropped_and_only_one(self):
        self.assertEqual(self.run_cli("software", "software").stdout, self.run_cli("software").stdout)
        for verb, extra in (("resume", ()), ("jobs", ()), ("status", ("--bogus",))):
            doubled = self.run_cli("software", "software", verb, *extra)
            single = self.run_cli("software", verb, *extra)
            self.assertEqual((doubled.returncode, doubled.stdout, doubled.stderr),
                             (single.returncode, single.stdout, single.stderr), verb)
        for args in (("software", "software", "bogus"), ("software", "software", "software", "resume")):
            run = self.run_cli(*args)
            self.assertEqual(run.returncode, 2, args)
            self.assertIn("factory software VERB", run.stderr)

    def test_resume_is_the_default_and_names_the_files_and_the_job_status(self):
        out = self.run_cli("software").stdout
        for wanted in (os.path.join(ROOT, "AGENTS.md"), os.path.join(ROOT, "workflow", "CONTEXT.md"),
                       os.path.join(self.plan, "AGENTS.md"), "job-one\t1 of 4 decided"):
            self.assertIn(wanted, out)
        self.assertEqual(self.run_cli("software", "resume").stdout, out)

    def test_every_project_reading_verb_refuses_a_folder_in_no_project_in_one_line(self):
        for verb in ("resume", "status", "jobs"):
            run = self.run_cli("software", verb, cwd=self.nowhere())
            self.assertEqual(run.returncode, 2, verb)
            self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
            self.assertIn("not a git worktree", run.stderr)
            self.assertNotIn("job-one", run.stdout)
            self.assertNotIn("Traceback", run.stderr)

    def test_resume_in_no_project_prints_the_files_and_the_state_then_the_refusal_and_no_more(self):
        run = self.run_cli("software", "resume", cwd=self.nowhere())
        self.assertIn("== project ==\nproject: not a repository\n", run.stdout)
        self.assertNotIn("job-one", run.stdout)
        self.assertNotIn("== deliveries", run.stdout)
        self.assertEqual((run.returncode, len(run.stderr.splitlines())), (2, 1))

    def test_resume_prints_the_project_line_before_the_jobs(self):
        out = self.run_cli("software", "resume").stdout
        self.assertIn("== project ==\nproject: ", out)
        self.assertLess(out.index("== project =="), out.index("== jobs =="))

    def test_a_repository_with_no_profile_is_not_a_factory_project_and_gives_no_set_factory_home_hint(self):
        bare = self.plain(name="akilii", url="git@github.com:acme/akilii.git", profile=False)
        for verb in ("status", "jobs"):
            run = self.run_cli("software", verb, cwd=bare)
            self.assertEqual(run.returncode, 2)
            self.assertIn("not a factory project: acme/akilii", run.stderr)
            self.assertNotIn("FACTORY_HOME", run.stderr)

    def test_in_the_home_folder_init_writes_nothing_and_resume_offers_nothing(self):
        self.git(self.home, "init", "-q")
        run = self.run_cli("software", "init", "--defaults", os.path.join(HERE, "testdata", "example-profile.toml"),
                           cwd=self.home)
        self.assertEqual((run.returncode, os.listdir(self.home)), (1, [".git"]))
        self.assertNotIn("question:", self.run_cli("software", "resume", cwd=self.home).stdout)

    def test_jobs_runs_the_profiles_plan_script_only_when_the_projects_home_is_installed(self):
        def put(folder, *names):
            os.makedirs(os.path.join(folder, "_tools"), exist_ok=True)
            for name in names:
                with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                    handle.write("print('from-the-profile')\n" if name.endswith(".py") else "")
        def seen(verb, **env):
            return self.run_cli("software", verb, FACTORY_PLAN_HOME="", **env).stdout
        put(os.path.join(self.home, "evidence"), "_tools/status.py")
        os.makedirs(os.path.join(self.home, "evidence", "jobs"))  # the refused script's folder still has jobs/
        self.assertNotIn("from-the-profile", seen("jobs") + seen("resume"))
        self.assertEqual(seen("jobs"), "no jobs folder for %s\n" % SLUG)
        self.assertIn("no jobs folder for %s\n" % SLUG, seen("resume"))
        self.assertNotIn("no jobs: start", seen("jobs") + seen("resume"))
        installed = os.path.join(self.tmp, "installed")
        put(installed, "source.toml")
        self.assertEqual(seen("jobs", FACTORY_HOME=installed), "from-the-profile\n")
        # a committed source.toml beside factory.toml is the repo's own file, not an installed home
        home = os.path.join(self.repo, ".factory")
        put(os.path.join(home, "evidence"), "_tools/status.py")
        put(home, "source.toml")
        self.git(self.repo, "add", ".factory/source.toml")
        self.git(self.repo, "commit", "-q", "-m", "x")
        self.assertNotIn("from-the-profile", seen("jobs", FACTORY_HOME="") + seen("resume", FACTORY_HOME=""))

    def test_project_names_the_project_from_a_folder_in_none(self):
        for verb in ("jobs", "status"):
            run = self.run_cli("software", verb, "--project", SLUG, cwd=self.nowhere())
            self.assertNotIn("not a git worktree", run.stderr, verb)
        for run in (self.run_cli("software", "jobs", cwd=self.nowhere(), FACTORY_PROJECT=SLUG),
                    self.run_cli("software", "jobs", "--project", SLUG, cwd=self.nowhere())):
            self.assertEqual(run.stdout, "job-one\t1 of 4 decided\n")

    def test_resume_prints_the_delivery_and_worktree_headings(self):
        out = self.run_cli("software", "resume").stdout
        self.assertIn("== deliveries", out)
        self.assertIn("== this worktree ==", out)

    def test_resume_prints_no_secret(self):
        run = self.run_cli("software", "resume", GH_TOKEN="ghp_dummy_secret_1", FACTORY_TOKEN="ftok_dummy_secret_2")
        for value in ("ghp_dummy_secret_1", "ftok_dummy_secret_2"):
            self.assertNotIn(value, run.stdout)
            self.assertNotIn(value, run.stderr)

    def test_a_failed_delivery_status_in_a_profile_worktree_is_not_called_no_profile(self):
        run = self.run_cli("software", "resume")
        self.assertEqual(run.returncode, 0)
        self.assertIn("(delivery status failed)", run.stdout)
        self.assertNotIn("no profile here", run.stdout)

    def test_the_usage_names_bundle_and_ends_with_its_last_line(self):
        usage = self.run_cli("software", "bogus").stderr
        self.assertTrue("bundle [--check]" in usage and usage.endswith("dropped once.\n"), usage[-80:])

    def test_export_is_in_the_usage_and_runs_the_verb_into_a_temporary_folder(self):
        self.assertIn("export DIR [--runtime R] [--force]", self.run_cli("software", "bogus").stderr)
        out = os.path.join(tempfile.mkdtemp(prefix="factory-export-"), "out")
        self.addCleanup(shutil.rmtree, os.path.dirname(out), True)
        self.assertEqual(self.run_cli("software", "export", out).returncode, 0)
        self.assertTrue(os.path.isfile(os.path.join(out, "SHA256SUMS")))

    def test_release_due_is_in_the_usage_and_runs_the_report_for_the_project_worktree(self):
        self.assertIn("release-due [--json] [--offline]", self.run_cli("software", "bogus").stderr)
        run = self.run_cli("software", "release-due", "--offline", "--project", SLUG, cwd=self.nowhere())
        direct = subprocess.run(["python3", "-I", os.path.join(HERE, "release_due.py"), "--worktree", self.repo, "--offline"],
                                capture_output=True, text=True, env=self.env(), cwd=self.nowhere())
        self.assertEqual((run.returncode, run.stdout, run.stderr), (direct.returncode, direct.stdout, direct.stderr))

    def test_release_sync_is_in_the_usage_and_runs_live_sync_for_the_project_worktree(self):
        self.assertIn("release-sync [--tag vX.Y.Z]", self.run_cli("software", "bogus").stderr)
        run = self.run_cli("software", "release-sync", "--project", SLUG, cwd=self.nowhere())
        direct = subprocess.run(["python3", "-I", os.path.join(HERE, "live_sync.py"), "--worktree", self.repo],
                                capture_output=True, text=True, env=self.env(), cwd=self.nowhere())
        self.assertEqual((run.returncode, run.stdout, run.stderr), (direct.returncode, direct.stdout, direct.stderr))

    def test_resume_prints_a_release_section_and_status_adds_no_line_when_it_fails(self):
        resume = self.run_cli("software", "resume").stdout
        self.assertIn("== release ==\n", resume)
        self.assertLess(resume.index("== deliveries"), resume.index("== release =="))
        self.assertLess(resume.index("== release =="), resume.index("== this worktree =="))
        bare = self.run_cli("software", "status")
        direct = subprocess.run(["python3", "-I", os.path.join(HERE, "delivery_status.py"), "--worktree", self.repo],
                                capture_output=True, text=True, env=self.env(), cwd=self.repo)
        self.assertEqual((bare.returncode, bare.stdout), (direct.returncode, direct.stdout))  # failed: no extra lines

    def test_jobs_prints_the_plan_status_alone(self):
        self.assertEqual(self.run_cli("software", "jobs").stdout, "job-one\t1 of 4 decided\n")

    def jobs_only(self, name="jobs-only"):
        """A plan folder with jobs/ and no script of its own."""
        folder = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(folder, "jobs"))
        return folder

    def finished(self, folder):
        os.makedirs(os.path.join(folder, "jobs", "done-job"), exist_ok=True)
        with open(os.path.join(folder, "jobs", "done-job", "landed.md"), "w", encoding="utf-8") as handle:
            handle.write("landed\n")

    def test_a_plan_folder_with_jobs_and_no_script_runs_the_repositorys_status_script(self):
        folder = self.jobs_only("a plan")  # a space: one argument
        self.finished(folder)
        for verb in ("jobs", "resume"):
            run = self.run_cli("software", verb, FACTORY_PLAN_HOME=folder)
            self.assertIn("(1 finished jobs not listed", run.stdout, verb)
            self.assertNotIn("no jobs folder", run.stdout)
        self.assertEqual(sorted(os.listdir(folder)), ["jobs"])
        arg = self.run_cli("software", "jobs", "--all", FACTORY_PLAN_HOME=folder)
        self.assertIn("done-job", arg.stdout)
        self.assertNotIn("finished jobs not listed", arg.stdout)

    def test_a_leading_dash_plan_folder_is_an_argument_not_an_option(self):
        # the profile validator only takes absolute roots, so a dashed folder can only come from FACTORY_PLAN_HOME
        self.finished(os.path.join(self.repo, "--all"))
        run = self.run_cli("software", "jobs", FACTORY_PLAN_HOME="--all")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("(1 finished jobs not listed", run.stdout)

    def test_the_plan_folders_own_script_runs_before_the_repositorys(self):
        os.makedirs(os.path.join(self.plan, "jobs"))
        for verb in ("jobs", "resume"):
            self.assertIn("job-one\t1 of 4 decided", self.run_cli("software", verb).stdout)
            self.assertNotIn("no jobs: start", self.run_cli("software", verb).stdout)

    def test_a_checkout_without_the_repository_script_prints_unavailable_and_goes_on(self):
        copy = os.path.join(self.tmp, "copy")
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "tools"))
        self.assertFalse(os.path.exists(os.path.join(copy, "workflow", "tools")))
        folder = self.jobs_only()
        env = self.env(FACTORY_PLAN_HOME=folder)
        run = lambda verb: subprocess.run(["bash", os.path.join(copy, "pipeline", "factory.sh"), "software", verb],
                                          capture_output=True, text=True, env=env, cwd=self.repo)
        self.assertEqual(run("jobs").stdout, "(job status unavailable)\n")
        out = run("resume").stdout
        self.assertIn("== jobs ==\n(job status unavailable)\n", out)
        self.assertIn("== deliveries", out)
        self.assertIn("== next packet ==", out)
        self.assertEqual(os.listdir(folder), ["jobs"])

    def stubbed(self, code=0, lines="", table=0, check=True, **env):
        """Run `status` in a copy of the tree made as above, with stubs in its place: the delivery table (TABLE's exit),
        and the merged-records check unless CHECK is false. The stub check writes its arguments to self.args, a file of
        the case's own folder (outside the copy, the home and the plan folder), prints LINES and exits CODE."""
        self.copy = os.path.join(self.tmp, "copy")
        shutil.copytree(ROOT, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "tools"))
        self.args = os.path.join(self.tmp, "check-args")
        with open(os.path.join(self.copy, "pipeline", "delivery_status.py"), "w", encoding="utf-8") as handle:
            handle.write(TABLE % table)
        script = os.path.join(self.copy, "pipeline", "checks", "merged_records.py")
        if check:
            with open(script, "w", encoding="utf-8") as handle:
                handle.write(CHECK % (self.args, self.args, lines, code))
        else:
            os.remove(script)
        return lambda *extra: subprocess.run(["bash", os.path.join(self.copy, "pipeline", "factory.sh"), "software", "status",
                                              *extra], capture_output=True, text=True, env=self.env(**env), cwd=self.repo)

    def expect(self, *between):
        """What `status` prints over the stub table: the fixture's one release line, the lines BETWEEN, the table's row."""
        return "(release status unavailable)\n" + "".join(between) + "delivery table --worktree %s\n" % self.repo

    def received(self, jobs):
        """What the stub check's file holds after a run that waited for it: its arguments, then its last line."""
        return "--worktree %s --jobs %s --offline\nfinished\n" % (self.repo, jobs)

    def test_status_prints_the_checks_lines_between_the_release_line_and_the_table_and_gives_the_check_the_plan_folder(self):
        first = "merged records: PLAN/ONE merged with no record: pull request 1 abc\n"
        second = "merged records: PLAN/TWO merged with no record: pull request 2 def; pull request 3 fed\n"
        out = self.stubbed(1, first + second)()
        self.assertEqual((out.returncode, out.stderr), (0, ""))  # the table's exit; the check's stderr is discarded
        self.assertEqual(out.stdout, self.expect(first, second))
        self.assertEqual(read(self.args), self.received(os.path.join(self.plan, "jobs")))

    def test_status_prints_nothing_of_a_check_that_exits_0(self):
        out = self.stubbed(0, "merged records: none missing, 3 merged packets read\n")()
        self.assertEqual((out.returncode, out.stdout), (0, self.expect()))

    def test_status_prints_not_checked_with_the_exit_of_a_check_that_exits_2(self):
        out = self.stubbed(2, "merged records: never printed\n")()
        self.assertEqual((out.returncode, out.stdout), (0, self.expect("merged records: not checked (exit 2)\n")))

    def test_status_with_an_option_runs_the_table_alone_and_no_check(self):
        out = self.stubbed(1, "merged records: never printed\n")("--all")
        self.assertEqual((out.returncode, out.stdout), (0, "delivery table --worktree %s --all\n" % self.repo))
        self.assertFalse(os.path.exists(self.args))

    def test_status_gives_the_check_the_jobs_of_the_path_the_project_names_when_the_plan_folder_is_absent(self):
        out = self.stubbed(FACTORY_PLAN_HOME="")()
        self.assertEqual((out.returncode, out.stdout), (0, self.expect()))
        self.assertEqual(read(self.args), self.received(os.path.join(self.home, "evidence", "jobs")))

    def test_status_prints_not_checked_absent_when_the_checks_script_is_no_file_and_the_table_prints(self):
        out = self.stubbed(check=False)()
        self.assertEqual((out.returncode, out.stdout), (0, self.expect("merged records: not checked (absent)\n")))

    def test_a_run_of_status_with_the_stub_check_leaves_the_copy_the_home_and_the_plan_folder_as_they_were(self):
        self.finished(self.plan)  # so the plan folder holds a jobs folder
        run = self.stubbed(1, "merged records: PLAN/A merged with no record\n")
        before = [files(path) for path in (self.copy, self.home, self.plan)]
        out = run()
        self.assertEqual((out.returncode, out.stdout), (0, self.expect("merged records: PLAN/A merged with no record\n")))
        self.assertEqual(read(self.args), self.received(os.path.join(self.plan, "jobs")))
        self.assertEqual([files(path) for path in (self.copy, self.home, self.plan)], before)
        self.assertTrue(os.path.isdir(os.path.join(self.copy, "pipeline", "__pycache__")))  # left out on purpose

    def test_status_prints_the_line_of_a_check_without_its_control_characters(self):
        out = self.stubbed(1, "merged records: a\x1b[2Jb\x00\x1f\r\nc\x07\x7fd\n")()
        self.assertEqual(out.stdout, self.expect("merged records: a[2Jb\ncd\n"))

    def test_status_and_project_pass_their_arguments_through(self):
        status = self.run_cli("software", "status", "--bogus")
        self.assertEqual((status.returncode, "usage: delivery_status.py" in status.stderr), (2, True))
        project = self.run_cli("software", "project", "bad name", "--dry-run", "--root", self.tmp)
        direct = subprocess.run(["bash", os.path.join(HERE, "new-project.sh"), "bad name", "--dry-run", "--root", self.tmp],
                                capture_output=True, text=True, env=self.env(), cwd=self.tmp)
        self.assertEqual((project.returncode, project.stdout, project.stderr),
                         (direct.returncode, direct.stdout, direct.stderr))
        self.assertNotEqual(project.returncode, 0)

    def test_status_runs_delivery_status_for_the_current_directory(self):
        run = self.run_cli("software", "status")
        direct = subprocess.run(["python3", "-I", os.path.join(HERE, "delivery_status.py"), "--worktree", self.repo],
                                capture_output=True, text=True, env=self.env(), cwd=self.repo)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (direct.returncode, direct.stdout, direct.stderr))

    def test_project_passes_its_arguments_to_new_project(self):
        run = self.run_cli("software", "project")
        direct = subprocess.run(["bash", os.path.join(HERE, "new-project.sh")], capture_output=True, text=True,
                                env=self.env(), cwd=self.tmp)
        self.assertEqual((run.returncode, run.stderr), (direct.returncode, direct.stderr))

    def test_resume_prints_the_next_packet_section_between_the_deliveries_and_the_release(self):
        out = self.run_cli("software", "resume").stdout
        self.assertIn("== next packet ==", out)
        self.assertLess(out.index("== deliveries"), out.index("== next packet =="))
        self.assertLess(out.index("== next packet =="), out.index("== release =="))

    def test_next_is_in_the_usage_and_runs_next_packet_for_the_project_worktree(self):
        self.assertIn("next [PLAN_FILE]", self.run_cli("software", "bogus").stderr)
        run = self.run_cli("software", "next", "--bogus")
        self.assertEqual(run.returncode, 2)
        self.assertIn("usage: next_packet.py", run.stderr)

    def test_plans_is_in_the_usage_and_prints_the_table_of_the_projects_plans_and_refuses_extra_arguments(self):
        self.assertIn("plans  ", self.run_cli("software", "bogus").stderr)
        folder = os.path.join(self.home, "evidence", "example", "Knowledge", "Plans")
        os.makedirs(folder)
        for name, raw in (("validate_plan.py", validator_bytes()), ("PLAN-SF-001-r1-feature-x.md", plan().encode())):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(raw)
        home = os.path.join(self.repo, ".factory")
        os.makedirs(home)
        for name, text in ((".gitignore", "*\n"), ("source.toml", 'ref = "%s"\n' % self.git(self.repo, "rev-parse", "HEAD"))):
            with open(os.path.join(home, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        run = self.run_cli("software", "plans", "--project", SLUG, cwd=self.nowhere(), FACTORY_HOME=home)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("| PLAN-SF-001-r1-feature-x.md | A fixture plan | feature | draft; 0 of 2 packets", run.stdout)
        extra = self.run_cli("software", "plans", "now", FACTORY_HOME=home)
        self.assertEqual((extra.returncode, "usage: plan_list.py" in extra.stderr), (2, True))

    def test_index_is_in_the_usage_and_prints_the_rows_of_the_projects_plan_index(self):
        self.assertIn("  index [--format md]", self.run_cli("software", "bogus").stderr)
        folder = os.path.join(self.home, "evidence", "example", "Knowledge", "Plans")
        os.makedirs(folder)
        pages = {"validate_plan.py": validator_bytes(), "PLAN-SF-001-r1-feature-x.md": plan().encode(),
                 "PLAN-INDEX.md": (BLOCK % "example/Knowledge/Plans").encode()}
        for name, raw in pages.items():
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(raw)
        home = os.path.join(self.repo, ".factory")
        os.makedirs(home)
        for name, text in ((".gitignore", "*\n"), ("source.toml", 'ref = "%s"\n' % self.git(self.repo, "rev-parse", "HEAD"))):
            with open(os.path.join(home, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        run = self.run_cli("software", "index", "--project", SLUG, cwd=self.nowhere(), FACTORY_HOME=home)
        direct = subprocess.run([sys.executable, "-I", "-B", PLAN_ROWS, "--worktree", self.repo],
                                capture_output=True, text=True, env=self.env(FACTORY_HOME=home))
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        self.assertEqual(run.stdout, direct.stdout)
        self.assertIn('"PLAN-SF-001-r1-feature-x"', run.stdout)
        extra = self.run_cli("software", "index", "now", FACTORY_HOME=home)
        self.assertEqual((extra.returncode, "usage: plan_rows.py" in extra.stderr), (2, True))

    def test_check_runs_make_check_in_the_repo(self):
        stub = os.path.join(self.tmp, "bin")
        os.makedirs(stub)
        with open(os.path.join(stub, "make"), "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho "stub-make $* in $(pwd)"\n')
        os.chmod(os.path.join(stub, "make"), 0o755)
        run = self.run_cli("software", "check", PATH=stub + os.pathsep + os.environ["PATH"])
        self.assertEqual((run.returncode, run.stdout), (0, "stub-make check in %s\n" % ROOT))

    def test_resume_says_job_status_is_unavailable_when_the_status_script_fails(self):
        with open(os.path.join(self.plan, "_tools", "status.py"), "w", encoding="utf-8") as handle:
            handle.write("raise SystemExit(1)\n")
        run = self.run_cli("software", "resume")
        self.assertEqual(run.returncode, 0)
        self.assertIn("(job status unavailable)", run.stdout)

    def test_resume_says_project_not_checked_and_exits_0_when_detect_fails(self):
        pipeline = os.path.join(self.tmp, "repo", "pipeline")
        os.makedirs(pipeline)
        copy = os.path.join(pipeline, "factory.sh")
        with open(copy, "w", encoding="utf-8") as handle:
            handle.write(read(SCRIPT))
        with open(os.path.join(pipeline, "factory_detect.py"), "w", encoding="utf-8") as handle:
            handle.write("raise SystemExit(1)\n")
        with open(os.path.join(pipeline, "factory_project.py"), "w", encoding="utf-8") as handle:
            handle.write("import sys\nprint(sys.argv[-1])\n")
        run = subprocess.run(["bash", copy, "software", "resume"], capture_output=True, text=True, env=self.env(),
                             cwd=self.tmp)
        self.assertEqual(run.returncode, 0)
        self.assertIn("== project ==\nproject: not checked\n", run.stdout)

    def test_delivery_passes_a_bad_slug_to_new_delivery_which_exits_2(self):
        self.assertEqual(self.run_cli("software", "delivery", "-bad").returncode, 2)

    def test_install_links_the_command_the_prompt_and_the_skill_and_a_second_run_changes_nothing(self):
        links = {os.path.join(self.home, ".local", "bin", "factory"): SCRIPT,
                 os.path.join(self.home, ".pi", "agent", "prompts", "factory.md"): os.path.join(PI, "factory.md"),
                 os.path.join(self.home, ".pi", "agent", "skills", "software-factory", "SKILL.md"): os.path.join(PI, "SKILL.md"),
                 os.path.join(self.home, ".pi", "agent", "agents", "factory-signer.md"):
                     os.path.join(PI, "agents", "factory-signer.md"),
                 **{os.path.join(self.home, ".pi", "agent", "agents", n + ".md"): os.path.join(PI, "agents", n + ".md")
                    for n in ("factory-reviewer", "factory-plan-reviewer")}}
        first = self.run_cli("software", "install")
        self.assertEqual((first.returncode, first.stderr), (0, ""))
        for dst, src in links.items():
            self.assertEqual(os.path.realpath(dst), os.path.realpath(src), dst)
        second = self.run_cli("software", "install")
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertNotIn("linked", second.stdout)

    def test_bundle_shows_missing_before_install_and_linked_after_and_check_follows_the_drift(self):
        os.makedirs(os.path.join(self.home, ".pi"))
        before = self.run_cli("software", "bundle", "--check")
        self.assertEqual((before.returncode, "factory-signer pi missing" in before.stdout), (1, True))
        self.assertEqual(self.run_cli("software", "install").returncode, 0)
        after = self.run_cli("software", "bundle", "--check")
        self.assertEqual((after.returncode, after.stdout.count(" linked")), (0, 7))

    def test_install_refuses_a_file_that_differs_and_force_replaces_it(self):
        dst = os.path.join(self.home, ".pi", "agent", "prompts", "factory.md")
        os.makedirs(os.path.dirname(dst))
        with open(dst, "w", encoding="utf-8") as handle:
            handle.write("mine\n")
        run = self.run_cli("software", "install")
        self.assertEqual(run.returncode, 1)
        self.assertEqual(read(dst), "mine\n")
        self.assertEqual(self.run_cli("software", "install", "--force").returncode, 0)
        self.assertEqual(os.path.realpath(dst), os.path.realpath(os.path.join(PI, "factory.md")))

    def test_force_on_a_directory_at_the_destination_exits_1(self):
        dst = os.path.join(self.home, ".pi", "agent", "prompts", "factory.md")
        os.makedirs(dst)
        run = self.run_cli("software", "install", "--force")
        self.assertEqual(run.returncode, 1)
        self.assertTrue(os.path.isdir(dst))


class DeliveryFromTheWorktreeTest(HarnessTest):
    def test_delivery_with_only_a_slug_uses_the_profile_of_the_current_worktree(self):
        run = subprocess.run(["bash", SCRIPT, "software", "delivery", "fresh"], capture_output=True, text=True,
                             env=self.h.env(), cwd=self.h.wt)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        for name in ("body.md", "task.txt", "findings.json", "msg.txt"):
            self.assertTrue(os.path.isfile(os.path.join(self.h.pipeline, "fresh-" + name)), name)


class TemplatesTest(unittest.TestCase):
    def test_the_slash_command_defaults_to_resume_and_runs_the_command(self):
        text = read(os.path.join(PI, "factory.md"))
        self.assertTrue(text.startswith("---\ndescription:"))
        self.assertIn("${@:-resume}", text)
        self.assertIn("factory software VERB [ARGS]", text)

    def test_the_slash_command_says_the_argument_is_the_verb_and_a_leading_software_is_dropped(self):
        text = read(os.path.join(PI, "factory.md"))
        self.assertIn("`/factory detect`", text)
        self.assertIn("starts with `software`, drop it", text)
        self.assertNotIn("factory software ${", text)

    def test_the_skill_and_prompt_say_to_carry_on_with_the_next_packet_not_to_wait(self):
        skill, prompt = read(os.path.join(PI, "SKILL.md")), read(os.path.join(PI, "factory.md"))
        self.assertNotIn("Do nothing else until told", skill)
        for text in (skill, prompt):
            self.assertIn("factory software next", text)
            self.assertIn("carry on with the packet it prints", text)
        self.assertIn("after each packet and on every restart", skill + prompt)

    def test_j_the_skill_tells_an_agent_to_read_a_plan_index_by_the_index_verb(self):
        text = read(os.path.join(PI, "SKILL.md"))
        self.assertIn("factory software index", text)
        self.assertIn("never by opening the page", text)

    def test_k_the_slash_command_names_the_index_verb_in_its_hint_and_its_body(self):
        text = read(os.path.join(PI, "factory.md"))
        self.assertIn("index", text.splitlines()[2])  # the argument hint lists the verbs
        self.assertIn("factory software index", text)
        self.assertIn("never by opening the page", text)

    def test_l_the_plan_approval_stage_tells_an_agent_to_read_the_index_by_the_verb(self):
        text = read(STAGE)
        self.assertIn("factory software index", text)
        self.assertIn("never by opening the page", text)

    def test_the_skill_is_named_for_the_folder_it_is_linked_into(self):
        text = read(os.path.join(PI, "SKILL.md"))
        self.assertTrue(text.startswith("---\nname: software-factory\ndescription:"))
        self.assertIn("factory software resume", text)
        self.assertIn("`/factory VERB`", text)
        self.assertIn("a leading `software` is dropped", text)


if __name__ == "__main__":
    unittest.main()
