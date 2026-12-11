"""admission_onboard.py and publisher_install.rebind on temporary folders: the profile is a stand-in over a temporary
repository, the service home, the project home and the unit folder are temporary, and publisher_config.main and
systemctl are passed in, so nothing real is read, written or reached."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import tomllib
import types
import unittest

import admission_onboard as onboard
import publisher_config
import publisher_install

COMMIT = 'a' * 40
POLICY = b'{"evidence_type": "t"}\n'
HOME_CONFIG = {'repository': 'o/r', 'repository_id': 7, 'review_key': '11' * 32, 'execution_key': '22' * 32}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home, self.service, self.units = (os.path.join(self.tmp, n) for n in ('home', 'service', 'units'))
        self.root = os.path.join(self.tmp, 'evidence')
        for folder in (self.home, self.root, os.path.join(self.service, 'projects', 'other')):
            os.makedirs(folder)
        os.chmod(self.root, 0o700)
        self.dump(os.path.join(self.home, 'config.json'), HOME_CONFIG)
        self.dump(os.path.join(self.service, 'projects', 'other', 'config.json'), {'github_read_token': 'tok'})
        with open(os.path.join(self.service, 'service.toml'), 'w') as handle:
            handle.write('release = "v1"\ncommit = "%s"\n' % COMMIT)
        self.fact = {'name': 'p', 'slug': 'o/r', 'branch': 'main', 'root': self.root, 'policy': POLICY, 'home': self.home}
        self.args = types.SimpleNamespace(token_from='other', service=self.service, app_home=self.tmp, unit_dir=self.units)
        self.calls = []

    @staticmethod
    def dump(path, value):
        with open(path, 'w') as handle:
            json.dump(value, handle)

    def configure(self, project, slug, old_path, service, home, branch):
        """publisher_config.main's stand-in: records its call and writes the project's config as it would."""
        with open(old_path) as handle:
            old = json.load(handle)
        self.calls.append((project, slug, branch, old))
        os.makedirs(os.path.join(service, 'projects', project))
        self.dump(os.path.join(service, 'projects', project, 'config.json'), old)

    def run_onboard(self):
        out = io.StringIO()
        code = onboard.onboard(self.fact, self.args, out=out, configure=self.configure, systemctl=lambda *a: 0)
        return code, out.getvalue()

    def read(self, *names):
        with open(os.path.join(*names)) as handle:
            return handle.read()


class Onboard(Fixture):
    def test_the_config_carries_the_home_keys_the_copied_token_and_the_evidence_root(self):
        self.run_onboard()
        self.assertEqual(self.calls[0], ('p', 'o/r', 'main', {
            'repository': 'o/r', 'repository_id': 7, 'github_read_token': 'tok', 'review_public_key': '11' * 32,
            'execution_public_key': '22' * 32, 'dropbox_local_path': self.root}))

    def test_the_unit_binds_the_new_evidence_root(self):
        self.run_onboard()
        self.assertIn('BindReadOnlyPaths=%s\n' % os.path.realpath(self.root), self.read(self.units, 'software-factory-publisher.service'))

    def test_the_policy_pin_is_the_sha256_of_the_policy_bytes(self):
        self.run_onboard()
        found = json.loads(self.read(self.service, 'projects', 'p', 'config.json'))
        self.assertEqual(found['policy_sha256'], hashlib.sha256(POLICY).hexdigest())

    def test_an_evidence_root_others_can_read_is_refused_before_anything_is_written(self):
        os.chmod(self.root, 0o755)
        with self.assertRaises(publisher_install.Refused):
            self.run_onboard()
        self.assertEqual(self.calls, [])

    def test_a_home_config_for_another_repository_is_refused(self):
        self.dump(os.path.join(self.home, 'config.json'), dict(HOME_CONFIG, repository='o/other'))
        with self.assertRaises(publisher_install.Refused):
            self.run_onboard()

    def test_a_missing_token_project_is_refused_with_only_the_error_type(self):
        self.args.token_from = 'absent'
        with self.assertRaises(publisher_install.Refused) as caught:
            self.run_onboard()
        self.assertEqual(str(caught.exception), 'a config is missing or lacks a field: FileNotFoundError')

    def test_no_pin_is_refused_before_anything_is_written(self):
        os.remove(os.path.join(self.service, 'service.toml'))
        with self.assertRaises(publisher_install.Refused):
            self.run_onboard()
        self.assertEqual(self.calls, [])

    def test_the_real_config_step_writes_a_projects_toml_the_publisher_accepts(self):
        self.dump(os.path.join(self.tmp, 'app-credentials.json'), {'app_id': 5, 'slug': 'the-app'})
        os.makedirs(os.path.join(self.tmp, 'keys'))
        with open(os.path.join(self.tmp, 'keys', 'app.private-key.pem'), 'w') as handle:
            handle.write('PEM')
        real = lambda *a, **kw: publisher_config.main(*a, find=lambda *x: 99, **kw)
        onboard.onboard(self.fact, self.args, out=io.StringIO(), configure=real, systemctl=lambda *a: 0)
        with open(os.path.join(self.service, 'projects.toml'), 'rb') as handle:
            table = tomllib.load(handle)['project'][0]
        self.assertEqual((table['name'], table['branch'], table['mode']), ('p', 'main', 'shadow'))


class Rebind(Fixture):
    def test_no_pin_is_refused(self):
        os.remove(os.path.join(self.service, 'service.toml'))
        with self.assertRaises(publisher_install.Refused):
            publisher_install.rebind(self.service, self.units, out=io.StringIO())

    def test_a_failed_restart_is_refused(self):
        with self.assertRaises(publisher_install.Refused):
            publisher_install.rebind(self.service, self.units, out=io.StringIO(), systemctl=lambda *a: 1)


class Facts(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.env = env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        for args in (('init', '-q'), ('config', 'user.name', 'F'), ('config', 'user.email', 'f@example.invalid')):
            subprocess.run(['git', *args], cwd=self.tmp, check=True, env=env)
        with open(os.path.join(self.tmp, 'policy.json'), 'wb') as handle:
            handle.write(POLICY)
        subprocess.run(['git', 'add', '-A'], cwd=self.tmp, check=True, env=env)
        subprocess.run(['git', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'p'], cwd=self.tmp, check=True, env=env)
        commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=self.tmp, capture_output=True, text=True).stdout.strip()
        with open(os.path.join(self.tmp, 'policy.json'), 'wb') as handle:  # a later commit holds other bytes
            handle.write(b'{"evidence_type": "later"}\n')
        subprocess.run(['git', '-c', 'commit.gpgsign=false', 'commit', '-qam', 'q'], cwd=self.tmp, check=True, env=env)
        self.loaded = types.SimpleNamespace(commit=commit, common=self.tmp, home='/h', values={
            'name': 'p', 'admission': {'policy': 'policy.json'}, 'evidence': {'root': '~/ev'},
            'repository': {'slug': 'o/r', 'integration_branch': 'main'}})

    def test_the_policy_is_read_at_the_profile_commit(self):
        self.assertEqual(onboard.facts(self.loaded)['policy'], POLICY)

    def test_a_policy_file_missing_at_the_commit_is_refused(self):
        self.loaded.values['admission']['policy'] = 'absent.json'
        with self.assertRaises(publisher_install.Refused):
            onboard.facts(self.loaded)

    def test_a_symlinked_policy_is_refused(self):
        os.remove(os.path.join(self.tmp, 'policy.json'))
        os.symlink('elsewhere.json', os.path.join(self.tmp, 'policy.json'))
        subprocess.run(['git', 'add', '-A'], cwd=self.tmp, check=True, env=self.env)
        subprocess.run(['git', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'l'], cwd=self.tmp, check=True, env=self.env)
        self.loaded.commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=self.tmp, capture_output=True, text=True).stdout.strip()
        with self.assertRaises(publisher_install.Refused):
            onboard.facts(self.loaded)

    def test_a_name_the_publisher_would_refuse_is_refused(self):
        self.loaded.values['name'] = 'my_project'
        with self.assertRaises(publisher_install.Refused):
            onboard.facts(self.loaded)

    def test_a_branch_the_publisher_would_refuse_is_refused(self):
        self.loaded.values['repository']['integration_branch'] = 'release+1'
        with self.assertRaises(publisher_install.Refused):
            onboard.facts(self.loaded)

    def test_no_policy_in_the_profile_is_refused(self):
        self.loaded.values['admission']['policy'] = ''
        with self.assertRaises(publisher_install.Refused):
            onboard.facts(self.loaded)


class Usage(unittest.TestCase):
    def test_a_token_project_that_is_not_a_name_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            onboard.main(['--worktree', '.', '--token-from', '../x'])
        self.assertEqual(caught.exception.code, 2)

    def test_projects_toml_names_the_integration_branch(self):
        self.assertIn('branch = "main"', publisher_config.add_project('', 'p', 'o/r', 7, 'main'))


if __name__ == '__main__':
    unittest.main()
