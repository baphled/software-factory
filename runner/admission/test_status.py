"""Protected status-source checks with synthetic App credentials and example project data."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from runner.admission.metadata import AdmissionError
from runner.admission.status import StatusIssuer, Target, verify_status_source

SHA = 'a' * 40
CONTEXT = 'example/merge-admission'
SHADOW = CONTEXT + '-shadow'
BRANCH = 'trunk'
REQUIRED = ('Build', 'Test')
LIVE = Target(CONTEXT, CONTEXT, BRANCH, REQUIRED)
SHADOW_TARGET = Target(CONTEXT, SHADOW, BRANCH, REQUIRED)


def protection():
    return {'enforce_admins': {'enabled': True},
            'required_linear_history': {'enabled': True},
            'required_status_checks': {'strict': True, 'checks': [
                {'context': 'Build', 'app_id': 15368},
                {'context': CONTEXT, 'app_id': 10}]}}


def ruleset(*contexts, strict=True):
    return [{'type': 'deletion'}, {'type': 'required_status_checks', 'parameters': {
        'strict_required_status_checks_policy': strict,
        'required_status_checks': [{'context': c, 'integration_id': i} for c, i in contexts]}}]


class Fixture:
    def setUp(self):
        self.policy = protection()
        self.rules = []
        self.reader = SimpleNamespace(request=Mock(side_effect=self.read))
        self.credentials = SimpleNamespace(
            token='synthetic-status-token', app_id=10, bot_login='trusted-admission[bot]',
            clock=lambda: 100, expires_at=200,
            request=Mock(return_value={'state': 'success', 'context': CONTEXT,
                                       'creator': {'login': 'trusted-admission[bot]', 'type': 'Bot'}}))
        self.issuer = StatusIssuer('owner/repo', self.credentials, self.reader, LIVE)

    def read(self, method, path):
        return self.rules if path.startswith('/rules/') else self.policy

    def shadow(self, state='success'):
        self.credentials.request.return_value = {'state': state, 'context': SHADOW,
                                                 'creator': {'login': 'trusted-admission[bot]', 'type': 'Bot'}}
        return StatusIssuer('owner/repo', self.credentials, self.reader, SHADOW_TARGET)


class StatusIssuerTests(Fixture, unittest.TestCase):
    def test_success_requires_live_pinned_app_and_preserved_protection(self):
        self.issuer.status(SHA, 'success', 'verified')
        self.reader.request.assert_any_call('GET', '/branches/trunk/protection')
        self.reader.request.assert_any_call('GET', '/rules/branches/trunk')
        self.credentials.request.assert_called_once_with(
            'POST', '/repos/owner/repo/statuses/' + SHA, 'synthetic-status-token',
            {'state': 'success', 'context': CONTEXT, 'description': 'verified'})

    def test_missing_wrong_unpinned_duplicate_source_never_publishes(self):
        checks = self.policy['required_status_checks']['checks']
        for source in ([], [{'context': CONTEXT, 'app_id': None}],
                       [{'context': CONTEXT, 'app_id': -1}],
                       [{'context': CONTEXT, 'app_id': 11}], checks + [checks[-1]]):
            self.policy['required_status_checks']['checks'] = source
            with self.subTest(source=source), self.assertRaises(AdmissionError):
                self.issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_not_called()

    def test_the_contexts_list_beside_checks_does_not_double_the_pinned_source(self):
        """GitHub's protection document names each required check twice: in `checks` with its app id, and again in the
        plain `contexts` list. The second is the same check seen again, not a second source: a success must follow, and
        an app-less duplicate must not make the pin look unpinned (11 December 2026: every live success on a project
        with classic protection was refused as "not pinned" with the right pin in place)."""
        self.policy['required_status_checks']['contexts'] = ['Build', CONTEXT]
        self.issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_called_once()

    def test_protection_read_error_blocks_success_live_and_shadow(self):
        for issuer in (self.issuer, self.shadow()):
            for failing in ('/branches/trunk/protection', '/rules/branches/trunk'):
                def read(method, path, failing=failing):
                    if path == failing:
                        raise AdmissionError('admin read unavailable')
                    return self.read(method, path)
                self.reader.request.side_effect = read
                with self.subTest(shadow=issuer.target.shadow, failing=failing), self.assertRaises(AdmissionError):
                    issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_not_called()

    def test_unreadable_shapes_block_success_live_and_shadow(self):
        for policy, rules in ((None, []), (self.policy, {}), (self.policy, ['x']),
                              (self.policy, [{'type': 'required_status_checks', 'parameters': None}])):
            self.policy, self.rules = policy, rules
            for issuer in (self.issuer, self.shadow()):
                with self.subTest(policy=policy, rules=rules), self.assertRaises(AdmissionError):
                    issuer.status(SHA, 'success', 'verified')
            self.policy = protection()
        self.credentials.request.assert_not_called()

    def test_weakened_other_controls_fail_closed(self):
        variants = [None, {}, {'required_status_checks': []},
                    {'required_status_checks': {'strict': False}}, protection(), protection()]
        variants[-2]['enforce_admins']['enabled'] = False
        variants[-1]['required_linear_history']['enabled'] = False
        for policy in variants:
            with self.subTest(policy=policy), self.assertRaises(AdmissionError):
                verify_status_source(policy, 10, LIVE)

    def test_live_success_publishes_when_strict_is_off(self):
        self.policy['required_status_checks']['strict'] = False
        self.issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_called_once_with(
            'POST', '/repos/owner/repo/statuses/' + SHA, 'synthetic-status-token',
            {'state': 'success', 'context': CONTEXT, 'description': 'verified'})

    def test_strict_off_still_needs_admins_linear_and_a_named_check(self):
        checks = [{'context': CONTEXT, 'app_id': 10}]
        removed = {'admins': lambda p: p['enforce_admins'].update(enabled=False),
                   'linear history': lambda p: p['required_linear_history'].update(enabled=False),
                   'named check': lambda p: p['required_status_checks'].update(checks=checks),
                   'any check': lambda p: p['required_status_checks'].update(checks=[]),
                   'unpinned source': lambda p: p['required_status_checks'].update(
                       checks=[{'context': 'Build', 'app_id': 1}, {'context': CONTEXT, 'app_id': None}]),
                   'duplicated source': lambda p: p['required_status_checks']['checks'].append(
                       {'context': CONTEXT, 'app_id': 10})}
        for name, weaken in removed.items():
            self.policy = protection()
            self.policy['required_status_checks']['strict'] = False
            weaken(self.policy)
            with self.subTest(removed=name):
                with self.assertRaises(AdmissionError) as raised:
                    self.issuer.status(SHA, 'success', 'verified')
                self.assertNotIn('strict', str(raised.exception))
        self.credentials.request.assert_not_called()

    def test_strict_key_absent_publishes(self):
        del self.policy['required_status_checks']['strict']
        self.issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_called_once()

    def test_ruleset_strict_off_beside_classic_off_publishes(self):
        self.policy['required_status_checks']['strict'] = False
        self.rules = ruleset(('Test', 1), strict=False)
        self.issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_called_once()

    def test_pending_and_failure_can_revoke_without_success_policy(self):
        for state in ('pending', 'failure'):
            self.credentials.request.return_value['state'] = state
            self.issuer.status(SHA, state, 'failed')
        self.reader.request.assert_not_called()

    def test_expired_revoked_invalid_target_or_state_never_publishes(self):
        for target, state in (('bad', 'success'), (SHA, 'neutral')):
            with self.assertRaises(AdmissionError):
                self.issuer.status(target, state, 'bad')
        self.credentials.expires_at = 100
        with self.assertRaises(AdmissionError):
            self.issuer.status(SHA, 'failure', 'expired')
        self.credentials.expires_at = 200
        self.credentials.token = ''
        with self.assertRaises(AdmissionError):
            self.issuer.status(SHA, 'failure', 'revoked')
        self.credentials.request.assert_not_called()

    def test_publication_errors_or_wrong_creator_are_not_success(self):
        self.credentials.request.side_effect = AdmissionError('publication rejected')
        with self.assertRaises(AdmissionError):
            self.issuer.status(SHA, 'success', 'verified')
        self.credentials.request.side_effect = None
        for response in (None, {}, {'state': 'success', 'context': CONTEXT,
                                     'creator': {'login': 'wrong[bot]', 'type': 'Bot'}}):
            self.credentials.request.return_value = response
            with self.subTest(response=response), self.assertRaises(AdmissionError):
                self.issuer.status(SHA, 'success', 'verified')


class ShadowTests(Fixture, unittest.TestCase):
    """The shadow rule, plus the profile's branch and required checks."""
    def test_shadow_publishes_its_own_context_when_protection_does_not_require_it(self):
        self.shadow().status(SHA, 'success', 'verified')
        body = self.credentials.request.call_args.args[3]
        self.assertEqual((body['context'], body['state']), (SHADOW, 'success'))

    def test_shadow_cannot_admit_when_protection_requires_it(self):
        issuer = self.shadow()
        for where in ('classic', 'context', 'ruleset'):
            self.policy, self.rules = protection(), []
            if where == 'classic':
                self.policy['required_status_checks']['checks'].append({'context': SHADOW, 'app_id': 10})
            elif where == 'context':
                self.policy['required_status_checks']['contexts'] = [SHADOW]
            else:
                self.rules = ruleset((SHADOW, 10))
            with self.subTest(where=where), self.assertRaises(AdmissionError):
                issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_not_called()

    def test_shadow_pending_and_failure_need_no_protection_read(self):
        issuer = self.shadow('pending')
        issuer.status(SHA, 'pending', 'wait')
        self.reader.request.assert_not_called()

    def test_shadow_runs_admin_and_linear_checks_not_strict(self):
        issuer = self.shadow()
        self.policy['required_status_checks']['strict'] = False
        issuer.status(SHA, 'success', 'verified')
        self.credentials.request.assert_called_once()
        self.credentials.request.reset_mock()
        for control in ('enforce_admins', 'required_linear_history'):
            self.policy = protection()
            self.policy['required_status_checks']['strict'] = False
            self.policy[control]['enabled'] = False
            with self.subTest(control=control):
                with self.assertRaises(AdmissionError) as raised:
                    issuer.status(SHA, 'success', 'verified')
                self.assertNotIn('strict', str(raised.exception))
        self.credentials.request.assert_not_called()

    def test_live_reads_rulesets_as_well_as_classic_protection(self):
        self.policy['required_status_checks']['checks'] = [{'context': 'Build', 'app_id': 1}]
        self.rules = ruleset((CONTEXT, 10))
        self.issuer.status(SHA, 'success', 'verified')
        self.rules = ruleset((CONTEXT, 11))
        with self.assertRaises(AdmissionError):
            self.issuer.status(SHA, 'success', 'verified')
        self.assertEqual(self.credentials.request.call_count, 1)

    def test_ruleset_other_app_beside_classic_pin_is_refused(self):
        self.rules = ruleset((CONTEXT, 99))
        with self.assertRaises(AdmissionError):
            self.issuer.status(SHA, 'success', 'verified')

    def test_ruleset_strict_stands_in_for_classic_strict(self):
        self.policy['required_status_checks']['strict'] = False
        self.rules = ruleset(('Test', 1), strict=True)
        self.issuer.status(SHA, 'success', 'verified')

    def test_required_checks_and_branch_come_from_the_target(self):
        other = Target(CONTEXT, CONTEXT, 'release/x', ('Lint',))
        issuer = StatusIssuer('owner/repo', self.credentials, self.reader, other)
        with self.assertRaises(AdmissionError):
            issuer.status(SHA, 'success', 'verified')
        self.reader.request.assert_any_call('GET', '/branches/release/x/protection')

    def test_unsafe_targets_are_refused(self):
        for target in (Target(CONTEXT, CONTEXT, BRANCH, ()), Target(CONTEXT, CONTEXT, '../x', REQUIRED),
                       Target('', '', BRANCH, REQUIRED), None):
            with self.subTest(target=target), self.assertRaises(AdmissionError):
                StatusIssuer('owner/repo', self.credentials, self.reader, target)

    def test_shadow_property(self):
        self.assertEqual((LIVE.shadow, SHADOW_TARGET.shadow), (False, True))


if __name__ == '__main__':
    unittest.main()
