"""wait-merge.sh on the blank profile (pipeline/testdata/blank-profile.toml), on a throwaway project: exit 0 only
when merged, 4 when never merged, 5 on a persistent failed admission status, 6 on an open review conversation (named).
The script names no project: the repository, the admission status it polls, the publisher, the checks that gate the
merge (checks.required), the log patterns of a failed check (checks.real_failure, checks.infrastructure) and the
merge command (commands.merge; the blank profile's is empty, the built-in `gh pr merge PR --merge`) come from the
profile of the worktree's project, so here `gh` is asked about example/blank for the status `blank/admission`, and
the publisher is not asked about at all (the blank profile has none). The project is a bare clone with one worktree, its
trunk holding the blank profile and its home naming that commit; review_threads.sh is linked where the profile says
the scripts are, as install.sh links them. Nothing here reaches GitHub or a user unit."""
import fcntl
import gc
import hashlib
import json
import os
import pathlib
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
import warnings

import test_support

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'wait-merge.sh')
PROFILE = os.path.join(HERE, 'testdata', 'blank-profile.toml')
SLUG = 'example/blank'

GH = r'''#!/bin/bash
echo "gh $*" >> "$STUB_DIR/calls.log"
case "$1 $2" in
  "api graphql") printf '%s' "$THREADS";;
  "pr checks") printf '%b' "${CHECKS-Lint & Format\tpass\nTest (ubuntu-latest)\tpass\nBuild\tpass\n}";;
  "pr merge")
    # As the forge does: refused unless the status read last was success; MERGE_REFUSALS refuses the first n merges.
    left=$(cat "$STUB_DIR/refusals" 2>/dev/null || echo 0)
    if [[ $left -gt 0 ]]; then echo $((left - 1)) > "$STUB_DIR/refusals"; echo "gh: merge refused" >&2; exit 1; fi
    if [[ $(cat "$STUB_DIR/last_state" 2>/dev/null) != success ]]; then echo "gh: not mergeable" >&2; exit 1; fi
    touch "$STUB_DIR/merged"; echo "gh merged $*";;
  "run list") echo 11;;
  "run view") if [[ "$*" == *"--json jobs"* ]]; then printf '%b' "$JOBS"; else printf '%s\n' "$RUN_LOG"; fi;;
  "run cancel") ;;
  "run rerun") ;;
  "pr view")
    if [[ "$*" == *headRefOid* ]]; then [[ -e $STUB_DIR/merged ]] && echo "MERGED ${PR_HEAD:-$HEAD}" || echo "OPEN ${PR_HEAD:-$HEAD}"
    elif [[ "$*" == *"--json state --jq .state"* ]]; then [[ -e $STUB_DIR/merged ]] && echo MERGED || echo OPEN
    else [[ -e $STUB_DIR/merged ]] && echo "MERGED $HEAD" || echo "OPEN "; fi;;
  "api repos/example/blank/commits/$HEAD/status")
    case "$*" in
      *'[0].description'*) echo "$ADMISSION_DESCRIPTION";;
      *'[0].state'*)
        # STATES, when set, is a file of one state per line: each read takes the next, the last one stays.
        if [[ -s $STUB_DIR/states ]]; then
          state=$(head -n 1 "$STUB_DIR/states")
          [[ $(wc -l < "$STUB_DIR/states") -gt 1 ]] && sed -i 1d "$STUB_DIR/states"
        else state=$ADMISSION_STATE; fi
        echo "$state" > "$STUB_DIR/last_state"; echo "$state";;
    esac;;
  *) echo "gh stub: no answer for: $*" >&2; exit 1;;
esac
exit 0
'''
LAND = '#!/bin/bash\necho "land $*" >> "$STUB_DIR/land.log"\ntouch "$STUB_DIR/merged"\necho "landed $*"\n'


def write_executable(path, body):
    with open(path, 'w') as handle:
        handle.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def profile_text():
    """The blank profile as it is."""
    with open(PROFILE) as handle:
        return handle.read()


class ProfileTextTest(unittest.TestCase):
    """The profile is read at import (EscapedContextTest.PROFILE_TEXT): no file is left for the finalizer to close,
    which under -W error is an exception raised at import."""

    def test_the_blank_profile_is_read_closed(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter('always')
            profile_text()
            gc.collect()
        self.assertEqual([str(warning.message) for warning in seen if issubclass(warning.category, ResourceWarning)],
                         [])


class WaitMergeTest(unittest.TestCase):
    PROFILE_TEXT = None  # the blank profile as it is
    CONTEXT = 'blank/admission'  # its admission context

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='wait-merge-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = os.path.join(self.tmp, 'home')
        self.bindir = os.path.join(self.tmp, 'bin')
        self.links = os.path.join(self.home, '.cache', 'factory')  # the blank profile's paths.links
        for folder in (self.home, self.bindir, self.links):
            os.makedirs(folder)
        write_executable(os.path.join(self.bindir, 'gh'), GH)
        write_executable(os.path.join(self.bindir, 'sleep'), '#!/bin/bash\nexit 0\n')
        write_executable(os.path.join(self.links, 'review_threads.sh'),
                         '#!/bin/bash\n# A link, as install.sh makes it: the real script beside wait-merge.sh.\n'
                         'exec %s "$@"\n' % os.path.join(HERE, 'review_threads.sh'))
        self.project(self.PROFILE_TEXT)

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], env=self.env(),
                              capture_output=True, text=True, check=True).stdout.strip()

    def project(self, profile):
        """A project with the given profile (the blank profile by default): origin.git holds trunk with
        factory.toml; project.git is a bare clone of it with the worktree wt; its home names that commit."""
        origin, seed, root, wt = (os.path.join(self.tmp, name) for name in ('origin.git', 'seed', 'project.git', 'wt'))
        self.wt = wt
        self.git('init', '-q', '--bare', '-b', 'trunk', origin)
        self.git('init', '-q', '-b', 'trunk', seed)
        with open(PROFILE) as handle, open(os.path.join(seed, 'factory.toml'), 'w') as target:
            target.write(profile if profile is not None else handle.read())
        self.git('-C', seed, 'add', '-A')
        self.git('-C', seed, 'commit', '-q', '-m', 'the profile')
        self.git('-C', seed, 'push', '-q', origin, 'trunk')
        self.git('clone', '-q', '--bare', origin, root)
        self.git('-C', root, 'config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/origin/*')
        self.git('-C', root, 'fetch', '-q', 'origin')
        self.git('-C', root, 'worktree', 'add', '-q', wt, 'trunk')
        self.head = self.git('-C', wt, 'rev-parse', 'HEAD')
        os.makedirs(os.path.join(wt, 'tools'))
        write_executable(os.path.join(wt, 'tools', 'land.sh'), LAND)
        home = os.path.join(root, '.factory')
        os.mkdir(home, 0o700)
        with open(os.path.join(home, '.gitignore'), 'w') as handle:
            handle.write('*\n')
        with open(os.path.join(home, 'source.toml'), 'w') as handle:
            handle.write('ref = "%s"\n' % self.git('-C', origin, 'rev-parse', 'refs/heads/trunk'))

    def env(self, **extra):
        env = {'HOME': self.home, 'PATH': self.bindir + ':' + os.defpath, 'STUB_DIR': self.tmp, 'HEAD': getattr(self, 'head', ''),
               'THREADS': '', 'ADMISSION_STATE': 'success', 'ADMISSION_DESCRIPTION': 'admitted',
               'WAIT_MERGE_POLL': '0', 'WAIT_MERGE_ITERS': '40', 'LC_ALL': 'C.UTF-8'}
        env.update(extra)
        return env

    def run_script(self, state='success', description='admitted', iters=40, threads='', slug='', **extra):
        return subprocess.run(['bash', SCRIPT, self.wt, '7', slug], capture_output=True, text=True, timeout=60,
                              env=self.env(ADMISSION_STATE=state, ADMISSION_DESCRIPTION=description,
                                           WAIT_MERGE_ITERS=str(iters), THREADS=threads, **extra))

    def merge_calls(self):
        return [call for call in self.calls() if call.startswith('gh pr merge')]

    def states(self, *states, refusals=0):
        """The admission state read by each call of the stub, in order (the last one stays), and how many of the
        first merges the forge refuses."""
        with open(os.path.join(self.tmp, 'states'), 'w') as handle:
            handle.write('\n'.join(states) + '\n')
        with open(os.path.join(self.tmp, 'refusals'), 'w') as handle:
            handle.write(str(refusals))

    def calls(self):
        with open(os.path.join(self.tmp, 'calls.log')) as handle:
            return handle.read().splitlines()

    def test_merged_path_exits_zero(self):
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout.strip().splitlines()[-1]), (0, 'MERGED ' + self.head))

    def test_the_repository_and_the_status_are_the_profiles(self):
        """No name of a project in the script: the status is asked for on the profile's repository, under the
        profile's context, and the publisher is left alone (the profile names none)."""
        self.run_script()
        status = [call for call in self.calls() if '/status --jq ' in call]
        self.assertEqual(sorted(set(call.split(' --jq ')[1] for call in status)), [
            '[.statuses[]|select(.context=="%s")][0].description // ""' % self.CONTEXT,
            '[.statuses[]|select(.context=="%s")][0].state // "unknown"' % self.CONTEXT])
        self.assertTrue(all(call.startswith('gh api repos/%s/commits/%s/status --jq ' % (SLUG, self.head))
                            for call in status), status)
        self.assertFalse([call for call in self.calls() if 'systemctl' in call or 'journalctl' in call])

    def test_an_open_review_conversation_stops_with_six_and_is_named(self):
        result = self.run_script(threads='Copilot a.py:3 finding\n')
        self.assertEqual(result.returncode, 6)
        self.assertIn('Copilot a.py:3', result.stderr)
        graphql = [call for call in self.calls() if call.startswith('gh api graphql')]
        self.assertEqual(len(graphql), 1)  # the one poll before the merge
        self.assertIn(' -f o=example -f n=blank -F p=7 --jq ', graphql[0])

    def test_never_merging_exits_four_with_a_reason(self):
        result = self.run_script('pending', 'rescanning', iters=5)
        self.assertEqual(result.returncode, 4)
        self.assertIn('NOT MERGED after 5 polls', result.stderr)

    def test_persistent_admission_failure_exits_five_with_the_description(self):
        result = self.run_script('failure', 'record hash mismatch')
        self.assertEqual(result.returncode, 5)
        self.assertIn('record hash mismatch', result.stderr)

    def test_a_short_admission_failure_does_not_stop_the_wait(self):
        result = self.run_script('failure', 'rescanning', iters=19)
        self.assertEqual(result.returncode, 4)


class FlappingAdmissionTest(WaitMergeTest):
    """The publisher's status flapped pending/success on a ~20 s cycle with success for ~4 s (2026-12-16, PR 160), so
    a 15 s poll never saw success. The stub's forge refuses a merge unless the status read last was success."""

    def test_a_success_between_two_polls_is_caught_by_the_short_retry_while_pending(self):
        self.states('pending', 'pending', 'pending', 'success')
        result = self.run_script(iters=1, WAIT_MERGE_POLL='5', WAIT_MERGE_RETRY='1')
        self.assertEqual((result.returncode, result.stdout.strip().splitlines()[-1]), (0, 'MERGED ' + self.head))
        self.assertEqual(len(self.merge_calls()), 1)

    def test_the_retry_is_bounded_by_the_poll_and_the_timeout(self):
        self.states('pending')
        result = self.run_script(iters=2, WAIT_MERGE_POLL='3', WAIT_MERGE_RETRY='1')
        status = [call for call in self.calls() if '[0].state' in call]
        self.assertEqual((result.returncode, len(status), self.merge_calls()), (4, 2 + 2 * 3, []))

    def test_a_pending_after_a_seen_success_tries_the_merge_again(self):
        self.states('success', 'pending', 'success', refusals=1)  # refused once; the pending poll in between
        result = self.run_script(iters=4)
        self.assertEqual((result.returncode, len(self.merge_calls())), (0, 3))  # success, pending (tried), success

    def test_a_pending_without_a_seen_success_never_runs_the_merge(self):
        self.states('pending')
        self.assertEqual((self.run_script(iters=4).returncode, self.merge_calls()), (4, []))

    def test_a_failure_never_merges_even_after_a_success_was_seen(self):
        self.states('success', 'failure', refusals=99)
        result = self.run_script(iters=5, WAIT_MERGE_POLL='3')
        self.assertEqual((result.returncode, len(self.merge_calls())), (4, 1))  # only the one on the success

    def test_a_failure_in_the_retry_window_never_merges(self):
        self.states('pending', 'failure', 'failure', 'failure')
        result = self.run_script(iters=1, WAIT_MERGE_POLL='3')
        self.assertEqual((result.returncode, self.merge_calls()), (4, []))

    def test_a_retry_never_runs_when_a_required_check_is_not_passing(self):
        self.states('pending', 'success')
        result = self.run_script(iters=1, WAIT_MERGE_POLL='3', CHECKS='unit\tpending\n')
        self.assertEqual((result.returncode, self.merge_calls()), (4, []))


class AlreadyMergedTest(WaitMergeTest):
    """A PR merged by hand or by another process: the wait ends at once when the merged head is the one waited for."""

    def merged_by_hand(self):
        open(os.path.join(self.tmp, 'merged'), 'w').close()

    def test_a_pr_merged_at_the_head_exits_zero_at_once_without_polling_or_merging(self):
        self.merged_by_hand()
        result = self.run_script('pending', 'rescanning')
        self.assertEqual((result.returncode, result.stdout.strip().splitlines()[-1]), (0, 'MERGED ' + self.head))
        self.assertEqual([call for call in self.calls() if call.startswith(('gh pr checks', 'gh pr merge'))
                          or '/status' in call], [])
        self.assertIn('already MERGED at ' + self.head, result.stderr)

    def test_a_pr_merged_at_another_head_exits_seven_and_names_both(self):
        self.merged_by_hand()
        other = 'f' * 40
        result = self.run_script(PR_HEAD=other)
        self.assertEqual((result.returncode, result.stdout), (7, ''))
        self.assertIn('MERGED at head %s, not at %s' % (other, self.head), result.stderr)
        self.assertEqual(self.merge_calls(), [])

    def test_a_pr_merged_while_waiting_ends_the_wait_at_the_next_poll(self):
        self.states('pending')
        sleeper = os.path.join(self.bindir, 'sleep')
        base_merged = os.path.join(self.tmp, 'merged')
        write_executable(sleeper, '#!/bin/bash\ntouch "%s"\nexit 0\n' % base_merged)  # merged by hand during the sleep
        result = self.run_script(iters=5)
        self.assertEqual((result.returncode, result.stdout.strip().splitlines()[-1]), (0, 'MERGED ' + self.head))
        self.assertEqual(self.merge_calls(), [])

    def test_a_merged_pr_whose_merge_commit_cannot_be_read_is_not_exit_zero_with_an_empty_line(self):
        self.merged_by_hand()
        with open(os.path.join(self.bindir, 'gh')) as handle:
            text = handle.read()
        write_executable(os.path.join(self.bindir, 'gh'),
                         text.replace('#!/bin/bash\n', '#!/bin/bash\n[[ "$*" == *state,mergeCommit* ]] && exit 1\n', 1))
        result = self.run_script()
        self.assertEqual((result.returncode, result.stdout.count('MERGED')), (4, 0))

    def test_a_fractional_poll_keeps_the_plain_sleep(self):
        self.states('pending')
        result = self.run_script(iters=1, WAIT_MERGE_POLL='0.5')
        self.assertEqual((result.returncode, 'arithmetic' in result.stderr), (4, False))

    def test_a_pr_that_is_open_is_not_taken_for_merged(self):
        self.assertEqual(self.run_script('pending', 'rescanning', iters=2).returncode, 4)


class ProfileCommandsTest(WaitMergeTest):
    """Another project's values: its own gating checks, its own merge command, its own log patterns (job
    scripts-run-profile). The blank profile with `required`, the merge command and the two patterns changed."""

    PROFILE_TEXT = (profile_text()
                    .replace('required = ["unit"]', 'required = ["ci/unit", "ci/lint & format"]')
                    .replace('merge = {}', 'merge = { argv = ["bash", "tools/land.sh", "$FACTORY_PR", "--into", '
                             '"trunk", "$FACTORY_HEAD_SHA"], output = "tail:1" }')
                    .replace("real_failure = '\\[FAIL\\]|^--- FAIL|^FAIL\\b|panic:'", "real_failure = 'BOOM [0-9]+'")
                    .replace("infrastructure = 'runner has received a shutdown signal|lost communication'",
                             "infrastructure = '(?i)flaky network'"))

    def test_the_profile_s_merge_command_runs_with_the_pr_and_the_head(self):
        result = self.run_script()
        with open(os.path.join(self.tmp, 'land.log')) as handle:
            self.assertEqual((result.returncode, handle.read()), (0, 'land 7 --into trunk %s\n' % self.head))

    def test_a_required_check_that_is_not_passing_holds_the_merge_back(self):
        result = self.run_script(iters=3, CHECKS='ci/unit\tpending\nci/lint & format\tpass\n')
        self.assertEqual((result.returncode, os.path.exists(os.path.join(self.tmp, 'land.log'))), (4, False))

    def test_the_first_project_s_check_names_gate_nothing_here(self):
        result = self.run_script(iters=3, CHECKS='Lint & Format\tpending\nci/unit\tpass\nci/lint & format\tpass\n')
        self.assertEqual(result.returncode, 0)

    def test_every_required_check_passing_merges(self):
        self.assertEqual(self.run_script(CHECKS='ci/unit\tpass\nci/lint & format\tpass\nother\tpending\n')
                         .returncode, 0)

    def test_a_failing_log_line_of_the_profile_s_pattern_stops_the_wait_with_two_and_is_named(self):
        result = self.run_script(CHECKS='ci/unit\tfail\n', RUN_LOG='noise\nBOOM 42\npanic: not this project\n')
        self.assertEqual((result.returncode, result.stdout),
                         (2, 'CI FAILED FAST (ci/unit): not rerunning. Failing lines:\nBOOM 42\n'))

    def test_a_log_with_no_line_of_the_pattern_and_the_profile_s_infrastructure_text_is_rerun_once(self):
        result = self.run_script(CHECKS='ci/unit\tfail\n', RUN_LOG='the FLAKY Network again')
        reruns = [call for call in self.calls() if call.startswith('gh run rerun')]
        self.assertEqual((result.returncode, len(reruns), 'one rerun' in result.stderr), (2, 1, True))

    def test_the_first_project_s_patterns_are_not_this_project_s(self):
        result = self.run_script(CHECKS='ci/unit\tfail\n', RUN_LOG='panic: x\nlost communication with the runner')
        self.assertEqual((result.returncode, 'one rerun' in result.stderr), (2, False))
        self.assertEqual([call for call in self.calls() if call.startswith('gh run rerun')], [])


class EmptyPatternsTest(WaitMergeTest):
    """A profile whose log patterns are empty: no log line is a real failure and none earns a rerun."""

    PROFILE_TEXT = (profile_text().replace("real_failure = '\\[FAIL\\]|^--- FAIL|^FAIL\\b|panic:'", "real_failure = ''")
                    .replace("infrastructure = 'runner has received a shutdown signal|lost communication'",
                             "infrastructure = ''"))

    def test_a_failed_check_with_empty_patterns_stops_at_once_naming_no_line(self):
        result = self.run_script(CHECKS='unit\tfail\n', RUN_LOG='panic: x\nlost communication')
        self.assertEqual((result.returncode, result.stdout.splitlines()[-1],
                          [call for call in self.calls() if call.startswith('gh run rerun')]),
                         (2, 'no failing spec found in the log; see gh run view --log-failed', []))


class EscapedContextTest(WaitMergeTest):
    """The same project with one value changed: an admission context holding a quote and a backslash."""

    PROFILE_TEXT = profile_text().replace('admission_context = "blank/admission"',
                                          'admission_context = "we\\"ird/\\\\ctx"')
    CONTEXT = 'we\\\"ird/\\\\ctx'  # the context as the jq string literal needs it

    def test_a_context_with_a_quote_and_a_backslash_reaches_jq_escaped(self):
        """The profile's context is put into the jq program as a string literal: a quote and a backslash in it are
        escaped, so the status asked for is the context, not a broken program (the other tests of the class, run
        again here with this profile, ask for exactly this context)."""
        self.assertEqual(self.run_script().returncode, 0)


class ShadowAdvisoryTest(WaitMergeTest):
    """The trial publisher's context (the admission context plus `-shadow`) is advisory: it never stops the wait."""

    SHADOW = 'blank/admission-shadow'
    ADVISORY = 'advisory: %s is failing' % SHADOW

    def test_a_failing_shadow_context_is_named_once_and_the_merge_goes_ahead(self):
        result = self.run_script(CHECKS='unit\tpass\n%s\tfail\n' % self.SHADOW)
        self.assertEqual((result.returncode, result.stderr.count(self.ADVISORY)), (0, 1))

    def test_the_advisory_is_said_once_over_several_polls(self):
        result = self.run_script(state='pending', iters=3, CHECKS='unit\tpass\n%s\tfail\n' % self.SHADOW)
        self.assertEqual((result.returncode, result.stderr.count(self.ADVISORY)), (4, 1))

    def test_another_failing_check_still_stops_with_two_naming_only_that_check(self):
        result = self.run_script(CHECKS='%s\tfail\nlint\tfail\n' % self.SHADOW, RUN_LOG='x')
        self.assertEqual((result.returncode, result.stdout.splitlines()[0]),
                         (2, 'CI FAILED FAST (lint): not rerunning. Failing lines:'))

    def test_a_check_that_only_ends_in_shadow_still_stops_with_two(self):
        result = self.run_script(CHECKS='other-shadow\tfail\n', RUN_LOG='x')
        self.assertEqual((result.returncode, result.stdout.splitlines()[0]),
                         (2, 'CI FAILED FAST (other-shadow): not rerunning. Failing lines:'))


class EmptyContextShadowTest(WaitMergeTest):
    """No admission context: the rule is as it was, so a check named `-shadow` is an ordinary failing check."""

    PROFILE_TEXT = profile_text().replace('admission_context = "blank/admission"', 'admission_context = ""')
    CONTEXT = ''

    def test_a_check_named_as_the_bare_suffix_still_stops_with_two(self):
        result = self.run_script(CHECKS='-shadow\tfail\n', RUN_LOG='x')
        self.assertEqual((result.returncode, result.stdout.splitlines()[0]),
                         (2, 'CI FAILED FAST (-shadow): not rerunning. Failing lines:'))


class StuckCheckTest(WaitMergeTest):
    """A required job left pending after every other job of its run finished (#163 lost 39.6 minutes) is re-run once:
    the run is cancelled and its cancelled job re-run. The stub's `gh run view --json jobs` prints `name, status,
    epoch of completion` as the script's jq program does."""

    def jobs(self, *rows, ago=1200):
        """JOBS: each row (name, status); a completed job finished `ago` seconds ago."""
        done = int(time.time()) - ago
        return ''.join('%s\\t%s\\t%d\\n' % (name, status, done if status == 'completed' else 0) for name, status in rows)

    def reruns(self):
        return [call for call in self.calls() if call.startswith('gh run rerun') or call.startswith('gh run cancel')]

    def stuck(self, jobs, **extra):
        return self.run_script('pending', 'rescanning', iters=extra.pop('iters', 3), CHECKS='unit\tpending\n',
                               JOBS=jobs, **extra)

    def test_a_stuck_required_job_is_cancelled_and_re_run_once(self):
        result = self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued')), iters=1)
        self.assertEqual(self.reruns(), ['gh run cancel 11', 'gh run rerun 11 --failed'])
        self.assertIn('unit', result.stderr)

    def test_a_second_stall_stops_with_four_naming_the_job_and_re_runs_nothing(self):
        result = self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued')), WAIT_MERGE_STUCK_MINUTES='0')
        self.assertEqual((result.returncode, len(self.reruns())), (4, 2))
        self.assertIn('STUCK CHECK (unit)', result.stderr)

    def test_the_second_stall_is_timed_from_the_re_run_not_from_the_other_jobs(self):
        result = self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued')), iters=4)
        self.assertEqual((result.returncode, len(self.reruns()), 'still pending' in result.stderr), (4, 2, False))

    def test_a_job_pending_for_less_than_the_timeout_is_left_alone(self):
        self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued'), ago=60))
        self.assertEqual(self.reruns(), [])

    def test_no_re_run_while_another_job_of_the_run_still_runs(self):
        self.stuck(self.jobs(('lint', 'in_progress'), ('unit', 'queued')))
        self.assertEqual(self.reruns(), [])

    def test_a_running_required_job_is_not_re_run(self):
        self.stuck(self.jobs(('lint', 'completed'), ('unit', 'in_progress')))
        self.assertEqual(self.reruns(), [])

    def test_a_run_with_no_finished_job_is_not_re_run(self):
        self.stuck(self.jobs(('unit', 'queued')))
        self.assertEqual(self.reruns(), [])

    def test_no_re_run_when_the_pending_job_is_not_required(self):
        self.stuck(self.jobs(('lint', 'completed'), ('unit', 'completed'), ('docs', 'queued')))
        self.assertEqual(self.reruns(), [])

    def test_a_refused_re_run_still_counts_as_the_one_re_run(self):
        """gh refuses the re-run (every try): the wait stops at once, naming the job, and merges nothing."""
        os.rename(os.path.join(self.bindir, 'gh'), os.path.join(self.bindir, 'gh.real'))
        write_executable(os.path.join(self.bindir, 'gh'), '#!/bin/bash\n[[ "$1 $2" == "run rerun" ]] && { echo "gh $*" >> "$STUB_DIR/calls.log"; exit 1; }\n'
                         'exec %s "$@"\n' % os.path.join(self.bindir, 'gh.real'))
        result = self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued')), WAIT_MERGE_STUCK_MINUTES='0')
        self.assertEqual((result.returncode, len([c for c in self.calls() if c.startswith('gh run rerun')]), self.merge_calls()),
                         (4, 6, []))
        self.assertIn('was refused', result.stderr)

    def test_an_unreadable_run_is_not_stuck_and_never_merges(self):
        os.rename(os.path.join(self.bindir, 'gh'), os.path.join(self.bindir, 'gh.real'))
        write_executable(os.path.join(self.bindir, 'gh'), '#!/bin/bash\n[[ "$*" == *"--json jobs"* ]] && exit 1\n'
                         'exec %s "$@"\n' % os.path.join(self.bindir, 'gh.real'))
        result = self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued')), iters=3)
        self.assertEqual((result.returncode, self.reruns(), self.merge_calls()), (4, [], []))

    def test_a_stuck_job_never_runs_the_merge(self):
        self.states('pending', 'success')
        self.stuck(self.jobs(('lint', 'completed'), ('unit', 'queued')))
        self.assertEqual(self.merge_calls(), [])

WRITER = '''import json, os, sys
# The stub writer (record_merge.py): its arguments, as JSON, one line in writer.log; writer-exit is its exit (0 unless it says otherwise).
with open(os.path.join(os.environ['STUB_DIR'], 'writer.log'), 'a') as log:
    log.write('writer %s\\n' % json.dumps(sys.argv[1:]))
code = os.path.join(os.environ['STUB_DIR'], 'writer-exit')
sys.exit(int(open(code).read()) if os.path.exists(code) else 0)
'''


def stub_writer(links):
    """The stub writer where the scripts are, in place of the real writer's link."""
    path = os.path.join(links, 'record_merge.py')
    if os.path.lexists(path): os.unlink(path)
    with open(path, 'w') as handle:
        handle.write(WRITER)


def writer_call(worktree, pr, commit, slug):  # the stub writer's line for one call of the wait
    return 'writer %s' % json.dumps(['--worktree', worktree, '--pr', str(pr), '--commit', commit, '--slug', slug])


class MergeRecordTest(WaitMergeTest):
    """Every merge the wait sees is recorded (stage 06): both merged paths end in one call of record_merge.py, after
    the queue is told, under the slug (the argument, else the second field of the saved attest arguments); with no slug
    no writer runs; a writer that fails is exit 9 with the repair. The writer is the stub (WRITER), its calls in
    writer.log, unless a case links the real one; `attest` leaves attest.sh's saved arguments and no queue entry."""

    merged_by_hand = AlreadyMergedTest.merged_by_hand  # PR 7 merged by hand before its wait: the already-merged path

    def setUp(self):
        super().setUp()
        for name in os.listdir(HERE):  # the writer and the helpers it imports, where the scripts are
            if name.endswith('.py') and not name.startswith('test_'): os.symlink(os.path.join(HERE, name), os.path.join(self.links, name))
        stub_writer(self.links)
        open(os.path.join(self.tmp, 'writer.log'), 'w').close()  # the stub's log: empty until the writer is called

    def attest(self, *fields):
        """pr-7-attest.argv: the arguments attest.sh saves, NUL-separated (the slug is the second); the file's bytes."""
        data = b'\0'.join(field.encode() for field in fields) + b'\0'
        with open(os.path.join(self.links, 'pr-7-attest.argv'), 'wb') as handle:
            handle.write(data)
        return data

    def written(self):
        """The stub writer's calls, one line each."""
        with open(os.path.join(self.tmp, 'writer.log')) as handle:
            return handle.read().splitlines()

    def real_writer(self):
        """The real writer where the stub was, and a store it records into: the attempt's packet record, a plan
        validator that loads and the job folder named as the slug (the blank profile's evidence root)."""
        path = os.path.join(self.links, 'record_merge.py'); os.unlink(path); os.symlink(os.path.join(HERE, 'record_merge.py'), path)
        root = os.path.join(self.home, 'factory', 'evidence')
        attempt, plans = os.path.join(root, 'blank', 'Metadata', 'attempts', 'attempt-7'), os.path.join(root, 'blank', 'Knowledge', 'Plans')
        job = os.path.join(root, 'jobs', '2026-12-22-attempt-7')
        for folder in (attempt, plans, job): os.makedirs(folder)
        for path, text in ((os.path.join(attempt, 'packet.json'), '{"packet_id": "P/7"}'), (os.path.join(plans, 'validate_plan.py'), test_support.VALIDATOR)):
            with open(path, 'w') as handle:
                handle.write(text)
        self.note, self.landed = os.path.join(attempt, 'delivery.json'), os.path.join(job, 'landed.md')

    def test_each_merged_path_calls_the_writer_once_with_the_pr_the_commit_and_the_saved_slug(self):
        self.attest(self.wt, 'attempt-7', '7'); first, second = self.run_script(), self.run_script()  # merges; then already MERGED
        self.assertEqual([(r.returncode, r.stdout.splitlines()[-1]) for r in (first, second)], [(0, 'MERGED ' + self.head)] * 2)
        self.assertEqual(self.written(), [writer_call(self.wt, 7, self.head, 'attempt-7')] * 2)

    def test_the_slug_argument_wins_over_the_saved_slug_and_needs_no_saved_arguments(self):
        self.attest(self.wt, 'saved', '7'); self.merged_by_hand(); self.run_script(slug='by-argument')
        os.remove(os.path.join(self.links, 'pr-7-attest.argv')); self.merged_by_hand()
        self.assertEqual(self.run_script(slug='by-argument').returncode, 0)
        self.assertEqual(self.written(), [writer_call(self.wt, 7, self.head, 'by-argument')] * 2)

    def test_with_no_slug_known_no_writer_runs_the_wait_says_so_and_exits_zero(self):
        """No slug argument, and saved arguments absent, of one field, or with an empty second field: read, never changed."""
        path, variants = os.path.join(self.links, 'pr-7-attest.argv'), (None, (self.wt,), (self.wt, '', '7'))
        for fields in variants:
            saved = self.attest(*fields) if fields else None
            self.merged_by_hand(); result = self.run_script()
            self.assertEqual((result.returncode, result.stdout.splitlines()[-1], self.written()), (0, 'MERGED ' + self.head, []), fields)
            self.assertIn('wait-merge: PR 7 merged, no slug known, no record written', result.stderr.splitlines())
            self.assertEqual(pathlib.Path(path).read_bytes() if os.path.exists(path) else None, saved)

    def test_a_writer_that_fails_is_exit_nine_naming_the_repair_and_the_wait_again_completes_the_record(self):
        self.attest(self.wt, 'attempt-7', '7'); pathlib.Path(self.tmp, 'writer-exit').write_text('3\n')
        self.merged_by_hand(); result = self.run_script()
        self.assertEqual((result.returncode, result.stdout.splitlines()[-1]), (9, 'MERGED ' + self.head))
        self.assertIn('PR 7 merged as %s but record_merge.py exited 3' % self.head, result.stderr)
        self.assertIn('run wait-merge.sh %s 7 attempt-7 again' % self.wt, result.stderr)
        self.assertNotIn('backfill', result.stderr)
        self.real_writer(); os.remove(os.path.join(self.tmp, 'writer-exit')); self.merged_by_hand()
        self.assertEqual((self.run_script().returncode, os.path.exists(self.landed), os.path.exists(self.note)), (0, True, True))
        before = [pathlib.Path(path).read_bytes() for path in (self.note, self.landed)]
        self.merged_by_hand(); self.run_script()  # a third run: the writer answers unchanged, and no byte of either record moves
        self.assertEqual([pathlib.Path(path).read_bytes() for path in (self.note, self.landed)], before)
        os.unlink(os.path.join(self.links, 'record_merge.py')); self.merged_by_hand()
        self.assertEqual(self.run_script().returncode, 9)  # the writer absent: exit 9 too, never 0

    def test_with_no_link_for_the_writer_the_wait_exits_nine_and_names_the_install_and_the_run_again(self):
        os.unlink(os.path.join(self.links, 'record_merge.py'))
        result = self.run_script(slug='attempt-7')
        self.assertEqual(result.returncode, 9)
        for part in ('is not linked', 'run pipeline/install.sh from the live checkout', 'then run wait-merge.sh'):
            self.assertIn(part, result.stderr)

    def test_two_waits_started_together_on_one_pr_both_exit_zero_and_leave_one_landed_file(self):
        self.real_writer()
        env, argv = self.env(WAIT_MERGE_ITERS='40'), ['bash', SCRIPT, self.wt, '7', 'attempt-7']
        waits = [subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in (0, 1)]
        self.assertEqual([(wait.communicate(timeout=60)[0].splitlines()[-1], wait.returncode) for wait in waits], [('MERGED ' + self.head, 0)] * 2)
        landed = pathlib.Path(self.landed).read_text()
        self.assertEqual((landed.count('Merge commit:'), 'Also merged' in landed, os.path.exists(self.note)), (1, False, True))

    def test_a_slug_the_writer_refuses_is_one_argument_after_slug_and_gives_exit_nine(self):
        """A saved slug holding `/`, `..` or a leading `-`: one argument after --slug, which the real writer refuses (exit 2)."""
        self.real_writer()
        for slug, refusal in (('a/b', 'missing or not plain text'), ('../attempt-7', 'missing or not plain text'), ('-x', 'expected one argument')):
            self.attest(self.wt, slug, '7'); self.merged_by_hand(); result = self.run_script()
            self.assertEqual((result.returncode, 'record_merge.py exited 2' in result.stderr, refusal in result.stderr), (9, True, True), result.stderr)
        self.assertEqual((os.path.exists(self.landed), os.path.exists(self.note)), (False, False))


QUEUE_GH = r"""#!/bin/bash
# The forge for pull requests 7 and 8 at once: each one's head is $STUB_DIR/head-PR, merged-PR marks it merged, ci-PR
# (default pass) holds its `unit` check; a merge lands the head on origin's trunk, as the forge does.
pr=$(grep -oE '(view|checks|merge) [0-9]+' <<<"$*" | head -n 1 | cut -d' ' -f2)
head=$(cat "$STUB_DIR/head-$pr" 2>/dev/null); done=; [[ -e $STUB_DIR/merged-$pr ]] && done=1
echo "gh $*" >> "$STUB_DIR/calls.log"
case "$1 $2" in
  "api graphql") ;;
  "pr checks") printf 'unit\t%s\n' "$(cat "$STUB_DIR/ci-$pr" 2>/dev/null || echo pass)";;
  "pr merge") if [[ -e $STUB_DIR/between ]]; then echo merge >> "$STUB_DIR/events.log"  # the forge merges only on a success
      [[ $(cat "$STUB_DIR/last-read") == success ]] || exit 1; fi
    echo "merge $pr $head $*" >> "$STUB_DIR/merges.log"; git -C "$ROOT" push -q -f origin "$head:refs/heads/trunk"
    touch "$STUB_DIR/merged-$pr";;
  "run list") ;;
  "pr view")
    case "$*" in
      *"--jq .headRefOid"*) echo "$head";;
      *"--json state --jq .state"*) [[ $done ]] && echo MERGED || echo OPEN;;
      *mergeCommit*) [[ $done ]] && echo "MERGED $head" || echo "OPEN ";;
      *) [[ $done ]] && echo "MERGED $head" || echo "OPEN $head";;
    esac;;
  "api repos/example/blank/commits/"*) case "$*" in *description*) echo admitted;; *)
    # admission-seq: the states to answer, one a read (then success); `move` lands a change on trunk and says pending
    first=$(head -n 1 "$STUB_DIR/admission-seq" 2>/dev/null); [[ -z $first ]] || sed -i 1d "$STUB_DIR/admission-seq"
    if [[ $first == move ]]; then echo x > "$STUB_DIR/seed/landed2"; git -C "$STUB_DIR/seed" add -A
      git -C "$STUB_DIR/seed" -c user.name=t -c user.email=t@t commit -q -m moved
      git -C "$STUB_DIR/seed" push -q "$STUB_DIR/origin.git" trunk; first=pending; fi
    if [[ -e $STUB_DIR/between ]]; then  # a success only to the read that follows a sleep 1
      [[ $(tail -n 1 "$STUB_DIR/events.log" 2>/dev/null) == "sleep 1" ]] && first=success || first=pending
      echo "$first" > "$STUB_DIR/last-read"; fi
    echo "${first:-success}";; esac;;
  *) echo "gh stub: no answer for: $*" >&2; exit 1;;
esac
"""
REBASE = r"""#!/bin/bash
# rebase-confirm.sh WT ATTEMPT MSG LABEL PR KEY TESTCMD: stage 04. rebase-exit-PR (default 0) is its exit code.
echo "rebase-confirm $5 $6" >> "$STUB_DIR/stages.log"
code=$(cat "$STUB_DIR/rebase-exit-$5" 2>/dev/null || echo 0)
[[ $code == 0 ]] || { echo "stage 04 said $code"; exit "$code"; }
git -C "$1" fetch -q origin trunk && git -C "$1" -c user.name=t -c user.email=t@t rebase -q origin/trunk || exit 1
git -C "$1" rev-parse HEAD > "$STUB_DIR/head-$5"; echo "confirmed: $(cat "$STUB_DIR/head-$5")"
"""
REATTEST = r"""#!/bin/bash
# attest.sh as the queue calls it for a rebased head (stage 05): it enqueues the new head, as the real one does.
echo "attest $3 $(git -C "$1" rev-parse HEAD) ${FACTORY_REATTEST:-}" >> "$STUB_DIR/stages.log"
[[ ! -e $STUB_DIR/attest-exit-$3 ]] || { echo "the signer refused"; exit 1; }
python3 -B "$(dirname "$0")/merge_queue.py" --worktree "$1" enqueue --attempt "$2" --pr "$3" \
  --head "$(git -C "$1" rev-parse HEAD)" --base "$(git -C "$1" log -1 --format=%P)" || exit 1
cp "$ATTEMPTS/merge-queue/trunk/state.json" "$STUB_DIR/after-attest-$3.json"
"""


class MergeQueueTest(WaitMergeTest):
    """The merge queue (merge_queue.py) behind wait-merge.sh: pull requests 7 and 8, each in a worktree of its own,
    with a signed-for entry (what attest.sh leaves) and the saved arguments of that attest. Stages 04 and 05 and the
    forge are stubs; the queue is the real one, in the fixture's qualification mode (a passing record) when two
    entries are made."""

    def setUp(self):
        super().setUp()
        write_executable(os.path.join(self.bindir, 'gh'), QUEUE_GH)
        write_executable(os.path.join(self.bindir, 'sleep'), '#!/bin/bash\necho "sleep $1" >> "$STUB_DIR/events.log"\nexec /bin/sleep 0.05\n')
        for name in os.listdir(HERE):
            if name.endswith('.py') and not name.startswith('test_'):
                os.symlink(os.path.join(HERE, name), os.path.join(self.links, name))
        os.symlink(os.path.join(HERE, 'checks'), os.path.join(self.links, 'checks'))
        write_executable(os.path.join(self.links, 'rebase-confirm.sh'), REBASE)
        write_executable(os.path.join(self.links, 'attest.sh'), REATTEST)
        evidence = os.path.join(self.home, 'factory', 'evidence', 'blank')
        os.makedirs(os.path.join(evidence, 'Knowledge', 'Plans'))
        self.worktrees = {}

    @property
    def root(self):
        return os.path.join(self.tmp, 'project.git')

    @property
    def attempts(self):
        return os.path.join(self.home, 'factory', 'evidence', 'blank', 'Metadata', 'attempts')

    def env(self, **extra):
        return super().env(ROOT=self.root, ATTEMPTS=self.attempts, **extra)

    def pull_request(self, pr, at):
        """PR `pr`: a commit adding one file on trunk, in a worktree of its own, entered in the queue at minute `at`."""
        wt = self.wt if pr == 7 else os.path.join(self.tmp, 'wt%d' % pr)
        if pr != 7:
            self.git('-C', self.root, 'worktree', 'add', '-q', '-b', 'pr%d' % pr, wt, 'trunk')
        else:
            self.git('-C', wt, 'checkout', '-q', '-b', 'pr7')
        with open(os.path.join(wt, 'f%d' % pr), 'w') as handle:
            handle.write('%d\n' % pr)
        self.git('-C', wt, 'add', '-A')
        self.git('-C', wt, 'commit', '-q', '-m', 'change %d' % pr)
        self.worktrees[pr] = wt
        head = self.git('-C', wt, 'rev-parse', 'HEAD')
        with open(os.path.join(self.tmp, 'head-%d' % pr), 'w') as handle:
            handle.write(head + '\n')
        slug = 'attempt-%d' % pr
        os.makedirs(os.path.join(self.attempts, slug))
        for name, text in (('fx%d.num' % pr, str(pr)), ('fx%d.sid' % pr, 'session')):
            with open(os.path.join(self.links, name), 'w') as handle:
                handle.write(text + '\n')
        with open(os.path.join(self.links, 'pr-%d-attest.argv' % pr), 'wb') as handle:
            handle.write(b'\0'.join(arg.encode() for arg in (wt, slug, str(pr), 'rs', 'is', 'f', 'S', 'o', 'b')) + b'\0')
        self.queue('--worktree', wt, 'enqueue', '--attempt', slug, '--pr', str(pr), '--head', head,
                   '--base', self.git('-C', wt, 'log', '-1', '--format=%P'), '--at', str(at))
        return wt, head

    def queue(self, *args):
        result = subprocess.run(['python3', '-B', os.path.join(self.links, 'merge_queue.py'), *args], env=self.env(),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def qualify(self):
        with open(os.path.join(HERE, 'merge_queue.py'), 'rb') as source:
            digest = hashlib.sha256(source.read()).hexdigest()
        record = {key: 'x' for key in ('kind', 'queue_digest', 'commit', 'max_value', 'result', 'baseline', 'pilot',
                                       'pilot_run', 'review', 'written_by', 'date')}
        record.update(kind='queue-qualification', result='pass', queue_digest=digest)
        with open(os.path.join(self.home, 'factory', 'evidence', 'blank', 'Knowledge', 'Plans',
                               'QUEUE-QUALIFICATION.json'), 'w') as handle:
            handle.write(json.dumps(record))

    def trunk_moves(self):
        """Another change lands on the integration branch: the base of every open pull request has moved."""
        seed = os.path.join(self.tmp, 'seed')
        with open(os.path.join(seed, 'landed'), 'w') as handle:
            handle.write('x\n')
        self.git('-C', seed, 'add', '-A')
        self.git('-C', seed, 'commit', '-q', '-m', 'landed')
        self.git('-C', seed, 'push', '-q', os.path.join(self.tmp, 'origin.git'), 'trunk')

    def start(self, pr, **extra):
        return subprocess.Popen(['bash', SCRIPT, self.worktrees[pr], str(pr)], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=self.env(**{'WAIT_MERGE_ITERS': '400', **extra}))

    def finish(self, child):
        out, err = child.communicate(timeout=120)
        return child.returncode, out + err

    def record(self, pr):
        with open(os.path.join(self.attempts, 'attempt-%d' % pr, 'queue-entry.json')) as handle:
            return json.load(handle)

    def log(self, name):
        try:
            with open(os.path.join(self.tmp, name)) as handle:
                return handle.read().splitlines()
        except FileNotFoundError:
            return []

    def merged_prs(self):
        return [line.split()[1] for line in self.log('merges.log')]

    def test_one_entry_merges_as_a_pull_request_with_no_queue_does(self):
        _, head = self.pull_request(7, 1)
        code, text = self.finish(self.start(7))
        self.assertEqual((code, self.merged_prs(), self.record(7)['state'], self.log('stages.log')), (0, ['7'], 'merged', []), text)
        self.assertIn('merge 7 %s ' % head, self.log('merges.log')[0])

    def test_the_queue_is_told_before_the_writer_on_both_merged_paths(self):
        """A merge_queue.py that logs each merged event before it runs the real one: its line comes first, for a PR
        merged by hand before its wait (the already-merged path) and for one the wait merges."""
        self.qualify(); stub_writer(self.links)
        self.pull_request(7, 1); self.pull_request(8, 2)
        queue = os.path.join(self.links, 'merge_queue.py'); os.unlink(queue)
        with open(queue, 'w') as handle:
            handle.write('import os, subprocess, sys\nd = sys.stdin.read() if "step" in sys.argv else ""\n'
                         'if \'"merged"\' in d:\n    open(os.path.join(os.environ["STUB_DIR"], "writer.log"), "a").write("queue\\n")\n'
                         'sys.exit(subprocess.run([sys.executable, "-B", %r] + sys.argv[1:], input=d, text=True).returncode)\n'
                         % os.path.join(HERE, 'merge_queue.py'))
        open(os.path.join(self.tmp, 'merged-7'), 'w').close(); self.assertEqual((self.finish(self.start(7))[0], self.finish(self.start(8))[0]), (0, 0))
        self.assertEqual([line.split()[0] for line in self.log('writer.log')], ['queue', 'writer', 'queue', 'writer'])

    def test_two_entries_merge_in_order_and_the_second_is_rebased_and_re_attested_in_its_place(self):
        self.qualify(); stub_writer(self.links)
        _, first = self.pull_request(7, 1)
        wt, second = self.pull_request(8, 2)
        late = self.start(8)  # the second entry waits first: it must not merge before the head
        time.sleep(0.5)
        head = self.start(7)
        results = (self.finish(head)[0], self.finish(late))
        self.assertEqual((results[0], results[1][0], self.merged_prs()), (0, 0, ['7', '8']), results[1][1])
        new = self.git('-C', wt, 'rev-parse', 'HEAD')
        self.assertNotEqual(new, second)
        self.assertEqual(self.log('stages.log'), ['rebase-confirm 8 fx8', 'attest 8 %s 1' % new])
        # The rebase route records too: one call of the writer for each entry, under its slug and at the head it merged.
        self.assertEqual(sorted(self.log('writer.log')), sorted([writer_call(self.wt, 7, first, 'attempt-7'), writer_call(wt, 8, new, 'attempt-8')]))
        self.assertIn('merge 8 %s ' % new, self.log('merges.log')[1])
        with open(os.path.join(self.tmp, 'after-attest-8.json')) as handle:
            after = json.load(handle)
        self.assertEqual([(e['pr'], e['head'], e['arrived'], e['phase']) for e in after['entries']],
                         [(8, new, 2, 'c')])  # the entry kept its minute and its place; its head is the new one
        self.assertEqual((self.record(8)['state'], self.record(8)['head']), ('merged', new))

    def refuse_events(self, times, kind='merged'):
        """A merge_queue.py that logs each event of `kind` and refuses the first `times`, as a busy lock does."""
        stub = os.path.join(self.links, 'merge_queue.py')
        os.unlink(stub)
        with open(stub, 'w') as handle:
            handle.write('import os, subprocess, sys\nd = sys.stdin.read() if "step" in sys.argv else ""\n'
                         'f = os.path.join(os.environ["STUB_DIR"], "events.log")\n'
                         'if \'"kind":"%s"\' in d:\n    open(f, "a").write("%s\\n")\n'
                         '    if open(f).read().split("\\n").count("%s") <= %d:\n'
                         '        sys.exit("refused another writer")\n'
                         'sys.exit(subprocess.run([sys.executable, "-B", %r] + sys.argv[1:], input=d, text=True).returncode)\n'
                         % (kind, kind, kind, times, os.path.join(HERE, 'merge_queue.py')))

    def assert_five_tries(self, kind, pause):
        """From the first try to the last: five events of `kind`, `pause` seconds between each two."""
        lines = self.log('events.log')
        tries = [at for at, line in enumerate(lines) if line == kind]
        self.assertTrue(tries, lines)
        self.assertEqual(lines[tries[0]:tries[-1] + 1], [kind] + ['sleep %d' % pause, kind] * 4, lines)

    def test_a_refused_merged_event_is_sent_again_and_lands(self):
        self.pull_request(7, 1)
        self.refuse_events(1)
        code, text = self.finish(self.start(7))
        self.assertEqual((code, self.record(7)['state']), (0, 'merged'), text)

    def retries(self, pr=7):
        try:
            with open(os.path.join(self.attempts, 'attempt-%d' % pr, 'retries.log')) as handle:
                return [line.split() for line in handle.read().splitlines()]
        except FileNotFoundError:
            return []

    def test_each_refusal_leaves_one_four_field_line_and_the_successful_try_none(self):
        self.pull_request(7, 1)
        self.refuse_events(2)
        code, text = self.finish(self.start(7))
        self.assertEqual((code, self.record(7)['state']), (0, 'merged'), text)
        self.assertEqual([line[:3] for line in self.retries()], [['merged', '7', '1'], ['merged', '7', '2']])
        self.assertEqual({len(line) for line in self.retries()}, {4})

    def test_a_refused_event_with_no_refusal_leaves_no_line(self):
        self.pull_request(7, 1)
        self.finish(self.start(7))
        self.assertEqual(self.retries(), [])

    def test_a_retries_log_that_cannot_be_written_does_not_stop_the_retry(self):
        self.pull_request(7, 1)
        self.refuse_events(1)
        os.mkdir(os.path.join(self.attempts, 'attempt-7', 'retries.log'))
        code, text = self.finish(self.start(7))
        self.assertEqual((code, self.record(7)['state']), (0, 'merged'), text)
        self.assertIn('retries.log cannot be written', text)

    def test_a_refused_rebased_event_is_sent_again_and_the_entry_merges(self):
        self.pull_request(7, 1)
        self.trunk_moves()  # the head is behind: the queue orders the rebase
        self.refuse_events(1, 'rebased')  # the queue's lock is held for the first try
        code, text = self.finish(self.start(7, WAIT_MERGE_ITERS='30'))
        self.assertEqual((code, self.merged_prs(), self.record(7)['state']), (0, ['7'], 'merged'), text)
        self.assertEqual([line[:3] for line in self.retries()], [['rebased', '7', '1']])

    def comment_above(self, name):
        """The `# ` lines directly above the line `NAME() {` of wait-merge.sh, joined by spaces."""
        with open(SCRIPT) as handle:
            lines = handle.read().splitlines()
        at = lines.index(name + '() {')
        above = []
        while lines[at - 1 - len(above)].startswith('# '):
            above.insert(0, lines[at - 1 - len(above)][2:])
        return ' '.join(above)

    def test_the_comment_above_queue_send_names_the_rebased_event_and_the_returns_comment_sits_above_queue_failed(self):
        self.assertIn('Every event but observe is sent through it (failed, merged and rebased)', self.comment_above('queue_send'))
        self.assertNotIn('Returns 0 when', self.comment_above('queue_send'))
        self.assertIn('Returns 0 when', self.comment_above('queue_failed'))
        with open(SCRIPT) as handle:
            text = handle.read()
        self.assertIn('out=$(queue_send rebased ', text)
        self.assertNotIn('queue_step "{\\"kind\\":\\"rebased\\"', text)

    def test_a_rebased_event_refused_five_times_is_named_and_the_entry_waits(self):
        self.assertIn('rebased', self.comment_above('queue_send'))
        self.pull_request(7, 1)
        self.trunk_moves()  # the head is behind: the queue orders the rebase
        self.refuse_events(99, 'rebased')  # the lock is held for every try
        with open(os.path.join(self.tmp, 'rebase-exit-7'), 'w') as handle:
            handle.write('7\n')
        code, text = self.finish(self.start(7, WAIT_MERGE_ITERS='6', WAIT_MERGE_POLL='3'))
        self.assertEqual((code, self.merged_prs(), self.record(7)['state']), (4, [], 'rebasing'), text)
        self.assertIn('the queue refused the rebased event for PR 7 five times', text)
        self.assertEqual([line[:3] for line in self.retries()], [['rebased', '7', str(k)] for k in range(1, 6)])
        self.assert_five_tries('rebased', 3)
        self.assertEqual(self.log('stages.log'), ['rebase-confirm 7 fx7'])  # stage 04 ran once

    def test_a_failed_rebase_behind_a_refused_rebased_event_still_ejects(self):
        self.assertIn('rebased', self.comment_above('queue_send'))
        self.pull_request(7, 1)
        self.trunk_moves()
        self.refuse_events(1, 'rebased')
        with open(os.path.join(self.tmp, 'rebase-exit-7'), 'w') as handle:
            handle.write('1\n')
        code, text = self.finish(self.start(7, WAIT_MERGE_ITERS='6', WAIT_MERGE_POLL='3'))
        self.assertEqual((code, self.merged_prs(), self.record(7)['state']), (8, [], 'ejected'), text)
        self.assertIn('rebase-confirm exit 1: stage 04 said 1', text)
        self.assertEqual(self.log('stages.log'), ['rebase-confirm 7 fx7'])
        self.assertEqual([line[:3] for line in self.retries()], [['rebased', '7', '1']])

    def test_a_merged_event_refused_five_times_is_named_and_the_wait_ends(self):
        self.pull_request(7, 1)
        self.refuse_events(99)
        code, text = self.finish(self.start(7, WAIT_MERGE_POLL='3'))
        self.assertEqual(code, 0, text)
        self.assertIn('refused the merged event for PR 7', text)
        self.assertNotEqual(self.record(7)['state'], 'merged')
        self.assert_five_tries('merged', 3)

    def test_a_refused_failed_event_is_sent_five_times_poll_seconds_apart(self):
        self.pull_request(7, 1)
        with open(os.path.join(self.tmp, 'ci-7'), 'w') as handle:
            handle.write('fail\n')
        self.refuse_events(99, 'failed')
        code, text = self.finish(self.start(7, WAIT_MERGE_POLL='3', WAIT_MERGE_ITERS='1'))
        self.assertIn('refused the failed event for PR 7', text, code)
        self.assert_five_tries('failed', 3)

    def test_before_the_poll_is_set_a_refused_merged_event_pauses_one_second(self):
        self.pull_request(7, 1)
        open(os.path.join(self.tmp, 'merged-7'), 'w').close()
        self.refuse_events(99)
        code, text = self.finish(self.start(7, WAIT_MERGE_POLL='3'))
        self.assertEqual(code, 0, text)
        self.assert_five_tries('merged', 1)

    def test_before_the_poll_is_set_a_refused_failed_event_pauses_one_second(self):
        self.pull_request(7, 1)
        open(os.path.join(self.tmp, 'merged-7'), 'w').close()
        with open(os.path.join(self.tmp, 'head-7'), 'w') as handle:
            handle.write('0' * 40 + '\n')  # merged at a head that is not this one
        self.refuse_events(99, 'failed')
        code, text = self.finish(self.start(7, WAIT_MERGE_POLL='3'))
        self.assertEqual(code, 7, text)
        self.assert_five_tries('failed', 1)

    def test_a_pr_merged_at_another_head_leaves_the_queue_from_behind_the_head(self):
        self.qualify(); stub_writer(self.links)
        wt, _ = self.pull_request(7, 1); self.pull_request(8, 2)
        open(os.path.join(self.tmp, 'merged-8'), 'w').close()
        with open(os.path.join(self.tmp, 'head-8'), 'w') as handle:
            handle.write('f' * 40 + '\n')  # merged at a head that is not the worktree's
        gh = os.path.join(self.bindir, 'gh')

        def run_8(extra):  # the stub is QUEUE_GH with `extra` after its first line
            write_executable(gh, QUEUE_GH.replace('#!/bin/bash\n', '#!/bin/bash\n' + extra, 1))
            out, err = (child := self.start(8)).communicate(timeout=120)
            self.assertEqual((child.returncode, out, self.log('writer.log')), (7, '', []), err)
            return {line.split()[0] for line in self.queue('--worktree', wt, 'status').splitlines()[1:]}

        for extra in ('[[ "$*" == *state,mergeCommit* ]] && exit 1\n',  # the merge commit cannot be read
                      '[[ "$*" == *state,mergeCommit* ]] && { echo "MERGED null"; exit 0; }\n'):
            self.assertEqual((run_8(extra), self.record(8)['state']), ({'7', '8'}, 'queued'))
        self.assertEqual((run_8(''), self.record(8)['state']), ({'7'}, 'merged'))
        open(os.path.join(self.tmp, 'merged-7'), 'w').close()
        with open(os.path.join(self.tmp, 'head-7'), 'w') as handle:
            handle.write('e' * 40 + '\n')
        out, err = (child := self.start(7)).communicate(timeout=120)
        self.assertEqual((child.returncode, out, self.log('writer.log'), self.record(7)['state']), (7, '', [], 'ejected'), err)
        self.assertIn('wait-merge exit 7', self.record(7)['reason'])

    def test_a_red_head_is_ejected_and_the_next_one_is_rebased_and_merged(self):
        self.qualify()
        self.pull_request(7, 1)
        self.pull_request(8, 2)
        with open(os.path.join(self.tmp, 'ci-7'), 'w') as handle:
            handle.write('fail\n')
        late = self.start(8)
        red = self.finish(self.start(7))
        self.assertEqual(red[0], 2, red[1])
        self.assertEqual((self.finish(late)[0], self.merged_prs()), (0, ['8']))
        self.assertEqual((self.record(7)['state'], self.record(8)['state']), ('ejected', 'merged'))
        self.assertEqual(self.log('stages.log'), [])  # nothing landed, so the base of the next one has not moved
        self.assertIn('wait-merge exit 2', self.record(7)['reason'])

    def ejected_by_stage_04(self, code):
        self.pull_request(7, 1)
        self.trunk_moves()
        with open(os.path.join(self.tmp, 'rebase-exit-7'), 'w') as handle:
            handle.write('%d\n' % code)
        status, text = self.finish(self.start(7))
        self.assertEqual((status, self.merged_prs(), self.record(7)['state']), (8, [], 'ejected'), text)
        self.assertIn('rebase-confirm exit %d: stage 04 said %d' % (code, code), text)
        self.assertEqual(self.log('stages.log'), ['rebase-confirm 7 fx7'])

    def test_a_rebase_confirmation_that_exits_2_ejects_the_entry_and_names_the_exit(self):
        self.ejected_by_stage_04(2)

    def test_a_rebase_confirmation_that_exits_3_ejects_the_entry_and_names_the_exit(self):
        self.ejected_by_stage_04(3)

    def stranger_holds_7(self, *keys):
        """PR 7 with the trunk moved, and the .num files of `keys` holding 7 as well as fx7.num (a stranger sorts first)."""
        self.pull_request(7, 1)
        self.trunk_moves()
        for key in keys:
            with open(os.path.join(self.links, key + '.num'), 'w') as handle:
                handle.write('7\n')

    def test_the_slugs_own_key_is_used_when_a_stranger_holds_the_number(self):
        self.stranger_holds_7('aa-stranger', 'attempt-7')
        code, text = self.finish(self.start(7))
        self.assertEqual((code, self.merged_prs(), self.log('stages.log')[0]), (0, ['7'], 'rebase-confirm 7 attempt-7'), text)

    def test_two_other_keys_with_the_number_and_none_the_slugs_eject_the_entry_unconfirmed(self):
        self.stranger_holds_7('aa-stranger')
        code, text = self.finish(self.start(7))
        self.assertEqual((code, self.merged_prs(), self.record(7)['state'], self.log('stages.log')), (8, [], 'ejected', []), text)
        self.assertIn('rebase-confirm exit 3: no reviewer chosen', self.record(7)['reason'])

    def test_each_queued_rebase_is_confirmed_in_its_own_deliverys_key(self):
        """7: a stranger sorts first, its own file holds 7; 8: its own file holds 1, fx8 is the one holder; 9: no holder."""
        self.qualify(); stub_writer(self.links)
        for pr in (7, 8, 9):
            self.pull_request(pr, pr)
        self.trunk_moves()
        os.unlink(os.path.join(self.links, 'fx9.num'))
        for name, number in (('aa-stranger', 7), ('attempt-7', 7), ('attempt-8', 1)):
            with open(os.path.join(self.links, name + '.num'), 'w') as handle:
                handle.write('%d\n' % number)
        waiting = [self.start(9), self.start(8)]
        time.sleep(0.5)
        results = [self.finish(self.start(7))] + [self.finish(child) for child in waiting]
        self.assertEqual(([code for code, _ in results], self.merged_prs()), ([0, 0, 0], ['7', '8', '9']), results)
        self.assertEqual([line for line in self.log('stages.log') if line.startswith('rebase-confirm')],
                         ['rebase-confirm 7 attempt-7', 'rebase-confirm 8 fx8', 'rebase-confirm 9 attempt-9'])

    def test_a_head_pushed_by_someone_else_is_ejected_and_never_merged(self):
        self.pull_request(7, 1)
        with open(os.path.join(self.tmp, 'head-7'), 'w') as handle:
            handle.write('f' * 40 + '\n')
        status, text = self.finish(self.start(7))
        self.assertEqual((status, self.merged_prs(), self.record(7)['state']), (8, [], 'ejected'), text)
        self.assertIn('pushed by someone else', text)

    def test_a_re_attest_that_fails_ejects_the_entry(self):
        self.pull_request(7, 1)
        self.trunk_moves()
        with open(os.path.join(self.tmp, 'attest-exit-7'), 'w') as handle:
            handle.write('1\n')
        status, text = self.finish(self.start(7))
        self.assertEqual((status, self.merged_prs()), (8, []), text)
        self.assertEqual(self.record(7)['state'], 'ejected')
        self.assertIn('the signer refused', text)

    def test_a_held_head_never_merges_in_the_retry_window(self):
        _, head = self.pull_request(7, 1)
        self.queue('--worktree', self.wt, 'hold', '7')
        with open(os.path.join(self.tmp, 'admission-seq'), 'w') as handle:
            handle.write('pending\nsuccess\nsuccess\n')
        code, text = self.finish(self.start(7, WAIT_MERGE_ITERS='4', WAIT_MERGE_POLL='3'))
        self.assertEqual((code, self.merged_prs()), (4, []), text)

    def test_a_queued_head_merges_between_polls_after_the_queue_says_merge(self):
        self.pull_request(7, 1)
        open(os.path.join(self.tmp, 'between'), 'w').close()
        self.refuse_events(2, 'observe')  # the poll's observe and the window's first: a held lock
        code, text = self.finish(self.start(7, WAIT_MERGE_ITERS='4', WAIT_MERGE_POLL='3'))
        self.assertEqual((code, self.merged_prs(), self.record(7)['state']), (0, ['7'], 'merged'), text)
        self.assertEqual(self.log('events.log'), ['observe', 'sleep 1', 'observe', 'sleep 1', 'observe', 'merge'], text)

    def test_a_tip_that_moves_in_the_retry_window_is_not_merged_at_the_old_base(self):
        _, head = self.pull_request(7, 1)
        with open(os.path.join(self.tmp, 'admission-seq'), 'w') as handle:
            handle.write('pending\nmove\nsuccess\n')
        code, text = self.finish(self.start(7, WAIT_MERGE_POLL='3'))
        self.assertEqual((code, self.log('stages.log')[:1]), (0, ['rebase-confirm 7 fx7']), text)
        self.assertNotIn(head, self.log('merges.log')[0])
        self.assertEqual(self.log('events.log'), ['sleep 1', 'sleep 1'], text)  # the rebase ends the window: no third read

    def test_a_waiter_behind_the_head_leaves_the_heads_rebase_to_the_head(self):
        self.qualify()
        self.pull_request(7, 1)
        self.pull_request(8, 2)
        late = self.start(8)
        time.sleep(0.5)
        self.trunk_moves()  # while 7 is the head: 8 polls first and would be answered `rebase 7`
        time.sleep(0.5)
        head = self.finish(self.start(7, WAIT_MERGE_ITERS='60'))
        self.assertEqual((head[0], self.merged_prs()[:1]), (0, ['7']), head[1])
        self.assertEqual((self.finish(late)[0], self.merged_prs()), (0, ['7', '8']))
        self.assertIn('rebase-confirm 7 fx7', self.log('stages.log'))


for _name in [name for name in dir(WaitMergeTest) if name.startswith('test_')]:
    setattr(MergeQueueTest, _name, None)  # the queue's cases only: not the plain wait's again

MOVE = ('cd "$STUB_DIR/seed" && echo x > "$1" && git add -A && git -c user.name=t -c user.email=t@t commit -q -m moved '
        '&& git push -q "$STUB_DIR/origin.git" trunk')  # next moves by one commit to the file named $1
BEHIND_GH = QUEUE_GH.replace('#!/bin/bash\n', r"""#!/bin/bash
# QUEUE_GH, but: a view of baseRefOid answers `BASE STATE` (STATE is $MERGE_STATE; FAIL: the forge cannot be read); the
# admission states come from the file `states` when it is set (WaitMergeTest.states); a merge is refused as the forge
# refuses it (the first `refusals`, then any while the status read last is not success) and logs `unlocked` when the
# lock file is free.
log() { echo "gh $*" >> "$STUB_DIR/calls.log"; }
if [[ $1 == api && "$*" == *'[0].state'* && -s $STUB_DIR/states ]]; then
  log "$@"; state=$(head -n 1 "$STUB_DIR/states"); [[ $(wc -l < "$STUB_DIR/states") -gt 1 ]] && sed -i 1d "$STUB_DIR/states"
  echo "$state" > "$STUB_DIR/last_state"; echo "$state"; exit 0
fi
if [[ "$1 $2" == "pr view" && "$*" == *state,headRefOid* && -e $STUB_DIR/merged-7 && -e $STUB_DIR/fail-reread ]]; then
  log "$@"; rm "$STUB_DIR/fail-reread"; exit 1  # the first read of the state after the merge fails
fi
if [[ "$1 $2" == "pr view" && "$*" == *baseRefOid* ]]; then
  log "$@"; [[ $MERGE_STATE != FAIL ]] || exit 1; echo "$(cat "$STUB_DIR/base-7") $MERGE_STATE"; exit 0
fi
if [[ "$1 $2" == "pr merge" ]]; then
  /usr/bin/flock -n "$HOME/.cache/factory/merge-trial.lock" true && echo unlocked >> "$STUB_DIR/unlocked.log"
  left=$(cat "$STUB_DIR/refusals" 2>/dev/null || echo 0)
  if [[ $left -gt 0 ]]; then
    log "$@"; echo $((left - 1)) > "$STUB_DIR/refusals"
    # MERGE_MOVES: another change lands on next as the first merge is refused (once).
    [[ -z $MERGE_MOVES || -e $STUB_DIR/merge-moved ]] || { touch "$STUB_DIR/merge-moved"; bash -c "$MOVE" move "$MERGE_MOVES"; }
    exit 1
  fi
  if [[ -s $STUB_DIR/states && $(cat "$STUB_DIR/last_state") != success ]]; then log "$@"; exit 1; fi
fi
""", 1)
MERGE_BEHIND = r"""import os, subprocess, sys
d = os.environ['STUB_DIR']
with open(os.path.join(d, 'behind.log'), 'a') as log:
    log.write(' '.join(sys.argv[1:]) + '\n')
mode = sys.argv[1]
if mode == 'verdict' and os.environ['VERDICT'] == 'real':
    sys.exit(subprocess.run([sys.executable, '-B', os.environ['REAL_BEHIND']] + sys.argv[1:]).returncode)
if mode == 'trial' and os.environ.get('TRIAL_MOVES') and not os.path.exists(d + '/trial-moved'):
    open(d + '/trial-moved', 'w').close()  # another change lands on next while the trial runs, once
    subprocess.run(['bash', '-c', os.environ['MOVE'], 'move', os.environ['TRIAL_MOVES']], check=True)
if mode == 'trial' and os.environ.get('TRIAL_MERGES'):
    open(d + '/merged-7', 'w').close()  # merged by hand while the trial runs
print('%s: stub' % mode)
sys.exit(int(os.environ['VERDICT' if mode == 'verdict' else 'TRIAL']))
"""
FLOCK = r"""#!/bin/bash
echo "flock $*" >> "$STUB_DIR/flock.log"
[[ -z $FLOCK_BUSY ]] || exit 1
if [[ -e $STUB_DIR/move-at-lock ]]; then rm "$STUB_DIR/move-at-lock"; bash -c "$MOVE" move landed-at-lock; fi
exec /usr/bin/flock "$@"
"""


GIT_HOLDS = r"""#!/bin/bash
# git, but fetch number $(cat hold-on-fetch) leaves a detached child behind that holds every descriptor it was given
# (as `git gc --auto` can).
if [[ $1 == fetch && -s $STUB_DIR/hold-on-fetch ]]; then
  n=$(( $(cat "$STUB_DIR/fetches" 2>/dev/null || echo 0) + 1 )); echo $n > "$STUB_DIR/fetches"
  [[ $n == $(cat "$STUB_DIR/hold-on-fetch") ]] && (/bin/sleep 5 >/dev/null 2>&1 &)
fi
exec "$REAL_GIT" "$@"
"""


class BehindMergeTest(MergeQueueTest):
    """A head behind next (next moved after the forge's base): the merge runs under one lock, and the verdict and the
    trial of merge_behind.py (a stub here, as is the forge; the real verdict for a shared file) decide whether it merges
    as it is. A queued head is rebased as before otherwise; an unqueued one is not merged."""

    merge_state = 'CLEAN'

    def setUp(self):
        super().setUp()
        self.merge_state = type(self).merge_state  # each case, and each run of setUp in one, starts from CLEAN
        for name, body in (('gh', BEHIND_GH), ('flock', FLOCK)):
            write_executable(os.path.join(self.bindir, name), body)
        link = os.path.join(self.links, 'merge_behind.py')
        os.unlink(link)  # the symlink to the real script: the stub is never written through it
        write_executable(link, MERGE_BEHIND)

    def env(self, **extra):
        return super().env(**{'MERGE_STATE': self.merge_state, 'VERDICT': '0', 'TRIAL': '0', 'MOVE': MOVE,
                              'WAIT_MERGE_LOCK_WAIT': '1', 'REAL_GIT': shutil.which('git'),  # a held lock fails a case, not hangs
                              'REAL_BEHIND': os.path.join(HERE, 'merge_behind.py'), **extra})

    def pull_request(self, pr, at):
        wt, head = super().pull_request(pr, at)
        with open(os.path.join(self.tmp, 'base-%d' % pr), 'w') as handle:
            handle.write(self.git('-C', wt, 'log', '-1', '--format=%P') + '\n')  # the forge's base for the head
        return wt, head

    def finish(self, child):
        result = super().finish(child)
        self.assertEqual([call for call in self.calls() if 'protection' in call], [])  # no case writes protection
        return result

    def next_moves(self, name='landed'):
        subprocess.run(['bash', '-c', MOVE, 'move', name], env=self.env(), check=True, capture_output=True)

    def behind_head(self, queued=True, name='landed'):
        """PR 7 on trunk, then next moves in the file `name`: the head and the tip."""
        _, head = self.pull_request(7, 1)
        if not queued:
            os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
        self.next_moves(name)
        return head, self.git('-C', os.path.join(self.tmp, 'origin.git'), 'rev-parse', 'trunk')

    def wait(self, iters=3, **extra):
        return self.finish(self.start(7, WAIT_MERGE_ITERS=str(iters), **extra))

    def judged(self, head, tip):
        with open(os.path.join(self.tmp, 'base-7')) as handle:
            base = handle.read().strip()
        return ['verdict --worktree %s --base %s --head %s --tip %s' % (self.wt, base, head, tip),
                'trial --worktree %s --head %s --tip %s' % (self.wt, head, tip)]

    def held_lock(self):
        handle = open(os.path.join(self.links, 'merge-trial.lock'), 'w')
        fcntl.flock(handle, fcntl.LOCK_EX)
        self.addCleanup(handle.close)
        return handle

    def tries(self):
        """The flock calls, without the number of the descriptor."""
        return [line.rsplit(' ', 1)[0] for line in self.log('flock.log')]

    def test_a_queued_behind_head_with_no_shared_file_merges_without_a_rebase(self):
        head, tip = self.behind_head()
        code, text = self.wait()
        self.assertEqual((code, self.merged_prs(), self.record(7)['state'], self.log('stages.log')), (0, ['7'], 'merged', []), text)
        self.assertEqual(self.log('behind.log'), self.judged(head, tip), text)
        self.assertEqual([call for call in self.calls() if 'run rerun' in call], [])
        self.assertIn('MERGED ' + head, text)
        self.assertIn('wait-merge: verdict: stub', text)
        self.assertIn('wait-merge: trial: stub', text)

    def test_an_unqueued_behind_head_sharing_a_file_is_never_merged(self):
        self.behind_head(queued=False, name='f7')  # next changes the file the head changes
        code, text = self.wait(VERDICT='real')
        self.assertEqual((code, self.merge_calls(), len(self.log('behind.log'))), (4, [], 1), text)
        self.assertIn('rebase: 1 shared: f7', text)

    def test_every_merge_runs_inside_the_lock(self):
        for queued, moved in ((False, False), (True, False), (True, True)):  # current; on the queue's word; behind
            with self.subTest(queued=queued, moved=moved):
                self.setUp()
                self.pull_request(7, 1)
                if not queued:
                    os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
                if moved:
                    self.next_moves()
                code, text = self.wait()
                self.assertEqual((code, self.merged_prs(), self.log('unlocked.log')), (0, ['7'], []), text)
                self.assertEqual(self.tries()[:1], ['flock -n'])

    def test_a_head_current_at_the_poll_but_behind_inside_the_lock_is_judged(self):
        _, head = self.pull_request(7, 1)
        os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
        open(os.path.join(self.tmp, 'move-at-lock'), 'w').close()  # another change lands as the lock is taken
        code, text = self.wait(iters=2, VERDICT='1')
        self.assertEqual((code, self.merge_calls()), (4, []), text)
        self.assertEqual([line.split()[0] for line in self.log('behind.log')], ['verdict'], text)

    def test_a_passed_trial_merges_on_a_later_success(self):
        head, tip = self.behind_head(queued=False)
        self.states('success', 'pending', 'pending', 'success', refusals=1)  # the first merge is refused
        code, text = self.wait(iters=1)
        self.assertEqual((code, self.merged_prs(), len(self.merge_calls())), (0, ['7'], 4), text)
        self.assertEqual(self.log('behind.log'), self.judged(head, tip))

    def test_a_passed_trial_then_failure_rebases_the_queued_head(self):
        head, tip = self.behind_head()
        self.states('success', 'failure', 'success', refusals=1)
        code, text = self.wait()
        self.assertEqual((code, self.merged_prs(), self.log('stages.log')[:1]), (0, ['7'], ['rebase-confirm 7 fx7']), text)
        self.assertEqual((self.log('behind.log'), head in self.log('merges.log')[0]), (self.judged(head, tip), False), text)

    def test_an_unqueued_pass_merges_next_poll_without_a_second_trial(self):
        head, tip = self.behind_head(queued=False)
        self.states('success', refusals=1)
        code, text = self.wait(WAIT_MERGE_BEHIND_WINDOW='0')
        self.assertEqual((code, self.merged_prs(), len(self.merge_calls())), (0, ['7'], 2), text)
        self.assertEqual(self.log('behind.log'), self.judged(head, tip))

    def test_no_trial_runs_before_checks_and_admission_allow_a_merge(self):
        for label in ('admission pending', 'a check pending', 'a failed check', 'both clear'):
            with self.subTest(label):
                self.setUp()
                head, tip = self.behind_head()
                if label == 'admission pending':
                    self.states('pending')
                if label in ('a check pending', 'a failed check'):
                    with open(os.path.join(self.tmp, 'ci-7'), 'w') as handle:  # `unit` pending; or passing, and `lint` failing
                        handle.write('pending\n' if label == 'a check pending' else 'pass\nlint\tfail\n')
                code, text = self.wait(iters=2)
                if label == 'both clear':
                    self.assertEqual((code, self.log('behind.log'), self.log('stages.log')), (0, self.judged(head, tip), []), text)
                elif label == 'a failed check':
                    self.assertEqual((code, self.log('behind.log'), self.merge_calls()), (2, [], []), text)
                else:
                    self.assertEqual((code, self.log('behind.log'), self.log('stages.log')[:1], self.merge_calls()),
                                     (4, [], ['rebase-confirm 7 fx7'], []), text)
                    self.assertEqual(self.log('flock.log'), [])  # the rebase order ran no merge, so no lock

    def test_a_pending_after_a_seen_success_also_lets_the_queued_head_skip_the_rebase(self):
        _, head = self.pull_request(7, 1)  # next moves as the first merge, on the queue's word, is refused
        self.states('success', 'pending', 'success', refusals=1)
        code, text = self.wait(MERGE_MOVES='landed-late')
        self.assertEqual((code, self.merged_prs(), self.log('stages.log')), (0, ['7'], []), text)
        self.assertEqual(self.log('behind.log'), self.judged(head, self.git('-C', os.path.join(self.tmp, 'seed'), 'rev-parse', 'HEAD')), text)

    def test_a_failed_trial_rebases_as_before(self):
        head, tip = self.behind_head()
        code, text = self.wait(TRIAL='1')
        self.assertEqual((code, self.merged_prs(), self.log('stages.log')[:1]), (0, ['7'], ['rebase-confirm 7 fx7']), text)
        self.assertEqual((self.log('behind.log'), head in self.log('merges.log')[0]), (self.judged(head, tip), False), text)

    def test_a_state_the_forge_does_not_call_mergeable_runs_no_trial(self):
        for state, mergeable in (('BEHIND', 0), ('BLOCKED', 0), ('UNKNOWN', 0), ('CLEAN', 1), ('UNSTABLE', 1), ('HAS_HOOKS', 1)):
            with self.subTest(state):
                self.setUp()
                self.merge_state = state
                head, tip = self.behind_head()
                code, text = self.wait()
                self.assertEqual((code, self.merged_prs()), (0, ['7']), text)
                self.assertEqual(text.count("wait-merge: not merging: the forge's merge state is '%s'" % state), 0 if mergeable else 1)
                if mergeable:
                    self.assertEqual((self.log('behind.log'), self.log('stages.log')), (self.judged(head, tip), []), text)
                else:
                    self.assertEqual((self.log('behind.log'), self.log('stages.log')[:1]), ([], ['rebase-confirm 7 fx7']), text)

    def test_next_moving_during_the_trial_does_not_merge(self):
        head, tip = self.behind_head(queued=False)
        code, text = self.wait(iters=2, TRIAL_MOVES='moved-in-trial')
        log = self.log('behind.log')
        self.assertEqual(([line.split()[0] for line in log], len(self.merge_calls())), (['verdict', 'trial'] * 2, 1), text)
        self.assertNotEqual(log[0].split()[-1], log[2].split()[-1], text)  # the second judgement is at the new tip
        self.assertEqual((code, self.merged_prs()), (0, ['7']), text)

    def test_a_merge_whose_state_cannot_be_read_again_is_not_rebased(self):
        self.behind_head()
        open(os.path.join(self.tmp, 'fail-reread'), 'w').close()  # the read after the merge fails once
        code, text = self.wait()
        self.assertEqual((code, self.merged_prs(), self.log('stages.log'), self.record(7)['state']), (0, ['7'], [], 'merged'), text)

    def test_a_detached_child_of_a_fetch_does_not_keep_the_lock(self):
        for nth, behind in ((1, False), (2, True)):  # the fetch in the lock; the second one, after a trial
            with self.subTest(fetch=nth):
                self.setUp()
                write_executable(os.path.join(self.bindir, 'git'), GIT_HOLDS)
                with open(os.path.join(self.tmp, 'hold-on-fetch'), 'w') as handle:
                    handle.write('%d\n' % nth)
                if behind:
                    self.behind_head(queued=False)
                else:
                    self.pull_request(7, 1)
                    os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
                self.states('success', refusals=1)  # the first merge is refused: a second try follows
                code, text = self.wait(iters=2, WAIT_MERGE_BEHIND_WINDOW='0')
                self.assertEqual((code, self.merged_prs(), self.tries()), (0, ['7'], ['flock -n', 'flock -n']), text)

    def test_a_held_lock_does_not_merge(self):
        self.pull_request(7, 1)
        os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
        self.held_lock()
        code, text = self.wait(iters=2, WAIT_MERGE_LOCK_WAIT='1')
        self.assertEqual((code, self.merge_calls(), self.tries()), (4, [], ['flock -n', 'flock -w 1'] * 2), text)

    def test_a_waited_lock_reads_admission_again_and_a_free_one_does_not(self):
        def reads():
            return len([call for call in self.calls() if '[0].state' in call])

        def waited(*states):
            self.setUp()
            self.pull_request(7, 1)
            os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
            self.states(*states)
            lock = self.held_lock()
            child = self.start(7, WAIT_MERGE_ITERS='1', WAIT_MERGE_LOCK_WAIT='1800')
            for _ in range(200):
                if any(line.startswith('flock -w') for line in self.log('flock.log')):
                    break
                time.sleep(0.1)
            lock.close()
            return self.finish(child)

        self.pull_request(7, 1)
        os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
        self.states('success')
        free = self.wait(iters=1)
        self.assertEqual((free[0], self.tries()), (0, ['flock -n']), free[1])
        free_reads = reads()
        code, text = waited('success')
        self.assertEqual((code, reads(), self.tries()), (0, free_reads + 1, ['flock -n', 'flock -w 1800']), text)
        code, text = waited('success', 'failure')  # read again at the lock: a failure is no merge
        self.assertEqual((code, self.merge_calls()), (4, []), text)

    def test_each_head_and_tip_is_judged_once(self):
        for verdict, trial, wanted in (('1', '0', ['verdict']), ('0', '1', ['verdict', 'trial'])):
            with self.subTest(verdict=verdict, trial=trial):
                self.setUp()
                self.behind_head(queued=False)
                code, text = self.wait(iters=4, VERDICT=verdict, TRIAL=trial)
                self.assertEqual((code, [line.split()[0] for line in self.log('behind.log')], self.merge_calls()), (4, wanted, []), text)
                self.assertEqual(self.tries(), ['flock -n'] * 4)  # the lock is let go after each try

    def test_no_protection_is_written(self):
        head, tip = self.behind_head(queued=False)
        code, text = self.wait()
        self.assertEqual((code, self.merged_prs(), self.log('behind.log')), (0, ['7'], self.judged(head, tip)), text)
        self.assertEqual([call for call in self.calls() if 'protection' in call or 'branches' in call], [])

    def test_an_empty_base_from_the_forge_is_never_merged(self):
        self.behind_head(queued=False)
        open(os.path.join(self.tmp, 'base-7'), 'w').close()
        code, text = self.wait(iters=2, VERDICT='real')
        self.assertEqual((code, self.merge_calls(), len(self.log('behind.log'))), (4, [], 1), text)
        self.assertIn(' --base  --head ', self.log('behind.log')[0])

    def test_a_forge_a_fetch_or_a_script_that_fails_never_merges(self):
        for broken in ('the forge', 'the fetch', 'the tip', 'the lock file', 'the script'):
            with self.subTest(broken):
                self.setUp()
                self.behind_head(queued=False)
                if broken == 'the forge':
                    self.merge_state = 'FAIL'
                elif broken == 'the fetch':
                    self.git('-C', self.root, 'remote', 'set-url', 'origin', os.path.join(self.tmp, 'nowhere.git'))
                elif broken == 'the tip':  # the fetch works but leaves no origin/trunk to read
                    self.git('-C', self.root, 'config', 'remote.origin.fetch', '+refs/heads/*:refs/remotes/other/*')
                    self.git('-C', self.root, 'update-ref', '-d', 'refs/remotes/origin/trunk')
                elif broken == 'the lock file':
                    os.mkdir(os.path.join(self.links, 'merge-trial.lock'))
                else:
                    os.unlink(os.path.join(self.links, 'merge_behind.py'))
                code, text = self.wait(iters=2)
                self.assertEqual((code, self.merge_calls()), (4, []), text)
                self.assertEqual(self.log('behind.log'), [], text)
                if broken == 'the forge':  # two tries, one line: said once for a head, tip and state
                    self.assertEqual(text.count("wait-merge: not merging: the forge's merge state is ''"), 1, text)
                if broken == 'the lock file':
                    self.assertEqual(self.log('flock.log'), [], text)  # no descriptor: flock is never asked
                if broken == 'the script':
                    self.assertRegex(text, r"wait-merge: .*merge_behind\.py")  # the script's own refusal, named

    def test_a_pr_merged_by_hand_during_the_trial_ends_through_exit_if_merged(self):
        head, tip = self.behind_head(queued=False)
        code, text = self.wait(TRIAL_MERGES='1')
        self.assertEqual((code, self.merge_calls(), self.log('behind.log')), (0, [], self.judged(head, tip)), text)
        self.assertIn('already MERGED at ' + head, text)

    def test_unusable_lock_and_window_settings_use_their_defaults(self):
        for value in ('x', '1.5'):
            with self.subTest(lock=value):
                self.setUp()
                self.pull_request(7, 1)
                os.unlink(os.path.join(self.links, 'pr-7-attest.argv'))
                code, text = self.wait(iters=1, WAIT_MERGE_LOCK_WAIT=value, FLOCK_BUSY='1')
                self.assertEqual((code, self.tries()), (4, ['flock -n', 'flock -w 1800']), text)
        for value, attempts in (('x', 61), ('0', 1), ('5', 6)):  # the first try, then one a second for the window
            with self.subTest(window=value):
                self.setUp()
                self.behind_head(queued=False)
                self.states('success', refusals=999)
                code, text = self.wait(iters=1, WAIT_MERGE_BEHIND_WINDOW=value)
                self.assertEqual((code, len(self.merge_calls())), (4, attempts), text)


for _name in [name for name in dir(MergeQueueTest) if name.startswith('test_') and name not in vars(BehindMergeTest)]:
    setattr(BehindMergeTest, _name, None)  # the window's cases only: not the queue's again


class WriterInHarnessTest(test_support.HarnessTest):
    """The real writer and the harness's plan validator (test_support.py): the wait's call writes the delivery note."""

    def test_with_the_slug_known_the_wait_exits_zero_and_the_attempt_holds_its_delivery_note(self):
        run = self.h.run('wait-merge.sh', self.h.wt, '7', test_support.SLUG)
        self.assertEqual((run.code, run.stdout.splitlines()[-1]), (0, 'MERGED NEXT'), run.pin())
        self.assertIn('python3 -B ~/.cache/example-pipeline/record_merge.py --worktree ~/Projects/example.git/wt-ship --pr 7 --commit NEXT --slug fixture-packet', run.trace)
        self.assertEqual(json.loads(pathlib.Path(self.h.attempt, 'delivery.json').read_text())['commit'], self.h.next_sha)


if __name__ == '__main__':
    unittest.main()
