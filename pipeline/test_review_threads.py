"""review_threads.sh against a stub gh: 0 when every conversation is resolved, 1 naming each unresolved one
(a bot reviewer counts), 2 when GitHub cannot be read. Nothing here reaches GitHub."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'review_threads.sh')
GH = '#!/bin/bash\necho "gh $*" >> "$STUB_DIR/calls.log"\nprintf "%s" "$GH_OUT"\nexit "${GH_RC:-0}"\n'


class ReviewThreadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='review-threads-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        gh = os.path.join(self.tmp, 'gh')
        with open(gh, 'w') as handle:
            handle.write(GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)

    def run_script(self, out='', rc=0):
        env = dict(os.environ, PATH=self.tmp + ':' + os.environ['PATH'], STUB_DIR=self.tmp, GH_OUT=out, GH_RC=str(rc))
        return subprocess.run(['bash', SCRIPT, '549'], env=env, capture_output=True, text=True, timeout=30)

    def test_no_unresolved_conversation_exits_zero(self):
        self.assertEqual(self.run_script('').returncode, 0)

    def test_an_unresolved_bot_conversation_exits_one(self):
        self.assertEqual(self.run_script('Copilot scripts/ci_coverage.py:56 credits commented-out commands\n').returncode, 1)

    def test_the_unresolved_conversation_is_named(self):
        result = self.run_script('Copilot scripts/ci_coverage.py:56 credits commented-out commands\n')
        self.assertIn('Copilot scripts/ci_coverage.py:56', result.stderr)

    def test_an_unreadable_api_exits_two(self):
        self.assertEqual(self.run_script('HTTP 502', rc=1).returncode, 2)

    def test_only_unresolved_threads_are_asked_for(self):
        self.run_script('')
        with open(os.path.join(self.tmp, 'calls.log')) as handle:
            self.assertIn('select(.isResolved|not)', handle.read())


if __name__ == '__main__':
    unittest.main()
