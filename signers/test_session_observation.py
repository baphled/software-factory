"""Tests for agent-agnostic harness session observation (signers).

Three harness session stores are known, each by its harness's own name: `pi`, `opencode` and `flowstate` (the
FlowState agent harness, one harness of three and named for the tool that writes its store; a harness name, not
the project a record is signed for). Where a store lives is `DEFAULT_STORES[harness]`, and
`FACTORY_SESSION_STORE_<HARNESS>` moves it; every spec here points one store at a temporary folder.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import session_observation as so


def store(harness, path):
    """Point one harness's store at a temporary folder for the test."""
    return mock.patch.dict(so.DEFAULT_STORES, {harness: path})


class StoreDispatchTest(unittest.TestCase):
    def test_uuid_session_routes_to_the_flowstate_harness(self):
        sid = "553c98c6-0a19-4a71-b12d-16456dfc7067"
        self.assertEqual(so._store_for(sid), "flowstate")

    def test_uppercase_uuid_session_routes_to_the_flowstate_harness(self):
        sid = "553C98C6-0A19-4A71-B12D-16456DFC7067"
        self.assertEqual(so._store_for(sid), "flowstate")

    def test_ses_session_routes_to_legacy_store(self):
        self.assertEqual(so._store_for("ses_abc123"), "opencode")

    def test_uuid7_session_routes_to_pi(self):
        self.assertEqual(so._store_for("01a1f989-8dd8-7061-9621-50a9cec592e1"), "pi")

    def test_unknown_shape_is_rejected(self):
        with self.assertRaises(ValueError):
            so._store_for("not-a-session-id")
        with self.assertRaises(ValueError):
            so._store_for("")
        with self.assertRaises(ValueError):
            so._store_for("ses_")  # bare prefix is not an id


class StorePathTest(unittest.TestCase):
    """Each store sits where its harness keeps it, under the user's home; a variable moves one."""

    def test_the_three_harnesses_are_named_and_live_under_the_home(self):
        user = os.path.expanduser("~")
        self.assertEqual(sorted(so.DEFAULT_STORES), ["flowstate", "opencode", "pi"])
        self.assertEqual(so.DEFAULT_STORES["pi"], "~/.pi/agent/sessions")
        self.assertEqual(so.DEFAULT_STORES["opencode"], "~/.local/share/opencode/opencode.db")
        self.assertEqual(so.DEFAULT_STORES["flowstate"], "~/.local/share/flowstate/sessions")
        for harness in so.DEFAULT_STORES:
            self.assertTrue(so.store_path(harness).startswith(user + "/"), harness)

    def test_a_variable_moves_one_store_and_nothing_else(self):
        with mock.patch.dict(os.environ, {"FACTORY_SESSION_STORE_PI": "/elsewhere/sessions"}):
            self.assertEqual(so.store_path("pi"), "/elsewhere/sessions")
            self.assertEqual(so.store_path("opencode"), os.path.expanduser("~/.local/share/opencode/opencode.db"))

    def test_the_flowstate_recordings_sit_beside_the_sessions(self):
        self.assertEqual(so.recordings_path(), os.path.expanduser("~/.local/share/flowstate/sessions/recordings"))
        with mock.patch.dict(os.environ, {"FACTORY_SESSION_STORE_FLOWSTATE": "/data/sessions"}):
            self.assertEqual(so.recordings_path(), "/data/sessions/recordings")


class FlowstateStoreTest(unittest.TestCase):
    """The uuid4 store: sessions/<id>.meta.json plus sessions/recordings/<id>.jsonl."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(mock.patch.stopall)
        self.sessions = os.path.join(self.tmp, "sessions")
        self.recordings = os.path.join(self.sessions, "recordings")
        os.makedirs(self.recordings)
        self.sid = "553c98c6-0a19-4a71-b12d-16456dfc7067"
        meta = {"id": self.sid, "agent_id": "coordinator",
                "created_at": "2026-11-16T17:18:29Z", "durationMs": "7500"}
        with open(os.path.join(self.sessions, "%s.meta.json" % self.sid), "w", encoding="utf-8") as handle:
            json.dump(meta, handle)
        with open(os.path.join(self.recordings, "%s.jsonl" % self.sid), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "seq": 0, "kind": "event",
                "event_type": "provider.request",
                "timestamp": "2026-11-16T17:19:47Z",
                "data": {"SessionID": self.sid, "AgentID": "executor"}}) + "\n")
            handle.write(json.dumps({
                "seq": 1, "kind": "chunk",
                "timestamp": "2026-11-16T17:19:48Z",
                "data": {"Content": "head sha abc123 PR 280 reviewed"}}) + "\n")
        store("flowstate", self.sessions).start()

    def test_load_session_binds_id(self):
        meta = so.load_session(self.sid)
        self.assertEqual(meta["id"], self.sid)
        self.assertEqual(meta["agent_id"], "coordinator")

    def test_missing_session_is_rejected(self):
        with self.assertRaises(ValueError):
            so.load_session("11111111-2222-4333-8444-555555555555")

    def test_descriptor_not_binding_id_is_rejected(self):
        path = os.path.join(self.sessions, "11111111-2222-4333-8444-555555555555.meta.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"id": "other"}, handle)
        with self.assertRaises(ValueError):
            so.load_session("11111111-2222-4333-8444-555555555555")

    def test_transcript_contains_recorded_evidence(self):
        transcript = so.session_transcript(self.sid)
        self.assertIn("abc123", transcript)
        self.assertIn("PR 280", transcript)

    def test_agent_label_comes_from_observed_request(self):
        self.assertEqual(so._session_agent(self.sid), "executor")

    def test_agent_label_falls_back_to_descriptor(self):
        path = os.path.join(self.recordings, "%s.jsonl" % self.sid)
        os.remove(path)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "seq": 0, "kind": "chunk",
                "timestamp": "2026-11-16T17:19:48Z",
                "data": {"Content": "head sha abc123 PR 280"}}) + "\n")
        self.assertEqual(so._session_agent(self.sid), "coordinator")

    def test_observe_returns_agnostic_identity(self):
        observed = so.observe("verifier", self.sid, ["abc123", "PR 280"])
        self.assertEqual(observed["role"], "verifier")
        self.assertIn("executor", observed["actor_id"])
        self.assertEqual(observed["session_id"], self.sid)
        self.assertIn(self.sid, observed["run_id"])
        self.assertIn("flowstate", observed["identity_evidence"])
        self.assertNotIn("OpenCode", observed["identity_evidence"])

    def test_observe_rejects_missing_evidence(self):
        with self.assertRaises(ValueError):
            so.observe("verifier", self.sid, ["never-mentioned-term"])

    def test_observe_rejects_unknown_session(self):
        with self.assertRaises(ValueError):
            so.observe("verifier", "11111111-2222-4333-8444-555555555555", ["x"])

    def test_observe_rejects_bad_id_shape(self):
        with self.assertRaises(ValueError):
            so.observe("verifier", "garbage", ["x"])

    def test_empty_transcript_is_rejected(self):
        path = os.path.join(self.recordings, "%s.jsonl" % self.sid)
        open(path, "w").close()
        with self.assertRaises(ValueError):
            so.session_transcript(self.sid)


class PiStoreTest(unittest.TestCase):
    """Pi sessions: one jsonl per session under sessions/<cwd-slug>/."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(mock.patch.stopall)
        self.sessions = os.path.join(self.tmp, "sessions")
        self.slug = os.path.join(self.sessions, "--tmp-work--")
        os.makedirs(self.slug)
        self.sid = "01a1f989-8dd8-7061-9621-50a9cec592e1"
        self.path = self._write(self.slug, self.sid, self._entries())
        store("pi", self.sessions).start()

    def _entries(self, name="QA-Engineer", assistant=True, sid=None):
        entries = [{"type": "session", "version": 3, "id": sid or self.sid,
                    "timestamp": "2026-11-20T15:18:24.152Z", "cwd": "/tmp/work"}]
        if name is not None:
            entries.append({"type": "session_info", "name": name})
        entries.append({"type": "message", "message": {
            "role": "user",
            "content": [{"type": "text", "text": "review head abc123 PR 280"}]}})
        if assistant:
            entries.append({"type": "message", "message": {
                "role": "assistant", "provider": "anthropic",
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": "APPROVE"}]}})
        return entries

    def _write(self, directory, sid, entries):
        path = os.path.join(directory, "2026-11-20T15-18-24-152Z_%s.jsonl" % sid)
        with open(path, "w", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(json.dumps(entry) + "\n")
        return path

    def test_load_session_binds_id(self):
        self.assertEqual(so.load_session(self.sid)["id"], self.sid)

    def test_missing_session_is_rejected(self):
        with self.assertRaises(ValueError):
            so.load_session("01a1f989-8dd8-7061-9621-000000000000")

    def test_header_not_binding_id_is_rejected(self):
        self._write(self.slug, self.sid, self._entries(sid="01a1f989-8dd8-7061-9621-ffffffffffff"))
        with self.assertRaises(ValueError):
            so.load_session(self.sid)

    def test_duplicate_session_files_are_rejected(self):
        other = os.path.join(self.sessions, "--tmp-other--")
        os.makedirs(other)
        self._write(other, self.sid, self._entries())
        with self.assertRaises(ValueError):
            so.load_session(self.sid)

    def test_unreadable_session_is_rejected(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json\n")
        with self.assertRaises(ValueError):
            so.load_session(self.sid)

    def test_transcript_contains_recorded_evidence(self):
        transcript = so.session_transcript(self.sid)
        self.assertIn("abc123", transcript)
        self.assertIn("PR 280", transcript)

    def test_session_without_a_model_turn_has_no_transcript(self):
        self._write(self.slug, self.sid, self._entries(assistant=False))
        with self.assertRaises(ValueError):
            so.session_transcript(self.sid)

    def test_agent_label_comes_from_recorded_session_name(self):
        self.assertEqual(so._session_agent(self.sid), "QA-Engineer")

    def test_unnamed_session_is_the_default_pi_agent(self):
        self._write(self.slug, self.sid, self._entries(name=None))
        self.assertEqual(so._session_agent(self.sid), "pi")

    def test_observe_returns_agnostic_identity(self):
        observed = so.observe("verifier", self.sid, ["abc123", "PR 280"])
        self.assertEqual(observed["role"], "verifier")
        self.assertTrue(observed["actor_id"].endswith(":QA-Engineer"))
        self.assertEqual(observed["session_id"], self.sid)
        self.assertEqual(observed["run_id"], self.sid + ":2026-11-20T15:18:24.152Z")
        self.assertIn("local pi harness store", observed["identity_evidence"])
        self.assertIn("anthropic/claude-sonnet-5-5", observed["identity_evidence"])

    def test_observe_rejects_missing_evidence(self):
        with self.assertRaises(ValueError):
            so.observe("verifier", self.sid, ["never-mentioned-term"])

    def test_observe_rejects_unknown_session(self):
        with self.assertRaises(ValueError):
            so.observe("verifier", "01a1f989-8dd8-7061-9621-000000000000", ["x"])


class SignerObservationTest(unittest.TestCase):
    """`observe_signer(session_id, agents, terms, others)` and `last_assistant_text(session_id)` over a Pi store."""
    SIGNER = "01a4d5e6-aeaf-7061-9621-50a9cec592e3"
    OTHER = "01a2b3c4-8d8e-7061-9621-50a9cec592e1"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = store("pi", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def session(self, sid, name, texts, replies=("done",)):
        folder = os.path.join(self.tmp.name, "--w--")
        os.makedirs(folder, exist_ok=True)
        entries = [{"type": "session", "id": sid, "timestamp": "2026-12-18T10:00:00.000Z"}]
        if name:
            entries.append({"type": "session_info", "name": name})
        entries += [{"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": t}]}}
                    for t in texts]
        for reply in replies:
            entries.append({"type": "message", "message": {"role": "assistant", "provider": "p", "model": "m",
                                                           "content": [{"type": "text", "text": reply}]}})
        with open(os.path.join(folder, "2026-12-18T10-00-00-000Z_%s.jsonl" % sid), "w", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(entry) + "\n" for entry in entries))

    def test_a_signer_session_with_the_terms_passes_and_returns_nothing(self):
        self.session(self.SIGNER, "factory-signer", ["sign abc123"])
        self.assertIsNone(so.observe_signer(self.SIGNER, ["factory-signer"], ["abc123"], [self.OTHER]))

    def test_an_agent_not_named_is_refused(self):
        for name in ("plan-reviewer", None):
            self.session(self.SIGNER, name, ["sign abc123"])
            with self.assertRaisesRegex(ValueError, "launched as"):
                so.observe_signer(self.SIGNER, ["factory-signer"], ["abc123"], [])

    def test_an_id_among_the_others_is_refused(self):
        self.session(self.SIGNER, "factory-signer", ["sign abc123"])
        with self.assertRaisesRegex(ValueError, "also"):
            so.observe_signer(self.SIGNER, ["factory-signer"], ["abc123"], [self.OTHER, self.SIGNER])

    def test_a_missing_term_is_refused(self):
        self.session(self.SIGNER, "factory-signer", ["sign abc123"])
        with self.assertRaisesRegex(ValueError, "def456"):
            so.observe_signer(self.SIGNER, ["factory-signer"], ["abc123", "def456"], [])

    def test_no_id_a_non_pi_id_or_an_unknown_session_is_refused(self):
        for sid in (None, "", "garbage", "553c98c6-0a19-4a71-b12d-16456dfc7067", self.SIGNER):
            with self.assertRaises(ValueError):
                so.observe_signer(sid, ["factory-signer"], [], [])

    def test_the_last_assistant_text_is_the_last_assistant_message(self):
        self.session(self.OTHER, "plan-reviewer", ["VERDICT: ACCEPT"], replies=("first", "second\nVERDICT: REVISE"))
        self.assertEqual(so.last_assistant_text(self.OTHER), "second\nVERDICT: REVISE")

    def test_a_session_no_model_answered_has_no_last_text(self):
        self.session(self.OTHER, "plan-reviewer", ["x"], replies=())
        with self.assertRaises(ValueError):
            so.last_assistant_text(self.OTHER)


if __name__ == "__main__":
    unittest.main()
