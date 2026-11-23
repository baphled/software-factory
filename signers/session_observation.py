"""Observe real harness sessions for signing authorities.

The execution/review signing authorities must attest actual observed agent
execution, not supplied identity strings. This module corroborates claimed
session identities against a local harness session store: the FlowState
store (`~/.local/share/flowstate/sessions`), the Pi coding-agent store
(`~/.pi/agent/sessions`), or the retired OpenCode store:

  - the session exists in the store (meta descriptor present) and its id
    matches the claim,
  - the claimed run evidence (candidate head SHA and/or PR number) appears in
    that session's own recorded transcript,
  - two different roles are backed by two different session ids.

A session that does not exist locally, or whose transcript never mentions the
candidate, cannot be attested and nothing is signed.

Store dispatch is by session-id shape, never by configuration, so evidence
always names the store it was observed in:
  - ``ses_*`` ids  -> legacy OpenCode sqlite store (opencode.db)
  - uuid4 ids      -> FlowState session store (sessions/<id>.meta.json plus
    sessions/recordings/<id>.jsonl)
  - uuid7 ids      -> Pi session store (sessions/<cwd-slug>/<stamp>_<id>.jsonl;
    Pi mints time-ordered uuid7 ids, so the shapes cannot collide)

A Pi session is one jsonl file: a ``session`` header binding the id, an
optional ``session_info`` entry naming the acting agent, and ``message``
entries whose assistant turns record the provider and model that answered.
A Pi session with no recorded assistant turn was never run by a model and
cannot be attested.
"""
import glob
import json
import os
import pwd
import re
import uuid

FLOWSTATE_SESSIONS_DIR = os.path.expanduser(
    "~/.local/share/flowstate/sessions")
FLOWSTATE_RECORDINGS_DIR = os.path.join(
    FLOWSTATE_SESSIONS_DIR, "recordings")
OPENCODE_DB_PATH = "/home/baphled/.local/share/opencode/opencode.db"
PI_SESSIONS_DIR = os.path.expanduser("~/.pi/agent/sessions")
PI_DEFAULT_AGENT = "pi"

_UUID_RE = re.compile(
    "^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE)
_UUID7_RE = re.compile(
    "^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def _store_for(session_id):
    """Return the backend name for a session id."""
    if session_id.startswith("ses_") and len(session_id) > 4:
        return "opencode"
    if _UUID_RE.match(session_id) and str(uuid.UUID(session_id)) == session_id.lower():
        return "flowstate"
    if _UUID7_RE.match(session_id):
        return "pi"
    raise ValueError("unrecognised harness session id {0}".format(session_id))


def _pi_entries(session_id):
    """Return the parsed entries of the one Pi session file for an id.

    The id is shape-checked by ``_store_for`` before it reaches the glob, so
    it carries no pattern characters. Exactly one file may claim an id: a
    missing file is an unknown session and a second copy is ambiguous
    evidence, so both are rejected.
    """
    paths = glob.glob(os.path.join(
        glob.escape(PI_SESSIONS_DIR), "*", "*_{0}.jsonl".format(session_id)))
    if not paths:
        raise ValueError(
            "harness session {0} not found in local store".format(session_id))
    if len(paths) > 1:
        raise ValueError(
            "harness session {0} is ambiguous in local store".format(session_id))
    entries = []
    try:
        with open(paths[0], "r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    entries.append(json.loads(line))
    except (OSError, ValueError) as error:
        raise ValueError(
            "unreadable harness session {0}: {1}".format(session_id, error))
    header = entries[0] if entries else None
    if (not isinstance(header, dict) or header.get("type") != "session"
            or header.get("id") != session_id):
        raise ValueError(
            "harness session {0} descriptor does not bind its id".format(session_id))
    return entries


def _pi_models(entries):
    """Ordered distinct provider/model pairs of the recorded assistant turns."""
    models = []
    for entry in entries:
        message = entry.get("message") if isinstance(entry, dict) else None
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        provider, model = message.get("provider"), message.get("model")
        if not isinstance(provider, str) or not isinstance(model, str):
            continue
        label = "{0}/{1}".format(provider, model)
        if provider.strip() and model.strip() and label not in models:
            models.append(label)
    return models


def _opencode_connect():
    import sqlite3
    con = sqlite3.connect("file:{0}?mode=ro".format(OPENCODE_DB_PATH), uri=True)
    con.row_factory = sqlite3.Row
    return con


def load_session(session_id):
    """Return the session descriptor for an existing harness session."""
    store = _store_for(session_id)
    if store == "opencode":
        con = _opencode_connect()
        try:
            row = con.execute(
                "select id, directory, slug, title, time_created, time_updated"
                " from session where id = ?", (session_id,)).fetchone()
        finally:
            con.close()
        if row is None or row["id"] != session_id:
            raise ValueError(
                "harness session {0} not found in local store".format(session_id))
        return dict(row)
    if store == "pi":
        return dict(_pi_entries(session_id)[0])
    meta_path = os.path.join(
        FLOWSTATE_SESSIONS_DIR, "{0}.meta.json".format(session_id))
    try:
        with open(meta_path, "r", encoding="utf-8") as handle:
            meta = json.load(handle)
    except FileNotFoundError:
        raise ValueError(
            "harness session {0} not found in local store".format(session_id))
    except ValueError as error:
        raise ValueError(
            "unreadable harness session descriptor for {0}: {1}".format(
                session_id, error))
    if not isinstance(meta, dict) or meta.get("id") != session_id:
        raise ValueError(
            "harness session {0} descriptor does not bind its id".format(session_id))
    return meta


def session_transcript(session_id):
    """Concatenated text of the session's recorded transcript."""
    store = _store_for(session_id)
    if store == "opencode":
        con = _opencode_connect()
        try:
            fragments = []
            for table in ("message", "part"):
                for row in con.execute(
                        "select data from {0} where session_id = ?"
                        " order by time_created".format(table), (session_id,)):
                    fragments.append(row["data"] or "")
        finally:
            con.close()
    elif store == "pi":
        entries = _pi_entries(session_id)
        if not _pi_models(entries):
            raise ValueError(
                "harness session {0} has no transcript".format(session_id))
        fragments = [json.dumps(entry, ensure_ascii=False) for entry in entries]
    else:
        recording_path = os.path.join(
            FLOWSTATE_RECORDINGS_DIR, "{0}.jsonl".format(session_id))
        try:
            with open(recording_path, "r", encoding="utf-8") as handle:
                fragments = [handle.read()]
        except FileNotFoundError:
            raise ValueError(
                "harness session {0} has no transcript".format(session_id))
        if not any(part.strip() for part in fragments):
            raise ValueError(
                "harness session {0} has no transcript".format(session_id))
    if not fragments:
        raise ValueError("harness session {0} has no transcript".format(session_id))
    return "\n".join(fragments)


def _session_agent(session_id):
    """Observed acting harness agent for the session (review independence)."""
    store = _store_for(session_id)
    if store == "opencode":
        con = _opencode_connect()
        try:
            row = con.execute(
                "select data from message where session_id = ?"
                " order by time_created limit 1", (session_id,)).fetchone()
        finally:
            con.close()
        if row is None:
            raise ValueError(
                "harness session {0} has no agent observation".format(session_id))
        try:
            agent = json.loads(row["data"]).get("agent")
        except ValueError as error:
            raise ValueError(
                "unreadable agent observation for {0}".format(session_id))
        if not isinstance(agent, str) or not agent.strip():
            raise ValueError(
                "harness session {0} lacks an agent label".format(session_id))
        return agent
    if store == "pi":
        # The latest recorded session name is the acting agent; an unnamed
        # session is Pi's default agent. Admission still requires the two
        # roles to resolve to different actors.
        agent = PI_DEFAULT_AGENT
        for entry in _pi_entries(session_id):
            if isinstance(entry, dict) and entry.get("type") == "session_info":
                name = entry.get("name")
                if isinstance(name, str) and name.strip():
                    agent = name.strip()
        return agent
    recording_path = os.path.join(
        FLOWSTATE_RECORDINGS_DIR, "{0}.jsonl".format(session_id))
    agent = None
    try:
        with open(recording_path, "r", encoding="utf-8") as handle:
            for line in handle:
                entry = json.loads(line)
                data = entry.get("data")
                if entry.get("event_type") == "provider.request" \
                        and isinstance(data, dict):
                    candidate = data.get("AgentID")
                    if isinstance(candidate, str) and candidate.strip():
                        agent = candidate
                        break
    except FileNotFoundError:
        raise ValueError(
            "harness session {0} has no agent observation".format(session_id))
    except ValueError as error:
        raise ValueError(
            "unreadable agent observation for {0}".format(session_id))
    if agent is None:
        agent = load_session(session_id).get("agent_id")
    if not isinstance(agent, str) or not agent.strip():
        raise ValueError(
            "harness session {0} lacks an agent label".format(session_id))
    return agent


def _session_updated(session_id):
    """Stable run-fingerprint source for the session."""
    store = _store_for(session_id)
    if store == "opencode":
        return str(load_session(session_id)["time_updated"])
    if store == "pi":
        # The header timestamp is fixed at creation, so the fingerprint is
        # stable while a live session keeps appending.
        return str(load_session(session_id).get("timestamp") or "0")
    meta = load_session(session_id)
    duration = meta.get("durationMs") or meta.get("duration_ms") or "0"
    return "{0}:{1}".format(meta.get("created_at"), duration)


def observe(role, session_id, required_terms):
    """Verify one claimed session and return the observed identity dict."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("{0}: session id required".format(role))
    store = _store_for(session_id)
    record = load_session(session_id)
    transcript = session_transcript(session_id)
    missing = [term for term in required_terms if term not in transcript]
    if missing:
        raise ValueError(
            "{0} session {1} transcript does not reference candidate terms {2}".format(
                role, session_id, missing))
    store_path = {"opencode": OPENCODE_DB_PATH,
                  "pi": PI_SESSIONS_DIR}.get(store, FLOWSTATE_SESSIONS_DIR)
    actor = pwd.getpwuid(os.stat(store_path).st_uid).pw_name
    agent = _session_agent(session_id)
    if store == "opencode":
        label = record.get("slug") or record.get("title")
    else:
        label = record.get("id")
    evidence = (
        "local {0} harness store {1}: session {2} ({3}) transcript "
        "references {4}".format(
            store, store_path, session_id, label, ", ".join(required_terms)))
    if store == "pi":
        evidence += "; answered by {0}".format(
            ", ".join(_pi_models(_pi_entries(session_id))))
    return {
        "role": role,
        "actor_id": "user:{0}:{1}".format(actor, agent),
        "session_id": session_id,
        "run_id": "{0}:{1}".format(session_id, _session_updated(session_id)),
        "identity_evidence": evidence,
    }


def current_session(directory):
    """Return the most recently updated session id for a working directory.

    Only the FlowState store indexes sessions by working directory; the
    legacy OpenCode lookup is retained for callers that still pass legacy
    directories.
    """
    if directory.startswith("opencode:"):
        con = _opencode_connect()
        try:
            row = con.execute(
                "select id from session where directory = ?"
                " order by time_updated desc limit 1",
                (directory[len("opencode:"):],)).fetchone()
        finally:
            con.close()
        if row is None:
            raise ValueError(
                "no harness session observed for {0}".format(directory))
        return row["id"]
    best = None
    try:
        candidates = sorted(os.listdir(FLOWSTATE_SESSIONS_DIR))
    except FileNotFoundError:
        raise ValueError(
            "no harness session observed for {0}".format(directory))
    for name in candidates:
        if not name.endswith(".meta.json"):
            continue
        path = os.path.join(FLOWSTATE_SESSIONS_DIR, name)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                meta = json.load(handle)
        except (ValueError, OSError):
            continue
        if not isinstance(meta, dict):
            continue
        # Directory scoping is not tracked in the descriptor; callers that
        # need directory-scoped evidence must pass explicit session ids.
        created = str(meta.get("created_at") or "")
        if best is None or created > best[0]:
            best = (created, meta.get("id"))
    if best is None or not best[1]:
        raise ValueError(
            "no harness session observed for {0}".format(directory))
    return best[1]
