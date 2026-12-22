#!/usr/bin/env python3
"""bundle.py install [--force] | list [--check] | export DIR [--runtime R] [--force] [--root DIR]: link the command and every bundled file into place, safely.

The command is DIR/pipeline/factory.sh (to ~/.local/bin/factory); each manifest file's target
(DIR/templates/pi/bundle.json) is linked to its source under DIR/templates/pi/ in every runtime whose home folder
exists: pi (~/.pi, made when absent), claude (~/.claude) and opencode (~/.config/opencode). DIR defaults to this
checkout. A runtime whose home is absent is reported (`no runtime <name>`) and never created. A linked worktree is
refused, the `live` worktree of a bare repository excepted (FACTORY_INSTALL_ALLOW_WORKTREE=1 lifts it, for specs); checks/bundle.py runs first.
Every target is judged before any is written. A link already right is `ok`; a missing target, a link of its own left
dangling in DIR and a regular file with the source's bytes become the link. A differing file or link is `refused`
unless --force, which prints the `git status` line of the file when its real folder is in a git work tree; a folder
is never replaced. Parents are never replaced, so a folder linked into another repository is written through.
A write that fails after another succeeded prints `refused`, exits 1 and keeps the finished links. A git that
cannot answer for a differing file is a refusal. Nothing is committed or staged.
Exits: 0; 1 (a `refused` line per target, nothing written); 2 usage or an unreadable manifest. `install` and
`list` take no DIR and no --runtime; `export` takes no --check.
`list` writes nothing and reads only manifest targets: `<kind> <name> <runtime> linked|same|differs <sha12>|
differs unreadable|missing|no runtime` (no runtime: its home folder is absent), then `external <name>: <reason>`;
--check exits 1 on `differs` or `missing`.
`export DIR` runs the bundle check, then writes R's files (default pi) into DIR as regular copies in the runtime's
layout (the target path without `~/`; codex: skills only, `.codex/skills/<name>/SKILL.md`), plus a `bundle.json`
holding those entries with only R's target and every external entry, and a `SHA256SUMS` of the copies hashed from
the bytes written. Every path is resolved and judged before any write; a DIR inside, equal to or holding a runtime
home or the checkout, a link on the way into DIR, a link or differing file at a destination (unless --force, which
replaces a link itself, never what it points to) and anything else there (a folder, a fifo) is refused: exit 1,
nothing written. Exit 2: usage or an unreadable manifest.
"""
import argparse
import hashlib
import json
import pathlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
CHECK = os.path.join(HERE, 'checks', 'bundle.py')
ALLOW = 'FACTORY_INSTALL_ALLOW_WORKTREE'
RUNTIMES = {'pi': '.pi', 'claude': '.claude', 'opencode': os.path.join('.config', 'opencode')}  # runtime -> home folder
MADE = 'pi'  # the one whose home folder install makes when absent; another absent one is reported and never created


def git(folder, *args):
    """Run git in FOLDER with the caller's repository variables dropped; (exit code, stdout lines, stderr)."""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    try:
        run = subprocess.run(['git', '-C', folder, *args], capture_output=True, text=True, env=env, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return 127, [''], str(error)
    return run.returncode, run.stdout.split('\n'), run.stderr.strip()


def live_worktree(root, common):
    """True for the linked worktree named `live` of a bare repository: its layout's live checkout (as install.sh)."""
    if os.path.basename(os.path.normpath(root)) != 'live':
        return False
    code, lines, _ = git(root, '--git-dir=' + common, 'rev-parse', '--is-bare-repository')
    return code == 0 and lines[0] == 'true'


def worktree_fault(root):
    """Why ROOT may not install (a linked worktree, or git cannot say), or ''."""
    if os.environ.get(ALLOW) == '1':
        return ''
    code, lines, error = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir', '--git-dir')
    if code or len(lines) < 2:
        return 'cannot tell whether %s is a linked worktree: %s' % (root, error or 'no answer')
    if lines[0] != lines[1] and not live_worktree(root, lines[0]):
        return '%s is a linked worktree: install runs from the live checkout, never from a feature worktree' % root
    return ''


def targets(root, home):
    """([(name, source realpath, destination)], [absent runtime]): the command, then each manifest target of every
    runtime whose home folder exists; another absent one is reported and gets no target."""
    found = [('factory', os.path.realpath(os.path.join(root, 'pipeline', 'factory.sh')),
              os.path.join(home, '.local', 'bin', 'factory'))]
    with open(os.path.join(root, 'templates', 'pi', 'bundle.json'), encoding='utf-8') as handle:
        manifest = json.load(handle)
    absent = [runtime for runtime, folder in RUNTIMES.items()
              if runtime != MADE and not os.path.isdir(os.path.join(home, folder))]
    for entry in manifest['files']:
        for runtime in RUNTIMES:
            target = entry.get('targets', {}).get(runtime)
            if target is None or runtime in absent:
                continue
            destination = os.path.normpath(os.path.join(home, target[2:])) if target.startswith('~/') else ''
            if not destination.startswith(home + os.sep):
                raise ValueError('%s: target %s is not under ~/' % (entry['name'], target))
            found.append((entry['name'], os.path.realpath(os.path.join(root, 'templates', 'pi', entry['source'])),
                          destination))
    return found, absent


def same_bytes(left, right):
    with open(left, 'rb') as one, open(right, 'rb') as two:
        return one.read() == two.read()


def own_dangling(dst, root):
    """True when DST is a link whose missing target lies inside ROOT (a file since renamed or removed)."""
    target = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(dst)), os.readlink(dst)))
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
    parent = os.path.dirname(dst)
    while not os.path.lexists(parent):
        parent = os.path.dirname(parent)
    if not os.path.isdir(parent):
        return 'refuse', '%s is not a folder' % parent
    if os.path.islink(dst):
        if os.path.realpath(dst) == src:
            return 'ok', ''
        if own_dangling(dst, root):
            return 'write', ''
    elif os.path.isdir(dst):
        return 'refuse', 'is a folder; not replaced'
    elif not os.path.lexists(dst):
        return 'write', ''
    elif os.path.isfile(dst):
        try:
            if same_bytes(dst, src):
                return 'write', ''
        except OSError as error:
            return 'refuse', 'cannot read it: %s; not replaced' % error.strerror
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
        plan, absent = targets(root, home)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print('factory: cannot read the manifest: %s' % error, file=sys.stderr)
        return 2
    judged = [(src, dst) + judge(src, dst, root, force) for _, src, dst in plan]
    refused = [row for row in judged if row[2] == 'refuse']
    for _, dst, action, text in judged:
        if action == 'ok':
            print('ok        %s' % dst)
    for runtime in absent:
        print('no runtime %s: no home folder %s; nothing written' % (runtime, os.path.join(home, RUNTIMES[runtime])))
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


def state(src, dst):
    """linked, same, differs <sha12|unreadable> or missing: DST's state against SRC; reads DST and SRC."""
    if not os.path.lexists(dst) or (os.path.islink(dst) and not os.path.exists(dst)):
        return 'missing'
    if os.path.islink(dst) and os.path.realpath(dst) == src:
        return 'linked'
    try:
        return 'same' if same_bytes(dst, src) else 'differs ' + hashlib.sha256(pathlib.Path(dst).read_bytes()).hexdigest()[:12]
    except OSError:
        return 'differs unreadable'


def listing(root, home):
    """(lines, drifted): one line per bundled file and runtime, then each external entry; read-only."""
    with open(os.path.join(root, 'templates', 'pi', 'bundle.json'), encoding='utf-8') as handle:
        manifest = json.load(handle)
    lines, drifted = [], False
    for entry in manifest['files']:
        for runtime, folder in RUNTIMES.items():
            target = entry.get('targets', {}).get(runtime)
            if target is None:
                continue
            if not os.path.isdir(os.path.join(home, folder)):
                found = 'no runtime'
            else:
                src = os.path.realpath(os.path.join(root, 'templates', 'pi', entry['source']))
                found = state(src, os.path.join(home, target[2:]))
            drifted = drifted or found.startswith(('differs', 'missing'))
            lines.append('%s %s %s %s' % (entry['kind'], entry['name'], runtime, found))
    lines += ['external %s: %s' % (item['name'], item['reason']) for item in manifest.get('external', [])]
    return lines, drifted


def export_files(root, runtime):
    """[(relative path in DIR, bytes)] for RUNTIME: its copies, then bundle.json and SHA256SUMS."""
    with open(os.path.join(root, 'templates', 'pi', 'bundle.json'), encoding='utf-8') as handle:
        manifest = json.load(handle)
    copies, kept = [], []
    for entry in manifest['files']:
        target = entry.get('targets', {}).get(runtime)
        if runtime == 'codex' and entry['kind'] == 'skill':
            target = '~/.codex/skills/%s/SKILL.md' % entry['name']
        if target is None:
            continue
        name = os.path.normpath(target[2:])
        if not target.startswith('~/') or name == '.' or name.startswith(('..', os.sep)):
            raise ValueError('%s: target %s is not under ~/' % (entry['name'], target))
        with open(os.path.realpath(os.path.join(root, 'templates', 'pi', entry['source'])), 'rb') as handle:
            copies.append((name, handle.read()))
        kept.append(dict(entry, source=name, targets={runtime: target}))
    sums = ''.join('%s  %s\n' % (hashlib.sha256(data).hexdigest(), name) for name, data in sorted(copies))
    filtered = dict(manifest, files=kept)
    return sorted(copies) + [('SHA256SUMS', sums.encode()), ('bundle.json', (json.dumps(filtered, indent=2) + '\n').encode())]


def export_fault(dest, name, data, force):
    """Why NAME (under the resolved DEST) may not be written with DATA, or ''; links on its way are never followed."""
    path = dest
    for part in name.split(os.sep)[:-1]:
        path = os.path.join(path, part)
        if os.path.islink(path) or (os.path.lexists(path) and not os.path.isdir(path)):
            return '%s is a link or not a folder; not followed' % path
    path = os.path.join(dest, name)
    if os.path.isdir(path) and not os.path.islink(path):
        return 'is a folder; not replaced'
    if os.path.islink(path):
        return '' if force else 'is a link; not replaced (--force replaces the link)'
    if os.path.lexists(path) and not os.path.isfile(path):
        return 'is not a regular file; not replaced'
    try:
        if os.path.isfile(path) and not force:
            with open(path, 'rb') as handle:
                return '' if handle.read() == data else 'differs; not replaced (--force replaces it)'
    except OSError as error:
        return 'cannot read it: %s; not replaced' % error.strerror
    return ''


def export(root, home, dest, runtime, force):
    checked = subprocess.run([sys.executable, '-I', CHECK, '--root', root], capture_output=True, text=True)
    if checked.returncode:
        print(checked.stderr.rstrip() + '\nfactory: refused: the bundle check failed', file=sys.stderr)
        return 1 if checked.returncode == 1 else 2
    try:
        files = export_files(root, runtime)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print('factory: cannot read the manifest: %s' % error, file=sys.stderr)
        return 2
    dest = os.path.realpath(dest)
    homes = [os.path.join(home, folder) for folder in ('.pi', '.claude', '.codex', os.path.join('.config', 'opencode'))]
    for fenced, why in [(h, 'a runtime home: install owns it') for h in homes] + [(root, 'the checkout')]:
        if dest == fenced or dest.startswith(fenced + os.sep) or fenced.startswith(dest.rstrip(os.sep) + os.sep):
            print('refused   %s is inside %s (%s)' % (dest, fenced, why), file=sys.stderr)
            return 1
    faults = [(name, export_fault(dest, name, data, force)) for name, data in files]
    if any(why for _, why in faults):
        for name, why in faults:
            if why:
                print('refused   %s: %s' % (os.path.join(dest, name), why), file=sys.stderr)
        return 1
    for name, data in files:
        path = os.path.join(dest, name)
        scratch = '%s.factory-new-%d' % (path, os.getpid())
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(scratch, 'wb') as handle:
                handle.write(data)
            os.replace(scratch, path)
        except OSError as error:
            print('refused   %s: %s' % (path, error), file=sys.stderr)
            return 1
        finally:
            if os.path.lexists(scratch):
                os.unlink(scratch)
        print('exported  %s' % path)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='bundle.py', description=__doc__.splitlines()[0])
    parser.add_argument('verb', choices=['install', 'list', 'export'])
    parser.add_argument('dest', nargs='?')
    parser.add_argument('--runtime', choices=['pi', 'claude', 'opencode', 'codex'])  # export only; default pi
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--root', default=ROOT)
    args = parser.parse_args(argv)
    home = os.path.realpath(os.environ.get('HOME') or os.path.expanduser('~'))
    if args.check and args.verb != 'list':
        parser.error('%s takes no --check' % args.verb)
    if args.verb != 'export' and (args.dest or args.runtime is not None):
        parser.error('%s takes neither DIR nor --runtime' % args.verb)
    if args.verb == 'export':
        if not args.dest:
            parser.error('export needs DIR')
        return export(os.path.realpath(args.root), home, args.dest, args.runtime or 'pi', args.force)
    if args.verb == 'install':
        return install(os.path.realpath(args.root), home, args.force)
    try:
        lines, drifted = listing(os.path.realpath(args.root), home)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print('factory: cannot read the manifest: %s' % error, file=sys.stderr)
        return 2
    print('\n'.join(lines))
    return 1 if args.check and drifted else 0


if __name__ == '__main__':
    sys.exit(main())
