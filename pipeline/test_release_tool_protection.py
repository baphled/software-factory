"""Behavioural specs for release_protection: GET->PUT payload, lift, restore and the restore comparison (ported
from the first project's release tool), and the light model: a backup that holds nothing to lift.

One behaviour per test with explicit setup. The GET fixture mirrors the shape GitHub returns for a protected
branch (flags wrapped as {"enabled": bool}, contexts under both "contexts" and "checks", url fields present),
so the conversion to a PUT body is exercised against the real shape the release tool reads back. ``LIGHT`` is the
shape this repository's own main answered: no review rule, admins not enforced and no ``required_status_checks``
at all, which every reader reads as none; such a protection has nothing to lift (``nothing_to_lift``), while a
review rule, even one that asks for no approval, or enforced admins keeps the strict model.
"""
import unittest

from release_protection import (FIELDS, PUT_KEYS, ProtectionError, get_to_put, lift_payload, nothing_to_lift,
                                required_contexts, require_restorable, restore_payload, restored_matches)
from test_release_tool_forge import LIGHT, PR_REQUIRED


def _get_body():
    """A realistic branch-protection GET body for a protected main."""
    return {
        "url": "https://api.github.com/repos/o/r/branches/main/protection",
        "required_status_checks": {
            "url": "https://api.github.com/...",
            "strict": True,
            "contexts": ["Build", "Lint & Format"],
            "checks": [{"context": "Build", "app_id": 1}, {"context": "Lint & Format", "app_id": 1}],
        },
        "required_pull_request_reviews": {
            "url": "https://api.github.com/...",
            "dismiss_stale_reviews": True,
            "require_code_owner_reviews": False,
            "require_last_push_approval": False,
            "required_approving_review_count": 1,
        },
        "enforce_admins": {"url": "https://api.github.com/...", "enabled": True},
        "required_linear_history": {"enabled": False},
        "allow_force_pushes": {"enabled": False},
        "allow_deletions": {"enabled": False},
        "required_conversation_resolution": {"enabled": True},
    }


class GetToPutSpec(unittest.TestCase):
    def test_put_body_has_exactly_the_eight_put_keys(self):
        self.assertEqual(tuple(get_to_put(_get_body())), PUT_KEYS)

    def test_flags_are_unwrapped_to_plain_booleans(self):
        put = get_to_put(_get_body())
        self.assertIs(put["enforce_admins"], True)
        self.assertIs(put["allow_force_pushes"], False)
        self.assertIs(put["required_conversation_resolution"], True)

    def test_url_fields_are_dropped_from_status_checks(self):
        put = get_to_put(_get_body())
        self.assertEqual(set(put["required_status_checks"]), {"strict", "contexts"})

    def test_contexts_merge_contexts_and_checks_lists(self):
        put = get_to_put(_get_body())
        self.assertEqual(put["required_status_checks"]["contexts"], ["Build", "Lint & Format"])

    def test_restrictions_is_always_an_explicit_null(self):
        self.assertIsNone(get_to_put(_get_body())["restrictions"])

    def test_pull_request_reviews_keeps_only_the_put_review_keys(self):
        reviews = get_to_put(_get_body())["required_pull_request_reviews"]
        self.assertEqual(set(reviews), {"dismiss_stale_reviews", "require_code_owner_reviews",
                                        "require_last_push_approval", "required_approving_review_count"})
        self.assertEqual(reviews["required_approving_review_count"], 1)


class LiftAndRestoreSpec(unittest.TestCase):
    def test_lift_differs_from_restore_only_in_admin_and_review(self):
        backup = _get_body()
        lift, restore = lift_payload(backup), restore_payload(backup)
        changed = {k for k in PUT_KEYS if lift[k] != restore[k]}
        self.assertEqual(changed, {"enforce_admins", "required_pull_request_reviews"})

    def test_lift_turns_enforce_admins_off_and_reviews_null(self):
        lift = lift_payload(_get_body())
        self.assertIs(lift["enforce_admins"], False)
        self.assertIsNone(lift["required_pull_request_reviews"])

    def test_restore_reproduces_the_backup_protection(self):
        self.assertEqual(restore_payload(_get_body()), get_to_put(_get_body()))


class RestoredMatchesSpec(unittest.TestCase):
    def test_identical_bodies_match(self):
        self.assertEqual(restored_matches(_get_body(), _get_body()), (True, ""))

    def test_a_dropped_required_context_is_named(self):
        after = _get_body()
        after["required_status_checks"]["contexts"] = ["Build"]
        after["required_status_checks"]["checks"] = [{"context": "Build", "app_id": 1}]
        self.assertEqual(restored_matches(_get_body(), after), (False, "required_contexts"))

    def test_a_changed_conversation_resolution_is_named(self):
        after = _get_body()
        after["required_conversation_resolution"] = {"enabled": False}
        self.assertEqual(restored_matches(_get_body(), after), (False, "required_conversation_resolution"))

    def test_a_still_lifted_protection_is_reported_as_differing(self):
        self.assertEqual(restored_matches(_get_body(), lift_payload(_get_body())), (False, "enforce_admins"))

    def test_linear_history_difference_is_detected(self):
        after = _get_body()
        after["required_linear_history"] = {"enabled": True}
        self.assertEqual(restored_matches(_get_body(), after), (False, "required_linear_history"))

    def test_a_get_body_matches_its_own_put_form(self):
        self.assertEqual(restored_matches(_get_body(), get_to_put(_get_body())), (True, ""))

    def test_a_body_that_is_not_an_object_differs_in_body(self):
        self.assertEqual(restored_matches(_get_body(), []), (False, "body"))
        self.assertEqual(restored_matches(None, _get_body()), (False, "body"))

    def test_an_omitted_flag_counts_as_false(self):
        after = _get_body()
        del after["allow_deletions"]
        self.assertEqual(restored_matches(_get_body(), after), (True, ""))

    def test_a_drift_in_one_of_the_four_newer_flags_is_named_whichever_side_carries_it(self):
        """required_signatures, block_creations, lock_branch and allow_fork_syncing (in the GET body of every
        protected branch, in no PUT the tool sends): compared whenever either body carries them; a body that omits
        one reads it as off, as for the other flags."""
        newer = {"required_signatures": {"url": "https://api.github.com/...", "enabled": False},
                 "block_creations": {"enabled": False}, "lock_branch": {"enabled": False},
                 "allow_fork_syncing": {"enabled": False}}
        self.assertEqual(restored_matches(_get_body(), _get_body()), (True, ""))  # neither body carries them
        self.assertEqual(restored_matches(_get_body(), dict(_get_body(), **newer)), (True, ""))  # off is absent
        for field in newer:
            on = {field: {"enabled": True}}
            with self.subTest(field=field):
                self.assertEqual(restored_matches(_get_body(), dict(_get_body(), **on)), (False, field))  # turned on
                self.assertEqual(restored_matches(dict(_get_body(), **on), _get_body()), (False, field))  # dropped


class RequireRestorableSpec(unittest.TestCase):
    def test_a_valid_backup_returns_its_restore_payload(self):
        self.assertEqual(require_restorable(_get_body()), restore_payload(_get_body()))

    def test_a_list_is_refused(self):
        with self.assertRaises(ProtectionError):
            require_restorable([])

    def test_an_empty_body_is_refused(self):
        with self.assertRaises(ProtectionError):
            require_restorable({})

    def test_a_missing_required_field_is_refused(self):
        backup = _get_body()
        del backup["enforce_admins"]
        with self.assertRaises(ProtectionError):
            require_restorable(backup)

    def test_a_missing_enforce_admins_is_refused(self):
        backup = _get_body()
        del backup["enforce_admins"]
        with self.assertRaises(ProtectionError) as caught:
            require_restorable(backup)
        self.assertIn("missing enforce_admins", str(caught.exception))

    def test_reviews_with_admins_not_enforced_are_restorable_keeping_the_reviews(self):
        """Only a review rule or enforced admins is lifted, so such a backup is strict: nothing refuses it, and its
        restore keeps the reviews and admins as they are."""
        backup = _get_body()
        backup["enforce_admins"] = {"enabled": False}
        self.assertEqual(require_restorable(backup), restore_payload(backup))
        self.assertEqual(restore_payload(backup)["required_pull_request_reviews"]["required_approving_review_count"], 1)
        self.assertIs(restore_payload(backup)["enforce_admins"], False)

    def test_a_backup_with_no_review_rule_is_restorable_with_no_review_rule_to_put_back(self):
        backup = _get_body()
        del backup["required_pull_request_reviews"]
        self.assertIsNone(require_restorable(backup)["required_pull_request_reviews"])
        self.assertIs(require_restorable(backup)["enforce_admins"], True)

    def test_a_backup_with_non_null_restrictions_is_refused(self):
        backup = _get_body()
        backup["restrictions"] = {"users": ["someone"]}
        with self.assertRaises(ProtectionError):
            require_restorable(backup)

    def test_the_compared_fields_are_fixed_and_ordered(self):
        self.assertEqual(FIELDS, ("enforce_admins", "required_approving_review_count", "dismiss_stale_reviews",
                                  "strict", "required_contexts", "allow_force_pushes", "allow_deletions",
                                  "required_conversation_resolution", "required_linear_history", "required_signatures",
                                  "block_creations", "lock_branch", "allow_fork_syncing"))


class NothingToLiftSpec(unittest.TestCase):
    """A backup that holds nothing the lift would relax: no review rule and admins not enforced (this repository's
    own main). Its absent required_status_checks is none for every reader; nothing is put for it, and a read back
    is compared with it as for any restore. A review rule, even one that asks for no approval, or enforced admins
    keeps the strict model."""

    def test_the_repository_s_own_main_shape_holds_nothing_to_lift(self):
        self.assertTrue(nothing_to_lift(LIGHT))
        for body in ([], None, "protection"):  # a reader may be handed anything: no traceback
            with self.subTest(body=body), self.assertRaises(ProtectionError) as caught:
                nothing_to_lift(body)
            self.assertIn("not an object", str(caught.exception))

    def test_a_review_rule_or_enforced_admins_still_has_something_to_lift(self):
        self.assertFalse(nothing_to_lift(_get_body()))
        self.assertFalse(nothing_to_lift(dict(LIGHT, required_pull_request_reviews=PR_REQUIRED)))
        self.assertFalse(nothing_to_lift(dict(LIGHT, enforce_admins={"url": "https://api.github.com/...",
                                                 "enabled": True})))

    def test_a_missing_status_checks_rule_is_none_for_every_reader(self):
        self.assertEqual(require_restorable(LIGHT), restore_payload(LIGHT))
        self.assertIsNone(restore_payload(LIGHT)["required_status_checks"])
        # ^ the PUT's null keeps the rule off; an empty object would turn it on
        self.assertIsNone(restore_payload(LIGHT)["required_pull_request_reviews"])
        self.assertEqual(required_contexts(LIGHT), [])
        self.assertEqual(restored_matches(LIGHT, LIGHT), (True, ""))

    def test_nothing_to_lift_lifts_and_restores_the_same_body(self):
        self.assertEqual(lift_payload(LIGHT), restore_payload(LIGHT))
        self.assertIs(lift_payload(LIGHT)["enforce_admins"], False)

    def test_reviews_with_admins_not_enforced_are_nulled_by_the_lift_and_kept_by_the_restore(self):
        backup = dict(LIGHT, required_pull_request_reviews=PR_REQUIRED)
        self.assertIsNone(lift_payload(backup)["required_pull_request_reviews"])
        self.assertIs(lift_payload(backup)["enforce_admins"], False)
        self.assertEqual(restore_payload(backup)["required_pull_request_reviews"],
                         {key: PR_REQUIRED[key] for key in ("dismiss_stale_reviews", "require_code_owner_reviews",
                                                           "require_last_push_approval",
                                                           "required_approving_review_count")})

    def test_enforced_admins_with_no_reviews_are_turned_off_by_the_lift_and_back_by_the_restore(self):
        backup = dict(LIGHT, enforce_admins={"url": "https://api.github.com/...", "enabled": True})
        self.assertIs(lift_payload(backup)["enforce_admins"], False)
        self.assertIs(restore_payload(backup)["enforce_admins"], True)

    def test_a_drift_of_the_light_shape_is_named_by_its_field(self):
        for field in ("enforce_admins", "allow_force_pushes", "allow_deletions", "required_conversation_resolution",
                      "required_linear_history", "required_signatures", "block_creations", "lock_branch",
                      "allow_fork_syncing"):
            with self.subTest(field=field):
                self.assertEqual(restored_matches(LIGHT, dict(LIGHT, **{field: {"enabled": True}})), (False, field))
        after = dict(LIGHT, required_pull_request_reviews=PR_REQUIRED)
        self.assertEqual(restored_matches(LIGHT, after), (False, "required_approving_review_count"))

    def test_a_light_shape_without_enforce_admins_or_with_restrictions_is_refused(self):
        """The lift decision reads enforce_admins: a backup without it is refused, not read as off."""
        backup = dict(LIGHT)
        del backup["enforce_admins"]
        with self.assertRaises(ProtectionError) as caught:
            require_restorable(backup)
        self.assertIn("missing enforce_admins", str(caught.exception))
        with self.assertRaises(ProtectionError):
            require_restorable(dict(LIGHT, restrictions={"users": ["someone"]}))

    def test_a_light_shape_in_a_shape_the_tool_cannot_read_is_refused_by_every_reader(self):
        for build in (get_to_put, lift_payload, restore_payload, require_restorable, required_contexts):
            for checks in ("Build", ["Build"], {"contexts": "Build"}, {"checks": ["Build"]}):
                with self.subTest(build=build.__name__, checks=checks), \
                        self.assertRaises(ProtectionError) as caught:
                    build(dict(LIGHT, required_status_checks=checks))
                self.assertIn("required_status_checks", str(caught.exception))
        for build in (get_to_put, lift_payload, restore_payload, require_restorable):
            with self.subTest(build=build.__name__), self.assertRaises(ProtectionError) as caught:
                build(dict(LIGHT, required_pull_request_reviews=[PR_REQUIRED]))
            self.assertIn("required_pull_request_reviews", str(caught.exception))


class MalformedSpec(unittest.TestCase):
    """A protection body in a shape the tool cannot read (a required_status_checks or a reviews rule that is not
    an object, a contexts list that is a string, a checks list of strings): every reader refuses it as a
    ProtectionError naming the field, never an AttributeError; a read-back in such a shape differs in that field."""

    def _malformed(self, where="required_status_checks"):
        bodies = []
        for value in ("Build", ["Build"], 1, True):
            body = _get_body()
            body[where] = value
            bodies.append(body)
        if where == "required_status_checks":
            for value in ("Build", "Build,Lint & Format"):  # one string where a list of names is due
                body = _get_body()
                body[where]["contexts"] = value
                bodies.append(body)
            for value in (["Build"], "Build"):  # not a list of objects
                body = _get_body()
                body[where]["checks"] = value
                bodies.append(body)
        return bodies

    def test_a_status_checks_that_is_not_an_object_is_refused_by_every_builder(self):
        for body in self._malformed():
            for build in (get_to_put, lift_payload, restore_payload, require_restorable):
                with self.subTest(build=build.__name__, checks=body["required_status_checks"]), \
                        self.assertRaises(ProtectionError) as caught:
                    build(body)
                self.assertIn("required_status_checks", str(caught.exception))

    def test_a_reviews_rule_that_is_not_an_object_is_refused_never_dropped(self):
        """A restore built from such a backup would drop the reviews: it is refused before any lift instead."""
        for body in self._malformed("required_pull_request_reviews"):
            for build in (restore_payload, require_restorable):
                with self.subTest(build=build.__name__, reviews=body["required_pull_request_reviews"]), \
                        self.assertRaises(ProtectionError) as caught:
                    build(body)
                self.assertIn("required_pull_request_reviews", str(caught.exception))

    def test_a_read_back_in_such_a_shape_differs_in_that_field(self):
        for body in self._malformed() + self._malformed("required_pull_request_reviews"):
            matched, field = restored_matches(_get_body(), body)
            self.assertFalse(matched)
            self.assertIn(field.split(" is ")[0], ("required_status_checks", "required_pull_request_reviews",
                                                   "required_status_checks.contexts", "required_status_checks.checks"))

    def test_a_none_checks_or_reviews_rule_is_no_rule_not_a_malformed_one(self):
        body = _get_body()
        body["required_status_checks"], body["required_pull_request_reviews"] = None, None
        self.assertIsNone(get_to_put(body)["required_status_checks"])  # the PUT's null keeps the rule off
        self.assertIsNone(get_to_put(body)["required_pull_request_reviews"])
        self.assertEqual(required_contexts(body), [])

    def test_the_contexts_of_a_protection_are_read_for_the_integration_branch(self):
        self.assertEqual(required_contexts(_get_body()), ["Build", "Lint & Format"])
        self.assertEqual(required_contexts({"required_status_checks": None}), [])
        with self.assertRaises(ProtectionError):
            required_contexts({"required_status_checks": "Build"})

    def test_a_body_that_is_not_an_object_is_refused_the_same_way(self):
        """The transport answers objects only; a fake or a later transport may not, and no reader may traceback."""
        for body in ([], None, "protection"):
            with self.subTest(body=body), self.assertRaises(ProtectionError) as caught:
                required_contexts(body)
            self.assertIn("not an object", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
