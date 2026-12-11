#!/usr/bin/env python3
"""skill.py: the icm-architect skill the factory carries, written into a project and checked there.

  skill.py install --worktree DIR
  skill.py check --base SHA --worktree DIR

The source is `.agents/skills/icm-architect/` of the factory checkout this file belongs to (found through
`realpath`, so a link to this file works): RinDig/icm-architect, unedited, pinned by `pipeline/icm-architect.lock`
(the upstream URL, its commit, and a sha256 over each tracked file in path order as `path NUL mode NUL length NUL
bytes`). Before either command the source is verified: the files are the ones the factory's index lists there, read
from the folder; their digest is the lock's; the folder holds nothing else. A source that fails is exit 2 and
nothing is read further, so a local edit or a stray file is never handed to a project.

`install` writes `<skill_dir>/icm-architect/` in DIR, where `skill_dir` is `icm.skill_dir` of DIR's working
`factory.toml` (the owner is installing; nothing is judged, so this one command reads the working file). Refused
before any write, exit 1: no or an invalid profile, no `skill_dir`, a symbolic link at the target, in a folder above
it inside DIR or anywhere below it. Each file is written to a temporary file beside it (never through a link) and
renamed over it; a file of the target the source lacks is removed, and a folder left empty with it. Prints `ok`,
`written` or `removed` and the path, one line each. A write error is exit 1 with the temporary file removed; files
already written stay and the next run finishes. Nothing is staged or committed.

`check` is the gate, listed in a profile without `trusted` (a private copy has no source beside it):
`python3 -I $FACTORY_PIPELINE/skill.py check --base $FACTORY_BASE_SHA --worktree .`. `skill_dir` is read from the
profile at BASE (a 40-hex commit id), so a change cannot move the rule that judges it. DIR's index (never its
folder) must hold every source file under `<skill_dir>/icm-architect/` with the same content and mode, and nothing
else there. Every worktree is judged against this source; nothing the change tracks can stand in for it. Prints one
JSON line `{"files": N, "problems": [...]}` and each problem on stderr. Writes nothing.

Exits: 0 done or pass; 1 a refusal of `install`, a problem found by `check`, or a check that cannot be made (no
`skill_dir` at the base, a short or unknown base, a profile the loader refuses), with no JSON line for those; 2 usage,
DIR not a directory or not the top level of a git worktree, the source failing its lock, `git` not found. DIR is
checked before BASE. Standard library and `git`; no home, no network. Not applicable: goroutines and channels.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import profile  # noqa: E402  (the factory's loader; found beside this file, not the standard library's)

FACTORY = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
NAME = 'icm-architect'
SOURCE_DIR = '.agents/skills/' + NAME
SOURCE = os.path.join(FACTORY, *SOURCE_DIR.split('/'))
LOCK = os.path.join(FACTORY, 'pipeline', NAME + '.lock')
COMMIT_ID = re.compile(r'[0-9a-f]{40}')


class Cannot(Exception):
    """A refusal, or a check that cannot be made from the data: exit 1, never a pass."""


class Start(Exception):
    """The command cannot start: exit 2."""


def git(worktree, *args):
    try:
        return profile.git(*args, cwd=worktree)
    except FileNotFoundError:
        raise Start('git was not found on PATH') from None


def names(output):
    return [name.decode('utf-8', 'surrogateescape') for name in output.split(b'\0') if name]


def staged(worktree, folder):
    """{path below folder: (mode, object id)} of the index of `worktree`; an unmerged path has no object id."""
    done = git(worktree, 'ls-files', '-s', '-z', '--', folder + '/')
    if done.returncode:
        raise Start('git ls-files failed in %s: %s' % (worktree, profile.last_line(done.stderr)))
    found = {}
    for entry in names(done.stdout):
        meta, name = entry.split('\t', 1)
        mode, blob, stage = meta.split(' ')
        found[name[len(folder) + 1:]] = (mode, blob if stage == '0' else '')
    return found


def tracked_source():
    """[(mode, path below the source)] in path order: the files the factory's index lists, and no other."""
    return sorted((mode, name) for name, (mode, _blob) in staged(FACTORY, SOURCE_DIR).items())


def read(name):
    with open(os.path.join(SOURCE, *name.split('/')), 'rb') as handle:
        return handle.read()


def digest(files):
    total = hashlib.sha256()
    for mode, name in sorted(files, key=lambda item: item[1]):
        data = read(name)
        total.update(b'%s\0%s\0%d\0' % (name.encode('utf-8', 'surrogateescape'), mode.encode(), len(data)) + data)
    return total.hexdigest()


def source():
    """The verified source, [(mode, path, bytes)]; Start when it is not what the lock pins."""
    files = tracked_source()
    if not files:
        raise Start('%s holds no tracked file: the skill needs a whole factory checkout' % SOURCE)
    extra = names(git(FACTORY, 'ls-files', '--others', '-z', '--', SOURCE_DIR + '/').stdout)
    if extra:
        raise Start('the factory\'s copy of the skill holds a file its lock does not pin: %s' % extra[0])
    try:
        with open(LOCK, encoding='utf-8') as handle:
            pinned = handle.read().split()[-1]
        found = digest(files)
        if found != pinned:
            raise Start('the factory\'s copy of the skill does not match its lock (%s)' % LOCK)
        return [(mode, name, read(name)) for mode, name in files]
    except (OSError, ValueError, IndexError) as error:
        raise Start('the factory\'s copy of the skill or its lock cannot be read: %s' % error) from None


def start(worktree):
    if not os.path.isdir(worktree):
        raise Start('--worktree %s is not a directory' % worktree)
    done = git(worktree, 'rev-parse', '--show-toplevel')
    if done.returncode:
        raise Start('--worktree %s is not a git worktree' % worktree)
    if os.path.realpath(done.stdout.decode('utf-8', 'surrogateescape').strip()) != os.path.realpath(worktree):
        raise Start('--worktree %s is not the top level of its worktree' % worktree)


def working_dir(worktree):
    path = os.path.join(worktree, 'factory.toml')
    try:
        with open(path, 'rb') as handle:
            values = profile.validate_profile(profile.parse(handle.read(), path, 'the worktree'), path, 'the worktree')
    except OSError as error:
        raise Cannot('the profile cannot be read: %s' % error) from None
    except profile.Refusal as error:
        raise Cannot(str(error)) from None
    if not values['icm']['skill_dir']:
        raise Cannot('icm.skill_dir is not set in %s: name the folder that holds the project\'s agent skills' % path)
    return values['icm']['skill_dir']


def no_links(worktree, folder):
    """Cannot when the target, a folder above it inside the worktree or anything below it is a symbolic link."""
    here = worktree
    for part in folder.split('/'):
        here = os.path.join(here, part)
        if os.path.islink(here):
            raise Cannot('%s is a symbolic link: nothing is written through a link' % here)
    for top, folders, files in os.walk(here):
        for name in folders + files:
            if os.path.islink(os.path.join(top, name)):
                raise Cannot('%s is a symbolic link: nothing is written through a link' % os.path.join(top, name))


def write(path, data, mode):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix='.skill.', dir=os.path.dirname(path))  # O_EXCL and O_NOFOLLOW
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
        os.chmod(temporary, int(mode[-3:], 8))
        os.replace(temporary, path)
    except OSError:
        os.unlink(temporary)
        raise


def install(worktree):
    files = source()
    folder = working_dir(worktree) + '/' + NAME
    no_links(worktree, folder)
    target = os.path.join(worktree, *folder.split('/'))
    try:
        for mode, name, data in files:
            path = os.path.join(target, *name.split('/'))
            same = os.path.isfile(path) and os.stat(path).st_mode & 0o777 == int(mode[-3:], 8)
            if same:
                with open(path, 'rb') as handle:
                    same = handle.read() == data
            if not same:
                write(path, data, mode)
            print('%s %s' % ('ok' if same else 'written', name))
        wanted = {name for _mode, name, _data in files}
        for top, _folders, found in os.walk(target, topdown=False):
            for name in found:
                below = os.path.relpath(os.path.join(top, name), target).replace(os.sep, '/')
                if below not in wanted:
                    os.unlink(os.path.join(top, name))
                    print('removed %s' % below)
            if top != target and not os.listdir(top):
                os.rmdir(top)
    except OSError as error:
        raise Cannot('the skill could not be written: %s' % error) from None


def object_id(data, length):
    return hashlib.new('sha1' if length == 40 else 'sha256', b'blob %d\0' % len(data) + data).hexdigest()


def check(worktree, base):
    files = source()
    if not COMMIT_ID.fullmatch(base):
        raise Cannot('--base: expected a 40-hex commit id')
    try:
        values, _ = profile.load_at(worktree, base)
    except profile.Refusal as error:
        raise Cannot('profile at the base: %s' % error) from None
    if not values['icm']['skill_dir']:
        raise Cannot('icm.skill_dir is not set in the profile at the base: nothing to check')
    held = staged(worktree, values['icm']['skill_dir'] + '/' + NAME)
    problems = []
    for mode, name, data in files:
        if name not in held:
            problems.append('%s: missing' % name)
        elif not held[name][1]:
            problems.append('%s: unmerged' % name)
        elif held[name][1] != object_id(data, len(held[name][1])):
            problems.append('%s: differs' % name)
        elif held[name][0] != mode:
            problems.append('%s: mode %s, not %s' % (name, held[name][0], mode))
    wanted = {name for _mode, name, _data in files}
    problems += ['%s: not in the skill' % name for name in sorted(held) if name not in wanted]
    return {'files': len(files), 'problems': problems}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='skill.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('install', allow_abbrev=False).add_argument('--worktree', required=True)
    checker = commands.add_parser('check', allow_abbrev=False)
    checker.add_argument('--base', required=True)
    checker.add_argument('--worktree', required=True)
    args = parser.parse_args(argv)
    try:
        start(args.worktree)
        if args.command == 'install':
            install(os.path.realpath(args.worktree))
            return 0
        result = check(args.worktree, args.base)
    except Start as error:
        print('skill %s cannot start: %s' % (args.command, error), file=sys.stderr)
        return 2
    except Cannot as error:
        print('skill %s failed: %s' % (args.command, error), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    for problem in result['problems']:
        print(problem, file=sys.stderr)
    return 1 if result['problems'] else 0


if __name__ == '__main__':
    sys.exit(main())
