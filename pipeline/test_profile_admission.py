"""The publisher's profile keys (job 1 of the publisher design): `admission.policy`, `admission.gate_cache`,
`records.signature_domain`, `records.packet_type`, `records.metadata_trailer`, `evidence.read_roots`,
`checks.admission_bot_logins`, `checks.size_budget` and `checks.size_moved_tests`.

Every key is optional, so a profile that predates them (testdata/second-profile.toml has none) still loads and gets the
defaults; what is set is validated; and the loader refuses a profile that sets `admission.policy` and then cannot
publish safely: an empty `checks.required`, or a derived shadow context equal to a context a merge relies on. Each spec
changes one line of the example profile and asserts the one refusal it names. `records.activation_type` already exists
and is not added.
"""
import os
import tomllib
import unittest
from unittest import mock

import profile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'testdata')


def text(name='example-profile.toml'):
    with open(os.path.join(DATA, name), encoding='utf-8') as handle:
        return handle.read()


def change(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


def load(source):
    return profile.validate(tomllib.loads(source), profile.SCHEMA)


def refusal(source):
    try:
        load(source)
    except profile.Bad as error:
        return str(error)
    return ''


class OptionalKeysTest(unittest.TestCase):
    def test_a_profile_without_any_of_the_keys_loads_with_the_defaults(self):
        values = load(text('second-profile.toml'))
        self.assertEqual((values['admission'], values['records']['signature_domain'], values['records']['packet_type'],
                          values['records']['metadata_trailer'], values['evidence']['read_roots'],
                          values['checks']['admission_bot_logins'], values['checks']['size_budget'],
                          values['checks']['size_moved_tests']),
                         ({'policy': '', 'gate_cache': ''}, '', '', '', (), (), 0, ()))

    def test_the_example_profile_carries_every_key(self):
        values = load(text())
        self.assertEqual((values['admission'], values['records']['signature_domain'], values['records']['packet_type'],
                          values['records']['metadata_trailer'], values['evidence']['read_roots'],
                          values['checks']['admission_bot_logins'], values['checks']['size_budget']),
                         ({'policy': 'admission-policy.json', 'gate_cache': profile._expand('~/.cache/example/gate')},
                          'EXAMPLE-REVIEW-V1', 'example-packet-v1', 'Project-Metadata',
                          ('/example/Dev', '/example/Metadata'), ('example-admission[bot]',), 600))

    def test_the_blank_profile_loads(self):
        self.assertEqual(load(text('blank-profile.toml'))['admission']['policy'], '')

    def test_activation_type_is_the_existing_key_and_is_not_added_again(self):
        self.assertEqual(list(profile.SCHEMA['records']).count('activation_type'), 1)

    def test_the_shell_variables_name_the_new_keys(self):
        names = [line.split('=')[0] for line in profile_lines()]
        self.assertIn('FACTORY_ADMISSION_POLICY', names)
        self.assertIn('FACTORY_CHECKS_ADMISSION_BOT_LOGINS', names)


def profile_lines():
    class Loaded:
        values = profile.freeze(load(text()))
        home = common = root = ref = commit = sha256 = path = keys = '/x'
    return profile.assignments(Loaded)


class ValidationTest(unittest.TestCase):
    def refused(self, old, new, fragment):
        self.assertIn(fragment, refusal(change(text(), old, new)))

    def test_a_policy_path_that_leaves_the_repository_is_refused(self):
        self.refused('policy = "admission-policy.json"', 'policy = "../admission-policy.json"', 'admission.policy')

    def test_a_policy_path_naming_git_or_a_glob_or_an_option_is_refused(self):
        for bad in ('.git/config', 'dir/*.json', '-policy.json', '/abs.json', 'a//b.json', 'a/', ':(top)x'):
            with self.subTest(bad=bad):
                self.refused('policy = "admission-policy.json"', 'policy = "%s"' % bad, 'admission.policy')

    def test_a_relative_gate_cache_is_refused(self):
        self.refused('gate_cache = "~/.cache/example/gate"', 'gate_cache = "cache/gate"', 'admission.gate_cache')

    def test_an_empty_bot_login_list_is_refused_when_set(self):
        self.refused('admission_bot_logins = ["example-admission[bot]"]', 'admission_bot_logins = []',
                     'checks.admission_bot_logins: set but empty')

    def test_an_empty_bot_login_list_is_refused_even_without_a_policy(self):
        source = change(change(text(), 'admission_bot_logins = ["example-admission[bot]"]',
                               'admission_bot_logins = []'), 'policy = "admission-policy.json"', 'policy = ""')
        self.assertIn('set but empty', refusal(source))

    def test_a_malformed_bot_login_is_refused(self):
        for bad in ('-bad', 'two words', 'a/b', '', 'x[bot', 'x[user]'):
            with self.subTest(bad=bad):
                self.refused('["example-admission[bot]"]', '["%s"]' % bad, 'admission_bot_logins')

    def test_a_signature_domain_trailer_and_read_root_are_validated(self):
        self.refused('"EXAMPLE-REVIEW-V1"', '"two words"', 'records.signature_domain')
        self.refused('"Project-Metadata"', '"Project Metadata"', 'records.metadata_trailer')
        self.refused('["/example/Dev", "/example/Metadata"]', '["example/Dev"]', 'evidence.read_roots')
        self.refused('["/example/Dev", "/example/Metadata"]', '["/example/../Dev"]', 'evidence.read_roots')

    def test_the_size_budget_and_the_moved_test_patterns_are_validated(self):
        self.refused('size_budget = 600', 'size_budget = -1', 'checks.size_budget')
        self.refused('size_budget = 600', 'size_budget = 1000000', 'checks.size_budget')
        self.refused('size_budget = 600', 'size_budget = true', 'checks.size_budget')
        self.refused('size_budget = 600', 'size_budget = "600"', 'checks.size_budget')
        self.refused('["tests/moved/test_*.py"]', '["../test_*.py"]', 'checks.size_moved_tests')
        self.refused('["tests/moved/test_*.py"]', '["-x"]', 'checks.size_moved_tests')

    def test_the_size_budget_kinds_table_is_validated(self):
        kinds = '# size_budget_kinds = { feat = 1200 }'
        self.assertEqual(load(change(text(), kinds, 'size_budget_kinds = { feat = 1200 }'))['checks']
                         ['size_budget_kinds'], {'feat': 1200})
        self.assertEqual(load(text())['checks']['size_budget_kinds'], {})
        for bad in ('{ Feat = 1 }', '{ "a/b" = 1 }', '{ feat = 0 }', '{ feat = 1000000 }', '{ feat = "1" }',
                    '{ feat = true }'):
            with self.subTest(bad=bad):
                self.refused(kinds, 'size_budget_kinds = %s' % bad, 'checks.size_budget_kinds')

    def test_an_unknown_key_in_the_admission_table_is_refused(self):
        self.refused('policy = "admission-policy.json"', 'policy = "admission-policy.json"\nmode = "live"',
                     "unknown key 'admission.mode'")


class AdmissionRulesTest(unittest.TestCase):
    def test_an_empty_required_list_is_refused_when_a_policy_is_set(self):
        source = change(text(), 'required = ["Lint & Format", "Test (ubuntu-latest)", "Build"]', 'required = []')
        self.assertIn('checks.required: empty while admission.policy is set', refusal(source))

    def test_an_empty_required_list_is_allowed_without_a_policy(self):
        source = change(change(text(), 'required = ["Lint & Format", "Test (ubuntu-latest)", "Build"]',
                               'required = []'), 'policy = "admission-policy.json"', 'policy = ""')
        self.assertEqual(refusal(source), '')

    def test_a_shadow_context_equal_to_the_live_one_is_refused(self):
        with mock.patch.object(profile, 'SHADOW_SUFFIX', ''):
            self.assertIn('equals the live one', refusal(text()))

    def test_the_shadow_context_is_the_live_one_plus_the_suffix(self):
        self.assertEqual(profile.shadow_context('example/merge-admission'), 'example/merge-admission-shadow')

    def test_a_shadow_context_that_collides_with_a_context_a_merge_relies_on_is_refused(self):
        for key, old in (('admission_result', 'Merge Admission Result'),):
            with self.subTest(key=key):
                self.assertIn('equals the derived shadow context',
                              refusal(change(text(), '%s = "%s"' % (key, old),
                                             '%s = "example/merge-admission-shadow"' % key)))
        source = change(text(), 'required = ["Lint & Format", "Test (ubuntu-latest)", "Build"]',
                        'required = ["example/merge-admission-shadow"]')
        self.assertIn('which a shadow could then admit', refusal(source))

    def test_a_shadow_collision_is_not_judged_without_a_policy(self):
        source = change(change(text(), 'policy = "admission-policy.json"', 'policy = ""'),
                        'required = ["Lint & Format", "Test (ubuntu-latest)", "Build"]',
                        'required = ["example/merge-admission-shadow"]')
        self.assertEqual(refusal(source), '')


if __name__ == '__main__':
    unittest.main()
