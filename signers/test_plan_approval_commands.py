"""The plan-approval signer runs the project's work-model commands (source.packet_ids, source.load_packet,
source.check_approval) as the contract of stages/00-plan-approval.md says, and keeps the embedded programs as the
fallback while a profile names none.

The fixture is test_attest_plan_approval.py's. A stand-in command, `scripts/work_commands.py`, is written into the
fixture's source checkout; it implements the contract over the same fake records module the embedded program imports,
and refuses unless it is run isolated (`-I -B`), in the checkout, with PATH and LC_ALL alone in its environment, so
a runner that loosens any of those fails here. `scripts/emit.py` prints what a spec tells it (stdout, exit code,
stderr, delay) for the refusal specs. Both paths run in one process: the signer's command constants are patched with
`mock.patch.object` (no reload), empty meaning the embedded path. Every refusal writes no receipt.
"""
import io
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

import test_attest_plan_approval as spec
from test_attest_plan_approval import pa, read_bytes, write

STAND_IN = r'''"""Stand-in project command: ids, load and check over the fixture's fake records module."""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if not (sys.flags.isolated and sys.flags.dont_write_bytecode):
    sys.exit("not run with -I -B")
if os.path.realpath(os.getcwd()) != os.path.realpath(ROOT):
    sys.exit("working directory is not the checkout")
if set(os.environ) - {"PATH", "LC_ALL"}:
    sys.exit("environment holds " + ",".join(sorted(set(os.environ) - {"PATH", "LC_ALL"})))
verb = sys.argv[1]
raw = sys.stdin.buffer.read()
if verb == "ids":
    text = raw.decode("utf-8")
    plan_id = re.search(r"^id: (PLAN-[A-Z][A-Z0-9-]*-[0-9]{3})$", text, re.M)[1]
    ids, packets = {plan_id}, False
    for line in text.splitlines():
        if line.startswith("## "):
            packets = line.startswith(sys.argv[2])
        heading = re.fullmatch(r"### ([A-Z][A-Z0-9]*[0-9]+[a-z]?(?:\.[0-9]+)?) — (\S.*)", line)
        if packets and heading:
            ids.add(plan_id + "/" + heading[1])
    print(json.dumps({"packet_ids": sorted(ids)}))
    sys.exit(0)
from scripts.reconcile_config import ReconcileError
from scripts.reconcile_records import load_approval, load_packet
from scripts.review_signature import verify_signature
try:
    if verb == "load":
        result = {"packet": load_packet(raw, json.loads(sys.argv[2]))}
    else:
        receipt = load_approval(raw, json.loads(sys.argv[2]))
        verify_signature(receipt, sys.argv[3])
        result = {"key_id": receipt["attestation"]["key_id"]}
except ReconcileError as error:
    sys.exit(str(error))
sys.stdout.write(json.dumps(result))
'''

EMIT = '''"""Prints what it is told: stdout, exit code, stderr, delay in seconds."""
import sys, time
out, code, err, wait = sys.argv[1:5]
time.sleep(float(wait))
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(int(code))
'''

STAND_IN_FILE = "scripts/work_commands.py"
EMIT_FILE = "scripts/emit.py"
MOVING = ("approved_at", "attestation")  # the clock and the signature that covers it
LINE = re.compile(r"plan-approval: command path; ids=(\S+) load=(\S+) check=(\S+); source commit (\S+)\n")


def stand_in_commands(heading=None):
    """The three argv tuples of the stand-in: the profile's keys as a project would set them."""
    return ((STAND_IN_FILE, "ids", heading or pa.PACKETS_HEADING), (STAND_IN_FILE, "load"),
            (STAND_IN_FILE, "check"))


def emit(stdout="", code=0, stderr="", wait=0):
    return (EMIT_FILE, stdout, str(code), stderr, str(wait))


class CommandFixture(spec.SignerFixture):
    """The signer fixture with the two command scripts in its source checkout, and `use` to choose the path."""

    def setUp(self):
        super().setUp()
        write(os.path.join(self.root, STAND_IN_FILE), STAND_IN)
        write(os.path.join(self.root, EMIT_FILE), EMIT)

    def use(self, ids=None, load=None, check=None):
        """Patch the signer's three command constants (the stand-in's, unless given); returns the stderr capture."""
        defaults = stand_in_commands()
        for name, value in (("PACKET_IDS_COMMAND", ids or defaults[0]), ("LOAD_PACKET_COMMAND", load or defaults[1]),
                            ("CHECK_APPROVAL_COMMAND", check or defaults[2])):
            patcher = mock.patch.object(pa, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def sign(self, **overrides):
        """Sign with stderr captured in `self.stderr` (the command path prints its one line there)."""
        self.stderr = io.StringIO()
        with mock.patch("sys.stderr", self.stderr):
            return super().sign(**overrides)

    def sign_capturing(self, **overrides):
        result = self.sign(**overrides)
        return result, self.stderr.getvalue()


class CommandPathTest(CommandFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.use()

    def test_the_stand_in_signs_a_receipt_that_verifies(self):
        self.assertEqual(self.sign(), 0)
        spec.verify_signature(spec.read_json(self.out), self.public)

    def test_one_stderr_line_names_the_three_files_and_the_source_commit(self):
        _, err = self.sign_capturing()
        found = LINE.fullmatch(err)
        self.assertIsNotNone(found, repr(err))
        self.assertEqual(found.groups(), (STAND_IN_FILE, STAND_IN_FILE, STAND_IN_FILE, "unknown"))

    def test_the_stderr_line_names_the_commit_of_a_git_checkout(self):
        env = spec.git_env(self.tmp)
        spec.git(self.root, "init", "-q", env=env)
        spec.git(self.root, "add", "-A", env=env)
        spec.git(self.root, *spec.COMMITTER, "commit", "-q", "-m", "x", env=env)
        head = spec.git(self.root, "rev-parse", "HEAD", env=env)
        _, err = self.sign_capturing()
        self.assertEqual(LINE.fullmatch(err).group(4), head)

    def test_a_checkout_inside_another_repository_is_unknown_not_the_outer_commit(self):
        env = spec.git_env(self.tmp)
        spec.git(self.tmp, "init", "-q", env=env)
        spec.git(self.tmp, "add", "-A", env=env)
        spec.git(self.tmp, *spec.COMMITTER, "commit", "-q", "-m", "x", env=env)
        _, err = self.sign_capturing()
        self.assertEqual(LINE.fullmatch(err).group(4), "unknown")

    def test_the_stderr_line_is_printed_before_anything_is_signed(self):
        os.remove(self.approval_key)
        with self.assertRaises(SystemExit):
            self.sign()
        self.assertTrue(LINE.fullmatch(self.stderr.getvalue()))

    def test_the_command_path_prints_no_line_on_the_fallback(self):
        with mock.patch.multiple(pa, PACKET_IDS_COMMAND=(), LOAD_PACKET_COMMAND=(), CHECK_APPROVAL_COMMAND=()):
            result, err = self.sign_capturing()
        self.assertEqual((result, err), (0, ""))

    def test_both_paths_give_the_same_packet_ids_on_the_fixture_plan(self):
        plan = spec.PLAN.encode()
        via_command = pa.admit_plan(plan, self.validator, self.root)
        with mock.patch.multiple(pa, PACKET_IDS_COMMAND=(), LOAD_PACKET_COMMAND=(), CHECK_APPROVAL_COMMAND=()):
            via_embedded = pa.admit_plan(plan, self.validator, self.root)
        self.assertEqual(via_command, via_embedded)
        self.assertEqual(via_command[1], spec.IDS)

    def test_both_paths_write_the_same_receipt_but_for_the_clock_and_its_signature(self):
        self.sign()
        command = {key: value for key, value in spec.read_json(self.out).items() if key not in MOVING}
        os.remove(self.out)
        with mock.patch.multiple(pa, PACKET_IDS_COMMAND=(), LOAD_PACKET_COMMAND=(), CHECK_APPROVAL_COMMAND=()):
            self.sign()
        embedded = {key: value for key, value in spec.read_json(self.out).items() if key not in MOVING}
        self.assertEqual(command, embedded)

    def test_the_fixed_arguments_of_the_profile_reach_the_command(self):
        self.use(ids=(STAND_IN_FILE, "ids", "## 99."))
        self.refused("refused by " + STAND_IN_FILE, "packet_id is invalid")

    def test_the_command_runs_isolated_in_the_checkout_with_the_reduced_environment(self):
        os.environ["FACTORY_TEST_SENTINEL"] = "leak"
        self.assertEqual(self.sign(), 0)

    def test_the_stand_in_itself_refuses_a_loose_interpreter_so_the_isolation_spec_bites(self):
        path = os.path.join(self.root, STAND_IN_FILE)
        run = subprocess.run([sys.executable, path, "ids", "x"], capture_output=True, cwd=self.root)
        self.assertEqual((run.returncode, run.stderr.strip()), (1, b"not run with -I -B"))
        run = subprocess.run([sys.executable, "-I", "-B", path, "ids", "x"], capture_output=True, cwd=self.tmp)
        self.assertEqual(run.stderr.strip(), b"working directory is not the checkout")
        run = subprocess.run([sys.executable, "-I", "-B", path, "ids", "x"], capture_output=True, cwd=self.root,
                             env={"PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8", "SENTINEL": "1"})
        self.assertEqual(run.stderr.strip(), b"environment holds SENTINEL")

    def test_the_timeout_is_sixty_seconds(self):
        self.assertEqual(pa.COMMAND_TIMEOUT, 60)

    def test_a_command_that_outlives_the_timeout_is_refused(self):
        self.use(load=emit(wait=5))
        with mock.patch.object(pa, "COMMAND_TIMEOUT", 0.5):
            self.refused("refused by " + EMIT_FILE + ": timed out after 0.5 s")

    def test_exit_one_shows_only_the_last_stderr_line(self):
        self.use(load=emit(code=1, stderr="first\nsecond\n\nthird reason\n"))
        message = self.refused("refused by " + EMIT_FILE + ": third reason")
        self.assertNotIn("second", message)

    def test_any_other_exit_is_refused_with_the_last_line(self):
        self.use(load=emit(code=2, stderr="usage error\n"))
        self.refused("refused by " + EMIT_FILE + ": usage error")

    def test_a_refusal_without_stderr_says_so(self):
        self.use(load=emit(code=1))
        self.refused("refused by " + EMIT_FILE + ": no diagnostic")

    def test_stdout_that_is_not_json_is_refused(self):
        self.use(check=emit(stdout="not json"))
        self.refused("refused by " + EMIT_FILE + ": bad stdout: not JSON")

    def test_a_checkout_with_no_git_on_the_path_is_unknown_and_still_signs(self):
        real = pa.subprocess.run

        def only_git_fails(command, *args, **kwargs):
            if command[0] == "git":
                raise FileNotFoundError("git")
            return real(command, *args, **kwargs)

        with mock.patch.object(pa.subprocess, "run", only_git_fails):
            result, err = self.sign_capturing()
        self.assertEqual((result, LINE.fullmatch(err).group(4)), (0, "unknown"))

    def test_stdout_nested_too_deep_to_decode_is_refused_not_a_crash(self):
        self.use(check=emit(stdout="[" * 100000))
        self.refused("refused by " + EMIT_FILE + ": bad stdout: not JSON")

    def test_a_missing_first_argv_file_is_refused_naming_it(self):
        self.use(check=("scripts/nope.py",))
        self.refused("has no scripts/nope.py", "FACTORY_SOURCE_WORKTREE")

    def test_a_symlink_leaving_the_checkout_is_refused(self):
        outside = write(os.path.join(self.tmp, "outside.py"), "raise SystemExit('ran outside')")
        os.symlink(outside, os.path.join(self.root, "scripts", "link.py"))
        self.use(load=("scripts/link.py",))
        self.refused("scripts/link.py resolves outside the checkout")

    def test_a_first_item_that_climbs_out_or_is_absolute_is_refused_at_run_time_too(self):
        for item in ("../outside.py", os.path.join(self.tmp, "outside.py")):
            with self.subTest(item=item):
                write(os.path.join(self.tmp, "outside.py"), "raise SystemExit('ran outside')")
                self.use(ids=(item,))
                self.refused(item, "outside the checkout")

    def test_a_symlink_that_stays_inside_the_checkout_runs(self):
        os.symlink(os.path.join(self.root, STAND_IN_FILE), os.path.join(self.root, "scripts", "alias.py"))
        self.use(load=("scripts/alias.py", "load"))
        self.assertEqual(self.sign(), 0)

    def test_source_worktree_names_the_checkout_the_commands_run_from(self):
        other = os.path.join(self.tmp, "other")
        spec.copy_modules(self.root, other)
        write(os.path.join(other, STAND_IN_FILE), STAND_IN)
        write(os.path.join(self.root, STAND_IN_FILE), "raise SystemExit('the default checkout ran')")
        self.assertEqual(self.sign(source_worktree=other), 0)
        os.remove(self.out)
        self.refused("the default checkout ran")

    def test_modules_need_not_be_set_on_the_command_path(self):
        with mock.patch.object(pa, "SOURCE_MODULES", ()):
            self.assertEqual(self.sign(), 0)

    def test_the_first_file_missing_from_the_checkout_is_not_a_module_check(self):
        with mock.patch.object(pa, "SOURCE_MODULES", ("scripts/absent.py",)):
            self.assertEqual(self.sign(), 0)


def shape_case(command, stdout, fragment):
    """A spec: `command` (ids, load or check) prints STDOUT, exit 0; the signer refuses naming FRAGMENT."""
    def test(self):
        self.use(**{command: emit(stdout=stdout)})
        self.refused("refused by " + EMIT_FILE + ": bad stdout: ", fragment)
    return test


PACKET = {"packet_id": "PLAN-EXAMPLE-001/SIGNER1", "plan_ref": "r", "plan_sha256": "s", "author_session": "a",
          "protected_paths": []}
SHAPES = {
    "ids_non_object": ("ids", "[]", "not a JSON object"),
    "ids_missing_key": ("ids", "{}", "keys are []"),
    "ids_extra_key": ("ids", json.dumps({"packet_ids": ["P-A-001"], "more": 1}), "keys are"),
    "ids_wrong_type": ("ids", json.dumps({"packet_ids": "P-A-001"}), "packet_ids must be a non-empty list"),
    "ids_entry_wrong_type": ("ids", json.dumps({"packet_ids": [1]}), "packet_ids must be a non-empty list"),
    "ids_empty_list": ("ids", json.dumps({"packet_ids": []}), "packet_ids must be a non-empty list"),
    "ids_unsorted": ("ids", json.dumps({"packet_ids": ["PLAN-A-001/B1", "PLAN-A-001"]}), "sorted without duplicates"),
    "ids_duplicate": ("ids", json.dumps({"packet_ids": ["PLAN-A-001", "PLAN-A-001"]}), "sorted without duplicates"),
    "ids_no_plan_id": ("ids", json.dumps({"packet_ids": ["PLAN-A-001/B1"]}), "hold the plan id"),
    "ids_two_plan_ids": ("ids", json.dumps({"packet_ids": ["PLAN-A-001", "PLAN-B-002"]}), "hold the plan id"),
    "ids_foreign_item": ("ids", json.dumps({"packet_ids": ["PLAN-A-001", "PLAN-B-002/X1"]}), "hold the plan id"),
    "load_non_object": ("load", "[]", "not a JSON object"),
    "load_missing_key": ("load", "{}", "keys are []"),
    "load_extra_key": ("load", json.dumps({"packet": PACKET, "more": 1}), "keys are"),
    "load_packet_not_object": ("load", json.dumps({"packet": []}), "packet must be an object"),
    "load_missing_field": ("load", json.dumps({"packet": {k: v for k, v in PACKET.items() if k != "plan_ref"}}),
                           "packet.plan_ref must be a non-empty string"),
    "load_empty_field": ("load", json.dumps({"packet": {**PACKET, "author_session": ""}}),
                         "packet.author_session must be a non-empty string"),
    "load_field_wrong_type": ("load", json.dumps({"packet": {**PACKET, "plan_sha256": 1}}),
                              "packet.plan_sha256 must be a non-empty string"),
    "load_paths_wrong_type": ("load", json.dumps({"packet": {**PACKET, "protected_paths": "x"}}),
                              "packet.protected_paths must be a list of strings"),
    "load_paths_entry_wrong_type": ("load", json.dumps({"packet": {**PACKET, "protected_paths": [1]}}),
                                    "packet.protected_paths must be a list of strings"),
    "check_non_object": ("check", "[]", "not a JSON object"),
    "check_missing_key": ("check", "{}", "keys are []"),
    "check_extra_key": ("check", json.dumps({"key_id": "k", "more": 1}), "keys are"),
    "check_wrong_type": ("check", json.dumps({"key_id": 1}), "key_id must be a string"),
}
for _name, (_command, _stdout, _fragment) in SHAPES.items():
    setattr(CommandPathTest, "test_stdout_shape_" + _name, shape_case(_command, _stdout, _fragment))


class WorkModelStatesTest(CommandFixture, unittest.TestCase):
    """The three states of the profile: command path, embedded fallback, off; and a half-set profile."""

    def refuse_without_reading(self, *fragments):
        """Sign; the refusal must come before the source, the key or the packet is read."""
        absent = os.path.join(self.tmp, "no-such-checkout")
        with mock.patch.object(pa, "DEFAULT_SOURCE_WORKTREE", absent), \
                mock.patch.object(pa, "approval_key", side_effect=AssertionError("the key was read")), \
                mock.patch.object(pa, "_read", side_effect=AssertionError("an input was read")):
            return self.refused(*fragments, packet=os.path.join(self.tmp, "no-packet.json"))

    def test_no_commands_and_no_modules_is_off_and_refuses_before_anything_is_read(self):
        with mock.patch.object(pa, "SOURCE_MODULES", ()):
            self.refuse_without_reading("this project's profile names no work-model commands")

    def test_modules_empty_signed_before_and_is_now_off(self):
        """Before this change a profile with `modules = []` still signed (the source loop was empty and the embedded
        program ran); it is now off. change.md records the run against the unchanged signer."""
        with mock.patch.object(pa, "SOURCE_MODULES", ()):
            self.refused("plan approval is off")

    def test_half_set_commands_are_refused_before_anything_is_read(self):
        for kept in (("ids",), ("load",), ("check",), ("ids", "load"), ("ids", "check"), ("load", "check")):
            with self.subTest(kept=kept):
                commands = dict(zip(("ids", "load", "check"), stand_in_commands()))
                patches = {"PACKET_IDS_COMMAND": commands["ids"] if "ids" in kept else (),
                           "LOAD_PACKET_COMMAND": commands["load"] if "load" in kept else (),
                           "CHECK_APPROVAL_COMMAND": commands["check"] if "check" in kept else ()}
                with mock.patch.multiple(pa, **patches):
                    self.refuse_without_reading("sets some of source.packet_ids, source.load_packet and "
                                                "source.check_approval")

    def test_commands_win_over_modules_and_the_fallback_runs_when_none_are_set(self):
        self.use()
        _, err = self.sign_capturing()
        self.assertTrue(LINE.fullmatch(err))
        os.remove(self.out)
        with mock.patch.multiple(pa, PACKET_IDS_COMMAND=(), LOAD_PACKET_COMMAND=(), CHECK_APPROVAL_COMMAND=()):
            self.assertEqual(self.sign_capturing(), (0, ""))

    def test_the_fallback_needs_its_modules_in_the_checkout(self):
        os.remove(os.path.join(self.root, "scripts", "reconcile_records.py"))
        self.refused("has no scripts/reconcile_records.py")


if __name__ == "__main__":
    unittest.main()
