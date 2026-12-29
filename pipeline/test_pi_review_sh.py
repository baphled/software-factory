"""pi-review.sh as it runs today, recorded not designed (7 December 2026): the commands it runs in order, what it
prints and how it exits, for the normal case and two failures, on the stub harness in test_support.py. The `pi`
stub records its exact argv and the system-prompt text, so the bytes pi-review.sh builds are pinned here by their
sha256. Nothing reaches a model, the real ~/.pi or the real ~/.cache. A change to pi-review.sh, or to the shape of
an agent definition, changes these records on purpose.

What the fixture gives it: the agent definitions under `~/.pi/agent/agents/` (AGENTS in test_support.py), a prompt
file, and the virtualenv's python with the system's PyYAML on PYTHONPATH (the one thing the virtualenv lacks).

The project in code (job project-agnostic): a session's model, when its agent file names none, is the worktree's
profile (`review.agent_model`), read after the agent's definition is found and before anything is run: the six
lines `profile.py env` and the loader's git calls in every record that gets that far. The fixture project is the
example of `testdata/example-profile.toml`, which the harness installs as its profile (test_support.py), so the
default model in these records is the profile's review.agent_model; the last test puts the blank profile in its
place and runs the same agent.

The plan-review turn with `--plan PLAN_FILE` (PlanReviewTurnTest, at the end) runs the real `plan_lint.py` inside the
harness: for that class alone the fixture worktree's HEAD holds the example profile and this repository's admission
policy, which the lint reads, and the plans are test_plan_lint's, under the evidence tree's `Knowledge/Plans`.
"""
import datetime
import glob
import hashlib
import json
import os
import shutil
import signal
import subprocess
import tomllib
import unittest

import validate_plan
from test_delivery_dir import store_profile
from test_plan_lint import good_plan
from test_support import PROFILE, UUID7, HarnessTest, Run, agent_body, fixture_text, logged, record, write_executable, yaml_path
from test_ship_sh import LOOKUP

PROMPT = "Review the fixture PR. Answer APPROVE or REJECT first.\n"
# What pi is handed: the prompt file read with $(cat ...), which strips its trailing newlines.
PASSED = PROMPT.rstrip("\n")
REPLY = "APPROVE: the fixture change is sound."
ARGV = "pi-review.sh QA-Engineer ~/Projects/example.git/wt-ship ~/prompt.txt reviewer-session-0002"
GIVEN = "01990000-0000-7000-8000-000000000001"  # a uuid7: what the observation accepts as a Pi session
PARSE = "python3 - ~/.pi/agent/agents/QA-Engineer.md ~/tmp/tmp.XXXXXX"
HOOK = os.path.join("templates", "pi", "extensions", "plan-lint-turn.ts")  # the plan lint hook a --turn loads
# The system prompt: the agent definition's text after its front matter, handed to pi as a file (named after
# --append-system-prompt) that the script removes on exit. One sha256 per agent; the text is AGENTS in test_support.
SYSTEM_PROMPT_SHA = {
    "QA-Engineer": "b7eee3831ecdf293e27c1e6a73c9da62254421c6a6d0e4f8db62910cf4503321",
    "reader": "26cc63774de8af3283a97bcb35a474ea5958e1d289177b4f1937652ea8d7924f",
    "minimal": "53936655777c8b838fd5703d419a1892a3a18d0b497c3346b45666a259578039",
}


def pi_call(timeout, agent, model, tools, sid="reviewer-session-0002"):
    """The trace line of the one call pi-review.sh makes, as the timeout wrapper logs it."""
    args = ["timeout", "--signal=TERM", "--kill-after=30", str(timeout), "pi", "-p", "--session-id", sid,
            "--name", agent, "--model", model, "--thinking", "high", "--append-system-prompt", "~/tmp/tmp.XXXXXX"]
    return logged(*(args + (["--tools", tools] if tools else []) + [PASSED]))


NORMAL = record("""\
exit 0
--- stdout
reviewer-session-0002
""" + REPLY + """
--- stderr
--- trace
@ARGV@
@LOOKUP@
@PARSE@
@PI_CALL@
pi 14 args; exit 0
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP), PARSE=PARSE,
    PI_CALL=pi_call(1500, "QA-Engineer", "router/smart", "read,grep,bash"))

GENERATED = record("""\
exit 0
--- stdout
UUID
""" + REPLY + """
--- stderr
--- trace
pi-review.sh QA-Engineer ~/Projects/example.git/wt-ship ~/prompt.txt
python3 -c import uuid;print(uuid.uuid7())
@LOOKUP@
@PARSE@
@PI_CALL@
pi 14 args; exit 0
""", LOOKUP="\n".join(LOOKUP), PARSE=PARSE,
    PI_CALL=pi_call(1500, "QA-Engineer", "router/smart", "read,grep,bash", sid="UUID"))

TURN = "~/Projects/software-factory/pipeline/pi-review.sh --turn"
ARGS = "QA-Engineer ~/Projects/example.git/wt-ship ~/prompt.txt"  # a normalised output shows the id GIVEN as UUID
GAVE_UP = "pi-review --turn: gave up after 3 tries on a network fault (Request timed out.); no verdict"
TIMED = "REVIEW TIMED OUT after 1500s without a verdict (session %s). See review-status.sh." % GIVEN
# (what the stub does, pi's exit, the saved output after the id line): none is a network fault, so each runs once
ONCE = [
    ({"PI_REPLY": "VERDICT: REVISE", "PI_EXIT": "0"}, 0, ["VERDICT: REVISE"]),
    ({"PI_REPLY": "REJECT\nRequest timed out.", "PI_EXIT": "1"}, 1, ["REJECT", "Request timed out."]),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_TEXT": '401 {"error":"invalid api key"}'}, 1, ['401 {"error":"invalid api key"}']),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_TEXT": "Request aborted"}, 1, ["Request aborted"]),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_TEXT": "Response was truncated: x"}, 1, ["Response was truncated: x"]),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_TEXT": ""}, 1, []),  # an empty text: no line; the output is the id line alone
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_EXIT": "2"}, 2, ["Request timed out."]),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_EXIT": "127"}, 127, ["Request timed out."]),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_EXIT": "124"}, 124, ["Request timed out.", TIMED]),
    ({"PI_FAIL_TIMES": "1", "PI_FAIL_EXIT": "137"}, 137, ["Request timed out.", TIMED]),
]
# (role, PI_SESSION, the turn's exit, pi runs, sleeps): a fault that left a tool call is tried again only in the roles
# whose agent reads and reports; elsewhere the turn gives up at once, also when there is no session file to read
ROLES = [("sign", "here", 75, 1, []), ("sign", "none", 75, 1, []), ("rebase", "here", 0, 2, ["sleep 30"]),
         ("review", "here", 0, 2, ["sleep 30"])]
NOT_ROOT = unittest.skipIf(os.geteuid() == 0, "root ignores the mode bits")  # a case that stops on a mode bit
OLDER = "1\n--slug\nx\n--role\nreview\n"  # an older record: what a stopped review turn before this one leaves


def runs(run):
    """The trace lines of the pi stub's runs, one a try (the raw trace: a CI prompt names SHAs the harness cannot)."""
    return [line for line in run.raw_trace.splitlines() if line.startswith("pi ")]


def waits(run):
    """The trace's sleep lines, in order."""
    return [line for line in run.raw_trace.splitlines() if line.startswith("sleep ")]


def state(harness, name):
    """The lines of one file of the stub state (pi.tries, gh.fails, ssh.runs)."""
    with open(os.path.join(harness.state, name)) as handle:
        return handle.read().splitlines()


def rerun(run):
    """RUN's last stdout line: the rerun line."""
    return run.stdout.splitlines()[-1]


UNKNOWN_AGENT = record("""\
exit 1
--- stdout
--- stderr
unknown agent nobody
--- trace
pi-review.sh nobody ~/Projects/example.git/wt-ship ~/prompt.txt reviewer-session-0002
""")

TIMED_OUT = record("""\
exit 124
--- stdout
reviewer-session-0002
REVIEW TIMED OUT after 1500s without a verdict (session reviewer-session-0002). See review-status.sh.
--- stderr
--- trace
@ARGV@
@LOOKUP@
@PARSE@
@PI_CALL@
pi 14 args; exit 124
""", ARGV=ARGV, LOOKUP="\n".join(LOOKUP), PARSE=PARSE,
    PI_CALL=pi_call(1500, "QA-Engineer", "router/smart", "read,grep,bash"))


class PiReviewTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("prompt.txt", PROMPT)

    def review(self, *args, **extra):
        """Run pi-review.sh; PI_REPLY is what the pi stub answers, PI_EXIT what it exits with."""
        extra.setdefault("PYTHONPATH", yaml_path())
        return self.h.run("pi-review.sh", *args, **extra)

    def pi_argv(self):
        with open(os.path.join(self.h.state, "pi.argv"), "rb") as handle:
            return [arg.decode() for arg in handle.read().split(b"\0")[:-1]]

    def system_prompt(self, agent):
        """The text the pi stub copied from the system-prompt file: pinned by sha256, the same for every agent run."""
        with open(os.path.join(self.h.state, "pi.system-prompt")) as handle:
            text = handle.read()
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), SYSTEM_PROMPT_SHA[agent])
        return text

    def test_normal_case_hands_pi_the_agent_body_as_a_file_and_the_prompt_as_text(self):
        run = self.review("QA-Engineer", self.h.wt, self.prompt, "reviewer-session-0002", PI_REPLY=REPLY)
        self.assertEqual(run.pin(), NORMAL)
        argv = self.pi_argv()
        body = argv[argv.index("--append-system-prompt") + 1]
        self.assertEqual((argv[-1], os.path.exists(body), self.system_prompt("QA-Engineer")),
                         (PASSED, False, agent_body("QA-Engineer")))

    def test_a_generated_session_id_is_a_uuid7_printed_and_passed_to_pi(self):
        run = self.review("QA-Engineer", self.h.wt, self.prompt, PI_REPLY=REPLY)
        self.assertEqual(run.pin(), GENERATED)
        sid = self.pi_argv()[2]
        self.assertEqual((self.h.normalise(sid, self.h.table()), run.process.stdout.splitlines()[0]), ("UUID", sid))
        self.assertRegex(sid, UUID7)

    def test_the_environment_sets_the_model_and_the_timeout(self):
        run = self.review("QA-Engineer", self.h.wt, self.prompt, "reviewer-session-0002",
                          REVIEW_MODEL="router/review", REVIEW_TIMEOUT="900")
        self.assertEqual(run.trace, [ARGV, *LOOKUP, PARSE, pi_call(900, "QA-Engineer", "router/review", "read,grep,bash"),
                                     "pi 14 args; exit 0"])
        self.assertEqual(run.code, 0)

    def test_the_agent_definition_decides_the_tools_and_the_default_model(self):
        for agent, model, tools in (("reader", "router/smart", "read,grep"), ("minimal", "router/smart", None)):
            self.h.forget_trace()
            run = self.review(agent, self.h.wt, self.prompt, "reviewer-session-0002")
            self.assertEqual(run.trace, ["pi-review.sh %s ~/Projects/example.git/wt-ship ~/prompt.txt "
                                         "reviewer-session-0002" % agent, *LOOKUP,
                                         PARSE.replace("QA-Engineer", agent), pi_call(1500, agent, model, tools),
                                         "pi %d args; exit 0" % (14 if tools else 12)], agent)
            argv = self.pi_argv()
            self.assertEqual((argv[argv.index("--tools") + 1] if tools else "--tools" in argv,
                              self.system_prompt(agent)),
                             (tools if tools else False, agent_body(agent)), agent)

    def test_with_the_blank_profile_the_default_model_is_its_agent_model(self):
        """The blank profile in the example's place (its review.agent_model differs): with no model in the agent
        file and none in the environment, the profile's review.agent_model is used."""
        self.h.use_profile("blank-profile.toml")
        run = self.review("reader", self.h.wt, self.prompt, "reviewer-session-0002")
        self.assertEqual(run.trace, ["pi-review.sh reader ~/Projects/example.git/wt-ship ~/prompt.txt "
                                     "reviewer-session-0002", *LOOKUP,
                                     PARSE.replace("QA-Engineer", "reader"),
                                     pi_call(1500, "reader", "local/smart", "read,grep"), "pi 14 args; exit 0"],
                         run.pin())
        self.assertEqual(run.code, 0)

    def test_with_another_profile_the_thinking_level_and_the_timeout_are_its_own(self):
        self.h.use_profile("second-profile.toml")
        run = self.review("QA-Engineer", self.h.wt, self.prompt, "reviewer-session-0002")
        argv = self.pi_argv()
        self.assertEqual((argv[argv.index("--thinking") + 1], [line for line in run.trace if " 700 pi " in line] != [],
                          run.code), ("low", True, 0), run.pin())

    def test_an_unknown_agent_stops_before_anything_is_run(self):
        self.assertEqual(self.review("nobody", self.h.wt, self.prompt, "reviewer-session-0002").pin(), UNKNOWN_AGENT)

    def test_a_stopped_review_says_so_and_exits_with_the_timeout_code(self):
        for code in (124, 137):
            self.h.forget_trace()
            run = self.review("QA-Engineer", self.h.wt, self.prompt, "reviewer-session-0002", PI_EXIT=str(code))
            self.assertEqual(run.pin(), TIMED_OUT.replace("124", str(code)), code)

    def test_without_the_variable_at_exactly_1_pi_is_handed_no_hook(self):
        """PI_REVIEW_PLAN_LINT unset, `yes` or `true`: the call of pi is the recorded one, with no `-e`."""
        for value in (None, "yes", "true"):
            self.h.forget_trace()
            run = self.review("QA-Engineer", self.h.wt, self.prompt, "reviewer-session-0002", PI_REPLY=REPLY,
                              **({} if value is None else {"PI_REVIEW_PLAN_LINT": value}))
            self.assertEqual((run.pin(), "-e" in self.pi_argv()), (NORMAL, False), value)


class TurnTest(HarnessTest):
    """`pi-review.sh --turn [--slug SLUG] [--role ROLE] [--branch BRANCH] [--session SID] AGENT CWD PROMPT_FILE`: one
    command for a reviewer's or a planner's turn (a plan-review turn's `--plan PLAN_FILE` is PlanReviewTurnTest's,
    below). It refuses the wrong place before pi runs, runs the turn with the
    persisted session in CWD, saves the reply and the session id under the delivery's names, checks that the
    signer's observation finds that one session under CWD, and prints the next command. The fixture's worktree is on
    feature/x, so the slug `x` is its delivery; the stub pi writes a session under the cwd it ran in."""

    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("prompt.txt", PROMPT)

    def turn(self, *args, **extra):
        extra.setdefault("PYTHONPATH", yaml_path())
        extra.setdefault("PI_REPLY", REPLY)
        extra.setdefault("PI_SESSION", "here")
        return self.h.run("pi-review.sh", "--turn", *args, **extra)

    def work(self, name):
        return os.path.join(self.h.pipeline, name)

    def saved(self, name):
        with open(self.work(name)) as handle:
            return handle.read()

    def pi_ran(self):
        return os.path.exists(os.path.join(self.h.state, "pi.argv"))

    def test_a_delivery_turn_saves_the_reply_and_the_session_and_prints_the_next_command(self):
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, self.pi_argv_session(), self.saved("x-review.session"),
                          self.saved("x-review.out").splitlines()),
                         (0, GIVEN, GIVEN + "\n", [GIVEN, REPLY]), run.process.stderr)
        self.assertIn("next: python3 -I", run.process.stdout.splitlines()[-1])

    def pi_argv_session(self):
        argv = self.pi_argv()
        return argv[argv.index("--session-id") + 1]

    def pi_argv(self):
        with open(os.path.join(self.h.state, "pi.argv"), "rb") as handle:
            return [arg.decode() for arg in handle.read().split(b"\0")[:-1]]

    def session_files(self):
        return glob.glob(os.path.join(self.h.home, ".pi", "agent", "sessions", "*", "*.jsonl"))

    def fresh(self):
        """Before a next turn of one test: an empty trace, none of the stub's fault counters, and no session
        file: a row must not read the one the row before left."""
        self.h.forget_trace()
        for name in ("pi.tries", "gh.fails", "ssh.runs"):
            if os.path.exists(os.path.join(self.h.state, name)):
                os.remove(os.path.join(self.h.state, name))
        shutil.rmtree(os.path.join(self.h.home, ".pi", "agent", "sessions"), ignore_errors=True)

    def test_a_network_fault_is_tried_again_on_the_same_session(self):
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt, PI_FAIL_TIMES="2")
        self.assertEqual((run.code, state(self.h, "pi.tries"), self.pi_argv_session(), waits(run),
                          self.saved("x-review.out").splitlines(), len(self.session_files())),
                         (0, [GIVEN, GIVEN], GIVEN, ["sleep 30", "sleep 60"], [GIVEN, REPLY], 1), run.pin())

    def test_a_connect_timeout_and_a_429_are_tried_again_once(self):
        for text in (": Connect Timeout Error (attempted address: api.z.ai:443, timeout: 10000ms) (UND_ERR_CONNECT_TIMEOUT)",
                     '429 {"type":"error"}'):
            with self.subTest(text=text):
                self.fresh()
                run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt,
                                PI_FAIL_TIMES="1", PI_FAIL_TEXT=text)
                self.assertEqual((run.code, len(runs(run)), waits(run)), (0, 2, ["sleep 30"]), run.pin())
                self.assertEqual(run.stderr.splitlines(), ["pi-review --turn: try 1 of 3 failed on a network fault (%s); "
                                                          "trying again in 30s with session UUID" % text])

    def test_three_faults_give_up_with_exit_75_and_a_rerun_line(self):
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt, PI_FAIL_TIMES="3")
        self.assertEqual((run.code, len(runs(run)), waits(run), os.path.exists(self.work("x-review.session")),
                          "Request timed out." in self.saved("x-review.out").splitlines()),
                         (75, 3, ["sleep 30", "sleep 60"], False, True), run.pin())
        self.assertEqual(run.stderr.splitlines()[-1], GAVE_UP)
        self.assertEqual(rerun(run), "next: rerun: cd ~ && " + TURN + " --slug x --session UUID " + ARGS)

    def test_the_rerun_line_of_a_prompt_that_is_not_one_word_runs_and_saves_the_same_session(self):
        prompt = self.h._write("p $x; 1.txt", PROMPT)
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, prompt, PI_FAIL_TIMES="3")
        shown = "QA-Engineer ~/Projects/example.git/wt-ship ~/p\\ \\$x\\;\\ 1.txt"
        self.assertEqual((run.code, rerun(run)), (75, "next: rerun: cd ~ && " + TURN + " --session UUID --slug x " + shown),
                         run.pin())
        command = run.process.stdout.splitlines()[-1].split(" ", 2)[2]  # after `next: rerun: `
        sid = command.split("--session ")[1].split()[0]
        again = subprocess.run(["bash", "-c", command], cwd=self.h.home, capture_output=True, text=True, timeout=60,
                               env=self.h.env(PYTHONPATH=yaml_path(), PI_REPLY=REPLY, PI_SESSION="here"))
        self.assertEqual((again.returncode, self.saved("x-review.session"), len(self.session_files())),
                         (0, sid + "\n", 1), again.stdout + again.stderr)

    def test_a_verdict_a_denial_another_exit_and_the_time_box_run_once(self):
        """No network fault (ONCE): pi runs once, nothing waits, the turn ends with pi's own exit and output."""
        for extra, code, lines in ONCE:
            with self.subTest(**extra):
                self.fresh()
                run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt, **extra)
                self.assertEqual((run.code, len(runs(run)), waits(run), self.saved("x-review.out").splitlines()),
                                 (code, 1, [], [GIVEN, *lines]), run.pin())

    def test_a_refusal_of_the_inner_run_ends_the_turn_once(self):
        run = self.turn("--slug", "x", "--session", GIVEN, "nobody", self.h.wt, self.prompt, PI_FAIL_TIMES="1")
        self.assertEqual((run.code, run.stdout.splitlines().count("unknown agent nobody"), runs(run), waits(run)),
                         (1, 1, [], []), run.pin())

    def test_a_cancel_in_the_wait_stops_the_turn_and_leaves_no_file(self):
        """The sleep stub kills the turn, as a cancel does: no second try, and the turn's temporary file goes with it."""
        empty = os.path.join(self.h.home, "empty")
        os.mkdir(empty)
        write_executable(os.path.join(self.h.home, "bin", "sleep"), '#!/bin/bash\nkill -TERM "$PPID"\n')
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt, PI_FAIL_TIMES="1",
                        TMPDIR=empty)
        self.assertEqual((run.code, len(runs(run)), os.listdir(empty)), (-15, 1, []), run.pin())

    def test_in_store_mode_a_turn_out_of_tries_saves_exit_75(self):
        store_profile(self.h)
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, PI_FAIL_TIMES="3")
        exit_file = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work", "x-review.exit")
        with open(exit_file) as handle:
            saved = handle.read()
        self.assertEqual((run.code, len(runs(run)), saved), (75, 3, "75\n"), run.pin())

    def test_a_fault_after_a_tool_call_is_tried_again_only_where_the_agent_only_reads(self):
        for role, session, code, count, sleeps in ROLES:
            with self.subTest(role=role, session=session):
                self.fresh()
                run = self.turn("--slug", "x", "--role", role, "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt,
                                PI_FAIL_TIMES="1", PI_FAIL_TOOLCALL="1", PI_SESSION=session)
                self.assertEqual((run.code, len(runs(run)), waits(run)), (code, count, sleeps), run.pin())
                if code == 75:
                    self.assertEqual(rerun(run), "next: rerun: cd ~ && " + TURN + " --slug x --role %s --session UUID %s"
                                     % (role, ARGS))
                else:
                    self.assertEqual(self.saved("x-%s.out" % role).splitlines(), [GIVEN, REPLY])

    def ssh_fault(self, ok_runs):
        """The profile as a branch ref of an ssh origin, reached by an ssh stub counting its runs in ssh.runs: the first
        OK_RUNS reach the remote, the rest cannot resolve the name (a fault text in git's whole stderr). The turn's env."""
        self.h.git(self.h.root, "push", "-q", "origin", "%s:refs/heads/profile" % self.h.profile_commit)
        self.h.git(self.h.root, "remote", "set-url", "origin",
                   "git@github.com:" + os.path.join(self.h.home, "Projects", "origin.git"))
        self.h._write(os.path.relpath(os.path.join(self.h.factory, "source.toml"), self.h.home),
                      'ref = "refs/remotes/origin/profile"\n')
        ssh = self.h._write("ssh", '#!/bin/bash\necho run >> "$STUB_STATE/ssh.runs"\n'
                            'if (( $(wc -l < "$STUB_STATE/ssh.runs") <= ${SSH_OK_RUNS:-0} )); then cmd=${@: -1}; eval "git ${cmd#git-}"; fi\n'
                            'echo "ssh: Could not resolve hostname github.com: Temporary failure in name resolution" >&2; exit 255\n')
        os.chmod(ssh, 0o755)
        return {"GIT_SSH_COMMAND": ssh, "SSH_OK_RUNS": str(ok_runs)}

    def test_a_profile_fetch_out_of_tries_before_any_id_gives_exit_75_and_a_rerun_line(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, **self.ssh_fault(0))
        saved = [name for name in os.listdir(self.h.pipeline) if name.startswith("x-")]
        self.assertEqual((run.code, len(state(self.h, "ssh.runs")), runs(run), saved), (75, 3, [], []), run.pin())
        self.assertIn("pi-review --turn: gave up: the profile fetch ran out of tries; no turn run", run.stderr.splitlines())
        self.assertEqual(rerun(run), "next: rerun: cd ~ && " + TURN + " --slug x " + ARGS)

    def test_a_try_whose_load_runs_out_gives_exit_75_the_rerun_line_and_the_fetch_s_text(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, PI_FAIL_TIMES="1", **self.ssh_fault(2))
        out = self.saved("x-review.out")
        self.assertEqual((run.code, len(runs(run)), waits(run), len(state(self.h, "ssh.runs")),
                          os.path.exists(self.work("x-review.session"))), (75, 1, ["sleep 30"], 5, False), run.pin())
        self.assertIn("gave up on try 2 of 3: the profile fetch ran out of tries; no verdict", run.stderr)
        self.assertIn("after 3 tries on a network fault", out)
        self.assertIn("the profile was not read from the old ref; rerun the command", out)
        self.assertEqual(rerun(run), "next: rerun: cd ~ && " + TURN + " --session UUID --slug x " + ARGS)

    def test_the_delivery_status_sees_the_saved_review_and_a_saved_plan_turn(self):
        self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt)
        self.turn("--slug", "y", "--role", "plan", "--branch", "feature/x", "QA-Engineer", self.h.wt, self.prompt)
        status = self.h.run("delivery_status.py", "--all", "--worktree", self.h.wt).process.stdout
        self.assertEqual([line.split("\t")[:2] for line in status.splitlines()],
                         [["x", "review approved"], ["y", "plan turn saved"]], status)

    def test_a_planner_turn_without_a_slug_runs_and_saves_nothing(self):
        run = self.turn("--role", "planner", "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, REPLY in run.process.stdout, os.path.exists(self.work("x-review.out"))),
                         (0, True, False), run.process.stderr)

    def refused(self, label, cwd, phrase):
        run = self.turn("QA-Engineer", cwd, self.prompt)
        self.assertEqual((run.code, phrase in run.process.stderr, self.pi_ran()), (2, True, False), label + run.pin())

    def test_a_folder_that_is_no_worktree_is_refused_before_pi_runs(self):
        self.refused("no worktree", self.h.home, "not a git worktree")

    def test_another_deliverys_branch_is_refused_before_pi_runs(self):
        run = self.turn("--slug", "other", "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, "not the branch of delivery other" in run.process.stderr, self.pi_ran()),
                         (2, True, False), run.pin())

    def test_a_detached_head_is_refused_before_pi_runs(self):
        detached = os.path.join(self.h.root, "wt-detached")
        self.h.git(self.h.root, "worktree", "add", "-q", "--detach", detached, "origin/next")
        self.refused("detached", detached, "detached HEAD")

    def test_the_release_branch_in_an_ordinary_worktree_is_refused_before_pi_runs(self):
        self.h.git(self.h.main_wt, "checkout", "-q", "-b", "spare")  # frees main for another worktree
        other = os.path.join(self.h.root, "wt-main")
        self.h.git(self.h.root, "worktree", "add", "-q", other, "main")
        self.refused("release branch", other, "is on the release branch")

    def test_the_release_worktree_is_refused_even_on_another_branch(self):
        self.h.git(self.h.main_wt, "checkout", "-q", "-b", "spare")
        self.refused("release worktree", self.h.main_wt, "is the release worktree")

    def test_the_main_checkout_is_refused_before_pi_runs(self):
        plain = os.path.join(self.h.home, "Projects", "plain")
        self.h.git(self.h.home, "clone", "-q", self.h.root, plain)
        self.h.git(plain, "checkout", "-q", "-b", "feature/x", "origin/next")
        shutil.copytree(self.h.factory, os.path.join(plain, ".factory"))
        self.refused("main checkout", plain, "is the main checkout")

    def test_a_slug_or_role_that_starts_with_a_dot_is_refused_before_pi_runs(self):
        for args in (["--slug", ".."], ["--slug", ".x"], ["--role", ".x"]):
            run = self.turn(*args, "QA-Engineer", self.h.wt, self.prompt)
            self.assertEqual((run.code, "must start with" in run.process.stderr, self.pi_ran()), (2, True, False),
                             " ".join(args) + run.pin())

    def test_the_saved_session_is_the_id_the_turn_was_passed(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual(self.saved("x-review.session"), self.pi_argv_session() + "\n", run.pin())

    def test_a_session_with_no_model_turn_is_refused(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, PI_SESSION_TURN="none")
        self.assertEqual((run.code, os.path.exists(self.work("x-review.session"))), (5, False), run.process.stderr)

    def test_a_session_started_in_another_directory_is_refused_with_its_path(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, PI_SESSION_CWD=self.h.main_wt)
        self.assertEqual((run.code, "--" in run.process.stderr and "stray" in run.process.stderr,
                          os.path.exists(self.work("x-review.session"))), (5, True, False), run.process.stderr)

    def test_a_turn_that_left_no_session_is_refused(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, PI_SESSION="none")
        self.assertEqual((run.code, os.path.exists(self.work("x-review.session"))), (5, False), run.pin())

    def test_a_stopped_turn_keeps_the_exit_code_and_saves_no_session(self):
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt, PI_EXIT="124")
        self.assertEqual((run.code, os.path.exists(self.work("x-review.session"))), (124, False), run.pin())

    def older(self, folder=None):
        """An older record, as a stopped review turn before this one leaves it, in FOLDER (else the work folder)."""
        path = os.path.join(folder or self.h.pipeline, "x-review.rerun")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(OLDER)
        return path

    def frozen(self):
        """The work folder after a stop, as a user may leave it: a writable reply and session file, an older record,
        then the folder itself 0555: nothing more can be made or removed there."""
        self.older()
        for name in ("x-review.out", "x-review.session"):
            with open(self.work(name), "w") as handle:
                handle.write("old\n")
        os.chmod(self.h.pipeline, 0o555)
        self.addCleanup(os.chmod, self.h.pipeline, 0o755)

    def test_a_stopped_turn_leaves_a_record_of_its_exit_and_its_own_arguments(self):
        """SLUG-ROLE.rerun beside the reply: line 1 the exit, then the turn's own arguments, one a line (a prompt made
        absolute; it is absolute here), never the session; mode 0600, and no temporary name left beside it."""
        prompt = self.h._write("a prompt\twith a tab.txt", PROMPT)
        run = self.turn("--slug", "x", "--branch", "feature/x", "--session", GIVEN, "QA-Engineer", self.h.wt, prompt,
                        PI_EXIT="1")
        self.assertEqual((run.code, self.saved("x-review.rerun"), os.stat(self.work("x-review.rerun")).st_mode & 0o777),
                         (1, "1\n--slug\nx\n--role\nreview\n--branch\nfeature/x\nQA-Engineer\n%s\n%s\n"
                             % (os.path.realpath(self.h.wt), prompt), 0o600), run.pin())
        self.assertEqual([n for n in os.listdir(self.h.pipeline) if "x-review.rerun." in n], [])

    def test_a_turn_that_gives_up_on_three_network_faults_leaves_a_record_of_exit_75(self):
        """The record holds the exit the turn ends with: 75, after the give-up rewrote pi's 1."""
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt, PI_FAIL_TIMES="3")
        self.assertEqual((run.code, self.saved("x-review.rerun").splitlines()[0]), (75, "75"), run.pin())

    def test_a_passing_turn_removes_an_older_record(self):
        older = self.older()
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, os.path.exists(older)), (0, False), run.pin())

    def test_a_stopped_turn_whose_prompt_name_holds_a_newline_leaves_no_record(self):
        """One value a line: a value holding a newline is refused before anything is written, with one stderr line,
        and no temporary name; the turn still ends with its own exit."""
        prompt = self.h._write("a\nprompt.txt", PROMPT)
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, prompt, PI_EXIT="1")
        self.assertEqual((run.code, [n for n in os.listdir(self.h.pipeline) if "x-review.rerun" in n], run.stderr.count("\n"),
                          run.stderr.startswith("pi-review --turn: no rerun record:")), (1, [], 1, True), run.pin())

    @NOT_ROOT
    def test_a_stopped_turn_in_a_folder_it_cannot_write_in_saves_its_reply_and_keeps_the_older_record(self):
        """The reply and the session file are writable, the folder is not: the turn saves its reply, ends with its
        own exit, leaves the older record as it was, and says in one stderr line that no record was written."""
        self.frozen()
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt, PI_EXIT="1")
        self.assertEqual((run.code, self.saved("x-review.out").splitlines(), self.saved("x-review.rerun"),
                          run.stderr.count("\n"), run.stderr.startswith("pi-review --turn: no rerun record:")),
                         (1, [GIVEN, REPLY], OLDER, 1, True), run.pin())

    @NOT_ROOT
    def test_a_passing_turn_in_a_folder_it_cannot_write_in_names_the_record_it_could_not_remove(self):
        """The same folder, a passing turn: it ends with 0, and one stderr line names the record left there."""
        self.frozen()
        run = self.turn("--slug", "x", "--session", GIVEN, "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, self.saved("x-review.rerun"), run.stderr.count("\n"),
                          run.normalised(self.work("x-review.rerun")) in run.stderr), (0, OLDER, 1, True), run.pin())

    def test_in_store_mode_a_passing_turn_removes_an_older_record_from_the_store_folder(self):
        store_profile(self.h)
        older = self.older(os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work"))
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, os.path.exists(older), os.path.exists(self.work("x-review.rerun"))),
                         (0, False, False), run.pin())

    def test_a_turn_started_with_a_caller_stdin_that_never_closes_reaches_pi_at_once(self):
        """pi reads a piped stdin to its end before it starts, so a turn whose caller keeps its stdin open (a
        coordinator's socket) waits for an end that never comes: pi-review.sh gives pi no stdin instead. The stub pi
        does not read stdin, so the probe is the file BASH_ENV names: every bash of the run sources it and it goes on
        for the stub pi alone, recording what one read of its stdin returned: 1 at an end of file (/dev/null), 142 after
        2 s of a pipe whose writer, this test, is still holding it open."""
        probe = self.h._write("pi-stdin.sh", r'''[[ ${0##*/} == pi ]] || return
IFS= read -r -t 2 _; printf '%s\n' "$?" > "$STUB_STATE/pi.stdin"
''')
        limit = 30
        reader, writer = os.pipe()  # the caller's stdin: held open until the turn is over
        argv = [os.path.join(self.h.pipeline, "pi-review.sh"), "--turn", "--role", "planner", "QA-Engineer",
                self.h.wt, self.prompt]
        try:
            with subprocess.Popen(argv, cwd=self.h.home, stdin=reader, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, start_new_session=True,
                                  env=self.h.env(PYTHONPATH=yaml_path(), PI_REPLY=REPLY, PI_SESSION="here",
                                                  BASH_ENV=probe)) as child:
                os.close(reader)
                try:
                    out, err = child.communicate(timeout=limit)
                except subprocess.TimeoutExpired:  # the whole turn, pi and the wrapper of it included
                    os.killpg(child.pid, signal.SIGKILL)
                    out, err = child.communicate()
                    self.fail("the turn did not end in %ds\n--- stdout\n%s--- stderr\n%s" % (limit, out, err))
        finally:
            os.close(writer)
        self.h.settle(child.pid)
        run = Run(self.h, subprocess.CompletedProcess(argv, child.returncode, out, err))
        self.assertEqual((run.code, REPLY in run.stdout), (0, True), run.pin())
        with open(os.path.join(self.h.state, "pi.stdin")) as handle:
            self.assertEqual(handle.read(), "1\n", "what the pi stub read from its stdin\n" + run.pin())

    def test_every_turn_hands_pi_the_hook_once_through_e_with_and_without_a_slug(self):
        """Every `--turn` loads the plan lint hook through Pi's `-e`: the flag once, then the hook of the checkout the
        script runs from, compared as real paths."""
        hook = os.path.realpath(os.path.join(self.h.tool, HOOK))
        for slug in (["--role", "planner"], ["--slug", "x"]):
            run = self.turn(*slug, "QA-Engineer", self.h.wt, self.prompt)
            argv = self.pi_argv()
            given = argv[argv.index("-e") + 1] if "-e" in argv else None
            self.assertEqual((run.code, argv.count("-e"), given and os.path.realpath(given)), (0, 1, hook),
                             " ".join(slug) + run.pin())

    def test_with_no_hook_in_the_checkout_the_turn_goes_on_and_names_the_path(self):
        """No hook in the checkout stops no turn: pi is handed no `-e`, and the line that says so, with the path as the
        script builds it (`pipeline/..` kept), is the turn's stdout and in the saved reply."""
        hook = os.path.join(self.h.tool, HOOK)
        if os.path.exists(hook):  # a base with no hook yet has nothing to remove
            os.remove(hook)
        run = self.turn("--slug", "x", "QA-Engineer", self.h.wt, self.prompt)
        there = os.path.realpath(os.path.join(self.h.tool, "pipeline")) + "/../" + HOOK
        line = "pi-review: no plan lint hook at %s: the turn runs without it\n" % there
        self.assertEqual((run.code, "-e" in self.pi_argv(), line in run.process.stdout,
                          line in self.saved("x-review.out")), (0, False, True, True), run.pin())


HEAD = "a1" * 20
OTHER = "b2" * 20
CI_PROMPT = "Scope: PR number 7; head SHA %s; base SHA %s.\nFull suite: @CI_RUN@\n" % (HEAD, OTHER)
URL = "https://github.example/example/project/actions/runs/9/job/1"


def ci_runs(head=HEAD):
    return json.dumps({"workflow_runs": [{"id": 9, "head_sha": head, "status": "completed", "created_at": "2026-12-18T10:00:00Z"}]})


def ci_jobs(conclusion="success", status="completed", name="Test (ubuntu-latest)", url=URL):
    return json.dumps({"jobs": [{"name": name, "status": status, "conclusion": conclusion, "html_url": url}]})


class CiRunTest(HarnessTest):
    """A review prompt that holds @CI_RUN@ (the profile's review.rules does) is handed the finished CI run of the
    exact head, and no review starts without a green one: the reviewer cites it, and runs only what it touches."""

    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("prompt.txt", PROMPT)

    def review(self, *args, **extra):
        extra.setdefault("PYTHONPATH", yaml_path())
        return self.h.run("pi-review.sh", *args, **extra)

    def pi_argv(self):
        with open(os.path.join(self.h.state, "pi.argv"), "rb") as handle:
            return [arg.decode() for arg in handle.read().split(b"\0")[:-1]]

    def ci_review(self, runs, jobs, prompt=CI_PROMPT):
        path = self.h._write("ci-prompt.txt", prompt)
        return self.review("QA-Engineer", self.h.wt, path, "reviewer-session-0002", PI_REPLY=REPLY,
                           GH_RUNS=runs, GH_JOBS=jobs, REVIEW_CI_WAIT="0")

    def refused(self, run, reason):
        self.assertEqual((run.code, os.path.exists(os.path.join(self.h.state, "pi.argv")), reason in run.process.stderr),
                         (1, False, True), run.process.stderr)

    def test_the_prompt_holds_the_green_run_of_the_exact_head(self):
        run = self.ci_review(ci_runs(), ci_jobs())
        text = self.pi_argv()[-1]
        self.assertEqual((run.code, "@CI_RUN@" in text, URL in text, "Test (ubuntu-latest)" in text, HEAD in text),
                         (0, False, True, True, True), run.process.stderr)

    def test_a_head_with_no_ci_run_is_refused_before_the_turn(self):
        self.refused(self.ci_review("", ""), "no finished CI run")

    def test_a_run_on_another_head_is_refused(self):
        self.refused(self.ci_review(ci_runs(OTHER), ci_jobs()), "no finished CI run")

    def test_a_red_run_is_refused(self):
        self.refused(self.ci_review(ci_runs(), ci_jobs("failure")), "red")

    def test_a_run_still_going_is_refused_when_the_wait_is_over(self):
        self.refused(self.ci_review(ci_runs(), ci_jobs("", "in_progress")), "no finished CI run")

    def test_an_unreadable_github_answer_is_refused_not_trusted(self):
        self.refused(self.ci_review("not json", ""), "no review started")

    def test_a_head_named_in_a_title_before_the_scope_line_is_not_the_head(self):
        title = "Title head SHA %s\n" % OTHER
        self.refused(self.ci_review(ci_runs(OTHER), ci_jobs(), title + CI_PROMPT.replace(HEAD, "c3" * 20)),
                     "no finished CI run")

    def test_an_ampersand_in_the_run_url_reaches_the_prompt_unchanged(self):
        run = self.ci_review(ci_runs(), ci_jobs(url=URL + "?a=1&b=2"))
        self.assertEqual((run.code, URL + "?a=1&b=2" in self.pi_argv()[-1]), (0, True), run.process.stderr)

    def test_a_prompt_without_the_ci_token_asks_github_nothing(self):
        scoped = self.h._write("scoped.txt", "Scope: PR number 7; head SHA %s; base SHA %s.\n" % (HEAD, OTHER))
        run = self.review("QA-Engineer", self.h.wt, scoped, "reviewer-session-0002", PI_REPLY=REPLY, REVIEW_CI_WAIT="0")
        self.assertEqual((run.code, " api " in run.raw_trace, self.pi_argv()[-1].startswith("Scope: PR number 7")),
                         (0, False, True), run.process.stderr)

    def test_a_turn_tries_an_unreadable_github_then_a_fault_again(self):
        path = self.h._write("ci-prompt.txt", CI_PROMPT)
        run = self.h.run("pi-review.sh", "--turn", "--slug", "x", "--role", "review", "--session", GIVEN, "QA-Engineer",
                         self.h.wt, path, PYTHONPATH=yaml_path(), PI_REPLY=REPLY, PI_SESSION="here", GH_RUNS=ci_runs(),
                         GH_JOBS=ci_jobs(), REVIEW_CI_WAIT="60", GH_FAIL_TIMES="1", PI_FAIL_TIMES="1")
        lines = run.process.stdout.splitlines()  # raw: a CI prompt names fixture SHAs the harness cannot
        gh = [line for line in run.raw_trace.splitlines() if line.startswith("gh api ")]
        self.assertEqual((run.code, waits(run), lines.index("GitHub unreadable: HTTP 502: Bad Gateway") < lines.index(GIVEN),
                          len(state(self.h, "gh.fails")), len(gh)), (0, ["sleep 30", "sleep 30"], True, 1, 5),
                         run.process.stdout + run.process.stderr)

    def test_the_profile_rules_cite_the_ci_run_and_the_rebase_text_runs_no_suite(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "factory.toml"), "rb") as handle:
            review = tomllib.load(handle)["review"]
        self.assertEqual(("@CI_RUN@" in review["rules"], "Test (pipeline)" in review["rules"]), (True, True))
        rebase = review["rebase"]
        self.assertEqual(("{old_patch_id}" in rebase, "{new_patch_id}" in rebase, "run no test suite" in rebase.lower(),
                          "{test_command}" in rebase), (True, True, True, False), rebase)


def dated(text, created):
    """A plan of test_plan_lint with its `created` moved to CREATED."""
    return text.replace("created: 2026-01-02", "created: " + created)


def new(text):
    """A plan of test_plan_lint as created on the cut date, with the two lines its implementation packet then needs."""
    return dated(text, validate_plan.TWO_LINES_FROM) \
        .replace("- **Test oracle:** Text.", "- **Test oracle:** Text. Edge cases: a folder for a plan.") \
        .replace("- **Contract and failure behaviour:** Text.",
                 "- **Contract and failure behaviour:** Text. Doc impact: one page.")


CLEAN = new(good_plan())
BARE = new(good_plan(" See WM1."))
THREE = new(good_plan(" See WM1.").replace("revision: r1", "revision: x1").replace("owner 2026-01-02", "job nowhere"))
# A bare-code plan with its requirements table cut to the ID and requirement columns, so it has no Sources column.
NO_SOURCES = good_plan(" See WM1.").replace(
    "| ID | The requirement must hold | Sources |\n| --- | --- | --- |\n"
    "| REQ-XX-01 | feature-plain-behaviour: A behaviour | owner 2026-01-02 |",
    "| ID | The requirement must hold |\n| --- | --- |\n| REQ-XX-01 | feature-plain-behaviour: A behaviour |")
TOOLS = "~/Projects/software-factory/pipeline/"
CUT, LINT = TOOLS + "validate_plan.py", TOOLS + "plan_lint.py"


class PlanReviewTurnTest(HarnessTest):
    """`--role plan-review --plan PLAN_FILE`: no plan review starts on a plan the lint refuses. The lint is the real
    plan_lint.py, on plans under the evidence tree's Knowledge/Plans; the fixture worktree's HEAD holds the example
    profile and the admission policy, which the lint reads (profile.load_at reads the worktree's HEAD)."""

    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("prompt.txt", PROMPT)
        with open(os.path.join(os.path.dirname(__file__), "..", "admission-policy.json"), encoding="utf-8") as handle:
            policy = handle.read()
        for name, text in (("admission-policy.json", policy), ("factory.toml", fixture_text(PROFILE))):
            self.h._write(os.path.relpath(os.path.join(self.h.wt, name), self.h.home), text)
        self.h.git(self.h.wt, "add", "factory.toml", "admission-policy.json")
        self.h.git(self.h.wt, "commit", "-q", "-m", "the profile and the policy")

    def plan(self, text, name="PLAN-SF-001-r1-fixture.md", folder=None):
        """TEXT as a plan file NAME in the evidence tree's Knowledge/Plans (or FOLDER); its path."""
        path = os.path.join(folder or os.path.join(self.h.tree, "Knowledge", "Plans"), name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def turn(self, *args, **extra):
        extra.setdefault("PYTHONPATH", yaml_path())
        extra.setdefault("PI_REPLY", REPLY)
        extra.setdefault("PI_SESSION", "here")
        return self.h.run("pi-review.sh", "--turn", *args, **extra)

    def review(self, plan, prompt=None, **extra):
        return self.turn("--slug", "x", "--role", "plan-review", "--plan", plan, "QA-Engineer", self.h.wt,
                         prompt or self.prompt, **extra)

    def pi_ran(self):
        """Whether the pi stub ran since this was last asked (its argv file goes when it is read)."""
        path = os.path.join(self.h.state, "pi.argv")
        ran = os.path.exists(path)
        ran and os.remove(path)
        return ran

    def shown(self, text):
        """TEXT as the harness shows a path of the temporary HOME."""
        return text.replace(self.h.home, "~")

    def calls(self, run):
        """RUN's cut and lint calls, in order: `cut PLAN`, `lint -- PLAN CWD` (read from the raw trace)."""
        return [line.replace("python3 -I " + CUT + " --cut-applies", "cut").replace("python3 -I " + LINT, "lint")
                for line in self.shown(run.raw_trace).splitlines()
                if line.startswith(("python3 -I " + CUT, "python3 -I " + LINT))]

    def refused(self, run, plan, code=3):
        """RUN was refused with CODE before pi ran, writing nothing on stdout, its first stderr line naming PLAN."""
        self.assertEqual((run.code, run.stdout, self.pi_ran(), run.stderr.splitlines()[0]),
                         (code, "", False, "pi-review --turn: plan lint refused " + run.normalised(plan)), run.pin())

    def test_a_clean_plan_lets_the_turn_run(self):
        path = self.plan(CLEAN)
        run = self.turn("--slug", "x", "--role", "plan-review", "--plan", path, "--session", GIVEN, "QA-Engineer",
                        self.h.wt, self.prompt)
        shown = self.shown(path)
        self.assertEqual(run.code, 0, run.pin())  # first: a refused turn writes no session file for saved() to read
        self.assertEqual((self.pi_ran(), self.saved("x-plan-review.session")), (True, GIVEN + "\n"), run.pin())
        self.assertEqual(self.calls(run), ["cut " + shown, "lint -- " + shown + " ~/Projects/example.git/wt-ship"])
        self.assertEqual(run.stderr, "")

    def saved(self, name):
        with open(os.path.join(self.h.pipeline, name)) as handle:
            return handle.read()

    def test_a_fault_is_tried_again_after_the_one_lint(self):
        path = self.plan(CLEAN)
        run = self.review(path, PI_FAIL_TIMES="1")
        trace = self.shown(run.raw_trace).splitlines()
        lints = [i for i, line in enumerate(trace) if line.startswith("python3 -I " + LINT)]
        pis = [i for i, line in enumerate(trace) if line.startswith("pi ")]
        self.assertEqual((run.code, len(lints), len(pis), lints[0] < min(pis), waits(run)),
                         (0, 1, 2, True, ["sleep 30"]), run.pin())

    def test_a_plan_with_a_bare_code_is_refused_with_the_lint_s_line(self):
        path = self.plan(BARE)
        run = self.review(path)
        self.refused(run, path)
        self.assertEqual(run.stderr.splitlines()[1:], ["plan_labels: line 20: the code WM1 is bare: put its label "
                                                     "beside it, or the code alone in one bracket after plain words"])
        self.assertEqual(self.calls(run), ["cut " + self.shown(path),
                                          "lint -- " + self.shown(path) + " ~/Projects/example.git/wt-ship"])

    def test_a_lint_with_three_faults_prints_every_line(self):
        path = self.plan(THREE)
        run = self.review(path)
        self.refused(run, path)
        self.assertEqual([line.split(":", 1)[0] for line in run.stderr.splitlines()[1:]],
                         ["validate_plan", "plan_labels", "plan_sources", "plan_sources"])
        self.assertIn("plan_sources: line 34: job nowhere is not a folder of the jobs folder", run.stderr)

    def test_a_plan_created_the_day_before_the_cut_starts_with_no_lint(self):
        earlier = (datetime.date.fromisoformat(validate_plan.TWO_LINES_FROM) - datetime.timedelta(days=1)).isoformat()
        # no Sources column, a bare code and a created before the cut: reviewed as today
        path = self.plan(dated(NO_SOURCES, earlier))
        run = self.review(path)
        self.assertEqual((run.code, self.pi_ran(), self.calls(run)), (0, True, ["cut " + self.shown(path)]),
                         run.pin())

    def test_a_stopped_plan_review_turn_leaves_a_record_with_the_plan_made_absolute(self):
        """A --plan relative to the folder the tool was started in (the temp HOME here): the record holds that
        folder, `/` and the relative name, with no `..` or link resolved."""
        self.h._write("plan.md", dated(good_plan(), "2026-12-01"))  # created before the cut: no lint runs
        run = self.review("plan.md", PI_EXIT="1")
        self.assertEqual((run.code, self.saved("x-plan-review.rerun")),
                         (1, "1\n--slug\nx\n--role\nplan-review\n--plan\n%s\nQA-Engineer\n%s\n%s\n"
                             % (self.h.home + "/plan.md", os.path.realpath(self.h.wt), self.prompt)), run.pin())

    def test_the_same_plan_created_on_the_cut_date_is_refused(self):
        path = self.plan(dated(NO_SOURCES, validate_plan.TWO_LINES_FROM))
        run = self.review(path)
        self.refused(run, path)
        self.assertIn("the code WM1 is bare", run.stderr)
        self.assertIn("plan_sources: line 32: no Sources column", run.stderr)

    def test_a_plan_review_turn_without_a_plan_is_exit_2_with_the_usage_line(self):
        run = self.turn("--slug", "x", "--role", "plan-review", "QA-Engineer", self.h.wt, self.prompt)
        self.assertEqual((run.code, "usage: pi-review.sh --turn" in run.stderr, self.pi_ran(), self.calls(run)),
                         (2, True, False, []), run.pin())

    def test_the_plan_goes_with_the_plan_review_role_only(self):
        for role in ("review", "plan"):
            with self.subTest(role=role):
                run = self.turn("--slug", "x", "--role", role, "--plan", self.plan(CLEAN), "QA-Engineer", self.h.wt,
                               self.prompt)
                self.assertEqual((run.code, "usage: pi-review.sh --turn" in run.stderr, self.pi_ran(), self.calls(run)),
                                 (2, True, False, []), run.pin())

    def test_a_turn_of_another_role_runs_as_today(self):
        for role in ("review", "plan"):
            with self.subTest(role=role):
                self.h.forget_trace()
                run = self.turn("--slug", "x", "--role", role, "QA-Engineer", self.h.wt, self.prompt)
                self.assertEqual((run.code, self.pi_ran(), self.calls(run)), (0, True, []), run.pin())
                # the gate is the plan-review role's alone: the same role with a plan is refused before any call
                run = self.turn("--slug", "x", "--role", role, "--plan", self.plan(CLEAN), "QA-Engineer", self.h.wt,
                                self.prompt)
                self.assertEqual((run.code, "(--plan goes with --role plan-review only)" in run.stderr,
                                  self.pi_ran(), self.calls(run)), (2, True, False, []), run.pin())

    def test_a_clean_lint_and_no_finished_ci_run_end_the_turn_with_1_not_3(self):
        prompt = self.h._write("ci-prompt.txt", CI_PROMPT)
        run = self.review(self.plan(CLEAN), prompt, GH_RUNS="", GH_JOBS="", REVIEW_CI_WAIT="0")
        # the inner run's stderr is the turn's stdout (tee); the raw texts: a CI prompt names fixture SHAs
        self.assertEqual((run.code, "no finished CI run" in run.process.stdout, self.pi_ran()), (1, True, False),
                         run.process.stdout + run.process.stderr)
        self.assertEqual(len(self.calls(run)), 2)

    def test_a_folder_a_missing_file_and_a_broken_symlink_are_refused_with_the_lint_s_own_line(self):
        missing = os.path.join(self.h.home, "none.md")
        broken = os.path.join(self.h.home, "broken.md")
        os.symlink(missing, broken)
        folder = os.path.join(self.h.home, "a folder")
        os.makedirs(folder)
        for path in (folder, missing, broken):
            with self.subTest(path=os.path.basename(path)):
                run = self.review(path)
                self.refused(run, path)
                self.assertEqual(run.stderr.count("\n"), 2, run.stderr)
                self.assertTrue(run.stderr.splitlines()[1].startswith("plan_lint: the plan "), run.stderr)
                self.assertIn("cannot be read", run.stderr)

    def test_a_symlink_to_a_clean_plan_runs_the_turn(self):
        link = os.path.join(self.h.home, "link.md")
        os.symlink(self.plan(CLEAN), link)
        run = self.review(link)
        self.assertEqual((run.code, self.pi_ran()), (0, True), run.pin())

    def test_a_plan_path_with_a_space_is_one_path(self):
        folder = os.path.join(self.h.home, "a folder")
        clean, bare = self.plan(CLEAN, folder=folder), self.plan(BARE, name="with space.md", folder=folder)
        run = self.review(clean)
        self.assertEqual((run.code, self.pi_ran()), (0, True), run.pin())
        self.assertEqual(self.calls(run), ["cut ~/a folder/PLAN-SF-001-r1-fixture.md",
                                          "lint -- ~/a folder/PLAN-SF-001-r1-fixture.md "
                                          "~/Projects/example.git/wt-ship"])
        run = self.review(bare)
        self.refused(run, bare)

    def test_a_plan_path_that_starts_with_a_dash_is_read_as_a_path_after_the_double_dash(self):
        self.h._write("-x.md", BARE)  # a script runs with HOME as its working folder
        run = self.turn("--slug", "x", "--role", "plan-review", "--plan", "-x.md", "QA-Engineer", self.h.wt,
                        self.prompt)
        self.assertEqual((run.code, self.pi_ran()), (3, False), run.pin())
        self.assertEqual(run.stderr.splitlines()[0], "pi-review --turn: plan lint refused -x.md")
        self.assertEqual(self.calls(run), ["cut -x.md", "lint -- -x.md ~/Projects/example.git/wt-ship"])

    def test_a_bare_plan_name_is_the_plan_of_that_name_in_the_plans_folder(self):
        path, lint = self.plan(CLEAN), " ~/Projects/example.git/wt-ship"
        plans, name = os.path.dirname(path), os.path.basename(path)

        def run(bare, **extra):
            self.h.forget_trace()
            return self.review(bare, **extra)

        def read(plan, bare):  # read from PLAN: pi not run, the cut and lint calls name PLAN
            result = run(bare)
            self.assertEqual((result.code, self.pi_ran(), self.calls(result)), (0, True, ["cut " + self.shown(plan),
                             "lint -- " + self.shown(plan) + lint]), result.pin())
            self.assertEqual(result.stderr, "")

        def nowhere(bare):  # exit 3, pi not run, the lint's own line naming BARE as given
            result = run(bare)
            self.refused(result, bare)
            self.assertTrue(result.stderr.splitlines()[1].startswith("plan_lint: the plan %s cannot be read" % bare))

        with self.subTest("a clean plan"):
            read(path, name)
        with self.subTest("a bare code"):
            bare = self.plan(BARE, name="PLAN-SF-002-r1-bare.md")
            self.refused(run(os.path.basename(bare)), bare)
        with self.subTest("a stopped turn's rerun record"):
            old = self.plan(dated(good_plan(), "2026-12-01"), name="PLAN-SF-003-r1-old.md")
            self.assertEqual(run(os.path.basename(old), PI_EXIT="1").code, 1)
            self.assertIn("\n--plan\n%s\n" % old, self.saved("x-plan-review.rerun"))
        with self.subTest("a dangling link in the starting folder"):
            linked = self.plan(CLEAN, name="PLAN-SF-004-r1-linked.md")
            os.symlink(os.path.join(self.h.home, "none"), os.path.join(self.h.home, "PLAN-SF-004-r1-linked.md"))
            read(linked, "PLAN-SF-004-r1-linked.md")
        with self.subTest("a file of that name in the starting folder wins"):
            both = "PLAN-SF-005-r1-both.md"
            self.plan(CLEAN, name=both), self.h._write(both, BARE)
            result = run(both)
            self.refused(result, both)
            self.assertEqual(self.calls(result), ["cut " + both, "lint -- " + both + lint])
        with self.subTest("a name found nowhere"):
            nowhere("PLAN-SF-006-r1-nowhere.md")
        with self.subTest("a name with a slash"):
            self.plan(CLEAN, folder=os.path.join(plans, "Plans"))
            nowhere("Plans/" + name)
        with self.subTest("a folder of that name in the plans folder"):
            os.makedirs(os.path.join(plans, "PLAN-SF-007-r1-folder.md"))
            nowhere("PLAN-SF-007-r1-folder.md")
        for odd in ("-x.md", "..", "a..md"):
            with self.subTest(odd):
                nowhere(odd)

    def test_no_plan_lint_beside_the_script_is_exit_3_with_one_line(self):
        os.remove(os.path.join(self.h.tool, "pipeline", "plan_lint.py"))
        run = self.review(self.plan(BARE))
        self.assertEqual((run.code, run.stdout, self.pi_ran(), run.stderr),
                         (3, "", False, "pi-review --turn: no plan_lint.py beside this script: no turn run\n"),
                         run.pin())

    def test_a_refused_turn_saves_no_file_and_makes_no_store_folder_in_work_mode_or_in_store_mode(self):
        bare = self.plan(BARE)
        store_folder = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x")
        for store in (False, True):
            with self.subTest(store=store):
                if store:
                    store_profile(self.h)
                run = self.review(bare)
                self.refused(run, bare)
                self.assertEqual(os.path.exists(store_folder), False)  # delivery_dir.sh never ran
                self.assertEqual([name for name in os.listdir(self.h.pipeline) if name.startswith("x-plan-review")], [])

    def test_the_order_is_worktree_checks_cut_lint_store_folder_inner_run_ci_wait_pi(self):
        store_profile(self.h)
        path = self.plan(CLEAN)
        run = self.review(path, self.h._write("ci-prompt.txt", CI_PROMPT), GH_RUNS=ci_runs(), GH_JOBS=ci_jobs(),
                          REVIEW_CI_WAIT="0")
        self.assertEqual((run.code, self.pi_ran()), (0, True), run.process.stderr)
        trace, shown = self.shown(run.raw_trace).splitlines(), self.shown(
            path)  # the raw trace: a CI prompt names fixture SHAs the harness cannot name

        def at(prefix, last=False):
            found = [i for i, line in enumerate(trace) if line.startswith(prefix)]
            self.assertTrue(found, prefix)
            return found[-1] if last else found[0]

        # The store folder is read (delivery_dir.sh, which logs nothing) after the lint and before the inner run: this
        # clean turn saves its session there, and a refused turn makes no folder (the test above). The inner run is the
        # real script, not the logged wrapper: its first logged call is its own profile lookup, LOOKUP's second time.
        folder = os.path.join(os.path.realpath(self.h.tree), "Metadata", "attempts", "x", "work")
        self.assertIn("x-plan-review.session", os.listdir(folder))
        self.assertEqual(sum(line.startswith(LOOKUP[0]) for line in trace), 2)
        order = [at(LOOKUP[0]), at("git -C ~/Projects/example.git/wt-ship branch --show-current"),
                 at("python3 -I " + CUT + " --cut-applies " + shown),
                 at("python3 -I " + LINT + " -- " + shown), at("python3 -c import uuid"),
                 at(LOOKUP[0], last=True), at("gh api "), at("pi 16 args", last=True)]
        self.assertEqual(order, sorted(set(order)), trace)


if __name__ == "__main__":
    unittest.main()
