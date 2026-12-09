"""Fetch the integration branch's tip of one project over HTTPS into a private bare repository and read it by commit id.

The scan resolves `refs/heads/<branch>` once to a 40-hex commit and everything after reads that commit: never a ref,
never a pull request's head. Every git call runs from a fresh directory with a pinned environment, so the caller's
`GIT_*` variables, the checkout's configuration and any repository above the temporary directory take no part, and
only the `https` transport is allowed (no SSH key, no `file`, no `ext`). Each call has a 120 s limit and there is no
fallback: a failure or a timeout leaves the head `pending` (`fetch_or_pending`), never a decision on stale data.
"""
import base64
import os
import re
import subprocess
import tempfile
from runner.admission.metadata import AdmissionPending

TIMEOUT = 120
PROTOCOLS = 'https'
CONFIG_LIMIT = 128 * 1024
SHA = re.compile(r'[0-9a-f]{40}')
URL = re.compile(r'https://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?/[A-Za-z0-9_./~%+-]+')
BRANCH = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_./-]*')
REGULAR_ENTRIES = ((b'100644', b'blob'), (b'100755', b'blob'))


class TipError(Exception):
    """The trusted tip could not be resolved, fetched or read; callers must fail closed."""


def valid_url(url):
    """An `https://host[:port]/path` URL with no credentials in it and no whitespace, NUL, option or `ext::` form."""
    return isinstance(url, str) and bool(URL.fullmatch(url))


def valid_branch(name):
    """A conservative ref name."""
    return (isinstance(name, str) and bool(BRANCH.fullmatch(name)) and '..' not in name
            and '//' not in name and not name.endswith(('/', '.', '.lock')))


def _checked(url, branch):
    if not valid_url(url) or not valid_branch(branch):
        raise TipError('remote url or integration branch is not valid')
    return url, branch


def pinned_env(ceiling, token=None):
    """The environment of every git call: no inherited `GIT_*` variable or API token, configuration files pinned to
    /dev/null, no prompt, the `https` allow-list, and discovery stopped at `ceiling`, the parent of the fresh cwd.
    The project's read token, when given, travels only as an `http.extraheader` in this environment, never in an
    argument list or a URL."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_') and k not in ('GITHUB_TOKEN', 'GH_TOKEN')}
    env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null', GIT_CONFIG_NOSYSTEM='1',
               GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL=PROTOCOLS, GIT_CEILING_DIRECTORIES=ceiling)
    if token:
        basic = base64.b64encode(b'x-access-token:' + token.encode()).decode()
        env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.extraheader', GIT_CONFIG_VALUE_0='Authorization: Basic ' + basic)
    return env


def git_at(args, cwd, timeout=TIMEOUT, token=None):
    """Run one git call from the fresh directory `cwd` and return stdout; a non-zero exit, a timeout or a missing binary
    raises TipError, never naming the arguments or the token."""
    label = args[0] if not args[0].startswith('-') else args[1]
    try:
        done = subprocess.run(['git', *args], capture_output=True, timeout=timeout, cwd=cwd,
                              env=pinned_env(os.path.dirname(os.path.abspath(cwd)), token))
    except (subprocess.TimeoutExpired, OSError) as error:
        raise TipError('git ' + label + ' failed: ' + type(error).__name__) from None
    if done.returncode:
        raise TipError('git ' + label + ' exited ' + str(done.returncode))
    return done.stdout


def resolve_tip(url, branch, timeout=TIMEOUT, token=None):
    """The one choice of tip: `git ls-remote` for `refs/heads/<branch>` at `url`, which must answer exactly one row for
    that ref with a 40-hex SHA; an unreachable remote, a failed or timed-out call and a malformed answer raise."""
    _checked(url, branch)
    ref = 'refs/heads/' + branch
    with tempfile.TemporaryDirectory(prefix='admission-tip-') as empty:
        out = git_at(['ls-remote', '--', url, ref], empty, timeout, token)
    sha, _, tail = out.partition(b'\t')
    if tail != ref.encode() + b'\n' or not SHA.fullmatch(sha.decode('ascii', 'replace')):
        raise TipError('ls-remote did not answer exactly the requested ref at a full SHA')
    return sha.decode()


def fetch_tip(url, branch, tip, root, timeout=TIMEOUT, token=None):
    """Fetch only `refs/heads/<branch>` at `url` into the private bare repository under `root` and return its path; the
    fetched commit must equal the 40-hex `tip`, so a tip that moved between resolution and fetch raises."""
    _checked(url, branch)
    if not isinstance(tip, str) or not SHA.fullmatch(tip):
        raise TipError('the tip must be a 40-hex commit id')
    bare = os.path.abspath(os.path.join(root, 'tip.git'))
    with tempfile.TemporaryDirectory(dir=os.path.abspath(root)) as empty:
        git_at(['init', '--bare', '--quiet', bare], empty, timeout)
        git_at(['--git-dir=' + bare, 'fetch', '--quiet', '--no-tags', '--', url, 'refs/heads/' + branch], empty, timeout, token)
        fetched = git_at(['--git-dir=' + bare, 'rev-parse', '--verify', 'FETCH_HEAD'], empty, timeout).strip()
    if fetched != tip.encode():
        raise TipError('the fetched commit is not the resolved tip')
    return bare


def fetch_or_pending(url, branch, root, timeout=TIMEOUT, token=None):
    """Resolve the tip once and fetch it: `(tip, bare)`. A remote that is unreachable, slow past `timeout`, answers
    wrongly or moves between the two steps raises `AdmissionPending`, so every head of the project stays pending and
    nothing is decided from an older copy."""
    try:
        tip = resolve_tip(url, branch, timeout, token)
        return tip, fetch_tip(url, branch, tip, root, timeout, token)
    except TipError as error:
        raise AdmissionPending('tip unavailable: ' + str(error)) from None


def tip_blobs(bare, root, tip, paths, timeout=TIMEOUT):
    """Map each path in `paths` to its bytes at the commit `tip`: each must be a regular blob of at most CONFIG_LIMIT
    bytes. `tip` must be a 40-hex commit id, never a ref name; anything else raises before git runs."""
    if not isinstance(tip, str) or not SHA.fullmatch(tip):
        raise TipError('the tip must be a 40-hex commit id')
    blobs = {}
    with tempfile.TemporaryDirectory(dir=os.path.abspath(root)) as empty:  # git runs from here, so root must be absolute
        listing = git_at(['--git-dir=' + bare, 'ls-tree', '-rzl', tip, '--', *paths], empty, timeout)
        for row in filter(None, listing.split(b'\0')):
            attrs, name = row.split(b'\t', 1)
            mode, kind, oid, size = attrs.split()
            if (mode, kind) not in REGULAR_ENTRIES or int(size) > CONFIG_LIMIT:
                raise TipError('tip entry is not a regular bounded blob: ' + name.decode('utf-8', 'replace'))
            blobs[name.decode()] = git_at(['--git-dir=' + bare, 'cat-file', 'blob', oid.decode()], empty, timeout)
    if set(paths) - set(blobs):
        raise TipError('the tip lacks files: ' + ', '.join(sorted(set(paths) - set(blobs))))
    return blobs
