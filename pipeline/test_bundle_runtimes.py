"""bundle.py with the Claude Code and opencode runtimes: the skill and the command reach both, an agent does not, and
an absent runtime is reported and never created. Each spec runs on a temporary HOME: nothing here touches the real
~/.claude, ~/.config/opencode, ~/.pi or ~/dotagents."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUNDLE = os.path.join(HERE, "bundle.py")
PI = os.path.realpath(os.path.join(ROOT, "templates", "pi"))
OTHER = {"claude": ".claude", "opencode": os.path.join(".config", "opencode")}
GIVEN = {"skills/software-factory/SKILL.md": "SKILL.md", "commands/factory.md": "commands/factory.md"}


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class OtherRuntimesTest(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="bundle-runtimes-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.opencode = os.path.join(self.home, OTHER["opencode"])
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FACTORY_"))}
        self.env.update(HOME=self.home, FACTORY_INSTALL_ALLOW_WORKTREE="1", GIT_CONFIG_GLOBAL="/dev/null",
                        GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")

    def run_bundle(self, *args):
        return subprocess.run([sys.executable, "-I", BUNDLE, *args], capture_output=True, text=True,
                              env=self.env, timeout=120)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.opencode, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def home_of(self, *runtimes):
        for runtime in runtimes:
            os.makedirs(os.path.join(self.home, OTHER[runtime]))

    def test_both_runtimes_get_the_skill_and_the_command_as_links_and_a_second_run_changes_nothing(self):
        self.home_of("claude", "opencode")
        first = self.run_bundle("install")
        self.assertEqual((first.returncode, first.stderr), (0, ""))
        for folder in OTHER.values():
            for name, source in GIVEN.items():
                self.assertTrue(os.path.islink(os.path.join(self.home, folder, name)))
                self.assertEqual(os.path.realpath(os.path.join(self.home, folder, name)), os.path.join(PI, source))
        second = self.run_bundle("install")
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertNotIn("linked", second.stdout)

    def test_an_absent_runtime_is_reported_and_never_created(self):
        for present in ((), ("opencode",)):
            with self.subTest(present):
                shutil.rmtree(self.home)
                os.makedirs(self.home)
                self.home_of(*present)
                run = self.run_bundle("install")
                self.assertEqual((run.returncode, run.stderr), (0, ""))
                self.assertTrue(os.path.isdir(os.path.join(self.home, ".pi")))  # the one home install still makes
                for runtime, folder in OTHER.items():
                    self.assertEqual(os.path.isdir(os.path.join(self.home, folder)), runtime in present)
                    self.assertEqual("no runtime %s" % runtime in run.stdout, runtime not in present)
                if present:
                    link = os.path.join(self.home, OTHER[present[0]], "commands", "factory.md")
                    self.assertTrue(os.path.islink(link))

    def test_no_agent_is_installed_into_another_runtime(self):
        self.home_of("claude", "opencode")
        self.assertEqual(self.run_bundle("install").returncode, 0)
        for folder in OTHER.values():
            self.assertTrue(os.path.islink(os.path.join(self.home, folder, "skills", "software-factory", "SKILL.md")))
            self.assertFalse(os.path.lexists(os.path.join(self.home, folder, "agents")))
        with open(os.path.join(PI, "bundle.json"), encoding="utf-8") as handle:
            agents = [list(entry["targets"]) for entry in json.load(handle)["files"] if entry["kind"] == "agent"]
        self.assertEqual(agents, [["pi"]] * len(agents))

    def test_the_command_is_the_prompt_with_arguments(self):
        self.assertEqual(read(os.path.join(PI, "commands", "factory.md")),
                         read(os.path.join(PI, "factory.md")).replace("${@:-resume}", "$ARGUMENTS"))

    def test_list_shows_each_runtime_and_check_follows_a_missing_file(self):
        self.home_of("claude")
        run = self.run_bundle("list")
        self.assertEqual(run.returncode, 0)
        for line in ("skill software-factory claude missing", "command factory-command claude missing",
                     "skill software-factory opencode no runtime", "command factory-command opencode no runtime"):
            self.assertIn(line, run.stdout)
        self.assertNotIn("factory-signer claude", run.stdout)
        self.assertEqual(self.run_bundle("list", "--check").returncode, 1)

    def test_an_edited_tracked_file_in_the_opencode_repository_is_refused_naming_its_status(self):
        self.home_of("claude", "opencode")
        self.git("init", "-q", "-b", "main")
        edited = os.path.join(self.opencode, "commands", "factory.md")
        put(edited, "tracked\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "first")
        put(edited, "tracked and edited\n")
        run = self.run_bundle("install")
        self.assertEqual(run.returncode, 1)
        self.assertIn(" M commands/factory.md", run.stderr)
        self.assertEqual(read(edited), "tracked and edited\n")
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".claude", "commands")))  # nothing written anywhere
        forced = self.run_bundle("install", "--force")
        self.assertEqual((forced.returncode, forced.stderr), (0, ""))
        self.assertIn(" M commands/factory.md", forced.stdout)
        self.assertEqual(os.path.realpath(edited), os.path.join(PI, "commands", "factory.md"))

    def test_a_refused_target_in_one_runtime_writes_nothing_in_another(self):
        put(os.path.join(self.home, ".claude", "commands", "factory.md"), "mine\n")
        self.home_of("opencode")
        run = self.run_bundle("install")
        self.assertEqual(run.returncode, 1)
        self.assertIn("differs", run.stderr)
        for unwritten in (os.path.join(self.opencode, "commands"), os.path.join(self.home, ".local")):
            self.assertFalse(os.path.lexists(unwritten))

    def test_an_argument_a_verb_does_not_take_exits_2_and_writes_nothing(self):
        out = os.path.join(self.home, "out")
        for args in (("install", out), ("install", "--check"), ("list", out), ("list", "--runtime", "claude"),
                     ("export", out, "--check")):
            with self.subTest(args):
                self.assertEqual(self.run_bundle(*args).returncode, 2)
                self.assertFalse(os.path.lexists(out) or os.path.lexists(os.path.join(self.home, ".local")))


if __name__ == "__main__":
    unittest.main()
