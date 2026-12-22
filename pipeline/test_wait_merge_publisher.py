"""wait-merge.sh and the publisher unit the profile names (services.publisher), on the blank profile, with stubs for
`systemctl` and `journalctl` and a throwaway publisher home (FACTORY_PUBLISHER_HOME) holding the files
`runner.admission.health` reads: the new unit (software-factory-publisher.service) is judged by its unit state and by
`health`, every failure being exit 3 with the reason (never 4, which stays "not merged in time"), and is never
started here; any other named unit keeps the old check (one restart) and never asks health; no unit, no question."""
import json
import os
import time

import test_wait_merge as base

NEW = 'software-factory-publisher.service'
OLD = 'legacy-admission.service'
SYSTEMCTL = r'''#!/bin/bash
echo "systemctl $*" >> "$STUB_DIR/calls.log"
case "$2" in
  is-enabled) echo "${UNIT_ENABLED:-enabled}";;
  is-active) echo "${UNIT_ACTIVE:-active}"; [[ ${UNIT_ACTIVE:-active} == active ]];;
esac
exit 0
'''
JOURNALCTL = '#!/bin/bash\necho "Dec 10 unit failed: boom"\n'
CHATTY_PYTHON = r'''#!/bin/bash
if [[ "$*" == *runner.admission.health* ]]; then exec seq 1 20000; fi
exec /usr/bin/python3 "$@"
'''
PINNED, TIP = 'a' * 64, 'b' * 64


class PublisherUnitTest(base.WaitMergeTest):
    """The harness of test_wait_merge.py; its own specs are not run again here (set to None, the loader skips them)."""

    UNIT = NEW
    PROFILE_TEXT = base.profile_text().replace('publisher = ""', 'publisher = "%s"' % NEW)

    def setUp(self):
        super().setUp()
        base.write_executable(os.path.join(self.bindir, 'systemctl'), SYSTEMCTL)
        base.write_executable(os.path.join(self.bindir, 'journalctl'), JOURNALCTL)
        self.publisher_home = os.path.join(self.tmp, 'publisher')
        self.health({'status': 'up', 'remaining': 900, 'skew': 0})

    def health(self, document, beat=None):
        """The publisher home with project `shadowed` (not the profile's name `blank`: the
        wait must ask by the profile's repository slug, example/blank) and its worker's health file."""
        state = os.path.join(self.publisher_home, 'projects', 'shadowed', 'state')
        os.makedirs(state, exist_ok=True)
        with open(os.path.join(self.publisher_home, 'projects.toml'), 'w') as handle:
            handle.write('[[project]]\nname = "shadowed"\nrepository = "example/blank"\nrepository_id = 1\n'
                         'branch = "trunk"\nmode = "shadow"\n')
        with open(os.path.join(state, 'health.json'), 'w') as handle:
            json.dump(document, handle)
        heartbeat = os.path.join(state, 'heartbeat')
        open(heartbeat, 'w').close()
        os.utime(heartbeat, (beat or time.time(),) * 2)

    def run_script(self, *args, **extra):
        extra.setdefault('FACTORY_PUBLISHER_HOME', self.publisher_home)
        return super().run_script(*args, **extra)

    def systemctl_calls(self):
        return [call for call in self.calls() if call.startswith('systemctl')]


for _name in [n for n in dir(base.WaitMergeTest) if n.startswith('test')]:
    setattr(PublisherUnitTest, _name, None)


class NewUnitTest(PublisherUnitTest):
    def test_an_up_publisher_lets_the_wait_go_on_and_is_never_started(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertEqual([c for c in self.systemctl_calls() if ' start ' in c or 'reset-failed' in c], [])

    def test_a_healthy_health_that_prints_many_lines_is_still_up_not_sigpipe(self):
        base.write_executable(os.path.join(self.bindir, 'python3'), CHATTY_PYTHON)
        result = self.run_script()
        self.assertEqual((result.returncode, result.stderr.splitlines()), (0, ['wait-merge: PR 7 merged, no slug known, no record written']))

    def test_a_down_project_is_exit_three_with_the_reason(self):
        self.health({'status': 'down', 'reason': 'scan failed 20 times'})
        result = self.run_script('pending', 'rescanning', iters=3)
        self.assertEqual(result.returncode, 3)
        self.assertIn('ADMISSION PUBLISHER DOWN: shadowed down: scan failed 20 times', result.stderr)

    def test_a_silent_worker_is_exit_three(self):
        self.health({'status': 'up'}, beat=time.time() - 1000)
        self.assertEqual(self.run_script(iters=3).returncode, 3)

    def test_policy_unacknowledged_is_exit_three_at_once_naming_both_hashes_never_four(self):
        self.health({'status': 'up', 'policy_unacknowledged': {'pinned': PINNED, 'tip': TIP}})
        result = self.run_script('pending', 'rescanning', iters=3)
        self.assertEqual(result.returncode, 3)
        self.assertIn('policy_unacknowledged: pinned %s tip %s' % (PINNED, TIP), result.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith('gh pr checks')], [])  # no poll first

    def test_an_unknown_project_is_exit_three_too(self):
        os.remove(os.path.join(self.publisher_home, 'projects.toml'))
        result = self.run_script(iters=3)
        self.assertEqual(result.returncode, 3)
        self.assertIn('ADMISSION PUBLISHER DOWN: health: ', result.stderr)

    def test_a_masked_unit_is_exit_three_and_never_started(self):
        result = self.run_script(UNIT_ENABLED='masked')
        self.assertEqual(result.returncode, 3)
        self.assertIn('unit %s is masked' % NEW, result.stderr)
        self.assertEqual([c for c in self.systemctl_calls() if ' start ' in c], [])

    def test_a_failing_unit_is_exit_three_with_its_journal_line_and_never_started(self):
        result = self.run_script(UNIT_ACTIVE='failed')
        self.assertEqual(result.returncode, 3)
        self.assertIn('unit %s is not active: Dec 10 unit failed: boom' % NEW, result.stderr)
        self.assertEqual([c for c in self.systemctl_calls() if ' start ' in c], [])

    def test_a_pr_already_merged_at_the_head_ends_the_wait_even_with_the_unit_masked(self):
        open(os.path.join(self.tmp, 'merged'), 'w').close()
        result = self.run_script(UNIT_ENABLED='masked')
        self.assertEqual((result.returncode, result.stdout.strip().splitlines()[-1]), (0, 'MERGED ' + self.head))
        self.assertEqual(self.systemctl_calls(), [])

    def test_exit_four_stays_not_merged_in_time(self):
        self.assertEqual(self.run_script('pending', 'rescanning', iters=3).returncode, 4)


class OldUnitTest(PublisherUnitTest):
    PROFILE_TEXT = base.profile_text().replace('publisher = ""', 'publisher = "%s"' % OLD)

    def test_health_is_not_asked_about_another_unit(self):
        self.health({'status': 'down', 'reason': 'ignored'})
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        self.assertEqual([c for c in self.systemctl_calls() if 'is-enabled' in c], [])

    def test_a_dead_old_unit_gets_one_restart_then_exit_three(self):
        result = self.run_script(UNIT_ACTIVE='failed')
        self.assertEqual(result.returncode, 3)
        self.assertEqual([c for c in self.systemctl_calls() if ' start ' in c], ['systemctl --user start ' + OLD])


class NoUnitTest(PublisherUnitTest):
    PROFILE_TEXT = base.profile_text()

    def test_a_profile_naming_no_unit_starts_and_asks_about_none(self):
        self.assertEqual(self.run_script(UNIT_ACTIVE='failed').returncode, 0)
        self.assertEqual(self.systemctl_calls(), [])
