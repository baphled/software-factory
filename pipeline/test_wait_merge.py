"""wait-merge.sh against stub gh, git and systemctl: exit 0 only when merged, 4 when never merged, 5 on a
persistent failed admission status. Nothing here reaches GitHub."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'wait-merge.sh')

GH = r'''#!/bin/bash
echo "gh $*" >> "$STUB_DIR/calls.log"
case "$1 $2" in
  "api graphql") printf '%s' "$THREADS";;
  "pr checks") printf 'Lint & Format\tpass\nTest (ubuntu-latest)\tpass\nBuild\tpass\n';;
  "pr view")
    if [[ "$*" == *"--json state --jq .state"* ]]; then [[ -e $STUB_DIR/merged ]] && echo MERGED || echo OPEN
    else [[ -e $STUB_DIR/merged ]] && echo "MERGED abc123" || echo "OPEN "; fi;;
  "api repos/baphled/FlowState/commits/deadbeef/status")
    case "$*" in
      *'[0].description'*) echo "$ADMISSION_DESCRIPTION";;
      *'[0].state'*) echo "$ADMISSION_STATE";;
    esac;;
esac
exit 0
'''
GIT = '#!/bin/bash\n[[ $1 == rev-parse ]] && echo deadbeef\nexit 0\n'
SYSTEMCTL = '#!/bin/bash\necho active\n'
MERGE_PR = '#!/bin/bash\ntouch "$STUB_DIR/merged"\necho merged\n'


class WaitMergeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='wait-merge-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        bindir = os.path.join(self.tmp, 'bin')
        os.makedirs(bindir)
        for name, body in (('gh', GH), ('git', GIT), ('systemctl', SYSTEMCTL)):
            self.write(os.path.join(bindir, name), body)
        self.wt = os.path.join(self.tmp, 'wt')
        os.makedirs(self.wt + '/scripts')
        self.write(self.wt + '/scripts/merge_pr.sh', MERGE_PR)
        self.bindir = bindir
        # The script finds review_threads.sh beside itself, so run a copy of both from the temp directory.
        self.script = os.path.join(self.tmp, 'wait-merge.sh')
        shutil.copy(SCRIPT, self.script)
        shutil.copy(os.path.join(HERE, 'review_threads.sh'), os.path.join(self.tmp, 'review_threads.sh'))

    @staticmethod
    def write(path, body):
        with open(path, 'w') as handle:
            handle.write(body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run_script(self, state, description='', iters=40, threads=''):
        env = dict(os.environ, PATH=self.bindir + ':' + os.environ['PATH'], STUB_DIR=self.tmp, THREADS=threads,
                   ADMISSION_STATE=state, ADMISSION_DESCRIPTION=description,
                   WAIT_MERGE_POLL='0', WAIT_MERGE_ITERS=str(iters))
        return subprocess.run(['bash', self.script, self.wt, '7'], env=env, capture_output=True, text=True, timeout=60)

    def test_merged_path_exits_zero(self):
        result = self.run_script('success', 'admitted')
        self.assertEqual((result.returncode, result.stdout.strip().splitlines()[-1]), (0, 'MERGED abc123'))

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

    def test_an_open_review_conversation_stops_with_six(self):
        result = self.run_script('success', 'admitted', threads='Copilot a.py:3 finding\n')
        self.assertEqual(result.returncode, 6)

    def test_an_open_review_conversation_is_named(self):
        result = self.run_script('success', 'admitted', threads='Copilot a.py:3 finding\n')
        self.assertIn('Copilot a.py:3', result.stderr)


if __name__ == '__main__':
    unittest.main()
