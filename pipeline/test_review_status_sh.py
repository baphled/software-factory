"""review-status.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what
it prints and how it exits, for a running review, a stalled one, a finished one and a key with nothing to show, on
the stub harness in test_support.py. Nothing reaches the real ~/.pi or the real ~/.cache: the session file is a
fixture under the temporary HOME, and "running" is a decoy process whose command line is what `pgrep -f` looks
for (the real pgrep, unlogged; no real review matches the fixture's session id). The script has no failure exit:
every record ends in 0, the two without output included.

What the fixture gives it: `fx.sid` naming this run's session id (`reviewer-session-` and six characters of a uuid:
another run of the suite at the same time has another, so the real pgrep finds this run's decoy alone), and (unless
a test says otherwise) one session file for it, `~/.pi/agent/sessions/2026-12-07/abc_<that id>.jsonl`: a session
record at 19:00:00, two tool calls, the last at 19:01:00. The seconds since the file changed are the wall clock's,
so the records hold NS for them. `ls`, `pgrep`, `basename` and `sed` are the real ones and leave no trace line.

The project in code (job project-agnostic): the script takes no worktree, so it reads the profile when FACTORY_HOME
names a home (the six lines after its own in every record: `profile.py env`, then the loader's git calls) and looks
for the session files in the profile's paths.work; with no home named it looks in the default folder,
~/.cache/software-factory, and reads no profile. The fixture project is the example of
`testdata/example-profile.toml`, which the harness installs as its profile (test_support.py): the folder is the
one the harness made for it.
"""
import os
import re
import subprocess
import sys
import time
import unittest
import uuid

from test_support import HarnessTest, record

HERE = os.path.dirname(os.path.abspath(__file__))

# This run's session id: unique on the machine, so the real pgrep of review-status.sh finds this run's decoy and no
# other run's (with a constant one, two suites at once each showed the other's decoy as a running review). Its own
# part is six characters of a uuid: the harness's normaliser reads a run of seven or more hex characters as the name
# of a git object, which this is not.
SID = "reviewer-session-" + uuid.uuid4().hex[:6]
SESSION = "~/.pi/agent/sessions/2026-12-07/abc_%s.jsonl" % SID
LAST = "   last command (19:01:00): cd ~/Projects/example.git/wt-ship && git diff --stat origin/next HEAD"
STATUS = "fx: %s; started 19:00:00 UTC; 2 tool calls; no session activity for NS"
DECOY = 'exec -a "pi-review.sh QA-Engineer /x %s" sleep 60' % SID  # what pgrep -f "pi-review.sh .* <sid>" finds
# The loader with a home and no worktree: the common dir is found from the home's repository. Every record but the
# last holds these lines after the script's own.
LOOKUP = ["python3 -I ~/Projects/software-factory/pipeline/profile.py env",
          "git -C ~/Projects/example.git rev-parse --path-format=absolute --git-common-dir",
          "git -C ~/Projects/example.git worktree list --porcelain",
          "git -C ~/Projects/example.git rev-parse --verify <commit>^{commit}",
          "git -C ~/Projects/example.git ls-tree -l -z <commit> -- factory.toml",
          "git -C ~/Projects/example.git cat-file blob <commit>:factory.toml"]


def record_with_lookup(text, **long_lines):
    """record() with the loader's lines put after the script's own line in the trace."""
    lines = text.split("\n")
    at = next(i for i, line in enumerate(lines) if line.startswith("review-status.sh")) + 1
    return record("\n".join(lines[:at] + LOOKUP + lines[at:]), **long_lines)
LINES = [
    '{"type":"session","timestamp":"2026-12-07T19:00:00.000Z","id":"%s"}' % SID,
    '{"timestamp":"2026-12-07T19:00:05.000Z","message":{"role":"user","content":[{"type":"text","text":"review"}]}}',
    '{"timestamp":"2026-12-07T19:00:10.000Z","message":{"role":"assistant","content":[{"type":"toolCall","id":"c1",'
    '"name":"read","arguments":{"path":"README.md"}}]}}',
    '{"timestamp":"2026-12-07T19:01:00.000Z","message":{"role":"assistant","content":[{"type":"toolCall","id":"c2",'
    '"name":"bash","arguments":{"command":"cd ~/Projects/example.git/wt-ship && git diff --stat origin/next HEAD"}}]}}',
    "not json",
]

WORKING = record_with_lookup("""\
exit 0
--- stdout
@WORKING@
@LAST@
--- stderr
--- trace
review-status.sh fx
python3 - fx yes @SESSION@
""", WORKING=STATUS % "working", LAST=LAST, SESSION=SESSION)
STALLED = record_with_lookup("""\
exit 0
--- stdout
@STALLED@
@LAST@
--- stderr
--- trace
review-status.sh fx
python3 - fx yes @SESSION@
""", STALLED=STATUS % "STALLED?", LAST=LAST, SESSION=SESSION)
FINISHED = record_with_lookup("""\
exit 0
--- stdout
@FINISHED@
@LAST@
--- stderr
--- trace
review-status.sh fx
python3 - fx no @SESSION@
""", FINISHED=STATUS % "finished", LAST=LAST, SESSION=SESSION)
NOT_RUNNING = record_with_lookup("""\
exit 0
--- stdout
--- stderr
--- trace
review-status.sh fx
""")
NO_FILE_YET = record_with_lookup("""\
exit 0
--- stdout
fx: running=yes, no session file yet
--- stderr
--- trace
review-status.sh fx
@PY@
""", PY="python3 - fx yes ")
NOT_RUNNING_NO_FILE = record_with_lookup("""\
exit 0
--- stdout
--- stderr
--- trace
review-status.sh fx
""")
UNKNOWN_KEY = record_with_lookup("""\
exit 0
--- stdout
--- stderr
--- trace
review-status.sh zz
""")
EVERY_SID = record_with_lookup("""\
exit 0
--- stdout
@WORKING@
@LAST@
--- stderr
--- trace
review-status.sh
python3 - fx yes @SESSION@
""", WORKING=STATUS % "working", LAST=LAST, SESSION=SESSION)
NO_SID_AT_ALL = record_with_lookup("""\
exit 0
--- stdout
--- stderr
basename: missing operand
Try 'basename --help' for more information.
--- trace
review-status.sh
""")


def pin(run):
    """run.pin() with the wall-clock seconds since the session file changed as NS."""
    return re.sub(r"activity for \d+s", "activity for NS", run.pin())


class ReviewStatusTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.p = self.h.pipeline
        self.h._write(".cache/example-pipeline/fx.sid", SID + "\n")
        self.session = self.h._write(".pi/agent/sessions/2026-12-07/abc_" + SID + ".jsonl", "\n".join(LINES) + "\n")

    def running(self):
        """A process whose command line is what review-status.sh's pgrep looks for; killed and reaped at the end."""
        decoy = subprocess.Popen(["bash", "-c", DECOY])

        def stop():
            decoy.kill()
            decoy.wait()

        self.addCleanup(stop)
        deadline = time.monotonic() + 5
        while subprocess.run(["pgrep", "-f", "--", "pi-review.sh .* " + SID], capture_output=True).returncode:
            if time.monotonic() > deadline:
                self.fail("the decoy did not start")
            time.sleep(0.02)
        return decoy

    def status(self, *args, **extra):
        """One run with the fixture's home named (the script takes no worktree)."""
        extra.setdefault("FACTORY_HOME", self.h.factory)
        return pin(self.h.run("review-status.sh", *args, **extra))

    def test_a_running_review_with_a_session_file_is_working_and_shows_its_last_command(self):
        self.running()
        os.utime(self.session, None)
        self.assertEqual(self.status("fx"), WORKING)

    def test_a_running_review_silent_for_more_than_five_minutes_is_stalled(self):
        self.running()
        old = time.time() - 600
        os.utime(self.session, (old, old))
        self.assertEqual(self.status("fx"), STALLED)

    def test_a_finished_review_is_shown_only_when_asked_for_all(self):
        self.assertEqual(self.status("fx"), NOT_RUNNING)
        self.h.forget_trace()
        self.assertEqual(self.status("fx", ALL="1"), FINISHED)

    def test_a_running_review_with_no_session_file_yet_says_so_and_one_that_is_not_running_is_skipped(self):
        decoy = self.running()
        os.remove(self.session)
        self.assertEqual(self.status("fx"), NO_FILE_YET)
        self.h.forget_trace()
        self.assertEqual(self.status("fx", ALL="1"), NO_FILE_YET)
        decoy.kill()
        decoy.wait()
        self.h.forget_trace()
        self.assertEqual(self.status("fx"), NOT_RUNNING_NO_FILE)

    def test_a_key_without_a_sid_is_skipped_and_no_key_means_every_sid(self):
        self.assertEqual(self.status("zz"), UNKNOWN_KEY)
        self.running()
        self.h.forget_trace()
        self.assertEqual(self.status(), EVERY_SID)

    def test_the_session_id_is_this_run_s_own(self):
        """Two suites running at once share nothing the real pgrep finds: the id is shaped for the script and the
        harness (six hex characters after its prefix: a run of seven or more would be read as a git object's name),
        and another process importing this module gets another one."""
        self.assertRegex(SID, r"^reviewer-session-[0-9a-f]{6}$")
        other = subprocess.run([sys.executable, "-c", "import test_review_status_sh as module; print(module.SID)"],
                               capture_output=True, text=True, check=True, timeout=60, cwd=HERE)
        self.assertNotEqual(other.stdout.strip(), SID)

    def test_with_no_sid_at_all_nothing_is_shown_and_basename_complains(self):
        os.remove(os.path.join(self.p, "fx.sid"))
        self.assertEqual(self.status(), NO_SID_AT_ALL)

    def test_with_no_home_named_the_default_folder_is_read_and_no_profile(self):
        """FACTORY_HOME empty: the script reads FACTORY_DEFAULT, ~/.cache/software-factory, which holds nothing here
        (fx.sid is where the profile puts it), so nothing is shown; no loader runs."""
        run = self.h.run("review-status.sh", "fx", FACTORY_HOME="")
        self.assertEqual((run.code, run.stdout, run.stderr), (0, "", ""))
        self.assertEqual(run.trace, ["review-status.sh fx"])


if __name__ == "__main__":
    unittest.main()
