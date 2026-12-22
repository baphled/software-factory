"""bundle.py install: every bundled Pi file is linked into a fixture HOME, safely. Nothing here touches the real
~/.pi or ~/dotagents: each spec runs the installer against a temporary HOME, and a git repository there stands in for
dotagents. The manifest and sources are this repository's own."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUNDLE = os.path.join(HERE, "bundle.py")
PI = os.path.join(ROOT, "templates", "pi")
SIGNER = os.path.join(PI, "agents", "factory-signer.md")
GUARDS = ("factory-home-guard", "live-checkout-guard")  # the bundled Pi guards, extensions/<name>.ts
ROLES = ("factory-reviewer", "factory-plan-reviewer")  # the bundled review roles, agents/<name>.md


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="bundle-install-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.agents = os.path.join(self.home, ".pi", "agent", "agents")
        self.signer = os.path.join(self.agents, "factory-signer.md")
        self.links = {
            os.path.join(self.home, ".local", "bin", "factory"): os.path.join(HERE, "factory.sh"),
            os.path.join(self.home, ".pi", "agent", "prompts", "factory.md"): os.path.join(PI, "factory.md"),
            os.path.join(self.home, ".pi", "agent", "skills", "software-factory", "SKILL.md"): os.path.join(PI, "SKILL.md"),
            self.signer: SIGNER,
            **{os.path.join(self.agents, n + ".md"): os.path.join(PI, "agents", n + ".md") for n in ROLES},
            **{os.path.join(self.home, ".pi", "agent", "extensions", n + ".ts"):
               os.path.join(PI, "extensions", n + ".ts") for n in GUARDS},
        }

    def env(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith(("GIT_", "FACTORY_"))}
        env.update(HOME=self.home, FACTORY_INSTALL_ALLOW_WORKTREE="1", GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
        return env

    def run_install(self, *args, env=None, root=None):
        extra = ["--root", root] if root else []
        return subprocess.run([sys.executable, "-I", BUNDLE, "install", *args, *extra], capture_output=True,
                              text=True, env=env or self.env(), timeout=120)

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env(), check=True, capture_output=True,
                              text=True).stdout.strip()

    def dotagents(self, tracked_text=None):
        """A git repository holding agents/, linked in as ~/.pi/agent/agents, as dotagents is."""
        repo = os.path.join(self.tmp, "dotagents")
        os.makedirs(os.path.join(repo, "agents"))
        self.git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "agents", "keep.md"), "keep\n")
        if tracked_text is not None:
            write(os.path.join(repo, "agents", "factory-signer.md"), tracked_text)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "first")
        os.makedirs(os.path.dirname(self.agents))
        os.symlink(os.path.join(repo, "agents"), self.agents)
        return repo

    def assert_linked(self):
        for dst, src in self.links.items():
            self.assertTrue(os.path.islink(dst), dst)
            self.assertEqual(os.path.realpath(dst), os.path.realpath(src), dst)

    def test_it_links_the_command_and_every_bundled_pi_file_and_a_second_run_changes_nothing(self):
        first = self.run_install()
        self.assertEqual((first.returncode, first.stderr), (0, ""))
        self.assert_linked()
        second = self.run_install()
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertNotIn("linked", second.stdout)
        self.assertEqual(second.stdout.count("ok "), len(self.links))

    def test_a_folder_that_is_a_link_is_written_through_and_stays_a_link(self):
        repo = self.dotagents()
        run = self.run_install()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        inside = os.path.join(repo, "agents", "factory-signer.md")
        self.assertEqual(os.path.realpath(inside), SIGNER)
        self.assertIn("?? agents/factory-signer.md", self.git(repo, "status", "--porcelain"))  # nor staged

    def test_a_tracked_modified_file_is_refused_without_force_naming_its_status(self):
        repo = self.dotagents(tracked_text="tracked\n")
        write(os.path.join(repo, "agents", "factory-signer.md"), "tracked and edited\n")
        run = self.run_install()
        self.assertEqual(run.returncode, 1)
        self.assertIn(" M agents/factory-signer.md", run.stderr)
        self.assertEqual(read(self.signer), "tracked and edited\n")

    def test_a_git_that_cannot_answer_refuses_a_differing_file_and_force_still_replaces_it(self):
        stub = os.path.join(self.tmp, "stub")
        write(os.path.join(stub, "git"), "#!/bin/sh\necho boom >&2\nexit 1\n")
        os.chmod(os.path.join(stub, "git"), 0o755)
        env = dict(self.env(), PATH=stub + os.pathsep + os.environ["PATH"])
        write(self.signer, "mine\n")
        run = self.run_install(env=env)
        self.assertEqual(run.returncode, 1)
        self.assertIn("boom", run.stderr)
        self.assertEqual(self.run_install("--force", env=env).returncode, 0)

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_a_write_that_fails_after_an_earlier_one_exits_1_and_keeps_the_finished_links(self):
        prompts = os.path.join(self.home, ".pi", "agent", "prompts")
        os.makedirs(prompts)
        os.chmod(prompts, 0o500)
        self.addCleanup(os.chmod, prompts, 0o700)
        run = self.run_install()
        self.assertEqual(run.returncode, 1)
        self.assertTrue(os.path.islink(os.path.join(self.home, ".local", "bin", "factory")))

    def test_a_failing_bundle_check_stops_install_with_nothing_written(self):
        root = os.path.join(self.tmp, "src")
        shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git"))
        os.unlink(os.path.join(root, "templates", "pi", "factory.md"))
        run = self.run_install(root=root)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(os.listdir(self.home), [])

    def test_force_replaces_a_differing_file_and_prints_its_git_status_line(self):
        repo = self.dotagents(tracked_text="tracked\n")
        write(os.path.join(repo, "agents", "factory-signer.md"), "edited\n")
        run = self.run_install("--force")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertIn(" M agents/factory-signer.md", run.stdout)
        self.assertEqual(os.path.realpath(self.signer), SIGNER)
        self.assertIn("T agents/factory-signer.md", self.git(repo, "status", "--porcelain"))  # left for its owner

    def test_a_regular_file_with_the_bundles_bytes_is_replaced_by_the_link_without_force(self):
        repo = self.dotagents()
        shutil.copy(SIGNER, os.path.join(repo, "agents", "factory-signer.md"))  # untracked, identical
        run = self.run_install()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assert_linked()

    def test_a_link_of_its_own_left_dangling_is_replaced_and_another_link_is_not(self):
        os.makedirs(self.agents)
        os.symlink(os.path.join(PI, "agents", "renamed-away.md"), self.signer)
        self.assertEqual(self.run_install().returncode, 0)
        os.unlink(self.signer)
        os.symlink(os.path.join(self.tmp, "elsewhere.md"), self.signer)
        run = self.run_install()
        self.assertEqual(run.returncode, 1)

    def test_a_folder_at_a_target_is_refused_even_with_force_and_nothing_else_is_written(self):
        os.makedirs(self.signer)
        run = self.run_install("--force")
        self.assertEqual(run.returncode, 1)
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".local", "bin", "factory")))

    def test_a_linked_worktree_is_refused_and_nothing_is_written(self):
        main = os.path.join(self.tmp, "main")
        os.makedirs(main)
        self.git(main, "init", "-q", "-b", "main")
        self.git(main, "commit", "-q", "--allow-empty", "-m", "first")
        linked = os.path.join(self.tmp, "linked")
        self.git(main, "worktree", "add", "-q", linked)
        env = self.env()
        del env["FACTORY_INSTALL_ALLOW_WORKTREE"]
        run = self.run_install(env=env, root=linked)
        self.assertEqual(run.returncode, 1)
        self.assertIn("linked worktree", run.stderr)
        self.assertEqual(os.listdir(self.home), [])

    def test_the_live_worktree_of_a_bare_repository_may_install_but_one_of_a_plain_repository_may_not(self):
        bare = os.path.join(self.tmp, "proj.git")
        seed = os.path.join(self.tmp, "seed")
        os.makedirs(seed)
        self.git(seed, "init", "-q", "-b", "main")
        self.git(seed, "commit", "-q", "--allow-empty", "-m", "first")
        self.git(self.tmp, "clone", "-q", "--bare", seed, bare)
        live = os.path.join(bare, "live")
        self.git(bare, "worktree", "add", "-q", "--detach", live)
        env = self.env()
        del env["FACTORY_INSTALL_ALLOW_WORKTREE"]
        self.assertNotIn("linked worktree", self.run_install(env=env, root=live).stderr)
        other = os.path.join(bare, "wt-other")
        self.git(bare, "worktree", "add", "-q", "--detach", other)
        self.assertIn("linked worktree", self.run_install(env=env, root=other).stderr)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        self.git(plain, "init", "-q", "-b", "main")
        self.git(plain, "commit", "-q", "--allow-empty", "-m", "first")
        self.git(plain, "worktree", "add", "-q", "--detach", os.path.join(plain, "live"))
        self.assertIn("linked worktree", self.run_install(env=env, root=os.path.join(plain, "live")).stderr)


if __name__ == "__main__":
    unittest.main()
