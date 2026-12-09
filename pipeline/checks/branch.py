#!/usr/bin/env python3
"""branch.py: check a branch name against the pattern a project names (`checks.branch_pattern`).

  branch.py --pattern REGEX (--branch NAME | --current)

REGEX is a Python regular expression and must match the whole name (`re.fullmatch`, ASCII classes): a trailing line
break or a Unicode digit cannot slip through an anchor, and an unanchored pattern still covers the whole name.
--branch NAME is the name (write `--branch=NAME` when it may start with a dash); --current reads the branch checked
out in the current folder. Standard library and `git` (for --current) only; no home, no network.

Exits: 0 the name conforms (`Branch name OK: NAME` on stdout); 1 it does not (one line on stderr); 2 the check cannot
run: an empty or invalid pattern, no name or two, a detached HEAD, a folder that is no repository. Nothing passes
unchecked.
"""
import argparse
import re
import subprocess
import sys


def conforms(pattern, name):
    """Whether the whole name matches the pattern; ValueError when the pattern is empty or does not compile."""
    if not pattern:
        raise ValueError('the branch pattern is empty')
    try:
        return re.fullmatch(pattern, name, re.ASCII) is not None
    except re.error as error:
        raise ValueError('the branch pattern is not a regular expression: %s' % error) from None


def current():
    """The branch checked out here."""
    done = subprocess.run(['git', 'symbolic-ref', '--quiet', '--short', 'HEAD'], capture_output=True, check=False)
    name = done.stdout.decode('utf-8', 'replace').strip()
    if done.returncode or not name:
        raise ValueError('no branch is checked out here (a detached HEAD, or not a repository)')
    return name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--pattern', required=True, help='the branch pattern (checks.branch_pattern)')
    parser.add_argument('--branch', help='the branch name to check')
    parser.add_argument('--current', action='store_true', help='check the branch checked out here')
    args = parser.parse_args(argv)
    try:
        if (args.branch is None) == (not args.current):
            raise ValueError('give exactly one of --branch and --current')
        name = current() if args.current else args.branch
        if conforms(args.pattern, name):
            print('Branch name OK: %s' % name)
            return 0
    except ValueError as error:
        print('branch name check: %s' % error, file=sys.stderr)
        return 2
    print("Branch '%s' does not match the project's branch pattern %s" % (name, args.pattern), file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
