"""approve.sh on the stub harness: it signs the fixture packet's plan approval with the home's virtualenv Python
and the session id the plan-review turn saved, and it refuses before the signer when that session file is missing
or empty. Nothing reaches GitHub, the real ~/.cache, a real evidence folder or a key; the signer is a stub in the
virtualenv path that records its argv and its environment.

Since PLAN-SF-045 (fix-installed-plan-gate) the plan a packet record names is first judged by the installed check,
pipeline/checks/plan_installed.py, against the plans folder's index; the cases that are approve.sh's own follow it.
Since the review-turn gate (REQ-RG-03) pipeline/checks/review_turns.py then counts that plan's packets with the
installed validator: a plan of more than four packets is signed one slug per plan-review turn, or nothing is signed.
"""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_support
from test_plan_installed import REFUSED, STATES, checks, plan_text, put, table
from test_plans_install import PACKET, VERDICT, standard_plan, validator_bytes, wide, write_session
from test_support import HarnessTest, write_executable

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "specs", "plain-names", "fixtures")
SESSION_ID = "01a217ce-07d3-738b-9863-28a360afef28"
STUB = ('#!/bin/bash\n# Stub for the signer\'s Python: records the signer\'s argv and environment, exits 0.\n'
        'NAME=python\n' + test_support.LOG + 'log "$@"\n'
        'printf \'%s\\0\' "$@" > "$STUB_STATE/signer.argv"\n'  # NUL-separated: an argument may hold a newline
        'env | sort > "$STUB_STATE/signer.env"\n'
        'pwd -P > "$STUB_STATE/signer.cwd"\n'
        'echo "signed"\n')
LIMIT = 4  # a plan of this many packets or fewer is signed as today
# The plans folder's validator of these specs: the harness's, and the `packets` the review-turn check counts by. No
# label fixture names a packet of it, so each is a plan of no packet to the check, as a plan of one packet is.
COUNTING = test_support.VALIDATOR + ("import re\n\n\ndef packets(text):\n"
                                   "    return re.findall(r'(?m)^### ([a-z0-9]+) \\u2014 ', text)\n")
SECTION, ITEM = "WEAKENS/STRENGTHENS:\n", "- a.py: neither: a fixture path; checked: read\n"  # a weighing section: its header, an item


class ApproveTest(HarnessTest):
    def setUp(self):
        super().setUp()
        self.packet = os.path.join(self.h.attempt, "packet.json")
        self.plans = os.path.join(self.h.tree, "Knowledge", "Plans")
        self.put_plan("good-plan.md")

    def pin(self, name):
        """The fixture plan NAME in the plans folder, `created: 2026-01-02` added after its `id:` (before the cut of 2026-12-26: the weighing check passes it and reads no review), and its row in the index: its sha256."""
        digest = put(self.plans, name, Path(FIXTURES, name).read_bytes().replace(b"\n---\n", b"\ncreated: 2026-01-02\n---\n", 1))
        table(self.plans, [(name, digest)])
        return digest

    def record(self, name, digest, attempt=None, paths=()):  # PATHS: the record's `allowed_paths`
        """A packet record naming the plan NAME with DIGEST as its plan_sha256, in this attempt (or ATTEMPT's folder)."""
        with open(os.path.join(attempt or self.h.attempt, "packet.json"), "w") as handle:
            json.dump({"packet_id": test_support.PACKET, "plan_ref": "local:/evidence/Knowledge/Plans/" + name,
                       "plan_sha256": digest, "allowed_paths": list(paths)}, handle)

    def put_plan(self, name):
        """The plan the packet record names (plan_ref) is a fixture plan in the evidence tree's plans folder, with its
        row in the index; the profile reads the plan policy from the worktree."""
        policy = os.path.join(self.h.wt, "admission-policy.json")
        if not os.path.exists(policy):
            shutil.copy(os.path.join(ROOT, "admission-policy.json"), policy)
        put(self.plans, "validate_plan.py", COUNTING)
        self.record(name, self.pin(name))

    def profile_with(self, **settings):
        """The reviewed commit's profile with plain-name settings added under [checks]."""
        original = test_support.fixture_text
        lines = "".join("%s = %s\n" % (key, json.dumps(value)) for key, value in settings.items())
        with mock.patch.object(test_support, "fixture_text",
                               lambda name: original(name).replace("[checks]\n", "[checks]\n" + lines, 1)):
            self.h.use_profile()

    def signer_argv(self):
        with open(os.path.join(self.h.state, "signer.argv"), "rb") as handle:
            return handle.read().decode().split("\0")[:-1]  # the last split is the empty tail after the final NUL

    def signer_env(self):
        with open(os.path.join(self.h.state, "signer.env")) as handle:
            return handle.read().splitlines()

    def install_stub_signer(self):
        write_executable(os.path.join(self.h.factory, "venv", "bin", "python"), STUB)

    def save_session(self, text=SESSION_ID + "\n", slug=test_support.SLUG):
        path = os.path.join(self.h.pipeline, slug + "-plan-review.session")
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def wide_plan(self, count, name="wide-plan.md", attempt=None, raw=None):
        """The plan NAME (RAW, or a plan of COUNT packets) in the plans folder, its row in the index and the
        repository's real validator beside it; the record of ATTEMPT's folder (this attempt's) names it."""
        digest = put(self.plans, name, raw or wide(count))
        table(self.plans, [(name, digest)])
        put(self.plans, "validate_plan.py", validator_bytes().decode("utf-8"))
        self.record(name, digest, attempt)
        return digest

    def approval(self, slug, session=SESSION_ID, name="plan-approval.json"):
        """An approval beside SLUG's record whose reviewer session is SESSION (the receipt key `reviewer.session`)."""
        path = os.path.join(os.path.dirname(self.h.attempt), slug, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            json.dump({"reviewer": {"actor": "a", "session": session, "evidence": "e"}}, handle)

    def test_the_signer_runs_on_the_packet_with_the_session_id_and_no_source_worktree(self):
        """(a) The signer's argv: --packet is the attempt's packet.json under the profile's records name; the
        environment holds the profile's facts but no FACTORY_SOURCE_WORKTREE: the project's commands run from the
        home's trusted-src at the integration tip, never from the delivering worktree."""
        self.install_stub_signer()
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        # exported by the caller too: whatever the environment held, the signer must not see it
        run = self.h.run("approve.sh", self.h.wt, test_support.SLUG, findings, FACTORY_SOURCE_WORKTREE="/decoy")
        self.assertEqual((run.code, run.stdout), (0, "signed\n"), run.pin())
        self.assertEqual(run.stderr, "approve: signed in signer session implementer-session-0001\n", run.pin())
        argv = self.signer_argv()
        packet = os.path.join(self.h.attempt, "packet.json")
        self.assertEqual([argv[0], argv[argv.index("--packet") + 1], argv[argv.index("--reviewer-session") + 1],
                          argv[argv.index("--verdict") + 1], argv[argv.index("--findings") + 1],
                          argv[argv.index("--delivered-commit") + 1], argv[argv.index("plan-approval")]],
                         [os.path.join(self.h.tool, "signers", "attest.py"), packet, SESSION_ID, "ACCEPT",
                          findings, "", "plan-approval"])
        env = self.signer_env()
        self.assertFalse([line for line in env if line.startswith("FACTORY_SOURCE_WORKTREE=")],
                         "FACTORY_SOURCE_WORKTREE reached the signer")
        self.assertTrue([line for line in env if line.startswith("FACTORY_HOME=")], "the profile did not load")

    def test_the_signer_runs_in_the_worktree_when_the_caller_is_in_another_repository(self):
        """(a) The signer finds the project from the working folder's repository (runner/common.py): called from
        another git repository, approve.sh still runs it in the worktree, and a relative FINDINGS is resolved against
        the caller's folder before that."""
        self.install_stub_signer()
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        other = os.path.join(self.h.home, "other-repo")  # beside the fixture: a second repository
        os.makedirs(other)
        subprocess.check_call(["git", "init", "-q"], cwd=other, env=self.h.env())
        os.symlink(findings, os.path.join(other, "findings.json"))  # relative to the caller's folder
        try:
            done = subprocess.run([os.path.join(self.h.pipeline, "approve.sh"), self.h.wt, test_support.SLUG,
                                   "findings.json"], cwd=other, env=self.h.env(), capture_output=True, text=True)
        finally:
            os.remove(os.path.join(other, "findings.json"))
        argv = self.signer_argv()
        with open(os.path.join(self.h.state, "signer.cwd")) as handle:
            folder = handle.read().strip()
        self.assertEqual((done.returncode, done.stdout, argv[argv.index("--findings") + 1], os.path.realpath(folder)),
                         (0, "signed\n", os.path.join(other, "findings.json"), os.path.realpath(self.h.wt)), done.stderr)

    def test_a_slug_that_could_leave_its_folders_is_a_usage_error(self):
        """(b) A slug names one delivery: with a slash or a dot-dot it would read a session file or a packet outside
        the work folder and the attempts folder, so it is refused before anything is read."""
        outside = os.path.join(self.h.pipeline, os.pardir, "outside-plan-review.session")
        with open(outside, "w") as handle:
            handle.write("leaked-session-from-outside")
        self.addCleanup(os.remove, outside)
        self.install_stub_signer()
        for slug in ("../outside", "a/b", "-bad", "", "."):
            with self.subTest(slug=slug):
                run = self.h.run("approve.sh", self.h.wt, slug, os.path.join(self.h.attempt, "findings.json"))
                self.assertEqual((run.code, "slug" in run.stderr), (2, True), run.pin())
        self.assertFalse(os.path.exists(os.path.join(self.h.state, "signer.argv")), "the signer ran")

    def test_a_session_file_holding_no_session_id_is_refused_before_the_signer(self):
        self.install_stub_signer()
        for text in ("\n", "not-a-session-id\n", SESSION_ID + "\n" + SESSION_ID + "\n"):
            with self.subTest(text=text):
                self.save_session(text)
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG, os.path.join(self.h.attempt, "findings.json"))
                self.assertEqual((run.code, run.stdout), (1, ""), run.pin())
                self.assertIn("--slug " + test_support.SLUG + " --role plan-review", run.stderr)

    def test_no_signer_session_refuses_before_the_signer(self):
        """AS8: approve.sh runs in a signer turn, whose session id is PI_SESSION_ID; without it nothing is signed and
        the fix is named (pi-review.sh --turn --role sign factory-signer)."""
        self.install_stub_signer()
        self.save_session()
        for value in ("",):
            with self.subTest(value=value):
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG,
                                 os.path.join(self.h.attempt, "findings.json"), PI_SESSION_ID=value)
                self.assertEqual((run.code, run.stdout), (1, ""), run.pin())
                self.assertIn("--role sign factory-signer", run.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.h.state, "signer.argv")), "the signer ran")

    def test_a_missing_session_file_refuses_before_the_signer(self):
        """(b) No session id, nothing signed: the fix is named (run the plan-review turn) and the signer never
        runs. An empty file is the same refusal."""
        self.install_stub_signer()
        for session in (None, ""):
            with self.subTest(session=session):
                if session is not None:
                    self.save_session(session)
                argv = os.path.join(self.h.state, "signer.argv")
                if os.path.exists(argv):
                    os.remove(argv)
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG,
                                 os.path.join(self.h.attempt, "findings.json"))
                session_file = os.path.join(self.h.pipeline, test_support.SLUG + "-plan-review.session")
                self.assertEqual(run.code, 1, run.pin())
                self.assertIn("no plan-review session id in %s" % run.normalised(session_file), run.stderr)
                self.assertIn("plan-review turn", run.stderr)
                self.assertEqual([line for line in run.trace if line.startswith("python ")], [], run.pin())
                self.assertFalse(os.path.exists(argv), "the signer ran")
                self.assertEqual(sorted(os.listdir(os.path.join(self.h.attempt))),
                                 ["body.md", "findings.json", "packet.json"], run.pin())

    def second_attempt(self):
        """A second packet beside the fixture's, slug `<slug>-two`; returns the slugs of the batch."""
        two = test_support.SLUG + "-two"
        shutil.copytree(self.h.attempt, os.path.join(os.path.dirname(self.h.attempt), two))
        return test_support.SLUG, two

    def batch_stub(self, refuse):
        """A signer stub that logs each packet it signs and exits 3 for one whose path holds REFUSE."""
        write_executable(os.path.join(self.h.factory, "venv", "bin", "python"),
                         '#!/bin/bash\nif [[ $4 == *%s* ]]; then echo "no digest" >&2; exit 3; fi\n'
                         'echo "$4" >> "$STUB_STATE/signed.log"; echo signed\n' % refuse)

    def signed(self):
        path = os.path.join(self.h.state, "signed.log")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return handle.read().split()

    def test_a_batch_signs_each_slug_in_order_from_the_first_slugs_session(self):
        one, two = self.second_attempt()
        self.batch_stub("nothing-matches")
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        run = self.h.run("approve.sh", self.h.wt, findings, one, two)
        self.assertEqual((run.code, run.stdout), (0, "signed\nsigned\n"), run.pin())
        self.assertEqual([os.path.basename(os.path.dirname(path)) for path in self.signed()], [one, two])
        self.assertIn("approve: %s signed" % two, run.stderr)

    def test_a_refusal_at_packet_two_keeps_packet_one_and_signs_nothing_after(self):
        """The signer refuses a packet whose digest the transcript lacks (here: the second, as with a transcript
        holding one digest): the first receipt stays, the third is never tried, and the refusal names the slug."""
        one, two = self.second_attempt()
        self.batch_stub("-two/")
        self.save_session()
        shutil.copytree(self.h.attempt, os.path.join(os.path.dirname(self.h.attempt), "three"))
        run = self.h.run("approve.sh", self.h.wt, os.path.join(self.h.attempt, "findings.json"), one, two, "three")
        self.assertEqual((run.code, run.stdout), (3, "signed\n"), run.pin())
        self.assertEqual([os.path.basename(os.path.dirname(path)) for path in self.signed()], [one])
        self.assertIn("%s was refused" % two, run.stderr)

    def test_a_batch_names_a_slug_once_and_three_arguments_are_the_old_form(self):
        one, _ = self.second_attempt()
        self.batch_stub("nothing-matches")
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        run = self.h.run("approve.sh", self.h.wt, findings, one, one)
        self.assertEqual((run.code, self.signed()), (2, []), run.pin())
        run = self.h.run("approve.sh", self.h.wt, one, findings)  # SLUG FINDINGS: one receipt, never a batch
        self.assertEqual((run.code, len(self.signed())), (0, 1), run.pin())

    def test_a_relative_worktree_still_finds_the_policy_files_after_the_signer_folder_change(self):
        """The plan check builds --policy from WORKTREE after approve.sh enters it: a relative one must be made
        absolute first, or the three-argument form breaks with label_kinds set."""
        self.install_stub_signer()
        self.save_session()
        done = subprocess.run([os.path.join(self.h.pipeline, "approve.sh"), os.path.basename(self.h.wt),
                               test_support.SLUG, os.path.join(self.h.attempt, "findings.json")],
                              cwd=os.path.dirname(self.h.wt), env=self.h.env(), capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, "signed\n"), done.stderr)

    def test_every_plan_is_checked_before_the_first_signature(self):
        one, two = self.second_attempt()
        self.batch_stub("nothing-matches")
        self.save_session()
        shutil.copy(os.path.join(FIXTURES, "later-bare-mention.md"),
                    os.path.join(self.h.tree, "Knowledge", "Plans", "later-bare-mention.md"))
        self.record("later-bare-mention.md", self.pin("later-bare-mention.md"),
                    os.path.join(os.path.dirname(self.h.attempt), two))
        run = self.h.run("approve.sh", self.h.wt, os.path.join(self.h.attempt, "findings.json"), one, two)
        self.assertEqual((run.code, run.stdout, self.signed()), (1, "", []), run.pin())
        self.assertIn("line 21: ", run.stderr)  # installed, so it is the label check that refuses it

    def approve(self):
        return self.h.run("approve.sh", self.h.wt, test_support.SLUG, os.path.join(self.h.attempt, "findings.json"))

    def refused_before_the_signer(self, run, text):
        self.assertEqual((run.code, run.stdout), (1, ""), run.pin())
        self.assertIn(text, run.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.h.state, "signer.argv")), "the signer ran")

    def test_a_plan_with_a_later_bare_mention_is_refused_before_the_signer(self):
        """The plan the record names is read in full under the reviewed profile's settings, then signed or not."""
        self.install_stub_signer()
        self.save_session()
        self.put_plan("later-bare-mention.md")
        run = self.approve()
        self.refused_before_the_signer(run, "line 21: ")
        self.assertIn("PD1", run.stderr)

    def test_the_reviewed_commit_on_wins_over_a_worktree_profile_that_says_off(self):
        self.install_stub_signer()
        self.save_session()
        self.put_plan("later-bare-mention.md")
        with open(os.path.join(self.h.wt, "factory.toml"), "w") as handle:  # never read: the commit's profile is
            handle.write('[checks]\nplain_names = "off"\n')
        self.refused_before_the_signer(self.approve(), "line 21: ")

    def test_the_reviewed_commit_off_or_a_higher_bare_code_limit_signs(self):
        self.install_stub_signer()
        self.save_session()
        self.put_plan("later-bare-mention.md")
        for settings in ({"plain_names": "off"}, {"bare_code_limit": 1}):
            with self.subTest(settings=settings):
                self.profile_with(**settings)
                run = self.approve()
                self.assertEqual((run.code, run.stdout), (0, "signed\n"), run.pin())

    def test_the_plans_folder_is_passed_so_a_packet_id_another_plan_uses_is_refused(self):
        self.install_stub_signer()
        self.save_session()
        shutil.copy(os.path.join(FIXTURES, "other-plan.md"), os.path.join(self.h.tree, "Knowledge", "Plans", "other-plan.md"))
        self.put_plan("packet-another-plan-uses.md")
        self.refused_before_the_signer(self.approve(), "line 12: ")

    def test_not_codes_and_the_commit_policy_are_passed_to_the_check(self):
        self.install_stub_signer()
        self.save_session()
        self.put_plan("prose-h264.md")
        self.refused_before_the_signer(self.approve(), "H264")
        self.profile_with(not_codes="H264")
        self.assertEqual(self.approve().code, 0)
        os.remove(os.path.join(self.h.state, "signer.argv"))
        self.profile_with(not_codes="h264")  # the exact case only, without a lower-case commit policy
        self.refused_before_the_signer(self.approve(), "H264")
        shutil.copy(os.path.join(FIXTURES, "lower-case-policy.json"), os.path.join(self.h.wt, ".commitlintrc.json"))  # the profile's commit_policy
        self.profile_with(not_codes="h264")
        run = self.approve()
        self.assertEqual((run.code, run.stdout), (0, "signed\n"), run.pin())

    def test_a_record_that_names_no_readable_plan_refuses_before_the_signer(self):
        self.install_stub_signer()
        self.save_session()
        with open(self.packet, "w") as handle:
            json.dump({"packet_id": test_support.PACKET}, handle)
        self.refused_before_the_signer(self.approve(), "plan_ref")
        os.remove(os.path.join(self.h.tree, "Knowledge", "Plans", "good-plan.md"))
        self.put_plan("good-plan.md")
        os.remove(os.path.join(self.h.tree, "Knowledge", "Plans", "good-plan.md"))
        self.refused_before_the_signer(self.approve(), REFUSED)  # the installed check reads the file before the label check

    def test_every_store_state_refuses_or_signs_as_the_table_marks(self):
        """PLAN-SF-045: each state of the shared table on this store, the signer run only where the table passes."""
        self.install_stub_signer()
        self.save_session()
        self.profile_with(plain_names="off")  # no plan label check here: the installed check alone decides
        base = os.path.join(self.h.home, "base-plans")
        shutil.copytree(self.plans, base)
        for state in STATES:
            shutil.rmtree(self.plans)
            shutil.copytree(base, self.plans)
            for name, digest, code, words in checks(state, self.plans, plan_text):
                with self.subTest(state=state[0], plan=name):
                    self.record(name, digest)
                    argv = Path(self.h.state, "signer.argv")
                    argv.unlink(missing_ok=True)
                    run = self.approve()
                    self.assertEqual((run.code, argv.exists()), (code, code == 0), run.pin())
                    for word in words if code else ():  # a pass prints the signer's line alone; the check's stdout is dropped
                        self.assertIn(word, run.stderr, run.pin())

    def test_a_record_whose_plan_sha256_is_not_the_row_s_is_refused_before_the_signer(self):
        self.install_stub_signer()
        self.save_session()
        self.record("good-plan.md", "0" * 64)
        self.refused_before_the_signer(self.approve(), REFUSED + "the row of good-plan.md holds")

    def test_a_batch_whose_second_slug_names_a_plan_with_no_row_signs_nothing_not_even_the_first(self):
        one, two = self.second_attempt()
        self.batch_stub("nothing-matches")
        self.save_session()
        self.record("draft.md", put(self.plans, "draft.md", Path(FIXTURES, "good-plan.md").read_bytes()),
                    os.path.join(os.path.dirname(self.h.attempt), two))  # in the folder, not in the index
        run = self.h.run("approve.sh", self.h.wt, os.path.join(self.h.attempt, "findings.json"), one, two)
        self.assertEqual((run.code, run.stdout, self.signed()), (1, "", []), run.pin())
        self.assertIn(REFUSED + "draft.md", run.stderr)

    def test_the_installed_check_runs_before_the_label_check_even_with_no_kinds(self):
        """The loader refuses an empty `checks.label_kinds` and gives an absent one the default words, so no store
        holds it empty: the call is proved to sit outside the label check's conditional, and before it."""
        self.install_stub_signer()
        self.save_session()
        draft = put(self.plans, "later-bare-mention.md", Path(FIXTURES, "later-bare-mention.md").read_bytes())  # not in the index
        self.record("later-bare-mention.md", draft)
        run = self.approve()  # fails both checks: the installed one speaks, the label check is never reached
        self.refused_before_the_signer(run, REFUSED + "later-bare-mention.md")
        self.assertNotIn("line 20: ", run.stderr)
        body = Path(ROOT, "pipeline", "approve.sh").read_text(encoding="utf-8").split("plan_check() {", 1)[1]
        self.assertLess(body.index("checks/plan_installed.py"), body.index("if [[ -n ${FACTORY_CHECKS_LABEL_KINDS"))

    def test_a_store_whose_profile_names_another_index_is_judged_by_it(self):
        self.install_stub_signer()
        self.save_session()
        original = test_support.fixture_text
        other = lambda name: original(name).replace('plan_index = "PLAN-INDEX.md"', 'plan_index = "INDEX-OTHER.md"').replace(
            'plan_validator = "validate_plan.py"', 'plan_validator = "check_plan.py"')
        with mock.patch.object(test_support, "fixture_text", other):
            self.h.use_profile()
        put(self.plans, "check_plan.py", COUNTING)  # the validator the profile now names, one the check can count by
        digest = self.pin("good-plan.md")
        self.record("good-plan.md", digest)
        table(self.plans, [("good-plan.md", "0" * 64)], index="INDEX-OTHER.md")  # the other index: a wrong digest
        run = self.approve()  # PLAN-INDEX.md holds the right row and is no longer the index: the other one's digest shows
        self.refused_before_the_signer(run, REFUSED + "the row of good-plan.md holds " + "0" * 64)
        self.record("check_plan.py", digest)  # a plan named as the other validator: refused by that name alone
        self.refused_before_the_signer(self.approve(), REFUSED + "check_plan.py is the validator")
        self.record("good-plan.md", digest)
        table(self.plans, [("good-plan.md", digest)], index="INDEX-OTHER.md")
        run = self.approve()
        self.assertEqual((run.code, run.stdout), (0, "signed\n"), run.pin())

    def test_a_large_plan_is_signed_one_slug_from_its_own_session_and_a_small_plan_in_a_batch(self):
        """REQ-RG-03. Four packets: a batch signs as today. Five: a batch of two slugs, or one mixing in a small plan's
        slug, signs nothing; one slug with its own session signs; a second slug on the first's session signs nothing."""
        self.profile_with(plain_names="off")  # a standard plan's headings carry no kind word
        self.wide_plan(LIMIT)
        one, two = self.second_attempt()
        self.batch_stub("nothing-matches")
        self.save_session()
        findings = os.path.join(self.h.attempt, "findings.json")
        run = self.h.run("approve.sh", self.h.wt, findings, one, two)
        self.assertEqual((run.code, run.stdout, len(self.signed())), (0, "signed\nsigned\n", 2), run.pin())
        other = os.path.join(os.path.dirname(self.h.attempt), two)
        large = put(self.plans, "wide-plan.md", wide(LIMIT + 1))
        table(self.plans, [("wide-plan.md", large)])
        self.record("wide-plan.md", large, other)
        self.record("wide-plan.md", large)
        run = self.h.run("approve.sh", self.h.wt, findings, one, two)
        self.assertEqual((run.code, run.stdout, len(self.signed())), (1, "", 2), run.pin())
        for word in ("5 packets", "2 slugs are given", "nothing is signed"):
            self.assertIn(word, run.stderr)
        run = self.h.run("approve.sh", self.h.wt, one, findings)  # ends with a line break; no other attempt
        self.assertEqual((run.code, len(self.signed())), (0, 3), run.pin())
        self.approval(one)
        self.save_session(slug=two)  # the first slug's session, given to the second slug
        run = self.h.run("approve.sh", self.h.wt, two, findings)
        self.assertEqual((run.code, run.stdout, len(self.signed())), (1, "", 3), run.pin())
        self.assertIn("already names session UUID as its reviewer", run.stderr)  # the id prints as UUID
        self.assertIn("nothing is signed", run.stderr)
        small = put(self.plans, "small-plan.md", wide(LIMIT))
        table(self.plans, [("small-plan.md", small)])
        self.record("small-plan.md", small, other)
        run = self.h.run("approve.sh", self.h.wt, findings, one, two)
        self.assertEqual((run.code, len(self.signed()), "2 slugs are given" in run.stderr), (1, 3, True), run.pin())

    def test_the_review_turn_check_runs_after_the_plan_checks_and_before_the_signature(self):
        """The order, read from the script and seen in a run: a large plan's slug is refused with nothing signed; a
        plan whose code fence holds a packet heading is refused by the check; a session id is matched against
        approve.sh's pattern, and a slug against its token, before any record is read."""
        self.profile_with(plain_names="off")
        self.wide_plan(LIMIT + 1)
        self.install_stub_signer()
        self.save_session()
        self.approval("closed-attempt")  # another attempt's approval names the session: the slug is refused
        run = self.approve()
        self.refused_before_the_signer(run, "nothing is signed")
        self.assertIn("5 packets", run.stderr)
        body = Path(ROOT, "pipeline", "approve.sh").read_text(encoding="utf-8")
        self.assertLess(body.index("plan_check; done"), body.index('/checks/review_turns.py"'))  # not the header
        self.assertLess(body.index('/checks/review_turns.py"'), body.index('"$AT" plan-approval'))
        self.assertLess(body.index('/checks/review_turns.py"'), body.index('/checks/review_weighs.py"'))  # the weighing check
        self.assertLess(body.index('/checks/review_weighs.py"'), body.index('"$AT" plan-approval'))
        fenced = wide(LIMIT).replace("## 10. Verification and quality gates\n\nText.\n",
                                     "## 10. Verification and quality gates\n\n```text\n### W9 — in a fence\n```\n", 1)
        self.wide_plan(LIMIT, "fenced-plan.md", raw=fenced)
        run = self.approve()
        self.refused_before_the_signer(run, "nothing is signed")
        self.assertIn("code fence", run.stderr)
        self.save_session("not-a-session-id\n")
        self.h.forget_trace()  # each refusal's trace is its own: the two runs above did run the check
        runs = [self.approve(), self.h.run("approve.sh", self.h.wt, "../outside",
                                           os.path.join(self.h.attempt, "findings.json"))]
        self.assertIn("no plan-review session id", runs[0].stderr)
        self.assertEqual((runs[1].code, "slug" in runs[1].stderr), (2, True), runs[1].pin())
        for run in runs:  # refused by approve.sh's own rules: the check never ran, so no record was read
            self.assertFalse([line for line in run.trace if "review_turns" in line], run.trace)

    def test_a_profile_that_names_another_approval_file_and_validator_is_judged_by_them(self):
        original = test_support.fixture_text
        other = lambda name: original(name).replace("[checks]\n", '[checks]\nplain_names = "off"\n', 1).replace(
            'plan_approval_file = "plan-approval.json"', 'plan_approval_file = "receipt.json"').replace(
            'plan_validator = "validate_plan.py"', 'plan_validator = "check_plan.py"')
        with mock.patch.object(test_support, "fixture_text", other):
            self.h.use_profile()
        self.wide_plan(LIMIT + 1)
        put(self.plans, "check_plan.py", validator_bytes().decode("utf-8"))
        self.install_stub_signer()
        self.save_session()
        self.assertEqual(self.approve().code, 0, "no other attempt names the session")
        os.remove(os.path.join(self.h.state, "signer.argv"))
        self.approval(test_support.SLUG + "-done", name="receipt.json")
        run = self.approve()
        self.refused_before_the_signer(run, "nothing is signed")
        self.assertIn(test_support.SLUG + "-done", run.stderr)

    def test_a_plan_review_that_weighs_no_path_signs_nothing_and_one_that_weighs_signs(self):
        """REQ-WS-03. A plan created after the cut: the plan review's last message holds no WEAKENS/STRENGTHENS: section, so nothing is signed and the signer never runs; with a section on the packet's one path above the verdict, signed."""
        self.profile_with(plain_names="off")  # a standard plan's headings carry no kind word
        self.record("weighed-plan.md", self.wide_plan(1, "weighed-plan.md", raw=wide(1).replace("created: 2026-01-02", "created: 2026-12-26")), paths=["a.py"])
        self.install_stub_signer()
        self.save_session()
        store, findings = os.path.join(self.h.home, "pi-sessions"), os.path.join(self.h.attempt, "findings.json")
        for items, code in (("", 1), (SECTION + ITEM, 0)):
            with self.subTest(section=bool(items)):
                write_session(store, SESSION_ID, "plan-reviewer", ["review"], [items + VERDICT])
                run = self.h.run("approve.sh", self.h.wt, test_support.SLUG, findings, FACTORY_SESSION_STORE_PI=store)
                self.assertEqual((run.code, run.stdout, Path(self.h.state, "signer.argv").exists()),
                                 (code, "" if code else "signed\n", code == 0), run.pin())
                for word in ("review-weighs refused: ", "WEAKENS/STRENGTHENS: section", "nothing is signed") if code else ():
                    self.assertIn(word, run.stderr)

    def test_a_batch_is_weighed_on_the_union_of_its_packets(self):
        """REQ-WS-03. Two slugs of one plan created after the cut, each record allowing its packet's path: a section on both paths signs both from the first slug's session; one on the first path alone signs nothing, naming the other."""
        self.profile_with(plain_names="off")
        one, two = self.second_attempt()
        plan = standard_plan("PLAN-SF-001", "r1", [("WM1", "First", "none", PACKET[3]), ("WM2", "Second", "none", PACKET[3].replace("a.py", "b.py"))])  # dated after the cut
        plan = plan.replace("created: 2026-01-02", "created: 2026-12-26")
        digest = self.wide_plan(LIMIT, "two-packets.md", raw=plan)
        self.record("two-packets.md", digest, paths=["a.py"])  # each packet's record allows its own path
        self.record("two-packets.md", digest, os.path.join(os.path.dirname(self.h.attempt), two), ["b.py"])
        self.batch_stub("nothing-matches")
        self.save_session()
        store, findings = os.path.join(self.h.home, "pi-sessions"), os.path.join(self.h.attempt, "findings.json")
        for items, code in ((SECTION + ITEM, 1), (SECTION + ITEM + ITEM.replace("a.py", "b.py"), 0)):
            with self.subTest(code=code):
                write_session(store, SESSION_ID, "plan-reviewer", ["review"], [items + VERDICT])
                before = len(self.signed())
                run = self.h.run("approve.sh", self.h.wt, findings, one, two, FACTORY_SESSION_STORE_PI=store)
                self.assertEqual((run.code, run.stdout, len(self.signed()) - before), (code, "" if code else "signed\nsigned\n", 0 if code else 2),
                                 run.pin())
                for word in ("b.py: it is not weighed", "nothing is signed") if code else ():
                    self.assertIn(word, run.stderr)


if __name__ == "__main__":
    unittest.main()
