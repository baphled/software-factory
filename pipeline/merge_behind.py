#!/usr/bin/env python3
"""merge_behind.py: may a pull request head that is behind the integration branch merge as it is?

    python3 -I pipeline/merge_behind.py verdict --worktree DIR --base B --head H --tip T
    python3 -I pipeline/merge_behind.py trial --worktree DIR --head H --tip T

B is the forge's base of the pull request, H its head, T the tip of the integration branch (each 40 lower-case hex).
``verdict`` uses git alone and writes nothing: B must be an ancestor of T and of H; then the paths of B..T and B..H
(``git diff --name-only -z --no-renames``, so both names of a rename count) must share none. ``trial`` merges H onto T
in a scratch worktree and runs the project's ci gates of job ``merge-trial`` there (a project names its trial gate in
``factory.toml``; the profile is read from T), so changes that fail together never pass. The scratch worktree and
branch are removed on every path.
Exits: verdict 0 may-merge or current, 1 rebase (a shared file, or a file where the other side has a folder),
3 refused (a base next or the head does not hold);
trial 0 passed, 1 failed (a conflict, a blocking gate, out of time); 2 cannot run (bad value, git failure, no trial
gate, a refused profile): one line, never a traceback (a missing flag is argparse's usage error, also exit 2).
"""
import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # merge_queue imports the profile loader beside it

import merge_queue  # noqa: E402

JOB = 'merge-trial'
SHOWN = 5


def trial_gate(tip):
    """The gates run for a tree: the ci gates of job ``merge-trial``, from the profile at ``tip``."""
    return lambda tree: [sys.executable, '-I', os.path.join(HERE, 'gates.py'), 'run', '--phase', 'ci', '--job', JOB,
                         '--base', tip, '--worktree', tree]


def commits(**values):
    """Each value must be 40 lower-case hex (no dash, no newline): git never reads one as an option or a name."""
    for name, value in values.items():
        if not re.fullmatch(r'[0-9a-f]{40}', value):
            raise merge_queue.Cannot('%s %r is not 40 lower-case hex' % (name, value))


def holds(directory, ancestor, commit):
    """True when ``ancestor`` is an ancestor of ``commit``; anything but git's answer 0 or 1 cannot run."""
    ran = subprocess.run(['git', 'merge-base', '--is-ancestor', ancestor, commit], cwd=directory, capture_output=True, text=True)
    if ran.returncode not in (0, 1):
        raise merge_queue.Cannot('git merge-base failed: %s' % merge_queue.last_line(ran.stderr))
    return ran.returncode == 0


def paths(directory, old, new):
    """The set of paths that differ between two commits, each name read whole (NUL separated, as bytes)."""
    ran = subprocess.run(['git', 'diff', '--name-only', '-z', '--no-renames', old, new], cwd=directory, capture_output=True)
    if ran.returncode:
        raise merge_queue.Cannot('git diff failed: %s' % merge_queue.last_line(ran.stderr.decode(errors='replace')))
    return {name for name in ran.stdout.split(b'\0') if name}


def clashes(files, other):
    """The names in ``files`` that are a folder of a path in ``other``: git conflicts on a file against a folder."""
    folders = {b'/'.join(parts[:i]) for parts in (name.split(b'/') for name in other) for i in range(1, len(parts))}
    return files & folders


def verdict(directory, base, head, tip):
    """(exit code, line): ancestry first, then the files the two sides changed since the base."""
    commits(base=base, head=head, tip=tip)
    for ancestor, commit, name in ((base, tip, 'next'), (base, head, 'the head')):
        if not holds(directory, ancestor, commit):
            return 3, 'refused: base %s is not an ancestor of %s %s' % (ancestor, name, commit)
    if base == head:
        return 3, 'refused: the head %s is the base: no change' % head
    if base == tip:
        return 0, 'current'
    moved, touched = paths(directory, base, tip), paths(directory, base, head)
    shared = sorted(moved & touched | clashes(moved, touched) | clashes(touched, moved))
    if not shared:
        return 0, 'may-merge: next moved in %d files, none of the %d this change touches' % (len(moved), len(touched))
    shown = ', '.join(ascii(name.decode(errors='surrogateescape'))[1:-1] for name in shared[:SHOWN])
    return 1, 'rebase: %d shared: %s%s' % (len(shared), shown, ' and %d more' % (len(shared) - SHOWN) if len(shared) > SHOWN else '')


def trial(directory, head, tip, gate=None):
    """(exit code, line): H merged onto T in a scratch worktree, then the gates (``gate``: tree -> argv) run there."""
    commits(head=head, tip=tip)
    result, line = merge_queue.check_projection(directory, [tip], head, gate or trial_gate(tip))
    return (0, 'trial passed: %s plus %s' % (tip, head)) if result == 'pass' else (1, 'trial failed: %s' % line)


def main(argv=None, out=sys.stdout, gate=None):
    parser = argparse.ArgumentParser(prog='merge_behind')
    commands = parser.add_subparsers(dest='command', required=True)
    for word in ('verdict', 'trial'):
        parsed = commands.add_parser(word)
        for flag in ('worktree', 'head', 'tip') + (('base',) if word == 'verdict' else ()):
            parsed.add_argument('--' + flag, required=True)
    args = parser.parse_args(argv)
    try:
        code, line = (verdict(args.worktree, args.base, args.head, args.tip) if args.command == 'verdict'
                      else trial(args.worktree, args.head, args.tip, gate))
    except (merge_queue.Cannot, OSError, ValueError, subprocess.SubprocessError) as error:  # ValueError: output that is not text
        code, line = 2, 'cannot run: ' + ' '.join(str(error).split())[:200]
    print(line, file=out)
    return code


if __name__ == '__main__':
    sys.exit(main())
