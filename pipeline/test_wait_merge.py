"""wait-merge.sh on the blank profile (pipeline/testdata/blank-profile.toml), on a throwaway project: exit 0 only
when merged, 4 when never merged, 5 on a persistent failed admission status, 6 on an open review conversation (named).
The script names no project: the repository, the admission status it polls, the publisher, the checks that gate the
merge (checks.required), the log patterns of a failed check (checks.real_failure, checks.infrastructure) and the
merge command (commands.merge; the blank profile's is empty, the built-in `gh pr merge PR --merge`) come from the
profile of the worktree's project, so here `gh` is asked about example/blank for the status `blank/admission`, and
the publisher is not asked about at all (the blank profile has none). The project is a bare clone with one worktree, its
trunk holding the blank profile and its home naming that commit; review_threads.sh is linked where the profile says
the scripts are, as install.sh links them. Nothing here reaches GitHub or a user unit."""
import gc
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
import warnings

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

    def run_script(self, state='success', description='admitted', iters=40, threads='', **extra):
        return subprocess.run(['bash', SCRIPT, self.wt, '7'], capture_output=True, text=True, timeout=60,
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


if __name__ == '__main__':
    unittest.main()
