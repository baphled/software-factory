"""Specs (a) to (i) for new_packet.py: the written record loads through the gate's own grammar with the plan ids
the gate's PlanLayout reads and holds the specified fields (a); an existing record is refused with its bytes kept
(b); an unset or non-UUID PI_SESSION_ID writes nothing (c); an undelivered dependency is refused and a delivered
one resolves to the right refs (d); the printed digests are the written bytes' and the plan bytes' (e); a SLUG or
PLAN_FILE with `/` or `..` is usage (f); the plan_ref is the profile's prefix and fits the grammar's plan pattern
(g); a packet id the plan lacks (h) and a plan the installed validator refuses (i) are refused.

Each spec runs the tool as a command on a scratch project as in test_plans_install.py: a committed profile naming
this repository's admission-policy.json with a temporary evidence root, the installer run for a fixture plan of
two packets, the second depending on the first. Nothing outside the temporary folder is written."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)  # runner.*

import evidence_store  # noqa: E402
import front_matter  # noqa: E402
import new_packet  # noqa: E402
import next_packet  # noqa: E402
import profile  # noqa: E402
from test_plan_installed import REFUSED, STATES, checks, plan_text, put, table  # noqa: E402
from test_plans_install import fixture_sessions, standard_plan  # noqa: E402
from runner.admission.reconcile.disposition import MIN_STATEMENT, TOPICS  # noqa: E402
from runner.admission.reconcile.gate import PlanLayout  # noqa: E402
from runner.admission.reconcile.records import RecordGrammar, load_packet  # noqa: E402

BLANK = os.path.join(ROOT, "pipeline", "testdata", "blank-profile.toml")
INSTALLER = os.path.join(ROOT, "pipeline", "plans_install.py")
TOOL = os.path.join(ROOT, "pipeline", "new_packet.py")
COMMIT = ("-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@t")
SESSION_ID = "0123abcd-1111-4222-8333-444455556666"
PACKET_TYPE = "software-factory-work-packet-v1"

PLAN_TEXT = standard_plan("PLAN-SF-001", "r1", [("WM1", "First packet", "none", """```json
{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": ["a.py"], "watched": ["b.py"], "depends_on": []}
```
"""), ("WM2", "Second packet", "WM1", """```json
{"allowed_paths": ["b.py"], "protected_paths": [], "deliverables_new": ["b.py"], "watched": [], "depends_on": ["WM1"]}
```
""")])

KINDS = "fix feature docs"
LABELLED = PLAN_TEXT.replace("A fixture plan", "feature-fixture-plan: A fixture plan").replace(
    "| REQ-XX-01 | A behaviour |", "| REQ-XX-01 | feature-fixture-row: A behaviour |").replace(
    "\u2014 First packet", "\u2014 fix-first-packet: First packet").replace(
    "\u2014 Second packet", "\u2014 docs-second-packet: Second packet").replace(
    "**Requirements:** REQ-XX-01", "**Requirements:** the fixture behaviour (REQ-XX-01)").replace(
    "**Dependencies:** WM1", "**Dependencies:** the first packet (WM1)")
# a later bare mention of a packet id, in the risks section, after both headings
LATER = LABELLED.replace("## 11. Risks and recovery\n\nText.", "## 11. Risks and recovery\n\nThe slip risk is in WM2.")


def blank_text():
    with open(BLANK, encoding="utf-8") as handle:
        return handle.read()


def set_key(text, table, key, value):
    """The profile's text with the `key = ...` line of `[table]` replaced."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("[%s]" % table))
    for i in range(start + 1, len(lines)):
        if re.match(r"^(# )?%s\s*=" % re.escape(key), lines[i]):
            lines[i] = "%s = %s" % (key, json.dumps(value))
            return "\n".join(lines)
    raise KeyError("%s.%s is not one line of the blank profile" % (table, key))


def add_checks(text, **settings):
    """The profile's text with each `key = value` added under `[checks]` (the blank profile holds none of them)."""
    lines = "".join("%s = %s\n" % (key, json.dumps(value)) for key, value in settings.items())
    return text.replace("[checks]\n", "[checks]\n" + lines, 1)


def git_env(home):
    """A hermetic git: no global or system config, no FACTORY_HOME."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") and key != "FACTORY_HOME"}
    env.update(HOME=home, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    return env


class Project:
    """A scratch checkout whose committed profile names this repository's admission-policy.json (the packet type
    and the WM4 ref prefix set), home beside it; the installer and the tool run as commands on it."""

    def __init__(self, kinds="", policy="", **settings):
        self.tmp = tempfile.mkdtemp(prefix="new-packet.")
        self.worktree = os.path.join(self.tmp, "project")
        self.home = os.path.join(self.worktree, ".factory")
        self.user_home = os.path.join(self.tmp, "user-home")
        os.makedirs(self.home, 0o700)
        os.mkdir(self.user_home)
        self.put(".factory/.gitignore", "*\n")
        with open(os.path.join(ROOT, "admission-policy.json"), encoding="utf-8") as handle:
            self.put("admission-policy.json", handle.read())
        text = set_key(set_key(blank_text(), "evidence", "root", self.tmp), "evidence", "ref_prefix",
                       "local:/evidence")
        text = set_key(set_key(text, "admission", "policy", "admission-policy.json"),
                       "records", "packet_type", PACKET_TYPE)
        text = set_key(text, "checks", "commit_policy", policy)
        if kinds:
            settings["label_kinds"] = kinds
        else:
            settings.setdefault("plain_names", "off")  # the specs that mean no plain-name check
        self.put("factory.toml", add_checks(text, **settings))
        self.git("init", "-q", "-b", "trunk")
        self.git("add", "-A")
        self.git(*COMMIT, "commit", "-q", "-m", "one")
        self.put(".factory/source.toml", 'ref = "%s"\n' % self.git("rev-parse", "HEAD"))

    def put(self, name, text):
        with open(os.path.join(self.worktree, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.worktree, *args], env=git_env(self.user_home), capture_output=True)
        if done.returncode:
            raise AssertionError("git %s failed: %s" % (" ".join(args), done.stderr.decode().strip()))
        return done.stdout.decode().strip()

    def install(self, plan_path):
        extra, sessions = fixture_sessions(self.tmp, [plan_path])  # the install needs three fixture sessions
        env = git_env(self.user_home)
        env["FACTORY_HOME"] = self.home
        env.update(sessions)
        return subprocess.run([sys.executable, "-I", "-B", INSTALLER, self.worktree, plan_path] + extra,
                              env=env, capture_output=True, text=True, check=False)

    def run(self, slug, heading, plan="plan.md", session=SESSION_ID):
        env = git_env(self.user_home)
        env["FACTORY_HOME"] = self.home
        env["PI_SESSION_ID"] = session
        if session is None:
            env.pop("PI_SESSION_ID", None)
        return subprocess.run([sys.executable, "-I", "-B", TOOL, self.worktree, slug, heading, plan],
                              env=env, capture_output=True, text=True, check=False)

    def run_batch(self, *args, session=SESSION_ID):
        env = git_env(self.user_home)
        env.update(FACTORY_HOME=self.home, PI_SESSION_ID=session)
        return subprocess.run([sys.executable, "-I", "-B", TOOL, self.worktree, *args],
                              env=env, capture_output=True, text=True, check=False)

    def values(self):
        return profile.load(self.worktree, self.home).values

    def evidence_dir(self, name):
        evidence = self.values()["evidence"]
        return os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence[name])

    def record_path(self, slug):
        return os.path.join(self.evidence_dir("attempts"), slug, "packet.json")

    def deliver(self, attempt, packet_id, with_delivery=True):
        folder = os.path.join(self.evidence_dir("attempts"), attempt)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "packet.json"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"packet_id": packet_id}))
        if with_delivery:
            with open(os.path.join(folder, "delivery.json"), "w", encoding="utf-8") as handle:
                handle.write("{}\n")

    def remove(self):
        shutil.rmtree(self.tmp, True)


class Packet(unittest.TestCase):
    """One spec, one scratch project with the fixture plan installed."""

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        plan = os.path.join(self.project.tmp, "plan.md")
        with open(plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN_TEXT)
        run = self.project.install(plan)
        self.assertEqual((run.returncode, run.stderr), (0, ""))

    def record(self, slug):
        with open(self.project.record_path(slug), "rb") as handle:
            return handle.read()

    def grammar_and_ids(self):
        values = self.project.values()
        with open(os.path.join(self.project.evidence_dir("plans"), "plan.md"), "rb") as handle:
            plan_raw = handle.read()
        with open(os.path.join(self.project.worktree, "admission-policy.json"), encoding="utf-8") as handle:
            plan_ids = PlanLayout.from_policy(json.load(handle)).ids(plan_raw)
        return values, RecordGrammar.from_values(values), plan_ids, plan_raw

    def test_a_the_written_record_loads_and_holds_the_fields(self):
        run = self.project.run("feature-att-a", "WM1")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        raw = self.record("feature-att-a")
        self.assertEqual(stat.S_IMODE(os.stat(self.project.record_path("feature-att-a")).st_mode), 0o600)
        values, grammar, plan_ids, plan_raw = self.grammar_and_ids()
        record = load_packet(raw, plan_ids, grammar)
        evidence = values["evidence"]
        self.assertEqual(record["record_type"], values["records"]["packet_type"])
        self.assertEqual(record["packet_id"], "PLAN-SF-001/WM1")
        self.assertEqual(record["title"], "First packet")
        self.assertEqual(record["plan_ref"], evidence["ref_prefix"] + "/" + evidence["plans"] + "/plan.md")
        self.assertEqual(record["plan_sha256"], hashlib.sha256(plan_raw).hexdigest())
        self.assertEqual(record["author_session"], SESSION_ID)
        for key, expected in (("allowed_paths", ["a.py"]), ("protected_paths", []), ("deliverables_new", ["a.py"]),
                              ("watched", ["b.py"])):
            self.assertEqual(record[key], expected)
        self.assertEqual(record["dependencies"], [])
        disposition = record["release_disposition"]
        self.assertEqual(set(disposition), set(TOPICS))
        self.assertTrue(all(item["status"] == "not-applicable"
                            and len(item["statement"].strip()) >= MIN_STATEMENT for item in disposition.values()))

    def test_b_an_existing_record_is_refused_and_kept(self):
        self.assertEqual(self.project.run("feature-att-b", "WM1").returncode, 0)
        before = self.record("feature-att-b")
        self.assertEqual(self.project.run("feature-att-b", "WM1").returncode, 1)
        self.assertEqual(self.record("feature-att-b"), before)

    def test_b_a_symlinked_attempt_folder_is_refused_and_nothing_lands_outside(self):
        outside = tempfile.mkdtemp(prefix="new-packet-outside.")
        self.addCleanup(shutil.rmtree, outside, True)
        os.makedirs(self.project.evidence_dir("attempts"), exist_ok=True)
        os.symlink(outside, os.path.join(self.project.evidence_dir("attempts"), "escape"))
        run = self.project.run("escape", "WM1")
        self.assertEqual((run.returncode, os.listdir(outside)), (1, []))

    def test_b_a_refusal_leaves_no_temporary_file(self):
        self.assertEqual(self.project.run("feature-att-t", "WM1").returncode, 0)
        self.assertEqual(self.project.run("feature-att-t", "WM1").returncode, 1)
        folder = os.path.dirname(self.project.record_path("feature-att-t"))
        self.assertEqual(os.listdir(folder), ["packet.json"])
        self.assertEqual(os.stat(self.project.record_path("feature-att-t")).st_mode & 0o777, 0o600)

    def test_c_the_author_session_is_demanded(self):
        for slug, session in (("feature-att-c0", None), ("feature-att-c1", "not-a-uuid")):
            with self.subTest(session=session):
                run = self.project.run(slug, "WM1", session=session)
                self.assertEqual((run.returncode, "PI_SESSION_ID" in run.stderr), (1, True))
                self.assertFalse(os.path.exists(self.project.record_path(slug)))

    def test_a_dot_slug_is_a_usage_error_and_writes_nothing(self):
        root = os.path.dirname(os.path.dirname(self.project.record_path("feature-att-x")))  # the attempts folder
        listing = lambda: sorted(os.listdir(root)) if os.path.isdir(root) else None
        before = listing()
        for slug in (".", ".."):
            with self.subTest(slug=slug):
                run = self.project.run(slug, "WM1")
                self.assertEqual((run.returncode, "plain names" in run.stderr), (2, True))
                self.assertEqual(listing(), before)
                self.assertFalse(os.path.exists(os.path.join(root, "packet.json")))

    def test_d_dependencies_resolve_to_delivered_attempts(self):
        run = self.project.run("feature-att-d", "WM2")
        self.assertEqual(run.returncode, 1)  # no attempt at all
        self.project.deliver("dep-one", "PLAN-SF-001/WM1", with_delivery=False)
        run = self.project.run("feature-att-d", "WM2")
        self.assertEqual(run.returncode, 1)  # packet.json without a delivery.json beside it
        self.assertFalse(os.path.exists(self.project.record_path("feature-att-d")))
        self.project.deliver("dep-one", "PLAN-SF-001/WM1", with_delivery=True)
        run = self.project.run("feature-att-d", "WM2")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        values, grammar, plan_ids, _ = self.grammar_and_ids()
        record = load_packet(self.record("feature-att-d"), plan_ids, grammar)
        prefix, attempts = values["evidence"]["ref_prefix"], values["evidence"]["attempts"]
        self.assertEqual(record["dependencies"], [{"packet_id": "PLAN-SF-001/WM1",
                                                   "packet_ref": "%s/%s/dep-one/packet.json" % (prefix, attempts),
                                                   "delivery_ref": "%s/%s/dep-one/delivery.json" % (prefix, attempts)}])

    def test_e_the_printed_digests_are_the_bytes(self):
        run = self.project.run("feature-att-e", "WM1")
        self.assertEqual(run.returncode, 0)
        self.assertEqual(run.stdout.count("\n"), 1)
        found = re.fullmatch(r"packet (.+) \((\S+)\) packet_sha256=([0-9a-f]{64}) plan_sha256=([0-9a-f]{64})\n",
                             run.stdout)
        self.assertTrue(found, run.stdout)
        self.assertEqual(found[1], "First packet")
        self.assertEqual(found[2], "PLAN-SF-001/WM1")
        self.assertEqual(found[3], hashlib.sha256(self.record("feature-att-e")).hexdigest())
        with open(os.path.join(self.project.evidence_dir("plans"), "plan.md"), "rb") as handle:
            self.assertEqual(found[4], hashlib.sha256(handle.read()).hexdigest())

    def test_f_a_bad_slug_or_plan_name_is_usage(self):
        for name, slug, plan in (("slash slug", "a/b", "plan.md"), ("dotdot slug", "..", "plan.md"),
                                 ("slash plan", "feature-att-f", "x/y.md"), ("dotdot plan", "feature-att-f", ".."),
                                 ("leading dash", "-x", "plan.md")):
            with self.subTest(name=name):
                run = self.project.run(slug, "WM1", plan=plan)
                self.assertEqual(run.returncode, 2)
                self.assertFalse(os.path.exists(self.project.record_path("feature-att-f")))

    def test_g_the_plan_ref_is_the_prefix_and_fits_the_grammar(self):
        run = self.project.run("feature-att-g", "WM1")
        self.assertEqual(run.returncode, 0)
        values, grammar, plan_ids, _ = self.grammar_and_ids()
        record = load_packet(self.record("feature-att-g"), plan_ids, grammar)
        self.assertTrue(record["plan_ref"].startswith(values["evidence"]["ref_prefix"]))
        self.assertIsNotNone(grammar.plan.fullmatch(record["plan_ref"]))

    def test_h_a_packet_absent_from_the_plan_is_refused(self):
        run = self.project.run("feature-att-h", "WM9")
        self.assertEqual(run.returncode, 1)
        self.assertIn("WM9", run.stderr)
        self.assertFalse(os.path.exists(self.project.record_path("feature-att-h")))

    def test_i_a_plan_the_validator_refuses_is_refused(self):
        plans = self.project.evidence_dir("plans")
        digest = put(plans, "bad.md", PLAN_TEXT.replace("revision: r1", "revision: 2"))
        table(plans, [("bad.md", digest)])  # installed, so the installed check passes it and the validator refuses it
        run = self.project.run("feature-att-i", "WM1", plan="bad.md")
        self.assertEqual(run.returncode, 1)
        self.assertFalse(os.path.exists(self.project.record_path("feature-att-i")))

    def test_batch_writes_every_record_and_prints_every_digest(self):
        self.project.deliver("feature-d-one", "PLAN-SF-001/WM1")
        run = self.project.run_batch("plan.md", "feature-b-one=WM1", "feature-b-two=WM2")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), 2, run.stdout)
        for slug, line in zip(("feature-b-one", "feature-b-two"), lines):
            self.assertIn("packet_sha256=" + hashlib.sha256(self.record(slug)).hexdigest(), line)
        self.assertEqual(json.loads(self.record("feature-b-two"))["packet_id"], "PLAN-SF-001/WM2")

    def test_batch_refuses_a_repeated_slug_and_writes_nothing(self):
        run = self.project.run_batch("plan.md", "feature-b-one=WM1", "feature-b-one=WM2")
        self.assertEqual((run.returncode, "twice" in run.stderr), (2, True), run.stderr)
        self.assertFalse(os.path.exists(self.project.record_path("feature-b-one")))

    def test_batch_across_two_plans_is_a_usage_error(self):
        run = self.project.run_batch("plan.md", "feature-b-one=WM1", "other.md", "feature-b-two=WM2")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertFalse(os.path.exists(self.project.record_path("feature-b-one")))

    def test_batch_with_one_bad_packet_writes_none(self):
        run = self.project.run_batch("plan.md", "feature-b-one=WM1", "feature-b-two=WM9")
        self.assertEqual((run.returncode, "WM9" in run.stderr), (1, True), run.stderr)
        self.assertFalse(os.path.exists(self.project.record_path("feature-b-one")))
        self.assertEqual(self.project.run("feature-b-one", "WM1").returncode, 0)
        run = self.project.run_batch("plan.md", "feature-b-new=WM1", "feature-b-one=WM1")  # an existing record refuses the batch
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertFalse(os.path.exists(self.project.record_path("feature-b-new")))

    def test_the_old_arguments_are_never_read_as_a_batch(self):
        run = self.project.run("feature-b-old", "WM1")
        self.assertEqual((run.returncode, len(run.stdout.splitlines())), (0, 1), run.stderr)
        self.assertEqual(self.project.run_batch("plan.md", "feature-b-y=WM1", "WM2").returncode, 1)  # a bare id is not a pair
        self.assertFalse(os.path.exists(self.project.record_path("feature-b-y")))
        # Four arguments whose last holds no `=` are the old form, even with `=` in the packet id: the id is refused
        # as no packet of the plan, not read as a pair.
        run = self.project.run("feature-b-eq", "WM=1")
        self.assertEqual((run.returncode, "packet WM=1 is not a packet" in run.stderr), (1, True), run.stderr)
        self.assertEqual(self.project.run("feature-b-eq=x", "WM1").returncode, 2)  # no name holds `=`
        self.assertEqual(self.project.run("feature-b-eq", "WM1", plan="p=q.md").returncode, 2)

    def test_an_empty_packet_id_is_refused_in_the_old_form_and_a_usage_error_in_a_batch(self):
        self.assertEqual(self.project.run("feature-b-e", "").returncode, 1)
        self.assertEqual(self.project.run_batch("plan.md", "feature-b-e=").returncode, 2)

    def test_batch_with_a_symlinked_second_folder_writes_nothing(self):
        outside = tempfile.mkdtemp(prefix="new-packet-outside.")
        self.addCleanup(shutil.rmtree, outside, True)
        self.project.deliver("feature-d-one", "PLAN-SF-001/WM1")  # WM2 depends on WM1
        os.symlink(outside, os.path.join(self.project.evidence_dir("attempts"), "escape"))
        run = self.project.run_batch("plan.md", "feature-b-one=WM1", "escape=WM2")
        self.assertEqual((run.returncode, os.listdir(outside)), (1, []), run.stderr)
        self.assertFalse(os.path.exists(self.project.record_path("feature-b-one")))


class PlainLabels(unittest.TestCase):
    """A coded plan or slug is refused before anything is written, on the kinds the profile sets or the default
    kinds; the specs above run with `plain_names = "off"` and slugs that carry a kind word."""

    def project(self, plan_text, kinds=KINDS, **settings):
        project = Project(kinds, **settings)
        self.addCleanup(project.remove)
        plan = os.path.join(project.tmp, "plan.md")
        with open(plan, "w", encoding="utf-8") as handle:
            handle.write(plan_text)
        run = project.install(plan)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return project

    def nothing_written(self, project, slug):
        self.assertFalse(os.path.exists(project.record_path(slug)))

    def test_a_labelled_plan_and_slug_are_written(self):
        project = self.project(LABELLED)
        run = project.run("feature-demo-slug", "WM1")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertTrue(os.path.exists(project.record_path("feature-demo-slug")))

    def test_a_dated_slug_is_written(self):
        project = self.project(LABELLED)
        self.assertEqual(project.run("2026-12-15-feature-demo-slug", "WM1").returncode, 0)

    def test_a_coded_plan_is_refused_and_nothing_is_written(self):
        project = self.project(PLAN_TEXT)
        run = project.run("feature-demo-slug", "WM1")
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("line ", run.stderr)
        self.assertEqual(len(run.stderr.splitlines()), 1)
        self.nothing_written(project, "feature-demo-slug")

    def test_a_coded_slug_is_refused_and_nothing_is_written(self):
        project = self.project(LABELLED)
        run = project.run("att-j", "WM1")
        self.assertEqual((run.returncode, run.stdout), (1, ""))
        self.assertIn("att-j", run.stderr)
        self.nothing_written(project, "att-j")

    def test_the_name_is_checked_before_the_plan(self):
        project = self.project(PLAN_TEXT)
        run = project.run("att-j", "WM1")
        self.assertEqual(run.returncode, 1)
        self.assertIn("att-j", run.stderr)
        self.assertEqual(len(run.stderr.splitlines()), 1)

    def test_the_off_switch_leaves_a_coded_plan_alone(self):
        project = self.project(PLAN_TEXT, kinds="")
        self.assertEqual(project.run("feature-att-k", "WM1").returncode, 0)

    def test_a_project_that_sets_no_kinds_gets_the_default_kinds(self):
        project = self.project(PLAN_TEXT, kinds="", plain_names="on")
        coded = project.run("att-k", "WM1")
        self.assertEqual((coded.returncode, coded.stdout), (1, ""))
        self.assertIn("att-k", coded.stderr)
        plan = project.run("research-att-k", "WM1")
        self.assertEqual(plan.returncode, 1)  # the default kinds hold research, the coded plan is the fault
        self.assertIn("line ", plan.stderr)

    def test_malformed_kinds_refuse_and_write_nothing(self):
        project = self.project(LABELLED, kinds="fix|.*")
        run = project.run("feature-demo-slug", "WM1")
        self.assertEqual(run.returncode, 1)
        self.nothing_written(project, "feature-demo-slug")

    def test_a_later_bare_mention_is_refused_and_nothing_is_written(self):
        project = self.project(LATER)
        run = project.run("feature-demo-slug", "WM1")
        self.assertEqual((run.returncode, run.stdout, len(run.stderr.splitlines())), (1, "", 1), run.stderr)
        self.assertIn("WM2", run.stderr)
        self.nothing_written(project, "feature-demo-slug")

    def test_the_reviewed_commit_on_wins_over_a_worktree_that_says_off(self):
        project = self.project(LATER)
        project.put("factory.toml", add_checks(blank_text(), label_kinds=KINDS, plain_names="off"))  # the worktree's copy, never read
        run = project.run("feature-demo-slug", "WM1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("WM2", run.stderr)

    def test_the_reviewed_commit_off_skips_the_plan_and_the_limit_and_not_codes_apply(self):
        later = LATER
        self.assertEqual(self.project(later, plain_names="off").run("feature-demo-slug", "WM1").returncode, 0)
        self.assertEqual(self.project(later, bare_code_limit=1).run("feature-demo-slug", "WM1").returncode, 0)
        named = self.project(later.replace("WM2.", "H264."), not_codes="H264")
        self.assertEqual(named.run("feature-demo-slug", "WM1").returncode, 0)
        coded = self.project(LABELLED, plain_names="off").run("att-j", "WM1")  # the slug is checked even when off
        self.assertEqual(coded.returncode, 1)


BLOCK = """```json
{"allowed_paths": ["a.py"], "protected_paths": [], "deliverables_new": ["a.py"], "watched": [], "depends_on": []}
```
"""
class InstalledGate(unittest.TestCase):
    """The installed check runs in `make` before the validator is loaded (PLAN-SF-045, fix-installed-plan-gate)."""

    def project(self, **evidence):
        """A project whose store holds PLAN_TEXT installed; its profile's `[evidence]` holds each key given."""
        text = blank_text()
        for key, value in evidence.items():
            text = set_key(text, "evidence", key, value)
        with mock.patch(__name__ + ".blank_text", lambda: text):  # Project builds its profile through blank_text
            project = Project()
        self.addCleanup(project.remove)
        plan = os.path.join(project.tmp, "plan.md")
        put(project.tmp, "plan.md", PLAN_TEXT)
        self.assertEqual(project.install(plan).returncode, 0)
        return project

    def draft(self, project):
        """A plan the validator passes, in the plans folder and not in the index; its name."""
        put(project.evidence_dir("plans"), "draft.md", PLAN_TEXT.replace("revision: r1", "revision: r3"))
        return "draft.md"

    def slug(self, *numbers):
        """A plain label with NUMBERS spelled in letters (0 a, 1 b, 12 ab): a digit is no plain word."""
        return "feature-gate-" + "-".join("".join(chr(97 + int(digit)) for digit in str(number)) for number in numbers)

    def test_every_store_state_is_refused_or_passes_as_the_table_marks(self):
        project = self.project()
        plans, base = project.evidence_dir("plans"), os.path.join(project.tmp, "base-plans")
        shutil.copytree(plans, base)
        for number, state in enumerate(STATES):
            shutil.rmtree(plans)
            shutil.copytree(base, plans)
            for at, (name, _, code, _) in enumerate(checks(state, plans, plan_text)):
                with self.subTest(state=state[0], plan=name):
                    slug = self.slug(number, at)
                    run = project.run(slug, "WM1", plan=name)
                    self.assertEqual(run.returncode, code, run.stderr)
                    record = project.record_path(slug)
                    self.assertEqual(os.path.isfile(record), code == 0, run.stderr)
                    self.assertEqual(os.path.isdir(os.path.dirname(record)), code == 0, run.stderr)  # no attempt folder
                    self.assertEqual(REFUSED in run.stderr, code == 1 and os.path.isfile(os.path.join(plans, name)),
                                     run.stderr)  # the check's line is the refusal kept

    def test_the_installed_check_refuses_before_the_validator_is_loaded(self):
        project = self.project()
        put(project.evidence_dir("plans"), "bad.md", PLAN_TEXT.replace("revision: r1", "revision: 2"))  # no row
        run = project.run(self.slug(2, 1), "WM1", plan="bad.md")
        self.assertEqual((run.returncode, REFUSED in run.stderr, "installed validator refuses" in run.stderr),
                         (1, True, False), run.stderr)
        make = Path(ROOT, "pipeline", "new_packet.py").read_text(encoding="utf-8").split("\ndef make(", 1)[1]
        self.assertEqual(tuple(make.index(word) for word in ("_read(", "_installed(", "_validator(", "_labels(")),
                         tuple(sorted(make.index(word) for word in ("_read(", "_installed(", "_validator(", "_labels("))))

    def test_a_store_naming_another_index_and_validator_is_judged_by_them(self):
        project = self.project(plan_index="INDEX-OTHER.md", plan_validator="check_plan.py")
        run = project.run(self.slug(0, 1), "WM1")  # installed under the other two names
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stderr)
        draft = self.draft(project)  # INDEX-OTHER.md holds no row of it
        run = project.run(self.slug(0, 2), "WM1", plan=draft)
        self.assertEqual((run.returncode, REFUSED in run.stderr), (1, True), run.stderr)
        self.assertFalse(os.path.exists(project.record_path(self.slug(0, 2))))

    def test_the_batch_form_on_a_plan_with_no_row_writes_no_record_in_a_write_or_a_dry_run(self):
        project = self.project()
        draft = self.draft(project)
        run = project.run_batch(draft, self.slug(1, 1) + "=WM1", self.slug(1, 2) + "=WM1")
        self.assertEqual((run.returncode, run.stdout, REFUSED in run.stderr), (1, "", True), run.stderr)
        loaded = profile.load(project.worktree, project.home)
        for write in (False, True):  # the check-only pass of a batch, then a write: the same refusal
            with self.assertRaises(new_packet.Refused) as refused:
                new_packet.make(loaded, project.worktree, self.slug(1, 3), "WM1", draft, SESSION_ID, write=write)
            self.assertIn(REFUSED, str(refused.exception))
        self.assertEqual([n for n in (1, 2, 3) if os.path.exists(project.record_path(self.slug(1, n)))], [])


FIXTURES = os.path.join(ROOT, "specs", "plain-names", "fixtures")
KEYS = ["allowed_paths", "author_session", "deliverables_new", "dependencies", "packet_id", "plan_ref", "plan_sha256",
        "protected_paths", "record_type", "release_disposition", "title", "watched"]
# 89 columns of heading words, which fit no 72-column title; its label words fit
LONG_HEADING = "feature-parallel-delivery-scheduler: " + " ".join(["word"] * 18)
LABEL_TOO_LONG = "feature-" + "-".join(["word"] * 20) + ": " + " ".join(["word"] * 18)
OPEN_PR = "the PR needs open-pr.sh --title TEXT"


class PrTitleAdvice(unittest.TestCase):
    """The packet line carries the plain title; a second line says the PR needs `open-pr.sh --title TEXT` when no
    words fit (measured with the longest allowed type) or the commit policy cannot be used, and the record is the
    same either way. The commit policy is read from the worktree."""

    def packet(self, title, policy="", fixture=None, slug="feature-att-p", text=None):
        project = Project("", policy)
        self.addCleanup(project.remove)
        if fixture:
            shutil.copy(os.path.join(FIXTURES, fixture), os.path.join(project.worktree, policy))
        if text is not None:
            with open(os.path.join(project.worktree, policy), "w", encoding="utf-8") as handle:
                handle.write(text)
        plan = os.path.join(project.tmp, "plan.md")
        with open(plan, "w", encoding="utf-8") as handle:
            handle.write(standard_plan("PLAN-SF-001", "r1", [("WM1", title, "none", BLOCK)]))
        self.assertEqual(project.install(plan).returncode, 0)
        run = project.run(slug, "WM1")
        return project, run

    def sha(self, project, slug="feature-att-p"):
        with open(project.record_path(slug), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()

    def test_the_record_keeps_today_s_key_set_and_digest_binding(self):
        project, run = self.packet("First packet")
        with open(project.record_path("feature-att-p"), encoding="utf-8") as handle:
            self.assertEqual(sorted(json.load(handle)), KEYS)
        self.assertEqual(re.search(r"packet_sha256=([0-9a-f]{64})", run.stdout)[1], self.sha(project))
        self.assertEqual(run.stdout.count("\n"), 1)

    def test_a_label_that_fits_when_the_heading_does_not_gives_no_second_line(self):
        project, run = self.packet(LONG_HEADING)
        self.assertEqual((run.returncode, run.stderr, run.stdout.count("\n")), (0, "", 1))

    def test_no_words_fitting_gives_the_second_line_and_the_same_record(self):
        project, run = self.packet(LABEL_TOO_LONG)
        lines = run.stdout.splitlines()
        self.assertEqual((run.returncode, run.stderr, len(lines)), (0, "", 2))
        self.assertTrue(lines[1].startswith(OPEN_PR + ":"), lines[1])
        self.assertTrue(os.path.exists(project.record_path("feature-att-p")))

    def test_a_heading_that_fits_after_feat_but_not_after_refactor_gives_the_second_line(self):
        # no policy: 72 columns for the whole title, measured with `refactor`; the bracket is `(PLAN-SF-001 WM1)`
        room = 72 - len("refactor: ") - len(" (PLAN-SF-001 WM1)")
        project, run = self.packet("a" * room)
        self.assertEqual(run.stdout.count("\n"), 1)
        project, run = self.packet("a" * (room + 1), slug="feature-att-q")
        self.assertEqual(len(run.stdout.splitlines()), 2)

    def test_the_bad_policies_give_the_second_line_and_the_no_policy_record(self):
        baseline = self.sha(*self.packet(LONG_HEADING, slug="feature-att-base")[:1], "feature-att-base")
        for label, fixture in (("missing", None), ("not JSON", "not-json-policy.json"),
                               ("rules not an object", "rules-not-object-policy.json"),
                               ("upper-case", "upper-case-policy.json")):
            with self.subTest(policy=label):
                project, run = self.packet(LONG_HEADING, "commit-policy.json", fixture)
                lines = run.stdout.splitlines()
                self.assertEqual((run.returncode, run.stderr, len(lines)), (0, "", 2), run.stdout)
                self.assertTrue(lines[1].startswith(OPEN_PR), lines[1])
                self.assertEqual(self.sha(project), baseline)

    def test_a_policy_the_loader_accepts_but_lists_no_usable_type_gives_the_second_line(self):
        baseline = self.sha(*self.packet("First packet", slug="feature-att-base")[:1], "feature-att-base")
        for types in ("[]", "[3]"):
            for level in (1, 2):
                with self.subTest(types=types, level=level):
                    policy = '{"rules": {"type-enum": [%d, "always", %s]}}' % (level, types)
                    project, run = self.packet("First packet", "commit-policy.json", text=policy)
                    lines = run.stdout.splitlines()
                    self.assertEqual((run.returncode, run.stderr, len(lines)), (0, "", 2), run.stdout)
                    self.assertTrue(lines[1].startswith(OPEN_PR), lines[1])
                    self.assertEqual(self.sha(project), baseline)

    def test_the_policy_is_the_worktree_s_not_the_source_ref_s(self):
        # the file is put in the worktree after the source ref was committed: the ref holds none. Under the
        # lower-case policy the whole text is lower-cased, so a 72-column heading of one capital fits only when
        # lower-casing does not lengthen it; U+0130 lengthens it, so the second line proves this policy was read
        room = 72 - len(" (plan-sf-001 wm1)")
        title = "\u0130" + "a" * (room - 1)
        project, run = self.packet(title, "commit-policy.json", "lower-case-policy.json")
        self.assertEqual(len(run.stdout.splitlines()), 2, run.stdout)
        no_policy, run = self.packet("\u0130" + "a" * 29, slug="feature-att-r")
        self.assertEqual(len(run.stdout.splitlines()), 1, run.stdout)


class RepitchedSlug(unittest.TestCase):
    """A re-pitched story keeps its slug (PLAN-SF-098, fix-repitch-reuses-slug): an archived, never-built packet of
    another id under the slug is moved to `attempts/_archived/SLUG` with a MOVED.md, then the new packet is written;
    every other existing record is refused with its bytes kept. The old plan holds WM1 (PLAN-SF-001), the new plan
    two packets (PLAN-SF-002); the archive job is a landed job of `<evidence.root>/jobs` naming PLAN-SF-001 WM1."""

    SLUG, OLD, NEW = "feature-repitched-slug", "PLAN-SF-001/WM1", "PLAN-SF-002/WM1"
    JOB = "2026-12-24-chore-archive-plan-001-first-pitch"
    NEXT = standard_plan("PLAN-SF-002", "r1", [("WM1", "The re-pitched story", "none", BLOCK),
                                               ("WM2", "A second story", "none", BLOCK)])

    def setUp(self):
        self.project = Project()
        self.addCleanup(self.project.remove)
        for name, text in (("plan.md", PLAN_TEXT), ("next.md", self.NEXT)):
            put(self.project.tmp, name, text)
            self.assertEqual(self.project.install(os.path.join(self.project.tmp, name)).returncode, 0)
        self.attempts = self.project.evidence_dir("attempts")
        self.folder = os.path.join(self.attempts, self.SLUG)
        self.archived = os.path.join(self.attempts, "_archived")
        self.jobs = os.path.join(self.project.tmp, "jobs")

    def first(self):
        """The first pitch's packet under the slug; its bytes."""
        run = self.project.run(self.SLUG, "WM1")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return Path(self.folder, "packet.json").read_bytes()

    def job(self, name=None, landed=True, front=True, base=None):
        folder = os.path.join(base or self.jobs, name or self.JOB)
        os.makedirs(folder)
        head = "---\ntags: [job]\nkind: decide\ncreated: 2026-12-24\n---\n" if front else ""
        put(folder, "decide.md", head + "# PLAN-SF-001 packet WM1 archived (re-pitched)\n\nArchived.\n")
        if landed:
            put(folder, "landed.md", "landed 2026-12-24\n")

    def again(self):
        return self.project.run(self.SLUG, "WM1", plan="next.md")

    def snapshot(self, path=None):
        base = Path(path or self.attempts)
        return {str(item.relative_to(base)): item.read_bytes() if item.is_file() else None
                for item in sorted(base.rglob("*"))}

    def refused(self, run, word="never replaced"):
        self.assertEqual((run.returncode, run.stdout, word in run.stderr), (1, "", True), run.stderr)

    def assert_kept(self, before):
        self.assertEqual(self.snapshot(), before)  # the old record's bytes kept, nothing moved

    def test_j_an_archived_packet_under_the_slug_is_moved_aside_and_the_new_one_is_written(self):
        old = self.first()
        self.job()
        run = self.again()
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertTrue(re.fullmatch(r"packet The re-pitched story \(%s\) packet_sha256=[0-9a-f]{64} plan_sha256=[0-9a-f]{64}\n"
                                     % self.NEW, run.stdout), run.stdout)
        kept = os.path.join(self.archived, self.SLUG)
        self.assertEqual(Path(kept, "packet.json").read_bytes(), old)
        note = Path(kept, "MOVED.md").read_text(encoding="utf-8")
        for word in (self.JOB, self.OLD, self.NEW, self.SLUG):
            self.assertIn(word, note)
        self.assertEqual(sorted(os.listdir(kept)), ["MOVED.md", "packet.json"])
        self.assertEqual(os.listdir(self.folder), ["packet.json"])
        self.assertEqual(json.loads(Path(self.folder, "packet.json").read_bytes())["packet_id"], self.NEW)
        self.assertEqual(hashlib.sha256(Path(self.folder, "packet.json").read_bytes()).hexdigest(),
                         re.search(r"packet_sha256=(\S+)", run.stdout)[1])
        self.assertEqual((stat.S_IMODE(os.stat(os.path.join(kept, "MOVED.md")).st_mode),
                          stat.S_IMODE(os.stat(self.archived).st_mode)), (0o600, 0o700))

    def test_j_a_record_no_landed_job_names_is_refused_and_kept(self):  # (a)
        self.first()
        before = self.snapshot()
        self.refused(self.again())
        self.assert_kept(before)
        self.refused(self.project.run(self.SLUG, "WM1"))  # the same packet made twice, as today
        self.assert_kept(before)

    def test_j_a_delivery_beside_the_record_refuses_a_job_naming_it_or_not(self):  # (b)
        self.first()
        put(self.folder, "delivery.json", "{}\n")
        before = self.snapshot()
        self.refused(self.again())
        self.job()
        self.refused(self.again())
        self.assert_kept(before)

    def test_j_the_same_id_archived_and_never_built_refuses(self):  # (c)
        self.first()
        self.job()
        before = self.snapshot()
        self.refused(self.project.run(self.SLUG, "WM1"))  # PLAN-SF-001/WM1 again, from the first plan
        self.assert_kept(before)

    def test_j_a_record_that_is_no_object_with_a_string_id_refuses_as_now(self):  # (d)
        self.first()
        self.job()
        for text in ("not json", "[]", "null", '{"title": "x"}', '{"packet_id": 3}', '{"packet_id": ["%s"]}' % self.OLD):
            with self.subTest(record=text):
                put(self.folder, "packet.json", text)
                before = self.snapshot()
                self.refused(self.again())
                self.assert_kept(before)

    def test_j_a_record_that_is_a_symbolic_link_refuses_and_is_never_read(self):  # (e)
        old = self.first()
        self.job()
        outside = tempfile.mkdtemp(prefix="new-packet-outside.")
        self.addCleanup(shutil.rmtree, outside, True)
        put(outside, "packet.json", old.decode("utf-8"))  # a record that would move, were the link followed
        os.unlink(os.path.join(self.folder, "packet.json"))
        os.symlink(os.path.join(outside, "packet.json"), os.path.join(self.folder, "packet.json"))
        before = self.snapshot()
        self.refused(self.again())
        self.assertEqual((self.snapshot(), os.listdir(outside)), (before, ["packet.json"]))

    def test_j_an_existing_archived_slug_refuses_before_anything_moves(self):  # (f)
        self.first()
        self.job()
        for contents in ((), ("x.txt",)):
            with self.subTest(contents=contents):
                shutil.rmtree(self.archived, True)
                os.makedirs(os.path.join(self.archived, self.SLUG))
                for name in contents:
                    put(os.path.join(self.archived, self.SLUG), name, "x")
                before = self.snapshot()
                self.refused(self.again(), "_archived")
                self.assert_kept(before)

    def test_j_an_archived_that_is_a_link_or_a_file_refuses_before_anything_moves(self):  # (g)
        self.first()
        self.job()
        outside = tempfile.mkdtemp(prefix="new-packet-outside.")
        self.addCleanup(shutil.rmtree, outside, True)
        for kind in ("link", "file"):
            with self.subTest(kind=kind):
                if os.path.lexists(self.archived):
                    os.unlink(self.archived)
                if kind == "link":
                    os.symlink(outside, self.archived)
                else:
                    put(self.attempts, "_archived", "x")
                before = self.snapshot()
                self.refused(self.again(), "_archived")
                self.assertEqual((self.snapshot(), os.listdir(outside)), (before, []))

    def test_j_a_reader_that_cannot_be_loaded_is_one_refused_line_and_nothing_moves(self):  # (h)
        self.first()
        self.job()  # its decide.md holds a front-matter block
        before = self.snapshot()
        loaded = profile.load(self.project.worktree, self.project.home)
        for write in (False, True):
            with self.subTest(write=write), mock.patch.object(front_matter, "first_line",
                                                              side_effect=RuntimeError("the reader is gone")):
                with self.assertRaises(new_packet.Refused) as refused:
                    new_packet.make(loaded, self.project.worktree, self.SLUG, "WM1", "next.md", SESSION_ID, write=write)
                self.assertIn("the reader is gone", str(refused.exception))
                self.assertEqual(len(str(refused.exception).splitlines()), 1)
                self.assert_kept(before)

    def test_j_no_jobs_folder_refuses_as_now(self):  # (i)
        self.first()
        before = self.snapshot()
        self.assertFalse(os.path.exists(self.jobs))
        self.refused(self.again())
        self.assert_kept(before)

    def test_j_a_job_with_no_landed_note_refuses(self):  # (j)
        self.first()
        self.job(landed=False)
        before = self.snapshot()
        self.refused(self.again())
        self.assert_kept(before)

    def test_j_two_landed_jobs_are_both_named_in_folder_name_order(self):  # (k)
        self.first()
        self.job("2026-12-25-chore-archive-again")
        self.job("2026-12-24-chore-archive-first")
        self.assertEqual(self.again().returncode, 0)
        note = Path(self.archived, self.SLUG, "MOVED.md").read_text(encoding="utf-8")
        self.assertLess(note.index("2026-12-24-chore-archive-first"), note.index("2026-12-25-chore-archive-again"))

    def test_j_a_batch_checks_every_pair_before_it_moves_and_then_moves_and_writes(self):  # (l)
        self.first()
        self.job()
        self.project.deliver("feature-built-slug", "PLAN-SF-002/WM2")  # delivered: a second pair the check refuses
        before = self.snapshot()
        run = self.project.run_batch("next.md", self.SLUG + "=WM1", "feature-built-slug=WM2")
        self.assertEqual((run.returncode, run.stdout, "never replaced" in run.stderr), (1, "", True), run.stderr)
        self.assert_kept(before)
        run = self.project.run_batch("next.md", self.SLUG + "=WM1", "feature-fresh-slug=WM2")
        self.assertEqual((run.returncode, run.stderr, len(run.stdout.splitlines())), (0, "", 2))
        self.assertEqual(json.loads(Path(self.archived, self.SLUG, "packet.json").read_bytes())["packet_id"], self.OLD)
        self.assertEqual(json.loads(Path(self.folder, "packet.json").read_bytes())["packet_id"], self.NEW)
        self.assertTrue(os.path.isfile(self.project.record_path("feature-fresh-slug")))

    def test_j_a_fault_in_the_write_after_the_move_leaves_the_old_folder_whole_and_a_rerun_writes(self):  # (m)
        old = self.first()
        self.job()
        loaded = profile.load(self.project.worktree, self.project.home)
        with mock.patch.object(new_packet, "_write_new", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            new_packet.make(loaded, self.project.worktree, self.SLUG, "WM1", "next.md", SESSION_ID)
        kept = os.path.join(self.archived, self.SLUG)
        self.assertEqual((sorted(os.listdir(kept)), Path(kept, "packet.json").read_bytes()), (["MOVED.md", "packet.json"], old))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "packet.json")))
        self.assertEqual(self.again().returncode, 0)  # no record under the slug: written as today
        self.assertEqual(json.loads(Path(self.folder, "packet.json").read_bytes())["packet_id"], self.NEW)
        self.assertEqual(Path(kept, "packet.json").read_bytes(), old)

    def test_j_a_fault_writing_the_moved_note_moves_nothing(self):  # (m)
        self.first()
        self.job()
        before = self.snapshot()
        loaded = profile.load(self.project.worktree, self.project.home)
        with mock.patch.object(new_packet.os, "replace", side_effect=OSError("no space")), self.assertRaises(OSError):
            new_packet.make(loaded, self.project.worktree, self.SLUG, "WM1", "next.md", SESSION_ID)
        self.assert_kept(before)  # no MOVED.md, no temporary file, no _archived

    def test_j_after_the_move_the_readers_see_the_new_packet_and_no_archived_folder(self):  # (n)
        self.first()
        self.job()
        self.assertEqual(self.again().returncode, 0)
        states, _ = next_packet.attempts_of(self.attempts, self.project.values()["records"])
        self.assertEqual(states, {self.NEW: (1, self.SLUG)})
        found = evidence_store.Store(self.attempts, "root", "root").found
        self.assertEqual([item.name for item in found], [self.SLUG])

    def test_j_a_job_only_in_the_plan_home_is_not_read_by_the_move(self):  # (o)
        self.first()
        elsewhere = os.path.join(self.project.tmp, "elsewhere")
        self.job(base=elsewhere)
        before = self.snapshot()
        with mock.patch.dict(os.environ, {"FACTORY_PLAN_HOME": elsewhere}):
            self.refused(self.again())
        self.assert_kept(before)


if __name__ == "__main__":
    unittest.main()
