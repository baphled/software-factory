"""One scan of one project: the integration tip read by commit id, the policy pin checked, every open pull request
decided or held pending.

The scan fetches only `refs/heads/<branch>` into the project's private bare repository, resolves it once to a 40-hex
commit and reads `factory.toml` and the policy file the profile names at that commit, never by ref and never from a
pull request's head. The policy is pinned: its sha256 must equal `policy_sha256` in the project's service config (read
again on every scan, so an owner's acknowledgement takes effect at the next one). On a mismatch no decision is made, the
tip's policy is not applied and no copy of the pinned one is needed: every open head is published `pending` naming both
hashes and the result says so (`health.json` then holds `policy_unacknowledged`). On a match the verified bytes are
written to a worker-owned folder as `reconcile.json` and that folder is the `home` the reconcile gate reads, so the
gate never sees a policy this scan did not hash.

Each candidate gets its own status-only token, minted for the project's repository id alone and revoked afterwards,
exactly as the frozen publisher's `process` did (`e1636b98:scripts/admission_runner.py`). Nothing here names a project.
`Deps` is the one place the live adapters are named; the credentials, the decision and the gate need `cryptography`,
so they are imported when used.
"""
import hashlib
import importlib.util
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import NamedTuple
from urllib.parse import quote

from runner.admission.config import private_file
from runner.admission.github import GitHub, RateLimited
from runner.admission.metadata import AdmissionError, AdmissionPending, SHA, refusal_state
from runner.admission.publish import ChangedStatusPublisher, retain_heads
from runner.admission.reconcile.config import ReconcileError
from runner.admission.status import StatusIssuer, Target
from runner.admission.tip import TipError, fetch_or_pending, tip_blobs
from runner.admission.transport import strict_json

SKEW_LIMIT = 60
REASON_LIMIT = 200
PROFILE = "factory.toml"
DIGEST = re.compile(r"[0-9a-f]{64}")
PIPELINE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "pipeline", "profile.py")


class ClockSkew(AdmissionError):
    """GitHub's clock and ours differ by more than SKEW_LIMIT seconds: review expiry cannot be judged."""
    def __init__(self, skew):
        super().__init__("clock skew against GitHub is %d s" % abs(skew))
        self.skew = skew


class Result(NamedTuple):
    """What a good scan reports: the read quota left, the skew, the unacknowledged policy (pinned, tip) or None."""
    remaining: object
    skew: float
    unacknowledged: object
    tip: str
    profile_sha256: str
    policy_sha256: str


@dataclass(frozen=True)
class Project:
    """One project's service-side facts: its config (`configuration()`'s dict) and the file it came from (the pin is read
    from it on every scan), its folder, the service home, the integration branch and the mode (`shadow` or `live`)."""
    name: str
    config: dict
    config_path: str
    folder: str
    home: str
    branch: str
    mode: str = "live"
    poll: int = 15

    @property
    def state(self):
        return os.path.join(self.folder, "state")

    @property
    def url(self):
        return "https://github.com/" + self.config["repository"] + ".git"


def profile_module():
    """The factory's one profile loader, under a private name (the standard library has a `profile` module)."""
    if "factory_profile" not in sys.modules:
        spec = importlib.util.spec_from_file_location("factory_profile", PIPELINE)
        module = importlib.util.module_from_spec(spec)
        sys.modules["factory_profile"] = module
        spec.loader.exec_module(module)
    return sys.modules["factory_profile"]


def profile_values(blob, tip):
    """The profile's values from the tip's `factory.toml` bytes; a refusal is an AdmissionError."""
    module = profile_module()
    try:
        return module.validate_profile(module.parse(blob, PROFILE, tip), PROFILE, tip)
    except module.Refusal as error:
        raise AdmissionError("tip profile refused: " + str(error)) from None


class Deps:
    """The adapters of a scan; a test replaces any of them."""
    fetch = staticmethod(fetch_or_pending)
    blobs = staticmethod(tip_blobs)
    github = staticmethod(GitHub)
    profile = staticmethod(profile_values)
    issuer = staticmethod(StatusIssuer)

    def credentials(self, config):
        from runner.admission.credentials import AppCredentials
        return AppCredentials(config["repository"], config["repository_id"], config["app_id"], config["installation_id"],
                              config["private_key"])

    def rules(self, values, policy):
        from runner.admission.reconcile.gate import Rules
        return Rules.from_values(values, policy, PROFILE)

    def gate(self, rules, values, policy_home, project_home):
        """The gate caching in the project's own folder of the service home, the one place the unit may write, and
        reading the profile's `admission.gate_cache` (the hooks' folder) only as a read-only fallback."""
        from runner.admission.reconcile.runner import gate
        from runner.admission.reconcile.gate import cache_folder
        return gate(rules, values, policy_home, os.path.join(project_home, "gate-cache"),
                    fallback=cache_folder(values, policy_home, os.environ))

    def trust(self, config, values):
        from runner.admission.decide import Trust
        from runner.admission.metadata import Grammar
        from runner.admission.review.execution import ReviewGrammar
        return Trust(config["review_public_key"], config["execution_public_key"], tuple(values["checks"]["required"]),
                     values["repository"]["integration_branch"], Grammar.from_values(values), ReviewGrammar.from_values(values))

    def execute(self, *args):
        from runner.admission.decide import execute
        return execute(*args)

    def dropbox(self, config, values):
        if "dropbox_local_path" not in config:
            return config["dropbox_read_token"]
        from runner.admission.dropbox import LocalDropbox
        return LocalDropbox(config["dropbox_local_path"], tuple(values["evidence"]["read_roots"]),
                            re.compile(values["evidence"]["ref_pattern"]))


class CandidatePublisher:
    """Never let one PR's read publish a result for a different candidate; `outcome` is the state the wrapped publisher
    reports as standing on the head after the newest call (None when it published nothing or reported nothing)."""
    def __init__(self, publisher, head):
        self.publisher, self.head, self.outcome = publisher, head, None

    def status(self, head, state, description):
        if head != self.head:
            raise AdmissionError("candidate head changed before admission publication")
        self.outcome = None
        self.outcome = self.publisher.status(head, state, description)
        return self.outcome


def reason(error):
    """One bounded line of printable characters; an unexpected exception is named by its type only, never its text."""
    if isinstance(error, ReconcileError):  # its messages are fixed texts naming a rule, never a value read from a file
        text = "policy refused: " + str(error)
    else:
        text = str(error) if isinstance(error, AdmissionError) else "internal admission error: " + type(error).__name__
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:REASON_LIMIT]


def pinned(path):
    """The policy sha256 the owner acknowledged, read from the project's service config; absent or malformed: refused."""
    value = strict_json(private_file(path))
    pin = value.get("policy_sha256") if isinstance(value, dict) else None
    if not isinstance(pin, str) or not DIGEST.fullmatch(pin):
        raise AdmissionError("the service config holds no valid policy_sha256")
    return pin


def tip_facts(project, deps):
    """`(tip, profile bytes, values, policy bytes)` of the tip, every read by its commit id. A failed fetch raises
    AdmissionPending (publish nothing); an unreadable or inconsistent tip raises AdmissionError (fail closed)."""
    tip, bare = deps.fetch(project.url, project.branch, project.folder, token=project.config["github_read_token"])
    try:
        blob = deps.blobs(bare, project.folder, tip, [PROFILE])[PROFILE]
        values = deps.profile(blob, tip)
        name = values["admission"]["policy"]
        if not name:
            raise AdmissionError("the tip profile names no admission.policy")
        policy = deps.blobs(bare, project.folder, tip, [name])[name]
    except TipError as error:
        raise AdmissionError("tip unreadable: " + str(error)) from None
    if (values["repository"]["slug"], values["repository"]["integration_branch"]) != (project.config["repository"], project.branch):
        raise AdmissionError("the tip profile names another repository or branch than the service config")
    return tip, blob, values, policy


def publish_policy(project, policy):
    """Write the verified policy bytes as `reconcile.json` in a worker-owned folder (0700, file 0600, replaced
    atomically) and return that folder: the only `home` the gate is given."""
    folder = os.path.join(project.state, "policy")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    temporary = os.path.join(folder, "reconcile.json.tmp")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb") as handle:
        handle.write(policy)
    os.replace(temporary, os.path.join(folder, "reconcile.json"))
    return folder


def process(deps, project, number, reader, published, target, work):
    """Mint a status-only token for this project's repository, run `work(number, head, publisher)`, always revoke the token.

    Return True only when a success is what stands on the head. A refusal is published (pending for a waiting one,
    failure otherwise); an interrupt gets a best-effort failure and is re-raised; a failed revocation is an error."""
    config = project.config
    credentials, interrupt = deps.credentials(config), None
    try:
        head = reader.pr(number).get("head", {}).get("sha")
        if not SHA.fullmatch(str(head)):
            raise AdmissionError("cannot bind admission result to candidate head")
        issuer = deps.issuer(config["repository"], credentials, reader, target)
        publisher = CandidatePublisher(ChangedStatusPublisher(issuer, published, reader, context=target.context,
                                                              bot_login=credentials.bot_login), head)
        try:
            work(number, head, publisher)
            return publisher.outcome == "success"
        except RateLimited:
            raise  # nothing is wrong with the candidate: no failure is published, the worker waits for the reset
        except Exception as error:
            publisher.status(head, refusal_state(error), reason(error))
            print("%s PR #%s %s: %s" % (project.name, number, head, reason(error)), file=sys.stderr, flush=True)
            return False
        except BaseException as error:
            interrupt = error
            try:
                publisher.status(head, "failure", reason(error))
            except Exception as fault:
                print("%s PR head %s: interrupt failure not published: %s" % (project.name, head, reason(fault)),
                      file=sys.stderr, flush=True)
            raise
    finally:
        try:
            credentials.close()
        except Exception as error:
            if interrupt is None:
                raise AdmissionError("issuer credential cleanup failed") from error


def held(message):
    """The work of a project whose policy is not acknowledged: every head waits, nothing is decided."""
    return lambda number, head, publisher: publisher.status(head, "pending", message)


def deciding(project, deps, reader, values, policy, tip):
    """The work of a pinned project: `execute()` with the reconcile gate over the verified policy, success only
    when the gate's tip is the commit this scan read (a tip that moved leaves the head pending)."""
    config = project.config
    decoded = strict_json(policy)
    if not isinstance(decoded, dict) or (decoded.get("repo"), decoded.get("integration_branch")) != (config["repository"], project.branch):
        raise AdmissionError("the policy names another repository or branch than the service config")
    rules = deps.rules(values, decoded)
    extra = deps.gate(rules, values, publish_policy(project, policy), project.folder)
    trust, dropbox = deps.trust(config, values), deps.dropbox(config, values)

    def pinned_tip(head, github, evidence):
        if extra(head, github, evidence) != tip:
            raise AdmissionPending("integration tip moved during the scan")
        return tip

    def work(number, head, publisher):
        deps.execute({"pull_request": {"number": number}}, reader, dropbox, publisher,
                     lambda: time.time() + reader.offset, trust, pinned_tip)
    return work


def scan(project, published, deps=None):
    """Evaluate every ready PR of the integration branch once and return a `Result`; raise when the scan failed.

    A PR that is not admitted is an ordinary verdict. A candidate whose `process()` raised is a fault; when there was at
    least one candidate and every one faulted the scan raises, so the worker counts it failed. A failed fetch, an
    unreadable tip, a skew over SKEW_LIMIT or a rate limit raises before anything is published.
    """
    deps = deps or Deps()
    config = project.config
    pin = pinned(project.config_path)
    tip, blob, values, policy = tip_facts(project, deps)
    reader = deps.github(config["repository"], config["github_read_token"])
    candidates = reader.pages("/pulls?state=open&base=" + quote(project.branch, safe=""))
    if abs(reader.offset) > SKEW_LIMIT:
        raise ClockSkew(reader.offset)
    retain_heads(published, candidates)
    digest = hashlib.sha256(policy).hexdigest()
    live = values["checks"]["admission_context"]
    target = Target(live, live if project.mode == "live" else profile_module().shadow_context(live), project.branch,
                    tuple(values["checks"]["required"]))
    unacknowledged = None if digest == pin else {"pinned": pin, "tip": digest}
    work = held("pin %s tip %s" % (pin, digest)) if unacknowledged else deciding(project, deps, reader, values, policy, tip)
    results, faults = [], 0
    for pr in candidates:
        if pr.get("state") != "open" or pr.get("draft") or pr.get("base", {}).get("ref") != project.branch:
            continue
        try:
            results.append(process(deps, project, pr["number"], reader, published, target, work))
        except RateLimited:
            raise
        except Exception as error:
            print("%s PR #%s: %s" % (project.name, pr.get("number"), reason(error)), file=sys.stderr, flush=True)
            faults += 1
            results.append(False)
    if faults == len(results) > 0:
        raise AdmissionError("every candidate failed in this scan (%d)" % faults)
    return Result(reader.remaining, reader.offset, unacknowledged, tip, hashlib.sha256(blob).hexdigest(), digest)
