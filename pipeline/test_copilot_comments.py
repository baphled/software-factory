"""copilot_comments.sh against a stub gh: waits for Copilot's review of the exact head, prints its inline
comments, and exits 3 (naming the head) when Copilot has not reviewed it in time. Nothing here reaches GitHub."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'copilot_comments.sh')
# The stub answers the reviews call with REVIEWS and the comments call with COMMENTS.
GH = ('#!/bin/bash\ncase "$*" in *"/reviews"*) printf "%s" "$REVIEWS";; *"/comments"*) printf "%s" "$COMMENTS";; esac\n')


class CopilotCommentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='copilot-comments-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        gh = os.path.join(self.tmp, 'gh')
        with open(gh, 'w') as handle:
            handle.write(GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)

    def run_script(self, reviews, comments='', wait='0'):
        env = dict(os.environ, PATH=self.tmp + ':' + os.environ['PATH'], REVIEWS=reviews, COMMENTS=comments,
                   COPILOT_POLL='1')
        return subprocess.run(['bash', SCRIPT, '554', 'abc123', wait], env=env, capture_output=True, text=True,
                              timeout=30)

    def test_comments_are_printed_once_copilot_has_reviewed_the_head(self):
        out = self.run_script('1', 'internal/app/failover.go:196\tnil provider panics')
        self.assertIn('failover.go:196', out.stdout)

    def test_no_review_of_the_head_in_time_exits_three(self):
        self.assertEqual(self.run_script('0').returncode, 3)

    def test_no_review_of_the_head_names_the_head(self):
        self.assertIn('abc123', self.run_script('0').stdout)


if __name__ == '__main__':
    unittest.main()
