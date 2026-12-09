"""bot_comments.sh against a stub gh: waits for the bot's review of the exact head, prints its inline
comments, and exits 3 (naming the head) when the bot has not reviewed it in time. The script names no project: the
repository is GH_REPO (owner/name), with no default; without it nothing is asked. Nothing here reaches GitHub."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'bot_comments.sh')
REPO = 'example/blank'
# The stub answers the reviews call with REVIEWS and the comments call with COMMENTS, and logs every call.
GH = ('#!/bin/bash\necho "gh $*" >> "$STUB_DIR/calls.log"\n'
      'case "$*" in *"/reviews"*) printf "%s" "$REVIEWS";; *"/comments"*) printf "%s" "$COMMENTS";; esac\n')


class BotCommentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='bot-comments-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        gh = os.path.join(self.tmp, 'gh')
        with open(gh, 'w') as handle:
            handle.write(GH)
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR)

    def run_script(self, reviews, comments='', wait='0', repo=REPO, bot='copilot', **extra):
        env = dict(os.environ, PATH=self.tmp + ':' + os.environ['PATH'], STUB_DIR=self.tmp, REVIEWS=reviews,
                   COMMENTS=comments, BOT_POLL='1', GH_REPO=repo, BOT_REVIEWER=bot)
        env.update(extra)
        return subprocess.run(['bash', SCRIPT, '554', 'abc123', wait], env=env, capture_output=True, text=True,
                              timeout=30)

    def calls(self):
        with open(os.path.join(self.tmp, 'calls.log')) as handle:
            return handle.read().splitlines()

    def test_comments_are_printed_once_copilot_has_reviewed_the_head(self):
        out = self.run_script('1', 'internal/app/failover.go:196\tnil provider panics')
        self.assertIn('failover.go:196', out.stdout)
        self.assertEqual(self.calls()[-1].startswith('gh api repos/%s/pulls/554/comments --paginate --jq' % REPO),
                         True, self.calls())

    def test_no_review_of_the_head_in_time_exits_three(self):
        self.assertEqual(self.run_script('0').returncode, 3)

    def test_no_review_of_the_head_names_the_head(self):
        self.assertIn('abc123', self.run_script('0').stdout)

    def test_the_message_names_the_bot_the_profile_names(self):
        self.assertEqual(self.run_script('0', bot='second-bot').stdout, 'SECOND-BOT HAS NOT REVIEWED abc123 after 0s\n')

    def sleeps(self, **extra):
        """The seconds the script sleeps between asks, read from a sleep stub, when it waits 2 s for a review."""
        sleep = os.path.join(self.tmp, 'sleep')
        with open(sleep, 'w') as handle:
            handle.write('#!/bin/bash\necho "$1" >> "$STUB_DIR/sleeps.log"\n')
        os.chmod(sleep, 0o755)
        self.run_script('0', wait='2', **extra)
        with open(os.path.join(self.tmp, 'sleeps.log')) as handle:
            return handle.read().split()

    def test_the_old_poll_name_still_reads_when_the_new_one_is_not_set(self):
        self.assertEqual(self.sleeps(BOT_POLL='', COPILOT_POLL='2'), ['2'])

    def test_the_new_poll_name_wins_over_the_old_name(self):
        self.assertEqual(self.sleeps(BOT_POLL='1', COPILOT_POLL='2'), ['1', '1'])

    def test_without_a_repository_nothing_is_asked(self):
        result = self.run_script('1', repo='')
        self.assertEqual((result.returncode, result.stdout), (1, ''))
        self.assertIn('usage: GH_REPO=owner/name BOT_REVIEWER=login bot_comments.sh PR HEAD [WAIT_SECONDS]', result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'calls.log')))

    def test_the_bot_asked_about_is_the_one_named(self):
        self.run_script('1', bot='other-bot[bot]')
        self.assertEqual([call.count('test("other-bot[bot]";"i")') for call in self.calls()], [1, 1])

    def test_a_bot_whose_name_would_break_the_query_is_refused_before_anything_is_asked(self):
        result = self.run_script('1', bot='a"b')
        self.assertEqual((result.returncode, os.path.exists(os.path.join(self.tmp, 'calls.log'))), (2, False))

    def test_with_no_bot_named_the_script_says_so_and_asks_nothing(self):
        result = self.run_script('1', bot='')
        self.assertEqual((result.returncode, result.stdout, os.path.exists(os.path.join(self.tmp, 'calls.log'))),
                         (0, 'NO BOT REVIEWER IS NAMED in the profile (review.bot_reviewer)\n', False))

    def test_without_the_variable_at_all_it_is_a_usage_error(self):
        env = {k: v for k, v in os.environ.items() if k != 'BOT_REVIEWER'}
        env.update(GH_REPO=REPO)
        result = subprocess.run(['bash', SCRIPT, '554', 'abc123', '0'], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, 'BOT_REVIEWER' in result.stderr), (1, True))


if __name__ == '__main__':
    unittest.main()
