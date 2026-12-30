"""Build the admission record for one candidate from its diff-tree, or the pending one the commit step finds.

    build_record.py WORKTREE HEAD BASE META_REF ATTEMPTS_DIR SOURCE MAP_OUT
    build_record.py --pending WORKTREE BASE META_REF ATTEMPTS_DIR SOURCE

The record is written to ATTEMPTS_DIR/<records.admission_file> and, for a committed candidate, the map
{META_REF: record} to MAP_OUT. The pending form is written before the commit, so the commit step finds a record
to reference: the same identity, evidence and attribution, with no paths and no packet binding; the committed
candidate's record then replaces it, unless the attempt holds a delivery note naming a merge commit, or one that
cannot be read: then exit 3, nothing written (a merged delivery's admission record is never rewritten).

The project's identity is its profile (pipeline/profile.py), read from the reviewed commit of the worktree's
repository, never from a worktree copy: the record type, the reference prefix, the packet and approval file names
and every evidence path and label come from it. A project with no profile, or one whose pack is not sealed, gets
no record (exit 4, or the pack's own refusal).

The binding rule of the project's gate: when the attempt holds a packet record, the admission record carries the
packet id, the packet and approval references and the packet digest, so the gate can bind the candidate to its
packet. A reference is the profile's ref_prefix, its attempts folder, the attempt's name and the file's name.
"""
import hashlib
import json
import os
import subprocess as sp
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import record_reads  # noqa: E402

USAGE = ('usage: build_record.py WORKTREE HEAD BASE META_REF ATTEMPTS_DIR SOURCE MAP_OUT\n'
         '       build_record.py --pending WORKTREE BASE META_REF ATTEMPTS_DIR SOURCE')
REFUSED = profile.REFUSED  # the loader's exit for every refusal
MERGED = 3  # the attempt holds a merged delivery's note: nothing is written
PENDING = {'patch_path': 'pending', 'paths': {}}


def paths(repo, head):
    """path -> {sha256, bytes} for every blob the candidate changed, or {deleted: True} for an attested deletion:
    exactly that entry, no blob."""
    raw = sp.check_output(['git', '-C', repo, 'diff-tree', '--no-commit-id', '-r', '--raw', '-z', '--no-renames',
                           head])
    entries = raw.split(b'\0')
    manifest = {}
    for i in range(0, len(entries) - 1, 2):
        parts = entries[i].decode().split()
        path = entries[i + 1].decode()
        if len(parts) < 5:
            continue
        if parts[4][0] == 'D':
            manifest[path] = {'deleted': True}
            continue
        data = sp.check_output(['git', '-C', repo, 'cat-file', 'blob', parts[3]])
        manifest[path] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
    return manifest


def binding(attempts_dir, values):
    """The packet binding the record carries when the attempt holds a packet record; none otherwise."""
    records, evidence = values['records'], values['evidence']
    packet_path = os.path.join(attempts_dir, records['packet_file'])
    if not os.path.exists(packet_path):
        return {}
    with open(packet_path, 'rb') as handle:
        packet_raw = handle.read()
    attempt = os.path.basename(os.path.normpath(attempts_dir))  # a trailing slash changes nothing
    prefix = '%s/%s/%s' % (evidence['ref_prefix'], evidence['attempts'], attempt)
    return {
        'packet_id': json.loads(packet_raw)['packet_id'],
        'packet_ref': prefix + '/' + records['packet_file'],
        'approval_ref': prefix + '/' + records['plan_approval_file'],
        'packet_sha256': hashlib.sha256(packet_raw).hexdigest(),
    }


def record(repo, head, base, meta_ref, attempts_dir, source, values):
    """The admission record of one candidate: the profile's identity, the evidence read now, the candidate's paths
    and its packet binding."""
    built = identity(base, meta_ref, source, values)
    built['local_candidate'] = {'patch_path': 'commit %s' % head[:8], 'paths': paths(repo, head)}
    built.update(binding(attempts_dir, values))
    return built


def identity(base, meta_ref, source, values):
    """What every record of the candidate carries, pending or committed: the type, the references, the pack's
    digest, the attribution and the reads observed now."""
    return {
        'record_type': values['records']['project_metadata_type'],
        'metadata_ref': meta_ref,
        'base_sha': base,
        'docs_pack_manifest_sha256': record_reads.pack_digest(values['evidence']),
        'attribution': record_reads.attribution(source),
        'dropbox_reads': record_reads.required_reads(values['evidence']),
        'local_candidate': dict(PENDING),
    }


def merged(attempts_dir, values):
    """Why the attempt's delivery note forbids a rewrite, or None: no note, or the empty one, allows it. Only a
    regular file is opened, and its text is parsed, never run."""
    path = os.path.join(attempts_dir, values['records']['delivery_file'])
    if not os.path.lexists(path):
        return None
    unreadable = '%s cannot be read as a delivery note' % path
    if not os.path.isfile(path):
        return unreadable
    try:
        with open(path, encoding='utf-8') as handle:
            commit = json.load(handle)['commit']
    except (OSError, ValueError, TypeError, KeyError):
        return unreadable
    if not isinstance(commit, str):
        return unreadable
    return '%s names the merge commit %s' % (path, commit) if commit else None


def write(built, attempts_dir, values):
    os.makedirs(attempts_dir, exist_ok=True)
    with open(os.path.join(attempts_dir, values['records']['admission_file']), 'w') as handle:
        json.dump(built, handle, indent=2, sort_keys=True)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    pending = bool(argv) and argv[0] == '--pending'
    rest = argv[1:] if pending else argv
    if len(rest) != (5 if pending else 7):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        loaded = profile.load(rest[0])
    except (profile.Refusal, OSError) as error:
        print('build_record: %s' % error, file=sys.stderr)
        return REFUSED
    reason = merged(rest[3] if pending else rest[4], loaded.values)
    if reason:
        print("build_record: %s: a merged delivery's admission record is never rewritten; nothing written" % reason,
              file=sys.stderr)
        return MERGED
    if pending:
        _worktree, base, meta_ref, attempts_dir, source = rest
        built = identity(base, meta_ref, source, loaded.values)
        write(built, attempts_dir, loaded.values)
        print('pending record: base=%s' % base[:12])
        return 0
    repo, head, base, meta_ref, attempts_dir, source, map_out = rest
    built = record(repo, head, base, meta_ref, attempts_dir, source, loaded.values)
    write(built, attempts_dir, loaded.values)
    with open(map_out, 'w') as handle:
        json.dump({meta_ref: built}, handle, indent=2, sort_keys=True)
    print('record: head=%s base=%s files=%d' % (head[:12], base[:12], len(built['local_candidate']['paths'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
