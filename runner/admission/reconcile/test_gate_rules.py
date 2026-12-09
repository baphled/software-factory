"""The gate's negatives: no state survives a run, an unbound packet blocks, the cache never sits in the service home."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from runner.admission.reconcile import gate
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.gate import PlanLayout, Rules, World, cache_folder, decide
from runner.admission.reconcile.test_gate import (EVIDENCE_TYPE, HEAD, NEEDS, NOW, PACKET, POLICY, RULES, TIP, VALUES, Fake,
                                                  config)

OUT_OF_SCOPE = {(TIP, HEAD): ["internal/app/rogue.go"]}


def world(fake, cache=None, packet=PACKET, checkpoint="pre-push"):
    return World(config(), RULES, checkpoint, packet, HEAD, fake, fake.read, cache, lambda: NOW, fake)


@NEEDS
class StateTest(unittest.TestCase):
    """The gate keeps nothing between runs but the one cache file it writes, and never trusts that file."""

    def setUp(self):
        self.cache = self.enterContext(tempfile.TemporaryDirectory())

    def test_without_a_cache_a_run_writes_nothing(self):
        decide(world(Fake()))
        self.assertEqual(os.listdir(self.cache), [])

    def test_a_run_leaves_exactly_one_record_and_no_temporary_file(self):
        decide(world(Fake(), self.cache))
        self.assertEqual(os.listdir(self.cache), ["pre-push-" + HEAD + ".json"])

    def test_a_failed_write_leaves_no_temporary_file_and_blocks(self):
        with mock.patch.object(gate.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(ReconcileError):
                decide(world(Fake(), self.cache))
        self.assertEqual(os.listdir(self.cache), [])

    def test_an_allowed_run_is_no_authority_for_the_next_run_of_the_same_head(self):
        decide(world(Fake(), self.cache))
        with self.assertRaises(ReconcileError):
            decide(world(Fake(diffs=OUT_OF_SCOPE), self.cache))

    def test_a_run_after_a_blocked_run_starts_from_nothing(self):
        with self.assertRaises(ReconcileError):
            decide(world(Fake(diffs=OUT_OF_SCOPE), self.cache))
        self.assertEqual((os.listdir(self.cache), decide(world(Fake(), self.cache))[0]["outcome"]), ([], "current"))


@NEEDS
class UnboundTest(unittest.TestCase):
    def test_the_unbound_literal_matches_no_approval_and_blocks(self):
        with self.assertRaisesRegex(ReconcileError, "does not bind"):
            decide(world(Fake(), packet="unbound"))

    def test_a_commit_with_no_trailer_blocks(self):
        with self.assertRaises(ReconcileError):
            decide(world(Fake(message="feat: no trailer")))


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        self.xdg = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))

    def test_the_default_is_a_per_project_folder_under_the_xdg_cache(self):
        found = cache_folder(VALUES, self.home, {"XDG_CACHE_HOME": self.xdg})
        self.assertEqual(found, os.path.join(self.xdg, "software-factory", "acme-widget", "reconcile"))

    def test_a_relative_xdg_cache_is_ignored_for_the_users_own_cache(self):
        found = cache_folder(VALUES, self.home, {"XDG_CACHE_HOME": "cache"})
        self.assertEqual(found, os.path.join(os.path.realpath(os.path.expanduser("~/.cache")), "software-factory", "acme-widget", "reconcile"))

    def test_a_configured_folder_is_used_when_outside_the_home(self):
        values = dict(VALUES, admission={"gate_cache": self.xdg + "/gate"})
        self.assertEqual(cache_folder(values, self.home, {}), self.xdg + "/gate")

    def test_a_cache_under_the_service_home_is_refused_however_it_is_reached(self):
        link = Path(self.xdg, "link")
        link.symlink_to(self.home)
        cases = {"the home": self.home, "below it": self.home + "/gate", "through a symlink": str(link) + "/gate"}
        for name, path in cases.items():
            with self.subTest(name=name), self.assertRaisesRegex(ReconcileError, "service home"):
                cache_folder(dict(VALUES, admission={"gate_cache": path}), self.home, {})

    def test_a_default_that_falls_under_the_home_is_refused(self):
        with self.assertRaisesRegex(ReconcileError, "service home"):
            cache_folder(VALUES, self.home, {"XDG_CACHE_HOME": self.home})

    def test_a_sibling_whose_name_starts_with_the_home_name_is_not_under_it(self):
        values = dict(VALUES, admission={"gate_cache": self.home + "-other"})
        self.assertEqual(cache_folder(values, self.home, {}), self.home + "-other")


class RulesTest(unittest.TestCase):
    def test_a_policy_without_a_plan_layout_or_an_evidence_type_is_refused(self):
        for name, policy in {"no plan": {"evidence_type": EVIDENCE_TYPE}, "no type": {"plan": POLICY["plan"]},
                             "bad regex": {"evidence_type": "x", "plan": dict(POLICY["plan"], id="(")},
                             "no group": {"evidence_type": "x", "plan": dict(POLICY["plan"], heading="x")}}.items():
            with self.subTest(name=name), self.assertRaises(ReconcileError):
                Rules.from_values(VALUES, policy, "profile.toml")

    def test_the_plan_layout_yields_the_plan_id_then_each_heading(self):
        text = "---\nid: PLAN-X-001\n---\n## 9. Packets\n### GATE1 \u2014 Gate\n## 10. End\n### LATE1 \u2014 Late\n".encode()
        self.assertEqual(PlanLayout.from_policy(POLICY).ids(text), ("PLAN-X-001", "PLAN-X-001/GATE1"))

    def test_a_plan_without_an_id_or_a_packet_section_is_refused(self):
        for text in (b"## 9. x\n## 10. y\n", b"id: PLAN-X-001\n"):
            with self.assertRaises(ReconcileError):
                PlanLayout.from_policy(POLICY).ids(text)


if __name__ == "__main__":
    unittest.main()
