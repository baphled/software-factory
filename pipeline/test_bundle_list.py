"""bundle.py list (factory software bundle): each bundled file's state per runtime, read-only, on a temporary HOME.
The install fixes sit here too."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUNDLE = os.path.join(HERE, "bundle.py")
SIGNER = os.path.join(ROOT, "templates", "pi", "agents", "factory-signer.md")


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class BundleListTest(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="bundle-list-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.signer = os.path.join(self.home, ".pi", "agent", "agents", "factory-signer.md")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FACTORY_"))}
        self.env.update(HOME=self.home, FACTORY_INSTALL_ALLOW_WORKTREE="1")

    def run_bundle(self, verb, *args):
        return subprocess.run([sys.executable, "-I", BUNDLE, verb, *args], capture_output=True, text=True,
                              env=self.env, timeout=120)

    def copy(self):
        os.makedirs(os.path.dirname(self.signer))
        shutil.copyfile(SIGNER, self.signer)

    def line(self, name):
        return next(row for row in self.run_bundle("list").stdout.splitlines() if " %s " % name in row)

    def test_no_pi_home_shows_no_runtime_for_every_file(self):
        run = self.run_bundle("list")
        self.assertEqual(run.returncode, 0)
        self.assertIn("agent factory-signer pi no runtime", run.stdout)
        self.assertIn("skill software-factory pi no runtime", run.stdout)
        self.assertIn("external provider-lanes: describes this workstation's model lanes", run.stdout)
        self.assertEqual(self.run_bundle("list", "--check").returncode, 0)

    def test_a_home_without_the_file_shows_missing_and_check_exits_1(self):
        os.makedirs(os.path.join(self.home, ".pi"))
        self.assertEqual(self.line("factory-signer"), "agent factory-signer pi missing")
        self.assertEqual(self.run_bundle("list", "--check").returncode, 1)

    def test_a_link_to_the_source_is_linked_and_an_identical_copy_is_same(self):
        os.makedirs(os.path.dirname(self.signer))
        os.symlink(SIGNER, self.signer)
        self.assertEqual(self.line("factory-signer"), "agent factory-signer pi linked")
        os.unlink(self.signer)
        shutil.copyfile(SIGNER, self.signer)
        self.assertEqual(self.line("factory-signer"), "agent factory-signer pi same")

    def test_a_one_byte_change_differs_with_the_hash_and_check_exits_1(self):
        self.copy()
        with open(self.signer, "ab") as handle:
            handle.write(b"x")
        with open(self.signer, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()[:12]
        self.assertEqual(self.line("factory-signer"), "agent factory-signer pi differs " + digest)
        self.assertEqual(self.run_bundle("list", "--check").returncode, 1)

    @unittest.skipIf(os.geteuid() == 0, "root reads anything")
    def test_an_unreadable_target_is_differs_unreadable(self):
        self.copy()
        os.chmod(self.signer, 0)
        self.assertEqual(self.line("factory-signer"), "agent factory-signer pi differs unreadable")

    def test_an_unreadable_manifest_exits_2_even_under_check(self):
        run = self.run_bundle("list", "--check", "--root", self.home)
        self.assertEqual((run.returncode, run.stdout), (2, ""))

    def test_install_refuses_a_file_for_a_parent_for_a_parent_writing_nothing(self):
        put(os.path.join(self.home, ".pi", "agent", "prompts"), "a file, not a folder\n")
        run = self.run_bundle("install")
        self.assertEqual(run.returncode, 1)
        self.assertIn("not a folder", run.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".local", "bin", "factory")))

    @unittest.skipIf(os.geteuid() == 0, "root reads anything")
    def test_install_refuses_an_unreadable_differing_target_instead_of_raising(self):
        put(self.signer, "mine\n")
        os.chmod(self.signer, 0)
        run = self.run_bundle("install")
        self.assertEqual(run.returncode, 1)
        self.assertNotIn("Traceback", run.stderr)

    def test_a_relative_dangling_link_through_a_linked_folder_is_replaced_as_the_installers_own(self):
        real = os.path.join(self.home, "elsewhere", "agents")
        os.makedirs(real)
        os.makedirs(os.path.join(self.home, ".pi", "agent"))
        os.symlink(real, os.path.join(self.home, ".pi", "agent", "agents"))
        os.symlink(os.path.relpath(os.path.join(ROOT, "templates", "pi", "agents", "gone.md"), real),
                   os.path.join(real, "factory-signer.md"))
        run = self.run_bundle("install")
        self.assertEqual((run.returncode, run.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
