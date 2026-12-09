#!/usr/bin/env python3
"""budget.py: select a pull request's review budget from a policy file the project names, by validated change kind.

  budget.py --policy FILE [--at COMMIT] --prefix PREFIX --kinds "TYPE=BRANCHPREFIX ..." --title TITLE [--branch NAME]
            [--files]

The policy is `KEY=VALUE` lines (`#` comments and blank lines are skipped; no spaces around `=`; a key may not
repeat). The budget is the value of `PREFIX_LINES_<TYPE>` (`PREFIX_FILES_<TYPE>` with --files), else of
`PREFIX_LINES` (`PREFIX_FILES`); a value is a positive integer of at most six digits, with no leading zero. The
type is the conventional type of TITLE (`type(scope)!: subject`) and must be one --kinds names; with --branch the
branch's first path segment must be the branch prefix --kinds gives for that type, so a title cannot claim a kind
the branch does not. Without --branch (a push) the title alone decides. Neither a label nor a candidate file can
change a budget: --at COMMIT (a 40-hex id) reads the policy from that commit, not the working tree.
Prints the number. Standard library and `git` (for --at) only; no home, no network.

Exits: 0 a budget is selected; 1 the policy, the prefix, the map or the file cannot be used; 2 the subject cannot be
classified (no conventional type, a type the map lacks, or a title and branch that disagree), so a push job can skip
the pull-request-scoped gate while a pull request fails.
"""
import argparse
import re
import subprocess
import sys

TITLE = re.compile(r'^([a-z]+)(?:\([a-z0-9-]+\))?!?: .+')
POSITIVE = re.compile(r'[1-9][0-9]{0,5}\Z')
COMMIT_ID = re.compile(r'[0-9a-f]{40}')
MAX_BYTES = 1 << 20  # no policy file is read past this
PREFIX = re.compile(r'[A-Z][A-Z0-9_]*\Z')
KIND = re.compile(r'([a-z]+)=([a-z0-9-]+)\Z')


class ClassificationError(ValueError):
    """Subject-classification failure; push CI may skip only this class."""


def policy_text(path, at):
    """The policy file's text: from the working tree, or from commit `at`."""
    if at is None:
        with open(path, encoding='utf-8') as handle:
            text = handle.read(MAX_BYTES + 1)
        if len(text) > MAX_BYTES:
            raise ValueError('%s is larger than %d bytes' % (path, MAX_BYTES))
        return text
    if not COMMIT_ID.fullmatch(at):
        raise ValueError('--at %r: expected a 40-hex commit id' % at)
    if not path or path.startswith('/') or '..' in path.split('/'):
        raise ValueError('%r is not a path inside the repository' % path)
    done = subprocess.run(['git', 'show', '%s:%s' % (at, path)], capture_output=True, check=False)
    if done.returncode:
        raise ValueError('cannot read %s at %s: %s' % (path, at, done.stderr.decode('utf-8', 'replace').strip()))
    if len(done.stdout) > MAX_BYTES:
        raise ValueError('%s at %s is larger than %d bytes' % (path, at, MAX_BYTES))
    return done.stdout.decode('utf-8')


def policy_values(policy):
    """Parse the trusted budget policy, rejecting malformed or duplicate keys."""
    values = {}
    for line in policy.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if '=' not in line:
            raise ValueError('Malformed protected budget configuration')
        key, value = line.split('=', 1)
        if key in values:
            raise ValueError('Duplicate protected budget key: ' + key)
        values[key] = value
    return values


def parse_kinds(text):
    """{type: branch prefix} from `type=prefix` words; an empty, malformed or repeated entry is refused."""
    kinds = {}
    for word in text.split():
        found = KIND.match(word)
        if not found or found.group(1) in kinds:
            raise ValueError('the change kinds must be words type=branchprefix, once each: %r' % word)
        kinds[found.group(1)] = found.group(2)
    if not kinds:
        raise ValueError('the change kinds are empty')
    return kinds


def change_kind(title, kinds, branch=None):
    """Classify the subject and enforce title/branch change-type agreement."""
    match = TITLE.match(title)
    if not match or match.group(1) not in kinds:
        raise ClassificationError('Conventional change type is required')
    kind = match.group(1)
    if branch is not None and branch.split('/', 1)[0] != kinds[kind]:
        raise ClassificationError('PR title and branch change types disagree')
    return kind


def protected_budget(values, base_key, kind):
    """Resolve one budget family: per-kind override, else the kind default."""
    budget = values.get(base_key + '_' + kind.upper(), values.get(base_key))
    if budget is None or not POSITIVE.fullmatch(budget):
        raise ValueError('Invalid protected review budget for ' + kind)
    return int(budget)


def select(policy, base_key, kinds_text, title, branch=None):
    """The budget of one family (`PREFIX_LINES` or `PREFIX_FILES`) for the title's change kind."""
    kinds = parse_kinds(kinds_text)
    return protected_budget(policy_values(policy), base_key, change_kind(title, kinds, branch))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--policy', required=True, help='the budgets file (checks.budgets)')
    parser.add_argument('--at', help='read the policy file from this commit (40-hex)')
    parser.add_argument('--prefix', required=True, help='the policy keys\' common prefix (checks.budget_prefix)')
    parser.add_argument('--kinds', required=True, help='type=branchprefix words (checks.change_kinds)')
    parser.add_argument('--title', required=True)
    parser.add_argument('--branch')
    parser.add_argument('--files', action='store_true', help='select the changed-path budget, not changed lines')
    args = parser.parse_args(argv)
    try:
        if not PREFIX.match(args.prefix):
            raise ValueError('the budget prefix must be capitals, digits and underscores')
        family = args.prefix + ('_FILES' if args.files else '_LINES')
        print(select(policy_text(args.policy, args.at), family, args.kinds, args.title, args.branch))
    except ClassificationError as exc:
        print('PR review budget blocked: ' + str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print('PR review budget blocked: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
