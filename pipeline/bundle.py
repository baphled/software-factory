#!/usr/bin/env python3
"""bundle.py install [--force] [--root DIR]: link the command and every bundled Pi file into place, safely.

The command is DIR/pipeline/factory.sh (to ~/.local/bin/factory); each manifest file with a `pi` target
(DIR/templates/pi/bundle.json) is linked to its source under DIR/templates/pi/. DIR defaults to this checkout.
A linked worktree is refused (FACTORY_INSTALL_ALLOW_WORKTREE=1 lifts it, for specs); checks/bundle.py runs first.
Every target is judged before any is written. A link already right is `ok`; a missing target, a link of its own left
dangling in DIR and a regular file with the source's bytes become the link. A differing file or link is `refused`
unless --force, which prints the `git status` line of the file when its real folder is in a git work tree; a folder
is never replaced. Parents are never replaced, so a folder linked into another repository is written through.
A write that fails after another succeeded prints `refused`, exits 1 and keeps the finished links. A git that
cannot answer for a differing file is a refusal. Nothing is committed or staged.
Exits: 0; 1 (a `refused` line per target, nothing written); 2 usage or an unreadable manifest.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
CHECK = os.path.join(HERE, 'checks', 'bundle.py')
ALLOW = 'FACTORY_INSTALL_ALLOW_WORKTREE'


def git(folder, *args):
    """Run git in FOLDER with the caller's repository variables dropped; (exit code, stdout lines, stderr)."""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    try:
        run = subprocess.run(['git', '-C', folder, *args], capture_output=True, text=True, env=env, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return 127, [''], str(error)
    return run.returncode, run.stdout.split('\n'), run.stderr.strip()


def worktree_fault(root):
    """Why ROOT may not install (a linked worktree, or git cannot say), or ''."""
    if os.environ.get(ALLOW) == '1':
        return ''
    code, lines, error = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir', '--git-dir')
    if code or len(lines) < 2:
        return 'cannot tell whether %s is a linked worktree: %s' % (root, error or 'no answer')
    if lines[0] != lines[1]:
        return '%s is a linked worktree: install runs from the live checkout, never from a feature worktree' % root
    return ''


def targets(root, home):
    """[(name, source realpath, destination)]: the command, then each manifest file's pi target."""
    found = [('factory', os.path.realpath(os.path.join(root, 'pipeline', 'factory.sh')),
              os.path.join(home, '.local', 'bin', 'factory'))]
    with open(os.path.join(root, 'templates', 'pi', 'bundle.json'), encoding='utf-8') as handle:
        manifest = json.load(handle)
    for entry in manifest['files']:
        target = entry.get('targets', {}).get('pi')
        if target is None:
            continue
        destination = os.path.normpath(os.path.join(home, target[2:])) if target.startswith('~/') else ''
        if not destination.startswith(home + os.sep):
            raise ValueError('%s: target %s is not under ~/' % (entry['name'], target))
        found.append((entry['name'], os.path.realpath(os.path.join(root, 'templates', 'pi', entry['source'])),
                      destination))
    return found


def same_bytes(left, right):
    with open(left, 'rb') as one, open(right, 'rb') as two:
        return one.read() == two.read()


def own_dangling(dst, root):
    """True when DST is a link whose missing target lies inside ROOT (a file since renamed or removed)."""
    target = os.path.normpath(os.path.join(os.path.dirname(dst), os.readlink(dst)))
    return not os.path.exists(dst) and target.startswith(os.path.realpath(root) + os.sep)


def status_line(dst):
    """(`git status --porcelain` line of DST in its real folder's git work tree or '', why git could not say or '')."""
    folder = os.path.realpath(os.path.dirname(dst))
    code, _, error = git(folder, 'rev-parse', '--is-inside-work-tree')
    if code == 128 and 'not a git repository' in error:
        return '', ''
    code, lines, error = git(folder, 'status', '--porcelain', '--', os.path.basename(dst)) if not code else (code, [''], error)
    return (lines[0], '') if not code else ('', error or 'git exited %d' % code)


def judge(src, dst, root, force):
    """(action, text): action is ok, write or refuse; text names a refusal or a forced write."""
    if os.path.islink(dst):
        if os.path.realpath(dst) == src:
            return 'ok', ''
        if own_dangling(dst, root):
            return 'write', ''
    elif os.path.isdir(dst):
        return 'refuse', 'is a folder; not replaced'
    elif not os.path.lexists(dst):
        return 'write', ''
    elif os.path.isfile(dst) and same_bytes(dst, src):
        return 'write', ''
    line, why = status_line(dst)
    note = ' (git status: %s)' % line if line else ''
    if why and not force:
        return 'refuse', 'differs and git cannot say whether it has edits: %s; not replaced' % why
    if force:
        return 'write', 'replaced a differing file' + note
    return 'refuse', 'differs%s; not replaced (--force replaces it)' % note


def write(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    scratch = '%s.factory-new-%d' % (dst, os.getpid())
    try:
        os.symlink(src, scratch)
        os.replace(scratch, dst)
    finally:
        if os.path.islink(scratch):
            os.unlink(scratch)


def install(root, home, force):
    fault = worktree_fault(root)
    if fault:
        print('factory: refused: ' + fault, file=sys.stderr)
        return 1
    checked = subprocess.run([sys.executable, '-I', CHECK, '--root', root], capture_output=True, text=True)
    if checked.returncode:
        print(checked.stderr.rstrip() + '\nfactory: refused: the bundle check failed', file=sys.stderr)
        return 1 if checked.returncode == 1 else 2
    try:
        plan = targets(root, home)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('factory: cannot read the manifest: %s' % error, file=sys.stderr)
        return 2
    judged = [(src, dst) + judge(src, dst, root, force) for _, src, dst in plan]
    refused = [row for row in judged if row[2] == 'refuse']
    for _, dst, action, text in judged:
        if action == 'ok':
            print('ok        %s' % dst)
    for _, dst, _, text in refused:
        print('refused   %s: %s' % (dst, text), file=sys.stderr)
    if refused:
        return 1
    for src, dst, action, text in judged:
        if action == 'write':
            try:
                write(src, dst)
            except OSError as error:
                print('refused   %s: %s' % (dst, error), file=sys.stderr)
                return 1
            print('linked    %s%s' % (dst, ' ' + text if text else ''))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='bundle.py', description=__doc__.splitlines()[0])
    parser.add_argument('verb', choices=['install'])
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--root', default=ROOT)
    args = parser.parse_args(argv)
    home = os.path.realpath(os.environ.get('HOME') or os.path.expanduser('~'))
    return install(os.path.realpath(args.root), home, args.force)


if __name__ == '__main__':
    sys.exit(main())
