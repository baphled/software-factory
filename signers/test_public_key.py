"""`attest.py public-key` prints the plan-approval public key and nothing else.

It exists so the owner (or an agent barred from the keys folder) can read the one value the admission policy needs
(`plan_approval_public_key`) without opening a key file. It derives the public half in-process from the dedicated key,
through the same `approval_key()` checks the signer uses (present, owner-only, not the review or execution key), and
prints 64 hex digits and a newline: never a path, never any part of the private key. This spec needs no project home:
the key paths are patched onto a temporary folder and `attest` is stubbed with two other key paths.
"""
import contextlib
import io
import os
import re
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# `plan_approval` loads the project's home and profile when it is imported, and the key code needs `cryptography`:
# where either is missing (CI's bare interpreter has neither) the specs are skipped, as the repo's other key specs are.
try:
    import plan_approval as pa  # noqa: E402
    from cryptography.hazmat.primitives import serialization  # noqa: E402,F401  (imported once, before any test)
    SKIP = ''
except (ModuleNotFoundError, SystemExit) as error:
    pa, SKIP = None, 'needs the cryptography package and a project home (%s)' % type(error).__name__


@unittest.skipIf(SKIP, SKIP)
class PublicKeyTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.folder, True)
        self.keys = os.path.join(self.folder, 'keys')
        os.mkdir(self.keys, 0o700)
        self.pem, self.pub = os.path.join(self.keys, 'plan-approval.pem'), os.path.join(self.keys, 'plan-approval.pub.hex')
        self.review, self.execution = os.path.join(self.keys, 'review.pem'), os.path.join(self.keys, 'execution.pem')
        stub = types.SimpleNamespace(REVIEW_KEY=self.review, EXECUTION_KEY=self.execution)
        for patch in (mock.patch.object(pa, 'APPROVAL_KEY', self.pem), mock.patch.object(pa, 'PUBLIC_KEY_HEX', self.pub)):
            patch.start()
            self.addCleanup(patch.stop)
        # Only the one name is stubbed: a snapshot of all of sys.modules would also drop the cryptography modules a
        # test imports, and the next test would re-import classes that no longer match the compiled ones.
        had = sys.modules.get('attest')
        sys.modules['attest'] = stub
        self.addCleanup(lambda: sys.modules.__setitem__('attest', had) if had is not None else sys.modules.pop('attest', None))

    def run_command(self):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = pa.cmd_public_key(types.SimpleNamespace())
            except SystemExit as stop:
                code = stop.code if isinstance(stop.code, int) else 1
                print(stop.code, file=err)
        return code, out.getvalue(), err.getvalue()

    def test_it_prints_the_64_hex_digits_the_key_pair_was_made_with_and_nothing_else(self):
        with contextlib.redirect_stdout(io.StringIO()):
            pa.generate_key(self.pem, self.pub)
        with open(self.pub, encoding='ascii') as handle:
            written = handle.read().strip()
        code, out, err = self.run_command()
        self.assertEqual((code, out, err), (0, written + '\n', ''))
        self.assertRegex(out, r'\A[0-9a-f]{64}\n\Z')

    def test_no_part_of_the_private_key_reaches_the_output(self):
        with contextlib.redirect_stdout(io.StringIO()):
            pa.generate_key(self.pem, self.pub)
        with open(self.pem, encoding='ascii') as handle:
            body = ''.join(handle.read().split('-----')[2].split())
        _, out, err = self.run_command()
        self.assertEqual([chunk for chunk in (body[i:i + 16] for i in range(0, len(body), 16)) if chunk in out + err], [])

    def test_the_value_is_derived_from_the_key_not_read_from_a_possibly_stale_hex_file(self):
        with contextlib.redirect_stdout(io.StringIO()):
            pa.generate_key(self.pem, self.pub)
        with open(self.pub, 'w', encoding='ascii') as handle:
            handle.write('f' * 64)
        with open(self.pem, 'rb') as handle:
            self.assertEqual(self.run_command()[1].strip(), pa.public_key_hex(self.pem))
        self.assertNotEqual(self.run_command()[1].strip(), 'f' * 64)

    def test_a_missing_key_is_refused_naming_keygen_and_none_is_made(self):
        code, out, err = self.run_command()
        self.assertEqual((code, out), (1, ''))
        self.assertIn('attest.py keygen', err)
        self.assertEqual(os.path.exists(self.pem), False)

    def test_a_key_others_can_read_is_refused_and_prints_nothing(self):
        with contextlib.redirect_stdout(io.StringIO()):
            pa.generate_key(self.pem, self.pub)
        os.chmod(self.pem, 0o644)
        code, out, err = self.run_command()
        self.assertEqual((code, out), (1, ''))
        self.assertIn('owner only', err)
        self.assertEqual(stat.S_IMODE(os.stat(self.pem).st_mode), 0o644)  # untouched

    def test_the_review_key_standing_in_as_the_approval_key_is_refused(self):
        with contextlib.redirect_stdout(io.StringIO()):
            pa.generate_key(self.pem, self.pub)
        with open(self.pem, 'rb') as handle, open(self.review, 'wb') as copy:
            copy.write(handle.read())
        os.chmod(self.review, 0o600)
        code, out, err = self.run_command()
        self.assertEqual((code, out), (1, ''))
        self.assertIn('dedicated key', err)

    def test_the_subcommand_is_registered_in_attest(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'attest.py'), encoding='utf-8') as handle:
            text = handle.read()
        self.assertRegex(text, r'add_parser\("public-key"\)')


if __name__ == '__main__':
    unittest.main()
