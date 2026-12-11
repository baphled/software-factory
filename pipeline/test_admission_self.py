"""The factory's own admission policy: the repository's real factory.toml and admission-policy.json must build the
reconcile gate's `Rules`, so the checks enforced on a project are enforced on this one."""
import json
import os
import sys
import tomllib
import unittest

import profile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from runner.admission.reconcile.config import load_config  # noqa: E402
from runner.admission.reconcile.gate import Rules  # noqa: E402


def load():
    with open(os.path.join(ROOT, 'factory.toml'), 'rb') as handle:
        values = profile.validate(tomllib.load(handle), profile.SCHEMA)
    with open(os.path.join(ROOT, values['admission']['policy']), encoding='utf-8') as handle:
        return values, json.load(handle)


class OwnAdmissionTest(unittest.TestCase):
    def test_the_profile_names_the_policy_file(self):
        self.assertEqual(load()[0]['admission']['policy'], 'admission-policy.json')

    def test_the_profile_names_read_roots_the_publisher_s_reader_accepts(self):
        from runner.admission.dropbox import checked_roots
        evidence = load()[0]['evidence']
        prefixes = checked_roots(evidence['read_roots'])  # none at all is refused: the worker then fails every scan
        self.assertTrue(all(prefix.startswith(evidence['tree'] + '/') for prefix in prefixes), prefixes)
        self.assertIn(evidence['tree'] + '/' + evidence['attempts'].split('/')[0] + '/', prefixes)

    def test_the_publisher_s_reader_reads_a_record_at_the_reference_this_profile_builds(self):
        import re
        import tempfile
        from runner.admission.dropbox import LocalDropbox
        evidence = load()[0]['evidence']
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, evidence['tree'], evidence['attempts'], 'one')  # where a delivery's records are written
            os.makedirs(folder)
            with open(os.path.join(folder, 'admission.json'), 'w', encoding='utf-8') as handle:
                handle.write('{"a": 1}')
            reference = '%s/%s/one/admission.json' % (evidence['ref_prefix'], evidence['attempts'])  # as build_record.py builds it
            reader = LocalDropbox(root, tuple(evidence['read_roots']), re.compile(evidence['ref_pattern']))
            self.assertEqual(reader.record(reference), {'a': 1})

    def test_the_profile_names_the_bot_whose_statuses_count_and_the_factory_s_publisher_unit(self):
        import publisher_install
        values = load()[0]
        logins = values['checks'].get('admission_bot_logins')  # never derived: the App's own slug, as GitHub shows it
        self.assertTrue(logins and all(login.endswith('[bot]') for login in logins), logins)
        self.assertEqual(values['services']['publisher'], publisher_install.sibling('publisher_unit').NAME)

    def test_the_result_job_run_on_this_profile_passes_once_the_bot_has_reported_and_fails_on_silence_or_a_stranger(self):
        import contextlib
        import io
        from types import SimpleNamespace
        from runner.admission import monitor
        checks = load()[0]['checks']
        shadow = profile.shadow_context(checks['admission_context'])

        def run(statuses):
            ticks = iter(range(0, 10 ** 6, 60))
            reader = lambda slug, token: SimpleNamespace(request=lambda *args: statuses)  # noqa: E731
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = monitor.main(['--watch', 'f' * 40, '--profile', os.path.join(ROOT, 'factory.toml')], reader=reader,
                                    out=out, timeout=120, clock=lambda: next(ticks), sleep=lambda _: None)
            return code, out.getvalue() + err.getvalue()

        bot = {'context': shadow, 'state': 'pending', 'description': 'Awaiting an independent exact-head agent review',
               'creator': {'login': checks['admission_bot_logins'][0]}}
        code, text = run([bot])
        self.assertEqual((code, text.startswith('Admission publisher has reported: ' + shadow + ' is pending')), (0, True), text)
        self.assertEqual(run([dict(bot, creator={'login': 'someone-else'})])[0], 1)
        code, text = run([])
        self.assertEqual((code, 'systemctl --user status ' + load()[0]['services']['publisher'] in text), (1, True), text)

    def test_the_rules_build_from_the_repository_files(self):
        values, policy = load()
        rules = Rules.from_values(values, policy, 'factory.toml')
        self.assertEqual(rules.protected_files, ('factory.toml', 'admission-policy.json'))

    def test_the_plan_layout_reads_a_plan_that_follows_it(self):
        values, policy = load()
        plan = Rules.from_values(values, policy, 'factory.toml').plan
        text = b'id: PLAN-SF-001\n## 9. Packets\n### P1 \xe2\x80\x94 one\n## 10. End\n'
        self.assertEqual(plan.ids(text), ('PLAN-SF-001', 'PLAN-SF-001/P1'))

    def test_the_publisher_loads_the_policy_for_this_repository(self):
        values, policy = load()
        config = load_config(os.path.join(ROOT, values['admission']['policy']), values['evidence']['ref_pattern'])
        repository = values['repository']
        self.assertEqual((config.repo, config.remote_name, config.integration_branch, config.release_branch,
                          config.resolve_modes['runner']),
                         (repository['slug'], repository['remote'], repository['integration_branch'],
                          repository['release_branch'], ('api',)))


if __name__ == '__main__':
    unittest.main()
