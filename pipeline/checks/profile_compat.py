#!/usr/bin/env python3
"""profile_compat.py: a profile may use only keys the latest release's loader accepts.

  profile_compat.py --release-ref REF [--worktree DIR]

Reads REF:pipeline/profile.py (the loader as released) from the repository, writes it to a private temp file and runs
its `check --file DIR/factory.toml`, DIR being the current folder when --worktree is not given. Why: the loader is
strict (an unknown key is refused), so a profile that uses a key the released loader does not know is refused by
every older loader (a linked pipeline, `make release` on the release branch, the publisher). The order is: the loader
change lands and is released, then the profile uses the key.
Run as a trusted gate (pipeline/gates.py) pass `--worktree $FACTORY_CANDIDATE`: the gate's own working folder is a
private copy of the base's trusted paths, so the candidate's factory.toml is not there; REF is read from the
repository GIT_DIR names (the candidate's), so a remote-tracking ref resolves.
Standard library and `git` only; no home, no network. Nothing here names a project.
Exits: 0 the released loader accepts the profile; 1 it refuses (its message, then the fix, are printed);
2 usage, a REF that is no commit or holds no pipeline/profile.py, or a worktree without factory.toml.
"""
import argparse
import os
import subprocess
import sys
import tempfile

LOADER = 'pipeline/profile.py'
FIX = ('profile_compat: the loader at %s refuses this profile: release the loader change first, then use the key '
       '(or drop the key from factory.toml)')


def git(*args):
    """git with no replace refs (a replaced object must not change what the release holds) and no prompt."""
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git', *args], stderr=subprocess.PIPE, env=env)


def released_loader(ref):
    """The bytes of LOADER at REF; ValueError when REF is no commit or holds no LOADER."""
    if ref.startswith('-'):
        raise ValueError('%r is not a ref' % ref)
    try:
        commit = git('rev-parse', '--verify', ref + '^{commit}').strip().decode()
        return git('cat-file', 'blob', '%s:%s' % (commit, LOADER))
    except subprocess.CalledProcessError as error:
        raise ValueError('%s has no %s (%s)' % (ref, LOADER, error.stderr.decode('utf-8', 'replace').strip())) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--release-ref', required=True, help='the ref of the latest release, e.g. refs/remotes/origin/main')
    parser.add_argument('--worktree', default='.', help='the folder holding the factory.toml to check (default: here)')
    args = parser.parse_args(argv)
    profile = os.path.join(os.path.abspath(args.worktree), 'factory.toml')
    try:
        loader = released_loader(args.release_ref)
        if os.path.islink(profile) or not os.path.isfile(profile):  # the loader refuses a symlinked profile too
            raise ValueError('%s is not a regular file' % profile)
        with tempfile.TemporaryDirectory(prefix='profile_compat.') as tmp:
            path = os.path.join(tmp, 'profile.py')
            with open(path, 'wb') as handle:
                handle.write(loader)
            done = subprocess.run([sys.executable, '-I', path, 'check', '--file', profile], capture_output=True,
                                  text=True)
    except (ValueError, OSError) as error:
        print('profile_compat: ' + str(error), file=sys.stderr)
        return 2
    if done.returncode == 0:
        print('profile_compat: %s accepts %s' % (args.release_ref, profile))
        return 0
    print((done.stderr or done.stdout).strip(), file=sys.stderr)
    print(FIX % args.release_ref, file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
