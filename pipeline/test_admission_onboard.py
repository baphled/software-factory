"""admission_onboard.py and publisher_install.rebind on temporary folders: the profile is a stand-in over a temporary
repository, the service home, the project home and the unit folder are temporary, and publisher_config.main and
systemctl are passed in, so nothing real is read, written or reached."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import types
import unittest
import unittest.mock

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

    def test_the_config_carries_the_profiles_hook_cache_when_it_names_one(self):
        self.fact['gate_cache'] = os.path.join(self.root, 'hooks')
        self.run_onboard()
        self.assertEqual(self.calls[0][3].get('gate_cache'), self.fact['gate_cache'])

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

    def test_onboarding_while_an_install_holds_the_lock_is_refused_and_writes_nothing(self):
        with publisher_install.lock(self.service), self.assertRaises(publisher_install.Refused):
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


VALUES = {'name': 'p', 'repository': {'slug': 'o/r', 'integration_branch': 'main'}, 'services': {'publisher': 'software-factory-publisher.service'},
          'admission': {'policy': 'policy.json'}, 'records': {}, 'evidence': {'read_roots': ['/p/Metadata'], 'tree': 'p', 'attempts': 'Metadata/attempts', 'ref_prefix': 'local:/p'},
          'checks': {'required': ['Test'], 'admission_context': 'p/admission', 'admission_result': 'Result',
                     'admission_bot_logins': ['bot[bot]'], 'commit_policy': ''}}
PROTECTION = '/repos/o/r/branches/main/protection/required_status_checks'
SHADOW = 'p/admission-shadow'


class FakeGh:
    """`gh api` stand-in: GET answers from `routes` (path to JSON, or None for a failure); a PATCH is recorded."""

    def __init__(self, protection=None, workflow='name: Result\n'):
        self.protection = {'strict': True, 'contexts': ['Test'], 'checks': [{'context': 'Test', 'app_id': 15368}]} \
            if protection is None else protection
        self.statuses = [{'context': SHADOW, 'state': 'success', 'creator': {'login': 'bot[bot]'}}]
        self.workflow, self.patches, self.paths = workflow, [], []

    def __call__(self, path, method='GET', body=None, raw=False):
        self.paths.append(path)
        if method == 'PATCH':
            self.patches.append((path, body))
            self.protection = dict(self.protection, checks=body['checks'])
            return 0, '{}'
        if path.endswith('required_status_checks'):
            return 0, json.dumps(self.protection)
        if '/contents/.github/workflows?' in path:
            return 0, json.dumps([{'name': 'ci.yml', 'path': '.github/workflows/ci.yml', 'type': 'file'}])
        if '/contents/' in path:
            return 0, self.workflow
        if '/pulls' in path:
            return 0, json.dumps([{'head': {'sha': 'b' * 40}}])
        if '/statuses' in path:
            return 0, json.dumps(self.statuses)
        return 1, ''


class Check(unittest.TestCase):
    def run_check(self, gh=None, values=None, health=(0, 'up'), rules=lambda: None):
        out = io.StringIO()

        def load_rules():
            return rules()
        code = onboard.check(values or VALUES, gh or FakeGh(), lambda unit, slug: health, load_rules, out=out)
        return code, out.getvalue()

    def gaps(self, **kw):
        return [line for line in self.run_check(**kw)[1].splitlines() if not line.startswith('ok ')]

    def test_a_project_with_nothing_missing_exits_0_with_only_ok_lines(self):
        gh = FakeGh({'strict': True, 'contexts': [], 'checks': [{'context': c, 'app_id': 1} for c in ('Test', 'p/admission', 'Result')]})
        code, text = self.run_check(gh=gh)
        self.assertEqual((code, [l for l in text.splitlines() if not l.startswith('ok ')]), (0, []))

    def test_each_gap_is_one_line_and_exits_1(self):
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(len([l for l in text.splitlines() if l.startswith('OWNER ')]), 1)

    def test_missing_protection_contexts_are_named_with_the_owner_command(self):
        line = [l for l in self.gaps() if l.startswith('OWNER protection')][0]
        self.assertIn('p/admission, Result', line)
        self.assertIn('--require --go', line)

    def test_a_profile_without_bot_logins_is_missing(self):
        values = json.loads(json.dumps(VALUES))
        values['checks']['admission_bot_logins'] = []
        self.assertTrue(any(l.startswith('missing profile') and 'admission_bot_logins' in l for l in self.gaps(values=values)))

    def test_a_profile_without_read_roots_is_missing_because_the_publisher_scans_nothing_without_them(self):
        values = json.loads(json.dumps(VALUES))
        values['evidence']['read_roots'] = []
        self.assertTrue(any(l.startswith('missing profile') and 'evidence.read_roots' in l for l in self.gaps(values=values)))

    def test_a_reference_the_read_roots_do_not_cover_is_missing(self):
        for key, value in (('ref_prefix', 'local:/other'), ('read_roots', ['/p/Dev']), ('ref_prefix', 'nocolon')):
            with self.subTest(key=key, value=value):
                values = json.loads(json.dumps(VALUES))
                values['evidence'][key] = value
                self.assertTrue(any(l.startswith('missing profile') and 'outside evidence.read_roots' in l
                                    for l in self.gaps(values=values)))

    def test_a_reference_under_a_read_root_is_not_reported(self):
        self.assertFalse(any('outside evidence.read_roots' in l for l in self.gaps()))

    def test_a_policy_the_rules_refuse_is_missing(self):
        def refuse():
            raise publisher_install.Refused('no evidence_type')
        self.assertTrue(any(l.startswith('missing policy') for l in self.gaps(rules=refuse)))

    def test_a_workflow_without_the_result_job_is_missing(self):
        self.assertTrue(any(l.startswith('missing workflow') for l in self.gaps(gh=FakeGh(workflow='name: Other\n'))))

    def test_no_publisher_unit_in_the_profile_is_missing(self):
        values = json.loads(json.dumps(VALUES))
        values['services']['publisher'] = ''
        self.assertTrue(any(l.startswith('missing publisher unit') for l in self.gaps(values=values)))

    def test_a_publisher_unit_that_is_not_the_factory_publisher_is_missing(self):
        values = json.loads(json.dumps(VALUES))
        values['services']['publisher'] = 'old-admission.service'
        gaps = self.gaps(values=values)
        self.assertTrue(any(l.startswith('missing publisher unit') and 'software-factory-publisher.service' in l for l in gaps))
        self.assertFalse(any('health' in l for l in gaps))

    def test_a_down_publisher_is_an_owner_gap_with_the_onboarding_command(self):
        line = [l for l in self.gaps(health=(3, 'down')) if 'health' in l][0]
        self.assertTrue(line.startswith('OWNER health') and '--go' in line)

    def test_the_owner_commands_carry_the_real_worktree_and_project(self):
        out = io.StringIO()
        onboard.check(VALUES, FakeGh(), lambda unit, slug: (3, 'down'), lambda: None, out=out, worktree='/w/my tree')
        lines = [l for l in out.getvalue().splitlines() if l.startswith('OWNER ')]
        self.assertEqual([l.split('run ')[1] for l in lines], [
            "python3 pipeline/admission_onboard.py --worktree '/w/my tree' --token-from p --go",
            "python3 pipeline/admission_onboard.py --worktree '/w/my tree' --require --go"])

    def test_check_only_reads_through_gh_and_never_writes(self):
        gh = FakeGh()
        self.run_check(gh=gh)
        self.assertEqual(gh.patches, [])


class Health(unittest.TestCase):
    def test_a_working_folder_systemd_marks_with_a_bang_is_still_a_folder(self):
        folder = tempfile.mkdtemp()
        shows = {'ExecStart': '{ path=/bin/true ; argv[]=/bin/true }', 'WorkingDirectory': '!' + folder}
        seen = []

        def run(argv, **kw):
            seen.append(kw.get('cwd'))
            return types.SimpleNamespace(stdout=shows.get(argv[-2], 'up'), returncode=0)
        with unittest.mock.patch.object(onboard.subprocess, 'run', run):
            self.assertEqual(onboard.real_health('u.service', 'o/r')[0], 0)
        self.assertEqual(seen[-1], folder)

    def test_an_unrunnable_interpreter_is_a_gap_not_a_traceback(self):
        def run(argv, **kw):
            if argv[0] == 'systemctl':
                return types.SimpleNamespace(stdout='{ path=/nonexistent/py ; }' if argv[-2] == 'ExecStart' else '/tmp', returncode=0)
            raise FileNotFoundError(2, 'No such file', argv[0])
        with unittest.mock.patch.object(onboard.subprocess, 'run', run):
            self.assertEqual(onboard.real_health('u.service', 'o/r')[0], 1)


class RulesLoad(unittest.TestCase):
    """The commit policy is read from the project's repository (its common dir), not the directory the tool runs in."""
    def test_the_commit_policy_is_read_from_the_projects_repository_at_the_profile_commit(self):
        repo = tempfile.mkdtemp()
        for args in (['init', '-q', repo], ['-C', repo, 'config', 'user.name', 't'], ['-C', repo, 'config', 'user.email', 't@t'],
                     ['-C', repo, 'config', 'commit.gpgsign', 'false']):
            subprocess.run(['git', *args], check=True, capture_output=True)
        with open(os.path.join(repo, 'c.json'), 'w') as handle:
            json.dump({'rules': {}}, handle)
        with open(os.path.join(repo, 'policy.json'), 'w') as handle:
            handle.write('{"evidence_type": "t"}')
        subprocess.run(['git', '-C', repo, 'add', '-A'], check=True)
        subprocess.run(['git', '-C', repo, 'commit', '-qm', 'x'], check=True, capture_output=True)
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        values = json.loads(json.dumps(VALUES))
        values['checks']['commit_policy'] = 'c.json'
        values['records'] = {'signature_domain': 'd', 'delivery_type': 'x', 'activation_type': 'y'}
        loaded = types.SimpleNamespace(values=values, common=os.path.join(repo, '.git'), commit=sha, path='factory.toml')
        with unittest.mock.patch.object(onboard.profile, 'thaw', lambda v: v), \
                unittest.mock.patch('runner.admission.reconcile.gate.Rules.from_values', lambda *a: None):
            onboard.rules_load(loaded)  # cwd is not the repository
            values['checks']['commit_policy'] = 'gone.json'
            with self.assertRaises(publisher_install.Refused):
                onboard.rules_load(loaded)


class Live(Fixture):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.service, 'projects.toml'), 'w') as handle:
            handle.write('[[project]]\nname = "other"\nrepository = "o/other"\nrepository_id = 8\nbranch = "next"\nmode = "live"\n\n'
                         '[[project]]\nname = "p"\nrepository = "o/r"\nrepository_id = 7\nbranch = "next"\nmode = "shadow"\n')
        self.restarts = []

    def test_a_mode_the_publisher_would_refuse_is_refused_naming_the_field_and_nothing_is_written(self):
        with open(os.path.join(self.service, 'projects.toml')) as handle:
            before = handle.read()
        with self.assertRaises(publisher_install.Refused) as caught:
            onboard.set_mode(before, 'o/r', 'on')
        self.assertTrue(str(caught.exception).endswith(': mode'))

    def test_going_live_over_a_file_the_publisher_would_refuse_writes_nothing(self):
        path = os.path.join(self.service, 'projects.toml')
        with open(path, 'a') as handle:
            handle.write('\n[[project]]\nname = "Bad"\nrepository = "o/b"\nrepository_id = 9\nbranch = "next"\nmode = "off"\n')
        with open(path) as handle:
            before = handle.read()
        with self.assertRaises(publisher_install.Refused):
            self.go_live(FakeGh())
        with open(path) as handle:
            self.assertEqual(handle.read(), before)

    def go_live(self, gh):
        out = io.StringIO()
        code = onboard.go_live(VALUES, self.args, gh, out=out, systemctl=lambda *a: self.restarts.append(a) or 0)
        return code, out.getvalue()

    def mode(self, name):
        with open(os.path.join(self.service, 'projects.toml'), 'rb') as handle:
            return {t['name']: t['mode'] for t in tomllib.load(handle)['project']}[name]

    def test_a_seen_shadow_status_from_the_bot_sets_only_this_project_live_and_restarts(self):
        self.go_live(FakeGh())
        self.assertEqual((self.mode('p'), self.mode('other'), len(self.restarts)), ('live', 'live', 1))

    def test_no_shadow_status_is_refused_and_changes_nothing(self):
        gh = FakeGh()
        gh.statuses = []
        with self.assertRaises(publisher_install.Refused):
            self.go_live(gh)
        self.assertEqual((self.mode('p'), self.restarts), ('shadow', []))

    def test_a_shadow_status_from_another_login_is_refused(self):
        gh = FakeGh()
        gh.statuses[0]['creator']['login'] = 'someone'
        with self.assertRaises(publisher_install.Refused):
            self.go_live(gh)

    def test_an_unlisted_project_is_refused(self):
        absent = dict(VALUES, repository={'slug': 'o/absent', 'integration_branch': 'main'})
        with self.assertRaises(publisher_install.Refused):
            onboard.go_live(absent, self.args, FakeGh(), out=io.StringIO(), systemctl=lambda *a: 0)

    def test_the_table_is_found_by_repository_when_the_profile_name_differs(self):
        onboard.go_live(dict(VALUES, name='Project'), self.args, FakeGh(), out=io.StringIO(), systemctl=lambda *a: 0)
        self.assertEqual((self.mode('p'), self.mode('other')), ('live', 'live'))

    def test_a_shadow_status_from_the_configs_bot_login_counts_when_the_profile_names_the_old_bot(self):
        os.makedirs(os.path.join(self.service, 'projects', 'p'), exist_ok=True)
        self.dump(os.path.join(self.service, 'projects', 'p', 'config.json'), {'bot_login': 'new[bot]'})
        gh = FakeGh()
        gh.statuses[0]['creator']['login'] = 'new[bot]'
        onboard.go_live(VALUES, self.args, gh, out=io.StringIO(), systemctl=lambda *a: 0)
        self.assertEqual(self.mode('p'), 'live')

    def test_a_project_already_live_is_left_alone_without_a_restart(self):
        self.go_live(FakeGh())
        self.restarts.clear()
        self.go_live(FakeGh())
        self.assertEqual(self.restarts, [])


class Require(Fixture):
    def setUp(self):
        super().setUp()
        self.set_mode('live')

    def set_mode(self, mode):
        with open(os.path.join(self.service, 'projects.toml'), 'w') as handle:
            handle.write('[[project]]\nname = "p"\nrepository = "o/r"\nrepository_id = 7\nbranch = "next"\nmode = "%s"\n' % mode)

    def require(self, gh):
        out = io.StringIO()
        code = onboard.require(VALUES, self.args, gh, out=out)
        return code, out.getvalue()

    def test_the_patch_adds_exactly_the_missing_contexts_and_keeps_strict_and_app_ids(self):
        gh = FakeGh()
        self.require(gh)
        path, body = gh.patches[0]
        self.assertEqual((path, body), (PROTECTION, {'strict': True, 'checks': [
            {'context': 'Test', 'app_id': 15368}, {'context': 'p/admission', 'app_id': -1}, {'context': 'Result', 'app_id': -1}]}))

    def test_the_patch_body_carries_nothing_but_strict_and_checks(self):
        gh = FakeGh()
        self.require(gh)
        self.assertEqual(sorted(gh.patches[0][1]), ['checks', 'strict'])

    def test_a_context_only_protection_keeps_its_contexts_with_any_app(self):
        gh = FakeGh({'strict': False, 'contexts': ['Test', 'Extra'], 'checks': []})
        self.require(gh)
        self.assertEqual([c['context'] for c in gh.patches[0][1]['checks']], ['Test', 'Extra', 'p/admission', 'Result'])

    def test_it_prints_before_and_after(self):
        text = self.require(FakeGh())[1]
        self.assertTrue('before: Test' in text and 'after: Test, p/admission, Result' in text)

    def test_a_second_run_patches_nothing(self):
        gh = FakeGh()
        self.require(gh)
        self.require(gh)
        self.assertEqual(len(gh.patches), 1)

    def test_a_live_project_is_found_by_repository_when_the_profile_name_differs(self):
        gh = FakeGh()
        onboard.require(dict(VALUES, name='Project'), self.args, gh, out=io.StringIO())
        self.assertEqual(len(gh.patches), 1)

    def test_a_project_that_is_not_live_is_refused_before_any_request(self):
        self.set_mode('shadow')
        gh = FakeGh()
        with self.assertRaises(publisher_install.Refused):
            self.require(gh)
        self.assertEqual(gh.paths, [])

    def test_an_unreadable_protection_is_refused_without_a_patch(self):
        gh = FakeGh()
        gh.protection = None
        gh_get = gh.__call__
        failing = lambda path, method='GET', body=None, raw=False: (1, '') if method == 'GET' else gh_get(path, method, body)
        with self.assertRaises(publisher_install.Refused):
            self.require(failing)
        self.assertEqual(gh.patches, [])


class Modes(unittest.TestCase):
    def test_a_mode_without_a_token_project_needs_a_worktree_only(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            onboard.main(['--worktree', '.'])
        self.assertEqual(caught.exception.code, 2)

    def test_two_modes_at_once_are_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            onboard.main(['--worktree', '.', '--check', '--live'])
        self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
