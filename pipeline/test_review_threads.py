"""review_threads.sh against a stub gh: 0 when every conversation is resolved, 1 naming each unresolved one
(a bot reviewer counts), 2 when GitHub cannot be read. The script names no project: the repository is an argument
(owner/name) with no default; without it nothing is asked. Nothing here reaches GitHub."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'review_threads.sh')
REPO = 'example/blank'
USAGE = 'usage: review_threads.sh PR REPO'
GH = '#!/bin/bash\necho "gh $*" >> "$STUB_DIR/calls.log"\nprintf "%s" "$GH_OUT"\nexit "${GH_RC:-0}"\n'


class ReviewThreadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='review-threads-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        gh = os.path.join(self.tmp, 'gh')
        with open(gh, 'w') as handle:
            handle.write(GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)

    def run_script(self, *args, out='', rc=0):
        env = dict(os.environ, PATH=self.tmp + ':' + os.environ['PATH'], STUB_DIR=self.tmp, GH_OUT=out, GH_RC=str(rc))
        return subprocess.run(['bash', SCRIPT, '549', *args], env=env, capture_output=True, text=True, timeout=30)

    def calls(self):
        """Every line gh was called with, or [] when it was not called."""
        path = os.path.join(self.tmp, 'calls.log')
        with open(path) as handle:
            return handle.read().splitlines() if os.path.exists(path) else []

    FOUND = 'Copilot scripts/ci_coverage.py:56 credits commented-out commands\n'

    def test_no_unresolved_conversation_exits_zero(self):
        self.assertEqual(self.run_script(REPO).returncode, 0)

    def test_an_unresolved_bot_conversation_exits_one(self):
        self.assertEqual(self.run_script(REPO, out=self.FOUND).returncode, 1)

    def test_the_unresolved_conversation_is_named(self):
        result = self.run_script(REPO, out=self.FOUND)
        self.assertIn('Copilot scripts/ci_coverage.py:56', result.stderr)

    def test_an_unreadable_api_exits_two(self):
        self.assertEqual(self.run_script(REPO, out='HTTP 502', rc=1).returncode, 2)

    def test_only_unresolved_threads_are_asked_for_on_the_repository_given(self):
        self.run_script(REPO)
        self.assertEqual(self.calls(), ['gh api graphql -f query=query($o:String!,$n:String!,$p:Int!){repository(owner:$o,'
                                     'name:$n){pullRequest(number:$p){reviewThreads(first:100){nodes{isResolved path line '
                                     'originalLine comments(first:1){nodes{author{login} body}}}}}}} -f o=example -f n=blank '
                                     '-F p=549 --jq .data.repository.pullRequest.reviewThreads.nodes[]|select(.isResolved|not)|'
                                     '"\\(.comments.nodes[0].author.login) \\(.path):\\(.line // .originalLine) '
                                     '\\(.comments.nodes[0].body|gsub("\\\\s+";" ")|.[0:120])"'])

    def test_without_a_repository_it_is_usage_and_nothing_is_asked(self):
        result = self.run_script('')
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn(USAGE, result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.log')))


if __name__ == '__main__':
    unittest.main()
