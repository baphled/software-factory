"""The publisher's unit text: the settings of the design, the name, and refusal of a home or release that would change the file."""
import os
import subprocess
import sys
import tempfile
import unittest

import publisher_unit as unit

COMMIT = 'a' * 40


class Unit(unittest.TestCase):
    def setUp(self):
        self.text = unit.render('/srv/pub', COMMIT)

    def test_the_settings_of_the_design_are_present(self):
        for line in ('Type=notify', 'Restart=always', 'WatchdogSec=120', 'NoNewPrivileges=yes', 'PrivateTmp=yes',
                     'ProtectSystem=strict', 'ReadWritePaths=/srv/pub', 'ProtectHome=tmpfs', 'BindPaths=/srv/pub',
                     'UMask=0077', 'NotifyAccess=main'):
            self.assertIn(line + '\n', self.text)

    def test_it_runs_the_release_with_its_own_venv(self):
        self.assertIn('ExecStart=/srv/pub/venv/%s/bin/python -B -m runner.admission.supervisor' % COMMIT, self.text)

    def test_the_rendered_command_imports_the_runner_from_the_release_copy(self):
        with tempfile.TemporaryDirectory() as home:
            release = os.path.join(home, 'releases', COMMIT)
            os.makedirs(os.path.join(release, 'runner', 'admission'))
            for name in ('runner/__init__.py', 'runner/admission/__init__.py'):
                open(os.path.join(release, name), 'w').close()
            with open(os.path.join(release, 'runner', 'admission', 'supervisor.py'), 'w') as handle:
                handle.write('import sys\nif __name__ == "__main__":\n    print("supervisor", sys.argv[1:])\n')
            text = unit.render(home, COMMIT)
            line = [l for l in text.splitlines() if l.startswith('ExecStart=')][0][len('ExecStart='):].split()
            self.assertIn('WorkingDirectory=%s\n' % release, text)
            run = subprocess.run([sys.executable] + line[1:], cwd=release, capture_output=True, text=True,
                                 env={'PATH': os.environ['PATH']})
            self.assertEqual((run.returncode, run.stdout.strip()), (0, "supervisor ['--home', '%s']" % home))

    def test_the_notify_socket_is_bound_in_read_only_so_ready_reaches_systemd(self):
        self.assertIn('BindReadOnlyPaths=%t/systemd/notify\n', self.text)

    def test_each_evidence_root_is_bound_in_read_only(self):
        text = unit.render('/srv/pub', COMMIT, ['/home/u/Dropbox/x', '/data/ev'])
        self.assertTrue(all(('BindReadOnlyPaths=%s\n' % path) in text for path in ('/home/u/Dropbox/x', '/data/ev')))

    def test_an_evidence_root_that_would_change_the_file_is_refused(self):
        for path in ('/a b', '/a\nExecStart=x', '/a/../b', 'rel'):
            with self.assertRaises(ValueError):
                unit.render('/srv/pub', COMMIT, [path])

    def test_the_name_is_the_new_unit(self):
        self.assertEqual(unit.NAME, 'software-factory-publisher.service')

    def test_a_home_with_a_space_a_newline_or_dots_or_a_short_commit_is_refused(self):
        for home, commit in (('/a b', COMMIT), ('/a\nExecStart=x', COMMIT), ('/a/../b', COMMIT), ('rel', COMMIT), ('/a', 'abc')):
            with self.assertRaises(ValueError):
                unit.render(home, commit)


if __name__ == '__main__':
    unittest.main()
