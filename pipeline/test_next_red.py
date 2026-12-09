"""next_red.sh against a stub gh: only a completed Test (...) job that failed or timed out on the exact next head
blocks a new-mode ship; Build, cancelled, queued and missing runs never block; an unreadable API exits 2. The script
names no project: the repository is an argument (owner/name) with no default, and the hint names the repair variable
only when the script is given it. ship.sh's use of it (the repository and the variable from the profile, the repair
recorded) is in test_ship_sh.py. No GitHub."""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GH = r'''#!/bin/bash
echo "gh $*" >> "$STUB_DIR/calls.log"
[[ -n ${GH_FAIL:-} ]] && { echo "HTTP 502" >&2; exit 1; }
case "$*" in
  *"/jobs"*) printf '%s' "$JOBS";;
  *"actions/runs?"*) printf '%s' "$RUNS";;
esac
'''
REPO = 'example/blank'
URL = 'https://github.com/example/blank/actions/runs/7'
RUN = {'id': 7, 'path': '.github/workflows/ci-next.yml', 'created_at': '2026-12-01T19:00:00Z', 'html_url': URL}
USAGE = 'usage: next_red.sh SHA REPO [REPAIR_ENV]'
# What the profile says (ship.sh's factory_load exports it): the workflow whose push runs count, the prefix of the
# jobs whose failure stops new work, and the integration branch the messages name.
PROFILE = {'FACTORY_CHECKS_WORKFLOW': '.github/workflows/ci-next.yml', 'FACTORY_CHECKS_RED_JOB_PREFIX': 'Test (',
           'FACTORY_REPOSITORY_INTEGRATION_BRANCH': 'next'}


def runs(*items):
    return json.dumps({'workflow_runs': list(items)})


def jobs(*pairs):
    return json.dumps({'jobs': [{'name': n, 'conclusion': c} for n, c in pairs]})


class NextRedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='next-red-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        gh = os.path.join(self.tmp, 'gh')
        with open(gh, 'w') as handle:
            handle.write(GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)

    def check(self, *args, runs_json='{"workflow_runs": []}', jobs_json='{"jobs":[]}', fail=False, profile=PROFILE):
        """Run next_red.sh for the head abc123 with args after it, under the profile's values (profile)."""
        env = {key: value for key, value in os.environ.items() if not key.startswith('FACTORY_')}
        env.update(profile, PATH=self.tmp + ':' + os.environ['PATH'], STUB_DIR=self.tmp,
                   RUNS=runs_json, JOBS=jobs_json, GH_FAIL='1' if fail else '')
        return subprocess.run(['bash', os.path.join(HERE, 'next_red.sh'), 'abc123', *args], env=env,
                              capture_output=True, text=True, timeout=30)

    def calls(self):
        with open(os.path.join(self.tmp, 'calls.log')) as handle:
            return handle.read()

    def test_a_failed_test_job_blocks(self):
        self.assertEqual(self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Test (macos-latest)', 'failure')))
                         .returncode, 1)

    def test_the_failed_job_and_run_are_named(self):
        err = self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Test (macos-latest)', 'failure'))).stderr
        self.assertIn('Test (macos-latest)', err)
        self.assertIn('NEXT IS RED at abc123 (%s):' % URL, err)

    def test_the_hint_names_the_repair_variable_only_when_the_script_is_given_it(self):
        red = dict(runs_json=runs(RUN), jobs_json=jobs(('Test (macos-latest)', 'failure')))
        self.assertIn('Repair next in its own PR first.\n', self.check(REPO, **red).stderr)
        self.assertNotIn('BLANK_REPAIR_TRUNK', self.check(REPO, **red).stderr)
        self.assertIn('Repair next in its own PR first; ship that PR with BLANK_REPAIR_TRUNK=%s.\n' % URL,
                      self.check(REPO, 'BLANK_REPAIR_TRUNK', **red).stderr)

    def test_a_timed_out_test_job_blocks(self):
        self.assertEqual(self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Test (windows-latest)', 'timed_out')))
                         .returncode, 1)

    def test_a_failed_build_with_a_cancelled_macos_job_passes(self):
        result = self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Build', 'failure'), ('Test (macos-latest)',
                                                                                          'cancelled')))
        self.assertEqual(result.returncode, 0)

    def test_no_completed_run_passes(self):
        self.assertEqual(self.check(REPO).returncode, 0)

    def test_a_run_of_another_workflow_is_ignored(self):
        other = dict(RUN, path='.github/workflows/security.yml')
        self.assertEqual(self.check(REPO, runs_json=runs(other), jobs_json=jobs(('Test (x)', 'failure'))).returncode, 0)

    def test_the_workflow_the_job_prefix_and_the_branch_are_the_profiles(self):
        """Another project: its workflow, its job names and its branch (job scripts-run-profile)."""
        other = {'FACTORY_CHECKS_WORKFLOW': '.github/workflows/trunk.yml', 'FACTORY_CHECKS_RED_JOB_PREFIX': 'Unit (',
                 'FACTORY_REPOSITORY_INTEGRATION_BRANCH': 'trunk'}
        run = dict(RUN, path='.github/workflows/trunk.yml')
        result = self.check(REPO, 'BLANK_REPAIR', runs_json=runs(run), jobs_json=jobs(('Unit (linux)', 'failure')),
                            profile=other)
        self.assertEqual((result.returncode, result.stderr),
                         (1, 'TRUNK IS RED at abc123 (%s):\n  Unit (linux): failure\n'
                             'Repair trunk in its own PR first; ship that PR with BLANK_REPAIR=%s.\n' % (URL, URL)))

    def test_the_first_project_s_workflow_and_job_names_are_nothing_to_another_project(self):
        other = dict(PROFILE, FACTORY_CHECKS_WORKFLOW='.github/workflows/trunk.yml',
                     FACTORY_CHECKS_RED_JOB_PREFIX='Unit (')
        self.assertEqual(self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Test (x)', 'failure')),
                                    profile=other).returncode, 0)

    def test_a_profile_without_the_values_is_unreadable_not_red(self):
        for name in PROFILE:
            with self.subTest(name=name):
                result = self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Test (x)', 'failure')),
                                    profile={key: value for key, value in PROFILE.items() if key != name})
                self.assertEqual((result.returncode, name in result.stderr), (2, True))

    def test_an_empty_job_prefix_means_every_job_of_the_workflow(self):
        result = self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Build', 'failure')),
                            profile=dict(PROFILE, FACTORY_CHECKS_RED_JOB_PREFIX=''))
        self.assertEqual((result.returncode, result.stderr.splitlines()[1:2]), (1, ['  Build: failure']))

    def test_an_empty_job_prefix_with_no_failed_job_is_not_red(self):
        result = self.check(REPO, runs_json=runs(RUN), jobs_json=jobs(('Build', 'success')),
                            profile=dict(PROFILE, FACTORY_CHECKS_RED_JOB_PREFIX=''))
        self.assertEqual((result.returncode, result.stderr), (0, ''))

    def test_an_unreadable_api_exits_two(self):
        self.assertEqual(self.check(REPO, runs_json=runs(RUN), fail=True).returncode, 2)

    def test_only_completed_push_runs_of_the_head_are_asked_for_on_the_repository_given(self):
        self.check(REPO)
        self.assertEqual(self.calls(), 'gh api repos/example/blank/actions/runs?head_sha=abc123&event=push'
                                     '&status=completed&per_page=50\n')

    def test_without_a_repository_it_is_usage_and_nothing_is_asked(self):
        result = self.check()
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn(USAGE, result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.log')))


class ShipUsesNextRedTest(unittest.TestCase):
    """ship.sh hands next_red.sh the repository and the repair variable of the profile, and records the repair in
    the profile's note: none of the three is named in the script (their use is recorded in test_ship_sh.py)."""

    def setUp(self):
        with open(os.path.join(HERE, 'ship.sh')) as handle:
            self.text = handle.read()

    def test_new_mode_calls_the_check_before_committing(self):
        self.assertLess(self.text.index('next_red.sh'), self.text.index('factory_command commit'))

    def test_amend_mode_skips_the_check(self):
        self.assertIn('if [[ $mode != amend ]]', self.text[self.text.index('next_red.sh') - 400:
                                                        self.text.index('next_red.sh')])

    def test_the_repository_the_repair_variable_and_the_note_are_the_profiles(self):
        call = [line.strip() for line in self.text.split('\n') if '"$L/next_red.sh"' in line]
        self.assertEqual(call, ['red_rc=0; "$L/next_red.sh" "$BASE" "$FACTORY_REPOSITORY_SLUG" '
                                '"$FACTORY_CHECKS_REPAIR_ENV" || red_rc=$?'])
        self.assertIn('${!FACTORY_CHECKS_REPAIR_ENV:-}', self.text)
        self.assertIn('"$A/$FACTORY_CHECKS_REPAIR_NOTE"', self.text)


if __name__ == '__main__':
    unittest.main()
