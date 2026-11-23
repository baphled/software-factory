"""Shared trusted-runner plumbing for FlowState merge admission."""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = "/home/baphled"
REPO_ROOT = os.path.join(HOME, "Projects", "FlowState.git")
PINNED_SRC = os.path.join(BASE, "trusted-src")
STATE_DIR = os.path.join(BASE, "state")
META_ROOT = os.path.join(HOME, "Dropbox")

REPOSITORY = "baphled/FlowState"
REF = re.compile(r"dropbox:/FlowState/.*\.json$")


def strict_json(content):
    """Decode unambiguous JSON without duplicate keys or non-finite numbers."""
    sys.path.insert(0, PINNED_SRC)
    import scripts.admission_transport as transport
    return transport.strict_json(content)


def load_config():
    config = strict_json(open(os.path.join(BASE, "config.json"), "rb").read())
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
