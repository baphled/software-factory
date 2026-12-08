"""Verify the exact release candidate, version and artefacts before and after publication.

Every fact comes from the caller or from an injected transport; this module opens no connection and reads no
evidence. The transport provides three calls (release_transport.Transport):

* ``api(repo, branch)`` returns ``(repository full name, branch tip sha)``;
* ``release_assets(repo, tag)`` returns the names of the assets carried by the published release.

The repository and both branches are the profile's. Each check returns a ``Decision``: ``allowed`` or a block
that names its reason. A transport failure blocks, naming it; nothing is retried or assumed. A project that
declares no release assets (no ``@semantic-release/github`` assets in its ``.releaserc.json``, or no such file)
has nothing to look for after the release: the bot commit and its tag are verified, the assets are not.
"""
import re
from dataclasses import dataclass

import profile

SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
LISTS = (list, tuple, set, frozenset)


@dataclass(frozen=True)
class Decision:
    """The outcome of one check: ``allowed`` or a block whose ``reason`` names the failure."""
    allowed: bool
    reason: str


OK = Decision(True, "ok")


def _is(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def _first_block(rules):
    """Return the block for the first rule whose flag is set, otherwise allow."""
    return next((Decision(False, reason) for failed, reason in rules if failed), OK)


def _sequence(checks):
    """Run the checks in order and stop at the first block."""
    for check in checks:
        decision = check()
        if not decision.allowed:
            return decision
    return OK


def check_candidate(repo, branch, candidate, transport):
    """Allow only a candidate equal to the API-resolved tip of the integration branch, in the profile's own
    repository."""
    early = _first_block(((not profile.safe_branch(branch), "branch-invalid"),
                          (not _is(SHA, candidate), "candidate-malformed")))
    if not early.allowed:
        return early
    try:
        identity, tip = transport.api(repo, branch)
    except Exception as error:  # noqa: BLE001 - any failure blocks; the reason carries it
        return Decision(False, "tip-unresolved: " + str(error))
    return _first_block(((identity != repo, "repository-identity-mismatch"),
                         (not _is(SHA, tip), "tip-malformed"), (tip != candidate, "candidate-not-tip")))


def check_version(tag, computed):
    """Allow only a tag (with or without one leading ``v``) equal to the bot commit's version."""
    bare = tag[1:] if isinstance(tag, str) and tag.startswith("v") else tag
    return _first_block(((not _is(VERSION, computed), "computed-version-malformed"),
                         (not _is(VERSION, bare), "tag-malformed"), (bare != computed, "tag-version-mismatch")))


def check_published(repo, tag, expected_assets, transport):
    """Allow only a published release that carries every expected asset; none expected is a block (a caller
    that declares none skips this check instead)."""
    if not isinstance(expected_assets, LISTS) or not expected_assets or not all(isinstance(n, str) for n in expected_assets):
        return Decision(False, "expected-assets-unconfigured")
    try:
        published = transport.release_assets(repo, tag)
    except Exception as error:  # noqa: BLE001 - any failure blocks; the reason carries it
        return Decision(False, "release-unresolved: " + str(error))
    if not isinstance(published, LISTS) or not all(isinstance(name, str) for name in published):
        return Decision(False, "release-assets-malformed")
    missing = sorted(set(expected_assets) - set(published))
    return Decision(False, "asset-missing: " + ", ".join(missing)) if missing else OK


def verify_after(repo, tag, version, expected_assets, transport):
    """Post-publication gate: the published tag matches the bot commit's version and, when the project declares
    assets, carries every one of them."""
    checks = [lambda: check_version(tag, version)]
    if expected_assets:
        checks.append(lambda: check_published(repo, tag, expected_assets, transport))
    return _sequence(checks)
