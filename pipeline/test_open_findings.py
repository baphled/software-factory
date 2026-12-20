"""open_findings.py on a fixture attempts folder: open findings listed, triaged ones closed, repeats first."""
import json
import os
import tempfile
import unittest

import open_findings


class SweepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def record(self, delivery, findings, name="agent-review-a.json", raw=None):
        folder = os.path.join(self.root, delivery)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as handle:
            handle.write(raw if raw is not None else json.dumps({"findings": findings}))

    def triage(self, delivery, lines):
        with open(os.path.join(self.root, delivery, "findings-triage.json"), "w") as handle:
            json.dump(lines, handle)

    def f(self, ident, status="open"):
        return {"id": ident, "severity": "P3", "status": status}

    def test_a_open_findings_are_listed_and_other_statuses_are_not(self):
        self.record("one", [self.f("a"), self.f("b", "resolved")])
        result = open_findings.sweep(self.root)
        self.assertEqual(result["open"], 1)
        self.assertEqual(result["untriaged"], [("one", "P3", "a")])

    def test_b_a_triage_line_with_a_state_and_note_closes_a_finding(self):
        self.record("one", [self.f("a"), self.f("b")])
        self.triage("one", [{"id": "a", "state": "fixed", "note": "PR 9"}])
        self.assertEqual(open_findings.sweep(self.root)["untriaged"], [("one", "P3", "b")])

    def test_c_a_triage_line_without_a_note_or_with_a_bad_state_closes_nothing(self):
        self.record("one", [self.f("a"), self.f("b"), self.f("c")])
        self.triage("one", [{"id": "a", "state": "fixed"}, {"id": "b", "state": "done", "note": "x"},
                            {"id": "c", "state": "owed", "note": "  "}])
        self.assertEqual(len(open_findings.sweep(self.root)["untriaged"]), 3)

    def test_d_an_unreadable_record_is_named_and_counted(self):
        self.record("one", [], raw="{not json")
        self.record("two", [], raw="[]")
        result = open_findings.sweep(self.root)
        self.assertEqual(len(result["unreadable"]), 2)

    def test_e_an_id_open_in_two_deliveries_comes_first_with_its_count(self):
        self.record("aa", [self.f("solo")])
        self.record("bb", [self.f("twice")])
        self.record("cc", [self.f("twice")])
        result = open_findings.sweep(self.root)
        self.assertEqual(result["untriaged"][0][2], "twice")
        self.assertEqual(result["repeated"], {"twice": 2})

    def test_f_a_missing_folder_is_a_usage_error_and_a_report_exits_zero(self):
        self.assertEqual(open_findings.main([os.path.join(self.root, "nope")]), 2)
        self.record("one", [self.f("a")])
        self.assertEqual(open_findings.main([self.root]), 0)

    def test_g_it_writes_nothing(self):
        self.record("one", [self.f("a")])
        before = sorted(os.listdir(os.path.join(self.root, "one")))
        open_findings.sweep(self.root)
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "one"))), before)


if __name__ == "__main__":
    unittest.main()
