"""Specs (a) to (f) for plans_install.py: the installer writes the validator the gate reads and the index that pins
it, refuses off-shape patterns and changed plan bytes, and moves the pin only on --ack-validator. It installs only
for three different sessions per plan: fixture sessions in a scratch Pi store (`fixture_sessions`), never a real one.

Each spec runs the installer as a command on a scratch project: a copy of pipeline/testdata/blank-profile.toml whose
evidence root is a temporary folder and whose `admission.policy` names this repository's admission-policy.json,
committed, with the home beside the worktree and source.toml pinned to that commit. The specs import only `profile`
from the repository (never signers/ or runner/; the installer loads session_observation itself), so they run in the
pipeline job, and write nothing of this
repository and nothing outside their temporary folder.
"""
import argparse
import ast
import contextlib
import fnmatch
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import plan_rows  # noqa: E402
import profile  # noqa: E402
import validate_plan  # noqa: E402
import plans_install  # noqa: E402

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


PACKET = ("WM1", "The installer", "none", """```json
{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": ["a.py"], "watched": [], "depends_on": []}
```
""")
PLAN_TEXT = standard_plan("PLAN-SF-001", "r2", [PACKET])
LINE = "Whole-plan structure review: no packet is judged in this turn."  # the first line of the structure prompt


def wide(count, tail=None):
    """A plan the validator passes, with COUNT packets, more than four a large plan (REQ-RG-03); TAIL follows them."""
    return standard_plan("PLAN-SF-001", "r1", [("WM%d" % number, "Packet %d" % number, "none", PACKET[3])
                                              for number in range(1, count + 1)], tail)


def dated(count, created):
    """`wide(count)` created CREATED, with the `Edge cases:` and `Doc impact:` lines a plan after 2026-12-24 needs."""
    return wide(count).replace("created: 2026-01-02", "created: " + created).replace(
        "- **Test oracle:** Text.", "- **Test oracle:** Text. Edge cases: none.").replace(
        "- **Contract and failure behaviour:** Text.", "- **Contract and failure behaviour:** Text. Doc impact: none.")


def validator_bytes():
    """This repository's validator as the installer writes it: its source rendered with the policy's grammar."""
    plan_id, packet = plans_install.grammar(POLICY)
    with open(os.path.join(ROOT, "pipeline", "validate_plan.py"), encoding="utf-8") as handle:
        return plans_install.rendered(handle.read(), plan_id, packet, POLICY["section"]).encode("utf-8")


def blank_text():
    with open(BLANK, encoding="utf-8") as handle:
        return handle.read()


def add_key(text, table, line):
    """The profile's text with LINE added at the top of `[table]`: a key the blank profile does not hold."""
    lines = text.split("\n")
    start = next(i for i, item in enumerate(lines) if item.startswith("[%s]" % table))
    return "\n".join(lines[:start + 1] + [line] + lines[start + 1:])


def set_key(text, table, key, value):
    """The profile's text with the `key = ...` line of `[table]` replaced (a JSON literal is a TOML value)."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("[%s]" % table))
    for i in range(start + 1, len(lines)):
        if re.match(r"^(# )?%s\s*=" % re.escape(key), lines[i]):
            lines[i] = "%s = %s" % (key, json.dumps(value))
            return "\n".join(lines)
    raise KeyError("%s.%s is not one line of the blank profile" % (table, key))


SIGNER = "01a4d5e6-aeaf-7061-9621-50a9cec592e3"
VERDICT = "Looks right.\nVERDICT: ACCEPT\nFINDINGS: none"


def session_id(number):
    """A Pi-shaped (uuid7) session id, one per NUMBER."""
    return "01a1f989-8dd8-7061-9621-%012d" % number


def write_session(store, sid, agent, texts, replies=("done",)):
    """A persisted Pi session in the scratch STORE: its header, its agent name, the user TEXTS, the model REPLIES."""
    folder = os.path.join(store, "--fixture--")
    os.makedirs(folder, exist_ok=True)
    entries = [{"type": "session", "id": sid, "timestamp": "2026-12-18T10:00:00.000Z"}]
    if agent:
        entries.append({"type": "session_info", "name": agent})
    entries += [{"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
                for text in texts]
    entries += [{"type": "message", "message": {"role": "assistant", "provider": "p", "model": "m",
                                                "content": [{"type": "text", "text": reply}]}}
                for reply in replies]
    with open(os.path.join(folder, "2026-12-18T10-00-00-000Z_%s.jsonl" % sid), "w", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(entry) + "\n" for entry in entries))


def fixture_sessions(tmp, plan_paths, as_written=(), signer=(SIGNER, "factory-signer"), reviewer_agent="plan-reviewer",
                     verdict=VERDICT, review_term=None, shared_author=None, review_terms=()):
    """Fixture sessions for an install of PLAN_PATHS: one author and one reviewer per plan, and the signer.

    Returns (argv, env): the `--review` and `--author` arguments, and the scratch store and `PI_SESSION_ID` the
    installer reads. The reviewer holds the plan's sha256 (REVIEW_TERM replaces it) and ends with VERDICT (a name
    in AS_WRITTEN adds its `AS-WRITTEN:` line); REVIEW_TERMS are more literal terms its user texts hold; SIGNER is
    (id, agent), an id of None leaves PI_SESSION_ID unset; SHARED_AUTHOR makes every plan's author that id."""
    store = os.path.join(tmp, "pi-sessions")
    argv, shas = [], []
    for number, path in enumerate(plan_paths):
        with open(path, "rb") as handle:
            sha = hashlib.sha256(handle.read()).hexdigest()
        name = os.path.basename(path)
        author, reviewer = shared_author or session_id(100 + number), session_id(200 + number)
        reply = "\n".join(["AS-WRITTEN: %s" % name] * (name in as_written) + [verdict])
        write_session(store, author, "Senior-Engineer", ["write the plan"])
        write_session(store, reviewer, reviewer_agent, ["review %s" % (review_term or sha), *review_terms], [reply])
        argv += ["--review=%s=%s" % (name, reviewer), "--author=%s=%s" % (name, author)]
        shas.append(sha)
    env = {"FACTORY_SESSION_STORE_PI": store}
    if signer[0]:
        write_session(store, signer[0], signer[1], ["install " + " ".join(shas)])
        env["PI_SESSION_ID"] = signer[0]
    return argv, env


def git_env(home):
    """A hermetic git: no global or system config, no FACTORY_HOME."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "FACTORY_HOME"}
    env.update(HOME=home, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    return env


def records_dir(project):
    """The project's records folder: beside the plans folder, named a dot, the plans folder's name and `-installs`."""
    folder = project.plans_dir()
    return os.path.join(os.path.dirname(folder), ".%s-installs" % os.path.basename(folder))


class Project:
    """A scratch checkout whose committed profile names this repository's admission-policy.json, with its home
    beside it (mode 0700, a .gitignore holding `*`, source.toml pinned to the commit), under one temporary folder."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="plans-install.", dir="/var/tmp")  # no dot folder: the index block matches no page there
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
        os.mkdir(os.path.join(self.worktree, "pipeline"))
        with open(os.path.join(ROOT, "pipeline", "validate_plan.py"), encoding="utf-8") as handle:
            self.put("pipeline/validate_plan.py", handle.read())  # the merged validator --ack-validator may move to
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

    def install(self, *plan_paths, ack=False, as_written=(), **sessions):
        """The installer run as a command on this project, with fixture sessions (SESSIONS: `fixture_sessions`'s
        keywords): the completed run."""
        extra, session_env = fixture_sessions(self.tmp, plan_paths, as_written, **sessions)
        env = git_env(self.user_home)
        env["FACTORY_HOME"] = self.home
        env.pop("PI_SESSION_ID", None)  # the caller's own session is never the signer's
        env.update(session_env)
        argv = [sys.executable, "-I", "-B", INSTALLER, self.worktree] + list(plan_paths) + extra
        argv += ["--as-written=" + name for name in as_written]
        return subprocess.run(argv + (["--ack-validator"] if ack else []), env=env, capture_output=True,
                              text=True, check=False)

    def plans_dir(self):
        """The evidence plans folder the loader resolves for this project: the installer's target."""
        evidence = profile.load(self.worktree, self.home)["evidence"]
        return os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["plans"])

    def profile_text(self):
        with open(os.path.join(self.worktree, "factory.toml"), encoding="utf-8") as handle:
            return handle.read()

    def reprofile(self, text):
        """Commit TEXT as this project's profile and point the home at the new head (the loader reads the commit)."""
        self.put("factory.toml", text)
        self.git("add", "-A")
        self.git(*COMMIT, "commit", "-q", "-m", "profile")
        self.repoint(self.git("rev-parse", "HEAD"))

    def set_vault(self, path):
        """Commit this project's profile with `vault = PATH` in its [evidence] table (the blank profile holds no
        such key, so an earlier line is dropped first)."""
        kept = "\n".join(line for line in self.profile_text().split("\n") if not line.startswith("vault = "))
        self.reprofile(add_key(kept, "evidence", "vault = %s" % json.dumps(path)))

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
            rows = [line for line in handle.read().split("\n| file |")[0].splitlines() if line.startswith("|")]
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
            lines = handle.read().split("\n" + FENCE)[0].splitlines()  # the part above the dataview block
        self.assertEqual(lines[-1], "Accepted as written (earlier checks only): old.md")
        self.assertEqual(lines[-2], "")
        # the same run without the flag writes nothing and is refused; the pin moves only with the ack
        run = self.project.install(plan, ack=True)
        self.assertEqual(run.returncode, 1)
        self.assertTrue(os.path.exists(os.path.join(folder, "old.md")))
        with open(os.path.join(folder, "validate_plan.py"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), validator)
        good = self.project.source("plan.md", PLAN_TEXT)
        run = self.project.install(good)  # old.md is kept with its note, so the pin does not move
        self.assertEqual((run.returncode, run.stderr), (0, ""))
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


FENCE = "```dataview"
QUERY = ['TABLE WITHOUT ID file.name AS "file", id, revision, status, supersedes, created, scope',
         'FROM "%s"', "WHERE schema", "SORT file.name ASC"]
EVALUATOR = os.path.join(ROOT, "pipeline", "checks", "dataview.py")
BLOCK_NONE = ("```dataview\nTABLE WITHOUT ID file.name AS \"file\"\nFROM \"%s\"\nWHERE id = \"no-such-plan\"\n```\n")


class IndexBlock(unittest.TestCase):
    """Specs (a) to (j) of the index block: where the block sits, what the evaluator reads from it, and the refusals
    that come before the first write. The query carries the plans folder's path inside the vault and nothing else,
    so only that path's characters are guarded; a quote in the vault's own name never reaches the query. A path
    holding a control character is refused by the loader, before the installer sees it; both exits are 1 and both
    write nothing."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.plan = self.project.source("PLAN-SF-001-r1-feature-x.md", standard_plan("PLAN-SF-001", "r1", [PACKET]))
        self.other = self.project.source("PLAN-SF-002-r1-feature-y.md", standard_plan("PLAN-SF-002", "r1", [PACKET]))

    def evidence(self):
        return profile.load(self.project.worktree, self.project.home)["evidence"]

    def index_path(self):
        return os.path.join(self.project.plans_dir(), self.evidence()["plan_index"])

    def index(self, path=None):
        with open(path or self.index_path(), encoding="utf-8") as handle:
            return handle.read()

    def from_path(self):
        """What the block's FROM holds: the plans folder, relative to the vault, its parts joined by `/`."""
        evidence = self.evidence()
        return "/".join((evidence["tree"], evidence["plans"]))

    def block(self, text):
        """The lines of the page's one dataview block."""
        self.assertEqual(text.count(FENCE), 1, text)
        body = text[text.index(FENCE) + len(FENCE):]
        return body[:body.index("\n```")].strip().splitlines()

    def result(self):
        """The evaluator's reading of the index's block, in folder mode, with the vault as the folder."""
        evidence = self.evidence()
        vault = os.path.realpath(os.path.expanduser(evidence["vault"] or evidence["root"]))
        page = os.path.relpath(os.path.realpath(self.index_path()), vault)
        run = subprocess.run([sys.executable, "-I", "-B", EVALUATOR, "--folder", vault, "--file", page],
                             capture_output=True, text=True, check=False)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)
        return json.loads(run.stdout)[0]

    def test_a_the_page_holds_the_pin_table_the_lines_one_block_then_the_generated_table(self):
        run = self.project.install(self.plan)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        text = self.index()
        self.assertEqual(self.block(text), [QUERY[0], QUERY[1] % self.from_path(), QUERY[2], QUERY[3]])
        places = [text.index("| name | sha256 |"), text.index("Installed by: "), text.index(FENCE),
                  text.index("\n| file |")]
        self.assertEqual(places, sorted(places), text)

    def test_b_the_evaluator_prints_one_row_per_installed_plan_page(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.project.install(self.other).returncode, 0)
        result = self.result()
        self.assertEqual(result["columns"], ["file", "id", "revision", "status", "supersedes", "created", "scope"])
        self.assertEqual([row[0] for row in result["rows"]],
                         ["PLAN-SF-001-r1-feature-x", "PLAN-SF-002-r1-feature-y"])  # the index page itself has no row
        self.assertEqual([row[1:3] for row in result["rows"]], [["PLAN-SF-001", "r1"], ["PLAN-SF-002", "r1"]])

    def test_b_a_vault_above_the_store_gives_the_same_rows_from_the_longer_path(self):
        vault = os.path.dirname(os.path.realpath(self.project.tmp))
        self.project.set_vault(vault)
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        inside = os.path.relpath(os.path.realpath(self.project.plans_dir()), vault)
        self.assertEqual(self.block(self.index())[1], QUERY[1] % inside)
        self.assertEqual([row[0] for row in self.result()["rows"]], ["PLAN-SF-001-r1-feature-x"])

    def test_b_a_vault_equal_to_the_plans_folder_installs_and_lists_the_plan(self):
        os.makedirs(self.project.plans_dir())
        self.project.set_vault(os.path.realpath(self.project.plans_dir()))
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual([row[0] for row in self.result()["rows"]], ["PLAN-SF-001-r1-feature-x"])

    def test_c_a_second_install_leaves_one_block(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.project.install(self.other).returncode, 0)
        text = self.index()
        self.assertEqual(text.count(FENCE), 1)
        self.assertEqual(len(self.block(text)), 4)

    def test_f_a_plans_path_holding_a_quote_a_backslash_a_backtick_or_a_newline_is_refused(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        path = self.index_path()
        before = self.index(path)
        for folder in ('Knowledge/P"lans', "Knowledge/P" + chr(92) + "lans", "Knowledge/P`lans",
                       "Knowledge/P\nlans"):
            with self.subTest(folder=folder):
                self.project.reprofile(set_key(self.project.profile_text(), "evidence", "plans", folder))
                run = self.project.install(self.other)
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertEqual(self.index(path), before)

    def test_g_a_vault_that_cannot_be_resolved_or_that_excludes_the_plans_is_refused_before_any_write(self):
        other = os.path.join(self.project.tmp, "other-vault")
        os.mkdir(other)
        for vault, reason in ((os.path.join(self.project.tmp, "no-such-vault"), "cannot be resolved"),
                              (other, "not inside the vault")):
            with self.subTest(vault=vault):
                self.project.set_vault(vault)
                run = self.project.install(self.plan)
                self.assertEqual(run.returncode, 1, run.stdout)
                self.assertIn(reason, run.stderr)
                self.assertFalse(os.path.isdir(self.project.plans_dir()))

    def test_g_a_default_vault_whose_root_is_not_there_yet_installs_and_writes_the_block(self):
        root = os.path.join(self.project.tmp, "store")  # no folder: the install makes it
        self.project.reprofile(set_key(self.project.profile_text(), "evidence", "root", root))
        self.assertFalse(os.path.exists(root))
        run = self.project.install(self.plan)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(self.block(self.index())[1], QUERY[1] % self.from_path())

    def test_h_a_refusal_leaves_the_validator_the_plans_and_the_index_as_they_were(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        folder = self.project.plans_dir()
        before = {name: open(os.path.join(folder, name), "rb").read() for name in sorted(os.listdir(folder))}
        self.project.set_vault(os.path.join(self.project.tmp, "no-such-vault"))
        run = self.project.install(self.other)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertEqual({name: open(os.path.join(folder, name), "rb").read()
                          for name in sorted(os.listdir(folder))}, before)

    def test_i_the_pin_table_and_its_lines_keep_their_bytes_across_an_install_of_the_same_plan(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        before = self.index().split(FENCE)[0]
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.index().split(FENCE)[0], before)
        self.assertIn("| name | sha256 |", before)
        self.assertIn("Installed by: ", before)

    def test_j_the_kept_row_reader_reads_a_page_that_holds_the_block(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertIn(FENCE, self.index())
        run = self.project.install(self.other)  # the second run reads the first run's page, block and all
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        text = self.index()
        self.assertEqual(re.findall(r"^\| `([^`]+)` \| `[0-9a-f]{64}` \|$", text, re.M),
                         ["validate_plan.py", "PLAN-SF-001-r1-feature-x.md", "PLAN-SF-002-r1-feature-y.md"])
        self.assertIn("Installed by: PLAN-SF-001-r1-feature-x.md: ", text)

    def test_the_block_names_the_folder_of_the_profile_and_no_path_of_the_store(self):
        """REQ-PIR-08 for this packet: the query carries the profile's relative folder; neither the page nor the
        installer's own source names the store's path or any folder of it."""
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        text = self.index()
        self.assertIn('FROM "%s"' % self.from_path(), text)
        self.assertNotIn(os.path.realpath(self.project.tmp), text)
        with open(INSTALLER, encoding="utf-8") as handle:
            source = handle.read()
        for word in (self.from_path(), self.evidence()["tree"], self.evidence()["plans"].split("/")[0]):
            self.assertNotIn(word, source)

    def held(self):
        """The plans folder's files and digests; {} while the install has not made it."""
        folder = self.project.plans_dir()
        return {name: hashlib.sha256(open(os.path.join(folder, name), "rb").read()).hexdigest()
                for name in (sorted(os.listdir(folder)) if os.path.isdir(folder) else ())}

    def large(self, count, name="five", **sessions):
        """The installer run on a plan of COUNT packets beside the project (a first install: empty plans folder)."""
        return self.project.install(self.project.source("PLAN-SF-001-r1-%s.md" % name, wide(count)), **sessions)

    def test_a_large_plan_installs_only_when_its_review_holds_the_structure_prompt_s_first_line(self):
        """REQ-RG-03: five packets without the line are refused with one line before the first write; four install as
        today; five with the line install; the line in another case or spacing does not count."""
        run = self.large(5)
        self.assertEqual((run.returncode, run.stderr.count("\n"), "plan-review-structure.txt" in run.stderr),
                         (1, 1, True), run.stderr)
        self.assertEqual(self.held(), {})  # nothing is half done
        self.assertEqual(self.large(4, "four").returncode, 0)
        for term in (LINE.upper(), LINE.replace("review: no", "review:  no")):
            self.assertEqual(self.large(5, review_terms=[term]).returncode, 1, term)
        self.assertEqual(self.large(5, review_terms=[LINE]).returncode, 0)

    def test_the_line_comes_after_the_session_checks_and_before_the_first_write(self):
        """Ordering: a session check speaks before the line is asked for; a refusal on --ack-validator, and one without
        it, leaves the plans folder as it was."""
        run = self.large(5, verdict="Looks right.\nVERDICT: REVISE\nFINDINGS: none")
        self.assertEqual((run.returncode, "VERDICT: ACCEPT" in run.stderr, "plan-review-structure.txt" in run.stderr),
                         (1, True, False), run.stderr)
        self.assertEqual(self.large(4, "four").returncode, 0)
        before = self.held()
        self.assertEqual((self.large(5).returncode, self.held()), (1, before))
        self.assertEqual((self.large(5, ack=True).returncode, self.held()), (1, before))

    def test_an_ack_validator_run_counts_with_the_new_copy_not_the_one_on_disk(self):
        self.assertEqual(self.large(4, "four").returncode, 0)
        folder = self.project.plans_dir()
        with open(os.path.join(folder, "validate_plan.py"), "wb") as handle:  # an installed copy that cannot count
            handle.write(b'PLAN = "P"\nPACKET = "[a-z0-9]+"\n')
        stub = hashlib.sha256(open(os.path.join(folder, "validate_plan.py"), "rb").read()).hexdigest()
        self.assertEqual((self.large(5, ack=True).returncode, self.held()["validate_plan.py"]), (1, stub))
        run = self.large(5, ack=True, review_terms=[LINE])
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stderr)
        self.assertNotEqual(self.held()["validate_plan.py"], stub)  # the new copy, the one that counted, is written

    def test_a_prompt_file_that_cannot_be_read_refuses_a_large_plan_in_one_line_and_still_installs_a_small_one(self):
        """Unavailable dependency: the installer's `install` in this process, its sessions stubbed and the prompt's path
        pointing at no file."""
        four, five = (self.project.source("PLAN-SF-001-r1-%s.md" % name, wide(count))
                      for name, count in (("four", 4), ("five", 5)))
        args = argparse.Namespace(worktree=self.project.worktree, plans=[four], as_written=[], ack_validator=False,
                                  review=[], author=[])
        pairs = {os.path.basename(path): ("a", "r", ["VERDICT: ACCEPT", "FINDINGS: none"], "no section")
                  for path in (four, five)}  # check_sessions' shape: author, reviewer, last lines, last message
        late = self.project.source("PLAN-SF-001-r1-late.md", dated(1, "2026-12-26"))  # after the cut, no section in its review
        pairs[os.path.basename(late)] = pairs[os.path.basename(four)]
        module = importlib.util.spec_from_file_location("plans_install_inproc", INSTALLER)
        installer = importlib.util.module_from_spec(module)
        module.loader.exec_module(installer)
        with mock.patch.dict(os.environ, {"FACTORY_HOME": self.project.home, "HOME": self.project.user_home}), \
                mock.patch.object(installer, "check_sessions", return_value=("s", pairs)), \
                mock.patch.object(installer, "PROMPT", os.path.join(self.project.tmp, "no-prompt.txt")), \
                contextlib.redirect_stdout(io.StringIO()):
            installer.install(profile.load(self.project.worktree, self.project.home), args)  # four packets: written
            before = self.held()
            args.plans = [five]
            with self.assertRaises(installer.Refused) as refused:
                installer.install(profile.load(self.project.worktree, self.project.home), args)
            args.plans = [late]
            with self.assertRaises(installer.Refused) as weighed:
                installer.install(profile.load(self.project.worktree, self.project.home), args)
        self.assertEqual((str(refused.exception).count("\n"), self.held() == before), (0, True))
        self.assertIn("plan-review-structure.txt", str(refused.exception))
        self.assertIn("late.md: the reviewer's last message is not weighed", str(weighed.exception))


class VaultFound(unittest.TestCase):
    """The vault above the evidence root, and the refusal of an index block that matches no page."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.plan = self.project.source("PLAN-SF-001-r1-feature-x.md", standard_plan("PLAN-SF-001", "r1", [PACKET]))
        self.base = os.path.realpath(self.project.tmp)

    def store(self, *parts, marker=None):
        """Point the evidence root at BASE/parts (made later by the install); MARKER is the `.obsidian` place."""
        if marker is not None:
            os.makedirs(os.path.join(self.base, marker, ".obsidian"))
        self.project.reprofile(set_key(self.project.profile_text(), "evidence", "root",
                                       os.path.join(self.base, *parts)))

    def from_line(self):
        with open(os.path.join(self.project.plans_dir(), "PLAN-INDEX.md"), encoding="utf-8") as handle:
            return re.search(r'^FROM "(.*)"$', handle.read(), re.M)[1]

    def inside(self, *parts):
        evidence = profile.load(self.project.worktree, self.project.home)["evidence"]
        return "/".join(parts + (evidence["tree"], evidence["plans"]))

    def listing(self):
        folder = self.project.plans_dir()
        return {name: open(os.path.join(folder, name), "rb").read() for name in sorted(os.listdir(folder))} \
            if os.path.isdir(folder) else {}

    def attempt(self, *flags, block=None, plans=None, wrap=None):
        """The installer's `install` run in this process, its sessions stubbed, BLOCK (a query) replacing the real
        one; WRAP, when given, is called with the installer copy first: the Refused it raised or None."""
        paths = plans or [self.plan]
        args = argparse.Namespace(worktree=self.project.worktree, plans=paths, as_written=[os.path.basename(paths[0])]
                                  if "as-written" in flags else [], ack_validator="ack" in flags, review=[], author=[])
        pairs = {os.path.basename(path): ("a", "r", ["AS-WRITTEN: " + os.path.basename(path)], "") for path in paths}
        module = importlib.util.spec_from_file_location("plans_install_inproc", INSTALLER)
        installer = importlib.util.module_from_spec(module)
        module.loader.exec_module(installer)
        if wrap:
            wrap(installer)
        with mock.patch.dict(os.environ, {"FACTORY_HOME": self.project.home, "HOME": self.project.user_home}), \
                mock.patch.object(installer, "check_sessions", return_value=("s", pairs)), \
                mock.patch.object(installer, "BLOCK", block or installer.BLOCK), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                installer.install(profile.load(self.project.worktree, self.project.home), args)
            except installer.Refused as error:
                return error
        return None

    def test_a_vault_two_levels_above_the_root_gives_the_vault_relative_from(self):
        self.store("a", "b", "store", marker="a")
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.from_line(), self.inside("b", "store"))

    def test_a_marker_in_the_root_gives_the_root(self):
        os.makedirs(os.path.join(self.base, "r", ".obsidian"))
        self.store("r")
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.from_line(), self.inside())

    def test_no_marker_gives_the_root_whatever_the_host_holds_above_the_folder(self):
        real = os.path.isdir
        evidence = {"root": os.path.join(self.base, "r"), "vault": ""}
        with mock.patch.object(os.path, "isdir", lambda path: real(path) and not path.endswith(".obsidian")):
            self.assertEqual(plan_rows.vault(evidence), evidence["root"])

    def test_a_root_under_a_hidden_folder_matches_no_page_and_writes_nothing(self):
        os.makedirs(os.path.join(self.base, ".obsidian"))
        self.store(".hidden", "store")
        run = self.project.install(self.plan)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("matches no page", run.stderr)
        self.assertFalse(os.path.isdir(self.project.plans_dir()))

    def test_a_set_key_wins_over_a_nearer_marker(self):
        self.store("a", "store", marker="a")
        self.project.set_vault(self.base)
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.from_line(), self.inside("a", "store"))

    def test_a_marker_that_is_a_file_is_ignored_and_a_link_root_resolves_first(self):
        os.makedirs(os.path.join(self.base, ".obsidian"))  # the one real marker
        os.makedirs(os.path.join(self.base, "a", "store"))
        with open(os.path.join(self.base, "a", ".obsidian"), "w", encoding="utf-8") as handle:
            handle.write("not a folder")
        self.store("a", "store")
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.from_line(), self.inside("a", "store"))
        os.makedirs(os.path.join(self.base, "real", ".obsidian"))
        os.makedirs(os.path.join(self.base, "real", "x"))
        os.symlink(os.path.join(self.base, "real", "x"), os.path.join(self.base, "link"))
        self.store("link")
        shutil.rmtree(os.path.join(self.base, "Knowledge"), True)
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.assertEqual(self.from_line(), self.inside("x"))

    def test_the_first_install_of_a_plan_the_block_matches_writes_the_plan_and_the_index(self):
        self.assertIsNone(self.attempt())
        self.assertEqual(sorted(self.listing()), ["PLAN-INDEX.md", "PLAN-SF-001-r1-feature-x.md", "validate_plan.py"])

    def test_the_first_install_of_a_plan_the_block_does_not_match_is_refused_and_the_folder_stays_empty(self):
        for flags in ((), ("as-written",), ("ack",)):
            with self.subTest(flags=flags):
                error = self.attempt(*flags, block=BLOCK_NONE)
                self.assertIn("matches no page", str(error))
                self.assertEqual(self.listing(), {})

    def test_a_block_that_matches_no_page_is_refused_and_every_file_keeps_its_bytes(self):
        self.assertIsNone(self.attempt())
        before = self.listing()
        other = self.project.source("PLAN-SF-002-r1-feature-y.md", standard_plan("PLAN-SF-002", "r1", [PACKET]))
        self.assertIn("matches no page", str(self.attempt(block=BLOCK_NONE, plans=[other])))
        self.assertEqual(self.listing(), before)

    def test_an_unreadable_ancestor_is_skipped_not_a_crash(self):
        if os.geteuid() == 0:
            self.skipTest("root reads every folder")
        os.makedirs(os.path.join(self.base, "a", "b", "c"))
        os.makedirs(os.path.join(self.base, "a", ".obsidian"))
        os.chmod(os.path.join(self.base, "a", "b"), 0)
        self.addCleanup(os.chmod, os.path.join(self.base, "a", "b"), 0o700)
        evidence = {"root": os.path.join(self.base, "a", "b", "c"), "vault": ""}
        self.assertEqual(plan_rows.vault(evidence), os.path.join(self.base, "a"))


class Sessions(unittest.TestCase):
    """The three-session rule: each refusal exits 1, names its reason and writes nothing; the good run installs."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.plan = self.project.source("plan.md", PLAN_TEXT)

    def command(self, plans, argv, env):
        """The installer on PLANS with ARGV and the fixture ENV (the caller's own session is dropped)."""
        full = dict(git_env(self.project.user_home), FACTORY_HOME=self.project.home)
        full.pop("PI_SESSION_ID", None)
        full.update(env)
        return subprocess.run([sys.executable, "-I", "-B", INSTALLER, self.project.worktree] + list(plans) + argv,
                              env=full, capture_output=True, text=True, check=False)

    def refused(self, run, reason):
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn(reason, run.stderr)
        self.assertFalse(os.path.isdir(self.project.plans_dir()), "a refusal wrote the plans folder")

    def test_the_index_names_the_three_sessions_and_the_signer_still_reads_its_pin(self):
        run = self.project.install(self.plan)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        with open(os.path.join(self.project.plans_dir(), "PLAN-INDEX.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("Installed by: plan.md: signer %s, author %s, reviewer %s\n"
                      % (SIGNER, session_id(100), session_id(200)), text)
        self.assertEqual(len(re.findall(r"^\| `validate_plan\.py` \| `[0-9a-f]{64}` \|$", text, re.M)), 1)

    def test_the_index_lists_every_plan_of_the_folder_and_the_run_under_a_pin_table_that_is_unchanged(self):
        other = self.project.source("PLAN-SF-001-r1-feature-x.md", standard_plan("PLAN-SF-001", "r1", [PACKET]))
        self.assertEqual(self.project.install(other).returncode, 0)  # a first install lists its own plan
        index = os.path.join(self.project.plans_dir(), "PLAN-INDEX.md")
        with open(index, encoding="utf-8") as handle:
            first = handle.read()
        self.assertIn("| PLAN-SF-001-r1-feature-x.md | A fixture plan | none | draft; 0 of 1 packets", first)
        self.assertNotIn("unavailable", first)
        before = first.split("\n| file |")[0]
        second = self.project.source("PLAN-SF-001-r2-feature-x.md", standard_plan("PLAN-SF-001", "r2", [PACKET]))
        self.assertEqual(self.project.install(second).returncode, 0)
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text.count("\n| PLAN-SF-001-r"), 2)  # one row for the folder's plan, one for the run's
        self.assertIn("| superseded by r2; 0 of 1 packets", text)
        self.assertEqual(len(re.findall(r"^\| `validate_plan\.py` \| `[0-9a-f]{64}` \|$", text, re.M)), 1)
        self.assertNotEqual(text.split("\n| file |")[0], before)  # the second run's Installed by line
        self.assertNotIn("`", text.split("\n| file |")[1])  # the table adds no backticked name

    def test_next_packet_answers_the_same_with_and_without_the_second_table(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        index = os.path.join(self.project.plans_dir(), "PLAN-INDEX.md")

        def answer():
            env = dict(git_env(self.project.user_home), FACTORY_HOME=self.project.home)
            return subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "pipeline", "next_packet.py"),
                                   "--worktree", self.project.worktree, "--jobs", self.project.tmp],
                                  env=env, capture_output=True, text=True, check=False)
        with_table = answer()
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        with open(index, "w", encoding="utf-8") as handle:
            handle.write(text.split("\n| file |")[0])
        self.assertEqual((with_table.returncode, with_table.stdout), (0, answer().stdout), with_table.stderr)
        self.assertTrue(with_table.stdout.startswith("refused at start: PLAN-SF-001/WM1 -- plain labels: plan.md: "))  # no label

    def test_no_signer_session_installs_nothing(self):
        self.refused(self.project.install(self.plan, signer=(None, None)), "PI_SESSION_ID is unset")

    def test_a_session_launched_as_another_agent_cannot_sign(self):
        for agent in ("plan-reviewer", "Senior-Engineer", None):
            with self.subTest(agent=agent):
                self.refused(self.project.install(self.plan, signer=(SIGNER, agent)), "cannot install")

    def test_the_signer_is_neither_the_reviewer_nor_the_author(self):
        # a reviewer's session is a plan reviewer's, so a signer cannot also be one; the author may be named anything
        self.refused(self.project.install(self.plan, signer=(session_id(200), "factory-signer")), "was launched as")
        self.refused(self.project.install(self.plan, signer=(session_id(100), "factory-signer")),
                     "also the author's or the reviewer's")

    def test_a_signer_without_the_plans_digest_cannot_sign(self):
        extra, env = fixture_sessions(self.project.tmp, [self.plan])
        write_session(env["FACTORY_SESSION_STORE_PI"], SIGNER, "factory-signer", ["install something else"])
        self.refused(self.command([self.plan], extra, env), "cannot install")

    def test_the_reviewer_is_a_plan_reviewer_who_read_this_plan_and_accepted_it(self):
        cases = {"another plan's digest": ({"review_term": "0" * 64}, "cannot be corroborated"),
                 "another agent": ({"reviewer_agent": "Senior-Engineer"}, "was launched as"),
                 "REVISE": ({"verdict": "VERDICT: REVISE\nFINDINGS: P1"}, "VERDICT: ACCEPT"),
                 "no findings line": ({"verdict": "VERDICT: ACCEPT"}, "VERDICT: ACCEPT"),
                 "text after the findings": ({"verdict": "VERDICT: ACCEPT\nFINDINGS: none\nSo far."}, "VERDICT: ACCEPT")}
        for label, (change, reason) in cases.items():
            with self.subTest(label):
                self.refused(self.project.install(self.plan, **change), reason)

    def test_the_author_is_a_persisted_session_that_is_not_the_reviewer(self):
        self.refused(self.project.install(self.plan, shared_author=session_id(200)), "also the author's")
        extra, env = fixture_sessions(self.project.tmp, [self.plan])
        extra[1] = "--author=plan.md=not-a-session"
        self.refused(self.command([self.plan], extra, env), "not a persisted Pi session")

    def test_a_plan_without_its_sessions_or_with_a_stranger_is_refused(self):
        extra, env = fixture_sessions(self.project.tmp, [self.plan])
        for label, argv, reason in (("none", [], "needs --review and --author"),
                                    ("stranger", extra + ["--review=other.md=" + session_id(7)], "not a plan of this run"),
                                    ("twice", extra + [extra[0]], "twice")):
            with self.subTest(label):
                self.refused(self.command([self.plan], argv, env), reason)

    def test_one_plan_of_two_that_fails_installs_neither(self):
        other = self.project.source("other.md", PLAN_TEXT.replace("PLAN-SF-001", "PLAN-SF-002"))
        self.refused(self.project.install(self.plan, other, review_term="0" * 64), "cannot be corroborated")

    def test_the_ack_needs_the_merged_validator(self):
        self.assertEqual(self.project.install(self.plan).returncode, 0)
        self.project.put("pipeline/validate_plan.py", "# an older, merged validator\n")
        self.project.git("add", "-A")
        self.project.git(*COMMIT, "commit", "-q", "-m", "older validator")
        self.project.repoint(self.project.git("rev-parse", "HEAD"))
        self.project.repolicy(dict(POLICY, section=POLICY["section"].replace("9\\.", "9[.]")))
        before = os.listdir(self.project.plans_dir())
        run = self.project.install(self.plan, ack=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("only merged validator code moves the pin", run.stderr)
        self.assertEqual(os.listdir(self.project.plans_dir()), before)

    def test_a_plan_after_the_cut_whose_review_weighs_nothing_is_refused_before_the_first_write(self):
        """A plan created 2026-12-26 installs only when the reviewer's last message weighs every path of its packets'
        records: one refusal line naming the plan, nothing written. A plan created the day before is not judged."""
        section = "WEAKENS/STRENGTHENS:\n- %s: neither: a fixture path; checked: read\n"
        late = self.project.source("plan.md", dated(1, "2026-12-26"))
        for path, fault in ((None, "the review holds no WEAKENS/STRENGTHENS: section"), ("b.py", "b.py: it is outside the scope")):
            with self.subTest(fault=fault):
                run = self.project.install(late, verdict=(section % path if path else "") + VERDICT)
                self.refused(run, "plan.md: the reviewer's last message is not weighed: review-weighs refused: " + fault)
                self.assertEqual(run.stderr.count("\n"), 1)  # one line
        run = self.project.install(late, verdict=section % "a.py" + VERDICT)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.project.plans_dir(), "plan.md")))
        other = Project()
        self.addCleanup(other.remove)  # a plan's bytes are never replaced, so the cut plan gets its own project
        run = other.install(other.source("plan.md", dated(1, "2026-12-25")))
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stderr)  # created before the cut: not judged
        for word in ("threading", "os.system", "popen"):
            self.assertNotIn(word, open(INSTALLER, encoding="utf-8").read())

    def test_the_review_is_judged_as_written_a_blank_line_ending_its_section(self):
        """The installer reads the raw message, as approve.sh does: an item after a blank line is no part of the section,
        and the same item without the blank line is, and is refused."""
        stray = "WEAKENS/STRENGTHENS:\n- a.py: neither: a fixture path; checked: read\n\n- b.py: maybe: stray\n"
        plan = self.project.source("plan.md", dated(1, "2026-12-26"))
        self.refused(self.project.install(plan, verdict=stray.replace("\n\n", "\n") + VERDICT), "b.py: it is outside the scope")
        run = self.project.install(plan, verdict=stray + VERDICT)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stderr)

    def test_a_large_plan_after_the_cut_is_judged_at_approve_not_at_install(self):
        """A plan of more than four packets installs on its structure review, which weighs no path: each of its
        packets' reviews is judged at approve.sh, not here. A plan of four with the same review is judged."""
        four = self.project.source("PLAN-SF-001-r1-four.md", dated(4, "2026-12-26"))
        self.refused(self.project.install(four, review_terms=[LINE]), "the reviewer's last message is not weighed")
        plan = self.project.source("PLAN-SF-001-r1-five.md", dated(5, "2026-12-26"))
        run = self.project.install(plan, review_terms=[LINE])  # as `large` runs it: the structure line, no section
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.project.plans_dir(), "PLAN-SF-001-r1-five.md")))

    def test_a_check_that_cannot_judge_refuses_in_one_line_and_writes_nothing(self):
        """The check's Cannot (stubbed: the validator keeps every real cause out of reach) is a refusal as the others are."""
        plan = self.project.source("PLAN-SF-001-r1-one.md", dated(1, "2026-12-26"))
        args = argparse.Namespace(worktree=self.project.worktree, plans=[plan], as_written=[], ack_validator=False,
                                  review=[], author=[])
        pairs = {os.path.basename(plan): ("a", "r", ["VERDICT: ACCEPT", "FINDINGS: none"], "")}
        module = importlib.util.spec_from_file_location("plans_install_inproc", INSTALLER)
        installer = importlib.util.module_from_spec(module)
        module.loader.exec_module(installer)
        cannot = mock.Mock(side_effect=installer.review_weighs.Cannot("review-weighs cannot judge: a stub"))
        with mock.patch.dict(os.environ, {"FACTORY_HOME": self.project.home, "HOME": self.project.user_home}), \
                mock.patch.object(installer, "check_sessions", return_value=("s", pairs)), \
                mock.patch.object(installer.review_weighs, "judge", cannot), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(installer.Refused) as refused:
                installer.install(profile.load(self.project.worktree, self.project.home), args)
        self.assertEqual((str(refused.exception).count("\n"), os.path.isdir(self.project.plans_dir())), (0, False))
        self.assertIn("PLAN-SF-001-r1-one.md: the reviewer's last message is not weighed: review-weighs cannot judge",
                      str(refused.exception))

    def test_as_written_needs_the_reviewers_own_line(self):
        old = self.project.source("old.md", PLAN_TEXT.replace("## 3. Discovery and evidence", "## 3. Findings"))
        extra, env = fixture_sessions(self.project.tmp, [old])  # a reviewer who wrote no AS-WRITTEN line
        run = self.command([old], extra + ["--as-written=old.md"], env)
        self.refused(run, "holds no line 'AS-WRITTEN: old.md'")
        self.assertEqual(self.project.install(old, as_written=["old.md"]).returncode, 0)


class KeptRows(unittest.TestCase):
    """An install keeps the signer-table rows of the plans it is not asked to install, or refuses naming the file."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.first = self.project.source("PLAN-SF-001-r1-feature-x.md", standard_plan("PLAN-SF-001", "r1", [PACKET]))
        self.second = self.project.source("PLAN-SF-002-r1-feature-y.md", standard_plan("PLAN-SF-002", "r1", [PACKET]))

    def index(self):
        with open(os.path.join(self.project.plans_dir(), "PLAN-INDEX.md"), encoding="utf-8") as handle:
            return handle.read()

    def table(self, text):
        return re.findall(r"^\| `([^`]+)` \| `[0-9a-f]{64}` \|$", text, re.M)

    def refuses_naming(self, name):
        before = self.index()
        run = self.project.install(self.second)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn(name, run.stderr)
        self.assertEqual(self.index(), before)
        self.assertFalse(os.path.exists(os.path.join(self.project.plans_dir(), os.path.basename(self.second))))

    def test_a_first_install_with_no_index_writes_the_validator_row_and_the_plan(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        self.assertEqual(self.table(self.index()), ["validate_plan.py", "PLAN-SF-001-r1-feature-x.md"])

    def test_a_second_install_keeps_the_first_plans_row_and_its_installed_by_line(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        line = [x for x in self.index().splitlines() if x.startswith("Installed by: PLAN-SF-001")]
        run = self.project.install(self.second)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        text = self.index()
        self.assertEqual(self.table(text), ["validate_plan.py", "PLAN-SF-001-r1-feature-x.md",
                                            "PLAN-SF-002-r1-feature-y.md"])
        self.assertEqual(len(line), 1)
        self.assertEqual([x for x in text.splitlines() if x.startswith("Installed by: PLAN-SF-001")], line)
        self.assertEqual(len([x for x in text.splitlines() if x.startswith("Installed by: PLAN-SF-002")]), 1)

    def test_a_kept_plans_changed_file_refuses_the_run_naming_it_and_writes_nothing(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        with open(os.path.join(self.project.plans_dir(), "PLAN-SF-001-r1-feature-x.md"), "a", encoding="utf-8") as h:
            h.write(" ")
        self.refuses_naming("PLAN-SF-001-r1-feature-x.md")

    def test_a_kept_plans_missing_file_refuses_the_run_naming_it(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        os.remove(os.path.join(self.project.plans_dir(), "PLAN-SF-001-r1-feature-x.md"))
        self.refuses_naming("PLAN-SF-001-r1-feature-x.md")

    def test_a_table_line_that_is_no_row_refuses_the_run_naming_the_index(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        path = os.path.join(self.project.plans_dir(), "PLAN-INDEX.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("| --- | --- |\n", "| --- | --- |\n| stray |\n", 1))
        self.refuses_naming("PLAN-INDEX.md")

    def test_a_duplicate_validator_row_or_kept_plan_row_refuses_the_run_naming_the_index(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        path = os.path.join(self.project.plans_dir(), "PLAN-INDEX.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for start in ("| `validate_plan.py`", "| `PLAN-SF-001-r1-feature-x.md`"):
            row = [x for x in text.splitlines(True) if x.startswith(start)][0]
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text.replace(row, row + row, 1))
            self.refuses_naming("PLAN-INDEX.md")

    def test_an_index_of_the_shape_before_the_installed_by_lines_keeps_its_row_and_invents_no_line(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        path = os.path.join(self.project.plans_dir(), "PLAN-INDEX.md")
        lines = [x for x in self.index().splitlines(True) if not x.startswith("Installed by:")]
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(lines))
        self.assertTrue(os.path.isfile(os.path.join(records_dir(self.project), "PLAN-SF-001-r1-feature-x.md.json")))
        shutil.rmtree(records_dir(self.project))  # an index from before the records has none
        self.assertEqual(self.project.install(self.second).returncode, 0)
        text = self.index()
        self.assertIn("PLAN-SF-001-r1-feature-x.md", self.table(text))
        self.assertNotIn("Installed by: PLAN-SF-001", text)

    def test_a_kept_plans_as_written_note_stays_and_the_second_install_needs_no_ack(self):
        old = self.project.source("old.md", PLAN_TEXT.replace("## 3. Discovery and evidence", "## 3. Findings"))
        self.assertEqual(self.project.install(old, as_written=["old.md"]).returncode, 0)
        run = self.project.install(self.second)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        digest = hashlib.sha256(PLAN_TEXT.replace("## 3. Discovery and evidence", "## 3. Findings").encode()).hexdigest()
        with open(os.path.join(self.project.plans_dir(), "validate_plan.py"), encoding="utf-8") as handle:
            self.assertIn("AS_WRITTEN = (%r,)" % digest, handle.read())
        self.assertIn("Accepted as written (earlier checks only): old.md\n", self.index())

    def test_a_plan_named_on_the_run_and_in_the_index_is_the_runs_and_still_needs_its_sessions(self):
        self.assertEqual(self.project.install(self.first).returncode, 0)
        run = self.project.install(self.first, self.second, signer=(None, ""))
        self.assertEqual(run.returncode, 1)
        self.assertIn("PI_SESSION_ID", run.stderr)


class Records(unittest.TestCase):
    """Each install writes one record per plan, whole and never rewritten, and the index is made from the records."""
    ONE, TWO = "PLAN-SF-001-r1-feature-x.md", "PLAN-SF-002-r1-feature-y.md"

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.one, self.two = (self.project.source(name, standard_plan("PLAN-SF-00%d" % number, "r1", [PACKET]))
                              for number, name in ((1, self.ONE), (2, self.TWO)))
        self.folder, self.records = self.project.plans_dir(), records_dir(self.project)

    def raw(self, *parts):
        with open(os.path.join(*parts), "rb") as handle:
            return handle.read()

    def page(self):
        return self.raw(self.folder, "PLAN-INDEX.md")

    def put(self, folder, name, raw):
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(raw)

    def drop(self, name):
        """Rewrite the page without NAME's row and `Installed by:` line."""
        gone = ("| `%s`" % name, "Installed by: %s:" % name)
        self.put(self.folder, "PLAN-INDEX.md", "".join(x for x in self.page().decode().splitlines(True)
                                                       if not x.startswith(gone)).encode())

    def test_a_page_that_lost_a_plan_is_made_again_from_the_records_and_no_record_is_rewritten(self):
        os.makedirs(self.records)  # an empty records folder holds no record
        self.assertEqual(self.project.install(self.one).returncode, 0)
        self.assertEqual(self.project.install(self.two).returncode, 0)
        junk = ".%s.json.1.tmp" % self.ONE
        self.put(self.records, junk, b"junk")
        kept, held = self.page(), {name: self.raw(self.records, name) for name in os.listdir(self.records)}
        self.drop(self.TWO)
        os.remove(os.path.join(self.folder, self.ONE))
        run = self.project.install(self.one, signer=(session_id(400), "factory-signer"), shared_author=session_id(300))
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(self.page(), kept)  # plan 1's line still names its first install
        self.assertEqual(self.raw(self.folder, self.ONE), self.raw(self.one))
        self.assertEqual(sorted(held), [junk, self.ONE + ".json", self.TWO + ".json"])
        self.assertEqual({name: self.raw(self.records, name) for name in os.listdir(self.records)}, held)
        line = b"Installed by: %s: signer " % self.ONE.encode()
        self.put(self.folder, "PLAN-INDEX.md", kept.replace(line, line + b"later "))
        self.assertEqual(self.project.install(self.two).returncode, 0)
        self.assertEqual(self.page(), kept)  # a plan's line is its record's, not the page's
        os.remove(os.path.join(self.records, self.ONE + ".json"))  # a plan of an index from before the records
        self.assertEqual(self.project.install(self.two).returncode, 0)
        self.assertEqual(self.page(), kept)  # keeps its row and its line from the page

    def test_a_bad_records_folder_or_record_refuses_the_run_naming_it_and_writes_nothing(self):
        self.assertEqual(self.project.install(self.one).returncode, 0)
        mine = os.path.join(self.records, self.ONE + ".json")
        self.assertTrue(os.path.isfile(mine))
        record = json.loads(self.raw(mine))
        dump = lambda **changes: (json.dumps(dict(record, **changes), sort_keys=True) + "\n").encode()
        digest = lambda *parts: hashlib.sha256(self.raw(*parts)).hexdigest()
        stray = hashlib.sha256(b"x\n").hexdigest()
        cases = [(self.ONE + ".json", raw, None) for raw in (
            b"[]\n", b"\xff\xfe", b"not json", b"[" * 100000,
            json.dumps({key: value for key, value in record.items() if key != "signer"}).encode(),
            dump(sha256=record["sha256"].upper()), dump(installed="2026-12-30T10:00:00"), dump(name=self.TWO),
            dump(signer="a\nb"))]
        cases += [("x.md.json", dump(name="../x.md"), None), ("..json", dump(name="."), None),
                  ("...json", dump(name=".."), None)]
        cases += [(name + ".json", dump(name=name, sha256=stray), name) for name in ("a|b.md", "a`b.md")]
        cases += [(name + ".json", dump(name=name, sha256=digest(self.folder, name)), None)
                  for name in ("validate_plan.py", "PLAN-INDEX.md")]
        backup = {path: os.path.join(self.project.tmp, "backup-%d" % number)
                  for number, path in enumerate((self.folder, self.records))}
        for path, copy in backup.items():
            shutil.copytree(path, copy)
        pipe = self.project.source("PLAN-SF-004-r1-a|b.md", standard_plan("PLAN-SF-004", "r1", [PACKET]))

        def refused(label, setup, words, plan):
            with self.subTest(label):
                setup()
                page, name = self.page(), os.path.basename(plan)
                run = self.project.install(plan)
                self.assertEqual((run.returncode, run.stdout, run.stderr.count("\n")), (1, "", 1), run.stdout)
                for word in words:
                    self.assertIn(word, run.stderr)
                self.assertEqual(self.page(), page)
                self.assertFalse(os.path.exists(os.path.join(self.folder, name)))
                self.assertFalse(os.path.exists(os.path.join(self.records, name + ".json")))
                for path, copy in backup.items():  # undo
                    (os.remove if os.path.isfile(path) else shutil.rmtree)(path)
                    shutil.copytree(copy, path)

        def bad(file, raw, extra):
            def setup():
                if extra:
                    self.put(self.folder, extra, b"x\n")
                self.put(self.records, file, raw)
            return setup

        def swap_folder():
            shutil.rmtree(self.records)
            self.put(os.path.dirname(self.records), os.path.basename(self.records), b"")

        for file, raw, extra in cases:
            refused(file + " " + repr(raw[:12]), bad(file, raw, extra), [os.path.join(self.records, file)], self.two)
        refused("a folder named like a record", lambda: os.mkdir(os.path.join(self.records, "d.json")),
                [os.path.join(self.records, "d.json")], self.two)
        refused("a plain file for the folder", swap_folder, [self.records], self.two)
        refused("a plan file changed by one byte",
                lambda: (self.drop(self.ONE), self.put(self.folder, self.ONE, self.raw(self.one) + b" ")),
                [mine, self.ONE], self.two)
        refused("a pipe in the run's plan", lambda: None, [os.path.basename(pipe)], pipe)

    def third(self):
        return self.project.source("PLAN-SF-003-r1-feature-z.md", standard_plan("PLAN-SF-003", "r1", [PACKET]))

    def names(self):
        """The signer table's plan names and the `Installed by:` plan names, each in page order."""
        text = self.page().decode()
        return (re.findall(r"^\| `([^`]+)` \| `[0-9a-f]{64}` \|$", text, re.M),
                re.findall(r"^Installed by: ([^:]+):", text, re.M))

    def test_rows_the_page_lacks_come_by_install_time_then_name(self):
        for number, name in enumerate((self.one, self.two)):
            self.assertEqual(self.project.install(name).returncode, 0)
        backup = {path: os.path.join(self.project.tmp, "backup-%d" % number)
                  for number, path in enumerate((self.folder, self.records))}
        for path, copy in backup.items():
            shutil.copytree(path, copy)
        three = self.third()
        for label, two, expected in (("two an hour earlier", "09", (self.TWO, self.ONE, os.path.basename(three))),
                                     ("equal times", "10", (self.ONE, self.TWO, os.path.basename(three)))):
            with self.subTest(label):
                for name, hour in ((self.ONE, "10"), (self.TWO, two)):
                    item = json.loads(self.raw(self.records, name + ".json"))
                    item["installed"] = "2020-01-01T%s:00:00Z" % hour
                    self.put(self.records, name + ".json", (json.dumps(item, sort_keys=True) + "\n").encode())
                self.drop(self.ONE), self.drop(self.TWO)
                run = self.project.install(three)
                self.assertEqual((run.returncode, run.stderr), (0, ""))
                self.assertEqual(self.names(), (["validate_plan.py", *expected], list(expected)))
                for path, copy in backup.items():  # undo
                    shutil.rmtree(path)
                    shutil.copytree(copy, path)

    def test_a_plan_put_back_is_as_written_exactly_when_the_installed_validator_says_so(self):
        validator, note = os.path.join(self.folder, "validate_plan.py"), b"Accepted as written (earlier checks only): "
        for plans, flags in (((self.one,), {"as_written": [self.ONE]}), ((self.two,), {})):
            self.assertEqual(self.project.install(*plans, **flags).returncode, 0)
        pin = self.raw(validator)
        self.assertIn(hashlib.sha256(self.raw(self.one)).hexdigest().encode(), pin)
        self.drop(self.ONE)
        self.put(self.folder, "PLAN-INDEX.md", re.sub(rb"\n" + note + rb".*\n", b"", self.page()))
        run = self.project.install(self.third())
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertIn(note + self.ONE.encode() + b"\n", self.page())  # put back as written
        self.assertEqual(self.raw(validator), pin)
        held = self.page()
        self.put(self.folder, "PLAN-INDEX.md", held.replace(b"\n" + note + self.ONE.encode() + b"\n", b""))
        lost = self.page()  # a kept plan keeps the page's line: the validator's digest alone does not name it
        run = self.project.install(self.two)
        self.assertEqual((run.returncode, self.raw(self.folder, "PLAN-INDEX.md"), self.raw(validator)), (1, lost, pin))
        self.assertIn("validate_plan.py moves the pin only with --ack-validator", run.stderr)
        self.put(self.folder, "PLAN-INDEX.md", held)
        kept = self.raw(self.records, self.ONE + ".json")
        run = self.project.install(self.one)  # a plan of the run takes the run's flag: none
        self.assertEqual((run.returncode, self.page(), self.raw(validator)), (1, held, pin))
        self.assertIn("validate_plan.py moves the pin only with --ack-validator", run.stderr)
        run = self.project.install(self.one, ack=True)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertNotIn(note, self.page())
        self.assertIn(b"AS_WRITTEN = ()", self.raw(validator))
        self.assertEqual(self.raw(self.records, self.ONE + ".json"), kept)
        self.drop(self.ONE)
        self.assertEqual(self.project.install(self.two).returncode, 0)
        self.assertIn("| `%s` |" % self.ONE, self.page().decode())
        self.assertNotIn(note, self.page())
        os.remove(validator)  # no installed validator: nothing is put back as written
        self.drop(self.ONE)
        self.assertEqual(self.project.install(self.two).returncode, 0)
        self.assertNotIn(note, self.page())


HOLD = """
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("plans_install", sys.argv[1])
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
real, calls = installer.read_records, []
def held(*args):
    if not calls:  # the first read of the records waits until the other install has made its own
        open(sys.argv[2], "w").close()
        end = time.time() + 30
        while not os.path.exists(sys.argv[3]) and time.time() < end:
            time.sleep(0.01)
    calls.append(1)
    return real(*args)
installer.read_records = held
sys.exit(installer.main(sys.argv[4:]))
"""
TRUNCATING = {"write_bytes", "write_text", "copy", "copyfile", "copy2", "copyfileobj"}


class Together(unittest.TestCase):
    """Installs that run at once: the index holds the plans of every run, and every write is whole."""
    attempt = VaultFound.attempt

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.plan = self.project.source("PLAN-SF-001-r1-feature-x.md", standard_plan("PLAN-SF-001", "r1", [PACKET]))
        self.folder, self.records, self.pages = self.project.plans_dir(), records_dir(self.project), 0

    def page(self):
        with open(os.path.join(self.folder, "PLAN-INDEX.md"), encoding="utf-8") as handle:
            return handle.read()

    def add(self, number):
        """A plan file and its record, as another install would leave them; the plan's name."""
        name, raw = "PLAN-SF-%03d-r1-feature-w.md" % number, standard_plan("PLAN-SF-%03d" % number, "r1", [PACKET]).encode()
        item = dict(name=name, plan="PLAN-SF-%03d" % number, revision="r1", sha256=hashlib.sha256(raw).hexdigest(),
                    signer="s", author="a", reviewer="r", installed="2026-12-30T10:00:00Z")
        for folder, file, data in ((self.folder, name, raw),
                                   (self.records, name + ".json", (json.dumps(item, sort_keys=True) + "\n").encode())):
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, file), "wb") as handle:
                handle.write(data)
        return name

    def after_each_page(self, act):
        """A `wrap`: ACT(the count) runs after each write of the index; the copy's other writes pass through."""
        def wrap(installer):
            real = installer.write

            def write(path, raw):
                real(path, raw)
                if os.path.basename(path) == "PLAN-INDEX.md":
                    self.pages += 1
                    act(self.pages)
            installer.write = write
        return wrap

    def test_two_installs_started_together_both_end_in_the_index(self):
        other = self.project.source("PLAN-SF-002-r1-feature-y.md", standard_plan("PLAN-SF-002", "r1", [PACKET]))
        argv, session_env = fixture_sessions(self.project.tmp, (self.plan, other))
        env = git_env(self.project.user_home)
        env.pop("PI_SESSION_ID", None)
        env.update(session_env, FACTORY_HOME=self.project.home)
        marks = [os.path.join(self.project.tmp, "read-%d" % number) for number in (0, 1)]
        runs = [subprocess.Popen([sys.executable, "-I", "-B", "-c", HOLD, INSTALLER, marks[number], marks[1 - number],
                                  self.project.worktree, path]
                                 + [arg for arg in argv if "=%s=" % os.path.basename(path) in arg], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for number, path in enumerate((self.plan, other))]
        done = [(run.communicate()[1], run.returncode) for run in runs]
        self.assertEqual(done, [("", 0), ("", 0)])
        names = sorted(os.path.basename(path) for path in (self.plan, other))
        text = self.page()
        self.assertEqual(sorted(re.findall(r"^\| `([^`]+)` \| `[0-9a-f]{64}` \|$", text, re.M)),
                         sorted(["validate_plan.py"] + names))
        self.assertEqual(sorted(re.findall(r"^Installed by: ([^:]+):", text, re.M)), names)
        self.assertTrue(all(name in text.rpartition("```\n")[2] for name in names))
        for name in names:
            with open(os.path.join(self.records, name + ".json"), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["name"], name)
        self.assertEqual([n for folder in (self.folder, self.records) for n in os.listdir(folder) if n.endswith(".tmp")], [])

    def test_a_record_written_after_the_page_is_on_the_page_made_again(self):
        with self.subTest("a valid record"):
            added = []
            self.assertIsNone(self.attempt(wrap=self.after_each_page(lambda count: added.append(self.add(2)) if count == 1 else None)))
            text = self.page()
            self.assertEqual(sorted(re.findall(r"^Installed by: ([^:]+):", text, re.M)),
                             sorted([os.path.basename(self.plan)] + added))
            self.assertIn("| `%s` |" % added[0], text)
            self.assertIn(added[0], text.rpartition("```\n")[2])
        for folder in (self.folder, self.records):
            shutil.rmtree(folder)
        self.pages = 0
        with self.subTest("no record added meanwhile"):
            self.assertIsNone(self.attempt(wrap=self.after_each_page(lambda count: None)))
            self.assertEqual(self.pages, 1)
        for folder in (self.folder, self.records):
            shutil.rmtree(folder)
        with self.subTest("a record that is a JSON list"):
            def bad(count):
                with open(os.path.join(self.records, "bad.json"), "w", encoding="utf-8") as handle:
                    handle.write("[]\n")
            error = self.attempt(wrap=self.after_each_page(bad))
            self.assertIn(os.path.join(self.records, "bad.json"), str(error))
            self.assertTrue(os.path.isfile(os.path.join(self.folder, os.path.basename(self.plan))))
            self.assertTrue(os.path.isfile(os.path.join(self.records, os.path.basename(self.plan) + ".json")))

    def test_records_still_coming_after_five_writes_stop_the_run_and_a_second_run_finishes(self):
        added = []
        error = self.attempt(wrap=self.after_each_page(lambda count: added.append(self.add(count + 1))))
        self.assertIn("PLAN-INDEX.md: records were added while this install wrote it five times: run it again", str(error))
        self.assertEqual(self.pages, 5)
        self.assertTrue(os.path.isfile(os.path.join(self.folder, os.path.basename(self.plan))))
        self.assertTrue(os.path.isfile(os.path.join(self.records, os.path.basename(self.plan) + ".json")))
        self.pages = 0
        self.assertIsNone(self.attempt(wrap=self.after_each_page(lambda count: None)))
        self.assertEqual(self.pages, 1)
        lines = re.findall(r"^Installed by: ([^:]+):", self.page(), re.M)
        self.assertEqual(sorted(lines), sorted([os.path.basename(self.plan)] + added))
        self.assertEqual(len(added), 5)

    def test_a_failed_move_removes_its_temporary_file(self):
        os.makedirs(self.folder)
        with mock.patch.object(os, "replace", side_effect=OSError("no")), self.assertRaises(OSError):
            plans_install.write(os.path.join(self.folder, "file"), b"x")
        self.assertEqual(os.listdir(self.folder), [])

    def test_every_write_of_the_installer_goes_through_one_temporary_file(self):
        with open(INSTALLER, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        found = {"truncating": [], "temporary": []}
        for top in tree.body:
            owner = top.name if isinstance(top, ast.FunctionDef) else None
            for call in (node for node in ast.walk(top) if isinstance(node, ast.Call)):
                func = call.func
                mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
                if isinstance(func, ast.Name) and func.id == "open":
                    opens = mode is not None and not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)
                                                      and not set(mode.value) & set("wax+"))
                else:
                    opens = isinstance(func, ast.Attribute) and (func.attr in TRUNCATING or (
                        func.attr == "open" and isinstance(func.value, ast.Name) and func.value.id == "os"))
                if opens:
                    found["truncating"].append(owner)
                if isinstance(func, ast.Name) and func.id == "temporary":
                    found["temporary"].append(owner)
        self.assertEqual(found["truncating"], ["temporary"])
        self.assertEqual(sorted(found["temporary"]), ["record", "write"])


class CircuitBreaker(unittest.TestCase):
    """The circuit breaker (REQ-BX-02, REQ-BX-03): with a method named and `[method] breaker_revisions` N above 0, a
    new plan of the run (no row of the index names it) whose revision is past N, or whose name and front matter
    disagree, is refused with one line, exit 1, before any write; an installed plan is never read for it, and with no
    method named, or the key 0 or absent, every install is as today. The cases are the plan's oracle, in its order.
    Each runs the installer as a command: none runs it in this process or patches anything."""

    THIRD = "PLAN-SF-001-r3-feature-x.md"  # the third revision's base name
    R3 = standard_plan("PLAN-SF-001", "r3", [PACKET])
    PAST = ("plans_install: %s: revision r%s is past the circuit breaker ([method] breaker_revisions = %d): re-pitch "
            "it as a new plan with a new number, or split it; do not revise it again")
    OTHER = ("plans_install: %s: its name says r%s but its front matter says r%s: the circuit breaker cannot tell "
             "its revision")
    MISMATCHED = (("PLAN-SF-001-r2-feature-x.md", "2", "r3"),  # (base name, the revision its name says, its own)
                  ("PLAN-SF-001-r3-feature-y.md", "3", "r2"))

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.folder = self.project.plans_dir()  # before any [method] table: each case must also run on today's loader
        self.text = self.project.profile_text()
        self.third = self.project.source(self.THIRD, self.R3)

    def save(self, name, revision, packets=(PACKET,), more=""):
        """A plan of the fixture id at REVISION (as written), its PACKETS, MORE appended to its body, saved as NAME."""
        return self.project.source(name, standard_plan("PLAN-SF-001", revision, packets) + more)

    def method(self, *lines):
        """Commit the saved profile text plus one [method] table of LINES: a second call replaces the table."""
        self.project.reprofile(self.text + "\n[method]\n" + "".join(line + "\n" for line in lines))

    def breaker(self, count):
        """The method `shaped-kanban` named, the breaker at COUNT."""
        self.method('name = "shaped-kanban"', "breaker_revisions = %d" % count)

    def held(self):
        """The plans folder's files and their bytes, {name: bytes}; {} while the folder is not there."""
        files = {}
        for name in os.listdir(self.folder) if os.path.isdir(self.folder) else ():
            with open(os.path.join(self.folder, name), "rb") as handle:
                files[name] = handle.read()
        return files

    def index(self):
        with open(os.path.join(self.folder, "PLAN-INDEX.md"), encoding="utf-8") as handle:
            return handle.read()

    def lines_of(self, name):
        """The index's row of NAME and its `Installed by:` line."""
        return [line for line in self.index().splitlines()
                if line.startswith(("| `%s` |" % name, "Installed by: %s: " % name))]

    def refused(self, run, line):
        """The run exits 1 with LINE as its one stderr line."""
        self.assertEqual((run.returncode, run.stderr), (1, line + "\n"), run.stdout)

    def installs(self, run):
        """The run exits 0 and says nothing on stderr."""
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout)

    def other_bytes(self, run, name):
        """The run refuses NAME for the bytes installed under it, exit 1, and no line names the breaker."""
        self.assertEqual((run.returncode, "circuit breaker" in run.stderr), (1, False), run.stderr)
        self.assertIn("%s is installed with other bytes" % name, run.stderr)

    def test_1_five_third_or_later_files_are_refused_with_the_first_line_and_no_folder_is_made(self):
        """`-r3-` holding r3, `-r4-` holding r4, `plan.md` holding r3, `-r3-` holding r3 whose body ends with a line
        `revision: r1`, and a large plan at r3 whose reviewer holds no structure line: the breaker speaks first."""
        self.breaker(2)
        five = [("WM%d" % number, "Packet %d" % number, "none", PACKET[3]) for number in range(1, 6)]  # as `wide`
        for name, revision, packets, more in (("PLAN-SF-001-r3-feature-x.md", "r3", (PACKET,), ""),
                                              ("PLAN-SF-001-r4-feature-x.md", "r4", (PACKET,), ""),
                                              ("plan.md", "r3", (PACKET,), ""),
                                              ("PLAN-SF-001-r3-body.md", "r3", (PACKET,), "revision: r1\n"),
                                              ("PLAN-SF-001-r3-large.md", "r3", five, "")):
            with self.subTest(name=name):
                run = self.project.install(self.save(name, revision, packets, more))
                self.refused(run, self.PAST % (name, revision[1:], 2))
                self.assertFalse(os.path.exists(self.folder))

    def test_2_a_revision_at_the_cap_installs(self):
        self.breaker(2)
        self.installs(self.project.install(self.save("PLAN-SF-001-r2-feature-x.md", "r2")))

    def test_3_a_name_and_a_front_matter_that_disagree_give_the_second_line_whatever_the_cap(self):
        self.breaker(2)
        for name, said, revision in self.MISMATCHED:
            with self.subTest(name=name):
                run = self.project.install(self.save(name, revision))
                self.refused(run, self.OTHER % (name, said, revision[1:]))

    def test_4_a_run_naming_a_first_and_a_third_revision_refuses_the_third_and_writes_nothing(self):
        self.breaker(2)
        run = self.project.install(self.save("PLAN-SF-001-r1-feature-x.md", "r1"), self.third)
        self.refused(run, self.PAST % (self.THIRD, "3", 2))
        self.assertFalse(os.path.exists(self.folder))

    def test_5_raising_the_cap_lets_the_same_third_revision_install(self):
        self.breaker(2)
        self.refused(self.project.install(self.third), self.PAST % (self.THIRD, "3", 2))
        self.breaker(3)  # replaces the table: never a second [method]
        self.installs(self.project.install(self.third))

    def test_6_the_changed_source_of_an_installed_plan_is_refused_for_its_bytes_not_by_the_breaker(self):
        self.installs(self.project.install(self.third))  # installed with no method
        changed = self.project.source(self.THIRD, self.R3.replace("A summary", "Another summary"))  # source changed
        self.breaker(2)
        self.other_bytes(self.project.install(changed), self.THIRD)

    def test_7_an_installed_third_revision_keeps_its_bytes_row_and_line_and_installs_again(self):
        """The plan 52 case: the third revision has a row, so the breaker never reads it."""
        self.installs(self.project.install(self.third))
        before = self.held()[self.THIRD], self.lines_of(self.THIRD)
        self.assertEqual(len(before[1]), 2)  # a row and an `Installed by:` line, there to be kept
        self.breaker(2)
        self.installs(self.project.install(self.save("PLAN-SF-001-r1-feature-x.md", "r1")))
        self.assertEqual((self.held()[self.THIRD], self.lines_of(self.THIRD)), before)
        self.installs(self.project.install(self.third))  # the same bytes again

    def test_8_the_key_at_0_or_at_its_maximum_or_a_table_with_no_name_installs_the_third_revision(self):
        for table in ('name = "shaped-kanban"\nbreaker_revisions = 0\n',  # 0: no breaker
                      'name = "shaped-kanban"\nbreaker_revisions = 999999\n',  # the maximum
                      "breaker_revisions = 2\n"):  # the key with no name: nothing changes
            with self.subTest(table=table):
                shutil.rmtree(self.folder, True)  # a fresh install: a plan with a row is never new
                self.method(*table.splitlines())
                self.installs(self.project.install(self.third))

    def test_9_a_negative_key_is_refused_at_load_naming_the_key_and_nothing_is_written(self):
        self.method('name = "shaped-kanban"', "breaker_revisions = -1")
        run = self.project.install(self.third)
        self.assertEqual((run.returncode, run.stderr.startswith("plans_install: ")), (1, True), run.stderr)
        self.assertIn("method.breaker_revisions: expected 0 (no budget) or a positive integer of at most "
                      "999999", run.stderr)
        self.assertFalse(os.path.exists(self.folder))

    def test_10_a_draft_in_the_plans_folder_with_no_row_is_a_new_plan_wherever_its_file_is(self):
        """Drafts live in the plans folder (`cb1-breaker-never-fires-drafts-live-in-plans-folder`): no row, so new."""
        self.breaker(2)
        self.installs(self.project.install(self.save("PLAN-SF-001-r1-feature-x.md", "r1")))
        draft = shutil.copyfile(self.third, os.path.join(self.folder, self.THIRD))
        before = self.held()
        self.refused(self.project.install(draft), self.PAST % (self.THIRD, "3", 2))
        self.assertEqual(self.held(), before)  # the index's bytes and the folder's file list, as before

    def test_11_a_cap_of_1_refuses_a_second_revision_and_passes_a_first(self):
        self.breaker(1)
        name = "PLAN-SF-001-r2-feature-x.md"
        self.refused(self.project.install(self.save(name, "r2")), self.PAST % (name, "2", 1))
        self.installs(self.project.install(self.save("PLAN-SF-001-r1-feature-x.md", "r1")))

    def test_12_a_draft_with_other_bytes_and_no_row_is_refused_for_its_bytes_not_by_the_breaker(self):
        """The ordering case (`cb1-case6-ordering-not-pinned`): the bytes check comes before the breaker."""
        self.breaker(2)
        self.installs(self.project.install(self.save("PLAN-SF-001-r1-feature-x.md", "r1")))
        with open(os.path.join(self.folder, self.THIRD), "w", encoding="utf-8") as handle:
            handle.write(self.R3.replace("A summary", "Another summary"))  # a draft with other bytes, and no row
        before = sorted(self.held())
        self.other_bytes(self.project.install(self.third), self.THIRD)
        self.assertEqual(sorted(self.held()), before)

    def test_13_a_revision_of_5000_digits_gets_the_first_line_and_never_a_traceback(self):
        """Past Python's 4300-digit limit for `int()`: the digits are compared as text, so nothing raises."""
        self.breaker(2)
        digits = "1" + "0" * 4999
        run = self.project.install(self.save("plan.md", "r" + digits))
        self.refused(run, self.PAST % ("plan.md", digits, 2))  # one line, exit 1: no Traceback
        self.assertFalse(os.path.exists(self.folder))

    def test_14_a_name_s_revision_with_leading_zeros_reads_as_its_number(self):
        self.breaker(2)
        name = "PLAN-SF-001-r03-feature-x.md"
        self.refused(self.project.install(self.save(name, "r3")), self.PAST % (name, "3", 2))  # r03 agrees with r3
        self.installs(self.project.install(self.save("PLAN-SF-001-r02-feature-x.md", "r2")))

    def test_g1_with_no_method_table_the_third_revision_and_the_two_mismatched_files_install(self):
        """Guard one: today's behaviour, which the change keeps."""
        for name, _, revision in self.MISMATCHED:
            self.installs(self.project.install(self.save(name, revision)))
        self.installs(self.project.install(self.third))

    def test_g2_a_method_table_with_a_name_and_no_key_installs_the_third_revision(self):
        """Guard two: a method named and the key absent (0) is today's behaviour."""
        self.method('name = "shaped-kanban"')
        self.installs(self.project.install(self.third))


class Frozen(unittest.TestCase):
    """The plan frozen in flight (REQ-FP-02): before its first write the installer refuses a plan of the run that an
    approved attempt, in any state, cites at other bytes, and a new revision of a plan with a live delivery; every
    cause is named in one line and no plans folder is made. A merged or closed delivery, the same bytes again and no
    attempts folder install as today; a record the listing cannot judge refuses the run naming it (live_deliveries.py)."""

    R1, R2 = "PLAN-SF-001-r1-feature-x.md", "PLAN-SF-001-r2-feature-x.md"
    OTHER = "b" * 64  # a digest no file has
    DIGEST = hashlib.sha256(PLAN_TEXT.encode("utf-8")).hexdigest()  # of the r2 file a run installs
    CITED = "%s is cited by the approved packet of %s at %s, not %s: a cited plan's bytes are never replaced"
    LIVE = ("%s revises a plan with a live delivery: %s (PLAN-SF-001/WM1, from %s): it merges or is closed first, or "
            "the change becomes a new plan")

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        self.folder = self.project.plans_dir()
        evidence = profile.load(self.project.worktree, self.project.home)["evidence"]
        self.attempts = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["attempts"])
        self.r2 = self.project.source(self.R2, PLAN_TEXT)

    def attempt(self, slug, plan, sha, approval=True, delivery=False, closed=False, packet_id="PLAN-SF-001/WM1"):
        """An attempt folder of SLUG under the project's attempts folder: a packet record citing PLAN at SHA for
        PACKET_ID (its plan_ref is text, never a path) and, as asked, the approval, the delivery record, closed.md."""
        folder = os.path.join(self.attempts, slug)
        os.makedirs(folder)
        record = {"packet_id": packet_id, "plan_ref": "local:/x/Knowledge/Plans/" + plan, "plan_sha256": sha}
        files = {"packet.json": json.dumps(record).encode("utf-8"), "plan-approval.json": b"{}", "delivery.json": b"{}",
                 "closed.md": b"pull request 7 closed: superseded\n"}
        for name, on in zip(files, (True, approval, delivery, closed)):
            if on:
                with open(os.path.join(folder, name), "wb") as handle:
                    handle.write(files[name])
        return folder

    def refused(self, run, line):
        """The run exits 1 with LINE as its one stderr line; no plans folder is made."""
        self.assertEqual((run.returncode, run.stderr), (1, "plans_install: " + line + "\n"), run.stdout)
        self.assertFalse(os.path.exists(self.folder))

    def test_a_file_an_approved_packet_cites_at_other_bytes_is_refused(self):
        """Live, merged and closed: a merged delivery's citation is the record of what was built; an open attempt never
        refuses. A control character of a cited sha256 or a packet id reaches no terminal raw."""
        control = "b" * 63 + "\x1b"  # a cited sha256 holding ESC
        for flags in ({"approval": True}, {"approval": True, "delivery": True}, {"approval": True, "closed": True}):
            with self.subTest(flags=sorted(flags)):
                shutil.rmtree(self.attempts, True)
                self.attempt("cited", self.R2, control, packet_id="PLAN-SF-001/WM\x1b1", **flags)
                self.refused(self.project.install(self.r2),
                             self.CITED % (self.R2, "cited", "b" * 63 + "\\u001b", self.DIGEST))
        shutil.rmtree(self.attempts, True)
        self.attempt("cited", self.R2, self.OTHER, approval=False)  # open: never refuses
        self.assertEqual(self.project.install(self.r2).returncode, 0)

    def test_a_revision_of_a_plan_with_a_live_delivery_is_refused(self):
        """With and without --ack-validator, and after the session checks: a run with no signer is refused for that
        first; each refusal leaves no plans folder."""
        self.attempt("live", self.R1, self.OTHER)
        for ack in (False, True):
            self.refused(self.project.install(self.r2, ack=ack), self.LIVE % (self.R2, "live", self.R1))
        run = self.project.install(self.r2, signer=(None, ""))
        self.assertEqual((run.returncode, run.stderr.startswith("plans_install: PI_SESSION_ID is unset")), (1, True),
                         run.stderr)
        self.assertFalse(os.path.exists(self.folder))

    def test_merged_closed_or_same_bytes_install_as_today(self):
        """A live attempt stops refusing once its delivery record, or closed.md, is there; a live attempt citing the
        run's own file at its own bytes, and no attempts folder, install; a symlinked closed.md cannot be judged."""
        for flags in ({"delivery": True}, {"closed": True}):
            shutil.rmtree(self.attempts, True)
            self.attempt("live", self.R1, self.OTHER, **flags)
            self.assertEqual(self.project.install(self.r2).returncode, 0)
        shutil.rmtree(self.attempts, True)
        self.attempt("own", self.R2, self.DIGEST)  # live, citing the run's own file at its own bytes
        self.assertEqual(self.project.install(self.r2).returncode, 0)  # the same bytes again
        shutil.rmtree(self.attempts, True)  # no attempts folder
        self.assertEqual(self.project.install(self.r2).returncode, 0)
        shutil.rmtree(self.folder, True)
        os.symlink(self.r2, os.path.join(self.attempt("linked", self.R1, self.OTHER), "closed.md"))
        run = self.project.install(self.r2)
        self.assertEqual((run.returncode, run.stderr.count("\n"), "linked" in run.stderr, "closed.md" in run.stderr),
                         (1, 1, True, True), run.stderr)
        self.assertFalse(os.path.exists(self.folder))

    def test_an_attempts_folder_that_cannot_be_read_refuses_naming_it(self):
        os.makedirs(os.path.dirname(self.attempts))
        with open(self.attempts, "wb") as handle:  # a regular file in the attempts folder's place
            handle.write(b"not a folder\n")
        run = self.project.install(self.r2)
        self.assertEqual((run.returncode, run.stderr.count("\n"), self.attempts in run.stderr), (1, 1, True), run.stderr)
        self.assertFalse(os.path.exists(self.folder))

    def test_every_frozen_attempt_and_plan_is_named_and_none_installs(self):
        """Two live attempts and a run of a clean plan beside the frozen r2: one line names both slugs in slug order,
        with and without the ack; neither file is installed."""
        for slug in ("b-live", "a-live"):
            self.attempt(slug, self.R1, self.OTHER)
        clean = self.project.source("clean.md", standard_plan("PLAN-SF-002", "r1", [PACKET]))
        line = "; ".join(self.LIVE % (self.R2, slug, self.R1) for slug in ("a-live", "b-live"))
        for ack in (False, True):
            self.refused(self.project.install(clean, self.r2, ack=ack), line)


if __name__ == "__main__":
    unittest.main()
