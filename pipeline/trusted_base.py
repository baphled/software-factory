#!/usr/bin/env python3
"""trusted_base.py: a gate's checker, copied from a commit the change under review cannot touch (gates.py uses it).

A gate with `trusted = [paths]` and `trusted_from = "base" | "tip"` runs from a private copy of those paths taken
from one commit: `base` is the commit id in $FACTORY_BASE_SHA (--base), which must be a 40-hex commit and an ancestor
of HEAD; `tip` is refs/remotes/<remote>/<integration branch>, resolved here, never fetched. Why a copy: a change must
not be able to rewrite the checker that judges it.

How the copy is made, and why: `git ls-tree -rzl --full-tree` lists the paths at the commit, then each blob is read
with `git cat-file blob`. `git archive` is not used: it applies .gitattributes (export-subst rewrites a file's
bytes, export-ignore drops it) and $GIT_DIR/info/attributes, and no option turns that off for a tree; a blob read
applies no attribute, filter or end-of-line rule, so the copy is the committed bytes. Every git call has
GIT_NO_REPLACE_OBJECTS=1 and none inherits a GIT_* variable, so a refs/replace entry changes neither the ancestry
check nor a byte of the copy. A path must be a plain relative one (no `..`, no `.git`, no glob or pathspec magic;
git gets --literal-pathspecs too); every entry found must be one of the paths or under one; each must be a regular
file (mode 100644 or 100755: no symlink, no gitlink); at most MAX_FILES files of at most MAX_FILE bytes, MAX_TOTAL in
all. Files are made new (O_EXCL, O_NOFOLLOW) in a folder only the user can enter (0700) that mkdtemp made; nothing is
ever written outside it. A path the commit lacks, or any other failure, raises Refused: the caller stops and
never falls back to the working tree.

The gate then runs with that folder as its working directory and the environment of the caller minus every GIT_*,
PYTHONPATH and PYTHONHOME, plus GIT_DIR (the change's repository, so the checker reads the change's objects),
GIT_WORK_TREE (the copy), GIT_NO_REPLACE_OBJECTS=1 and FACTORY_CANDIDATE (the change's worktree). The folder is
removed on every exit: a pass, a failure, a refusal, an exception, SIGTERM, SIGINT and SIGHUP (not SIGKILL).
Standard library and git only.
"""
import contextlib
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile

COMMIT_ID = re.compile(r'[0-9a-f]{40}')
REGULAR = {b'100644': 0o600, b'100755': 0o700}
MAX_FILES, MAX_FILE, MAX_TOTAL = 1000, 4 << 20, 32 << 20
SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


class Refused(Exception):
    """The trusted copy cannot be made or trusted; the gate must not run."""


def safe_path(path):
    """A relative path of plain names: the form gates.py and profile.py both accept."""
    parts = path.split('/') if isinstance(path, str) else ()
    return bool(parts) and not (path.startswith('-') or any(
        part in ('', '.', '..') or part.lower() == '.git' or part.startswith(':')
        or re.search(r'[\x00-\x1f\x7f*?\[\]\\]', part) for part in parts))


def clean_env():
    """The caller's environment with nothing that redirects git or python's imports."""
    return {key: value for key, value in os.environ.items()
            if not key.startswith('GIT_') and key not in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONSAFEPATH')}


def git(worktree, *args):
    """(status, stdout) of one git call in the candidate's repository: replace refs off, nothing inherited, and
    paths literal. --full-tree is the caller's, for ls-tree."""
    env = dict(clean_env(), GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0')
    try:
        done = subprocess.run(['git', '--literal-pathspecs', '-C', worktree, *args], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, check=False)
    except OSError as error:
        raise Refused('cannot run git: %s' % (error.strerror or error)) from None
    return done.returncode, done.stdout


def commit_of(worktree, spec, what):
    """The 40-hex id `spec` names, which must be a commit (a tag object or a tree is not)."""
    status, out = git(worktree, 'rev-parse', '--verify', '--quiet', spec + '^{commit}')
    found = out.decode('ascii', 'replace').strip()
    if status or not COMMIT_ID.fullmatch(found):
        raise Refused('%s is not a commit of this repository' % what)
    return found


def resolve(worktree, origin, bound):
    """The commit id to copy from: for `base`, $FACTORY_BASE_SHA, a 40-hex commit and an ancestor of HEAD; for
    `tip`, the remote ref of the integration branch. Raises Refused for anything else."""
    if origin == 'base':
        base = bound.get('BASE_SHA')
        if base is None:
            raise Refused('trusted_from = "base" needs --base (or --var BASE_SHA=<commit>)')
        if not COMMIT_ID.fullmatch(base):
            raise Refused('base %r is not a 40-hex commit id' % base)
        found = commit_of(worktree, base, 'base ' + base)
        if found != base:
            raise Refused('base %s is not a commit id' % base)
        status, _out = git(worktree, 'merge-base', '--is-ancestor', base, 'HEAD')
        if status:
            raise Refused('base %s is not an ancestor of HEAD' % base)
        return base
    if origin == 'tip':
        remote, branch = bound.get('REMOTE'), bound.get('INTEGRATION_BRANCH')
        if not (remote and branch):
            raise Refused('trusted_from = "tip" needs repository.remote and repository.integration_branch')
        ref = 'refs/remotes/%s/%s' % (remote, branch)
        return commit_of(worktree, ref, 'the tip %s' % ref)
    raise Refused('trusted_from is %r: expected base or tip' % (origin,))


def entries(worktree, commit, paths):
    """{path: (mode bits, blob id, size)} of every file at the commit under `paths`, each refusal naming the path."""
    if not (isinstance(paths, list) and paths and all(safe_path(path) for path in paths)):
        raise Refused('trusted is not a non-empty list of plain relative paths')
    status, out = git(worktree, 'ls-tree', '-rzl', '--full-tree', commit, '--', *paths)
    if status:
        raise Refused('cannot list %s at %s' % (', '.join(paths), commit))
    found, total = {}, 0
    for row in filter(None, out.split(b'\0')):
        head, tab, raw = row.partition(b'\t')
        fields = head.split()
        try:
            name = raw.decode('utf-8')
        except UnicodeDecodeError:
            raise Refused('a trusted path is not UTF-8: %r' % raw[:80]) from None
        if not tab or len(fields) != 4 or not safe_path(name):
            raise Refused('an unexpected entry in the trusted tree: %r' % name[:80])
        mode, kind, oid, size = fields
        if mode not in REGULAR or kind != b'blob':
            raise Refused('%s is not a regular file at %s (mode %s): symlinks and submodules are refused' % (
                name, commit[:12], mode.decode('ascii', 'replace')))
        if not any(name == path or name.startswith(path + '/') for path in paths):
            raise Refused('git listed %s, which is not under a trusted path' % name)
        size = int(size)
        if size > MAX_FILE:
            raise Refused('%s is %d bytes: over the size bound of %d' % (name, size, MAX_FILE))
        total += size if name not in found else 0
        found[name] = (REGULAR[mode], oid.decode('ascii'), size)
        if len(found) > MAX_FILES or total > MAX_TOTAL:
            raise Refused('the trusted paths hold over %d files or %d bytes' % (MAX_FILES, MAX_TOTAL))
    for path in paths:
        if not any(name == path or name.startswith(path + '/') for name in found):
            raise Refused('trusted path %s is not in %s' % (path, commit))
    return found


def write(dest, name, mode, data):
    """One new regular file under dest: made with O_EXCL and O_NOFOLLOW, in folders made here (0700)."""
    parent = os.path.join(dest, *name.split('/')[:-1])
    os.makedirs(parent, mode=0o700, exist_ok=True)
    root, real = os.path.realpath(dest), os.path.realpath(parent)
    if real != root and not real.startswith(root + os.sep):
        raise Refused('%s would be written outside the trusted folder' % name)
    descriptor = os.open(os.path.join(dest, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(descriptor, 'wb') as handle:
        os.fchmod(handle.fileno(), mode)
        handle.write(data)


def materialise(worktree, commit, paths, dest):
    """Write every file under `paths` at `commit` into dest, or raise Refused (what was written stays for the caller
    to remove)."""
    for name, (mode, oid, size) in entries(worktree, commit, paths).items():
        status, data = git(worktree, 'cat-file', 'blob', oid)
        if status or len(data) != size:
            raise Refused('cannot read %s (%s)' % (name, oid))
        try:
            write(dest, name, mode, data)
        except OSError as error:
            raise Refused('cannot write %s: %s' % (name, error.strerror or error)) from None


def remove(path):
    """Delete the folder whatever the checker did to it (a mode of 000 on a folder it made, say); links not followed."""
    for here, folders, _files in os.walk(path):
        for folder in folders:
            full = os.path.join(here, folder)
            if not os.path.islink(full):
                with contextlib.suppress(OSError):
                    os.chmod(full, 0o700)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)
    shutil.rmtree(path)


def terminate(number, _frame):
    raise SystemExit(128 + number)


@contextlib.contextmanager
def handlers():
    """SIGTERM, SIGINT and SIGHUP end the run by an exception, so the `finally` that removes the folder runs."""
    before = {}
    try:
        for number in SIGNALS:
            before[number] = signal.signal(number, terminate)
    except ValueError:  # not the main thread: the default (SIGINT raises) stays
        before = {}
    try:
        yield
    finally:
        for number, old in before.items():
            signal.signal(number, old)


@contextlib.contextmanager
def copy(worktree, commit, paths):
    """Yield the folder holding the copy; it is gone when the block ends, however it ends."""
    with handlers():
        dest = tempfile.mkdtemp(prefix='factory-trusted-')
        try:
            if stat.S_IMODE(os.stat(dest).st_mode) != 0o700 or os.stat(dest).st_uid != os.getuid():
                raise Refused('%s is not a private folder' % dest)
            materialise(worktree, commit, paths, dest)
            yield dest
        finally:
            remove(dest)


def environment(worktree, dest, extra):
    """The environment of the checker: the caller's cleaned, then the gate's own, then what makes it read the
    change's objects and run the base's code (those win)."""
    status, out = git(worktree, 'rev-parse', '--absolute-git-dir')
    if status or not out.strip():
        raise Refused('%s is not in a git repository' % worktree)
    env = dict(clean_env(), **extra)
    env.update(GIT_DIR=out.decode('utf-8', 'surrogateescape').strip(), GIT_WORK_TREE=dest, GIT_NO_REPLACE_OBJECTS='1',
               FACTORY_CANDIDATE=os.path.realpath(worktree))
    return env
