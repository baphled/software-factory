"""The `adr` profile table and the ADR gate constants (PLAN-SF-002 KA2a, profile part): the table is optional and defaults to
no folder; `dir` is a policy path; and a profile that sets it gets the gate with exactly the argv `ADR_GATE_REPOSITORY` names.
The profile rule (KA3, (a) to (d)): a profile whose `adr.dir` is set is refused unless one of its gates is that gate."""
import json
import os
import re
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


def gate(known, **changed):
    """A gate table built from one of the two constants: blocking, before each push, unless `changed` says otherwise."""
    fields = {'name': 'adr', 'phase': 'pre-push', 'blocking': True, **known, **changed}
    return '\n[[gates]]\n' + ''.join('%s = %s\n' % (key, json.dumps(value)) for key, value in fields.items())


def blank(folder, *gates):
    """The blank profile with `adr.dir` set to `folder` (None: no `adr` table) and these gate tables."""
    with open(os.path.join(DATA, 'blank-profile.toml'), encoding='utf-8') as handle:
        source = handle.read().replace('gates = []', '' if gates else 'gates = []', 1)
    table = '' if folder is None else '[adr]\ndir = %s\n' % json.dumps(folder)
    source, count = re.subn(r'(?m)^\[adr\].*\ndir = "".*\n', lambda _: table, source)
    assert count == 1
    return source + ''.join(gates)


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
        with_gate = source + gate(profile.ADR_GATE_INSTALLED)  # a folder needs its gate (the profile rule, below)
        self.assertEqual(refusal(with_gate.replace(line, 'dir = "docs/adr"'))[:40], '')  # a folder is accepted
        source = with_gate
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


class ProfileRule(unittest.TestCase):
    """A profile whose `adr.dir` is set runs the ADR gate, word for word; with no folder the rule asks nothing."""
    KNOWN = (profile.ADR_GATE_REPOSITORY, profile.ADR_GATE_INSTALLED)

    def refused(self, *gates):
        """The refusal of a profile with the folder set and these gates, which is valid once the folder is unset: so
        the refusal is the rule's and no other."""
        self.assertEqual(refusal(blank('', *gates)), '')
        return refusal(blank('docs/adr', *gates))

    def test_a_a_folder_with_no_adr_gate_is_refused_in_one_line(self):
        for gates in ((), (gate({'argv': ['true']}, name='another'),)):
            with self.subTest(gates=len(gates)):
                self.assertRegex(self.refused(*gates), r'\Aadr\.dir: .*ADR_GATE_REPOSITORY.*ADR_GATE_INSTALLED.*\Z')

    def test_b_a_near_miss_of_the_gate_is_refused(self):
        for known in self.KNOWN:
            argv = list(known['argv'])
            misses = {'a precheck gate': {'phase': 'precheck'}, 'not blocking': {'blocking': False},
                      'when_paths': {'when_paths': ['docs/adr/0001-first.md']}, 'each': {'each': 'commit'},
                      'true first': {'argv': ['true'] + argv}, '--write-log': {'argv': argv + ['--write-log']},
                      '--head': {'argv': argv + ['--head', 'HEAD']},
                      '--base HEAD': {'argv': [word.replace('$FACTORY_BASE_SHA', 'HEAD') for word in argv]},
                      'trusted without profile.py': {'trusted': ['pipeline/checks/adr.py'], 'trusted_from': 'base'},
                      'trusted from the tip': {'trusted': list(self.KNOWN[0]['trusted']), 'trusted_from': 'tip'},
                      'trusted reordered': {'trusted': list(reversed(known.get('trusted', ())))}}
            for miss, changed in misses.items():
                if miss == 'trusted reordered' and len(known.get('trusted', ())) < 2:
                    continue  # the installed gate trusts nothing: an empty list cannot be reordered
                with self.subTest(argv=argv[2], miss=miss):
                    self.assertIn('adr.dir', self.refused(gate(known, **changed)))

    def test_c_a_gate_built_from_either_constant_with_its_settings_is_accepted(self):
        for known in self.KNOWN:
            for phase in ('pre-push', 'ci'):
                with self.subTest(argv=known['argv'][2], phase=phase):
                    self.assertEqual(refusal(blank('docs/adr', gate(known, phase=phase))), '')
        near = gate(self.KNOWN[1], name='near', blocking=False)  # one gate that matches is enough
        self.assertEqual(refusal(blank('docs/adr', near, gate(self.KNOWN[0], name='ci', phase='ci', job='gates'))), '')

    def test_d_no_adr_table_or_an_empty_dir_asks_nothing(self):
        self.assertNotIn('[adr]', blank(None))
        for folder in (None, ''):
            for gates in ((), (gate(self.KNOWN[1], blocking=False),)):
                with self.subTest(folder=folder, gates=len(gates)):
                    self.assertEqual(refusal(blank(folder, *gates)), '')


if __name__ == '__main__':
    unittest.main()
