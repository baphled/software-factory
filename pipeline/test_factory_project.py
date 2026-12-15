"""factory_project.py: the project a verb serves, from git alone. Each spec builds repositories under a temporary
folder (never the real HOME or workspace), runs the resolver as a command and reads its one line."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCRIPT = os.path.join(HERE, "factory_project.py")
EXAMPLE = os.path.join(HERE, "testdata", "example-profile.toml")
SLUG = "example/project"
URL = "git@github.com:%s.git" % SLUG


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="factory-project-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.projects = os.path.join(self.tmp, "Projects")
        os.makedirs(self.home)
        os.makedirs(self.projects)

    def env(self, **extra):
        env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "FACTORY_"))}
        env.update(HOME=self.home, FACTORY_PROJECTS=self.projects, GIT_CEILING_DIRECTORIES=self.tmp,
                   GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t",
                   GIT_AUTHOR_EMAIL="t@localhost", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
        env.update(extra)
        return env

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env(), check=True, capture_output=True,
                              text=True).stdout.strip()

    def plain(self, name="widget", url=URL, profile=True, slug=SLUG):
        """A plain checkout under Projects whose origin is URL and whose origin/next holds a profile."""
        path = os.path.join(self.projects, name)
        os.makedirs(path)
        self.git(path, "init", "-q", "-b", "next")
        if url:
            self.git(path, "remote", "add", "origin", url)
        if profile:
            with open(EXAMPLE, encoding="utf-8") as handle:
                text = handle.read().replace('slug = "example/project"', 'slug = "%s"' % slug)
            with open(os.path.join(path, "factory.toml"), "w", encoding="utf-8") as handle:
                handle.write(text)
            self.git(path, "add", "factory.toml")
        self.git(path, "commit", "-q", "--allow-empty", "-m", "first")
        self.git(path, "update-ref", "refs/remotes/origin/next", "HEAD")
        return path

    def run_in(self, cwd, *args, **extra):
        return subprocess.run([sys.executable, "-I", SCRIPT, "--start", cwd, *args], env=self.env(**extra),
                              capture_output=True, text=True, timeout=60)

    def refused(self, run, *words):
        self.assertEqual((run.returncode, run.stdout), (2, ""), run.stderr)
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        for word in words:
            self.assertIn(word, run.stderr)


class ResolveTest(Scratch):
    def test_a_plain_checkout_is_named_by_its_slug_not_its_folder(self):
        path = self.plain(name="a-different-folder-name")
        run = self.run_in(path)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines()[0], "project: " + SLUG)
        self.assertIn("worktree: " + path, run.stdout)
        self.assertIn("home: " + os.path.join(path, ".factory"), run.stdout)

    def test_a_linked_worktree_and_a_detached_head_serve_the_same_project(self):
        path = self.plain()
        linked = os.path.join(self.tmp, "wt")
        self.git(path, "worktree", "add", "-q", "--detach", linked)
        run = self.run_in(linked, "--print", "slug")
        self.assertEqual((run.returncode, run.stdout), (0, SLUG + "\n"), run.stderr)
        self.assertEqual(self.run_in(linked, "--print", "worktree").stdout, linked + "\n")

    def test_a_bare_repository_with_the_slug_is_the_same_project_through_project(self):
        path = self.plain()
        bare = os.path.join(self.projects, "widget-bare.git")
        self.git(self.tmp, "clone", "-q", "--bare", path, bare)
        self.git(bare, "remote", "set-url", "origin", URL)
        self.git(bare, "update-ref", "refs/remotes/origin/next", "HEAD")
        run = self.run_in(bare, "--project", SLUG, "--print", "slug")
        self.assertEqual((run.returncode, run.stdout), (0, SLUG + "\n"), run.stderr)
        self.refused(self.run_in(bare), "bare repository")

    def test_two_homes_for_one_slug_name_the_one_used(self):
        path = self.plain()
        other = self.plain(name="widget-copy")
        self.assertEqual(self.run_in(path, "--print", "note").stdout,
                         "home: %s (also %s)\n" % (os.path.join(path, ".factory"), os.path.join(other, ".factory")))

    def test_factory_home_wins_and_names_no_second_home(self):
        path = self.plain()
        self.plain(name="widget-copy")
        elsewhere = os.path.join(self.tmp, "elsewhere")
        self.assertEqual(self.run_in(path, "--print", "home", FACTORY_HOME=elsewhere).stdout, elsewhere + "\n")
        self.assertEqual(self.run_in(path, "--print", "note", FACTORY_HOME=elsewhere).stdout, "\n")

    def test_the_plan_folder_is_the_profiles_evidence_root_unless_set(self):
        path = self.plain()
        self.assertEqual(self.run_in(path, "--print", "plan").stdout, os.path.join(self.home, "evidence") + "\n")
        self.assertEqual(self.run_in(path, "--print", "plan", FACTORY_PLAN_HOME="/plans").stdout, "/plans\n")

    def test_project_and_factory_project_serve_a_folder_that_is_in_no_project(self):
        self.plain()
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        for run in (self.run_in(elsewhere, "--project", SLUG), self.run_in(elsewhere, FACTORY_PROJECT=SLUG)):
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.splitlines()[0], "project: %s (from --project)" % SLUG)

    def test_project_names_a_third_project_from_inside_another(self):
        mine = self.plain()
        self.plain(name="gadget", url="git@github.com:acme/gadget.git", slug="acme/gadget")
        run = self.run_in(mine, "--project", "acme/gadget", "--print", "slug")
        self.assertEqual((run.returncode, run.stdout), (0, "acme/gadget\n"), run.stderr)

    def test_project_picks_the_repository_holding_a_home_bare_first_and_names_it(self):
        first, second = self.plain(name="a-plain"), self.plain(name="c-copy")
        bare = os.path.join(self.projects, "b-bare.git")
        self.git(self.tmp, "clone", "-q", "--bare", first, bare)
        self.git(bare, "remote", "set-url", "origin", URL)
        self.git(bare, "update-ref", "refs/remotes/origin/next", "HEAD")
        os.makedirs(os.path.join(second, ".factory"))
        self.assertIn("root: " + second, self.run_in(self.home, "--project", SLUG).stdout)
        for held in (first, bare):
            os.makedirs(os.path.join(held, ".factory"))
        run = self.run_in(self.home, "--project", SLUG, "--print", "home")
        self.assertEqual(run.stdout, os.path.join(bare, ".factory") + "\n", run.stderr)

    def test_project_matching_no_repository_says_so(self):
        self.refused(self.run_in(self.plain(), "--project", "acme/none"), "no project acme/none under", self.projects)

    def test_the_resolver_writes_nothing(self):
        path = self.plain()
        before = subprocess.run(["find", self.tmp, "-newer", SCRIPT], capture_output=True, text=True).stdout
        self.run_in(path)
        self.run_in(self.home)
        self.assertEqual(subprocess.run(["find", self.tmp, "-newer", SCRIPT], capture_output=True, text=True).stdout,
                         before)
        self.assertEqual(os.listdir(self.home), [])
        self.assertEqual(self.git(path, "status", "--porcelain"), "")


class RefusalTest(Scratch):
    def test_a_folder_in_no_worktree_is_refused_with_no_fallback(self):
        folder = os.path.join(self.tmp, "nowhere")
        os.makedirs(folder)
        self.plain()
        self.refused(self.run_in(folder), "not a git worktree")

    def test_the_home_folder_is_refused_and_no_profile_is_offered(self):
        self.git(self.home, "init", "-q")
        run = self.run_in(self.home)
        self.refused(run, "home folder")
        self.assertNotIn("factory.toml", run.stderr)

    def test_a_repository_with_no_origin_is_refused(self):
        self.refused(self.run_in(self.plain(url=None)), "no remote 'origin'")

    def test_an_origin_with_no_owner_name_is_refused_without_printing_it(self):
        run = self.run_in(self.plain(url="/srv/git/secret-token-path.git"))
        self.refused(run, "no owner/name")
        self.assertNotIn("secret-token", run.stderr)

    def test_a_repository_with_no_factory_toml_is_not_a_factory_project(self):
        run = self.run_in(self.plain(profile=False))
        self.refused(run, "not a factory project: " + SLUG, "refs/remotes/origin/next")
        self.assertNotIn("FACTORY_HOME", run.stderr)

    def test_a_profile_slug_that_differs_from_the_origin_is_refused(self):
        self.refused(self.run_in(self.plain(slug="acme/other")), "names acme/other", "origin names " + SLUG)

    def test_a_bad_project_value_is_refused_before_any_path_is_built(self):
        path = self.plain()
        for bad in ("-x/y", "a/b\nc", "a/../b", "a b/c", 'a/"b', "a/b/c", "../x"):
            self.refused(self.run_in(path, "--project=" + bad), "owner/name")

    def test_an_origin_with_a_quote_or_a_newline_is_refused(self):
        for url in ('git@github.com:ex"ample/project.git', "git@github.com:example/pro\nject.git"):
            path = self.plain(name="x%d" % len(os.listdir(self.projects)), url="git@github.com:example/p.git")
            self.git(path, "config", "remote.origin.url", url)
            self.refused(self.run_in(path), "no owner/name")

    def test_git_missing_is_one_line_and_no_traceback(self):
        path = self.plain()
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        self.refused(self.run_in(path, PATH=bin_dir), "git")

    def test_every_git_call_the_resolver_makes_is_bounded_and_a_hang_is_one_line(self):
        import factory_project
        import profile
        path, seen, real = self.plain(), [], profile.git
        self.addCleanup(setattr, profile, "git", real)
        profile.git = lambda *a, **k: (seen.append(k.get("timeout")), real(*a, **k))[1]
        factory_project.resolve(path, projects=self.projects)
        self.assertEqual(set(seen), {factory_project.TIMEOUT})
        def hang(*args, **kwargs):
            if args[0] == "ls-tree":
                raise subprocess.TimeoutExpired("git", kwargs["timeout"])
            return real(*args, **kwargs)
        profile.git = hang
        with self.assertRaises(factory_project.Refusal) as caught:
            factory_project.resolve(path, projects=self.projects)
        self.assertIn("did not answer", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
