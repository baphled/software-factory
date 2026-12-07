"""Shared trusted-runner plumbing for FlowState merge admission.

The runtime files are read from the project's home and from nowhere else: keys/, config.json, trusted-src/ and
state/ live in it (plan section 3), never in the tool's own folder. The home is FACTORY_HOME when set, else
`<project>/.factory` of the repository the program is asked about, which is the one it runs in (attest.sh cds
into the worktree); the loader's home lookup (pipeline/profile.py) is the one place that knows. A program with
no home stops when this module is imported, naming the home and the fix, before any key, config or source is read.
"""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the tool's code folder: runner/, pipeline/, signers/
HOME = "/home/baphled"
REPO_ROOT = os.path.join(HOME, "Projects", "FlowState.git")
META_ROOT = os.path.join(HOME, "Dropbox")

sys.path.insert(0, os.path.join(BASE, "pipeline"))
import profile  # noqa: E402  (the loader; its home lookup is the one place that knows where the home is)


def project_home():
    """The home of the project the program is asked about, or a refusal naming what is missing and the fix."""
    try:
        home = profile.home_path(os.getcwd())
    except (profile.Refusal, OSError) as error:
        raise SystemExit("no home: %s; run install.sh --project DIR from the project's worktree or set FACTORY_HOME"
                         % error) from None
    if os.path.lexists(home) and not os.path.isdir(home):
        raise SystemExit("home %s is not a folder" % home)
    if not os.path.isdir(home):
        raise SystemExit("no home %s: run install.sh --project %s" % (home, os.path.dirname(home)))
    if not os.path.isdir(os.path.join(home, "trusted-src")):
        raise SystemExit("home %s has no trusted-src/: move the pinned source checkout into the home; it is no longer "
                         "read from the tool's folder" % home)
    return home


PROJECT_HOME = project_home()
PINNED_SRC = os.path.join(PROJECT_HOME, "trusted-src")
KEYS_DIR = os.path.join(PROJECT_HOME, "keys")
STATE_DIR = os.path.join(PROJECT_HOME, "state")
CONFIG = os.path.join(PROJECT_HOME, "config.json")
sys.path.insert(0, PINNED_SRC)

REPOSITORY = "baphled/FlowState"
REF = re.compile(r"dropbox:/FlowState/.*\.json$")


def strict_json(content):
    """Decode unambiguous JSON without duplicate keys or non-finite numbers."""
    sys.path.insert(0, PINNED_SRC)
    import scripts.admission_transport as transport
    return transport.strict_json(content)


def load_config():
    config = strict_json(open(CONFIG, "rb").read())
    for key in ("repository", "repository_id", "app_id", "installation_id",
                "source_sha", "review_key", "execution_key"):
        if key not in config:
            raise KeyError("config key {0} missing".format(key))
    return config


def pinned_source(config, out=sys.stderr):
    if config.get("repository") != REPOSITORY:
        raise ValueError("unexpected trusted repository")
    head = subprocess.run(
        ["git", "-C", REPO_ROOT, "rev-parse", "origin/next"],
        capture_output=True, text=True, check=True).stdout.strip()
    if head != config["source_sha"]:
        raise ValueError(
            "pinned admission source {0} is not origin/next ({1}); owner must "
            "re-qualify the pin after each reviewed source update".format(
                config["source_sha"], head))
    imported = subprocess.run(
        ["git", "-C", PINNED_SRC, "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True).stdout.strip()
    if imported != config["source_sha"]:
        raise ValueError("trusted-src checkout {0} does not match pin {1}".format(imported, config["source_sha"]))
    print("pinned admission source {0} verified".format(config["source_sha"]), file=out)
    return os.path.join(PINNED_SRC, "scripts")


class LocalDropbox:
    """Read-only adapter against the local, Dropbox-synced metadata tree."""

    def __init__(self, root, sys_path_first=None):
        if sys_path_first:
            sys.path.insert(0, sys_path_first)
        from scripts.admission_transport import strict_json as strict
        from scripts.admission_metadata import AdmissionError
        self._strict, self._error, self.root = strict, AdmissionError, os.path.abspath(root)

    def record(self, reference):
        if not REF.fullmatch(reference):
            raise self._error("invalid Dropbox reference path")
        path = os.path.abspath(os.path.join(
            self.root, reference.removeprefix("dropbox:").lstrip("/")))
        if not path.startswith(os.path.join(self.root, "FlowState") + os.sep):
            raise self._error("Dropbox reference escapes the metadata root")
        try:
            with open(path, "rb") as handle:
                content = handle.read(131073)
        except OSError as error:
            raise self._error("Dropbox record missing or unreadable") from error
        if len(content) > 131072:
            raise self._error("Dropbox record exceeds 128KiB bound")
        return self._strict(content)


def gh(args, ok_codes=(0,)):
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode not in ok_codes:
        raise RuntimeError("gh {0} failed rc={1}: {2}{3}".format(
            args[0], result.returncode, result.stdout[-400:], result.stderr[-400:]))
    return result


def gh_json(args):
    return json.loads(gh(args).stdout)


def github_token():
    return gh(["auth", "token"]).stdout.strip()


def lease_path():
    return os.path.join(STATE_DIR, "lease.json")


def lease_acquired(pr, head, minutes=10):
    os.makedirs(STATE_DIR, exist_ok=True)
    record = {"repository": REPOSITORY, "pr": pr, "head": head,
              "published_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "expires": time.time() + minutes * 60 + 30}
    fd = os.open(lease_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, json.dumps(record, sort_keys=True).encode())
    os.close(fd)


def lease_valid(pr=None, head=None):
    try:
        record = json.loads(open(lease_path(), "rb").read())
    except (OSError, ValueError):
        return False
    if record.get("expires", 0) < time.time():
        return False
    if record.get("repository") != REPOSITORY:
        return False
    if pr is not None and record.get("pr") != pr:
        return False
    if head is not None and record.get("head") != head:
        return False
    return True


def lease_release():
    try:
        os.unlink(lease_path())
    except OSError:
        pass
