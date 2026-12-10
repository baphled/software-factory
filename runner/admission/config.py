"""Load private runner configuration; never accept configuration from candidate PRs."""
import os
import re
import stat
from pathlib import Path

from runner.admission.metadata import AdmissionError
from runner.admission.transport import strict_json


def private_file(path):
    """Require an owner-only regular file; do not disclose file contents in errors."""
    file = Path(path)
    try:
        mode = file.stat()
    except FileNotFoundError as error:
        raise AdmissionError('runner configuration/key file missing: ' + str(file)) from error
    if not stat.S_ISREG(mode.st_mode) or mode.st_mode & 0o077 or mode.st_uid != os.getuid():
        raise AdmissionError('runner configuration and key must be owner-only regular files')
    return file.read_bytes()


def private_directory(path):
    """Require an owner-only directory for the local Dropbox sync tree root."""
    file = Path(path)
    try:
        mode = file.stat()
    except FileNotFoundError as error:
        raise AdmissionError('runner dropbox_local_path directory missing: ' + str(file)) from error
    if not stat.S_ISDIR(mode.st_mode) or mode.st_mode & 0o077 or mode.st_uid != os.getuid():
        raise AdmissionError('runner dropbox_local_path must be an owner-only directory')
    return file


def present(value):
    """True when the configuration value is a non-blank string."""
    return isinstance(value, str) and bool(value.strip())


def dropbox_source(value):
    """Select exactly one of the Dropbox API token or local sync tree."""
    token, local = value.get('dropbox_read_token'), value.get('dropbox_local_path')
    if present(token) == present(local):
        raise AdmissionError(
            'exactly one of dropbox_read_token or dropbox_local_path is required')
    if present(local):
        value['dropbox_local_path'] = str(private_directory(local))


def identifier_errors(value, slug):
    """Require positive runner identifiers and the repository the profile names (a config for another is refused)."""
    for name in ('app_id', 'installation_id', 'repository_id'):
        if type(value.get(name)) is not int or value[name] <= 0:
            raise AdmissionError('positive runner identifier required: ' + name)
    if not isinstance(slug, str) or not slug or value.get('repository') != slug:
        raise AdmissionError('runner configuration is for another repository than the profile names')


def bot_login_error(value):
    """The shadow publisher's login, when set, must be an App account `<slug>[bot]`, never a human's."""
    if 'bot_login' in value and not (isinstance(value['bot_login'], str)
                                     and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*\[bot\]', value['bot_login'])):
        raise AdmissionError('bot_login must look like <app-slug>[bot]')


def configuration(path, slug):
    """Validate required credentials/authorities before starting the polling service.

    `slug` is the profile's `repository.slug`; the config is checked against it."""
    from runner.admission.credentials import app_jwt
    from runner.admission.review.signature import decode_hex
    value = strict_json(private_file(path))
    if not isinstance(value, dict):
        raise AdmissionError('runner configuration must be an object')
    for name in ('github_read_token', 'private_key_file'):
        if not present(value.get(name)):
            raise AdmissionError('missing runner configuration: ' + name)
    dropbox_source(value)
    identifier_errors(value, slug)
    bot_login_error(value)
    for name in ('review_public_key', 'execution_public_key'):
        decode_hex(value.get(name), 32, name)
    if value['review_public_key'] == value['execution_public_key']:
        raise AdmissionError('distinct review and execution authorities required')
    value['private_key'] = private_file(value['private_key_file'])
    app_jwt(value['app_id'], value['private_key'], 0)  # validate RSA material, no network
    return value
