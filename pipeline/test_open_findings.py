"""open_findings.py on a fixture attempts folder: open findings listed, owed ones apart, triaged ones closed,
repeats first."""
import contextlib
import io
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

    def triage(self, delivery, lines, raw=None):
        with open(os.path.join(self.root, delivery, "findings-triage.json"), "w") as handle:
            handle.write(raw if raw is not None else json.dumps(lines))

    def f(self, ident, status="open"):
        return {"id": ident, "severity": "P3", "status": status}

    def out(self, *args):
        """main's exit code and printed text."""
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = open_findings.main(list(args))
        return code, buffer.getvalue()

    def tree(self):
        """Every file under the root: its path from the root and its bytes."""
        found = {}
        for base, _, names in os.walk(self.root):
            for name in names:
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    found[os.path.relpath(path, self.root)] = handle.read()
        return found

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

    def test_h_an_owed_finding_is_listed_apart_once_and_the_summary_is_unchanged(self):
        self.record("aa", [self.f("u")])
        self.record("bb", [self.f("a"), self.f("b")])
        self.record("bb", [self.f("a")], "agent-review-b.json")
        self.triage("bb", [{"id": "a", "state": "owed", "note": "next packet"},
                           {"id": "b", "state": "fixed", "note": "PR 9"}])
        self.record("cc", [], raw="{not json")
        result = open_findings.sweep(self.root)
        self.assertEqual(result["owed"], [("bb", "P3", "a")])
        self.assertEqual(result["untriaged"], [("aa", "P3", "u")])
        unreadable = "unreadable\t%s\n" % os.path.join(self.root, "cc", "agent-review-a.json")
        before = self.tree()
        text = "aa\tP3\tu\nowed\tbb\tP3\ta\n" + unreadable + "open 4, untriaged 1, repeated ids 0, unreadable 1\n"
        self.assertEqual(self.out(self.root), (0, text))
        self.assertEqual(json.loads(self.out(self.root, "--json")[1])["owed"], [["bb", "P3", "a"]])
        self.assertEqual(self.tree(), before)

    def test_j_an_unreadable_triage_note_gives_one_line_and_the_rest(self):
        self.record("one", [self.f("a")])
        self.triage("one", [], raw="{not json")
        self.record("two", [self.f("b")])
        self.triage("two", [{"id": "b", "state": "owed", "note": "next packet"}])
        self.assertEqual(self.out(self.root), (0, "one\tP3\ta\nowed\ttwo\tP3\tb\nunreadable\t%s\n"
                                                 "open 2, untriaged 1, repeated ids 0, unreadable 1\n"
                         % os.path.join(self.root, "one", "findings-triage.json")))

    def test_k_a_mended_finding_leaves_owed(self):
        self.record("one", [self.f("a")])
        owed = {"id": "a", "state": "owed", "note": "next packet"}
        self.triage("one", [owed])
        self.assertEqual(open_findings.sweep(self.root)["owed"], [("one", "P3", "a")])
        self.triage("one", [owed, {"id": "a", "state": "fixed", "note": "PR 9"}])
        result = open_findings.sweep(self.root)
        self.assertEqual((result["owed"], result["untriaged"]), ([], []))
        self.triage("one", [owed])
        self.record("one", [self.f("a", "resolved")])
        result = open_findings.sweep(self.root)
        self.assertEqual((result["owed"], result["open"]), ([], 0))

    def test_l_control_characters_print_as_one_line_and_json_keeps_them(self):
        self.record("d\tq\ne", [self.f("x\ty\n\x1bz"), self.f("o\nw")])
        self.triage("d\tq\ne", [{"id": "o\nw", "state": "owed", "note": "next packet"}])
        self.assertEqual(self.out(self.root), (0, "d q e\tP3\tx y  z\nowed\td q e\tP3\to w\n"
                                              "open 2, untriaged 1, repeated ids 0, unreadable 0\n"))
        result = json.loads(self.out(self.root, "--json")[1])
        self.assertEqual((result["untriaged"], result["owed"]), ([["d\tq\ne", "P3", "x\ty\n\x1bz"]],
                                                                 [["d\tq\ne", "P3", "o\nw"]]))

    def test_m_a_finding_whose_id_is_not_text_does_not_stop_the_report(self):
        self.record("one", [self.f(["x"])])
        self.assertEqual(open_findings.sweep(self.root)["untriaged"], [("one", "P3", "['x']")])
        self.assertEqual(self.out(self.root), (0, "one\tP3\t['x']\n"
                                                 "open 1, untriaged 1, repeated ids 0, unreadable 0\n"))

    def test_n_the_owed_list_is_sorted_by_delivery_then_id(self):
        owed = [{"id": i, "state": "owed", "note": "next packet"} for i in ("b", "a")]
        for delivery in ("two", "one"):
            self.record(delivery, [self.f("b"), self.f("a")])
            self.triage(delivery, owed)
        self.assertEqual(open_findings.sweep(self.root)["owed"],
                         [("one", "P3", "a"), ("one", "P3", "b"), ("two", "P3", "a"), ("two", "P3", "b")])

    def test_o_an_unreadable_path_prints_as_one_line(self):
        self.record("x\ny", [], raw="{not json")
        self.assertEqual(self.out(self.root), (0, "unreadable\t%s\nopen 0, untriaged 0, repeated ids 0, unreadable 1\n"
                                                 % os.path.join(self.root, "x y", "agent-review-a.json")))


if __name__ == "__main__":
    unittest.main()
