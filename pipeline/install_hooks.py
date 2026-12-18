#!/usr/bin/env python3
"""install_hooks.py: write a project's git hooks, each calling gates.py for its phase.

  install_hooks.py WORKTREE --tip refs/remotes/<remote>/<branch> [--hooks-dir DIR] [--force]

Three stubs, commit-msg, pre-commit and pre-push, each one `exec`ing `python3 -I <this folder>/gates.py run --phase P
--base <the tip's commit>` (commit-msg adds `--msgfile "$1"`; pre-push first fetches the tip's branch from its remote
and stops if it cannot). The gates are the profile's, read by gates.py from that commit and never from the working
tree (a change under review cannot switch its own hooks off); the stub holds no gate and no profile value.
The hooks folder is DIR (a relative path inside the worktree, such as .githooks) or, by default, `<git common
dir>/factory-hooks`, which git never tracks. `core.hooksPath` is set to its absolute path in the repository's own
config (`git config --local`); git then runs no hook from anywhere else.

Writes: the three files of the folder (a temporary file beside each, renamed over it) and that one config key;
nothing else, and no file is ever written through a link. Idempotent: a stub that is already what would be written is
left alone (`ok`), a stub of an older run (it carries the marker line) is replaced. Refused, exit 1 and nothing
written, unless --force: a hook of that name that this script did not write, a hook that is a link, a
`core.hooksPath` that names another folder. --force replaces them and keeps no copy; a folder where a hook should be
is never replaced. Exit 2: a usage error (a tip or folder that is not safe: the tip is put in a script, so it is
the profile's own pattern for a remote branch and nothing else).
Standard library only.
"""
import argparse
import importlib.util
import os
import re
import shlex
import subprocess
import sys
import tempfile

HOOKS = (('commit-msg', 'commit-msg'), ('pre-commit', 'pre-commit'), ('pre-push', 'pre-push'))
MARKER = '# software-factory hook (install_hooks.py): do not edit; run it again to update.'
PART = re.compile(r'[A-Za-z0-9_.][A-Za-z0-9._-]*')
GIT_REDIRECTS = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_COMMON_DIR',
                 'GIT_NAMESPACE', 'GIT_GRAFT_FILE', 'GIT_PREFIX')


class Stop(Exception):
    """The run ends here: `code` is the exit status, `text` what is said on stderr."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


def profile_module():
    where = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'profile.py')
    found = importlib.util.spec_from_file_location('factory_profile', where)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


def git(worktree, *args):
    env = {key: value for key, value in os.environ.items() if key not in GIT_REDIRECTS}
    return subprocess.run(['git', '-C', worktree, *args], capture_output=True, text=True, env=env, check=False)


def split_tip(tip):
    """(remote, branch) of refs/remotes/<remote>/<branch> by the profile's own rules, else a usage error."""
    module = profile_module()
    match = module.REMOTE_REF.fullmatch(tip)
    if not (match and module.REMOTE.fullmatch(match.group(1)) and module.safe_branch(match.group(2))):
        raise Stop(2, '--tip %r: expected refs/remotes/<remote>/<branch>' % tip)
    return match.group(1), match.group(2)


def stub(phase, tip, remote, branch):
    """The hook's text. Every value in it is quoted for the shell; the tip passed the profile's pattern."""
    gates = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gates.py')
    lines = ['#!/bin/sh', MARKER, '# Runs the project\'s %s gates from the profile at the commit of %s.' % (phase, tip)]
    if phase == 'pre-push':
        lines.append('git fetch --quiet %s %s </dev/null || { echo %s >&2; exit 1; }' % (
            shlex.quote(remote), shlex.quote(branch), shlex.quote('software-factory: cannot fetch %s' % tip)))
    lines.append('base=$(git rev-parse --verify --quiet %s) || { echo %s >&2; exit 1; }' % (
        shlex.quote(tip + '^{commit}'), shlex.quote('software-factory: %s does not resolve: fetch it' % tip)))
    lines.append('exec python3 -I %s run --phase %s%s --base "$base"' % (
        shlex.quote(gates), phase, ' --msgfile "$1"' if phase == 'commit-msg' else ''))
    return '\n'.join(lines) + '\n'


def hooks_folder(worktree, hooks_dir):
    """The absolute hooks folder: DIR inside the worktree, else <common dir>/factory-hooks."""
    common = git(worktree, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if common.returncode:
        raise Stop(1, '%s is not in a git repository: %s' % (worktree, common.stderr.strip()[:200]))
    common = os.path.realpath(common.stdout.strip())
    if hooks_dir is None:
        return common, os.path.join(common, 'factory-hooks')
    top = git(worktree, 'rev-parse', '--show-toplevel')
    parts = hooks_dir.split('/')
    if top.returncode or not all(PART.fullmatch(part) and part not in ('.', '..') for part in parts) or parts[0] == '.git':
        raise Stop(2, '--hooks-dir %r: expected a relative path inside the worktree (such as .githooks)' % hooks_dir)
    root = os.path.realpath(top.stdout.strip())
    folder = os.path.join(root, *parts)
    if os.path.realpath(folder) != folder or not folder.startswith(root + os.sep):
        raise Stop(2, '--hooks-dir %r leaves the worktree (a link on the way?)' % hooks_dir)
    return common, folder


def plan(folder, wanted, force):
    """[(name, action)] with action write, update or ok; a refusal raises before anything is written."""
    if os.path.islink(folder) or (os.path.lexists(folder) and not os.path.isdir(folder)):
        raise Stop(1, 'hooks folder %s is a link or not a folder: nothing was written' % folder)
    actions, refused = [], []
    for name, text in wanted:
        path = os.path.join(folder, name)
        if os.path.islink(path):
            (actions if force else refused).append((name, 'write') if force else '%s is a link' % name)
        elif os.path.isdir(path):
            raise Stop(1, '%s is a folder: nothing was written' % path)
        elif not os.path.exists(path):
            actions.append((name, 'write'))
        else:
            with open(path, encoding='utf-8', errors='replace') as handle:
                have = handle.read()
            if have == text:
                actions.append((name, 'ok'))
            elif MARKER in have.splitlines()[:3]:
                actions.append((name, 'update'))
            elif force:
                actions.append((name, 'write'))
            else:
                refused.append('%s exists and is not a software-factory hook' % name)
    if refused:
        raise Stop(1, 'refused (nothing was written; --force replaces them and keeps no copy): ' + '; '.join(refused))
    return actions


def place(folder, name, text):
    """Write the hook beside its name and rename it over it: never through a link, never half a file."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    handle, scratch = tempfile.mkstemp(dir=folder, prefix='.tmp-')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(text)
        os.chmod(scratch, 0o755)
        os.replace(scratch, path)
    except BaseException:
        if os.path.lexists(scratch):
            os.unlink(scratch)
        raise


def main(argv=None):
    top = argparse.ArgumentParser(prog='install_hooks.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    top.add_argument('worktree')
    top.add_argument('--tip', required=True, help='refs/remotes/<remote>/<branch>: the integration tip')
    top.add_argument('--hooks-dir', help='a relative folder inside the worktree (default <git dir>/factory-hooks)')
    top.add_argument('--force', action='store_true', help='replace a hook or core.hooksPath that is not ours; no copy')
    args = top.parse_args(argv)
    try:
        remote, branch = split_tip(args.tip)
        common, folder = hooks_folder(args.worktree, args.hooks_dir)
        wanted = [(name, stub(phase, args.tip, remote, branch)) for name, phase in HOOKS]
        actions = plan(folder, wanted, args.force)
        current = git(args.worktree, 'config', '--local', '--get', 'core.hooksPath').stdout.strip()
        if current and current != folder and not args.force:
            raise Stop(1, 'core.hooksPath is %s, not %s: nothing was written; --force replaces it' % (current, folder))
        for (name, text), (_, action) in zip(wanted, actions):
            if action != 'ok':
                place(folder, name, text)
            print('%-9s %s' % ({'ok': 'ok', 'write': 'wrote', 'update': 'updated'}[action], os.path.join(folder, name)))
        if current != folder:
            done = git(args.worktree, 'config', '--local', 'core.hooksPath', folder)
            if done.returncode:
                raise Stop(1, 'cannot set core.hooksPath: %s' % done.stderr.strip()[:200])
            print('%-9s core.hooksPath %s' % ('set', folder))
        else:
            print('%-9s core.hooksPath' % 'ok')
        return 0
    except Stop as stop:
        print('install_hooks: %s' % stop.text, file=sys.stderr)
        return stop.code
    except OSError as error:
        print('install_hooks: %s' % error, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
