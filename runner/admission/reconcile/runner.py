"""The trusted runner's reconcile gate: the `extra_checks` the publisher's `execute()` is handed.

The runner has no worktree, so `gate()` reads the reconcile configuration from the service `home` (`reconcile.json`
there; the policy that decides what it may say is pinned by the worker, not by this module). The tip is resolved twice
through the runner's own GitHub reader (`resolve_modes.runner` is api only; never the pull request's reported base), the
candidate is bound to its packet with `wiring.packet_id` over the runner's Dropbox reader, `gate.decide` runs at
`pre-merge` over `ApiSource` facts and the head's read evidence is checked against the live files with
`preflight.verify_live`. One resolution serves the evaluation: every check and the success description name the tip
the gate resolved. The adapter publishes nothing; every status goes through the caller's publisher. A blocked record is
an `AdmissionError` naming the outcome; a `ReconcileError` becomes one carrying only the form of `PUBLIC` its text
starts with (a refused rule's fixed head, a fixed read failure, or `<step> failed: <Type>`), never the text after it,
which may quote a changed path or a packet field. Any other `ReconcileError`, and any other exception, becomes one
naming only its type, so no record, path or token reaches a description; an interrupt passes through. The project's facts are the profile's `values` and the gate's `rules`; nothing here names a project.
"""
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote

from runner.admission.metadata import AdmissionError, metadata_reference
from runner.admission.preflight import verify_live
from runner.admission.reconcile.changes import ApiSource
from runner.admission.reconcile.config import ReconcileError, load_config
from runner.admission.reconcile.gate import ALLOWED, World, cache_folder, decide
from runner.admission.reconcile.wiring import packet_id
from runner.admission.transport import strict_json

CHECKPOINT = "pre-merge"
API_ONLY = "resolve_modes.runner must be api only"
NO_ROOT = "the reconcile gate needs the dropbox_local_path setting in the private configuration"

# The record keys of records.py (_packet_spec, _approval_spec) and scope.py (_delivery_spec).
FIELDS = ("record_type|packet_id|title|plan_ref|plan_sha256|author_session|allowed_paths|protected_paths"
          "|deliverables_new|watched|dependencies|release_disposition|packet_ref|packet_sha256|reviewer"
          "|protected_paths_approved|verdict|findings|approved_at|delivered_commit|attestation|commit")
# What a ReconcileError may publish: the match of PUBLIC at the start of its text, never the text after it (that may
# quote a changed path, a packet field or a record). Each part is literal, or a class name after a fixed step.
PUBLIC = re.compile(
    r"(?:decide|target resolution|changed_paths|tree_entries|commit_message|is_ancestor|check_changes"
    r"|check_dependencies|check_duplicates|check_packet) failed: [A-Za-z][A-Za-z0-9_]{0,63}\Z"
    r"|scope refused: (?:changed path outside allowed_paths|a symlink or gitlink change is not allowed"
    r"|changed protected path absent from)"
    r"|(?:dependency|duplicate work|evidence|approval receipt signature|approval receipt) refused"
    r"|release disposition rejected|repository identity mismatch|target moved between resolutions"
    r"|compare is not ahead or identical, or has no file list|compare status is not ahead, identical or behind"
    r"|plan bytes carry no front-matter id or no packet section"
    r"|the admission record's (?:packet_id|packet_ref|approval_ref|packet_sha256) does not bind this packet"
    r" to the candidate commit"
    r"|(?:work-packet record|approval receipt|delivery note|admission record)(?: must be at most 128 KiB of bytes"
    r"| is not strict JSON| root must be a JSON object| holds a control character| keys must be exactly"
    r"| (?:" + FIELDS + r") is invalid)?")


class ReaderTransport:
    """Resolution through the runner's reader alone (no `ls_remote`: the runner has no git); `sha` is the tip it
    last answered, which every check and the success description then name."""

    def __init__(self, reader):
        self.reader, self.sha = reader, None

    def api(self, repo, branch):
        identity = self.reader.request("GET", "")["full_name"]
        self.sha = self.reader.request("GET", "/branches/" + quote(branch, safe=""))["commit"]["sha"]
        return identity, self.sha


def evaluate(head, github, reader, rules, values, home, cache, fallback=None):
    """Run every check for one candidate and return the reconciled tip; a refusal raises, never a partial answer."""
    config = load_config(os.path.join(home, "reconcile.json"), rules.metadata.reference.pattern)
    if config.resolve_modes["runner"] != ("api",):
        raise AdmissionError(API_ONLY)
    if not callable(getattr(reader, "read_bytes", None)):
        raise AdmissionError(NO_ROOT)
    source, transport = ApiSource(lambda path: github.request("GET", path)), ReaderTransport(github)
    read = lambda reference: reader.read_bytes(reference.partition(":")[2])
    message = source.commit_message(head)
    world = World(config, rules, CHECKPOINT, packet_id(message, read, rules.metadata), head, source, read, cache,
                  lambda: datetime.now(timezone.utc), transport, fallback)
    record, _ = decide(world)
    if record is not None and record["outcome"] not in ALLOWED:
        raise AdmissionError("reconcile " + record["outcome"] + ": " + ", ".join(record["reasons"]))
    verify_live(strict_json(read(metadata_reference(message, rules.metadata))), reader.root, values)
    return transport.sha


def gate(rules, values, home, cache=None, fallback=None):
    """`execute()`'s `extra_checks` over the service `home` and the gate's evidence cache (`gate.cache_folder` by
    default: never under the home) and an optional read-only `fallback` cache folder. It publishes nothing; it returns the tip `execute()` names in the success."""
    cache = cache_folder(values, home, os.environ) if cache is None else cache

    def extra_checks(head, github, dropbox):
        try:
            return evaluate(head, github, dropbox, rules, values, home, cache, fallback)
        except AdmissionError:
            raise
        except ReconcileError as error:  # a form of PUBLIC alone is published: the text after it may quote PR data
            shown = PUBLIC.match(str(error))
            raise AdmissionError("reconcile refused: " + (shown[0] if shown else type(error).__name__)) from None
        except Exception as error:  # KeyError, a timeout: the type alone is safe to publish
            raise AdmissionError("reconcile refused: " + type(error).__name__) from None
    return extra_checks
