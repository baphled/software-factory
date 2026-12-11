"""Fakes for the worker's specs: a GitHub reader, an issuer, credentials and the adapters of one project, no network."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

from runner.admission.metadata import IN_PROGRESS, AdmissionError, AdmissionPending, refusal_state
from runner.admission.scan import Deps, Project

TIP, HEAD, OTHER_HEAD = "a" * 40, "b" * 40, "c" * 40
POLICY = b'{"repo": "example/project", "integration_branch": "next", "example": "policy"}\n'
DIGEST = hashlib.sha256(POLICY).hexdigest()
PROFILE = Path(__file__).resolve().parents[3].joinpath("pipeline", "testdata", "example-profile.toml").read_bytes()
CONFIG = {"repository": "example/project", "repository_id": 7, "app_id": 1, "installation_id": 2, "private_key": b"key",
          "github_read_token": "read-secret", "review_public_key": "aa", "execution_public_key": "bb",
          "dropbox_read_token": "dropbox-secret"}


def pull(sha, number):
    return {"number": number, "state": "open", "draft": False, "base": {"ref": "next"}, "head": {"sha": sha}}


class Reader:
    """The GitHub reader: open PRs, an empty status list, the quota and the clock offset a test sets."""
    repository = "example/project"

    def __init__(self, prs):
        self.prs, self.remaining, self.offset = prs, 4999, 0.0

    def pages(self, path):
        return list(self.prs)

    def pr(self, number):
        return next(pr for pr in self.prs if pr["number"] == number)

    def request(self, method, path):
        return []


class Credentials:
    bot_login = "example-app[bot]"

    def __init__(self, deps):
        self.deps = deps

    def close(self):
        self.deps.closed += 1


class Issuer:
    def __init__(self, deps, repository, target):
        self.deps, self.repository, self.context = deps, repository, target.context

    def status(self, sha, state, description):
        self.deps.posts.append((self.repository, self.context, sha, state, description))


class FakeDeps(Deps):
    """Every adapter of a scan: the tip's files, who minted a token and what was posted, and whether a head is admitted."""

    def __init__(self, heads=(HEAD,), policy=POLICY, admit=False):
        self.reader = Reader([pull(sha, 10 + n) for n, sha in enumerate(heads)])
        self.files = {"factory.toml": PROFILE, "admission-policy.json": policy}
        self.admit, self.fail_fetch, self.gate_tip = admit, False, TIP
        self.posts, self.minted, self.closed, self.reads, self.gated, self.decided = [], [], 0, [], [], []
        self.gate_homes = []

    def fetch(self, url, branch, folder, token=None):
        if self.fail_fetch:
            raise AdmissionPending("tip unavailable: git fetch exited 128")
        return TIP, "bare"

    def blobs(self, bare, root, tip, paths):
        self.reads.append((tip, tuple(paths)))
        return {path: self.files[path] for path in paths}

    def github(self, repository, token):
        return self.reader

    def credentials(self, config):
        self.minted.append((config["repository"], config["repository_id"]))
        return Credentials(self)

    def issuer(self, repository, credentials, reader, target):
        return Issuer(self, repository, target)

    def rules(self, values, policy):
        return "rules"

    def gate(self, rules, values, policy_home, home):
        self.gate_homes.append(home)
        self.gated.append(Path(policy_home, "reconcile.json").read_bytes())
        return lambda head, github, evidence: self.gate_tip

    def trust(self, config, values):
        return "trust"

    def dropbox(self, config, values):
        return "dropbox"

    def execute(self, event, github, dropbox, publisher, clock, trust, extra):
        head = github.pr(event["pull_request"]["number"])["head"]["sha"]
        self.decided.append(head)
        publisher.status(head, "pending", IN_PROGRESS)
        try:
            if not self.admit:
                raise AdmissionError("no agent review reference")
            extra(head, github, "dropbox")
        except AdmissionError as error:
            publisher.status(head, refusal_state(error), str(error))
            raise
        publisher.status(head, "success", "verified")


def project(folder, name="example", pin=DIGEST, config=CONFIG):
    """A project whose service config (with the pin) is a real owner-only file under `folder`."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, "config.json")
    write_pin(path, pin)
    return Project(name, dict(config), path, folder, os.path.join(folder, "home"), "next")


def write_pin(path, pin):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        json.dump({"policy_sha256": pin}, handle)


def scratch(case):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    return folder.name
