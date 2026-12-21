"""evidence_migrate.py: copy one delivery's `SLUG-*` files from paths.work into its folder in the evidence store.

  python3 -I pipeline/evidence_migrate.py --file FACTORY_TOML [--delete] SLUG
Each copy is read back and its sha256 compared; one line per file: `<state> <sha256> <size> <name>`. States: copied;
same; differs (other bytes in the store: never replaced); kept (keep list, key or token name after the slug, link, a
longer slug's file); too-large (over evidence.log_max_bytes); failed. Exit 0 when no line is differs or failed, 1 when
one is, 2 when the profile, root or slug cannot be used. --delete removes a source only when the whole slug exits 0
and both copies hash again. No link is followed. The folder is delivery_dir.sh's in `store` mode, the keep list
work_keep's. A longer slug is known by a work file of its name ending num or sid, or by its store folder."""
import argparse
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import profile  # noqa: E402  (the factory's loader, beside this file's real path; not the standard library's)
import work_keep  # noqa: E402

HELPER = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'delivery_dir.sh')
LOAD = 'eval "$1"; export "${!FACTORY_@}"; FACTORY_EVIDENCE_DELIVERIES=store exec "$2" "$3"'
SECRET = re.compile(r'(?i)(key|tok' + r'en|secret|passw|credential|\.pem$|\.p12$)')
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0)

class Unusable(Exception):  # the profile, the evidence root or the slug cannot be used: exit 2
    pass

def read_bytes(path, cap):
    # at most CAP + 1 bytes of a regular file opened without following a link; None when it is not one
    with os.fdopen(os.open(path, FLAGS), 'rb') as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return None
        return handle.read(cap + 1)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def again(path, cap):
    data = read_bytes(path, cap)
    return '-' if data is None else sha(data)

def folder_of(file, slug):
    """(values, the slug's store folder): the profile loaded in a shell and delivery_dir.sh run in store mode."""
    try:
        with open(file, 'rb') as handle:
            blob = handle.read()
        values = profile.validate_profile(profile.parse(blob, file, file), file, file)
    except (OSError, profile.Refusal) as error:
        raise Unusable('profile: %s' % error)
    if not os.path.isdir(values['paths']['work']):
        raise Unusable('paths.work is not a folder')
    loaded = profile.Profile('', '', '', '', '', '', '', file, '', sha(blob), '', profile.freeze(values))
    done = subprocess.run(['bash', '-c', LOAD, 'x', '\n'.join(profile.assignments(loaded)), HELPER, slug],
                          env={'PATH': os.environ.get('PATH', '/usr/bin:/bin')}, capture_output=True, check=False)
    lines = done.stdout.decode('utf-8', 'surrogateescape').splitlines()
    if done.returncode or len(lines) != 1 or not os.path.isabs(lines[0]) or not os.path.isdir(lines[0]):
        raise Unusable(done.stderr.decode('utf-8', 'replace').strip() or 'the folder helper printed no folder')
    return values, lines[0]

def copy(dest, data, cap):  # DATA to DEST through a temporary file in its folder and a rename; the copy's state
    fd, temp = tempfile.mkstemp(prefix='.migrate-', dir=os.path.dirname(dest))
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, dest)
    finally:
        if os.path.lexists(temp):
            os.unlink(temp)
    return 'copied' if read_bytes(dest, cap) == data else 'failed'

def migrate_one(source, dest, cap):
    info = os.lstat(source)
    data = read_bytes(source, cap) if stat.S_ISREG(info.st_mode) else None
    if data is None:
        return 'kept', '-', info.st_size
    if len(data) > cap:
        return 'too-large', '-', max(len(data), info.st_size)
    try:
        state = ('same' if read_bytes(dest, cap) == data else 'differs') if os.path.lexists(dest) else None
    except OSError:
        state = 'differs'
    return state or copy(dest, data, cap), sha(data), len(data)

def migrate(values, folder, slug):
    """Print and return [(state, sha256, size, name, source)] of every `SLUG-*` file of paths.work."""
    work = values['paths']['work']
    if os.path.realpath(work) == os.path.realpath(folder):
        raise Unusable('paths.work is the store folder')
    cap = values['evidence']['log_max_bytes']
    # `commands` holds a text beside its tables (`records_env`) that work_keep cannot read: only the tables go in.
    view = {'gates': values['gates'], 'commands': {k: v for k, v in values['commands'].items() if isinstance(v, dict)}}
    rows = []
    for name in sorted(os.listdir(work)):
        if not name.startswith(slug + '-'):
            continue
        source = os.path.join(work, name)
        # a longer slug that starts with this one owns its files: its keep files, and all when it is known to exist
        rest = name[len(slug) + 1:]
        cuts = [slug + '-' + rest[:i] for i, c in enumerate(rest) if c == '-']
        known = any(os.path.lexists(os.path.join(work, '%s.%s' % (c, e))) for c in cuts for e in ('num', 'sid')) or any(
            os.path.isdir(os.path.join(folder, '..', '..', c)) for c in cuts)
        try:  # a control character could forge a line
            if (known or any(work_keep.matches(name, s, view) for s in [slug] + cuts) or SECRET.search(rest)
                    or re.search(r'[\x00-\x1f\x7f]', name)):
                row = ('kept', '-', os.lstat(source).st_size)
            else:
                row = migrate_one(source, os.path.join(folder, name), cap)
        except OSError:
            row = ('failed', '-', 0)
        rows.append(row + (name, source))
        print('%s %s %d %s' % (row + (re.sub(r'[\x00-\x1f\x7f]', '?', name),)), flush=True)
    return rows

def remove(rows, folder, cap):
    # remove each proved source after its store copy and the source are hashed again; the lines that failed
    failed = []
    for state, digest, size, name, source in rows:
        if state not in ('copied', 'same'):
            continue
        try:
            if {again(os.path.join(folder, name), cap), again(source, cap)} != {digest}:
                raise OSError('changed since it was proved')
            os.unlink(source)
        except OSError:
            failed.append(('failed', digest, size, name))
            print('failed %s %d %s' % failed[-1][1:], flush=True)
    return failed

def main(argv=None):
    parser = argparse.ArgumentParser(prog='evidence_migrate.py', description=__doc__.splitlines()[0],
                                     allow_abbrev=False)
    parser.add_argument('--file', required=True, metavar='FACTORY_TOML', help='read this profile file')
    parser.add_argument('--delete', action='store_true', help='remove each proved source if the slug is clean')
    parser.add_argument('slug')
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(errors='surrogateescape')
    try:
        values, folder = folder_of(args.file, args.slug)
        rows = migrate(values, folder, args.slug)
    except (Unusable, OSError) as error:
        print('evidence-migrate: %s' % error, file=sys.stderr)
        return 2
    bad = [row for row in rows if row[0] in ('differs', 'failed')]
    return 1 if bad or (args.delete and remove(rows, folder, values['evidence']['log_max_bytes'])) else 0

if __name__ == '__main__':
    sys.exit(main())
