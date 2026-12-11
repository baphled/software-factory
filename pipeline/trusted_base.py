#!/usr/bin/env python3
"""trusted_base.py: a gate's checker, copied from a commit the change under review cannot touch (gates.py uses it).

A gate with `trusted = [paths]` and `trusted_from = "base" | "tip"` runs from a private copy of those paths taken
from one commit: `base` is the commit id in $FACTORY_BASE_SHA (--base), which must be a 40-hex commit and an ancestor
of HEAD; `tip` is refs/remotes/<remote>/<integration branch>, resolved here, never fetched. Why a copy: a change must
not be able to rewrite the checker that judges it.

How the copy is made, and why: git objects are read raw and every one is hash-verified. The commit, each tree from the
root down every trusted path and each blob is read with `git cat-file <type> <id>`, and its id is recomputed from
b'<type> <len>\\0' + the bytes (sha1, or sha256 when the repository's object format says so); a mismatch is a refusal.
git does not check a hash when it reads a loose object or a pack entry, so a change with write access to .git (a test
run by an earlier gate has it) could otherwise rewrite the checker's objects under their ids. Trees are parsed here
(their binary form is simple) rather than listed with `ls-tree`, which would trust a tree before its hash is known.
`git archive` is not used: it applies .gitattributes (export-subst rewrites a file's bytes, export-ignore drops it)
and $GIT_DIR/info/attributes, and no option turns that off for a tree; a blob read applies no attribute, filter or
end-of-line rule, so the copy is the committed bytes. Every git call has GIT_NO_REPLACE_OBJECTS=1 and none inherits a
GIT_* variable, so a refs/replace entry changes neither the ancestry check nor a byte of the copy. A path must be a
plain relative one (no `..`, no `.git`, no glob or pathspec magic); every entry must be a regular file (mode 100644 or
100755: no symlink, no gitlink); at most MAX_FILES files of at most MAX_FILE bytes, MAX_TOTAL in all. Files are made
new (O_EXCL, O_NOFOLLOW) in a folder only the user can enter (0700) that mkdtemp made; nothing is ever written outside
it. A path the commit lacks, or any other failure, raises Refused: the caller stops and never falls back to the
working tree. gates.py makes every trusted copy of the run before its first gate executes and holds them to the end.
Threat model, stated so no one reads more into it: the copy is made from verified objects before any change code runs,
so a change cannot alter what the checker IS. It cannot stop code that runs as the same user at the same time from
rewriting the copy under $TMPDIR while the run lasts, or from planting repository config (a `core.fsmonitor` program)
that a trusted checker which itself runs `git status` would execute: the same limit as running the checkers from a
base copy anywhere. Run the gates in a job that executes no change code (or in a separate step) where that matters.
(The ancestry check of `base` uses git's own commit walk and is not hash-verified; it guards a mistake, the copied
objects are what is trusted.)

The gate then runs with that folder as its working directory and the environment of the caller minus every GIT_*,
PYTHONPATH and PYTHONHOME, plus GIT_DIR (the change's repository, so the checker reads the change's objects),
GIT_WORK_TREE (the copy), GIT_NO_REPLACE_OBJECTS=1 and FACTORY_CANDIDATE (the change's worktree). The folder is
removed on every exit: a pass, a failure, a refusal, an exception, SIGTERM, SIGINT and SIGHUP (not SIGKILL).
Standard library and git only.
"""
import contextlib
import functools
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile

COMMIT_ID = re.compile(r'[0-9a-f]{40}')
FORMATS = {'sha1': 40, 'sha256': 64}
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


@functools.lru_cache(maxsize=None)
def object_format(worktree):
    """(hash name, hex length) of the repository's object format: sha1 (40) or sha256 (64)."""
    status, out = git(worktree, 'rev-parse', '--show-object-format')
    name = out.decode('ascii', 'replace').strip()
    if status or name not in FORMATS:
        raise Refused('unknown object format %r' % name)
    return name, FORMATS[name]


def verified(worktree, kind, oid, size_limit=None, what=None):
    """The raw bytes of object `oid`, which must be a `kind` (commit, tree or blob) whose hash is `oid`. git does not
    check a hash when it reads (a loose file or a pack entry a change rewrote reads as if genuine), so the id is
    recomputed here from b'<kind> <len>\0' + the bytes; a mismatch is a refusal. A size is asked first, to bound the
    read, and is not trusted: the length of the bytes and their hash are."""
    name, width = object_format(worktree)
    if not re.fullmatch('[0-9a-f]{%d}' % width, oid):
        raise Refused('%s is not a %s object id' % (oid, name))
    if size_limit is not None:
        status, out = git(worktree, 'cat-file', '-s', oid)
        if status or not out.strip().isdigit() or int(out) > size_limit:
            raise Refused('%s is over the size bound of %d (or unreadable)' % (what or oid, size_limit))
    status, data = git(worktree, 'cat-file', kind, oid)
    if status:
        raise Refused('cannot read %s %s' % (kind, oid))
    if size_limit is not None and len(data) > size_limit:
        raise Refused('%s is over the size bound of %d' % (what or oid, size_limit))
    if hashlib.new(name, b'%s %d\0' % (kind.encode(), len(data)) + data).hexdigest() != oid:
        raise Refused('%s %s fails its hash: the object was altered' % (kind, oid))
    return data


def tree_rows(raw, width):
    """[(mode, name, id)] of a tree object's binary form: `<mode> <name>\0<raw id>` repeated."""
    rows, at, size = [], 0, width // 2
    while at < len(raw):
        space, nul = raw.find(b' ', at), raw.find(b'\0', at)
        if space < 0 or nul < space or nul + 1 + size > len(raw):
            raise Refused('a tree object is malformed')
        try:
            name = raw[space + 1:nul].decode('utf-8')
        except UnicodeDecodeError:
            raise Refused('a trusted path is not UTF-8: %r' % raw[space + 1:nul][:80]) from None
        rows.append((raw[at:space], name, raw[nul + 1:nul + 1 + size].hex()))
        at = nul + 1 + size
    return rows


def entries(worktree, commit, paths):
    """{path: (mode bits, blob id, size)} of every file at the commit under `paths`, each refusal naming the path.
    The walk is ours, not `ls-tree`: the commit, every tree from the root down each path and every tree below it is
    read raw and hash-verified (verified()), so each id followed is one the verified parent names."""
    if not (isinstance(paths, list) and paths and all(safe_path(path) for path in paths)):
        raise Refused('trusted is not a non-empty list of plain relative paths')
    width = object_format(worktree)[1]
    head = verified(worktree, 'commit', commit).split(b'\n', 1)[0]
    if not head.startswith(b'tree ') or not re.fullmatch(b'[0-9a-f]{%d}' % width, head[5:]):
        raise Refused('commit %s has no tree' % commit)
    root = head[5:].decode('ascii')
    found, total = {}, [0]
    trees = {}

    def rows_of(oid):
        if oid not in trees:
            trees[oid] = tree_rows(verified(worktree, 'tree', oid), width)
        return trees[oid]

    def add(name, mode, oid):
        if mode not in REGULAR:
            raise Refused('%s is not a regular file at %s (mode %s): symlinks and submodules are refused' % (
                name, commit[:12], mode.decode('ascii', 'replace')))
        if name not in found:
            data = verified(worktree, 'blob', oid, MAX_FILE, name)
            total[0] += len(data)
            found[name] = (REGULAR[mode], oid, data)
        if len(found) > MAX_FILES or total[0] > MAX_TOTAL:
            raise Refused('the trusted paths hold over %d files or %d bytes' % (MAX_FILES, MAX_TOTAL))

    def every(prefix, oid):
        for mode, name, child in rows_of(oid):
            full = prefix + '/' + name
            if not safe_path(full):
                raise Refused('an unexpected entry in the trusted tree: %r' % full[:80])
            if mode == b'40000':
                every(full, child)
            else:
                add(full, mode, child)

    for path in paths:
        tree, parts = root, path.split('/')
        for depth, part in enumerate(parts):
            row = [r for r in rows_of(tree) if r[1] == part]
            if not row:
                raise Refused('trusted path %s is not in %s' % (path, commit))
            mode, _name, oid = row[0]
            last = depth == len(parts) - 1
            if mode == b'40000':
                if last:
                    every(path, oid)
                tree = oid
            elif last:
                add(path, mode, oid)
            else:
                raise Refused('%s: %s is not a directory at %s (mode %s)' % (
                    path, '/'.join(parts[:depth + 1]), commit[:12], mode.decode('ascii', 'replace')))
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
    to remove). Every object read was hash-verified (entries)."""
    for name, (mode, _oid, data) in entries(worktree, commit, paths).items():
        try:
            write(dest, name, mode, data)
        except OSError as error:
            raise Refused('cannot write %s: %s' % (name, error.strerror or error)) from None


def open_up(folder):
    """chmod u+rwx on `folder` and every real folder under it, top down, so a 000 one the checker made can be listed;
    links are not followed."""
    with contextlib.suppress(OSError):
        os.chmod(folder, 0o700)
    with contextlib.suppress(OSError), os.scandir(folder) as found:
        for entry in list(found):
            if entry.is_dir(follow_symlinks=False):
                open_up(entry.path)


def remove(path):
    """Delete the folder whatever the checker did to it (a mode of 000 on the folder or one it made, say)."""
    open_up(path)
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


def environment(worktree, dest, extra, venv_bin=''):
    """The environment of the checker: the caller's cleaned, then the gate's own, then what makes it read the
    change's objects and run the base's code (those win). `venv_bin`, the project's `<home>/venv/bin` when it has one,
    goes first on PATH last of all, so neither the caller's PATH nor the gate's own env can put another Python ahead."""
    status, out = git(worktree, 'rev-parse', '--absolute-git-dir')
    if status or not out.strip():
        raise Refused('%s is not in a git repository' % worktree)
    env = dict(clean_env(), **extra)
    env.update(GIT_DIR=out.decode('utf-8', 'surrogateescape').strip(), GIT_WORK_TREE=dest, GIT_NO_REPLACE_OBJECTS='1',
               FACTORY_CANDIDATE=os.path.realpath(worktree))
    return env
