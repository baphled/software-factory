"""next_red.sh against a stub gh, and ship.sh's use of it: only a completed Test (...) job that failed or timed
out on the exact next head blocks a new-mode ship; Build, cancelled, queued and missing runs never block; an
unreadable API exits 2; amend mode never checks; FLOWSTATE_REPAIR_NEXT records an explicit bypass. No GitHub."""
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
RUN = {'id': 7, 'path': '.github/workflows/ci-next.yml', 'created_at': '2026-12-01T19:00:00Z',
       'html_url': 'https://github.com/baphled/FlowState/actions/runs/7'}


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

    def check(self, runs_json, jobs_json='{"jobs":[]}', fail=False):
        env = dict(os.environ, PATH=self.tmp + ':' + os.environ['PATH'], STUB_DIR=self.tmp,
                   RUNS=runs_json, JOBS=jobs_json, GH_FAIL='1' if fail else '')
        return subprocess.run(['bash', os.path.join(HERE, 'next_red.sh'), 'abc123'], env=env,
                              capture_output=True, text=True, timeout=30)

    def test_a_failed_test_job_blocks(self):
        self.assertEqual(self.check(runs(RUN), jobs(('Test (macos-latest)', 'failure'))).returncode, 1)

    def test_the_failed_job_and_run_are_named(self):
        err = self.check(runs(RUN), jobs(('Test (macos-latest)', 'failure'))).stderr
        self.assertIn('Test (macos-latest)', err)

    def test_a_timed_out_test_job_blocks(self):
        self.assertEqual(self.check(runs(RUN), jobs(('Test (windows-latest)', 'timed_out'))).returncode, 1)

    def test_a_failed_build_with_a_cancelled_macos_job_passes(self):
        result = self.check(runs(RUN), jobs(('Build', 'failure'), ('Test (macos-latest)', 'cancelled')))
        self.assertEqual(result.returncode, 0)

    def test_no_completed_run_passes(self):
        self.assertEqual(self.check(runs()).returncode, 0)

    def test_a_run_of_another_workflow_is_ignored(self):
        other = dict(RUN, path='.github/workflows/security.yml')
        self.assertEqual(self.check(runs(other), jobs(('Test (x)', 'failure'))).returncode, 0)

    def test_an_unreadable_api_exits_two(self):
        self.assertEqual(self.check(runs(RUN), fail=True).returncode, 2)

    def test_only_completed_push_runs_of_the_head_are_asked_for(self):
        self.check(runs())
        with open(os.path.join(self.tmp, 'calls.log')) as handle:
            self.assertIn('head_sha=abc123&event=push&status=completed', handle.read())


class ShipUsesNextRedTest(unittest.TestCase):
    def test_new_mode_calls_the_check_before_committing(self):
        with open(os.path.join(HERE, 'ship.sh')) as handle:
            text = handle.read()
        self.assertLess(text.index('next_red.sh'), text.index('make ai-commit'))

    def test_amend_mode_skips_the_check(self):
        with open(os.path.join(HERE, 'ship.sh')) as handle:
            text = handle.read()
        self.assertIn('if [[ $mode != amend ]]', text[text.index('next_red.sh') - 400:text.index('next_red.sh')])

    def test_the_repair_bypass_is_recorded(self):
        with open(os.path.join(HERE, 'ship.sh')) as handle:
            self.assertIn('next-red-repair.txt', handle.read())


if __name__ == '__main__':
    unittest.main()
