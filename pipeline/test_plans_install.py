"""Specs (a) to (f) for plans_install.py: the installer writes the validator the gate reads and the index that pins
it, refuses off-shape patterns and changed plan bytes, and moves the pin only on --ack-validator.

Each spec runs the installer as a command on a scratch project: a copy of pipeline/testdata/blank-profile.toml whose
evidence root is a temporary folder and whose `admission.policy` names this repository's admission-policy.json,
committed, with the home beside the worktree and source.toml pinned to that commit. The specs import only `profile`
from the repository (never signers/ or runner/), so they run in the pipeline job, and write nothing of this
repository and nothing outside their temporary folder.
"""
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import validate_plan  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLANK = os.path.join(ROOT, "pipeline", "testdata", "blank-profile.toml")
INSTALLER = os.path.join(ROOT, "pipeline", "plans_install.py")
COMMIT = ("-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t")

with open(os.path.join(ROOT, "admission-policy.json"), encoding="utf-8") as handle:
    POLICY = json.load(handle)["plan"]

FIELD_TEXT = {"Kind": "implementation", "Readiness": "candidate: the fixture", "Requirements": "REQ-XX-01",
              "Allowed paths": "`a.py`", "Budget": "1\u20132 agent-hours; about 10 added lines"}


def standard_plan(plan_id, revision, packets, tail=None):
    """A plan written to the standard of validate_plan: its META, SECTIONS and FIELDS, in order. PACKETS is a list of
    (id, title, dependencies, block); the block's text, fences included, follows the packet's fields. TAIL replaces
    what follows the packets (default: sections 10 to 12)."""
    meta = dict(schema=validate_plan.SCHEMA, id=plan_id, revision=revision, status="draft", created="2026-01-02",
                author="a session", scope="a fixture", base="abc1234", supersedes="initial", adrs="none")
    text = "---\n" + "".join("%s: %s\n" % (key, meta[key]) for key in validate_plan.META) + "---\n\n"
    text += "# %s \u2014 A fixture plan\n\nA summary of one line.\n\n" % plan_id
    for number, name in enumerate(validate_plan.SECTIONS[:8], 1):
        text += "## %d. %s\n\n%s\n\n" % (number, name, "| REQ-XX-01 | A behaviour | all |" if number == 4 else "Text.")
    text += "## 9. %s\n\n" % validate_plan.SECTIONS[8]
    for name, title, dependencies, block in packets:
        text += "### %s \u2014 %s\n\nWhat the packet changes.\n\n" % (name, title)
        for field in validate_plan.FIELDS:
            value = dependencies if field == "Dependencies" else FIELD_TEXT.get(field, "Text.")
            text += "- **%s:** %s\n" % (field, value)
        text += "\n" + block + "\n"
    if tail is None:
        tail = "".join("## %d. %s\n\nText.\n\n" % (n, validate_plan.SECTIONS[n - 1]) for n in (10, 11, 12))
    return text + tail


PLAN_TEXT = standard_plan("PLAN-SF-001", "r2", [("WM1", "The installer", "none", """```json
{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": ["a.py"], "watched": [], "depends_on": []}
```
""")])


def blank_text():
    with open(BLANK, encoding="utf-8") as handle:
        return handle.read()


def set_key(text, table, key, value):
    """The profile's text with the `key = ...` line of `[table]` replaced (a JSON literal is a TOML value)."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("[%s]" % table))
    for i in range(start + 1, len(lines)):
        if re.match(r"^%s\s*=" % re.escape(key), lines[i]):
            lines[i] = "%s = %s" % (key, json.dumps(value))
            return "\n".join(lines)
    raise KeyError("%s.%s is not one line of the blank profile" % (table, key))


def git_env(home):
    """A hermetic git: no global or system config, no FACTORY_HOME."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "FACTORY_HOME"}
    env.update(HOME=home, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    return env


class Project:
    """A scratch checkout whose committed profile names this repository's admission-policy.json, with its home
    beside it (mode 0700, a .gitignore holding `*`, source.toml pinned to the commit), under one temporary folder."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="plans-install.")
        self.worktree = os.path.join(self.tmp, "project")
        self.home = os.path.join(self.worktree, ".factory")
        self.user_home = os.path.join(self.tmp, "user-home")
        for path in (self.worktree, self.user_home):
            os.mkdir(path)
        os.mkdir(self.home, 0o700)
        self.put(".factory/.gitignore", "*\n")
        with open(os.path.join(ROOT, "admission-policy.json"), encoding="utf-8") as handle:
            self.put("admission-policy.json", handle.read())
        self.put("factory.toml", set_key(set_key(blank_text(), "evidence", "root", self.tmp),
                                         "admission", "policy", "admission-policy.json"))
        self.put("README.md", "# A temporary project\n")
        self.git("init", "-q", "-b", "trunk")
        self.git("add", "-A")
        self.git(*COMMIT, "commit", "-q", "-m", "one")
        self.repoint(self.git("rev-parse", "HEAD"))

    def put(self, name, text):
        with open(os.path.join(self.worktree, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.worktree, *args], env=git_env(self.user_home), capture_output=True)
        if done.returncode:
            raise AssertionError("git %s failed: %s" % (" ".join(args), done.stderr.decode().strip()))
        return done.stdout.decode().strip()

    def repoint(self, head):
        self.put(".factory/source.toml", 'ref = "%s"\n' % head)

    def repolicy(self, table):
        """Commit an admission policy whose plan table is TABLE and point the home at the new head."""
        self.put("admission-policy.json", json.dumps({"plan": table}))
        self.git("add", "-A")
        self.git(*COMMIT, "commit", "-q", "-m", "policy")
        self.repoint(self.git("rev-parse", "HEAD"))

    def source(self, name, text):
        """A plan file beside the project (never inside it); its path."""
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def install(self, *plan_paths, ack=False, as_written=()):
        """The installer run as a command on this project: the completed run."""
        env = git_env(self.user_home)
        env["FACTORY_HOME"] = self.home
        argv = [sys.executable, "-I", "-B", INSTALLER, self.worktree] + list(plan_paths)
        argv += ["--as-written=" + name for name in as_written]
        return subprocess.run(argv + (["--ack-validator"] if ack else []), env=env, capture_output=True,
                              text=True, check=False)

    def plans_dir(self):
        """The evidence plans folder the loader resolves for this project: the installer's target."""
        evidence = profile.load(self.worktree, self.home)["evidence"]
        return os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])

    def remove(self):
        shutil.rmtree(self.tmp, True)


class Install(unittest.TestCase):
    """One spec, one scratch project."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)

    def test_the_installed_validators_ids_are_the_gates(self):
        run = self.project.install(self.project.source("plan.md", PLAN_TEXT))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        folder = self.project.plans_dir()
        spec = importlib.util.spec_from_file_location("installed_validator",
                                                      os.path.join(folder, "validate_plan.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        front = re.search(POLICY["id"], PLAN_TEXT)[1]
        section = re.search(POLICY["section"], PLAN_TEXT)[0]
        expected = (front,) + tuple(front + "/" + name for name in re.findall(POLICY["heading"], section))
        got = (front,) + tuple(front + "/" + name for name, _, _ in module.packets(PLAN_TEXT))
        self.assertEqual(got, expected)  # the gate's reading of the ids, from the policy's own patterns

    def test_a_policy_not_of_the_wrapper_shape_writes_nothing(self):
        for plan_id in ("^id: PLAN-SF-[0-9]{3}$", "^id: ((?i)PLAN-SF-[0-9]{3})$"):
            with self.subTest(plan_id=plan_id):
                self.project.repolicy(dict(POLICY, id=plan_id))
                run = self.project.install(self.project.source("plan.md", PLAN_TEXT))
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.stderr.count("\n"), 1)
                folder = self.project.plans_dir()
                self.assertEqual(sorted(os.listdir(folder)) if os.path.isdir(folder) else [], [])

    def test_no_module_names_the_project(self):
        for base in ("pipeline", "runner"):
            for folder, dirs, names in os.walk(os.path.join(ROOT, base)):
                dirs[:] = sorted(name for name in dirs if name != "__pycache__")
                for name in names:
                    if fnmatch.fnmatch(name, "test_*.py"):
                        continue
                    with open(os.path.join(folder, name), "rb") as handle:
                        self.assertNotIn(b"PLAN-SF", handle.read(), os.path.join(folder, name))

    def test_the_index_row_pins_the_installed_validator(self):
        plans = self.project.install(self.project.source("plan.md", PLAN_TEXT))
        self.assertEqual(plans.returncode, 0)
        folder = self.project.plans_dir()
        with open(os.path.join(folder, "PLAN-INDEX.md"), encoding="utf-8") as handle:
            rows = handle.read().splitlines()
        self.assertEqual(len(rows), 4)  # the header, the rule, the validator, one row per plan
        pinned = [row for row in rows if re.fullmatch(r"\| `validate_plan\.py` \| `([0-9a-f]{64})` \|", row)]
        self.assertEqual(len(pinned), 1)
        with open(os.path.join(folder, "validate_plan.py"), "rb") as handle:
            self.assertEqual(re.search(r"[0-9a-f]{64}", pinned[0])[0], hashlib.sha256(handle.read()).hexdigest())
        row = [item for item in rows if re.fullmatch(r"\| `plan\.md` \| `([0-9a-f]{64})` \|", item)]
        self.assertEqual(len(row), 1)
        with open(os.path.join(folder, "plan.md"), "rb") as handle:
            self.assertEqual(re.search(r"[0-9a-f]{64}", row[0])[0], hashlib.sha256(handle.read()).hexdigest())

    def test_a_plans_bytes_are_never_replaced(self):
        plan = self.project.source("plan.md", PLAN_TEXT)
        self.assertEqual(self.project.install(plan).returncode, 0)
        installed = os.path.join(self.project.plans_dir(), "plan.md")
        with open(installed, "rb") as handle:
            before = handle.read()
        with open(plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN_TEXT.replace("revision: r2", "revision: r3"))
        run = self.project.install(plan)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("never replaced", run.stderr)
        with open(installed, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_a_changed_validator_needs_the_ack(self):
        plan = self.project.source("plan.md", PLAN_TEXT)
        self.assertEqual(self.project.install(plan).returncode, 0)
        folder = self.project.plans_dir()
        validator = os.path.join(folder, "validate_plan.py")
        with open(validator, "rb") as handle:
            first = handle.read()
        self.project.repolicy(dict(POLICY, section=POLICY["section"].replace("9\\.", "9[.]")))
        run = self.project.install(plan)
        self.assertNotEqual(run.returncode, 0)
        with open(validator, "rb") as handle:
            self.assertEqual(handle.read(), first)
        run = self.project.install(plan, ack=True)
        self.assertEqual(run.returncode, 0)  # the ack alone moves the pin
        with open(validator, "rb") as handle:
            second = handle.read()
        self.assertNotEqual(second, first)
        with open(os.path.join(folder, "PLAN-INDEX.md"), encoding="utf-8") as handle:
            row = [line for line in handle if "validate_plan.py" in line][0]
        self.assertEqual(re.search(r"[0-9a-f]{64}", row)[0], hashlib.sha256(second).hexdigest())

    def validates(self, text):
        """Exit status of the installed validator, run as a command on TEXT."""
        path = self.project.source("probe.md", text)
        return subprocess.run([sys.executable, "-I", "-B", os.path.join(self.project.plans_dir(), "validate_plan.py"),
                               path], capture_output=True, check=False).returncode

    def test_l_as_written_through_the_command(self):
        old = PLAN_TEXT.replace("## 3. Discovery and evidence", "## 3. Findings")
        plan = self.project.source("old.md", old)
        run = self.project.install(plan)
        self.assertEqual(run.returncode, 1)  # the standard refuses it
        self.assertFalse(os.path.isdir(self.project.plans_dir()))
        self.assertEqual(self.project.install(plan, as_written=["old.md"]).returncode, 0)
        self.assertEqual(self.validates(old), 0)
        self.assertEqual(self.validates(old + " "), 1)  # one byte changed
        self.assertEqual(self.validates(old.replace('"depends_on": []', '"depends_on": ["Q"]')), 1)
        broken = self.project.source("broken.md", old.replace('"depends_on": []', '"depends_on": ["Q"]'))
        run = self.project.install(plan, broken, as_written=["old.md"], ack=True)
        self.assertEqual(run.returncode, 1)  # a listed plan's neighbour is still judged; nothing is written
        self.assertFalse(os.path.exists(os.path.join(self.project.plans_dir(), "broken.md")))
        listed = self.project.source("kept.md", old.replace('"depends_on": []', '"depends_on": ["Q"]'))
        run = self.project.install(listed, as_written=["kept.md"], ack=True)
        self.assertEqual(run.returncode, 1)  # a listed plan still gets every kept check

    def test_m_the_flag_renders_the_digest_and_the_index_line(self):
        old = PLAN_TEXT.replace("## 3. Discovery and evidence", "## 3. Findings")
        plan = self.project.source("old.md", old)
        run = self.project.install(plan, as_written=["old.md"])
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        folder = self.project.plans_dir()
        with open(os.path.join(folder, "validate_plan.py"), encoding="utf-8") as handle:
            validator = handle.read()
        digest = hashlib.sha256(old.encode("utf-8")).hexdigest()
        self.assertIn("AS_WRITTEN = (%r,)" % digest, validator)
        self.assertTrue(os.path.exists(os.path.join(folder, "old.md")))
        with open(os.path.join(folder, "PLAN-INDEX.md"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(lines[-1], "Accepted as written (earlier checks only): old.md")
        self.assertEqual(lines[-2], "")
        # the same run without the flag writes nothing and is refused; the pin moves only with the ack
        run = self.project.install(plan, ack=True)
        self.assertEqual(run.returncode, 1)
        self.assertTrue(os.path.exists(os.path.join(folder, "old.md")))
        with open(os.path.join(folder, "validate_plan.py"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), validator)
        good = self.project.source("plan.md", PLAN_TEXT)
        run = self.project.install(good)
        self.assertEqual(run.returncode, 1)
        self.assertIn("--ack-validator", run.stderr)
        self.assertEqual(self.project.install(good, as_written=["old.md"]).returncode, 1)  # not a plan of the run
        self.assertEqual(self.project.install(good, plan, as_written=["old.md"]).returncode, 0)

    def test_m_a_name_that_is_not_a_plan_of_the_run_writes_nothing(self):
        plan = self.project.source("plan.md", PLAN_TEXT)
        for name in ("other.md", "/x/plan.md"):
            run = self.project.install(plan, as_written=[name])
            self.assertEqual(run.returncode, 1)
            self.assertIn("not a plan of this run", run.stderr)
            self.assertFalse(os.path.isdir(self.project.plans_dir()))

    def test_p_no_flag_renders_an_empty_list_and_no_line(self):
        self.assertEqual(self.project.install(self.project.source("plan.md", PLAN_TEXT)).returncode, 0)
        folder = self.project.plans_dir()
        with open(os.path.join(folder, "validate_plan.py"), encoding="utf-8") as handle:
            self.assertIn("\nAS_WRITTEN = ()\n", handle.read())
        with open(os.path.join(folder, "PLAN-INDEX.md"), encoding="utf-8") as handle:
            self.assertNotIn("Accepted as written", handle.read())


if __name__ == "__main__":
    unittest.main()
