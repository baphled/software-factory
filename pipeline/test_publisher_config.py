"""publisher_config.py on temporary folders: the App's credentials, the old config and the service home are all
temporary, and the installation lookup is passed in, so nothing real is read or reached."""
import contextlib
import io
import json
import os
import stat
import tempfile
import unittest

import publisher_config as config

OLD = {'repository': 'o/r', 'repository_id': 7, 'github_read_token': 't', 'review_public_key': 'k1',
       'execution_public_key': 'k2', 'dropbox_local_path': '/x'}


class Config(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home, self.service = os.path.join(self.tmp, 'home'), os.path.join(self.tmp, 'service')
        os.makedirs(os.path.join(self.home, 'keys'))
        with open(os.path.join(self.home, 'app-credentials.json'), 'w') as handle:
            json.dump({'app_id': 5, 'slug': 'the-app'}, handle)
        with open(os.path.join(self.home, 'keys', 'app.private-key.pem'), 'w') as handle:
            handle.write('PEM')
        self.old = os.path.join(self.tmp, 'old.json')
        self.write_old(OLD)

    def write_old(self, body):
        with open(self.old, 'w') as handle:
            json.dump(body, handle)

    def run_main(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            config.main('p', 'o/r', self.old, service=self.service, find=lambda *a: 99, home=self.home)
        return out.getvalue()

    def read(self, *names):
        with open(os.path.join(self.service, *names)) as handle:
            return handle.read()

    def test_the_config_carries_the_old_fields_with_the_new_app_and_a_key_inside_the_service_home(self):
        self.run_main()
        found = json.loads(self.read('projects', 'p', 'config.json'))
        self.assertEqual(found, dict(OLD, app_id=5, installation_id=99, bot_login='the-app[bot]',
                                     private_key_file=os.path.join(self.service, 'keys', 'app.pem')))

    def test_an_old_hook_cache_is_carried_over(self):
        self.write_old(dict(OLD, gate_cache='/home/u/.cache/hooks'))
        self.run_main()
        self.assertEqual(json.loads(self.read('projects', 'p', 'config.json'))['gate_cache'], '/home/u/.cache/hooks')

    def test_the_key_is_copied_and_every_file_is_owner_only(self):
        self.run_main()
        self.assertEqual(self.read('keys', 'app.pem'), 'PEM')
        for name in (('keys', 'app.pem'), ('projects', 'p', 'config.json'), ('projects.toml',)):
            mode = stat.S_IMODE(os.stat(os.path.join(self.service, *name)).st_mode)
            self.assertEqual(mode, 0o600)

    def test_the_project_is_listed_in_shadow_mode_once(self):
        self.run_main()
        self.run_main()
        self.assertEqual(self.read('projects.toml').count('[[project]]'), 1)
        self.assertIn('mode = "shadow"', self.read('projects.toml',))

    def test_a_project_name_the_publisher_would_refuse_is_refused_naming_the_field_before_anything_is_written(self):
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stdout(io.StringIO()):
            config.main('MyProject', 'o/r', self.old, service=self.service, find=lambda *a: 99, home=self.home)
        self.assertTrue(str(caught.exception).endswith(': name'))
        self.assertNotIn('MyProject', str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(self.service, 'projects.toml')))
        self.assertFalse(os.path.exists(os.path.join(self.service, 'projects', 'MyProject')))

    def test_add_project_refuses_a_text_the_publisher_would_refuse(self):
        with self.assertRaises(SystemExit):
            config.add_project('', 'p', 'o/r', 7, branch='a..b')

    def test_the_output_prints_no_secret(self):
        self.assertNotIn('PEM', self.run_main() + 't')

    def test_an_old_config_for_another_repository_or_without_one_evidence_source_is_refused(self):
        for body in (dict(OLD, repository='a/b'), {k: v for k, v in OLD.items() if k != 'dropbox_local_path'},
                     dict(OLD, dropbox_read_token='d'), {k: v for k, v in OLD.items() if k != 'review_public_key'}):
            self.write_old(body)
            with self.assertRaises(SystemExit):
                self.run_main()


if __name__ == '__main__':
    unittest.main()
