#!/usr/bin/env python3
"""size_budget.py: bound a pull request's added lines (deleted lines are free) by the profile's own size budget.

  size_budget.py --base SHA --head SHA [--worktree DIR] [--branch NAME] [--title TITLE]

The budget is `checks.size_budget` and the declared exclusion rule is `checks.size_moved_tests` (patterns, matched
with fnmatch against each changed path; `*` also crosses `/`), both read from the profile at BASE (a 40-hex id), so a
change under review cannot loosen the rule that judges it. A path matching a pattern is a moved test file and is not
counted; every other path counts every added line, a new test included; deleted lines are free. A rename counts as its
additions. BASE must be an ancestor of HEAD (both full commit ids).

`checks.size_budget_kinds` (optional, read at BASE too) maps a branch prefix to its own limit. It applies only when
--branch and --title are both given, the branch's first path segment is a key and the title's conventional type
(`type(scope)!: subject`) is that same key, so a title cannot claim a kind its branch does not hold; otherwise the
flat `checks.size_budget` applies, as it does when the table is empty.

Prints one JSON line `{"changed": N, "excluded": M, "limit": L, "excluded_paths": [...]}`. Exits: 0 changed lines
within the limit; 1 over the limit, or the check cannot be made, the reason on stderr and never a pass: no budget
set (`checks.size_budget` is 0), a base that is no ancestor, an unreadable profile, a binary file (its lines cannot
be counted); 2 usage. Standard library and `git`; no home, no network.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import profile  # noqa: E402  (the factory's loader; found beside this folder, not the standard library's)

COMMIT_ID = re.compile(r'[0-9a-f]{40}')
TITLE = re.compile(r'([a-z]+)(?:\([a-z0-9-]+\))?!?: .+')  # as checks/budget.py


class Cannot(Exception):
    """The check cannot be made: never a pass."""


def git(worktree, *args):
    done = subprocess.run(['git', '-C', worktree, *args], capture_output=True, check=False)
    if done.returncode:
        raise Cannot('git %s failed: %s' % (args[0], done.stderr.decode('utf-8', 'replace').strip()[:300]))
    return done.stdout


def changed(worktree, base, head):
    """[(path, added, deleted)] from BASE to HEAD, renames as a deletion and an addition (only additions are counted)."""
    rows = []
    for record in filter(None, git(worktree, 'diff', '--numstat', '-z', '--no-renames', base, head).split(b'\0')):
        added, deleted, path = record.decode('utf-8', 'surrogateescape').split('\t', 2)
        if added == '-' or deleted == '-':
            raise Cannot('%s is a binary file: its lines cannot be counted' % path)
        rows.append((path, int(added), int(deleted)))
    return rows


def measure(rows, patterns):
    """(counted lines, excluded lines, excluded paths) for the rows under the exclusion patterns."""
    counted = excluded = 0
    paths = []
    for path, added, deleted in rows:
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns):
            excluded += added
            paths.append(path)
        else:
            counted += added
    return counted, excluded, sorted(paths)


def limit_for(values, branch, title):
    """The kind limit when branch and title both hold a key of checks.size_budget_kinds, else the flat budget."""
    kinds = values['checks']['size_budget_kinds']
    match = TITLE.match(title) if title is not None else None
    if branch is not None and match and match.group(1) == branch.split('/', 1)[0]:
        return kinds.get(match.group(1), values['checks']['size_budget'])
    return values['checks']['size_budget']


def run(worktree, base, head, branch=None, title=None):
    for name, value in (('--base', base), ('--head', head)):
        if not COMMIT_ID.fullmatch(value):
            raise Cannot('%s: expected a 40-hex commit id' % name)
    if subprocess.run(['git', '-C', worktree, 'merge-base', '--is-ancestor', base, head],
                      capture_output=True, check=False).returncode:
        raise Cannot('base %s is not an ancestor of head %s' % (base[:12], head[:12]))
    try:
        values, _ = profile.load_at(worktree, base)
    except profile.Refusal as error:
        raise Cannot('profile at the base: %s' % error) from None
    if not values['checks']['size_budget']:
        raise Cannot('checks.size_budget is 0 in the profile at the base: no budget is set')
    limit = limit_for(values, branch, title)
    counted, excluded, paths = measure(changed(worktree, base, head), values['checks']['size_moved_tests'])
    return {'changed': counted, 'excluded': excluded, 'limit': limit, 'excluded_paths': paths}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='size_budget.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--worktree', default='.')
    parser.add_argument('--branch')
    parser.add_argument('--title')
    args = parser.parse_args(argv)
    try:
        result = run(args.worktree, args.base, args.head, args.branch, args.title)
    except Cannot as error:
        print('size budget check failed: %s' % error, file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    if result['changed'] > result['limit']:
        print('size budget: %d changed lines over the limit of %d' % (result['changed'], result['limit']),
              file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
