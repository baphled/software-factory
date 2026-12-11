"""workmodel.py run as the plan-approval signer runs it: `-I -B`, an environment of PATH and LC_ALL alone, the checkout
as working directory, the record on stdin. The records are built from this checkout's own factory.toml, so they follow
its reference prefix and record types."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

from runner.admission.reconcile.disposition import TOPICS
from runner.admission.review.signature import canonical_payload

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SCRIPT = os.path.join('runner', 'admission', 'reconcile', 'workmodel.py')
HAVE_CRYPTO = importlib.util.find_spec('cryptography') is not None
if HAVE_CRYPTO:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
with open(os.path.join(ROOT, 'factory.toml'), 'rb') as _handle:
    VALUES = tomllib.load(_handle)
PREFIX = VALUES['evidence']['ref_prefix'].rstrip('/')
PLAN_REF = '%s/%s/PLAN-SF-001-r1-fixture.md' % (PREFIX, VALUES['evidence']['plans'].strip('/'))
ATTEMPT = '%s/%s/2026-12-11-fixture/' % (PREFIX, VALUES['evidence']['attempts'].strip('/'))
PLAN = ('---\nid: PLAN-SF-001\n---\n\n## 9. Packets\n\n### WM2 \u2014 Second\n\n### WM1 \u2014 First\n\n'
        '## 10. Verification\n').encode()
IDS = ['PLAN-SF-001', 'PLAN-SF-001/WM1', 'PLAN-SF-001/WM2']
SESSION, REVIEWER = '01a217ce-07d3-738b-9863-28a360afef28', '01a21a01-9dc3-7036-8939-65f53321682d'
STATEMENT = 'This packet touches nothing in this area, so there is no behaviour or record for the topic to constrain.'
PACKET = {
    'record_type': VALUES['records']['packet_type'], 'packet_id': 'PLAN-SF-001/WM1', 'title': 'The commands',
    'plan_ref': PLAN_REF, 'plan_sha256': hashlib.sha256(PLAN).hexdigest(), 'author_session': SESSION,
    'allowed_paths': ['runner/admission/reconcile/workmodel.py'], 'protected_paths': [], 'deliverables_new': [],
    'watched': [], 'dependencies': [],
    'release_disposition': {topic: {'status': 'not-applicable', 'statement': STATEMENT} for topic in TOPICS},
}
APPROVAL = {
    'record_type': VALUES['records']['plan_approval_type'], 'packet_id': 'PLAN-SF-001/WM1',
    'packet_ref': ATTEMPT + 'packet.json', 'packet_sha256': 'cd' * 32, 'plan_ref': PLAN_REF,
    'plan_sha256': hashlib.sha256(PLAN).hexdigest(),
    'reviewer': {'actor': 'QA-Engineer', 'session': REVIEWER, 'evidence': 'persisted session read-back'},
    'author_session': SESSION, 'protected_paths_approved': [], 'verdict': 'ACCEPT', 'findings': [],
    'approved_at': '2026-12-11T10:00:00Z', 'delivered_commit': '',
}


def run(*argv, stdin=b'', root=ROOT):
    """The script as the signer runs it; (exit code, stdout, last stderr line)."""
    done = subprocess.run([sys.executable, '-I', '-B', os.path.join(root, SCRIPT), *argv], input=stdin,
                          capture_output=True, cwd=root, env={'PATH': os.environ.get('PATH', ''), 'LC_ALL': 'C.UTF-8'})
    lines = done.stderr.decode().strip().splitlines()
    return done.returncode, done.stdout.decode(), lines[-1] if lines else ''


def signed(record, key):
    """The record with an Ed25519 attestation over the profile's signature domain, as the signer issues it."""
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    payload = canonical_payload(record, VALUES['records']['signature_domain'])
    attestation = {'algorithm': 'Ed25519', 'key_id': hashlib.sha256(public).hexdigest(), 'signature': key.sign(payload).hex()}
    return json.dumps(dict(record, attestation=attestation)).encode(), public.hex()


class Ids(unittest.TestCase):
    def test_the_ids_are_the_plan_id_and_its_items_sorted(self):
        self.assertEqual(run('ids', stdin=PLAN), (0, json.dumps({'packet_ids': IDS}), ''))

    def test_an_item_given_twice_is_refused_naming_it(self):
        plan = PLAN.replace(b'### WM2', b'### WM1')
        self.assertEqual(run('ids', stdin=plan)[0::2], (1, 'workmodel: the plan lists an item twice: PLAN-SF-001/WM1'))

    def test_a_plan_with_no_packet_section_is_refused(self):
        self.assertEqual(run('ids', stdin=b'---\nid: PLAN-SF-001\n---\n')[0], 1)

    def test_the_script_imports_from_its_own_checkout_whatever_the_working_folder(self):
        done = subprocess.run([sys.executable, '-I', '-B', os.path.join(ROOT, SCRIPT), 'ids'], input=PLAN,
                              capture_output=True, cwd=tempfile.gettempdir(), env={'PATH': os.environ.get('PATH', '')})
        self.assertEqual(json.loads(done.stdout), {'packet_ids': IDS})


class Load(unittest.TestCase):
    def test_a_valid_packet_is_returned_whole(self):
        code, out, _ = run('load', json.dumps(IDS), stdin=json.dumps(PACKET).encode())
        self.assertEqual((code, json.loads(out)), (0, {'packet': PACKET}))

    def test_a_packet_with_an_extra_key_is_refused_with_the_records_reason(self):
        code, out, err = run('load', json.dumps(IDS), stdin=json.dumps(dict(PACKET, extra=1)).encode())
        self.assertEqual((code, out, err.startswith('workmodel: ') and 'extra' in err), (1, '', True))

    def test_an_ids_argument_that_is_not_a_list_is_refused(self):
        self.assertEqual(run('load', '{"a": "b"}', stdin=json.dumps(PACKET).encode())[0::2],
                         (1, 'workmodel: the ids argument is not a JSON list of strings'))

    def test_a_packet_outside_the_ids_is_refused(self):
        self.assertEqual(run('load', json.dumps(IDS[:1]), stdin=json.dumps(PACKET).encode())[0], 1)


@unittest.skipUnless(HAVE_CRYPTO, 'the cryptography package is not installed (the signer\'s venv has it)')
class Check(unittest.TestCase):
    def test_a_receipt_signed_by_the_key_returns_its_key_id(self):
        key = Ed25519PrivateKey.generate()
        raw, public = signed(APPROVAL, key)
        code, out, _ = run('check', json.dumps(IDS), public, stdin=raw)
        self.assertEqual((code, json.loads(out)), (0, {'key_id': json.loads(raw)['attestation']['key_id']}))

    def test_a_receipt_signed_by_another_key_is_refused(self):
        raw, _ = signed(APPROVAL, Ed25519PrivateKey.generate())
        _, other = signed(APPROVAL, Ed25519PrivateKey.generate())
        self.assertEqual(run('check', json.dumps(IDS), other, stdin=raw)[0], 1)


class Usage(unittest.TestCase):
    def test_an_unknown_verb_is_a_usage_error_with_nothing_on_stdout(self):
        self.assertEqual(run('sign')[:2], (2, ''))

    def test_a_profile_with_no_policy_is_refused(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        shutil.copytree(os.path.join(ROOT, 'runner'), os.path.join(root, 'runner'))
        with open(os.path.join(root, 'factory.toml'), 'w') as handle:
            handle.write('[admission]\npolicy = ""\n')
        self.assertEqual(run('ids', stdin=PLAN, root=root)[0::2],
                         (1, 'workmodel: the profile names no [admission] policy, so no plan layout'))


if __name__ == '__main__':
    unittest.main()
