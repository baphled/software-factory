#!/usr/bin/env python3
"""size.py: bound the complete committed review diff; no path or label exemptions.

  size.py --base SHA --head SHA --max-lines N --max-files N
  size.py --base REF --live      --max-lines N --max-files N

The first form measures the committed change from BASE to HEAD (both full 40-hex commit ids; BASE must be an
ancestor of HEAD). --live measures the current working tree (staged, unstaged and untracked, ignored files left
out) against BASE (a ref or a commit id) without a commit, with the same counting. The limits are the caller's: select
them with budget.py from the project's policy; nothing is defaulted and the environment is never read. The byte limit
(128 KiB changed) and the blob limit (1 MiB) are the tool's.

Counting: every changed path is a file (an empty file, a rename as a removal and an addition, a gitlink, an unusual
name); changed lines are the removed and added lines of the blobs, whatever the path or its attributes say; a
binary blob counts its bytes in changed_bytes; a blob over 1 MiB, or a mode other than regular, executable or
symlink, fails the check. Standard library and `git` only; no home, no network.

Prints one JSON line `{"totals": ..., "limits": ..., "exceeded": [...]}` (and with --live a summary line); a limit
passed prints a line on stderr. Exits: 0 within the limits; 1 over a limit, or the check cannot be made (the reason
on stderr, `PR size check failed: ...`: an unknown commit, a base that is no ancestor, an oversized blob); 2 usage.
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile

MAX_CHANGED_BYTES = 128 * 1024
MAX_BLOB_BYTES = 1024 * 1024
LIMIT = re.compile(r'[1-9][0-9]{0,5}')


def git(*args):
    return subprocess.check_output(['git', *args], stderr=subprocess.PIPE)


def limit(text):
    """A limit: a positive integer of at most six digits."""
    if not LIMIT.fullmatch(text):
        raise argparse.ArgumentTypeError('must be a positive integer <= 999999')
    return int(text)


def commit(value):
    if not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('Use the actual full base/head commit SHA')
    git('rev-parse', '--verify', value + '^{commit}')
    return value


def blob_at(sha, mode):
    if set(sha) == {'0'}:
        return b''
    if mode not in ('100644', '100755', '120000'):
        raise ValueError('Unsupported changed object mode: ' + mode)
    if int(git('cat-file', '-s', sha)) > MAX_BLOB_BYTES:
        raise ValueError('Changed blob exceeds 1 MiB; split or review separately')
    return git('cat-file', 'blob', sha)


def binary(value):
    try:
        value.decode('utf-8')
    except UnicodeDecodeError:
        return True
    return b'\0' in value


def diff_lines(old, new):
    """Blob-diff counting: returns (changed_lines, changed_bytes)."""
    if binary(old) or binary(new):
        return 0, len(old) + len(new)
    lines = 0
    changed_bytes = 0
    old_lines, new_lines = old.splitlines(keepends=True), new.splitlines(keepends=True)
    changes = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, first, last, start, end in changes.get_opcodes():
        if tag != 'equal':
            lines += last - first + end - start
            changed_bytes += sum(map(len, old_lines[first:last] + new_lines[start:end]))
    return lines, changed_bytes


def totals_of(raw):
    """The totals of `git diff --raw/diff-tree -z` output."""
    records = raw.split(b'\0')[:-1]
    files, lines, changed_bytes = 0, 0, 0
    for index in range(0, len(records), 2):
        old_mode, new_mode, old_sha, new_sha, _ = records[index].decode().split()
        old = blob_at(old_sha, old_mode.lstrip(':'))
        new = blob_at(new_sha, new_mode)
        files += 1
        part_lines, part_bytes = diff_lines(old, new)
        lines += part_lines
        changed_bytes += part_bytes
    return {'files': files, 'changed_lines': lines, 'changed_bytes': changed_bytes}


def measure(base, head):
    """Totals of the committed change BASE..HEAD."""
    base, head = commit(base), commit(head)
    if subprocess.run(['git', 'merge-base', '--is-ancestor', base, head], capture_output=True).returncode:
        raise ValueError('Base is not an ancestor; refresh onto the current target')
    return totals_of(git('diff', '--raw', '--no-abbrev', '--no-renames', '--ignore-submodules=none',
                         '-z', base, head, '--'))


def resolve_base(value):
    """Resolve a ref or SHA to a full commit SHA (live mode accepts refs, never an option)."""
    if value.startswith('-'):
        raise ValueError('%r is not a ref' % value)
    git('rev-parse', '--verify', value + '^{commit}')
    return git('rev-parse', value).strip().decode()


def live_tree():
    """Write a tree object of the full working state (staged, unstaged, untracked) into the object database through a
    private index, so the repository's own index and files are never touched; returns its id. Run from any folder of
    the working tree: the whole tree is measured."""
    index = git('write-tree').strip().decode()
    git_dir = git('rev-parse', '--absolute-git-dir').strip().decode()
    top = git('rev-parse', '--show-toplevel').strip().decode()
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, 'live-index'), GIT_DIR=git_dir, GIT_WORK_TREE=top)
        subprocess.check_output(['git', 'read-tree', index], env=env, cwd=top, stderr=subprocess.PIPE)
        subprocess.check_output(['git', 'add', '-A', '--'], env=env, cwd=top, stderr=subprocess.PIPE)
        return subprocess.check_output(['git', 'write-tree'], env=env, cwd=top, stderr=subprocess.PIPE).strip().decode()


def measure_live(base):
    """Totals of the committed BASE against the current working tree."""
    base = resolve_base(base)
    tree = live_tree()
    return totals_of(git('diff-tree', '-r', '--no-abbrev', '--no-renames', '--ignore-submodules=none',
                         '-z', base, tree, '--'))


def format_live(totals, limits):
    """Progressive one-line summary."""
    exceeded = [key for key in limits if totals[key] > limits[key]]
    text = '{}/{} lines, {}/{} files'.format(totals['changed_lines'], limits['changed_lines'], totals['files'],
                                             limits['files'])
    if exceeded:
        worst = max(exceeded, key=lambda key: totals[key] - limits[key])
        unit = {'changed_lines': 'lines', 'files': 'files', 'changed_bytes': 'bytes'}[worst]
        text += ' \u2014 OVER by {} {} \u2014 split before committing further'.format(totals[worst] - limits[worst], unit)
    else:
        text += ' \u2014 OK'
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head')
    parser.add_argument('--live', action='store_true',
                        help='measure the working tree (staged+unstaged+untracked) vs --base; no commit required')
    parser.add_argument('--max-lines', required=True, type=limit, help='the changed-line limit (budget.py)')
    parser.add_argument('--max-files', required=True, type=limit, help='the changed-path limit (budget.py --files)')
    args = parser.parse_args(argv)
    if args.live == bool(args.head):
        parser.error('give --head, or --live, not both and not neither')
    limits = {'files': args.max_files, 'changed_lines': args.max_lines, 'changed_bytes': MAX_CHANGED_BYTES}
    try:
        totals = measure_live(args.base) if args.live else measure(args.base, args.head)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print('PR size check failed: ' + str(error), file=sys.stderr)
        return 1
    exceeded = [key for key in limits if totals[key] > limits[key]]
    print(json.dumps({'totals': totals, 'limits': limits, 'exceeded': exceeded}))
    if args.live:
        print(format_live(totals, limits))
    if exceeded:
        print('Split into one bounded behaviour with its tests per PR.', file=sys.stderr)
    return 1 if exceeded else 0


if __name__ == '__main__':
    sys.exit(main())
