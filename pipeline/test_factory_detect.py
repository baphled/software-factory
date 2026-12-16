"""factory_detect.py (`factory software detect`): the state of the project under the working folder, on a scratch
repository with a remote, a scratch HOME and a git stub that records every subcommand. One spec per state, in the order
the states win; the override line; read-only, offline and no secret."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
EXAMPLE = os.path.join(HERE, "testdata", "example-profile.toml")
DETECT = os.path.join(HERE, "factory_detect.py")
HOOKS = ("commit-msg", "pre-commit", "pre-push")  # written out, so dropping one from the script cannot shrink the spec
LOCAL_GIT = ("rev-parse", "config", "ls-tree", "cat-file", "show-ref", "symbolic-ref", "remote", "worktree", "ls-files", "check-ignore")


def profile_text(extra=""):
    with open(EXAMPLE, encoding="utf-8") as handle:
        return handle.read() + extra


class Scratch:
    """A repository `work` (branches next and main, both pushed) with a bare origin at <tmp>/acme/widget.git, under a
    scratch HOME. `git` on PATH is a stub that logs its arguments to `log` and runs the real git."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-scratch-")
        self.home = os.path.join(self.tmp, "home")
        self.origin = os.path.join(self.tmp, "acme", "widget.git")
        self.work = os.path.join(self.tmp, "work")
        self.log = os.path.join(self.tmp, "git.log")
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        os.makedirs(self.home)
        real = shutil.which("git")
        stub = os.path.join(bin_dir, "git")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho "$@" >> "%s"\nexec %s "$@"\n' % (self.log, real))
        os.chmod(stub, 0o755)
        self.path = bin_dir + os.pathsep + os.environ["PATH"]
        self.git("init", "-q", "--bare", "-b", "next", self.origin, cwd=self.tmp)
        self.git("init", "-q", "-b", "next", self.work, cwd=self.tmp)
        self.git("remote", "add", "origin", self.origin)
        self.git("commit", "-q", "--allow-empty", "-m", "first")
        self.git("branch", "main")
        self.git("push", "-q", "origin", "next", "main")
        self.reset_log()

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env(self, **extra):
        env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "FACTORY_"))}
        env.update(HOME=self.home, PATH=self.path, GIT_CEILING_DIRECTORIES=self.tmp, GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
        env.update(extra)
        return env

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env(), check=True, capture_output=True,
                              text=True).stdout.strip()

    def reset_log(self):
        with open(self.log, "w", encoding="utf-8"):
            pass

    def subcommands(self):
        found = []
        with open(self.log, encoding="utf-8") as handle:
            for line in handle:
                words = line.split()
                if words[:1] == ["-C"]:
                    words = words[2:]
                found.append(words[0] if words else "")
        return found

    def run(self, script, *args, cwd=None, **extra):
        return subprocess.run([sys.executable, "-I", script, *args], cwd=cwd or self.work, env=self.env(**extra),
                              capture_output=True, text=True, timeout=60)

    def detect(self, **extra):
        return self.run(DETECT, **extra)

    def state(self, **extra):
        run = self.detect(**extra)
        assert run.returncode == 0, run.stderr
        return run.stdout.splitlines()[0].removeprefix("project: ")

    def merge_profile(self, text=None, files=None):
        """Commit factory.toml (and FILES, a name -> text mapping) to next and push it, so refs/remotes/origin/next
        holds the profile as a reviewed ref does."""
        for name, body in dict({"factory.toml": text or profile_text()}, **(files or {})).items():
            with open(os.path.join(self.work, name), "w", encoding="utf-8") as handle:
                handle.write(body)
            self.git("add", name)
        self.git("commit", "-q", "-m", "profile")
        self.git("push", "-q", "origin", "next")
        self.reset_log()

    def make_home(self, ref="refs/remotes/origin/next"):
        home = os.path.join(self.work, ".factory")
        os.makedirs(home, mode=0o700)
        os.chmod(home, 0o700)
        for name, body in ((".gitignore", "*\n"), ("source.toml", 'ref = "%s"\n' % ref)):
            with open(os.path.join(home, name), "w", encoding="utf-8") as handle:
                handle.write(body)
        return home

    def make_venv(self, home, recorded="-"):
        os.makedirs(os.path.join(home, "venv", "bin"))
        python = os.path.join(home, "venv", "bin", "python")
        with open(python, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\nexec %s "$@"\n' % sys.executable)
        os.chmod(python, 0o755)
        with open(os.path.join(home, "venv-installed.txt"), "w", encoding="utf-8") as handle:
            handle.write("requirements-sha256 %s\n" % recorded)

    def make_hooks(self, folder=None):
        folder = folder or os.path.join(self.work, ".git", "hooks")
        os.makedirs(folder, exist_ok=True)
        for hook in ("commit-msg", "pre-commit", "pre-push"):
            with open(os.path.join(folder, hook), "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\n")
            os.chmod(os.path.join(folder, hook), 0o755)

    def ready(self):
        self.merge_profile()
        home = self.make_home()
        self.make_venv(home)
        self.make_hooks()
        return home


class DetectTest(unittest.TestCase):
    def setUp(self):
        self.s = Scratch()
        self.addCleanup(self.s.cleanup)

    def test_a_folder_outside_any_repository_is_not_a_repository(self):
        outside = os.path.join(self.s.tmp, "plain")
        os.makedirs(outside)
        run = self.s.run(DETECT, cwd=outside)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout.splitlines()[0], "project: not a repository")
        self.assertIn("next: factory software project NAME", run.stdout)
        self.assertNotIn("question:", run.stdout)

    def test_a_bare_root_or_the_git_folder_is_not_a_worktree_and_gets_no_question(self):
        for folder in (self.s.origin, os.path.join(self.s.work, ".git")):
            run = self.s.run(DETECT, cwd=folder)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.splitlines()[0], "project: not a repository", folder)
            self.assertNotIn("question:", run.stdout)

    def test_a_bare_root_says_what_the_resolver_says_about_it(self):
        import factory_project
        with self.assertRaises(factory_project.NoWorktree) as raised: factory_project.locate(self.s.origin)
        self.assertIn("bare repository", str(raised.exception))
        self.assertIn("why: inside a repository but in no worktree", self.s.run(DETECT, cwd=self.s.origin).stdout)

    def test_the_home_folder_is_not_a_project_and_offers_nothing(self):
        self.s.git("init", "-q", cwd=self.s.home)
        out = self.s.run(DETECT, cwd=self.s.home).stdout
        self.assertEqual(out.splitlines()[0], "project: not a repository")
        for absent in ("question:", "init --defaults"): self.assertNotIn(absent, out)

    def test_a_repository_with_no_factory_toml(self):
        out = self.s.detect().stdout
        self.assertEqual(out.splitlines()[0], "project: no factory.toml")
        self.assertIn("next: factory software init --defaults FILE", out)

    def test_a_worktree_profile_that_is_not_at_the_reviewed_ref(self):
        with open(os.path.join(self.s.work, "factory.toml"), "w", encoding="utf-8") as handle:
            handle.write(profile_text())
        self.assertEqual(self.s.state(), "profile not at the reviewed ref")

    def test_an_unreadable_or_linked_worktree_profile_is_not_at_the_reviewed_ref(self):
        target = os.path.join(self.s.work, "factory.toml")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("not = [valid\n")
        self.assertEqual(self.s.state(), "profile not at the reviewed ref")

    def test_a_symlink_at_factory_toml_is_not_followed_even_when_its_target_is_valid_at_the_ref(self):
        self.s.merge_profile()
        target = os.path.join(self.s.work, "factory.toml")
        elsewhere = os.path.join(self.s.tmp, "elsewhere.toml")
        shutil.copy(target, elsewhere)
        os.unlink(target)
        os.symlink(elsewhere, target)
        self.assertEqual(self.s.state(), "profile not at the reviewed ref")

    def test_a_fifo_a_folder_or_a_too_deeply_nested_profile_is_not_at_the_reviewed_ref_and_exits_0(self):
        target = os.path.join(self.s.work, "factory.toml")
        os.mkfifo(target)
        run = self.s.detect()  # a FIFO would block the open for ever; run() stops it after 60 s
        self.assertEqual((run.returncode, run.stdout.splitlines()[0], "Traceback" in run.stderr),
                         (0, "project: profile not at the reviewed ref", False))
        os.unlink(target)
        os.mkdir(target)
        self.assertEqual(self.s.state(), "profile not at the reviewed ref")
        os.rmdir(target)
        deep = "deep = " + "[" * 5000 + "]" * 5000 + "\n"
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(profile_text(deep))
        run = self.s.detect()
        self.assertEqual((run.returncode, run.stdout.splitlines()[0], "Traceback" in run.stderr),
                         (0, "project: profile not at the reviewed ref", False))
        self.s.merge_profile(profile_text(deep))  # the same at the reviewed ref
        run = self.s.detect()
        self.assertEqual((run.returncode, run.stdout.splitlines()[0], "Traceback" in run.stderr),
                         (0, "project: profile not at the reviewed ref", False))

    def test_a_profile_at_the_reviewed_ref_with_no_home_is_runtime_home_missing(self):
        self.s.merge_profile()
        out = self.s.detect().stdout
        self.assertEqual(out.splitlines()[0], "project: runtime home missing")
        self.assertIn("pipeline/install.sh --project %s --profile-ref refs/remotes/origin/next" % self.s.work, out)

    def test_a_home_whose_ref_the_repository_does_not_hold_is_runtime_home_missing(self):
        self.s.merge_profile()
        self.s.make_home(ref="refs/remotes/origin/nowhere")
        self.assertEqual(self.s.state(), "runtime home missing")

    def test_a_tracked_home_is_runtime_home_missing_and_its_interpreter_is_never_run(self):
        self.s.merge_profile(profile_text('\n[python]\nimports = ["no_such_module_zz"]\n'))
        home = self.s.make_home()
        self.s.make_venv(home)
        ran = os.path.join(self.s.tmp, "ran")
        python = os.path.join(home, "venv", "bin", "python")
        with open(python, "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho ran >> "%s"\n' % ran)
        self.s.git("add", "-f", os.path.join(".factory", "source.toml"))
        run = self.s.detect()
        self.assertEqual(run.stdout.splitlines()[0], "project: runtime home missing")
        self.assertIn("tracked files", run.stdout)
        self.assertFalse(os.path.exists(ran))

    def test_a_home_with_no_venv_is_a_venv_gap(self):
        self.s.merge_profile()
        self.s.make_home()
        out = self.s.detect().stdout
        self.assertEqual(out.splitlines()[0], "project: venv gap")
        self.assertIn("venv: %s is missing" % os.path.join(self.s.work, ".factory", "venv"), out)

    def test_a_folder_or_a_non_program_at_venv_bin_python_is_a_venv_gap_with_no_traceback(self):
        self.s.merge_profile(profile_text('\n[python]\nimports = ["no_such_module_zz"]\n'))
        home = self.s.make_home()
        python = os.path.join(home, "venv", "bin", "python")
        os.makedirs(python)  # a folder is searchable, so `os.access(X_OK)` alone says it can run
        run = self.s.detect()
        self.assertEqual((run.returncode, run.stdout.splitlines()[0], "Traceback" in run.stderr), (0, "project: venv gap", False))
        self.assertIn("is missing", run.stdout)
        os.rmdir(python)
        with open(python, "w", encoding="utf-8") as handle:
            handle.write("#!/no/such/interpreter\n")
        os.chmod(python, 0o755)
        run = self.s.detect()
        self.assertEqual((run.returncode, run.stdout.splitlines()[0], "Traceback" in run.stderr), (0, "project: venv gap", False))
        self.assertIn("cannot run", run.stdout)

    def test_a_venv_that_cannot_import_a_declared_module_or_holds_a_stale_record_is_a_venv_gap(self):
        self.s.merge_profile(profile_text('\n[python]\nimports = ["no_such_module_zz"]\nrequirements = "req.txt"\n'),
                             files={"req.txt": "pytest==1\n"})
        home = self.s.make_home()
        self.s.make_venv(home, recorded="0" * 64)
        run = self.s.detect()
        self.assertEqual(run.stdout.splitlines()[0], "project: venv gap")
        self.assertIn("it cannot import no_such_module_zz", run.stdout)
        self.assertIn("another version of the requirements file", run.stdout)
        with open(os.path.join(home, "venv-installed.txt"), "w", encoding="utf-8") as handle:
            handle.write("requirements-sha256 %s\n" % hashlib.sha256(b"pytest==1\n").hexdigest())
        run = self.s.detect()
        self.assertNotIn("requirements file", run.stdout)
        self.assertIn("no_such_module_zz", run.stdout)

    def test_the_venv_gaps_read_as_new_project_check_reads_them(self):
        """detect does not call new-project.sh --check (it fetches); on a pinned commit, where that check does not
        fetch either, both give the same gap texts."""
        self.s.merge_profile(profile_text('\n[python]\nimports = ["no_such_module_zz"]\n'))
        home = self.s.make_home(ref=self.s.git("rev-parse", "HEAD"))
        self.s.make_venv(home, recorded="0" * 64)
        mine = [line for line in self.s.detect().stdout.splitlines() if line.startswith("why: ")][0][5:].split(" | ")
        run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "new_project.py"), "--check", self.s.work],
                             env=self.s.env(), capture_output=True, text=True)
        theirs = [line[len("gap: "):] for line in run.stdout.splitlines() if line.startswith("gap: ")]
        self.assertTrue(theirs, run.stdout + run.stderr)
        self.assertEqual(mine, theirs)

    def test_a_conforming_home_without_the_hook_stubs_is_hooks_missing(self):
        self.s.merge_profile()
        self.s.make_venv(self.s.make_home())
        out = self.s.detect().stdout
        self.assertEqual(out.splitlines()[0], "project: hooks missing")
        self.assertIn("pipeline/install_hooks.py %s --tip refs/remotes/origin/next" % self.s.work, out)

    def test_the_hooks_folder_is_what_core_hooks_path_names(self):
        self.s.merge_profile()
        self.s.make_venv(self.s.make_home())
        folder = os.path.join(self.s.tmp, "my-hooks")
        self.s.make_hooks(folder)
        self.assertEqual(self.s.state(), "hooks missing")  # .git/hooks is still empty
        self.s.git("config", "core.hooksPath", folder)
        self.assertEqual(self.s.state(), "ready")

    def test_a_core_hooks_path_with_a_tilde_is_read_as_git_reads_it(self):
        self.s.merge_profile()
        self.s.make_venv(self.s.make_home())
        self.s.make_hooks(os.path.join(self.s.home, "hooks"))
        self.s.git("config", "core.hooksPath", "~/hooks")
        self.assertEqual(self.s.state(), "ready")

    def test_each_missing_hook_is_hooks_missing_and_named(self):
        self.s.ready()
        folder = os.path.join(self.s.work, ".git", "hooks")
        for hook in HOOKS:
            path = os.path.join(folder, hook)
            os.rename(path, path + ".off")
            out = self.s.detect().stdout
            self.assertEqual(out.splitlines()[0], "project: hooks missing", hook)
            self.assertIn("%s: not a file in %s" % (hook, folder), out)
            os.rename(path + ".off", path)
        self.assertEqual(self.s.state(), "ready")

    def test_a_hook_that_is_not_executable_or_not_a_file_is_hooks_missing_because_git_ignores_it(self):
        self.s.ready()
        folder = os.path.join(self.s.work, ".git", "hooks")
        for hook in HOOKS:
            path = os.path.join(folder, hook)
            os.chmod(path, 0o644)
            out = self.s.detect().stdout
            self.assertEqual(out.splitlines()[0], "project: hooks missing", hook)
            self.assertIn("%s: not executable in %s" % (hook, folder), out)
            os.chmod(path, 0o755)
            os.rename(path, path + ".off")
            os.mkdir(path)
            self.assertEqual(self.s.state(), "hooks missing", hook)
            os.rmdir(path)
            os.rename(path + ".off", path)
        self.assertEqual(self.s.state(), "ready")

    def test_everything_in_place_is_ready(self):
        self.s.ready()
        out = self.s.detect().stdout
        self.assertEqual(out.splitlines()[0], "project: ready")
        self.assertIn("next: factory software resume", out)
        self.assertNotIn("question:", out)

    def test_each_state_wins_over_the_later_ones(self):
        """Hooks, a venv and a home all missing reads as no factory.toml, then each is supplied in turn."""
        self.s.make_hooks()
        seen = [self.s.state()]
        self.s.merge_profile()
        seen.append(self.s.state())
        home = self.s.make_home()
        seen.append(self.s.state())
        self.s.make_venv(home)
        seen.append(self.s.state())
        self.assertEqual(seen, ["no factory.toml", "runtime home missing", "venv gap", "ready"])

    def test_the_override_is_exactly_owner_session(self):
        def ask(**extra):
            return [line for line in self.s.detect(**extra).stdout.splitlines() if line.startswith("ask:")]
        self.assertEqual(ask(), ["ask: yes"])
        self.assertEqual(ask(FACTORY_SETUP="owner-session"), ["ask: no (FACTORY_SETUP=owner-session)"])
        for value in ("1", "yes", "true", "owner-session ", "Owner-Session", ""):
            self.assertEqual(ask(FACTORY_SETUP=value), ["ask: yes"], repr(value))

    def test_the_question_is_asked_for_a_state_that_needs_setting_up_unless_overridden(self):
        out = self.s.detect().stdout
        self.assertIn("question: Set the factory up in this project? it writes factory.toml, uncommitted", out)
        self.assertNotIn("question:", self.s.detect(FACTORY_SETUP="owner-session").stdout)

    def test_the_other_states_ask_a_question_that_says_nothing_is_written(self):
        self.s.merge_profile()
        out = self.s.detect().stdout
        self.assertEqual(out.splitlines()[0], "project: runtime home missing")
        self.assertIn("question: Set the factory up in this project? nothing is written; the commands that remain are "
                      "printed\n", out + "\n")
        self.assertNotIn("question:", self.s.detect(FACTORY_SETUP="owner-session").stdout)

    def test_two_runs_print_the_same_and_nothing_is_written(self):
        self.s.merge_profile()
        self.s.make_home()
        before = sorted((os.path.join(dirs, name), os.stat(os.path.join(dirs, name)).st_mtime_ns)
                        for dirs, _folders, names in os.walk(self.s.work) if ".git" + os.sep not in dirs + os.sep
                        for name in names)
        first, second = self.s.detect().stdout, self.s.detect().stdout
        self.assertEqual(first, second)
        after = sorted((os.path.join(dirs, name), os.stat(os.path.join(dirs, name)).st_mtime_ns)
                       for dirs, _folders, names in os.walk(self.s.work) if ".git" + os.sep not in dirs + os.sep
                       for name in names)
        self.assertEqual(before, after)

    def test_detect_runs_local_git_queries_only(self):
        """No fetch, push, ls-remote, commit or any other subcommand that reaches the network or writes."""
        self.s.ready()
        self.s.detect()
        used = set(self.s.subcommands())
        self.assertTrue(used)
        self.assertLessEqual(used, set(LOCAL_GIT), used)
        head = self.s.git("rev-parse", "HEAD")
        self.s.detect()
        self.assertEqual(self.s.git("rev-parse", "HEAD"), head)

    def test_detect_prints_no_secret(self):
        self.s.ready()
        self.s.git("remote", "set-url", "origin", "https://user:tok_SECRET_9@github.com/acme/widget.git")
        run = self.s.detect(GH_TOKEN="ghp_dummy_secret_1", FACTORY_TOKEN="ftok_dummy_secret_2", FACTORY_SETUP="x_secret_3")
        for value in ("tok_SECRET_9", "ghp_dummy_secret_1", "ftok_dummy_secret_2", "x_secret_3", "github.com"):
            self.assertNotIn(value, run.stdout + run.stderr)

    def test_bad_arguments_exit_2(self):
        self.assertEqual(self.s.run(DETECT, "--bogus").returncode, 2)


if __name__ == "__main__":
    unittest.main()
