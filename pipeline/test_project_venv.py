"""The project's virtualenv (job project-venv): the profile declares the Python packages a project's gates import, the
installer builds `<home>/venv` from that declaration with hashes, every gate runs with that venv first on PATH, and a
declared venv that is missing or no longer imports a package stops the run before any gate.

What the specs fix, with no network (pip runs with PIP_NO_INDEX and PIP_FIND_LINKS naming a folder holding a wheel the
test builds by hand, a stdlib-only fake package, so the real `pip install --require-hashes` runs and nothing is
injected into install.sh):
  - the `[python]` table: `requirements` (a plain relative path) and `imports` (module names) validate; an unsafe path or
    a bad module name is refused naming the key; the table is optional, and a profile without it exports empty values;
  - install.sh --project builds the venv, the declared package imports in it and not in the system python3, the record
    in the home names the requirements file's sha256, a second run changes nothing, a package that cannot be installed
    (no such distribution, or a hash that does not match) is a refusal naming the requirement, and the system python
    is never written;
  - gates.py puts `<home>/venv/bin` first on PATH in every phase, from a hook (--base), for a command, for a gate that
    sets its own PATH and for a trusted gate; a project with no `[python]` table is unaffected beyond that PATH entry;
  - a declared venv that is missing, or cannot import a declared module, stops `run` before any gate with the one line;
  - `new-project.sh --check DIR` reports a missing or stale venv as a gap and edits nothing.
"""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import profile
from test_gates import GatesTest, gate
from test_hook_ci_phases import BLANK, Stub, recorder, toml_gate
from test_trusted_base import Trusted

HERE = os.path.dirname(os.path.abspath(__file__))
PHASES = profile.PHASES
PROBE = ['python3', '-c', 'import fakepkg, sys; print(fakepkg.NAME, sys.prefix)']
ONE_LINE = 'software-factory: run install.sh --project '


def build_wheel(folder, name='fakepkg', version='1.0'):
    """A wheel of a package of one module, made by hand (a wheel is a zip); returns (file name, sha256)."""
    os.makedirs(folder, exist_ok=True)
    dist = '%s-%s.dist-info' % (name, version)
    files = {'%s.py' % name: 'NAME = %r\n' % name,
             dist + '/METADATA': 'Metadata-Version: 2.1\nName: %s\nVersion: %s\n' % (name, version),
             dist + '/WHEEL': 'Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n'}
    record = ''.join('%s,,\n' % path for path in files) + dist + '/RECORD,,\n'
    path = os.path.join(folder, '%s-%s-py3-none-any.whl' % (name, version))
    with zipfile.ZipFile(path, 'w') as archive:
        for entry, text in files.items():
            archive.writestr(entry, text)
        archive.writestr(dist + '/RECORD', record)
    with open(path, 'rb') as handle:
        return os.path.basename(path), hashlib.sha256(handle.read()).hexdigest()


def blank_text():
    with open(BLANK, encoding='utf-8') as handle:
        return handle.read()


def pinned(name, version, digest):
    return '%s==%s \\\n    --hash=sha256:%s\n' % (name, version, digest)


def make_venv(home, package=True):
    """<home>/venv as install.sh leaves it, without pip, holding the fake package when `package`."""
    venv = os.path.join(home, 'venv')
    subprocess.run([sys.executable, '-m', 'venv', '--without-pip', venv], check=True)
    if package:
        purelib = subprocess.run([os.path.join(venv, 'bin', 'python'), '-c',
                                  'import sysconfig; print(sysconfig.get_paths()["purelib"])'],
                                 capture_output=True, text=True, check=True).stdout.strip()
        with open(os.path.join(purelib, 'fakepkg.py'), 'w') as handle:
            handle.write("NAME = 'fakepkg'\n")
    return venv


class TableTest(unittest.TestCase):
    """The `[python]` table of the profile schema."""

    def check(self, table):
        import tomllib
        data = tomllib.loads(blank_text())
        data.pop('python', None)
        if table is not None:
            data['python'] = tomllib.loads(table)
        return profile.validate(data, profile.SCHEMA)

    def refused(self, table):
        with self.assertRaises(profile.Bad) as caught:
            self.check(table)
        return ' '.join(caught.exception.lines)

    def test_a_profile_without_the_table_has_empty_values_and_the_blank_profile_does_not_declare_one(self):
        self.assertEqual(self.check(None)['python'], {'requirements': '', 'imports': ()})
        self.assertNotIn('[python]', blank_text())  # an older loader refuses an unknown table

    def test_a_declared_requirements_path_and_imports_validate(self):
        got = self.check('requirements = "tools/requirements.txt"\nimports = ["cryptography", "yaml.parser"]\n')
        self.assertEqual(got['python'], {'requirements': 'tools/requirements.txt',
                                         'imports': ('cryptography', 'yaml.parser')})

    def test_an_unsafe_path_a_bad_module_name_or_an_unknown_key_is_refused_naming_the_key(self):
        for table, key in (('requirements = "../r.txt"\n', 'python.requirements'),
                           ('requirements = "/etc/r.txt"\n', 'python.requirements'),
                           ('requirements = ".git/r.txt"\n', 'python.requirements'),
                           ('requirements = 3\n', 'python.requirements'),
                           ('imports = ["a b"]\n', 'python.imports[0]'),
                           ('imports = ["os; import x"]\n', 'python.imports[0]'),
                           ('imports = [""]\n', 'python.imports[0]'),
                           ('imports = "yaml"\n', 'python.imports'),
                           ('packages = ["a==1"]\n', "unknown key 'python.packages'")):
            with self.subTest(table=table):
                self.assertIn(key, self.refused(table))

    def test_the_gates_see_the_declaration_in_the_run_json_and_the_shell_in_variables(self):
        import tomllib
        data = tomllib.loads(blank_text())
        data['python'] = {'requirements': 'r.txt', 'imports': ['fakepkg']}
        values = profile.freeze(profile.validate(data, profile.SCHEMA))
        stand_in = profile.Profile(home='/h', common='/c', root='/r', layout='bare', ref='x', remote='', branch='',
                                   path='factory.toml', commit='0' * 40, sha256='0' * 64, keys='/k', values=values)
        self.assertEqual(json.loads(profile.run_json(stand_in))['python'],
                         {'requirements': 'r.txt', 'imports': ['fakepkg']})
        lines = profile.assignments(stand_in)
        self.assertIn('FACTORY_PYTHON_REQUIREMENTS=r.txt', lines)
        self.assertIn('FACTORY_PYTHON_IMPORTS=(fakepkg)', lines)


class InstallTest(unittest.TestCase):
    """install.sh --project on a plain checkout whose pinned profile commit declares the fake package."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='venv-install.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.src = os.path.join(self.tmp, 'src')  # a plain repository of its own: not a linked worktree
        os.makedirs(self.src)
        for name in ('install.sh', 'profile.py', 'profile.sh'):
            shutil.copy(os.path.join(HERE, name), self.src)
        self.env = {'PATH': os.defpath + os.pathsep + os.path.dirname(shutil.which('git')), 'HOME': self.tmp,
                    'LC_ALL': 'C.UTF-8', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null',
                    'PIP_NO_INDEX': '1', 'PIP_FIND_LINKS': os.path.join(self.tmp, 'wheels'),
                    'PIP_DISABLE_PIP_VERSION_CHECK': '1'}
        self.git(self.src, 'init', '-q')
        self.project = os.path.join(self.tmp, 'proj')
        self.git(self.tmp, 'init', '-q', '-b', 'main', self.project)
        self.home = os.path.join(self.project, '.factory')
        _name, self.digest = build_wheel(os.path.join(self.tmp, 'wheels'))

    def git(self, cwd, *args):
        done = subprocess.run(['git', '-C', cwd, '-c', 'user.name=t', '-c', 'user.email=t@t',
                               '-c', 'commit.gpgsign=false', *args], env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def declare(self, requirements, imports=('fakepkg',), table=True):
        """Commit factory.toml (with the [python] table) and the requirements file; returns the commit id."""
        text = blank_text()
        if table:
            text += '\n[python]\nrequirements = "requirements.txt"\nimports = %s\n' % json.dumps(list(imports))
        for name, body in (('factory.toml', text), ('requirements.txt', requirements)):
            with open(os.path.join(self.project, name), 'w', encoding='utf-8') as handle:
                handle.write(body)
        self.git(self.project, 'add', 'factory.toml', 'requirements.txt')
        self.git(self.project, 'commit', '-q', '-m', 'profile')
        return self.git(self.project, 'rev-parse', 'HEAD')

    def install(self, commit):
        return subprocess.run(['bash', os.path.join(self.src, 'install.sh'), '--project', self.project,
                               '--profile-ref', commit], cwd=self.tmp, env=self.env, capture_output=True, text=True,
                              timeout=300)

    def in_venv(self, code):
        return subprocess.run([os.path.join(self.home, 'venv', 'bin', 'python'), '-I', '-c', code], env=self.env,
                              capture_output=True, text=True)

    def test_the_venv_is_built_from_the_declaration_and_imports_the_package_the_system_python_lacks(self):
        commit = self.declare(pinned('fakepkg', '1.0', self.digest))
        run = self.install(commit)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertIn('installed venv %s/venv (fakepkg==1.0)' % self.home, run.stdout)
        self.assertEqual(self.in_venv('import fakepkg; print(fakepkg.NAME)').stdout, 'fakepkg\n')
        system = subprocess.run([sys.executable, '-I', '-c', 'import fakepkg'], env=self.env, capture_output=True)
        self.assertNotEqual(system.returncode, 0, 'the system python must not hold the package')
        with open(os.path.join(self.home, 'venv-installed.txt')) as handle:
            record = handle.read().splitlines()
        self.assertEqual(record[0], 'requirements-sha256 ' + hashlib.sha256(
            pinned('fakepkg', '1.0', self.digest).encode()).hexdigest())
        self.assertIn('fakepkg==1.0', record)

    def test_a_second_install_changes_nothing(self):
        commit = self.declare(pinned('fakepkg', '1.0', self.digest))
        self.assertEqual(self.install(commit).returncode, 0)
        marks = {name: os.stat(os.path.join(self.home, name)).st_mtime_ns
                 for name in ('venv-installed.txt', 'venv/pyvenv.cfg', 'venv/bin/python')}
        again = self.install(commit)
        self.assertEqual((again.returncode, again.stderr), (0, ''))
        self.assertIn('ok        venv %s/venv' % self.home, again.stdout)
        self.assertNotIn('installed venv', again.stdout)
        self.assertEqual({name: os.stat(os.path.join(self.home, name)).st_mtime_ns for name in marks}, marks)

    def test_a_package_that_cannot_be_found_fails_naming_it_and_records_nothing(self):
        commit = self.declare(pinned('nosuchpkg', '9.9', '0' * 64), imports=())
        run = self.install(commit)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn('nosuchpkg==9.9', run.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, 'venv-installed.txt')))

    def test_a_hash_that_does_not_match_fails_naming_the_package(self):
        commit = self.declare(pinned('fakepkg', '1.0', 'f' * 64))
        run = self.install(commit)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn('fakepkg==1.0', run.stderr)
        self.assertIn('cannot install the Python packages', run.stderr)
        self.assertEqual(self.in_venv('import fakepkg').returncode, 1)

    def test_a_declared_module_the_installed_packages_do_not_provide_fails_naming_it(self):
        commit = self.declare(pinned('fakepkg', '1.0', self.digest), imports=('fakepkg', 'othermod'))
        run = self.install(commit)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn('cannot import othermod', run.stderr)

    def test_a_project_with_no_python_table_gets_a_venv_with_no_package_and_no_pip(self):
        commit = self.declare('', table=False)
        run = self.install(commit)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertIn('installed venv %s/venv (no packages)' % self.home, run.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, 'venv', 'bin', 'pip')))
        self.assertIn('ok        venv', self.install(commit).stdout)

    def test_a_profile_that_cannot_be_read_yet_leaves_a_bare_venv_and_says_so(self):
        run = self.install('refs/remotes/origin/next')  # new-project.sh installs before the push: no such ref
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertIn('skipped   venv packages: profile not read', run.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.home, 'venv', 'bin', 'python')))

    def test_declaring_a_package_later_adds_pip_to_the_bare_venv_and_installs_it(self):
        self.assertEqual(self.install(self.declare('', table=False)).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.home, 'venv', 'bin', 'pip')))
        second = self.declare(pinned('fakepkg', '1.0', self.digest))
        with open(os.path.join(self.home, 'source.toml'), 'w') as handle:
            handle.write('ref = "%s"\n' % second)
        run = self.install(second)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(self.in_venv('import fakepkg').returncode, 0)

    def test_a_changed_requirements_file_is_installed_on_the_next_run(self):
        first = self.declare(pinned('fakepkg', '1.0', self.digest))
        self.assertEqual(self.install(first).returncode, 0)
        _name, digest_two = build_wheel(os.path.join(self.tmp, 'wheels'), version='2.0')
        second = self.declare(pinned('fakepkg', '2.0', digest_two))
        # the source.toml names the first commit and is never overwritten: a new ref is the owner's edit
        with open(os.path.join(self.home, 'source.toml'), 'w') as handle:
            handle.write('ref = "%s"\n' % second)
        run = self.install(second)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertIn('installed venv', run.stdout)
        with open(os.path.join(self.home, 'venv-installed.txt')) as handle:
            self.assertIn('fakepkg==2.0', handle.read())


class PathTest(GatesTest):
    """gates.py run and command, with FACTORY_RUN_JSON (ship, precheck, scripts): the venv is first on PATH."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, 'home')
        os.makedirs(self.home)
        self.venv = make_venv(self.home)
        self.msg = os.path.join(self.tmp, 'MSG')
        with open(self.msg, 'w') as handle:
            handle.write('feat(x): y\n')
        self.git('init', '-q', '-b', 'trunk')
        self.profile_commit = self.commit_file('README', 'x\n')

    def commit_file(self, name, body):
        """Commit `name` in the gated repository; returns the new commit id (the profile commit a run is loaded from)."""
        with open(os.path.join(self.wt, name), 'w') as handle:
            handle.write(body)
        self.git('add', name)
        self.git('-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'c')
        return self.git('rev-parse', 'HEAD')

    def spec(self, gates=(), commands=None, python=None):
        found = {'gates': list(gates), 'commands': commands if commands is not None else {}}
        if python is not None:
            found['python'] = python
        return json.dumps(found)

    def phase(self, phase, item, python=None, env=None):
        extra = ['--msgfile', self.msg] if phase == 'commit-msg' else []
        return self.gates('run', '--phase', phase, '--worktree', self.wt, *extra,
                          spec=self.spec([item], python=python),
                          env=dict({'FACTORY_HOME': self.home, 'FACTORY_PROFILE_COMMIT': self.profile_commit},
                                   **(env or {})))

    def test_every_phase_runs_its_gate_with_the_venv_first_on_path(self):
        for phase in PHASES:
            with self.subTest(phase=phase):
                run = self.phase(phase, gate('probe', PROBE, phase=phase))
                header = '== probe\n' if phase == 'precheck' else ''
                self.assertEqual((run.returncode, run.stdout), (0, header + 'fakepkg %s\n' % self.venv), run.stderr)

    def test_a_command_runs_with_the_venv_first_on_path(self):
        spec = self.spec(commands={'merge': {'argv': PROBE, 'output': 'full', 'filter': '', 'strip_colour': False,
                                             'log': '', 'on_timeout': '', 'on_error': ''}})
        run = self.gates('command', 'merge', '--worktree', self.wt, spec=spec, env={'FACTORY_HOME': self.home})
        self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)

    def test_a_gate_that_sets_its_own_path_still_gets_the_venv_first(self):
        item = gate('probe', PROBE, env={'PATH': '/usr/bin:/bin'})
        run = self.phase('pre-push', item)
        self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)

    def test_without_a_venv_the_path_is_as_given(self):
        shutil.rmtree(self.venv)
        item = gate('path', ['sh', '-c', 'echo "$PATH"'])
        run = self.phase('pre-push', item)
        self.assertEqual((run.returncode, run.stdout), (0, os.defpath + '\n'), run.stderr)

    def test_no_python_table_is_unaffected_whether_the_run_json_names_none_or_empty_values(self):
        for python in (None, {'requirements': '', 'imports': []}):
            with self.subTest(python=python):
                run = self.phase('pre-push', gate('probe', PROBE), python=python)
                self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)
        shutil.rmtree(self.venv)  # no venv, no table: not a word about it, the gate simply runs
        run = self.phase('pre-push', gate('ok', ['true']), python=None)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, '', ''))

    def test_a_declared_package_that_imports_lets_the_run_go_on(self):
        self.record(self.requirements())
        run = self.phase('pre-push', gate('probe', PROBE), python={'requirements': 'r.txt', 'imports': ['fakepkg']})
        self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)

    def test_a_missing_venv_stops_before_any_gate_with_the_one_line(self):
        shutil.rmtree(self.venv)
        marker = os.path.join(self.tmp, 'ran')
        item = gate('first', ['touch', marker])
        run = self.phase('pre-push', item, python={'requirements': 'r.txt', 'imports': ['fakepkg']})
        self.assertEqual((run.returncode, os.path.exists(marker), run.stdout), (4, False, ''))
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        self.assertTrue(run.stderr.startswith(ONE_LINE + self.tmp), run.stderr)  # the project: the home's parent

    def test_a_declared_import_that_no_longer_works_stops_before_any_gate_naming_it(self):
        os.remove(os.path.join(subprocess.run([os.path.join(self.venv, 'bin', 'python'), '-c',
                                               'import sysconfig; print(sysconfig.get_paths()["purelib"])'],
                                              capture_output=True, text=True).stdout.strip(), 'fakepkg.py'))
        marker = os.path.join(self.tmp, 'ran')
        run = self.phase('precheck', gate('first', ['touch', marker], phase='precheck'),
                         python={'requirements': '', 'imports': ['fakepkg']})
        self.assertEqual((run.returncode, os.path.exists(marker), run.stdout), (4, False, ''))
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        self.assertTrue(run.stderr.startswith(ONE_LINE), run.stderr)
        self.assertIn('fakepkg', run.stderr)

    def requirements(self, body='fakepkg==1.0\n'):
        """The project's requirements file as committed at the profile commit (a new base); returns its sha256."""
        self.profile_commit = self.commit_file('r.txt', body)
        return hashlib.sha256(body.encode()).hexdigest()

    def test_a_requirements_edit_in_the_worktree_only_still_runs_the_gates_with_the_base_venv(self):
        self.record(self.requirements())
        with open(os.path.join(self.wt, 'r.txt'), 'w') as handle:  # the change under review bumps a pin, uncommitted
            handle.write('fakepkg==2.0\n')
        run = self.phase('pre-push', gate('probe', PROBE), python={'requirements': 'r.txt', 'imports': []})
        self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)

    def test_a_new_base_requirements_blob_stops_until_the_venv_is_rebuilt_then_runs(self):
        self.record(self.requirements())
        new = self.requirements('fakepkg==2.0\n')  # the base moved: its blob is another file
        marker = os.path.join(self.tmp, 'ran')
        python = {'requirements': 'r.txt', 'imports': []}
        self.stopped(self.phase('pre-push', gate('first', ['touch', marker]), python=python), marker)
        self.record(new)  # install.sh ran at the new base and recorded that blob's sha
        run = self.phase('pre-push', gate('probe', PROBE), python=python)
        self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)

    def record(self, sha):
        with open(os.path.join(self.home, 'venv-installed.txt'), 'w') as handle:
            handle.write('requirements-sha256 %s\nfakepkg==1.0\n' % sha)

    def stopped(self, run, marker):
        self.assertEqual((run.returncode, os.path.exists(marker), run.stdout), (4, False, ''), run.stderr)
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        self.assertIn('venv not built from the current requirements', run.stderr)

    def test_requirements_without_imports_on_a_bare_venv_stops_before_any_gate(self):
        self.requirements()  # no record: the venv was never built from it
        marker = os.path.join(self.tmp, 'ran')
        run = self.phase('pre-push', gate('first', ['touch', marker]), python={'requirements': 'r.txt', 'imports': []})
        self.stopped(run, marker)

    def test_requirements_changed_after_the_install_stop_before_any_gate(self):
        self.record(self.requirements())
        self.requirements('fakepkg==2.0\n')
        marker = os.path.join(self.tmp, 'ran')
        run = self.phase('pre-push', gate('first', ['touch', marker]),
                         python={'requirements': 'r.txt', 'imports': ['fakepkg']})
        self.stopped(run, marker)

    def test_a_missing_requirements_file_stops_before_any_gate(self):
        self.record('0' * 64)
        marker = os.path.join(self.tmp, 'ran')
        run = self.phase('pre-push', gate('first', ['touch', marker]), python={'requirements': 'r.txt', 'imports': []})
        self.stopped(run, marker)

    def test_requirements_matching_the_install_let_the_gates_run(self):
        self.record(self.requirements())
        run = self.phase('pre-push', gate('probe', PROBE), python={'requirements': 'r.txt', 'imports': []})
        self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % self.venv), run.stderr)

    def test_the_line_names_the_ref_from_source_toml_and_runs_as_typed(self):
        ref = 'a' * 40
        with open(os.path.join(self.home, 'source.toml'), 'w') as handle:
            handle.write('ref = "%s"\n' % ref)
        shutil.rmtree(self.venv)
        run = self.phase('pre-push', gate('first', ['true']), python={'requirements': 'r.txt', 'imports': []})
        line = run.stderr.strip()
        self.assertEqual(run.returncode, 4)
        self.assertIn(' --profile-ref %s ' % ref, line)
        words = shlex.split(line[len('software-factory: run '):line.index(' (')])
        self.assertEqual(words[0], 'install.sh')
        src = os.path.join(self.tmp, 'src')
        os.makedirs(src)
        for name in ('install.sh', 'profile.py', 'profile.sh'):
            shutil.copy(os.path.join(HERE, name), src)
        done = subprocess.run(['bash', os.path.join(src, 'install.sh'), *words[1:]], cwd=self.tmp, capture_output=True,
                              text=True, env=dict(os.environ, PIPELINE_DIR=src), timeout=120)
        self.assertNotEqual(done.returncode, 2, done.stderr)
        self.assertNotIn('usage', done.stderr)

    def test_without_source_toml_the_line_says_so_and_prints_the_usage_form(self):
        shutil.rmtree(self.venv)
        run = self.phase('pre-push', gate('first', ['true']), python={'requirements': 'r.txt', 'imports': []})
        self.assertEqual(run.returncode, 4)
        self.assertIn('--profile-ref <ref>', run.stderr)
        self.assertIn('source.toml', run.stderr)
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)

    def test_a_project_directory_from_the_environment_is_named_in_the_line(self):
        shutil.rmtree(self.venv)
        run = self.phase('pre-push', gate('first', ['true']), python={'requirements': 'r.txt', 'imports': []},
                         env={'FACTORY_PROJECT_ROOT': '/work/proj.git'})
        self.assertEqual(run.returncode, 4)
        self.assertTrue(run.stderr.startswith(ONE_LINE + '/work/proj.git'), run.stderr)


class HookTest(Stub):
    """gates.py run --base (a git hook or a CI job): the profile and its [python] table come from the commit."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, 'home')
        os.makedirs(self.home)
        self.env['FACTORY_HOME'] = self.home
        self.probe = toml_gate('probe', PROBE, 'pre-push') + toml_gate('ci', PROBE, 'ci')

    def base(self, python='[python]\nimports = ["fakepkg"]\n'):
        return self.commit('chore(config): profile', self.profile(self.probe, python))

    def test_the_hook_phases_see_the_venv_first_on_path(self):
        make_venv(self.home)
        base = self.base()
        for phase in ('pre-push', 'ci'):
            with self.subTest(phase=phase):
                run = self.run_gates('--phase', phase, '--base', base)
                self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % os.path.join(self.home, 'venv')),
                                 run.stderr)

    def test_a_hook_with_no_venv_stops_before_any_gate_and_runs_nothing(self):
        base = self.base()
        run = self.run_gates('--phase', 'pre-push', '--base', base)
        self.assertEqual((run.returncode, self.logged(), run.stdout), (4, [], ''))
        self.assertEqual(len(run.stderr.splitlines()), 1, run.stderr)
        self.assertTrue(run.stderr.startswith(ONE_LINE + self.tmp), run.stderr)

    def test_a_hook_whose_venv_lacks_the_declared_module_stops_before_any_gate(self):
        make_venv(self.home, package=False)
        run = self.run_gates('--phase', 'pre-push', '--base', self.base())
        self.assertEqual((run.returncode, self.logged(), run.stdout), (4, [], ''))
        self.assertTrue(run.stderr.startswith(ONE_LINE), run.stderr)
        self.assertIn('fakepkg', run.stderr)

    def test_a_hook_compares_the_record_with_the_base_blob_not_the_worktree_file(self):
        make_venv(self.home)
        for name, body in (('r.txt', 'fakepkg==1.0\n'),):
            with open(os.path.join(self.wt, name), 'w') as handle:
                handle.write(body)
        base = self.base('[python]\nrequirements = "r.txt"\nimports = ["fakepkg"]\n')
        with open(os.path.join(self.home, 'venv-installed.txt'), 'w') as handle:
            handle.write('requirements-sha256 %s\n' % hashlib.sha256(b'fakepkg==1.0\n').hexdigest())
        with open(os.path.join(self.wt, 'r.txt'), 'w') as handle:  # a pin bump in the worktree only
            handle.write('fakepkg==2.0\n')
        self.assertEqual(self.run_gates('--phase', 'pre-push', '--base', base).returncode, 0)

    def test_a_profile_with_no_python_table_is_unaffected_with_or_without_a_venv(self):
        base = self.commit('chore(config): profile', self.profile(recorder('rec', 'pre-push')))
        run = self.run_gates('--phase', 'pre-push', '--base', base)
        self.assertEqual((run.returncode, self.logged(), run.stderr), (0, ['rec'], ''))
        make_venv(self.home)
        self.assertEqual(self.run_gates('--phase', 'pre-push', '--base', base).returncode, 0)


class TrustedGateTest(Trusted):
    """A trusted gate's private environment gets the same PATH entry."""

    def test_a_trusted_gate_sees_the_venv_first_on_path_even_with_a_path_of_its_own(self):
        home = os.path.join(self.tmp, 'home')
        os.makedirs(home)
        venv = make_venv(home)
        self.env['FACTORY_HOME'] = home
        checker = 'import fakepkg, sys\nprint(fakepkg.NAME, sys.prefix)\n'
        self.write('check.py', checker)
        self.write('candidate.txt', 'base\n')
        for own_path in ('', '[gates.env]\nPATH = "/usr/bin:/bin"\n'):
            with self.subTest(own_path=own_path):
                gate_text = self.gate(argv=['python3', 'check.py']) + own_path
                base = self.commit('chore(config): base', self.profile(gate_text, '[python]\nimports = ["fakepkg"]\n'))
                run = self.run_base(base=base)
                self.assertEqual((run.returncode, run.stdout), (0, 'fakepkg %s\n' % venv), run.stderr)


class CheckTest(unittest.TestCase):
    """new-project.sh --check DIR: the venv gaps."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='venv-check.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ('FACTORY_HOME', 'FACTORY_PROJECT_ROOT', 'FACTORY_COMMON_DIR')}
        self.env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null',
                        GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
        store = os.path.join(self.tmp, 'store')
        os.mkdir(store)
        run = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'new_project.py'), 'demo', '--root', self.tmp,
                              '--owner', 'acme', '--evidence-root', store], env=self.env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.bare = os.path.join(self.tmp, 'demo.git')
        self.home = os.path.join(self.bare, '.factory')

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.bare, env=self.env, capture_output=True, text=True,
                              check=True).stdout.strip()

    def make_home(self, extra=''):
        """A home whose source.toml pins the commit of `next` plus `extra` appended to its factory.toml."""
        os.makedirs(self.home, mode=0o700)
        os.chmod(self.home, 0o700)
        with open(os.path.join(self.home, '.gitignore'), 'w') as handle:
            handle.write('*\n')
        worktree = os.path.join(self.bare, 'next')
        if extra:
            with open(os.path.join(worktree, 'factory.toml'), 'a') as handle:
                handle.write(extra)
            self.git('commit', '-q', '-a', '-m', 'declare', cwd=worktree)
        with open(os.path.join(self.home, 'source.toml'), 'w') as handle:
            handle.write('ref = "%s"\n' % self.git('rev-parse', 'next'))

    def check(self):
        return subprocess.run([sys.executable, '-B', os.path.join(HERE, 'new_project.py'), '--check', self.bare],
                              env=self.env, capture_output=True, text=True)

    def test_a_missing_venv_is_a_gap_and_nothing_is_edited(self):
        self.make_home()
        before = sorted(os.listdir(self.home))
        run = self.check()
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout.splitlines(), ['gap: venv: %s is missing: run install.sh --project %s'
                                                   % (os.path.join(self.home, 'venv'), self.bare)])
        self.assertEqual(sorted(os.listdir(self.home)), before)

    def test_a_home_that_does_not_exist_is_a_gap_not_a_crash(self):
        run = self.check()
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn('gap: venv: the project\'s profile cannot be read', run.stdout)

    def test_a_venv_with_its_record_and_every_declared_import_is_no_gap(self):
        self.make_home('\n[python]\nimports = ["fakepkg"]\n')
        make_venv(self.home)
        with open(os.path.join(self.home, 'venv-installed.txt'), 'w') as handle:
            handle.write('requirements-sha256 -\n')
        run = self.check()
        self.assertEqual((run.returncode, run.stdout.startswith('no gaps')), (0, True), run.stdout + run.stderr)

    def test_a_declared_module_the_venv_cannot_import_and_a_stale_record_are_each_a_gap(self):
        self.make_home('\n[python]\nimports = ["fakepkg"]\n')
        make_venv(self.home, package=False)
        with open(os.path.join(self.home, 'venv-installed.txt'), 'w') as handle:
            handle.write('requirements-sha256 %s\n' % ('a' * 64))
        run = self.check()
        self.assertEqual(run.returncode, 1)
        self.assertEqual([line.split(':')[2].strip().split(' ')[:3] for line in run.stdout.splitlines()],
                         [['it', 'cannot', 'import'], ['it', 'was', 'installed']])

    def test_check_takes_no_name_and_a_make_run_still_needs_one(self):
        both = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'new_project.py'), 'x', '--check', self.bare],
                              env=self.env, capture_output=True, text=True)
        neither = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'new_project.py')], env=self.env,
                                 capture_output=True, text=True)
        self.assertEqual((both.returncode, neither.returncode), (2, 2))


if __name__ == '__main__':
    unittest.main()
