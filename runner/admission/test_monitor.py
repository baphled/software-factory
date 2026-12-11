"""Behavioural specs for the publisher-liveness monitor."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from runner.admission.metadata import AdmissionError
from runner.admission import monitor
from runner.admission.monitor import report

HEAD, CONTEXT, LOGINS, UNIT = '2' * 40, 'example/merge-admission', ['example-admission[bot]'], 'example-admission.service'


def watch(reader, head, **options):
    return monitor.watch(reader, head, CONTEXT, LOGINS, UNIT, **options)


class Monitor(unittest.TestCase):
    def publisher_status(self, state, login=LOGINS[0]):
        return {'context': CONTEXT, 'state': state, 'description': 'd-' + state,
                'creator': {'login': login}}

    def test_monitor_passes_for_every_state_the_trusted_publisher_reported(self):
        for state in ('success', 'pending', 'failure', 'error'):
            status = self.publisher_status(state)
            with self.subTest(state=state):
                self.assertEqual(watch(SimpleNamespace(request=lambda *args: [status]), HEAD, timeout=0), status)

    def test_monitor_fails_naming_the_service_when_the_publisher_never_reported(self):
        ticks = iter(range(0, 1000, 60))
        reader = SimpleNamespace(request=lambda *args: [])
        with self.assertRaisesRegex(AdmissionError, 'systemctl --user status example-admission.service'):
            watch(reader, HEAD, timeout=120, clock=lambda: next(ticks), sleep=lambda _: None)

    def test_monitor_ignores_other_contexts_when_the_publisher_never_reported(self):
        other = dict(self.publisher_status('success'), context='ci/build')
        with self.assertRaisesRegex(AdmissionError, 'not reported'):
            watch(SimpleNamespace(request=lambda *args: [other]), HEAD, timeout=0)

    def test_monitor_rejects_a_status_from_any_other_creator(self):
        for state in ('success', 'pending', 'failure'):
            reader = SimpleNamespace(request=lambda *args: [self.publisher_status(state, 'other')])
            with self.subTest(state=state), self.assertRaisesRegex(AdmissionError, 'wrong publisher'):
                watch(reader, HEAD, timeout=0)

    def test_monitor_judges_the_newest_status_which_github_lists_first(self):
        trusted, other = self.publisher_status('pending'), self.publisher_status('success', 'other')
        self.assertEqual(watch(SimpleNamespace(request=lambda *args: [trusted, other]), HEAD, timeout=0), trusted)
        with self.assertRaisesRegex(AdmissionError, 'wrong publisher'):
            watch(SimpleNamespace(request=lambda *args: [other, trusted]), HEAD, timeout=0)

    def test_report_reduces_the_description_to_one_bounded_plain_line(self):
        status = dict(self.publisher_status('failure'), created_at='2026-11-21T10:00:00Z',
                      description='bad\n::error::injected ' + 'x' * 500)
        text = report(status, CONTEXT)
        self.assertEqual(text.count('\n'), 1)
        self.assertNotIn('::error::', text)
        self.assertLess(len(text), 420)
        self.assertIn('as of 2026-11-21T10:00:00Z', text)

    def test_monitor_rejects_a_malformed_sha_before_any_request(self):
        reader = Mock()
        with self.assertRaisesRegex(AdmissionError, 'exact candidate SHA'):
            watch(reader, 'main', timeout=0)
        reader.request.assert_not_called()

    def test_monitor_keeps_polling_until_the_publisher_reports(self):
        answers = iter([[], [self.publisher_status('success')]])
        reader = SimpleNamespace(request=lambda *args: next(answers))
        self.assertEqual(watch(reader, HEAD, timeout=10, clock=lambda: 0, sleep=lambda _: None)['state'], 'success')

    def test_monitor_fetches_individual_status_records_with_verified_creator(self):
        def api(method, path):
            self.assertEqual((method, path), ('GET', '/statuses/' + HEAD + '?per_page=100'))
            return [{'context': CONTEXT, 'state': 'success',
                     'creator': {'login': LOGINS[0]}}]
        self.assertEqual(watch(SimpleNamespace(request=api), HEAD, timeout=0)['state'], 'success')

    def test_monitor_rejects_creatorless_combined_status_response(self):
        reader = SimpleNamespace(request=lambda *args: {'sha': HEAD, 'statuses': []})
        with self.assertRaisesRegex(AdmissionError, 'status records unavailable'):
            watch(reader, HEAD, timeout=0)

    def test_a_creator_login_not_in_the_list_reports_no_publisher(self):
        for login in ('other', 'example-admission', 'EXAMPLE-ADMISSION[BOT]', ''):
            reader = SimpleNamespace(request=lambda *args, login=login: [self.publisher_status('success', login)])
            with self.subTest(login=login), self.assertRaisesRegex(AdmissionError, 'no trusted publisher has reported'):
                watch(reader, HEAD, timeout=0)

    def test_every_listed_login_is_a_publisher_and_an_empty_list_trusts_nobody(self):
        both = ['example-admission[bot]', 'example-shadow[bot]']
        status = self.publisher_status('pending', 'example-shadow[bot]')
        self.assertEqual(monitor.watch(SimpleNamespace(request=lambda *args: [status]), HEAD, CONTEXT, both, timeout=0), status)
        with self.assertRaisesRegex(AdmissionError, 'no trusted publisher'):
            monitor.watch(SimpleNamespace(request=lambda *args: [status]), HEAD, CONTEXT, [], timeout=0)

    def test_a_status_on_any_of_several_contexts_proves_liveness(self):
        shadow = dict(self.publisher_status('success'), context=CONTEXT + '-shadow')
        reader = SimpleNamespace(request=lambda *args: [shadow])
        self.assertEqual(monitor.watch(reader, HEAD, (CONTEXT, CONTEXT + '-shadow'), LOGINS, timeout=0), shadow)
        with self.assertRaisesRegex(AdmissionError, 'not reported'):
            monitor.watch(reader, HEAD, CONTEXT, LOGINS, timeout=0)

    def test_the_hint_names_the_unit_the_profile_gives_and_none_when_it_gives_none(self):
        reader = SimpleNamespace(request=lambda *args: [])
        with self.assertRaises(AdmissionError) as named:
            monitor.watch(reader, HEAD, CONTEXT, LOGINS, '', timeout=0)
        self.assertNotIn('systemctl', str(named.exception))


if __name__ == '__main__':
    unittest.main()
