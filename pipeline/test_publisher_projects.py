"""publisher_projects.py and the writers and repair that use it, on temporary homes only."""
import contextlib
import io
import os
import stat
import tempfile
import unittest

import publisher_install as installer
import publisher_projects as projects

GOOD = ('[[project]]\nname = "myproject"\nrepository = "o/MyProject"\nrepository_id = 7\nbranch = "next"\n'
        'mode = "live"\n\n[[project]]\nname = "other"\nrepository = "o/other"\nrepository_id = 8\nbranch = "main"\n'
        'mode = "shadow"\npoll = 30\n')


def with_field(field, value, base=GOOD):
    """GOOD with the first table's `field` line replaced (value is TOML text) or, when None, removed."""
    lines = base.split('\n')
    index = next(n for n, line in enumerate(lines) if line.startswith(field + ' ='))
    if value is None:
        del lines[index]
    else:
        lines[index] = '%s = %s' % (field, value)
    return '\n'.join(lines)


class Check(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())

    def path(self):
        return os.path.join(self.home, 'projects.toml')

    def test_each_bad_field_is_refused_naming_only_the_field_and_nothing_is_written(self):
        bad = (('name', '"MyProject"'), ('name', '"' + 'a' * 41 + '"'), ('name', '"other"'), ('mode', '"on"'),
               ('mode', None), ('repository_id', '0'), ('repository_id', '"7"'), ('repository', '""'),
               ('repository', '"o/other"'), ('branch', '"a..b"'), ('branch', None))
        for field, value in bad:
            text = with_field(field, value)
            with self.subTest(field=field, value=value), self.assertRaises(projects.Invalid) as caught:
                projects.rewrite_projects(self.home, text)
            self.assertTrue(str(caught.exception).endswith(': ' + field), str(caught.exception))
            for secret in ('MyProject', 'aaaa', 'o/other'):
                self.assertNotIn(secret, str(caught.exception))
            self.assertFalse(os.path.exists(self.path()))

    def test_a_bad_poll_and_text_that_is_not_toml_are_refused(self):
        with self.assertRaises(projects.Invalid) as caught:
            projects.check(GOOD.replace('poll = 30', 'poll = -1'))
        self.assertTrue(str(caught.exception).endswith(': poll'))
        with self.assertRaises(projects.Invalid) as caught:
            projects.check('[[project\nname = "SECRET-token"')
        self.assertNotIn('SECRET', str(caught.exception))

    def test_a_refused_text_leaves_the_existing_file_as_it_was(self):
        projects.rewrite_projects(self.home, GOOD)
        with self.assertRaises(projects.Invalid):
            projects.rewrite_projects(self.home, with_field('mode', '"on"'))
        with open(self.path()) as handle:
            self.assertEqual(handle.read(), GOOD)

    def test_a_good_file_is_written_byte_for_byte_and_owner_only(self):
        projects.rewrite_projects(self.home, GOOD)
        with open(self.path(), 'rb') as handle:
            self.assertEqual(handle.read(), GOOD.encode())
        self.assertEqual(stat.S_IMODE(os.stat(self.path()).st_mode), 0o600)

    def test_an_empty_file_is_valid(self):
        projects.check('')


class Repair(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.path = os.path.join(self.home, 'projects.toml')

    def put(self, text):
        with open(self.path, 'w') as handle:
            handle.write(text)

    def run_repair(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = installer.main(['--projects-repair', '--home', self.home, *argv])
        return code, out.getvalue()

    def content(self):
        with open(self.path) as handle:
            return handle.read()

    def test_a_name_only_fault_is_proposed_as_the_lower_cased_slug_and_written_only_with_go(self):
        bad = GOOD.replace('name = "myproject"', 'name = "MyProject"').replace('o/MyProject', 'Owner/My.Project')
        self.put(bad)
        code, out = self.run_repair()
        self.assertEqual((code, self.content()), (0, bad))
        self.assertIn('name "MyProject" -> "owner-my-project"', out)
        code, out = self.run_repair('--go')
        self.assertEqual(code, 0)
        self.assertEqual(self.content(), bad.replace('name = "MyProject"', 'name = "owner-my-project"'))
        self.assertEqual(self.run_repair('--go')[0], 0)
        self.assertIn('nothing to repair', self.run_repair()[1])

    def test_a_proposed_name_another_table_uses_is_not_guessed(self):
        bad = GOOD.replace('name = "myproject"', 'name = "Other"').replace('o/MyProject', 'o/other')
        bad = bad.replace('repository = "o/other"\nrepository_id = 8', 'repository = "x/y"\nrepository_id = 8')
        bad = bad.replace('name = "other"', 'name = "o-other"')
        self.put(bad)
        code, out = self.run_repair('--go')
        self.assertEqual((code, self.content()), (1, bad))
        self.assertIn('field name', out)

    def test_a_bad_mode_is_named_not_guessed_and_nothing_is_written_even_beside_a_fixable_name(self):
        bad = with_field('mode', '"on"').replace('name = "other"', 'name = "Other"')
        self.put(bad)
        code, out = self.run_repair('--go')
        self.assertEqual((code, self.content()), (1, bad))
        self.assertIn('field mode', out)

    def test_repair_takes_nothing_else_of_the_install(self):
        with self.assertRaises(SystemExit):
            installer.main(['--projects-repair', '--release', 'v1'])


if __name__ == '__main__':
    unittest.main()
