"""The release shape of the tool's own repository: the configuration semantic-release reads (.releaserc.json), the
package files that pin it and lock its dependencies (package.json, package-lock.json), the three workflows (a pull
request to next and a push to next run the tests; a push to main cuts the release), the Makefile's check and release
targets, and the project profile the loader accepts. Every action is pinned to a commit id with the release it is
at in a comment; only the release job reads secrets (the repository secret RELEASE_TOKEN, or the workflow's
GITHUB_TOKEN while that secret is not set) or writes anything beyond what a release needs, no job keeps credentials
in its checkout, and nothing is installed by name: the release job runs `npm ci` from the lockfile. The
release target is the release tool (pipeline/release_cli.py), run for real by `make` in a temporary clone whose
origin is a local bare repository and whose forge is the stub gh of test_release_tool_forge.py, so nothing reaches
GitHub: the clone holds the tool and a profile, its home names the commit that holds the profile, and a
post-receive hook on the origin stands in for the Release workflow. DRY_RUN, BOUNDARY and RECORD reach the tool
through the environment as they were given. A pending record of a release that did not end refuses every release
until `make release-restore RECORD=` puts its protection back and closes it. PyYAML parses the workflows: a
python without it is given the system python's copy, as pi-review.sh is (test_support.yaml_path)."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORKFLOWS = os.path.join(ROOT, '.github', 'workflows')
RELEASE_RC = os.path.join(ROOT, '.releaserc.json')
MAKEFILE = os.path.join(ROOT, 'Makefile')
PROFILE = os.path.join(ROOT, 'factory.toml')
AT_ONCE = 'Deliveries may run at once.'
LOADER = os.path.join(HERE, 'profile.py')
WORKFLOW_FILES = ('ci.yml', 'ci-next.yml', 'release.yml')
# The pull request workflow that reports `PR body` alone: it runs on `edited` too (attest.sh edits the body), which
# ci.yml does not, so an edit never re-runs or cancels the tests of a head that has not changed.
BODY_FILE = 'pr-body.yml'
POLICY_FILE = 'pr-policy.yml'
NEW_FILES = ('.releaserc.json', '.commitlintrc.json', 'Makefile', 'factory.toml', 'package.json', 'package-lock.json') + tuple(
    '.github/workflows/' + name for name in WORKFLOW_FILES + (BODY_FILE, POLICY_FILE))
BOT_FILES = ('VERSION', 'CHANGELOG.md')  # the release bot commits them: they must not be ignored
# semantic-release and its plugins, at the exact versions package.json pins and package-lock.json locks.
RELEASE_PACKAGES = {'semantic-release': '26.0.2', '@semantic-release/changelog': '7.0.0',
                    '@semantic-release/exec': '7.1.0', '@semantic-release/git': '11.0.1',
                    'conventional-changelog-conventionalcommits': '10.4.1'}
BY_NAME = re.compile(r'\bnpm\s+(?:install|i|add)\s+[^\n]*[\w"\']@')  # a package installed by name: a version that floats
# A step that uses an action: the action, the commit it is pinned to and, in a comment, the release that is.
PINNED = re.compile(r'\s*(?:- )?uses:\s*[\w.-]+/[\w.-]+@(?P<sha>[0-9a-f]{40})\s+#\s*(?P<release>v\d+\.\d+\.\d+)\s*$')
MERGE_MESSAGE = "Merge branch 'next' into main for release"
TOOL = ('release_cli.py', 'release_cut.py', 'release_gate.py', 'release_git.py', 'release_protection.py',
        'release_record.py', 'release_transport.py', 'release_verify.py', 'profile.py')  # what `make release` needs
SYNC_STUB = ('import os, sys\nopen(os.environ["SYNC_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")\n'
             'sys.exit(int(os.environ.get("SYNC_EXIT", "0")))\n')  # stands in for live_sync.py: logs its arguments
STUB_TOOL = ('import os, subprocess, sys\n'  # stands in for release_cli.py: cut a tag, or break the remote, then exit
             'o = os.environ["STUB_ORIGIN"]\n'
             'if os.environ["STUB_MODE"] == "cut":\n'
             '    subprocess.run(["git", "-C", o, "tag", "v0.0.10", "refs/heads/main"], check=True)\n'
             'else:\n'
             '    subprocess.run(["git", "remote", "set-url", "origin", "/nonexistent"], check=True)\n'
             'sys.exit(int(os.environ.get("STUB_EXIT", "0")))\n')
UPGRADE = 'the forge answers 403: upgrade to GitHub Pro or make the repository public'
GREEN = json.dumps({'total_count': 1, 'check_runs': [  # the candidate's Build check run, green
    {'name': 'Build', 'status': 'completed', 'conclusion': 'success'}]})

try:
    import yaml
except ImportError:  # a python without PyYAML: the system python's copy
    from test_support import yaml_path
    sys.path.append(yaml_path())
    import yaml

import release_protection as prot
import test_release_tool_forge as forge
from test_profile_home import blank_text, set_key


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def digest(path):
    """The sha256 of a file's bytes: what a record's seal lists."""
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def test_commands():
    """The test commands of README.md, as its Tests section gives them."""
    block = re.search(r'^## Tests\n\n```sh\n(.*?)```', read(os.path.join(ROOT, 'README.md')), re.S | re.M)
    return tuple(line for line in block.group(1).splitlines() if line.strip())


TEST_COMMANDS = test_commands()
RUN_TESTS = 'python3 -B pipeline/run_tests.py --jobs 4 --all'
LINT_FILE = '.github/lint-requirements.txt'
LINT_RUNS = ['python3 -m pip install --no-deps --require-hashes -r ' + LINT_FILE,
             'python3 -m ruff check --no-cache --isolated --select F821,F811,E9 --output-format concise .']
# Every workflow that tests the pipeline runs it parallel: a serial run passed the ten minute job limit on 20 December.
PARALLEL_WORKFLOWS = ('ci.yml', 'ci-next.yml', 'release.yml')
# The only README commands ci.yml leaves to run_tests.py --all (pipeline and runner/admission); a new one must be run.
RUN_TESTS_COVERS = {"python3 -B -m unittest discover -s pipeline -p 'test_*.py'",
                    "python3 -B -m unittest discover -s runner/admission -t . -p 'test_*.py'"}


def workflow_texts():
    """Every workflow file's text, by name."""
    return {name: read(os.path.join(WORKFLOWS, name)) for name in WORKFLOW_FILES + (BODY_FILE, POLICY_FILE)}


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
    """A hermetic git and make: no global or system config, no signing, a fixed identity, a temporary HOME, and
    none of this process's make, release or factory variables. The origin's hooks stay on: the forge's Release
    hook is one."""
    os.mkdir(home)
    env = {key: value for key, value in unflagged().items() if not key.startswith('GIT_') and key != 'FACTORY_HOME'}
    env.update(HOME=home, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_COUNT='1',
               GIT_CONFIG_KEY_0='commit.gpgsign', GIT_CONFIG_VALUE_0='false',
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
            uses = [line for line in text.splitlines() if line.lstrip(' -').startswith('uses:') and './' not in line]
            self.assertTrue(uses, name)
            for line in uses:
                pinned = PINNED.fullmatch(line)
                self.assertIsNotNone(pinned, (name, line))

    def test_a_pull_request_to_next_and_a_push_to_next_run_the_tests_and_only_a_push_to_main_releases(self):
        self.assertEqual(trigger(workflow('ci.yml')), {'pull_request': {'branches': ['next'], 'types': ['opened', 'synchronize', 'reopened', 'ready_for_review']}})
        self.assertEqual(trigger(workflow(BODY_FILE)), {'pull_request': {'branches': ['next'], 'types': ['opened', 'edited', 'synchronize', 'reopened', 'ready_for_review']}})
        self.assertEqual(trigger(workflow('ci-next.yml')), {'push': {'branches': ['next']}})
        release = trigger(workflow('release.yml'))
        self.assertEqual(release, {'push': {'branches': ['main']}})
        self.assertNotIn('pull_request', release)
        for name in WORKFLOW_FILES:
            self.assertNotIn('pull_request_target', workflow_texts()[name], name)

    def test_the_pipeline_job_runs_the_suites_in_parallel_under_its_unchanged_name(self):
        wf = workflow('ci.yml')
        self.assertEqual(job_names(wf), {'Test (signers)', 'Test (pipeline)', 'Test (gates)', 'Lint', 'Merge Admission Result'})
        job = wf['jobs']['pipeline']
        self.assertEqual(job['name'], 'Test (pipeline)')
        runs = [step['run'] for step in job['steps'] if 'run' in step]
        self.assertEqual(runs, [RUN_TESTS])

    def test_both_test_workflows_run_a_lint_job_that_installs_ruff_with_hashes_then_checks_the_three_rules(self):
        for name in ('ci.yml', 'ci-next.yml'):
            job = workflow(name)['jobs']['lint']
            self.assertEqual(job['name'], 'Lint', name)
            self.assertNotIn('if', job, name)
            self.assertFalse([step for step in job['steps'] if 'if' in step], name)
            checkout = next(step for step in job['steps'] if 'actions/checkout' in step.get('uses', ''))
            self.assertIs(checkout['with']['persist-credentials'], False, name)
            self.assertEqual([step['run'] for step in job['steps'] if 'run' in step], LINT_RUNS, name)

    def test_the_lint_requirements_pin_ruff_by_version_and_hash_and_the_allowlist_admits_the_file(self):
        lines = [line.split('#')[0] for line in read(os.path.join(ROOT, LINT_FILE)).replace('\\\n', ' ').splitlines()]
        words = ' '.join(lines).split()
        self.assertRegex(words[0], r'^ruff==\d+\.\d+\.\d+$')
        self.assertTrue(words[1:])
        for word in words[1:]:
            self.assertRegex(word, r'^--hash=sha256:[0-9a-f]{64}$')
        ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', '--no-index', LINT_FILE]).returncode
        self.assertEqual(ignored, 1, LINT_FILE + ' is ignored: add it to .gitignore')

    def test_the_push_workflows_run_the_pipeline_suite_in_parallel_under_the_same_name(self):
        for name in ('ci-next.yml', 'release.yml'):
            job = workflow(name)['jobs']['pipeline']
            self.assertEqual(job['name'], 'Test (pipeline)', name)
            runs = [step['run'] for step in job['steps'] if 'run' in step]
            self.assertEqual(runs, [RUN_TESTS], name)

    def test_the_body_check_has_a_workflow_of_its_own_that_never_skips_it_and_does_not_share_the_tests_concurrency(self):
        """A required check must come from a workflow that fires on every event that can change what it judges. `PR body`
        judges the body (so `edited` runs it) and `Test (...)` judge the head (so `edited` must not run them, or must
        cancel them): the two live in two workflows, each job unconditional, with separate concurrency groups."""
        wf, tests = workflow(BODY_FILE), workflow('ci.yml')
        self.assertEqual(set(wf['jobs']), {'body'})
        self.assertEqual(wf['jobs']['body']['name'], 'PR body')
        self.assertNotIn('if', wf['jobs']['body'])
        self.assertNotIn('body', tests['jobs'])
        for job_id, job in tests['jobs'].items():
            self.assertNotIn('edited', json.dumps(job), job_id)
        self.assertNotEqual(wf['concurrency']['group'], tests['concurrency']['group'])
        self.assertEqual(wf['permissions'], {'contents': 'read'})
        checkout = next(step for step in wf['jobs']['body']['steps'] if 'actions/checkout' in step.get('uses', ''))
        self.assertIs(checkout['with']['persist-credentials'], False)
        self.assertIn('pipeline/checks/pr_body.py', json.dumps(wf['jobs']['body']['steps']))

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

    def test_only_the_release_job_reads_secrets_the_release_token_then_the_github_token(self):
        """The one job that pushes to main reads two secrets and no more: the repository secret RELEASE_TOKEN (a
        credential that may push to a main protected against the workflow's own token), or GITHUB_TOKEN while that
        secret is not set. No other job of any workflow reads one."""
        for name in WORKFLOW_FILES:
            secrets = re.findall(r'secrets\.([\w-]+)', workflow_texts()[name])
            self.assertEqual(secrets, ['RELEASE_TOKEN', 'GITHUB_TOKEN'] if name == 'release.yml' else [], name)
        for job_id, job in workflow('release.yml')['jobs'].items():
            self.assertEqual('secrets.' in json.dumps(job), job_id == 'release', job_id)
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
                if name in PARALLEL_WORKFLOWS and command in RUN_TESTS_COVERS:
                    self.assertIn(RUN_TESTS, runs)
                    continue
                self.assertIn(command, runs, (name, command))

    def test_the_release_job_installs_semantic_release_from_the_lockfile_and_runs_it_with_the_release_token(self):
        """npm ci, from the committed package.json and package-lock.json, then npx: nothing is installed by name in the
        one job that holds the token, so no transitive version floats there. The checkout keeps no credentials: the
        token semantic-release pushes with is the repository secret RELEASE_TOKEN, or the workflow's GITHUB_TOKEN
        while that secret is not set."""
        job = workflow('release.yml')['jobs']['release']
        checkout = next(step for step in job['steps'] if 'actions/checkout' in step.get('uses', ''))
        self.assertEqual(checkout['with'], {'fetch-depth': 0, 'persist-credentials': False})
        runs = [step.get('run', '').strip() for step in job['steps'] if 'run' in step]
        self.assertEqual(runs, ['npm ci --no-audit --no-fund', 'npx semantic-release'])
        self.assertTrue(any('setup-node' in step.get('uses', '') for step in job['steps']))
        run = next(step for step in job['steps'] if step.get('run', '').strip() == 'npx semantic-release')
        self.assertEqual(run['env'], {'GITHUB_TOKEN': '${{ secrets.RELEASE_TOKEN || secrets.GITHUB_TOKEN }}'})

    def test_no_workflow_installs_a_package_by_name(self):
        for name, text in workflow_texts().items():
            self.assertIsNone(BY_NAME.search(text), name)
            self.assertNotIn('npm install', text, name)

    def test_every_job_of_every_workflow_checks_out_without_kept_credentials(self):
        """No checkout keeps a token, in a test job or in the release job: the token semantic-release pushes with is
        given to that one step alone, as an environment variable."""
        for name in WORKFLOW_FILES:
            for job_id, job in workflow(name)['jobs'].items():
                if 'uses' in job:
                    continue  # a call of a reusable workflow has no steps: its own spec checks them
                checkout = next(step for step in job['steps'] if 'actions/checkout' in step.get('uses', ''))
                with self.subTest(workflow=name, job=job_id):
                    self.assertIs(checkout['with']['persist-credentials'], False)

    def test_package_json_pins_semantic_release_and_its_plugins_and_the_lockfile_locks_them(self):
        """A private package with no script: its devDependencies are the exact versions of the five packages the
        release job runs; the lockfile is npm's own (version 3), holds the same devDependencies, and every package
        in it is either resolved from the registry with an integrity or bundled in one that is."""
        package = json.loads(read(os.path.join(ROOT, 'package.json')))
        self.assertIs(package['private'], True)
        self.assertNotIn('scripts', package)
        self.assertEqual(package['devDependencies'], RELEASE_PACKAGES)
        for spec in package['devDependencies'].values():
            self.assertRegex(spec, r'^\d+\.\d+\.\d+$', spec)  # exact: no caret, tilde, tag or range
        lock = json.loads(read(os.path.join(ROOT, 'package-lock.json')))
        self.assertEqual((lock['name'], lock['lockfileVersion']), (package['name'], 3))
        self.assertEqual(lock['packages']['']['devDependencies'], package['devDependencies'])
        for name, spec in RELEASE_PACKAGES.items():
            entry = lock['packages']['node_modules/' + name]
            self.assertEqual((entry['version'], entry.get('dev')), (spec, True), name)
        bundled = []
        for path, entry in lock['packages'].items():
            if not path:
                continue
            if entry.get('resolved'):
                self.assertRegex(entry['resolved'], r'^https://registry\.npmjs\.org/', path)
                self.assertIn('integrity', entry, path)
            else:
                bundled.append(path)
                folder = path.rsplit('/node_modules/', 1)[0]  # bundled in the nearest package around it
                while folder and 'integrity' not in lock['packages'][folder]:  # which may itself be bundled
                    folder = folder.rsplit('/node_modules/', 1)[0]
                self.assertRegex(folder, r'^node_modules/[^/]+$|^node_modules/@[^/]+/[^/]+$', path)
        self.assertTrue(bundled)  # npm's own dependencies come inside its tarball

    def test_node_modules_stays_ignored(self):
        for path in ('node_modules', 'node_modules/semantic-release/package.json'):
            ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', path]).returncode
            self.assertEqual(ignored, 0, path)


ACTION = os.path.join(ROOT, '.github', 'actions', 'merge-admission-result', 'action.yml')
CHECKOUT_SHA = '3d3c42e5aac5ba805825da76410c181273ba90b1'
CHECK_NAME = 'Merge Admission Result'


class MergeAdmissionResultActionTest(unittest.TestCase):
    """The composite action every project's "Merge Admission Result" job uses."""
    @classmethod
    def setUpClass(cls):
        cls.text = read(ACTION)
        cls.action = yaml.safe_load(cls.text)
        cls.steps = cls.action['runs']['steps']

    def test_it_is_a_composite_action_and_the_reusable_workflow_is_gone(self):
        self.assertEqual(self.action['runs']['using'], 'composite')
        self.assertFalse(os.path.exists(os.path.join(WORKFLOWS, 'merge-admission-result.yml')))

    def test_it_takes_a_required_factory_ref_a_token_and_optional_repository_and_shadow(self):
        inputs = self.action['inputs']
        self.assertEqual((inputs['factory-ref']['required'], inputs['github-token']['required']), (True, True))
        self.assertEqual((inputs['shadow']['default'], inputs['factory-repository']['default']),
                         ('false', 'baphled/software-factory'))

    def test_it_checks_out_the_factory_pinned_without_credentials(self):
        step = next(step for step in self.steps if 'actions/checkout' in step.get('uses', ''))
        self.assertEqual(step['uses'].split(' ')[0], 'actions/checkout@' + CHECKOUT_SHA)
        self.assertIs(step['with']['persist-credentials'], False)
        self.assertEqual((step['with']['repository'], step['with']['path']),
                         ('${{ inputs.factory-repository }}', '.factory-src'))
        self.assertEqual(step['with']['ref'], '${{ inputs.factory-ref }}')

    def test_every_action_is_pinned_and_no_run_holds_an_expression(self):
        for line in (line for line in self.text.splitlines() if line.lstrip(' -').startswith('uses:')):
            self.assertIsNotNone(PINNED.fullmatch(line), line)
        for step in self.steps:
            self.assertNotIn('${{', step.get('run', ''), step)

    def test_it_installs_hashed_requirements_and_runs_the_monitor_against_the_caller_profile(self):
        install = next(step for step in self.steps if 'pip install' in step.get('run', ''))
        self.assertIn('--require-hashes -r .factory-src/runner/requirements-admission.txt', install['run'])
        step = next(step for step in self.steps if 'runner.admission.monitor' in step.get('run', ''))
        self.assertEqual(step['working-directory'], '.factory-src')
        self.assertIn('python3 -B -E -s -m runner.admission.monitor', step['run'])
        self.assertIn('--profile "$PROFILE"', step['run'])
        self.assertEqual(step['env']['PROFILE'], '${{ github.workspace }}/factory.toml')
        self.assertTrue({'GITHUB_TOKEN', 'HEAD_SHA'} <= set(step['env']))

    def test_this_repository_s_ci_job_is_named_exactly_the_check_and_uses_the_action(self):
        job = workflow('ci.yml')['jobs']['admission']
        self.assertEqual(job['name'], CHECK_NAME)
        self.assertNotIn('uses', job)
        step = next(step for step in job['steps'] if 'merge-admission-result' in step.get('uses', ''))
        self.assertEqual(step['uses'], './.github/actions/merge-admission-result')
        self.assertEqual(step['with']['factory-repository'], '${{ github.repository }}')
        self.assertEqual(step['with']['factory-ref'], '${{ github.event.pull_request.head.sha }}')
        checkout = next(step for step in job['steps'] if 'actions/checkout' in step.get('uses', ''))
        self.assertIs(checkout['with']['persist-credentials'], False)

    def test_the_check_name_is_exactly_checks_admission_result(self):
        import tomllib
        with open(os.path.join(ROOT, 'factory.toml'), 'rb') as handle:
            name = tomllib.load(handle)['checks']['admission_result']
        self.assertEqual(workflow('ci.yml')['jobs']['admission']['name'], name)

    def test_the_caller_template_is_a_job_that_pins_the_action_by_sha(self):
        text = read(os.path.join(ROOT, 'templates', 'merge-admission-result-caller.yml'))
        job = yaml.safe_load(text)['jobs']['admission']
        self.assertEqual(job['name'], CHECK_NAME)
        self.assertNotIn('uses', job)
        self.assertRegex(text, r'uses: baphled/software-factory/\.github/actions/merge-admission-result@<full-commit-sha> # vX\.Y\.Z')
        step = next(step for step in job['steps'] if 'merge-admission-result' in step.get('uses', ''))
        self.assertIn('factory-ref', step['with'])


class MakefileTest(unittest.TestCase):
    def test_check_runs_the_readme_test_commands(self):
        # --no-print-directory: under `make check` this is a sub-make, which would print its Entering directory line.
        out = subprocess.run(['make', '--no-print-directory', '-n', 'check'], cwd=ROOT, env=unflagged(),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual((out.returncode, out.stderr), (0, ''))
        self.assertEqual(out.stdout.splitlines(), list(TEST_COMMANDS))


class ReleaseTest(unittest.TestCase):
    """make release in a clone of a local bare origin on the forge: main and next have each moved since their
    base (which holds the tool and the profile), next by the commit a release merges. The forge cannot protect
    either branch, as the repository's own answers 403, unless a spec protects them."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='release-test.', dir='/tmp'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.homedir = os.path.join(self.tmp, 'home')
        self.env = hermetic(self.homedir)
        self.origin = os.path.join(self.tmp, 'origin.git')
        self.clone = os.path.join(self.tmp, 'clone')
        seed = os.path.join(self.tmp, 'seed')
        self.forge = os.path.join(self.tmp, 'forge-state')
        self.bin = os.path.join(self.tmp, 'bin')
        os.makedirs(self.forge)
        forge.install(self.bin, self.forge, {'main': '403', 'next': '403'})
        self.git(None, 'init', '-q', '--bare', '-b', 'main', self.origin)
        self.git(None, 'init', '-q', '-b', 'main', seed)
        self.write(seed, 'README.md', '# Fixture\n')
        os.makedirs(os.path.join(seed, 'pipeline'))
        for name in TOOL:  # the checkout holds the tool, as main does after a release that carries it
            shutil.copy2(os.path.join(HERE, name), os.path.join(seed, 'pipeline', name))
        self.write(seed, 'factory.toml', self.profile())
        self.write(seed, 'pipeline/live_sync.py', SYNC_STUB)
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
        self.git(self.origin, 'tag', 'v0.0.9', self.base)  # a tag before any release: "nothing to release" has one
        forge.install_hook(self.origin)  # from here on a push of main gets the release bot's commit and tag
        self.home()  # the project's home, beside nothing: FACTORY_HOME names it
        self.fresh_clone()

    def profile(self):
        """The blank profile filled for the fixture: the branches, the clone as the release worktree, the
        evidence under the temporary folder, and Build as the check the profile requires."""
        text = set_key(blank_text(), 'evidence', 'root', os.path.join(self.tmp, 'evidence'))
        for key, value in (('slug', 'o/r'), ('integration_branch', 'next'), ('release_branch', 'main'),
                           ('release_worktree', self.clone), ('remote', 'origin')):
            text = set_key(text, 'repository', key, value)
        text = set_key(text, 'checks', 'required', ['Build'])
        return set_key(text, 'checks', 'admission_context', '')

    def home(self):
        """What install.sh --project leaves: mode 0700, a .gitignore holding *, a source.toml naming the commit
        that holds the profile (pinned: nothing is fetched for it)."""
        home = os.path.join(self.tmp, 'factory-home')
        os.mkdir(home, 0o700)
        self.write(home, '.gitignore', '*\n')
        self.write(home, 'source.toml', 'ref = "%s"\n' % self.base)
        self.env.update(FACTORY_HOME=home, PATH=self.bin + os.pathsep + self.env['PATH'],
                        STUB_LOG=os.path.join(self.tmp, 'trace'), STUB_STATE=self.forge, GH_FORGE_ORIGIN=self.origin,
                        GH_FORGE_GIT='git', GH_RUNS=forge.RUN_DONE, GH_CHECK_RUNS=GREEN,
                        SYNC_LOG=os.path.join(self.tmp, 'sync.log'))

    def git(self, cwd, *args):
        command = ['git'] + (['-C', cwd] if cwd else []) + list(args)
        return subprocess.run(command, env=self.env, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, folder, name, text):
        os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
        with open(os.path.join(folder, name), 'w') as handle:
            handle.write(text)

    def fresh_clone(self):
        shutil.rmtree(self.clone, ignore_errors=True)
        self.git(None, 'clone', '-q', self.origin, self.clone)

    def release(self, *variables, target='release'):
        """`make release` (or another target) in the clone, with the repository's Makefile; exit code, stdout,
        stderr."""
        return subprocess.run(['make', '--no-print-directory', '-C', self.clone, '-f', MAKEFILE, target,
                               *variables], env=self.env, capture_output=True, text=True, timeout=120)

    def state(self):
        """What a dry run must leave alone: the clone's status, history and refs, and the origin's."""
        return (self.git(self.clone, 'status', '--porcelain'), self.git(self.clone, 'log', '--oneline', '--all'),
                self.git(self.clone, 'for-each-ref'), self.git(self.origin, 'for-each-ref'))

    def today(self):
        """The UTC date of a record's name: read before and after the run, either is fine at midnight."""
        return datetime.now(timezone.utc).strftime('%Y-%m-%d')

    def attempts(self):
        return os.path.join(self.tmp, 'evidence', 'blank', 'Metadata', 'attempts')

    def records(self):
        return sorted(os.listdir(self.attempts())) if os.path.isdir(self.attempts()) else []

    def seal(self, record):
        with open(os.path.join(self.attempts(), record, 'seal.json')) as handle:
            return json.load(handle)

    def files_of(self, record):
        """Every file of a record with its bytes."""
        folder = os.path.join(self.attempts(), record)
        out = {}
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), 'rb') as handle:
                out[name] = handle.read()
        return out

    def test_a_dry_run_prints_what_would_be_merged_and_pushed_and_changes_nothing(self):
        before, day = self.state(), self.today()
        run = self.release('DRY_RUN=1')
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        lines = run.stdout.splitlines()
        self.assertIn('$ git log --oneline refs/remotes/origin/main..' + self.next, lines)  # a prompt, never mangled
        self.assertIn(self.next[:7] + ' feat: the second commit', lines)  # the log itself, not only its command
        self.assertIn("$ git merge --no-ff -m '%s' %s" % (MERGE_MESSAGE, self.next), lines)
        self.assertIn('$ git push --no-verify origin <merge>:refs/heads/main', lines)
        self.assertIn('protection on main is unavailable (main: %s): nothing would be lifted or restored' % UPGRADE,
                      lines)
        self.assertEqual(lines[-1], 'release record: %s/%s-release-dryrun-%s' % (self.attempts(), day, self.next[:12]))
        self.assertEqual(self.state(), before)
        self.assertEqual((self.records(), self.seal(lines[-1].rsplit('/', 1)[-1])['outcome']), ([lines[-1].rsplit(
            '/', 1)[-1]], 'dry-run'))
        self.assertTrue(os.path.exists(os.path.join(self.attempts(), lines[-1].rsplit('/', 1)[-1],
                                                    'protection-unavailable.json')))

    def test_the_release_merges_next_into_main_pushes_it_and_records_it(self):
        day = self.today()
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        merge = self.git(self.clone, 'rev-parse', 'HEAD')
        self.assertEqual(self.git(self.clone, 'rev-parse', 'HEAD^1', 'HEAD^2').split(), [self.main, self.next])
        self.assertEqual(self.git(self.clone, 'log', '-1', '--format=%s'), MERGE_MESSAGE)
        self.assertEqual((self.git(self.clone, 'status', '--porcelain'),
                          self.git(self.clone, 'branch', '--show-current')), ('', 'main'))
        # The forge holds the merge under the chore(release) commit its Release hook made, and the tag.
        self.assertEqual((self.git(self.origin, 'rev-parse', 'refs/heads/main^'),
                          self.git(self.origin, 'log', '-1', '--format=%s', 'refs/heads/main'),
                          self.git(self.origin, 'rev-parse', 'refs/tags/v0.1.0^{commit}')),
                         (merge, 'chore(release): 0.1.0 [skip ci]', self.git(self.origin, 'rev-parse', 'refs/heads/main')))
        record = '%s-release-v0.1.0' % day
        self.assertEqual(run.stdout, 'release record: %s/%s\n' % (self.attempts(), record))
        self.assertEqual(self.seal(record)['observed'], {'candidate': self.next, 'outcome': 'released',
                                                         'protection': 'unavailable'})
        self.assertTrue(os.path.exists(os.path.join(self.attempts(), record, 'protection-unavailable.json')))

    def synced(self):
        path = os.path.join(self.tmp, 'sync.log')
        return open(path).read().splitlines() if os.path.exists(path) else []

    def test_a_real_release_then_syncs_the_live_checkout_to_the_new_tag_and_exits_with_the_sync_code(self):
        self.env['SYNC_EXIT'] = '3'
        run = self.release()
        self.assertIn('Error 3', run.stderr)
        self.assertEqual(self.synced(), ['--worktree . --tag v0.1.0'])

    def test_a_real_release_that_syncs_cleanly_exits_0(self):
        run = self.release()
        self.assertEqual((run.returncode, run.stderr, self.synced()), (0, '', ['--worktree . --tag v0.1.0']))

    def stub_tool(self, mode):
        """A release tool in the clone that cuts a newer tag on origin (or breaks the clone's remote), then exits STUB_EXIT."""
        self.write(self.clone, 'pipeline/release_cli.py', STUB_TOOL)
        self.env.update(STUB_ORIGIN=self.origin, STUB_MODE=mode)

    def test_a_dry_run_that_cuts_a_newer_tag_never_syncs(self):
        self.stub_tool('cut')
        self.assertEqual((self.release('DRY_RUN=1').returncode, self.synced()), (0, []))

    def test_a_tool_that_cuts_a_tag_and_exits_5_never_syncs(self):
        self.stub_tool('cut')
        self.env['STUB_EXIT'] = '5'
        self.assertEqual((self.release().returncode, self.synced()), (2, []))

    def test_a_refusal_never_syncs(self):
        for variables in (('DRY_RUN=yes',), ('BOUNDARY=not a sha',)):
            self.assertEqual((self.release(*variables).returncode, self.synced()), (2, []))

    def test_nothing_to_release_never_syncs(self):
        self.git(self.origin, 'update-ref', 'refs/heads/next', self.main)
        self.assertEqual((self.release().returncode, self.synced()), (0, []))

    def test_a_tag_lookup_that_fails_after_a_release_prints_one_line_naming_the_sync_command_and_exits_0(self):
        self.stub_tool('break')
        run = self.release()
        self.assertEqual((run.returncode, run.stderr, self.synced()),
                         (0, 'release: tag lookup failed; run factory software release-sync\n', []))

    def test_a_sync_that_fails_after_a_cut_release_says_the_release_stands(self):
        self.env['SYNC_EXIT'] = '3'
        run = self.release()
        self.assertIn('release stands; live sync failed (exit 3): run factory software release-sync', run.stderr)

    def test_a_boundary_that_is_not_a_sha_is_refused_as_one_word(self):
        run = self.release('BOUNDARY=not a sha')
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('release refused: candidate is not the integration tip: candidate-malformed', run.stderr)
        self.assertEqual(self.git(self.origin, 'rev-parse', 'refs/heads/main'), self.main)

    def test_a_dry_run_value_other_than_empty_0_or_1_is_refused_and_nothing_is_released(self):
        """DRY_RUN=true, yes or 2 once cut a real release: anything but empty, 0 or 1 now stops the recipe before
        the tool runs, so no record is made and nothing moves."""
        for value in ('true', 'yes', '2', '01', '1 0'):
            with self.subTest(value=value):
                run = self.release('DRY_RUN=' + value)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn("release: DRY_RUN must be empty, 0 or 1, not '%s': nothing is released" % value,
                              run.stderr)
                self.assertEqual(self.records(), [])  # the tool never ran
                self.assertEqual(self.git(self.origin, 'rev-parse', 'refs/heads/main'), self.main)

    def test_a_boundary_holding_a_quote_or_a_command_is_one_argument_and_never_run(self):
        """BOUNDARY reaches the tool as it was given, one argument. A quote in it used to end the Makefile's own
        quoting, so a valid sha followed by a shell command ran that command in the release worktree; a `$(...)`
        or a backtick, given in the environment, is the tool's to refuse too."""
        for number, hostile in enumerate(("'; touch %s; '", '$(touch %s)', '`touch %s`')):
            marker = os.path.join(self.tmp, 'injected%d' % number)  # one per subtest: an earlier one's is not this one's
            with self.subTest(hostile=hostile):
                given = self.next + hostile % marker
                if '$' in hostile or '`' in hostile:  # make would expand them on its command line: the environment then
                    self.env['BOUNDARY'] = given
                    run = self.release('DRY_RUN=1')
                    self.env.pop('BOUNDARY')
                else:
                    run = self.release('DRY_RUN=1', 'BOUNDARY=' + given)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn('release refused: candidate is not the integration tip: candidate-malformed', run.stderr)
                self.assertNotIn('command not found', run.stderr)
                self.assertFalse(os.path.exists(marker), 'the shell ran what BOUNDARY held')
                self.assertEqual(self.git(self.origin, 'rev-parse', 'refs/heads/main'), self.main)

    def test_a_record_holding_a_quote_or_a_command_is_one_argument_and_never_run(self):
        """RECORD reaches --restore as it was given: a double quote in it used to end the Makefile's quoting."""
        self.protect()
        record = self.release().stdout.strip().rsplit('/', 1)[-1]
        marker = os.path.join(self.tmp, 'injected')
        run = self.release('RECORD=%s/%s"; touch %s; "' % (self.attempts(), record, marker),
                           target='release-restore')
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('release-restore failed: cannot read', run.stderr)
        self.assertNotIn('command not found', run.stderr)
        self.assertFalse(os.path.exists(marker), 'the shell ran what RECORD held')

    def docs_only_next(self):
        """next moved to main's tip plus one docs commit: a range main..next with nothing releasable. Returns the
        candidate, next's tip."""
        other = os.path.join(self.tmp, 'other')
        self.git(None, 'clone', '-q', '--branch', 'next', self.origin, other)
        self.git(other, 'reset', '-q', '--hard', self.main)
        self.write(other, 'README.md', '# Fixture\n\nA line on main.\n\nA line on next, docs only.\n')
        self.git(other, 'commit', '-q', '-am', 'docs: only a line on next')
        self.git(other, 'push', '-q', '--force', 'origin', 'next')
        return self.git(self.origin, 'rev-parse', 'refs/heads/next')

    def test_nothing_to_release_exits_0_says_so_and_keeps_no_record(self):
        """A candidate already on main (next moved back to main's tip), or a range holding no commit of a releasable
        type: neither is a refusal. `make release` says so and exits 0, nothing is merged or pushed, and no record is
        kept (none named failed); the dry run likewise. Before, both exited 2 and left a `-release-failed-` record."""
        candidate = self.docs_only_next()
        cases = ((lambda: self.git(self.origin, 'update-ref', 'refs/heads/next', self.main),
                  'candidate is already on refs/remotes/origin/main: ' + self.main),
                 (lambda: self.git(self.origin, 'update-ref', 'refs/heads/next', candidate),
                  'nothing releasable in main..' + candidate))
        for move, reason in cases:
            with self.subTest(reason=reason.split(':')[0]):
                move()
                for variables in ((), ('DRY_RUN=1',)):
                    with self.subTest(variables=variables):
                        run = self.release(*variables)
                        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
                        self.assertEqual(run.stdout, 'release: nothing to release: %s\n' % reason)
                        self.assertEqual((self.records(), self.git(self.origin, 'tag', '-l')), ([], 'v0.0.9'))
                        self.assertEqual((self.git(self.origin, 'rev-parse', 'refs/heads/main'),
                                          self.git(self.clone, 'rev-parse', 'HEAD'),
                                          self.git(self.clone, 'status', '--porcelain')), (self.main, self.main, ''))

    def test_a_merge_that_conflicts_is_aborted_and_main_is_left_as_it_was(self):
        other = os.path.join(self.tmp, 'other')
        self.git(None, 'clone', '-q', '--branch', 'next', self.origin, other)
        self.write(other, 'README.md', '# Changed on next\n')
        self.git(other, 'commit', '-q', '-am', 'feat: a change that conflicts with main')
        self.git(other, 'push', '-q', 'origin', 'next')
        run = self.release()
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('release refused: merge: Auto-merging README.md\nCONFLICT (content): Merge conflict in README.md',
                      run.stderr)
        self.assertEqual(self.git(self.origin, 'rev-parse', 'refs/heads/main'), self.main)  # not pushed
        self.assertEqual((self.git(self.clone, 'rev-parse', 'HEAD'), self.git(self.clone, 'status', '--porcelain'),
                          os.path.exists(os.path.join(self.clone, '.git', 'MERGE_HEAD'))), (self.main, '', False))
        self.assertEqual(self.records(), [self.records()[0]] if self.records() else [])  # a failed record, sealed
        self.assertEqual(self.seal(self.records()[0])['outcome'], 'failed')

    def test_a_dirty_worktree_another_branch_or_a_main_not_at_origin_is_refused_before_any_merge(self):
        tree = self.git(self.origin, 'rev-parse', 'refs/heads/main^{tree}')
        upstream = self.git(self.origin, 'commit-tree', tree, '-p', self.main, '-m', 'upstream')
        refusals = (
            ('release worktree is dirty', lambda: self.write(self.clone, 'untracked.md', 'x\n')),
            ('release worktree is not on main but on other', lambda: self.git(self.clone, 'switch', '-q', '-c', 'other')),
            ('main is not at origin/main', lambda: self.git(self.clone, 'commit', '-q', '--allow-empty', '-m', 'local')),
            ('main is not at origin/main', lambda: self.git(self.origin, 'update-ref', 'refs/heads/main', upstream)))
        for word, cause in refusals:
            with self.subTest(word):
                self.fresh_clone()
                cause()
                head, remote = (self.git(self.clone, 'rev-parse', 'HEAD'),
                                self.git(self.origin, 'rev-parse', 'refs/heads/main'))
                run = self.release()
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)  # make's status for a failed recipe
                self.assertIn('release refused: ' + word, run.stderr)
                if word == 'main is not at origin/main':  # each refusal line is whole: no sha text split from its command
                    self.assertRegex(run.stderr, r'\(([0-9a-f]{7,}) here, ([0-9a-f]{7,}) on origin\)')
                self.assertNotIn('\\', run.stderr)
                self.assertEqual((self.git(self.clone, 'rev-parse', 'HEAD'), self.git(self.origin, 'rev-parse',
                                 'refs/heads/main'), self.git(self.origin, 'tag', '-l')), (head, remote, 'v0.0.9'))  # nothing moved

    def protect(self):
        """A forge that protects both branches: main as a protected branch, next requiring Build (the candidate's
        green check run is the forge's default answer)."""
        forge.write_protection(self.forge, 'main', forge.PROTECTED)
        forge.write_protection(self.forge, 'next', {'required_status_checks': {'strict': True, 'contexts': ['Build']}})

    def test_a_protected_release_branch_is_lifted_and_restored_with_a_read_back(self):
        self.protect()
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        record = run.stdout.strip().rsplit('/', 1)[-1]
        self.assertEqual(self.seal(record)['observed']['protection'], 'restored')
        self.assertEqual(forge.read_protection(self.forge, 'main'), prot.restore_payload(forge.PROTECTED))
        with open(os.path.join(self.attempts(), record, 'release.out')) as handle:
            log = [line.split(' ', 1)[-1] for line in handle.read().splitlines()]  # without the timestamp
        self.assertEqual(log, ['required checks from the protection of next: [Build]',
                               'prepared candidate ' + self.next, 'lifted protection on main',
                               'published merge ' + self.git(self.clone, 'rev-parse', 'HEAD'), 'verified v0.1.0',
                               'restored protection; match=True'])
        # Every file of the record is the owner's alone (the appended log too), in a folder that is 0700.
        folder = os.path.join(self.attempts(), record)
        self.assertEqual({stat.S_IMODE(os.stat(os.path.join(folder, name)).st_mode) for name in os.listdir(folder)},
                         {0o600})
        self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
        with open(self.env['STUB_LOG']) as handle:
            puts = [line for line in handle.read().splitlines() if line.startswith('gh api --method PUT')]
        self.assertEqual(puts, 2 * ['gh api --method PUT repos/o/r/branches/main/protection --input -'])

    def restore(self, record):
        return self.release('RECORD=%s' % os.path.join(self.attempts(), record), target='release-restore')

    def light(self, integration):
        """main as this repository's own main is protected (LIGHT: nothing to lift); next as given: '403', or LIGHT,
        a protection that names no required check."""
        forge.write_protection(self.forge, 'main', forge.LIGHT)
        forge.write_protection(self.forge, 'next', integration)

    def test_a_main_with_nothing_to_lift_is_dried_and_released_without_a_put_and_read_back(self):
        """This repository's own shape on main, and a next whose protection names no check: the profile's checks are
        the required ones, the dry run and the release proceed, nothing is put (the stub's trace holds no write),
        and the protection read back after the release is the backup; the record names it."""
        self.light(forge.LIGHT)
        before, day = self.state(), self.today()
        run = self.release('DRY_RUN=1')
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        lines = run.stdout.splitlines()
        self.assertIn('protection on main holds nothing to lift (no review rule, admins not enforced): nothing would '
                      'be put; it would be read back after the release', lines)
        dry = lines[-1].rsplit('/', 1)[-1]
        self.assertEqual((sorted(os.listdir(os.path.join(self.attempts(), dry))), self.seal(dry)['outcome']),
                         (sorted(['protection-backup.json', 'release.out', 'seal.json']), 'dry-run'))
        self.assertEqual(self.state(), before)
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        record = '%s-release-v0.1.0' % day
        self.assertEqual(run.stdout, 'release record: %s/%s\n' % (self.attempts(), record))
        self.assertEqual(self.seal(record)['observed'], {'candidate': self.next, 'outcome': 'released',
                                                         'protection': 'nothing to lift'})
        folder = os.path.join(self.attempts(), record)
        self.assertEqual(sorted(os.listdir(folder)),
                         sorted(['protection-after.json', 'protection-backup.json', 'release.out', 'seal.json']))
        for name in ('protection-backup.json', 'protection-after.json'):  # read back after the release: the backup
            with open(os.path.join(folder, name)) as handle:
                self.assertEqual(json.load(handle), forge.LIGHT)
        with open(os.path.join(folder, 'release.out')) as handle:
            log = [line.split(' ', 1)[-1] for line in handle.read().splitlines()]  # without the timestamp
        self.assertEqual(log, [
            "required checks are the profile's [Build]: the protection of next names no required check",
            'protection present, nothing to lift (main: no review rule, admins not enforced): nothing is put; '
            'it is read back after the release',
            'prepared candidate ' + self.next,
            'published merge ' + self.git(self.clone, 'rev-parse', 'HEAD'), 'verified v0.1.0',
            'nothing to lift; protection read back after the release; match=True'])
        with open(self.env['STUB_LOG']) as handle:  # neither the dry run nor the release wrote to the protection
            self.assertEqual([line for line in handle.read().splitlines() if '--method' in line], [])
        run = self.restore(record)  # and --restore puts the backup back: no required-check rule, no review rule
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'protection restored from %s/%s\n' % (self.attempts(), record))
        self.assertEqual((forge.read_protection(self.forge, 'main')['required_status_checks'],
                          forge.read_protection(self.forge, 'main')['required_pull_request_reviews']), (None, None))

    PENDING_DAY = '2026-12-07'  # the day a release that did not end started: before today, whenever this runs

    def pending_record(self, **files):
        """A pending record under the attempts folder, named for a release of `self.next` that did not end on
        PENDING_DAY: `files` are its JSON files by name. Returns its path."""
        pending = os.path.join(self.attempts(), '%s-release-pending-%s' % (self.PENDING_DAY, self.next[:12]))
        os.makedirs(pending)
        for name, body in files.items():
            self.write(pending, name, json.dumps(body))
        return pending

    def closed(self):
        """The name a restore closes that pending record under: its own day and sha12, the word changed."""
        return '%s-release-restored-%s' % (self.PENDING_DAY, self.next[:12])

    def crashed(self, backup=forge.PROTECTED):
        """A release that crashed after its lift: main protected as `protect` does and lifted as the crash left it,
        and a pending record holding `backup` and a log that ends at the lift. Returns the record's path."""
        self.protect()
        pending = self.pending_record(**{'protection-backup.json': backup})
        self.write(pending, 'release.out', '%sT00:00:01Z lifted protection on main\n' % self.PENDING_DAY)
        forge.write_protection(self.forge, 'main', prot.lift_payload(forge.PROTECTED))
        return pending

    def refusals(self, day):
        """The records each refusal of the release, and of its dry run, leaves."""
        return ['%s-release-failed-%s' % (day, self.next[:12]), '%s-release-dryrun-failed-%s' % (day, self.next[:12])]

    def test_a_pending_record_refuses_the_release_and_the_dry_run_until_a_restore_closes_it(self):
        """A release that crashed after its lift leaves a pending record and main lifted. The next release, and its
        dry run, refuse (make's exit 2) naming the record and the restore command, and nothing moves. `make
        release-restore RECORD=` puts the protection back, reads it back equal and closes the record: what was put
        and read back is kept in it, it is sealed with the outcome restored and renamed `-release-restored-<sha12>`,
        so it refuses no longer and the release goes on."""
        pending = self.crashed()
        before, day = self.state(), self.today()
        for variables in ((), ('DRY_RUN=1',)):
            with self.subTest(variables=variables):
                run = self.release(*variables)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn('release refused: unfinished release: a release that did not end may have left main '
                             'lifted; ', run.stderr)
                self.assertIn('make release-restore RECORD=' + pending, run.stderr)
                self.assertIn('closes the record as restored when the read-back equals the backup', run.stderr)
        self.assertEqual(self.state(), before)
        self.assertEqual(forge.read_protection(self.forge, 'main'), prot.lift_payload(forge.PROTECTED))  # untouched
        self.assertEqual(self.records(), sorted([os.path.basename(pending)] + self.refusals(day)))  # a record each
        run = self.restore(pending)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'protection restored from %s; record closed as %s/%s\n'
                         % (pending, self.attempts(), self.closed()))
        self.assertEqual(forge.read_protection(self.forge, 'main'), prot.restore_payload(forge.PROTECTED))
        self.assertFalse(os.path.exists(pending))
        folder, seal = os.path.join(self.attempts(), self.closed()), self.seal(self.closed())
        kept = ['protection-after.json', 'protection-backup.json', 'protection-restore.json', 'release.out']
        self.assertEqual(sorted(os.listdir(folder)), sorted(kept + ['seal.json']))
        self.assertEqual((seal['outcome'], seal['observed']), ('restored', {
            'outcome': 'restored', 'protection': 'restored', 'record': os.path.basename(pending)}))
        self.assertEqual(seal['files'], {name: digest(os.path.join(folder, name)) for name in kept})
        with open(os.path.join(folder, 'release.out')) as handle:  # the crash's line, then the restore's
            self.assertEqual([line.split(' ', 1)[-1] for line in handle.read().splitlines()],
                             ['lifted protection on main', 'restored protection; match=True'])
        made = ('protection-restore.json', 'protection-after.json', 'release.out', 'seal.json')  # the tool's files
        for name in made:
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, name)).st_mode), 0o600, name)
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        released = run.stdout.strip().rsplit('/', 1)[-1]
        self.assertEqual((released, self.seal(released)['observed']['protection']),
                         ('%s-release-v0.1.0' % day, 'restored'))
        self.assertEqual(self.records(), sorted([self.closed(), released] + self.refusals(day)))

    def test_a_restore_of_a_pending_record_that_does_not_read_back_exits_6_and_leaves_it_pending(self):
        """A forge that keeps no PUT (GH_FORGE_DROP_PUT): the read-back is a 404, the tool's exit is 6 (make's own is
        2), and the record stays on the pending name as it was, unsealed, still refusing the release. The same
        command on a forge that keeps the PUT closes it."""
        pending = self.crashed()
        self.env['GH_FORGE_DROP_PUT'] = '1'
        run = self.restore(pending)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('RESTORE MISMATCH (exit 6): restore did not read back: main: the forge answers 404: the branch '
                      'is not protected', run.stderr)
        self.assertIn('Error 6', run.stderr)
        self.assertEqual((os.path.isdir(pending), sorted(os.listdir(pending)), self.records()),
                         (True, ['protection-backup.json', 'release.out'], [os.path.basename(pending)]))
        run = self.release()
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('make release-restore RECORD=' + pending, run.stderr)
        self.env.pop('GH_FORGE_DROP_PUT')
        run = self.restore(pending)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertFalse(os.path.exists(pending))
        self.assertTrue(os.path.isdir(os.path.join(self.attempts(), self.closed())))
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)

    def test_a_pending_record_with_nothing_to_lift_is_closed_by_the_restore_that_puts_it_back(self):
        """A release that did not end after it kept a protection with nothing to lift (this repository's own main's
        shape): the restore puts that backup back as it was, reads it back equal and closes the record."""
        self.light(forge.LIGHT)
        pending = self.pending_record(**{'protection-backup.json': forge.LIGHT})
        self.write(pending, 'release.out', '%sT00:00:01Z protection present, nothing to lift (main: no review rule, '
                                             'admins not enforced): nothing is put; it is read back after the release\n'
                      % self.PENDING_DAY)
        run = self.restore(pending)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'protection restored from %s; record closed as %s/%s\n'
                         % (pending, self.attempts(), self.closed()))
        self.assertEqual(forge.read_protection(self.forge, 'main'), prot.restore_payload(forge.LIGHT))
        self.assertEqual(self.seal(self.closed())['observed'], {
            'outcome': 'restored', 'protection': 'restored', 'record': os.path.basename(pending)})
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(self.seal(run.stdout.strip().rsplit('/', 1)[-1])['observed']['protection'], 'nothing to lift')

    def test_a_pending_record_whose_protection_was_unavailable_is_closed_with_nothing_to_restore(self):
        """A release that did not end on a forge that could not protect main: its record says so and holds no backup.
        The restore has nothing to put, says so, and closes the record all the same; the release goes on."""
        forge.write_protection(self.forge, 'next', {'required_status_checks': {'strict': True, 'contexts': ['Build']}})
        pending = self.pending_record(**{'protection-unavailable.json':
                                         {'branch': 'main', 'reason': 'main: ' + UPGRADE}})
        run = self.restore(pending)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'nothing to restore from %s: protection was unavailable (main: %s); record closed '
                                    'as %s/%s\n' % (pending, UPGRADE, self.attempts(), self.closed()))
        self.assertFalse(os.path.exists(self.env['STUB_LOG']))  # the forge was asked nothing: no PUT
        self.assertEqual(sorted(os.listdir(os.path.join(self.attempts(), self.closed()))),
                         sorted(['protection-unavailable.json', 'release.out', 'seal.json']))
        self.assertEqual(self.seal(self.closed())['observed'], {
            'outcome': 'restored', 'protection': 'unavailable', 'record': os.path.basename(pending)})
        run = self.release()
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(self.seal(run.stdout.strip().rsplit('/', 1)[-1])['observed']['protection'], 'unavailable')

    def test_release_restore_of_a_record_that_ended_leaves_it_as_it_was(self):
        """A released record is sealed: its protection is put back, and no file of it changes and nothing is renamed."""
        self.protect()
        record = self.release().stdout.strip().rsplit('/', 1)[-1]
        before = self.files_of(record)
        forge.write_protection(self.forge, 'main', '404')
        run = self.restore(record)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'protection restored from %s/%s\n' % (self.attempts(), record))
        self.assertEqual(forge.read_protection(self.forge, 'main'), prot.restore_payload(forge.PROTECTED))
        self.assertEqual(self.files_of(record), before)
        self.assertEqual(self.records(), [record])

    def test_release_restore_puts_a_record_s_protection_back_and_reads_it(self):
        self.protect()
        record = self.release().stdout.strip().rsplit('/', 1)[-1]
        forge.write_protection(self.forge, 'main', '404')  # the protection is lost: the record's backup restores it
        run = self.restore(record)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'protection restored from %s/%s\n' % (self.attempts(), record))
        self.assertEqual(forge.read_protection(self.forge, 'main'), prot.restore_payload(forge.PROTECTED))

    def test_release_restore_says_when_the_record_had_no_protection_to_restore(self):
        record = self.release().stdout.strip().rsplit('/', 1)[-1]
        run = self.restore(record)
        self.assertEqual((run.returncode, run.stderr), (0, ''), run.stdout)
        self.assertEqual(run.stdout, 'nothing to restore from %s/%s: protection was unavailable (main: %s)\n'
                         % (self.attempts(), record, UPGRADE))

    def test_release_restore_of_a_mismatching_read_back_exits_6(self):
        self.protect()
        record = self.release().stdout.strip().rsplit('/', 1)[-1]
        forge.write_protection(self.forge, 'main', dict(forge.PROTECTED, enforce_admins={'enabled': False}))
        self.env['GH_FORGE_DROP_PUT'] = '1'  # a forge that keeps no PUT: the read back is what was stored
        run = self.restore(record)
        # make's own exit is 2 for any failed recipe; the tool's 6 is in its error line.
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('RESTORE MISMATCH (exit 6): restore did not read back: main: the forge answers 404: the branch '
                      'is not protected', run.stderr)
        self.assertIn('Error 6', run.stderr)

    def test_a_failed_release_workflow_is_recorded_failed_and_the_protection_restored(self):
        self.protect()
        self.env['GH_RUNS'] = json.dumps({'workflow_runs': [
            {'name': 'Release', 'status': 'completed', 'conclusion': 'failure'}]})
        run = self.release()
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn('release refused: Release workflow concluded failure', run.stderr)
        record = self.records()[0]
        self.assertEqual((record, self.seal(record)['observed']['protection']), (
            '%s-release-failed-%s' % (self.today(), self.next[:12]), 'restored'))
        self.assertEqual(forge.read_protection(self.forge, 'main')['enforce_admins'], True)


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
        # The checks that gate a merge are the pull request workflow's jobs bar the admission result (not required yet:
        # branch protection is the owner's). The push workflow reports every one of them, so a pushed tip carries each
        # context `next` requires; only its `Test (` jobs make a red next (`next_red.sh`), `PR body` does not.
        self.assertEqual(set(checks['required']), (job_names(workflow('ci.yml')) | job_names(workflow(BODY_FILE)) | job_names(workflow(POLICY_FILE))) - {'Merge Admission Result'})
        self.assertEqual(job_names(workflow('ci-next.yml')), set(checks['required']))
        self.assertEqual({name for name in job_names(workflow('ci-next.yml')) if name.startswith(checks['red_job_prefix'])},
                         {name for name in checks['required'] if name.startswith(checks['red_job_prefix'])})
        self.assertIn('PR body', checks['required'])
        self.assertIn('PR policy', checks['required'])

    def test_the_review_bar_says_deliveries_run_at_once_as_the_repository_rule_does(self):
        with open(PROFILE, 'rb') as handle:
            review = tomllib.load(handle)['review']
        with open(os.path.join(ROOT, 'AGENTS.md'), encoding='utf-8') as handle:
            rules = ' '.join(handle.read().split())
        bar = ' '.join(review['bar'].split())
        self.assertIn('Several deliveries may run at once.', rules)
        self.assertTrue(bar.endswith(' ' + AT_ONCE), bar)
        self.assertIn('block the merge', bar)
        for key, value in review.items():
            if isinstance(value, str):
                self.assertNotIn('one pull request at a time', ' '.join(value.split()).lower(), key)

    def test_the_gates_job_reports_gate_integrity_and_profile_compat_as_copies_of_their_precheck_gates(self):
        with open(PROFILE, 'rb') as handle:
            gates = tomllib.load(handle)['gates']
        for name in ('gate-integrity', 'profile-compat'):
            with self.subTest(gate=name):
                ci = [gate for gate in gates if gate['name'] == name and gate['phase'] == 'ci']
                self.assertEqual(len(ci), 1, name)
                precheck = next(gate for gate in gates if gate['name'] == name and gate['phase'] == 'precheck')
                self.assertEqual((ci[0].get('job'), ci[0]['blocking'], ci[0].get('timeout')), ('gates', False, 120))
                self.assertEqual([ci[0][key] for key in ('argv', 'trusted', 'trusted_from')],
                                 [precheck[key] for key in ('argv', 'trusted', 'trusted_from')])

    def test_the_gates_job_runs_the_two_reported_gates_before_adr_and_the_icm_row_stays_one(self):
        with open(PROFILE, 'rb') as handle:
            gates = tomllib.load(handle)['gates']
        self.assertEqual([gate['name'] for gate in gates if gate['phase'] == 'ci' and gate.get('job') == 'gates'],
                         ['gate-integrity', 'profile-compat', 'adr'])
        self.assertNotIn('research', [gate['name'] for gate in gates if gate['phase'] == 'ci'])
        self.assertEqual([gate['name'] for gate in gates].count('icm'), 1)


class TrackedTest(unittest.TestCase):
    def test_the_new_files_and_the_release_bot_s_files_are_not_ignored(self):
        for path in NEW_FILES + BOT_FILES:
            ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', path]).returncode
            self.assertEqual(ignored, 1, path)


if __name__ == '__main__':
    unittest.main()
