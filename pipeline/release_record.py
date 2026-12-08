"""Release evidence record: a staging directory with an append-only log, atomic JSON writes, a seal and a
final rename.

The release tool records every protection change and the published release under a dated folder in the
project's attempts folder (the profile's evidence root, tree and attempts). While the version is still
unknown the directory is named ``YYYY-MM-DD-release-pending-<sha12>``; on success it is renamed to
``YYYY-MM-DD-release-vX.Y.Z`` and on failure to ``YYYY-MM-DD-release-failed-<sha12>`` (``-2``, ``-3``... when a
refused release of the same candidate already left one that day: no record is ever replaced). A pending record
whose protection ``release_cli.py --restore`` put back and read back equal is closed as ``restored``:
``YYYY-MM-DD-release-restored-<sha12>``, the day and the sha12 of the name it held (those of the release it was
started for, whatever day the restore runs), with ``-2``, ``-3``... on a clash as well. The close is all or
nothing: what it adds is written into ``copy`` of the record under a temporary name beside it, and ``close`` swaps
that copy in only once it is complete, so an OSError part-way leaves the record pending and unchanged. ``start``
creates the staging directory and refuses one that exists (an unfinished or running release of the same candidate
holds it), ``log`` appends a UTC-stamped line to ``release.out``, ``write_json`` writes an owner-only JSON file
atomically (temp file then rename), ``seal`` writes ``seal.json`` with the sha256 of every other file plus the
observed facts and the outcome, and ``finalize`` renames the directory. A release with nothing to release keeps
no record: ``discard`` removes its staging directory, which read, lifted and pushed nothing (only one on the
pending name, and only one holding no protection backup; a record that ended is never deleted). ``pending`` lists
the records still on
the pending name, which a release refuses over (release_cut.prepare): a release that did not end may have left
the release branch lifted, and only its record's backup puts it back. ``is_pending`` says of one directory
whether it is on that name: what ``--restore`` closes. Every file of a record is 0600 and its folder
0700, whatever the umask: the record is the owner's alone. The file names of the protection bodies are the
record's contract with ``release_cli.py --restore``, which reads the backup back.
"""
import fnmatch
import hashlib
import json
import os
import re
import shutil
import tempfile

PENDING, FAILED, RESTORED = "pending", "failed", "restored"
PENDING_GLOB = "*-release-pending-*"  # what start() names a staging directory, until finalize() renames it
PENDING_PART = "-release-" + PENDING + "-"  # what separates the day from the sha12 in a pending name
WORKING = ".closing-"   # the temporary name a close builds its copy under, beside the record (never a record's name)
ASIDE = ".aside"        # what the record itself is called while the copy takes its name: removed once it has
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


def is_pending(path):
    """True iff ``path`` is a directory named as ``start`` names a staging directory: a record a release that did
    not end holds (one of ``pending``'s, which count a file of that name too), which ``--restore`` closes once its
    protection is back."""
    return os.path.isdir(path) and fnmatch.fnmatch(os.path.basename(path), PENDING_GLOB)


def discard(staging):
    """Remove the staging directory of a release with nothing to release: it read, lifted and pushed nothing, so there
    is nothing to record. Only a directory on the pending name that holds no protection backup is removed (the
    backup is what ``--restore`` puts back: a record holding one is evidence, never discarded); anything else is a
    RecordError and nothing is deleted."""
    if not is_pending(staging):
        raise RecordError("only a staging directory on the pending name is discarded: " + staging)
    if os.path.lexists(os.path.join(staging, BACKUP)):
        raise RecordError("not discarding a record that holds %s: " % BACKUP + staging)
    shutil.rmtree(staging)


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


def _free(folder, base):
    """``folder/base``, or ``base-2``, ``base-3``... while an earlier record of that name is there: no record is
    replaced."""
    name, count = base, 1
    while os.path.exists(os.path.join(folder, name)):
        count += 1
        name = "%s-%d" % (base, count)
    return os.path.join(folder, name)


def _target(staging, version, outcome, now):
    """The path a record ``staging`` ends at: ``-vX.Y.Z`` on a released outcome (a version is released once: an
    existing target is refused); ``-failed-<sha12>`` otherwise, or ``-failed-<sha12>-2``, ``-3``... when an earlier
    refusal of the same candidate left one that day; ``-restored-<sha12>`` on a pending record whose protection
    ``--restore`` put back, with the day of the pending name (the refusal is named for the day it was refused, which
    is ``now``; the restore may run days later, and the record stays that of its own release). No record is replaced."""
    folder = os.path.dirname(staging)
    if outcome == "released" and version:
        name = "%s-release-%s" % (_day(now), version)
        target = os.path.join(folder, name)
        if os.path.exists(target):
            raise RecordError("record target already exists: " + target)
    elif outcome == RESTORED:
        if PENDING_PART not in os.path.basename(staging):  # what --restore closes is on the pending name
            raise RecordError("only a pending record is closed as restored: " + staging)
        target = _free(folder, os.path.basename(staging).replace(PENDING_PART, "-release-%s-" % RESTORED, 1))
    else:
        token = os.path.basename(staging).rsplit("-", 1)[-1]
        target = _free(folder, "%s-release-%s-%s" % (_day(now), FAILED, token))
    return target


def finalize(staging, version, outcome, now):
    """Rename the staging directory off the pending name to ``_target``."""
    target = _target(staging, version, outcome, now)
    os.rename(staging, target)
    return target


def copy(staging):
    """A private copy of a record under a temporary name beside it (``WORKING`` and random letters: on no pending
    name, so nothing refuses a release over it), the folder 0700 and every file 0600 as it makes them, where a
    close writes what it adds before ``close`` swaps it in: the record itself is untouched meanwhile. A file that
    cannot be copied raises and the copy is removed. Returns the copy's path."""
    working = tempfile.mkdtemp(prefix=WORKING, dir=os.path.dirname(staging))
    try:
        for name in sorted(os.listdir(staging)):
            with open(os.path.join(staging, name), "rb") as source:
                data = source.read()
            with os.fdopen(_create_private(os.path.join(working, name), os.O_WRONLY | os.O_TRUNC), "wb") as target:
                target.write(data)
    except BaseException:  # nothing is left behind a failed copy
        shutil.rmtree(working, ignore_errors=True)
        raise
    return working


def close(staging, working, now):
    """Swap the copy ``working`` in for the pending record ``staging``, closing it: the record is renamed aside, the
    copy takes the name ``_target`` gives a restored record, and the aside copy is removed. So the record is closed
    whole or not at all. An OSError before the copy has the record's name (the copy could not be renamed) puts the
    record back as it was and removes the copy; a former copy that cannot be removed once the record is closed is a
    RecordError naming both: nothing of it is kept without a word. Two renames are not one: interrupted between
    them, the record is under the aside name and the closed copy under its temporary one, both complete; nothing
    refuses a release then, since the protection was put back first. Returns the final path."""
    aside = os.path.join(os.path.dirname(working), os.path.basename(working) + ASIDE)
    target = _target(staging, None, RESTORED, now)
    os.rename(staging, aside)
    try:
        os.rename(working, target)
    except BaseException:  # the record takes its name back whatever interrupted the swap
        os.rename(aside, staging)
        shutil.rmtree(working, ignore_errors=True)
        raise
    try:
        shutil.rmtree(aside)
    except OSError as error:
        raise RecordError("record closed as %s, but its former files could not be removed from %s: %s; delete them "
                          "by hand" % (target, aside, error)) from None
    return target
