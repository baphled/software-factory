"""The decision order of the gate: binding, then approval, then scope, pinned with a recording fake.

The same specs ran first against the source project's code at its frozen commit; the output is kept in the job folder.
"""
import unittest
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.gate import decide
from runner.admission.reconcile.test_gate import (ACTIVATION_REF, ADMISSION, ADMISSION_RECORD, APPROVAL_REF, HEAD, NEEDS,
                                                  PACKET, PACKET_REF, PLAN_REF, TIP, Fake, raw)
from runner.admission.reconcile.test_gate_rules import world


class Recording(Fake):
    """Logs each step the gate takes: a read of a stored record, or the changed-path lookup."""
    NAMES = {ACTIVATION_REF: "exemption", ADMISSION: "binding", PACKET_REF: "binding", PLAN_REF: "plan",
             APPROVAL_REF: "approval"}

    def __init__(self, **files):
        super().__init__(**files)
        self.steps = []

    def read(self, reference):
        self.steps.append(self.NAMES.get(reference, reference))
        return super().read(reference)

    def changed_paths(self, base, head):
        self.steps.append("scope")
        return super().changed_paths(base, head)


def run(fake):
    try:
        decide(world(fake))
    except ReconcileError as error:
        return str(error)
    return "allowed"


@NEEDS
class OrderTest(unittest.TestCase):
    def test_a_clean_run_reads_binding_then_approval_then_checks_scope(self):
        fake = Recording()
        self.assertEqual((run(fake), fake.steps), ("allowed", ["exemption", "binding", "binding", "plan", "approval", "scope"]))

    def test_with_every_check_failing_binding_is_refused_first_then_approval_then_scope(self):
        bad_scope = {(TIP, HEAD): ["internal/app/rogue.go"]}
        unbound = raw(dict(ADMISSION_RECORD, packet_id="PLAN-X-001/OTHER"))
        first = Recording(diffs=bad_scope, **{ADMISSION: unbound, APPROVAL_REF: b"{}"})
        self.assertIn("does not bind", run(first))
        self.assertEqual(first.steps, ["exemption", "binding", "binding"])  # nothing after the binding refusal
        second = Recording(diffs=bad_scope, **{APPROVAL_REF: b"{}"})
        self.assertIn("approval", run(second))
        self.assertEqual(second.steps, ["exemption", "binding", "binding", "plan", "approval"])  # no scope lookup yet
        third = Recording(diffs=bad_scope)
        self.assertIn("rogue.go", run(third))
        self.assertEqual(third.steps, ["exemption", "binding", "binding", "plan", "approval", "scope"])


if __name__ == "__main__":
    unittest.main()
