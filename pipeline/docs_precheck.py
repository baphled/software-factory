#!/usr/bin/env python3
"""docs_precheck.py WORKTREE BASE: fast, deterministic checks on the staged markdown, before the full preflight.

Fails (exit 1) on added non-table lines over the profile's limit; never on a table row, a fenced block or one long
word or link (MD013, not strict). Warns on cited file:line references that do not exist and on pull request
numbers that are not on the base. The limit, the citation grammar (the file is group 1 and the line group 2), the
pull request numbering and the base's name are the profile's `[docs]` table (pipeline/profile.py, read from the
reviewed commit of the worktree's repository); a citation pattern with fewer than two groups checks nothing and
says so. A project without a profile gets no verdict (exit 4, naming the fix). Saves the ~8 minute ship cycle a
long line costs."""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

USAGE = 'usage: docs_precheck.py WORKTREE BASE'


def git(worktree, *args):
    return subprocess.run(['git', '-C', worktree, *args], capture_output=True, text=True).stdout


def added_lines(worktree, base, name):
    """The staged additions of one markdown file as (text, fenced) pairs; a fence marker is toggled, not checked."""
    fence = False
    for line in git(worktree, 'diff', '--cached', '-U0', base, '--', name).splitlines():
        if not line.startswith('+') or line.startswith('+++'):
            continue
        text = line[1:]
        if text.lstrip().startswith('```'):
            fence = not fence
            continue
        yield text, fence


def cited_files(worktree, path):
    """The tracked files a cited path names: ls-files may match more than one (pkg/a.py and x/pkg/a.py)."""
    return [candidate for candidate in git(worktree, 'ls-files', '--', '*%s' % path).split()
            if candidate.endswith(path)]


def line_counts(worktree, files):
    counts = []
    for candidate in files:
        try:
            with open(os.path.join(worktree, candidate)) as handle:
                counts.append(len(handle.read().splitlines()))
        except OSError:
            pass
    return counts


def check(worktree, base, docs):
    """(files, over-long lines, warnings): what the staged markdown gets under the profile's rules.

    The grammars have a contract: in docs.citation the file is group 1 and the line group 2, in docs.pr_number the
    number is group 1. A grammar that cannot honour it is reported once and checks nothing; a match whose line or
    number is not a number is no citation and no pull request.
    """
    bad, warn, numbers = [], [], set()
    limit = docs['columns']
    citation, pr_number = re.compile(docs['citation']), re.compile(docs['pr_number'])
    if citation.groups < 2:
        warn.append('docs.citation in the profile has fewer than 2 capturing groups; file:line citations are '
                    'not checked')
    if pr_number.groups < 1:
        warn.append('docs.pr_number in the profile has no capturing group; pull request numbers are not checked')
    files = [name for name in git(worktree, 'diff', '--cached', '--name-only', '--diff-filter=AM', base).split()
             if name.endswith('.md')]
    for name in files:
        for text, fence in added_lines(worktree, base, name):
            # MD013 (non-strict): a line over the limit is fine when no whitespace follows the limit's column.
            if not fence and len(text) > limit and not text.lstrip().startswith('|') and ' ' in text[limit:]:
                bad.append('%s: %d cols: %s' % (name, len(text), text[:70]))
            if pr_number.groups:
                numbers.update(match.group(1) for match in pr_number.finditer(text) if (match.group(1) or '').isdigit())
            if citation.groups < 2:
                continue
            for match in citation.finditer(text):
                path, cited = match.group(1), match.group(2)
                if not (cited or '').isdigit():  # an optional group that stayed empty is no citation
                    continue
                line = int(cited)
                found = cited_files(worktree, path)
                if not found:
                    warn.append('%s: cited file not found: %s' % (name, path))
                    continue
                counts = line_counts(worktree, found)
                if counts and line > max(counts):
                    warn.append('%s: %s:%d beyond the file (%d lines)' % (name, path, line, max(counts)))
    for number in sorted(numbers, key=int):
        if not git(worktree, 'log', base, '--oneline', '-1', '--grep=(#%s)' % number).strip():
            warn.append("PR #%s is not on %s (fine for an open PR; check the wording says 'in review')"
                        % (number, docs['base_name']))
    return files, bad, warn


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    worktree, base = argv
    try:
        loaded = profile.load(worktree)
    except (profile.Refusal, OSError) as error:
        print('docs_precheck: %s' % error, file=sys.stderr)
        return profile.REFUSED
    files, bad, warn = check(worktree, base, loaded['docs'])
    for warning in warn:
        print('docs_precheck warning:', warning)
    if bad:
        print('docs_precheck FAILED: lines over %d columns (MD013):' % loaded['docs.columns'])
        for line in bad:
            print('  ', line)
        return 1
    print('docs_precheck ok (%d markdown files)' % len(files))
    return 0


if __name__ == '__main__':
    sys.exit(main())
