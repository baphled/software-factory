"""Read-only Dropbox evidence adapter against the local, owner-private sync tree.

The folders it may read are the profile's `evidence.read_roots`; an empty list reads nothing. Every component of a
path is opened with `O_NOFOLLOW` under the sync root, so a traversal, a symlink or a host-absolute path never leaves it."""
import hashlib
import os
import re
import stat

from runner.admission.metadata import AdmissionError, AdmissionPending
from runner.admission.transport import strict_json

REMEDY = ("rebuild the external record; no commit changes and no re-review is needed "
          "because the exact-head review binds the record's path")
READ_BOUND = 1048576
RECORD_BOUND = 131072
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
REGULAR = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def checked_roots(roots):
    """The read roots as folder prefixes `a/b/`: each absolute, with no empty, `.` or `..` part; none at all is refused."""
    if not roots or not isinstance(roots, (list, tuple)):
        raise AdmissionError("no Dropbox read roots configured")
    prefixes = []
    for root in roots:
        parts = root[1:].split("/") if isinstance(root, str) and root.startswith("/") else [""]
        if {"", ".", ".."} & set(parts) or "\0" in root or "\\" in root:
            raise AdmissionError("Dropbox read root is not an absolute folder path: " + str(root))
        prefixes.append("/".join(parts) + "/")
    return tuple(prefixes)


def _components(path, prefixes):
    """Split a permitted sync-tree path; refuse any path outside the roots, or with an empty, dot or NUL part."""
    relative = path.removeprefix("/")
    parts = relative.split("/")
    if not relative.startswith(prefixes) or {"", ".", ".."} & set(parts) or "\0" in path or "\\" in path:
        raise AdmissionError("Dropbox path is not a readable evidence path: " + path)
    return parts


def _read_under(root, path, prefixes, bound=READ_BOUND):
    """At most `bound` bytes from a regular file, opening every component without following symlinks."""
    parts = _components(path, prefixes)
    opened = []
    try:
        opened.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC))
        for part in parts[:-1]:
            opened.append(os.open(part, DIRECTORY, dir_fd=opened[-1]))
        opened.append(os.open(parts[-1], REGULAR, dir_fd=opened[-1]))
        if not stat.S_ISREG(os.fstat(opened[-1]).st_mode):
            raise AdmissionError("Dropbox file is not a regular file: " + path)
        with os.fdopen(opened[-1], "rb", closefd=False) as handle:
            content = handle.read(bound + 1)
    except OSError as error:
        raise AdmissionError("Dropbox file missing, unreadable or behind a symlink: " + path) from error
    finally:
        for descriptor in opened:
            os.close(descriptor)
    if len(content) > bound:
        raise AdmissionError("Dropbox file exceeds the %d byte bound: %s" % (bound, path))
    return content


def sha256_under(root, relative_path, read_roots):
    """Hex sha256 of the live bytes at a permitted path under the sync root: the one hashing helper."""
    return hashlib.sha256(_read_under(root, relative_path, checked_roots(read_roots))).hexdigest()


def governance_reads(values):
    """`(reads, active)` from a profile's values: the required reads that must match live bytes, and ACTIVE's path, whose
    own hash is a moving pointer and is never compared."""
    evidence = values["evidence"]
    active = "/" + evidence["tree"] + "/" + evidence["active"]
    return sorted(set(evidence["required_reads"]) - {active}), active


def verify_read_evidence(record, live_sha256, declared_pack, governance, active):
    """Refuse a record whose governance read hashes or pack digest differ from live Dropbox bytes.

    live_sha256(path) returns the live digest or raises AdmissionError; declared_pack is the
    docs_pack_manifest_sha256 that ACTIVE declares now; `governance` and `active` come from `governance_reads`.
    Every refusal names the paths and the remedy.
    """
    items = [i for i in record.get("dropbox_reads") or [] if isinstance(i, dict)]
    observed = [(re.sub(r"^ns:[0-9]+//", "/", str(i.get("path", ""))), i.get("sha256")) for i in items]
    stale = [path for path in governance if {h for p, h in observed if p == path} != {live_sha256(path)}]
    if record.get("docs_pack_manifest_sha256") != declared_pack:
        stale.append(active + " (docs_pack_manifest_sha256)")
    if stale:
        raise AdmissionError("Dropbox read evidence differs from the live files: "
                             + ", ".join(stale) + "; " + REMEDY)


class LocalDropbox:
    """Read-only adapter mirroring the HTTP client's record() contract locally. `reference` is the profile's compiled
    reference pattern; the path is what follows the reference's first colon."""
    def __init__(self, root, read_roots, reference):
        if not root:
            raise AdmissionError("local Dropbox sync root not configured")
        self.prefixes = checked_roots(read_roots)
        self.reference = reference
        self.root = os.path.abspath(root)
        try:
            mode = os.stat(self.root)
        except OSError as error:
            raise AdmissionPending("local Dropbox sync root unreachable") from error
        if not (stat.S_ISDIR(mode.st_mode) and not mode.st_mode & 0o077 and mode.st_uid == os.getuid()):
            raise AdmissionError("local Dropbox sync root must be an owner-only directory")

    def read_bytes(self, path):
        """Bytes (at most 1 MiB) of a file under a read root; any other path, a missing, irregular or oversize file, and
        a symlinked component raise AdmissionError."""
        return _read_under(self.root, path, self.prefixes)

    def record(self, reference):
        if not self.reference.fullmatch(reference):
            raise AdmissionError("invalid Dropbox record path")
        content = _read_under(self.root, reference.partition(":")[2], self.prefixes, RECORD_BOUND)
        return strict_json(content)
