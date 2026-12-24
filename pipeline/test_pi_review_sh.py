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
"""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import tomllib
import unittest

from test_support import UUID7, HarnessTest, Run, agent_body, logged, record, yaml_path
from test_ship_sh import LOOKUP

PROMPT = "Review the fixture PR. Answer APPROVE or REJECT first.\n"
# What pi is handed: the prompt file read with $(cat ...), which strips its trailing newlines.
PASSED = PROMPT.rstrip("\n")
REPLY = "APPROVE: the fixture change is sound."
ARGV = "pi-review.sh QA-Engineer ~/Projects/example.git/wt-ship ~/prompt.txt reviewer-session-0002"
GIVEN = "01990000-0000-7000-8000-000000000001"  # a uuid7: what the observation accepts as a Pi session
PARSE = "python3 - ~/.pi/agent/agents/QA-Engineer.md ~/tmp/tmp.XXXXXX"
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


class TurnTest(HarnessTest):
    """`pi-review.sh --turn [--slug SLUG] [--role ROLE] [--branch BRANCH] [--session SID] AGENT CWD PROMPT_FILE`: one
    command for a reviewer's or a planner's turn. It refuses the wrong place before pi runs, runs the turn with the
    persisted session in CWD, saves the reply and the session id under the delivery's names, checks that the
    signer's observation finds that one session under CWD, and prints the next command. The fixture's worktree is on
    feature/x, so the slug `x` is its delivery; the stub pi writes a session under the cwd it ran in."""

    def setUp(self):
        super().setUp()
        self.prompt = self.h._write("prompt.txt", PROMPT)

    def turn(self, *args, **extra):
        extra.setdefault("PYTHONPATH", yaml_path())
        extra.setdefault("PI_REPLY", REPLY)
        if extra.pop("PI_SESSION", "here") == "here":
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
        with open(os.path.join(self.h.state, "pi.argv"), "rb") as handle:
            argv = [arg.decode() for arg in handle.read().split(b"\0")[:-1]]
        return argv[argv.index("--session-id") + 1]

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

    def test_the_profile_rules_cite_the_ci_run_and_the_rebase_text_runs_no_suite(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "factory.toml"), "rb") as handle:
            review = tomllib.load(handle)["review"]
        self.assertEqual(("@CI_RUN@" in review["rules"], "Test (pipeline)" in review["rules"]), (True, True))
        rebase = review["rebase"]
        self.assertEqual(("{old_patch_id}" in rebase, "{new_patch_id}" in rebase, "run no test suite" in rebase.lower(),
                          "{test_command}" in rebase), (True, True, True, False), rebase)


if __name__ == "__main__":
    unittest.main()
