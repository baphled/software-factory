"""Spec (g) of packet WM3: the installer's PLAN-INDEX.md is the pin the plan-approval signer reads.

The spec runs pipeline/plans_install.py as a command on a scratch project (pipeline/test_plans_install.py's,
whose committed profile names this repository's admission-policy.json and whose home is beside the worktree)
and hands the written index to the signer's own pin reader: `_pinned_validator_sha256` must return the sha256
of the installed validate_plan.py, `check_validator_pin` must pass on the pair and refuse a validator with one
byte changed. The reader is copied from signers/plan_approval.py, not imported: importing the signer fetches
the project's trusted source at import time (runner/common.py), which this repository cannot give CI, so an
import would skip the spec everywhere it runs; the first spec holds each copy to the signer's exact text.
Nothing here reaches a real home, a real repository or a credential file.
"""
import ast
import hashlib
import inspect
import os
import re
import sys
import unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "pipeline"))

import profile  # noqa: E402  (the loader: the evidence names the installer wrote with and the copies read)
import test_plans_install as install_spec  # noqa: E402  (the installer's scratch project, plan and run)

EVIDENCE = {"plan_validator": "validate_plan.py", "plan_index": "PLAN-INDEX.md"}  # the blank profile's names
MAX_READ = 1024 * 1024

# Copies of signers/plan_approval.py's pin reader, verbatim, held to the signer's text by the first spec below.


def _read(path, label):
    """Read one bounded input file; a missing or oversized file refuses naming it."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_READ + 1)
    except OSError as error:
        raise SystemExit("{0} {1} is unreadable: {2}".format(label, path, error))
    if len(raw) > MAX_READ:
        raise SystemExit("{0} {1} exceeds the 1 MiB read bound of the gate".format(label, path))
    return raw


def _pinned_validator_sha256(index_raw):
    for line in index_raw.decode("utf-8").splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 2 and cells[1] == "`%s`" % EVIDENCE["plan_validator"]:
            if re.fullmatch(r"`[0-9a-f]{64}`", cells[2]):
                return cells[2].strip("`")
            raise SystemExit("%s pins a malformed %s digest" % (EVIDENCE["plan_index"], EVIDENCE["plan_validator"]))
    raise SystemExit("%s pins no %s digest" % (EVIDENCE["plan_index"], EVIDENCE["plan_validator"]))


def check_validator_pin(validator_path, index_path):
    """Refuse unless the validator's bytes hash to the digest pinned in the index; return its path."""
    actual = hashlib.sha256(_read(validator_path, "plan validator")).hexdigest()
    pinned = _pinned_validator_sha256(_read(index_path, "plan index"))
    if actual != pinned:
        raise SystemExit("{0} sha256 {1} differs from its {2} pin {3}".format(
            EVIDENCE["plan_validator"], actual, EVIDENCE["plan_index"], pinned))
    return validator_path


class Pin(unittest.TestCase):
    """The installer's output, read the way the signer reads it."""

    def setUp(self):
        self.project = install_spec.Project()
        self.addCleanup(self.project.remove)

    def _install(self):
        """The installer's completed run on one plan; the paths of the validator and index it wrote."""
        run = self.project.install(self.project.source("plan.md", install_spec.PLAN_TEXT))
        self.assertEqual((run.returncode, run.stderr), (0, ""), run.stdout + run.stderr)
        evidence = profile.load(self.project.worktree, self.project.home)["evidence"]
        self.assertEqual({name: evidence[name] for name in EVIDENCE}, EVIDENCE)
        folder = self.project.plans_dir()
        return os.path.join(folder, evidence["plan_validator"]), os.path.join(folder, evidence["plan_index"])

    def test_the_copies_are_the_signers_code(self):
        """Each copy above is verbatim the signer's function: this spec tests the reader plan_approval.py runs."""
        with open(os.path.join(BASE, "signers", "plan_approval.py"), encoding="utf-8") as handle:
            source = handle.read()
        originals = {node.name: ast.get_source_segment(source, node) for node in ast.parse(source).body
                     if isinstance(node, ast.FunctionDef)}
        for copy in (_read, _pinned_validator_sha256, check_validator_pin):
            with self.subTest(copy=copy.__name__):
                self.assertEqual(inspect.getsource(copy).rstrip(), originals[copy.__name__].rstrip())

    def test_the_index_pin_is_the_signers_reading_of_the_install(self):
        validator, index = self._install()
        with open(validator, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        with open(index, "rb") as handle:
            self.assertEqual(_pinned_validator_sha256(handle.read()), digest)
        self.assertEqual(check_validator_pin(validator, index), validator)

    def test_the_pin_is_read_the_same_on_a_page_that_holds_the_dataview_block(self):
        """Spec (d) of the index block: the signer's reader finds the same digest with the block on the page, which
        holds only because no line of the block carries a pipe, the character the reader splits each line on."""
        validator, index = self._install()
        with open(index, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("```dataview", text)
        body = text[text.index("```dataview"):]
        self.assertEqual([line for line in body[:body.index("\n```", 3)].splitlines() if "|" in line], [])
        with open(validator, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        with open(index, "rb") as handle:
            self.assertEqual(_pinned_validator_sha256(handle.read()), digest)
        self.assertEqual(check_validator_pin(validator, index), validator)

    def test_a_tampered_validator_is_refused(self):
        validator, index = self._install()
        with open(validator, "ab") as handle:
            handle.write(b" ")  # one byte: the bytes no longer hash to the pin
        with self.assertRaises(SystemExit) as raised:
            check_validator_pin(validator, index)
        self.assertIn("differs from its", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
