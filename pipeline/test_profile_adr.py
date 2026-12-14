"""The `adr` profile table and the ADR gate constants (PLAN-SF-002 KA2a, profile part): the table is optional and defaults to
no folder; `dir` is a policy path; and a profile that sets it gets the gate with exactly the argv `ADR_GATE_REPOSITORY` names."""
import os
import tomllib
import unittest

import profile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'testdata')


def load(name):
    with open(os.path.join(DATA, name), encoding='utf-8') as handle:
        return profile.validate(tomllib.loads(handle.read()), profile.SCHEMA)


def refusal(source):
    try:
        profile.validate(tomllib.loads(source), profile.SCHEMA)
    except profile.Bad as error:
        return str(error)
    return ''


class AdrTable(unittest.TestCase):
    def test_a_profile_without_the_table_loads_with_no_folder(self):
        self.assertEqual(load('second-profile.toml')['adr'], {'dir': ''})

    def test_both_test_profiles_carry_the_table_with_no_folder(self):
        for name in ('blank-profile.toml', 'example-profile.toml'):
            with self.subTest(name=name):
                self.assertEqual(load(name)['adr'], {'dir': ''})

    def test_dir_is_a_policy_path_and_nothing_else(self):
        with open(os.path.join(DATA, 'example-profile.toml'), encoding='utf-8') as handle:
            source = handle.read()
        after = source.split('[adr]', 1)[1]
        line = 'dir = ""' + after.split('dir = ""', 1)[1].split('\n', 1)[0]
        self.assertRegex(line, r'^dir = ""\s+#')
        self.assertEqual(refusal(source.replace(line, 'dir = "docs/adr"'))[:40], '')  # a folder is accepted
        for bad in ('dir = "/etc"', 'dir = "docs/*.md"', 'dir = "../x"', 'dir = ".git"', 'dir = "" \nx = 1'):
            with self.subTest(bad=bad):
                self.assertTrue(refusal(source.replace(line, bad)), bad)
        self.assertTrue(refusal(source.replace('[adr]', '[adr]\nother = 1')), 'an unknown key in the table')


class GateConstants(unittest.TestCase):
    def test_the_repository_gate_is_the_one_a_profile_with_a_folder_gets(self):
        gate = profile.ADR_GATE_REPOSITORY
        self.assertEqual(gate['argv'], ('python3', '-I', 'pipeline/checks/adr.py', '--base', '$FACTORY_BASE_SHA',
                                       '--worktree', '$FACTORY_CANDIDATE'))
        self.assertEqual((gate['trusted_from'], gate['trusted']), ('base', ('pipeline/checks/adr.py', 'pipeline/profile.py')))

    def test_the_installed_gate_runs_the_linked_copy_on_the_checkout(self):
        argv = profile.ADR_GATE_INSTALLED['argv']
        self.assertEqual(argv[:2] + argv[3:], ('python3', '-I', '--base', '$FACTORY_BASE_SHA', '--worktree', '.'))
        self.assertTrue(argv[2].startswith('$FACTORY_PIPELINE/'))


if __name__ == '__main__':
    unittest.main()
