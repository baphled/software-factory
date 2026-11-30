"""Real Dropbox read observations, pack digest and attribution for admission records.

Shared by ship.sh and build_record.py. Every value is computed from bytes read at record time;
a missing file aborts the record instead of writing a placeholder (2026-11-26: the builders
previously stamped all four reads with one constant hash and a zero or code-diff hash as the
pack digest).
"""
import hashlib
import json
import os

DROPBOX = os.path.expanduser('~/Dropbox')
REQUIRED = ['/FlowState/Dev/00-AGENT-READ-FIRST.md', '/FlowState/Dev/AGENTS.md',
            '/FlowState/Dev/governance/OWNER-DECISIONS-AND-OPEN-QUESTIONS.md', '/FlowState/Metadata/ACTIVE.json']


def dropbox_reads():
    """One observation per required source with the sha256 of the bytes read now."""
    reads = []
    for path in REQUIRED:
        with open(DROPBOX + path, 'rb') as handle:
            reads.append({'path': path, 'sha256': hashlib.sha256(handle.read()).hexdigest(),
                          'file_id': 'local-sync:dropbox-desktop'})
    return reads


PACK_REPAIR = 'repair the pack under /FlowState/Dev/governance/CHANGE-LEDGER.md (backup, ledger row, validate, reseal, update ACTIVE)'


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


def check_pack(root=None):
    """Fail closed unless the Dev pack is exactly the one ACTIVE.json seals; return that digest.

    ACTIVE's digest must equal the sha256 of SHA256SUMS.txt; every manifest row must match the current
    bytes; every regular file under Dev except SHA256SUMS.txt and *.paper must have a row.
    """
    base = (root or DROPBOX) + '/FlowState'
    dev = base + '/Dev'
    with open(base + '/Metadata/ACTIVE.json', 'rb') as handle:
        declared = json.load(handle)['docs_pack_manifest_sha256']
    manifest = dev + '/SHA256SUMS.txt'
    problems = []
    actual = _sha256(manifest)
    if actual != declared:
        problems.append('SHA256SUMS.txt digest %s differs from ACTIVE.json %s' % (actual, declared))
    rows, bad = _manifest_rows(manifest)
    problems += ['malformed or duplicate manifest row: ' + row for row in bad]
    for relative, value in sorted(rows.items()):
        path = os.path.join(dev, relative)
        if not os.path.isfile(path):
            problems.append('removed (listed in manifest): ' + relative)
        elif _sha256(path) != value:
            problems.append('edited (hash differs from manifest): ' + relative)
    for here, _dirs, names in os.walk(dev):
        for name in names:
            path = os.path.join(here, name)
            relative = os.path.relpath(path, dev).replace(os.sep, '/')
            if (os.path.isfile(path) and relative != 'SHA256SUMS.txt' and not name.endswith('.paper')
                    and relative not in rows):
                problems.append('added (not in manifest): ' + relative)
    if problems:
        raise SystemExit('DOCS PACK NOT SEALED:\n  ' + '\n  '.join(problems) + '\n' + PACK_REPAIR)
    return declared


def pack_digest():
    """The documentation pack digest, returned only after the pack is checked against its seal."""
    return check_pack()


def attribution(source):
    """Observable identity only: Pi when its session file is set; the role is never asserted by this tool."""
    record = {'agent': 'Pi session (role unverified)', 'provider': 'unverified', 'model': 'unverified',
              'harness': 'unverified', 'source': source}
    if os.environ.get('PI_SESSION_FILE'):
        record['harness'] = 'pi (PI_SESSION_FILE set)'
    if os.environ.get('PI_SESSION_ID'):
        record['session_id'] = os.environ['PI_SESSION_ID']
    return record
