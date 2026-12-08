"""Release evidence record: a staging directory with an append-only log, atomic JSON writes, a seal and a
final rename.

The release tool records every protection change and the published release under a dated folder in the
project's attempts folder (the profile's evidence root, tree and attempts). While the version is still
unknown the directory is named ``YYYY-MM-DD-release-pending-<sha12>``; on success it is renamed to
``YYYY-MM-DD-release-vX.Y.Z`` and on failure to ``YYYY-MM-DD-release-failed-<sha12>`` (``-2``, ``-3``... when a
refused release of the same candidate already left one that day: no record is ever replaced). ``start`` creates
the staging directory and refuses one that exists (an unfinished or running release of the same candidate holds
it), ``log`` appends a UTC-stamped line to ``release.out``, ``write_json`` writes an owner-only JSON file
atomically (temp file then rename), ``seal`` writes ``seal.json`` with the sha256 of every other file plus the
observed facts and the outcome, and ``finalize`` renames the directory. ``pending`` lists the records still on
the pending name, which a release refuses over (release_cut.prepare): a release that did not end may have left
the release branch lifted, and only its record's backup puts it back. Every file of a record is 0600 and its folder
0700, whatever the umask: the record is the owner's alone. The file names of the protection bodies are the
record's contract with ``release_cli.py --restore``, which reads the backup back.
"""
import fnmatch
import hashlib
import json
import os
import re

PENDING, FAILED = "pending", "failed"
PENDING_GLOB = "*-release-pending-*"  # what start() names a staging directory, until finalize() renames it
SEAL = "seal.json"
LOG = "release.out"
BACKUP = "protection-backup.json"      # the release branch's protection before the lift (the GET shape)
RESTORE = "protection-restore.json"    # the PUT body the restore sent
AFTER = "protection-after.json"        # what was read back after the restore
UNAVAILABLE = "protection-unavailable.json"  # the forge could not protect the branch: nothing was lifted


class RecordError(RuntimeError):
    """A record directory that cannot be created, named or sealed as required."""


def _day(now):
    return now.strftime("%Y-%m-%d")


def start(attempts, sha12, now):
    """Create and return the pending staging directory; refuse one that already exists: an unfinished or running
    release of the same candidate holds it, and its protection backup is what --restore reads."""
    if not re.fullmatch(r"[^/\\.\x00]{1,12}", sha12):  # a path part: never a separator, a dot or empty
        raise RecordError("refusing a record name that is not one safe path part: %r" % sha12)
    path = os.path.join(attempts, "%s-release-%s-%s" % (_day(now), PENDING, sha12))
    if os.path.exists(path):
        raise RecordError("staging directory already exists: %s (an unfinished or running release of this "
                          "candidate; if none is running, its backup is what --restore reads)" % path)
    os.makedirs(path, 0o700)
    os.chmod(path, 0o700)  # whatever the umask gave: the record is the owner's alone
    return path


def pending(attempts, exclude=None):
    """The entries under ``attempts`` still on the pending name, sorted, less ``exclude`` (the caller's own staging
    directory): anything named as ``start`` names one, and no name a record ends with (released, failed, a dry
    run's) is shaped like it."""
    mine = os.path.basename(exclude) if exclude else None
    return sorted(os.path.join(attempts, name) for name in os.listdir(attempts)
                  if fnmatch.fnmatch(name, PENDING_GLOB) and name != mine)


def _create_private(path, flags):
    """Open (making when missing) a file only its owner may read or write: made 0600, and made 0600 again whatever
    the umask or an earlier hand gave, so every file of a record is 0600. Returns the descriptor."""
    descriptor = os.open(path, flags | os.O_CREAT, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
    except BaseException:  # nothing is left open behind the failure
        os.close(descriptor)
        raise
    return descriptor


def log(staging, message, now):
    """Append one UTC ISO-8601 timestamped line to the record's append-only log (0600, see ``_create_private``)."""
    line = now.strftime("%Y-%m-%dT%H:%M:%SZ") + " " + message + "\n"
    with os.fdopen(_create_private(os.path.join(staging, LOG), os.O_WRONLY | os.O_APPEND), "a", encoding="utf-8") \
            as handle:
        handle.write(line)


def write_json(staging, name, obj):
    """Write an owner-only JSON file atomically: a temp file with mode 0600, then an atomic rename."""
    path = os.path.join(staging, name)
    tmp = path + ".tmp"
    data = json.dumps(obj, indent=2, sort_keys=True).encode("utf-8")
    with os.fdopen(_create_private(tmp, os.O_WRONLY | os.O_TRUNC), "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


def read_json(record_dir, name):
    """One JSON file of a record directory; a missing or unreadable file is a RecordError naming it."""
    path = os.path.join(record_dir, name)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise RecordError("cannot read %s: %s" % (path, error)) from None


def _digest(path):
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def seal(staging, observed, outcome):
    """Write ``seal.json``: the sha256 of every other file in the record, plus the observed facts and outcome."""
    files = {name: _digest(os.path.join(staging, name))
             for name in sorted(os.listdir(staging)) if name != SEAL}
    write_json(staging, SEAL, {"files": files, "observed": observed, "outcome": outcome})


def finalize(staging, version, outcome, now):
    """Rename the staging directory: ``-vX.Y.Z`` on a released outcome (a version is released once: an existing
    target is refused); otherwise ``-failed-<sha12>``, or ``-failed-<sha12>-2``, ``-3``... when an earlier
    refusal of the same candidate left one that day, so no record is replaced."""
    folder = os.path.dirname(staging)
    if outcome == "released" and version:
        name = "%s-release-%s" % (_day(now), version)
        target = os.path.join(folder, name)
        if os.path.exists(target):
            raise RecordError("record target already exists: " + target)
    else:
        token = os.path.basename(staging).rsplit("-", 1)[-1]
        base = "%s-release-%s-%s" % (_day(now), FAILED, token)
        name, count = base, 1
        while os.path.exists(os.path.join(folder, name)):
            count += 1
            name = "%s-%d" % (base, count)
        target = os.path.join(folder, name)
    os.rename(staging, target)
    return target
