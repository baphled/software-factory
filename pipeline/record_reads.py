"""Read observations, pack digest and attribution for admission records, from the project's profile.

Shared by ship.sh and build_record.py. Every value is computed from bytes read at record time; a missing file
aborts the record instead of writing a placeholder (2026-11-26: the builders previously stamped all four reads with
one constant hash and a zero or code-diff hash as the pack digest).

Nothing here is the tool's own: each function takes the profile's `[evidence]` table (pipeline/profile.py), which
names the evidence root, the project's tree under it, the sealed pack, its manifest, the seal that names the
manifest, the file suffixes the manifest does not list, the reads every record carries, the label of where the
reads came from and the repair hint printed when the pack is not sealed. The record's key for the reads is
`dropbox_reads`: that is the wire format the project's verifier reads, whatever the evidence root is.
"""
import hashlib
import json
import os


def required_reads(evidence):
    """One observation per required read, with the sha256 of the bytes read now and the profile's label for the
    store they came from. A read is a path under the root, written with a leading slash; a missing one aborts."""
    reads = []
    for path in evidence['required_reads']:
        with open(evidence['root'] + path, 'rb') as handle:
            reads.append({'path': path, 'sha256': hashlib.sha256(handle.read()).hexdigest(),
                          'file_id': evidence['read_source']})
    return reads


def _sha256(path):
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def _manifest_rows(manifest):
    """Parse `<sha256>  <path>` rows; comment and blank lines are skipped, a malformed row is a mismatch."""
    rows, bad = {}, []
    with open(manifest, encoding='utf-8') as handle:
        for line in handle.read().splitlines():
            if not line or line.startswith('#'):
                continue
            value, sep, relative = line.partition('  ')
            if not sep or len(value) != 64 or relative in rows:
                bad.append(line[:80])
            else:
                rows[relative] = value
    return rows, bad


def check_pack(evidence):
    """Fail closed unless the pack is exactly the one the seal names; return that digest.

    The seal's digest must equal the sha256 of the manifest; every manifest row must match the current bytes;
    every regular file under the pack except the manifest and the exempt suffixes must have a row. The refusal
    names each problem and ends with the profile's repair hint.
    """
    base = os.path.join(evidence['root'], evidence['tree'])
    pack = os.path.join(base, evidence['pack'])
    manifest_name, exempt = evidence['pack_manifest'], tuple(evidence['pack_exempt'])
    with open(os.path.join(base, evidence['active']), 'rb') as handle:
        declared = json.load(handle)['docs_pack_manifest_sha256']
    manifest = os.path.join(pack, manifest_name)
    problems = []
    actual = _sha256(manifest)
    if actual != declared:
        problems.append('%s digest %s differs from %s %s' % (manifest_name, actual, evidence['active'], declared))
    rows, bad = _manifest_rows(manifest)
    problems += ['malformed or duplicate manifest row: ' + row for row in bad]
    for relative, value in sorted(rows.items()):
        path = os.path.join(pack, relative)
        if not os.path.isfile(path):
            problems.append('removed (listed in manifest): ' + relative)
        elif _sha256(path) != value:
            problems.append('edited (hash differs from manifest): ' + relative)
    for here, _dirs, names in os.walk(pack):
        for name in names:
            path = os.path.join(here, name)
            relative = os.path.relpath(path, pack).replace(os.sep, '/')
            if (os.path.isfile(path) and relative != manifest_name and not name.endswith(exempt)
                    and relative not in rows):
                problems.append('added (not in manifest): ' + relative)
    if problems:
        raise SystemExit('DOCS PACK NOT SEALED:\n  ' + '\n  '.join(problems) + '\n' + evidence['repair_hint'])
    return declared


def pack_digest(evidence):
    """The pack digest, returned only after the pack is checked against its seal."""
    return check_pack(evidence)


def attribution(source):
    """Observable identity only: Pi when its session file is set; the role is never asserted by this tool."""
    record = {'agent': 'Pi session (role unverified)', 'provider': 'unverified', 'model': 'unverified',
              'harness': 'unverified', 'source': source}
    if os.environ.get('PI_SESSION_FILE'):
        record['harness'] = 'pi (PI_SESSION_FILE set)'
    if os.environ.get('PI_SESSION_ID'):
        record['session_id'] = os.environ['PI_SESSION_ID']
    return record
