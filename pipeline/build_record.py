"""Build the admission record for one committed candidate from its diff-tree."""
import hashlib
import json
import os
import subprocess as sp
import sys

repo, head, base, meta_ref, attempts_dir, source, map_out = sys.argv[1:8]

raw = sp.check_output(['git', '-C', repo, 'diff-tree', '--no-commit-id', '-r', '--raw', '-z', '--no-renames', head])
entries = raw.split(b'\0')
manifest = {}
for i in range(0, len(entries) - 1, 2):
    parts = entries[i].decode().split()
    path = entries[i + 1].decode()
    if len(parts) < 5:
        continue
    if parts[4][0] == 'D':  # an attested deletion: exactly this entry, no blob
        manifest[path] = {'deleted': True}
        continue
    data = sp.check_output(['git', '-C', repo, 'cat-file', 'blob', parts[3]])
    manifest[path] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_reads  # noqa: E402

# The binding rule (scripts/reconcile_gate._bound): the trailer's admission record must carry the packet id,
# the packet and approval references and the packet digest, so the gate can bind the candidate to its packet.
packet_path = os.path.join(attempts_dir, 'packet.json')
binding = {}
if os.path.exists(packet_path):
    packet_raw = open(packet_path, 'rb').read()
    binding = {
        'packet_id': json.loads(packet_raw)['packet_id'],
        'packet_ref': f'dropbox:/FlowState/Metadata/attempts/{os.path.basename(attempts_dir)}/packet.json',
        'approval_ref': f'dropbox:/FlowState/Metadata/attempts/{os.path.basename(attempts_dir)}/plan-approval.json',
        'packet_sha256': hashlib.sha256(packet_raw).hexdigest(),
    }

record = {
    'record_type': 'flowstate-project-metadata-v1',
    'metadata_ref': meta_ref,
    'base_sha': base,
    'docs_pack_manifest_sha256': record_reads.pack_digest(),
    'attribution': record_reads.attribution(source),
    'dropbox_reads': record_reads.dropbox_reads(),
    'local_candidate': {'patch_path': f'commit {head[:8]}', 'paths': manifest},
}
record.update(binding)

os.makedirs(attempts_dir, exist_ok=True)
with open(os.path.join(attempts_dir, 'admission.json'), 'w') as f:
    json.dump(record, f, indent=2, sort_keys=True)
with open(map_out, 'w') as f:
    json.dump({meta_ref: record}, f, indent=2, sort_keys=True)
print(f'record: head={head[:12]} base={base[:12]} files={len(manifest)}')
