"""The publisher's unit text: the settings of the design, the name, and refusal of a home or release that would change the file."""
import unittest

import publisher_unit as unit

COMMIT = 'a' * 40


class Unit(unittest.TestCase):
    def setUp(self):
        self.text = unit.render('/srv/pub', COMMIT)

    def test_the_settings_of_the_design_are_present(self):
        for line in ('Type=notify', 'Restart=always', 'WatchdogSec=120', 'NoNewPrivileges=yes', 'PrivateTmp=yes',
                     'ProtectSystem=strict', 'ReadWritePaths=/srv/pub', 'ProtectHome=tmpfs', 'BindPaths=/srv/pub',
                     'UMask=0077'):
            self.assertIn(line + '\n', self.text)

    def test_it_runs_the_release_with_its_own_venv(self):
        self.assertIn('ExecStart=/srv/pub/venv/%s/bin/python -B -I -m runner.admission.supervisor' % COMMIT, self.text)

    def test_the_name_is_the_new_unit(self):
        self.assertEqual(unit.NAME, 'software-factory-publisher.service')

    def test_a_home_with_a_space_a_newline_or_dots_or_a_short_commit_is_refused(self):
        for home, commit in (('/a b', COMMIT), ('/a\nExecStart=x', COMMIT), ('/a/../b', COMMIT), ('rel', COMMIT), ('/a', 'abc')):
            with self.assertRaises(ValueError):
                unit.render(home, commit)


if __name__ == '__main__':
    unittest.main()
