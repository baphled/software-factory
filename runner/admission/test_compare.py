"""`compare`: the creator filter, the differing final states, the stricter-shadow label and the six replayed classes.
Fakes and recorded statuses only; no network."""
import contextlib
import io
import unittest

from runner.admission import compare
from runner.admission.metadata import AdmissionError

OLD, NEW = "example-old[bot]", "example-new[bot]"
LIVE, SHADOW = "example/merge-admission", "example/merge-admission-shadow"
CONTEXTS, LOGINS = (LIVE, SHADOW), ((OLD,), (NEW,))
HEAD, OTHER = "a" * 40, "b" * 40


def status(state, login, context=LIVE):
    return {"context": context, "state": state, "creator": {"login": login}}


class Reader:
    def __init__(self, heads, statuses, runs=()):
        self.heads, self.statuses, self.runs = heads, statuses, list(runs)

    def pages(self, path):
        if path.startswith("/pulls"):
            return [{"head": {"sha": sha}} for sha in self.heads]
        return list(self.statuses.get(path.rsplit("/", 1)[1], []))

    def check_runs(self, sha, page):
        return self.runs if page == 1 else []


def run(heads, statuses, runs=()):
    return compare.compare(Reader(heads, statuses, runs), "next", CONTEXTS, LOGINS, ("Build", "Test"))


def check(name, conclusion="success", sha=HEAD):
    return {"name": name, "status": "completed", "conclusion": conclusion, "head_sha": sha}


class CreatorFilter(unittest.TestCase):
    def test_another_creator_is_ignored(self):
        self.assertEqual(compare.final_state([status("success", "someone-else")], LIVE, (OLD,)), "none")

    def test_lookalike_logins_are_ignored(self):
        for login in (OLD + "x", OLD.upper(), " " + OLD, "x" + OLD, OLD[:-5], ""):
            with self.subTest(login=login):
                self.assertEqual(compare.final_state([status("success", login)], LIVE, (OLD,)), "none")

    def test_the_newest_status_of_the_publisher_wins_past_others(self):
        statuses = [status("success", "someone-else"), status("failure", OLD), status("success", OLD)]
        self.assertEqual(compare.final_state(statuses, LIVE, (OLD,)), "failure")

    def test_the_other_context_is_ignored(self):
        self.assertEqual(compare.final_state([status("success", OLD, SHADOW)], LIVE, (OLD,)), "none")

    def test_a_shadow_status_forged_by_the_old_app_does_not_count_for_shadow(self):
        rows = run([HEAD], {HEAD: [status("success", OLD), status("success", OLD, SHADOW)]})
        self.assertEqual(rows, [compare.Difference(HEAD, "success", "none", "unexplained")])


RECORDED = (  # (created_at, state, context, login) of a real head, names made generic, newest first
    ('2026-12-11T13:33:18Z', 'failure', SHADOW, NEW),
    ('2026-12-11T13:33:09Z', 'success', LIVE, OLD),
    ('2026-12-11T13:30:54Z', 'pending', LIVE, OLD),
    ('2026-12-11T13:30:48Z', 'pending', LIVE, OLD),
    ('2026-12-11T13:30:13Z', 'pending', SHADOW, NEW),
    ('2026-12-11T13:22:09Z', 'pending', SHADOW, NEW),
    ('2026-12-11T13:21:10Z', 'pending', SHADOW, NEW),
    ('2026-12-11T13:20:47Z', 'pending', LIVE, OLD),
    ('2026-12-11T13:20:13Z', 'failure', SHADOW, NEW),
    ('2026-12-11T13:20:13Z', 'failure', LIVE, OLD),
    ('2026-12-11T13:20:10Z', 'pending', SHADOW, NEW),
    ('2026-12-11T13:20:09Z', 'pending', LIVE, OLD),
)


def recorded():
    return [dict(status(state, login, context), created_at=when) for when, state, context, login in RECORDED]


class RecordedHead(unittest.TestCase):
    def rows(self, statuses):
        reader = Reader([HEAD], {HEAD: statuses})
        return compare.compare(reader, "next", CONTEXTS, LOGINS, ("Build",))

    def test_old_success_and_shadow_failure_is_listed(self):
        self.assertEqual(self.rows(recorded()), [compare.Difference(HEAD, "success", "failure", compare.STRICTER)])

    def test_the_order_of_the_list_does_not_decide_the_newest(self):
        self.assertEqual(self.rows(recorded()[::-1]), self.rows(recorded()))

    def test_the_same_timestamp_keeps_the_listed_order(self):
        both = [dict(status("success", OLD), created_at="t"), dict(status("failure", OLD), created_at="t")]
        self.assertEqual(compare.final_state(both, LIVE, (OLD,)), "success")


class Differences(unittest.TestCase):
    def test_a_differing_final_state_is_listed_and_equal_ones_are_not(self):
        statuses = {HEAD: [status("success", OLD), status("failure", NEW, SHADOW)],
                    OTHER: [status("success", OLD), status("success", NEW, SHADOW)]}
        self.assertEqual(run([HEAD, OTHER], statuses, [check("Build"), check("Test")]),
                         [compare.Difference(HEAD, "success", "failure", "unexplained")])

    def test_a_head_neither_publisher_reported_is_skipped(self):
        self.assertEqual(run([HEAD], {}), [])


class Stricter(unittest.TestCase):
    statuses = {HEAD: [status("success", OLD), status("pending", NEW, SHADOW)]}

    def test_a_stricter_shadow_is_labelled(self):
        rows = run([HEAD], self.statuses, [check("Build"), check("Test", "failure")])
        self.assertEqual(rows, [compare.Difference(HEAD, "success", "pending", compare.STRICTER)])

    def test_a_missing_required_check_also_explains_it(self):
        self.assertEqual(run([HEAD], self.statuses, [check("Build")])[0].label, compare.STRICTER)

    def test_a_shadow_not_success_with_every_check_green_is_unexplained(self):
        self.assertEqual(run([HEAD], self.statuses, [check("Build"), check("Test")])[0].label, "unexplained")

    def test_a_stricter_old_is_not_labelled(self):
        statuses = {HEAD: [status("pending", OLD), status("success", NEW, SHADOW)]}
        rows = run([HEAD], statuses, [check("Build"), check("Test", "failure")])
        self.assertEqual(rows, [compare.Difference(HEAD, "pending", "success", "unexplained")])


class Replay(unittest.TestCase):
    def case(self, kind, shadow="failure", old="failure"):
        return {"class": kind, "head": HEAD, "old": [status(old, OLD)], "shadow": [status(shadow, NEW, SHADOW)]}

    def failed(self, kind, **states):
        return compare.replay([self.case(kind, **states)], CONTEXTS, LOGINS)[1]

    def test_old_and_shadow_must_end_in_the_same_state(self):
        for old, shadow in (("failure", "pending"), ("failure", "success"), ("success", "failure"),
                            ("pending", "failure"), ("failure", "none")):
            with self.subTest(old=old, shadow=shadow):
                self.assertTrue(self.failed("drift", old=old, shadow=shadow))

    def test_a_difference_is_printed(self):
        lines = compare.replay([self.case("drift", old="success")], CONTEXTS, LOGINS)[0]
        self.assertIn("old=success shadow=failure FAIL", lines[0])

    def test_both_silent_does_not_pass(self):
        case = {"class": "drift", "head": HEAD, "old": [], "shadow": []}
        self.assertTrue(compare.replay([case], CONTEXTS, LOGINS)[1])

    def test_both_pending_passes_only_where_the_class_is_pending(self):
        for kind in compare.NEGATIVE_CLASSES:
            with self.subTest(kind=kind):
                self.assertEqual(self.failed(kind, old="pending", shadow="pending"), kind not in compare.PENDING_CLASSES)

    def test_both_success_fails(self):
        self.assertTrue(self.failed("drift", old="success", shadow="success"))

    def test_each_of_the_six_negative_classes_replays_clean(self):
        cases = [self.case(kind) for kind in compare.NEGATIVE_CLASSES]
        self.assertEqual(compare.replay(cases, CONTEXTS, LOGINS)[1:], (False, []))

    def test_every_class_is_named(self):
        self.assertEqual(compare.NEGATIVE_CLASSES, ("stale-head", "bad-signature", "expired-review", "missing-evidence",
                                                    "drift", "protected-path"))

    def test_a_negative_that_shadow_admits_fails_each_class(self):
        for kind in compare.NEGATIVE_CLASSES:
            with self.subTest(kind=kind):
                self.assertTrue(compare.replay([self.case(kind, "success")], CONTEXTS, LOGINS)[1])

    def test_an_admission_by_another_creator_is_not_shadow_admitting(self):
        case = self.case("drift")
        case["shadow"] = [status("success", "someone-else", SHADOW), status("failure", NEW, SHADOW)]
        self.assertFalse(compare.replay([case], CONTEXTS, LOGINS)[1])

    def test_an_unknown_class_fails_and_missing_classes_are_listed(self):
        lines, failed, uncovered = compare.replay([self.case("drift"), self.case("novel")], CONTEXTS, LOGINS)
        self.assertEqual((failed, "novel" in lines[1]), (True, True))
        self.assertEqual(uncovered, [kind for kind in compare.NEGATIVE_CLASSES if kind != "drift"])


class Tally(unittest.TestCase):
    def dated(self, state, login, when, context=LIVE):
        return dict(status(state, login, context), updated_at=when)

    def test_equal_heads_are_counted_per_state_with_the_window(self):
        statuses = {
            HEAD: [self.dated("failure", OLD, "2026-12-02T00:00:00Z"), self.dated("failure", NEW, "2026-12-05T00:00:00Z", SHADOW)],
            OTHER: [self.dated("success", OLD, "2026-12-01T00:00:00Z"), self.dated("success", NEW, "2026-12-03T00:00:00Z", SHADOW)],
            "c" * 40: [self.dated("success", OLD, "2026-12-04T00:00:00Z"), self.dated("failure", NEW, "2026-12-04T00:00:00Z", SHADOW)],
        }
        tally = compare.Tally()
        compare.compare(Reader([HEAD, OTHER, "c" * 40], statuses), "next", CONTEXTS, LOGINS, ("Build",), tally)
        self.assertEqual((tally.heads, dict(tally.equal), tally.first, tally.last),
                         (3, {"failure": 1, "success": 1}, "2026-12-01T00:00:00Z", "2026-12-05T00:00:00Z"))

    def test_the_summary_names_each_class_the_total_and_the_window(self):
        tally = compare.Tally()
        tally.heads, tally.first, tally.last = 4, "A", "B"
        tally.equal.update(["failure", "failure"])
        line = tally.summary()
        for part in ("heads=4", "failure=2", "pending=0", "success=0", "window A .. B"):
            self.assertIn(part, line)

    def test_a_pr_without_a_head_sha_is_skipped(self):
        reader = Reader([None], {"None": [status("success", OLD)]})
        self.assertEqual(compare.compare(reader, "next", CONTEXTS, LOGINS, ("Build",)), [])

    def test_the_report_carries_the_summary(self):
        tally = compare.Tally()
        self.assertIn(tally.summary(), compare.report([], tally=tally)[0])


class Reporting(unittest.TestCase):
    def test_an_unexplained_difference_exits_one_and_an_explained_one_zero(self):
        self.assertEqual(compare.report([compare.Difference(HEAD, "a", "b", "unexplained")])[1], 1)
        self.assertEqual(compare.report([compare.Difference(HEAD, "success", "pending", compare.STRICTER)])[1], 0)

    def test_logins_must_exist_and_not_overlap(self):
        values = {"checks": {"admission_bot_logins": [OLD]}}
        self.assertEqual(compare.logins_of(values, {"bot_login": NEW}), ((OLD,), (NEW,)))
        for values, config in (({"checks": {}}, {"bot_login": NEW}), (values, {}), (values, {"bot_login": OLD})):
            with self.subTest(config=config), self.assertRaises(AdmissionError):
                compare.logins_of(values, config)

    def test_a_refused_project_exits_two_and_prints_nothing_to_stdout(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = compare.main(["--project", "x", "--home", "/nonexistent-home"], cwd="/nonexistent")
        self.assertEqual((code, out.getvalue()), (2, ""))


if __name__ == "__main__":
    unittest.main()
