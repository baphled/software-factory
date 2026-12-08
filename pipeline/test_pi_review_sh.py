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
import os
import unittest

from test_support import UUID7, HarnessTest, agent_body, logged, record, yaml_path
from test_ship_sh import LOOKUP

PROMPT = "Review the fixture PR. Answer APPROVE or REJECT first.\n"
# What pi is handed: the prompt file read with $(cat ...), which strips its trailing newlines.
PASSED = PROMPT.rstrip("\n")
REPLY = "APPROVE: the fixture change is sound."
ARGV = "pi-review.sh QA-Engineer ~/Projects/example.git/wt-ship ~/prompt.txt reviewer-session-0002"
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

    def test_an_unknown_agent_stops_before_anything_is_run(self):
        self.assertEqual(self.review("nobody", self.h.wt, self.prompt, "reviewer-session-0002").pin(), UNKNOWN_AGENT)

    def test_a_stopped_review_says_so_and_exits_with_the_timeout_code(self):
        for code in (124, 137):
            self.h.forget_trace()
            run = self.review("QA-Engineer", self.h.wt, self.prompt, "reviewer-session-0002", PI_EXIT=str(code))
            self.assertEqual(run.pin(), TIMED_OUT.replace("124", str(code)), code)


if __name__ == "__main__":
    unittest.main()
