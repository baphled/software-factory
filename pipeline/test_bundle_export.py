"""bundle.py export (factory software export): copies one runtime's bundle into a folder, on temporary folders only."""
import hashlib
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
SKILL = ".pi/agent/skills/software-factory/SKILL.md"
GUARDS = ("factory-home-guard", "live-checkout-guard")  # the bundled Pi guards, extensions/<name>.ts
ROLES = ("factory-reviewer", "factory-plan-reviewer")  # the bundled review roles, agents/<name>.md


class BundleExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="bundle-export-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home, self.out = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "out")
        os.makedirs(os.path.join(self.home, ".pi"))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FACTORY_"))}
        self.env["HOME"] = self.home

    def export(self, *args, dest=None, root=ROOT):
        return subprocess.run([sys.executable, "-I", BUNDLE, "export", dest or self.out, "--root", root, *args],
                              capture_output=True, text=True, env=self.env, timeout=120)

    def files(self, folder=None):
        top = folder or self.out
        return sorted(os.path.relpath(os.path.join(base, name), top) for base, _, names in os.walk(top) for name in names)

    def test_pi_export_is_copies_in_the_runtime_layout_with_a_manifest_and_sums(self):
        self.assertEqual(self.export().returncode, 0)
        names = self.files()
        self.assertEqual(names, sorted([".pi/agent/agents/factory-signer.md", ".pi/agent/prompts/factory.md", SKILL,
                                        *[".pi/agent/agents/%s.md" % n for n in ROLES],
                                        *[".pi/agent/extensions/%s.ts" % n for n in GUARDS],
                                        "SHA256SUMS", "bundle.json"]))
        self.assertFalse(any(os.path.islink(os.path.join(self.out, name)) for name in names))
        with open(os.path.join(ROOT, "templates", "pi", "SKILL.md"), "rb") as source, \
                open(os.path.join(self.out, SKILL), "rb") as copy:
            self.assertEqual(source.read(), copy.read())
        with open(os.path.join(self.out, "SHA256SUMS"), encoding="utf-8") as handle:
            sums = dict(line.split("  ", 1)[::-1] for line in handle.read().splitlines())
        self.assertEqual(sorted(sums), [n for n in names if n not in ("SHA256SUMS", "bundle.json")])
        for name, digest in sums.items():
            with open(os.path.join(self.out, name), "rb") as handle:
                self.assertEqual(digest, hashlib.sha256(handle.read()).hexdigest())
        with open(os.path.join(self.out, "bundle.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["schema"], "software-factory-bundle-v1")
        self.assertEqual({e["name"] for e in manifest["files"]},
                         {"software-factory", "factory", "factory-signer", *ROLES, *GUARDS})
        self.assertTrue(all(list(e["targets"]) == ["pi"] for e in manifest["files"]))
        self.assertIn("provider-lanes", {e["name"] for e in manifest["external"]})

    def test_a_differing_file_is_refused_without_force_and_nothing_else_is_written(self):
        os.makedirs(os.path.dirname(os.path.join(self.out, SKILL)))
        with open(os.path.join(self.out, SKILL), "w", encoding="utf-8") as handle:
            handle.write("mine")
        run = self.export()
        self.assertEqual((run.returncode, self.files()), (1, [SKILL]))
        self.assertIn(SKILL, run.stderr)
        self.assertEqual(self.export("--force").returncode, 0)
        self.assertEqual(self.export().returncode, 0)
        with open(os.path.join(self.out, SKILL), "rb") as copy, \
                open(os.path.join(ROOT, "templates", "pi", "SKILL.md"), "rb") as source:
            self.assertEqual(copy.read(), source.read())

    def test_a_symlinked_folder_or_file_in_the_folder_never_writes_outside_it(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(os.path.join(self.out, ".pi"))
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.out, ".pi", "agent"))
        for force in ([], ["--force"]):
            self.assertEqual(self.export(*force).returncode, 1)
            self.assertEqual(os.listdir(outside), [])
        os.unlink(os.path.join(self.out, ".pi", "agent"))
        os.makedirs(os.path.join(self.out, ".pi", "agent", "agents"))
        victim = os.path.join(outside, "victim")
        with open(victim, "w", encoding="utf-8") as handle:
            handle.write("keep")
        os.symlink(victim, os.path.join(self.out, ".pi", "agent", "agents", "factory-signer.md"))
        self.assertEqual(self.export().returncode, 1)
        self.assertEqual(self.export("--force").returncode, 0)
        with open(victim, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep")

    def test_a_folder_inside_or_holding_a_runtime_home_or_the_checkout_is_refused_and_not_created(self):
        for inside in (os.path.join(self.home, ".pi", "x"), os.path.join(self.home, ".config", "opencode"),
                       os.path.join(ROOT, "export-fixture-never-made")):
            self.assertEqual((self.export(dest=inside).returncode, os.path.exists(inside)), (1, False), inside)
        self.assertEqual((self.export(dest=self.home).returncode, os.listdir(self.home)), (1, [".pi"]))

    def test_a_dir_that_is_a_file_and_a_fifo_at_a_destination_are_refused_in_a_line(self):
        os.makedirs(self.out)
        os.mkfifo(fifo := os.path.join(self.out, "SHA256SUMS"))
        for force in ([], ["--force"]):
            self.assertEqual((self.export(*force).returncode, os.path.isfile(fifo)), (1, False))
        shutil.rmtree(self.out)
        open(self.out, "w").close()
        run = self.export()
        self.assertEqual((run.returncode, run.stderr.startswith("refused"), "Traceback" in run.stderr), (1, True, False))

    def test_claude_gets_no_agent_and_codex_only_the_skill(self):
        self.assertEqual(self.export("--runtime", "claude").returncode, 0)
        self.assertEqual(self.files(), [".claude/commands/factory.md", ".claude/skills/software-factory/SKILL.md",
                                        "SHA256SUMS", "bundle.json"])
        shutil.rmtree(self.out)
        self.assertEqual(self.export("--runtime", "codex").returncode, 0)
        self.assertEqual(self.files(), [".codex/skills/software-factory/SKILL.md", "SHA256SUMS", "bundle.json"])
        self.assertEqual(self.export("--runtime", "nothing").returncode, 2)

    def test_a_failing_bundle_check_exports_nothing(self):
        root = os.path.join(self.tmp, "root")
        shutil.copytree(os.path.join(ROOT, "templates", "pi"), os.path.join(root, "templates", "pi"))
        shutil.copyfile(os.path.join(ROOT, "factory.toml"), os.path.join(root, "factory.toml"))
        with open(os.path.join(root, "templates", "pi", "SKILL.md"), "a", encoding="utf-8") as handle:
            handle.write("\nsk-ant-x\n")
        run = self.export(root=root)
        self.assertEqual(run.returncode, 1)
        self.assertFalse(os.path.exists(self.out))
