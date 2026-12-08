"""The release shape of the tool's own repository: the configuration semantic-release reads (.releaserc.json), the
three workflows (a pull request to next and a push to next run the tests; a push to main cuts the release), the
Makefile's check and release targets, and the project profile the loader accepts. Every action is pinned to a
commit id with the release it is at in a comment; no workflow reads a secret or writes anything beyond what the
release job needs. The release target is run for real on a temporary clone whose origin is a local bare repository,
so nothing reaches GitHub. PyYAML parses the workflows: a python without it is given the system python's copy, as
pi-review.sh is (test_support.yaml_path)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORKFLOWS = os.path.join(ROOT, '.github', 'workflows')
RELEASE_RC = os.path.join(ROOT, '.releaserc.json')
MAKEFILE = os.path.join(ROOT, 'Makefile')
PROFILE = os.path.join(ROOT, 'factory.toml')
LOADER = os.path.join(HERE, 'profile.py')
WORKFLOW_FILES = ('ci.yml', 'ci-next.yml', 'release.yml')
NEW_FILES = ('.releaserc.json', 'Makefile', 'factory.toml') + tuple(
    '.github/workflows/' + name for name in WORKFLOW_FILES)
BOT_FILES = ('VERSION', 'CHANGELOG.md')  # the release bot commits them: they must not be ignored
RELEASE_PACKAGES = {'semantic-release', '@semantic-release/changelog', '@semantic-release/exec',
                    '@semantic-release/git', 'conventional-changelog-conventionalcommits'}
# A step that uses an action: the action, the commit it is pinned to and, in a comment, the release that is.
PINNED = re.compile(r'\s*(?:- )?uses:\s*[\w.-]+/[\w.-]+@(?P<sha>[0-9a-f]{40})\s+#\s*(?P<release>v\d+\.\d+\.\d+)\s*$')
PACKAGE = re.compile(r'(?<![\w@])((?:@[\w-]+/)?[\w.-]+)@(\d[\w.]*)')
MERGE_MESSAGE = 'Merge branch next into main for release'

try:
    import yaml
except ImportError:  # a python without PyYAML: the system python's copy
    from test_support import yaml_path
    sys.path.append(yaml_path())
    import yaml


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def test_commands():
    """The test commands of README.md, as its Tests section gives them."""
    block = re.search(r'^## Tests\n\n```sh\n(.*?)```', read(os.path.join(ROOT, 'README.md')), re.S | re.M)
    return tuple(line for line in block.group(1).splitlines() if line.strip())


TEST_COMMANDS = test_commands()


def workflow_texts():
    """Every workflow file's text, by name."""
    return {name: read(os.path.join(WORKFLOWS, name)) for name in WORKFLOW_FILES}


def workflow(name):
    """One parsed workflow. PyYAML reads an `on:` key as the boolean True (YAML 1.1), so a trigger is looked up under
    both: `trigger` reads it whichever way it was written."""
    return yaml.safe_load(workflow_texts()[name])


def trigger(wf):
    return wf.get('on', wf.get(True))


def steps(wf):
    """Every step of every job, as (job id, step)."""
    for job_id, job in wf['jobs'].items():
        for step in job.get('steps', []):
            yield job_id, step


def job_names(wf):
    """The checks a workflow reports: each job's name, or its id when it has none."""
    return {job.get('name', job_id) for job_id, job in wf['jobs'].items()}


def unflagged():
    """This process's environment without the variables a caller may hold: MAKEFLAGS (under `make check`) and
    DRY_RUN."""
    return {key: value for key, value in os.environ.items() if key not in ('MAKEFLAGS', 'DRY_RUN')}


def hermetic(home):
    """A hermetic git and make: no global or system config, no hooks, no signing, a fixed identity, a temporary HOME,
    and none of this process's make, release or factory variables."""
    os.mkdir(home)
    env = {key: value for key, value in unflagged().items() if not key.startswith('GIT_') and key != 'FACTORY_HOME'}
    env.update(HOME=home, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_COUNT='2',
               GIT_CONFIG_KEY_0='commit.gpgsign', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='core.hooksPath', GIT_CONFIG_VALUE_1='/dev/null',
               GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    return env


class ReleaseRcTest(unittest.TestCase):
    def test_it_releases_main_from_conventional_commits_and_commits_the_changelog_and_the_version(self):
        config = json.loads(read(RELEASE_RC))
        self.assertEqual((config['branches'], config['repositoryUrl']),
                         (['main'], 'https://github.com/baphled/software-factory.git'))
        plugins = dict(config['plugins'])
        self.assertEqual(list(plugins), [
            '@semantic-release/commit-analyzer', '@semantic-release/release-notes-generator',
            '@semantic-release/changelog', '@semantic-release/exec', '@semantic-release/git',
            '@semantic-release/github'])
        analyzer = plugins['@semantic-release/commit-analyzer']
        notes = plugins['@semantic-release/release-notes-generator']
        self.assertEqual((analyzer['preset'], notes['preset']), ('conventionalcommits', 'conventionalcommits'))
        rules = {rule.get('type') or 'breaking': rule['release'] for rule in analyzer['releaseRules']}
        self.assertEqual(rules, {'breaking': 'major', 'feat': 'minor', 'fix': 'patch', 'perf': 'patch',
                                 'refactor': 'patch', 'docs': False, 'test': False, 'ci': False, 'chore': False})
        self.assertEqual(plugins['@semantic-release/changelog'],
                         {'changelogFile': 'CHANGELOG.md', 'changelogTitle': '# Software Factory Changelog'})
        self.assertEqual(plugins['@semantic-release/exec'], {'prepareCmd': 'echo ${nextRelease.version} > VERSION'})
        self.assertEqual(plugins['@semantic-release/git'],
                         {'assets': ['CHANGELOG.md', 'VERSION'],
                          'message': 'chore(release): ${nextRelease.version} [skip ci]\n\n${nextRelease.notes}'})
        self.assertNotIn('assets', plugins['@semantic-release/github'])


class WorkflowTest(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit_id_and_names_its_release(self):
        for name, text in workflow_texts().items():
            uses = [line for line in text.splitlines() if 'uses:' in line]
            self.assertTrue(uses, name)
            for line in uses:
                pinned = PINNED.fullmatch(line)
                self.assertIsNotNone(pinned, (name, line))

    def test_a_pull_request_to_next_and_a_push_to_next_run_the_tests_and_only_a_push_to_main_releases(self):
        self.assertEqual(trigger(workflow('ci.yml')), {'pull_request': {'branches': ['next']}})
        self.assertEqual(trigger(workflow('ci-next.yml')), {'push': {'branches': ['next']}})
        release = trigger(workflow('release.yml'))
        self.assertEqual(release, {'push': {'branches': ['main']}})
        self.assertNotIn('pull_request', release)
        for name in WORKFLOW_FILES:
            self.assertNotIn('pull_request_target', workflow_texts()[name], name)

    def test_every_workflow_reads_only_except_the_release_job_which_writes_what_a_release_needs(self):
        writing = {}
        for name in WORKFLOW_FILES:
            wf = workflow(name)
            self.assertEqual(wf['permissions'], {'contents': 'read'}, name)
            self.assertIn('group', wf['concurrency'], name)
            for job_id, job in wf['jobs'].items():
                for scope, level in (job.get('permissions') or {}).items():
                    if level != 'read':
                        writing[(name, job_id, scope)] = level
        self.assertEqual(writing, {('release.yml', 'release', scope): 'write'
                                   for scope in ('contents', 'issues', 'pull-requests')})

    def test_only_the_release_job_reads_a_secret_and_it_is_the_github_token(self):
        for name in WORKFLOW_FILES:
            secrets = re.findall(r'secrets\.([\w-]+)', workflow_texts()[name])
            self.assertEqual(secrets, ['GITHUB_TOKEN'] if name == 'release.yml' else [], name)
        for job_id, step in steps(workflow('release.yml')):
            if 'secrets.' in json.dumps(step):
                self.assertEqual(job_id, 'release')
        release = workflow('release.yml')
        self.assertEqual(sorted(release['jobs']['release']['needs']), sorted(set(release['jobs']) - {'release'}))

    def test_every_test_job_runs_the_readme_commands_on_python_3_14(self):
        self.assertTrue(TEST_COMMANDS)
        for name in WORKFLOW_FILES:
            wf = workflow(name)
            runs = [step.get('run', '') for _, step in steps(wf)]
            versions = [step['with']['python-version'] for _, step in steps(wf)
                        if 'setup-python' in step.get('uses', '')]
            self.assertTrue(versions and all(version == '3.14' for version in versions), (name, versions))
            for command in TEST_COMMANDS:
                self.assertIn(command, runs, (name, command))

    def test_the_release_job_checks_out_the_history_and_runs_semantic_release_at_exact_versions(self):
        job = workflow('release.yml')['jobs']['release']
        checkout = next(step for step in job['steps'] if 'actions/checkout' in step.get('uses', ''))
        self.assertEqual(checkout['with'], {'fetch-depth': 0, 'persist-credentials': True})
        install = next(step['run'] for step in job['steps'] if 'npm install' in step.get('run', ''))
        self.assertEqual({name: spec for name, spec in PACKAGE.findall(install)}.keys(), RELEASE_PACKAGES)
        for name, spec in PACKAGE.findall(install):
            self.assertRegex(spec, r'^\d+\.\d+\.\d+$', name)  # exact: no caret, tilde, tag or range
        self.assertTrue(any('setup-node' in step.get('uses', '') for step in job['steps']))
        run = next(step for step in job['steps']
                   if 'semantic-release' in step.get('run', '') and 'install' not in step['run'])
        self.assertEqual(run['env'], {'GITHUB_TOKEN': '${{ secrets.GITHUB_TOKEN }}'})


class MakefileTest(unittest.TestCase):
    def test_check_runs_the_readme_test_commands(self):
        # --no-print-directory: under `make check` this is a sub-make, which would print its Entering directory line.
        out = subprocess.run(['make', '--no-print-directory', '-n', 'check'], cwd=ROOT, env=unflagged(),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual((out.returncode, out.stderr), (0, ''))
        self.assertEqual(out.stdout.splitlines(), list(TEST_COMMANDS))


class ReleaseTest(unittest.TestCase):
    """make release in a clone of a local bare origin: main and next have each moved since their base, next by the
    commit a release merges."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='release-test.', dir='/tmp'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = hermetic(os.path.join(self.tmp, 'home'))
        self.origin = os.path.join(self.tmp, 'origin.git')
        self.clone = os.path.join(self.tmp, 'clone')
        seed = os.path.join(self.tmp, 'seed')
        self.git(None, 'init', '-q', '--bare', '-b', 'main', self.origin)
        self.git(None, 'init', '-q', '-b', 'main', seed)
        self.write(seed, 'README.md', '# Fixture\n')
        self.git(seed, 'add', '-A')
        self.git(seed, 'commit', '-q', '-m', 'chore: base')
        self.git(seed, 'push', '-q', self.origin, 'main')
        self.base = self.git(self.origin, 'rev-parse', 'refs/heads/main')
        self.write(seed, 'README.md', '# Fixture\n\nA line on main.\n')
        self.git(seed, 'commit', '-q', '-am', 'docs: a line on main')
        self.git(seed, 'push', '-q', self.origin, 'main')
        self.main = self.git(self.origin, 'rev-parse', 'refs/heads/main')
        self.git(seed, 'reset', '-q', '--hard', self.base)
        self.write(seed, 'tool.py', 'pass\n')
        self.git(seed, 'add', '-A')
        self.git(seed, 'commit', '-q', '-m', 'feat: the second commit')
        self.git(seed, 'push', '-q', self.origin, 'HEAD:refs/heads/next')
        shutil.rmtree(seed)
        self.next = self.git(self.origin, 'rev-parse', 'refs/heads/next')
        self.fresh_clone()

    def git(self, cwd, *args):
        command = ['git'] + (['-C', cwd] if cwd else []) + list(args)
        return subprocess.run(command, env=self.env, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, folder, name, text):
        with open(os.path.join(folder, name), 'w') as handle:
            handle.write(text)

    def fresh_clone(self):
        shutil.rmtree(self.clone, ignore_errors=True)
        self.git(None, 'clone', '-q', self.origin, self.clone)

    def release(self, *variables):
        """`make release` in the clone, with the repository's Makefile; its exit code, stdout and stderr."""
        return subprocess.run(['make', '--no-print-directory', '-C', self.clone, '-f', MAKEFILE, 'release',
                               *variables], env=self.env, capture_output=True, text=True, timeout=120)

    def state(self):
        """What a release must leave alone until it merges: the clone's status, history and refs, and the origin's."""
        return (self.git(self.clone, 'status', '--porcelain'), self.git(self.clone, 'log', '--oneline', '--all'),
                self.git(self.clone, 'for-each-ref'), self.git(self.origin, 'for-each-ref'))

    def test_a_dry_run_prints_what_would_be_merged_and_pushed_and_changes_nothing(self):
        before = self.state()
        run = self.release('DRY_RUN=1')
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        lines = run.stdout.splitlines()
        self.assertIn('$ git log origin/main..origin/next', lines)  # a prompt, never a mangled backslash
        self.assertIn('$ git push origin main', lines)
        self.assertIn('feat: the second commit', run.stdout)  # the log itself, not only its command
        self.assertIn("$ git merge --no-ff origin/next -m '" + MERGE_MESSAGE + "'", lines)
        self.assertEqual(self.state(), before)

    def test_the_release_merges_next_into_main_and_names_the_push_it_does_not_make(self):
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(self.git(self.clone, 'rev-parse', 'HEAD^1', 'HEAD^2').split(), [self.main, self.next])
        self.assertEqual(self.git(self.clone, 'log', '-1', '--format=%s'), MERGE_MESSAGE)
        self.assertEqual((self.git(self.clone, 'status', '--porcelain'),
                          self.git(self.clone, 'branch', '--show-current')), ('', 'main'))
        self.assertIn('  $ git push origin main', run.stdout.splitlines())
        self.assertEqual(self.git(self.origin, 'rev-parse', 'refs/heads/main'), self.main)  # not pushed

    def test_nothing_is_released_when_next_is_already_on_main(self):
        self.git(self.origin, 'update-ref', 'refs/heads/next', self.main)
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertIn('nothing to release', run.stdout)
        self.assertNotIn('git push', run.stdout)
        self.assertEqual((self.git(self.clone, 'rev-parse', 'HEAD'), self.git(self.clone, 'status', '--porcelain')),
                         (self.main, ''))

    def test_a_merge_that_conflicts_is_aborted_and_main_is_left_as_it_was(self):
        other = os.path.join(self.tmp, 'other')
        self.git(None, 'clone', '-q', '--branch', 'next', self.origin, other)
        self.write(other, 'README.md', '# Changed on next\n')
        self.git(other, 'commit', '-q', '-am', 'feat: a change that conflicts with main')
        self.git(other, 'push', '-q', 'origin', 'next')
        run = self.release()
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('release: the merge of origin/next conflicted', run.stderr)
        self.assertNotIn('git push', run.stdout)
        self.assertEqual((self.git(self.clone, 'rev-parse', 'HEAD'), self.git(self.clone, 'status', '--porcelain'),
                          os.path.exists(os.path.join(self.clone, '.git', 'MERGE_HEAD'))), (self.main, '', False))

    def test_a_dirty_worktree_another_branch_or_a_main_not_at_origin_is_refused_before_any_merge(self):
        tree = self.git(self.origin, 'rev-parse', 'refs/heads/main^{tree}')
        upstream = self.git(self.origin, 'commit-tree', tree, '-p', self.main, '-m', 'upstream')
        refusals = (
            ('dirty', lambda: self.write(self.clone, 'untracked.md', 'x\n')),
            ('not on main', lambda: self.git(self.clone, 'switch', '-q', '-c', 'other')),
            ('not at origin/main', lambda: self.git(self.clone, 'commit', '-q', '--allow-empty', '-m', 'local')),
            ('not at origin/main', lambda: self.git(self.origin, 'update-ref', 'refs/heads/main', upstream)))
        for word, cause in refusals:
            with self.subTest(word):
                self.fresh_clone()
                cause()
                head = self.git(self.clone, 'rev-parse', 'HEAD')
                run = self.release()
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)  # make's status for a failed recipe
                self.assertIn('release:', run.stderr)
                self.assertIn(word, run.stderr)
                if word == 'not at origin/main':  # each refusal line is whole: no sha text split from its command
                    self.assertRegex(run.stderr, r'\(([0-9a-f]{7,}) here, ([0-9a-f]{7,}) on origin\)')
                self.assertNotIn('\\', run.stderr)
                self.assertEqual(self.git(self.clone, 'rev-parse', 'HEAD'), head)
                self.assertNotIn('git push', run.stdout)


class ProfileTest(unittest.TestCase):
    def test_the_loader_accepts_the_profile_and_it_names_this_repository_and_its_checks(self):
        result = subprocess.run([sys.executable, '-B', LOADER, 'check', '--file', PROFILE],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        with open(PROFILE, 'rb') as handle:
            profile = tomllib.load(handle)
        self.assertEqual((profile['schema'], profile['name']), ('factory-profile-v1', 'software-factory'))
        repository = profile['repository']
        self.assertEqual((repository['slug'], repository['integration_branch'], repository['release_branch'],
                          repository['remote']), ('baphled/software-factory', 'next', 'main', 'origin'))
        checks = profile['checks']
        self.assertEqual((checks['workflow'], checks['red_job_prefix']), ('.github/workflows/ci-next.yml', 'Test ('))
        self.assertEqual(set(checks['required']), job_names(workflow('ci.yml')))  # the checks that gate a merge
        self.assertEqual(job_names(workflow('ci-next.yml')), set(checks['required']))  # the jobs a red next has
        for name in checks['required']:
            self.assertTrue(name.startswith(checks['red_job_prefix']), name)


class TrackedTest(unittest.TestCase):
    def test_the_new_files_and_the_release_bot_s_files_are_not_ignored(self):
        for path in NEW_FILES + BOT_FILES:
            ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', path]).returncode
            self.assertEqual(ignored, 1, path)


if __name__ == '__main__':
    unittest.main()
