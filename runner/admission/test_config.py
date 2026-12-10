"""Private startup configuration must fail before any network or service mutation."""
import json
import tempfile
import unittest
from pathlib import Path

from runner.admission.config import configuration
from runner.admission.metadata import AdmissionError
from runner.admission.test_credentials import private_key, pem

SLUG = 'example/project'
APP_ID = 4242


class Configuration(unittest.TestCase):
    def test_dropbox_token_and_local_path_are_mutually_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key.pem'
            key.write_bytes(pem(private_key()))
            key.chmod(0o600)
            path = root / 'config.json'
            base = {'repository': SLUG, 'repository_id': 1191083392,
                    'app_id': APP_ID, 'installation_id': 181235940,
                    'github_read_token': 'synthetic', 'dropbox_read_token': 'synthetic',
                    'private_key_file': str(key), 'review_public_key': 'a' * 64,
                    'execution_public_key': 'b' * 64}
            path.write_text(json.dumps(dict(base, dropbox_local_path=str(root))))
            path.chmod(0o600)
            with self.assertRaisesRegex(AdmissionError, 'exactly one'):
                configuration(path, SLUG)
            neither = {k: v for k, v in base.items() if k != 'dropbox_read_token'}
            path.write_text(json.dumps(neither))
            with self.assertRaisesRegex(AdmissionError, 'exactly one'):
                configuration(path, SLUG)
            path.write_text(json.dumps({**neither, 'dropbox_local_path': str(root)}))
            self.assertEqual(configuration(path, SLUG)['dropbox_local_path'], str(root))

    def test_dropbox_local_path_requires_private_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key.pem'
            key.write_bytes(pem(private_key()))
            key.chmod(0o600)
            path = root / 'config.json'
            local = root / 'tree'
            local.mkdir()
            (local / 'record.json').write_text('{}')
            value = {'repository': SLUG, 'repository_id': 1191083392,
                     'app_id': APP_ID, 'installation_id': 181235940,
                     'github_read_token': 'synthetic', 'dropbox_local_path': str(local),
                     'private_key_file': str(key), 'review_public_key': 'a' * 64,
                     'execution_public_key': 'b' * 64}
            path.write_text(json.dumps(value))
            path.chmod(0o600)
            with self.assertRaisesRegex(AdmissionError, 'owner-only'):
                configuration(path, SLUG)
            local.chmod(0o700)
            self.assertEqual(configuration(path, SLUG)['dropbox_local_path'], str(local))

    def test_valid_private_configuration_and_missing_unsafe_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key.pem'
            key.write_bytes(pem(private_key()))
            key.chmod(0o600)
            path = root / 'config.json'
            value = {'repository': SLUG, 'repository_id': 1191083392,
                     'app_id': APP_ID, 'installation_id': 181235940,
                     'github_read_token': 'synthetic', 'dropbox_read_token': 'synthetic',
                     'private_key_file': str(key), 'review_public_key': 'a' * 64,
                     'execution_public_key': 'b' * 64}
            path.write_text(json.dumps(value))
            path.chmod(0o600)
            self.assertEqual(configuration(path, SLUG)['repository'], SLUG)
            for changes in ({'github_read_token': ''}, {'app_id': True},
                            {'review_public_key': 'b' * 64}, {'execution_public_key': 'bad'}):
                path.write_text(json.dumps(dict(value, **changes)))
                with self.subTest(changes=changes), self.assertRaises(AdmissionError):
                    configuration(path, SLUG)
            path.chmod(0o644)
            with self.assertRaisesRegex(AdmissionError, 'owner-only'):
                configuration(path, SLUG)
            with self.assertRaisesRegex(AdmissionError, 'missing'):
                configuration(root / 'absent', SLUG)

    def test_a_config_for_another_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key.pem'
            key.write_bytes(pem(private_key()))
            key.chmod(0o600)
            path = root / 'config.json'
            path.write_text(json.dumps({
                'repository': 'example/other', 'repository_id': 1, 'app_id': APP_ID, 'installation_id': 2,
                'github_read_token': 'synthetic', 'dropbox_read_token': 'synthetic', 'private_key_file': str(key),
                'review_public_key': 'a' * 64, 'execution_public_key': 'b' * 64}))
            path.chmod(0o600)
            for slug in (SLUG, '', None):
                with self.subTest(slug=slug), self.assertRaisesRegex(AdmissionError, 'another repository'):
                    configuration(path, slug)


    def test_bot_login_when_set_must_be_a_bot_account(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key.pem'
            key.write_bytes(pem(private_key()))
            key.chmod(0o600)
            path = root / 'config.json'
            base = {'repository': SLUG, 'repository_id': 1, 'app_id': APP_ID, 'installation_id': 2,
                    'github_read_token': 'synthetic', 'dropbox_read_token': 'synthetic', 'private_key_file': str(key),
                    'review_public_key': 'a' * 64, 'execution_public_key': 'b' * 64}
            for login, good in (('example-new[bot]', True), ('a human', False), ('human', False), ('[bot]', False),
                                ('x[bot]x', False), ('', False), (7, False)):
                path.write_text(json.dumps(dict(base, bot_login=login)))
                path.chmod(0o600)
                with self.subTest(login=login):
                    if good:
                        self.assertEqual(configuration(path, SLUG)['bot_login'], login)
                    else:
                        with self.assertRaisesRegex(AdmissionError, 'bot_login'):
                            configuration(path, SLUG)
