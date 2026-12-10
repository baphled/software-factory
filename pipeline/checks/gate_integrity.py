#!/usr/bin/env python3
"""gate_integrity.py: list the changed hunks in test, CI and lint/runner-config paths and tag the suspect ones.

  gate_integrity.py --base SHA --head SHA --paths 'GLOB,GLOB,...'
  gate_integrity.py --base REF  --live    --paths 'GLOB,GLOB,...'

Read-only inventory for a reviewer: it never judges and never fails the change. --head compares the committed BASE..HEAD;
--live compares BASE with the working tree (staged, unstaged and untracked, ignored files left out) without a commit or
touching the index. Only paths matching a glob of --paths are read (a glob without `/` also matches the file name;
`*` matches across folders); the globs are the caller's (the profile's), none is built in and no setting comes from the environment (GIT_DIFF_OPTS is dropped so git's output is the one parsed).

Tags, one per changed line of a read path, printed as `file:line TAG text` (line: the new-side line, 0 for a removed file):
  RH-1  a test removed (`test(`, `it(`, `def test_`, `func Test`, ...) or disabled (`.skip`, `.only`, `xit`,
        `@pytest.mark.skip`, `t.Skip(`, ...)
  RH-2  a line removed from a lint or runner config file, or a rule loosened there (disable, ignore, exclude, off, warn)
  RH-3  a line removed from a CI workflow (a step or job key) or `continue-on-error`, `|| true`, `if: false` added
A final line `N hunks listed` counts the tagged lines. Standard library and `git` only; no home, no network.
Exits: 0 always once the arguments parse; 2 usage, or a base that is no commit.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys
import tempfile

TEST_REMOVED = re.compile(r'^\s*(?:(?:test|it|describe|specify)\(|(?:def|async def) test_|func Test|(?:It|Describe|Specify)\()')
TEST_DISABLED = re.compile(r'\.(?:skip|only)\b|\bx(?:it|describe|test)\(|@pytest\.mark\.(?:skip|xfail)|pytest\.skip\(|'
                           r'@unittest\.skip|\bt\.Skip(?:Now|f)?\(|@Disabled\b|\bPIt\(|\bXIt\(')
CONFIG_FILE = re.compile(r'(?:^|/)(?:\.golangci[^/]*|\.?eslintrc[^/]*|eslint\.config\.[a-z]+|\.flake8|ruff\.toml|\.ruff\.toml|'
                         r'pytest\.ini|tox\.ini|setup\.cfg|pyproject\.toml|\.shellcheckrc|\.markdownlint[^/]*|\.pre-commit-config\.yaml|'
                         r'tsconfig[^/]*\.json|(?:vitest|jest|playwright|vite)\.config\.[a-z]+|\.prettierrc[^/]*|\.hadolint\.ya?ml)$')
LOOSENED = re.compile(r'\b(?:disable|disabled|ignore|exclude|skip|nolint|noqa)\b|:\s*["\']?(?:off|warn|warning|0)["\']?\s*,?\s*$|'
                      r'=\s*["\']?(?:off|warn)["\']?\s*$|threshold|continue-on-error', re.I)
WORKFLOW = re.compile(r'(?:^|/)(?:\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.ya?ml)$')
CI_REMOVED = re.compile(r'^\s*-\s+(?:name|uses|run):|^ {1,4}[A-Za-z0-9_-]+:\s*$|^\s*(?:run|uses|needs|if):')
CI_RELAXED = re.compile(r'continue-on-error:\s*(?:true|\$\{\{)|\|\|\s*true\b|\bif:\s*(?:false|0)\s*$')
HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


def git(*args, cwd=None, env=None):
    env = {key: value for key, value in (os.environ if env is None else env).items() if key != 'GIT_DIFF_OPTS'}
    return subprocess.check_output(['git', *args], stderr=subprocess.PIPE, env=env, cwd=cwd)


def resolve(value):
    """A ref or commit id to a full SHA; an option is never a ref."""
    if value.startswith('-'):
        raise ValueError('%r is not a ref' % value)
    return git('rev-parse', '--verify', value + '^{commit}').strip().decode()


def live_tree():
    """A tree object of the full working state, written through a private index; the repository's own is untouched."""
    index = git('write-tree').strip().decode()
    git_dir = git('rev-parse', '--absolute-git-dir').strip().decode()
    top = git('rev-parse', '--show-toplevel').strip().decode()
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, 'live-index'), GIT_DIR=git_dir, GIT_WORK_TREE=top)
        git('read-tree', index, cwd=top, env=env)
        git('add', '-A', '--', cwd=top, env=env)
        return git('write-tree', cwd=top, env=env).strip().decode()


def wanted(path, globs):
    return any(fnmatch.fnmatchcase(path, glob) or ('/' not in glob and fnmatch.fnmatchcase(path.rsplit('/', 1)[-1], glob))
               for glob in globs)


def header_path(text, prefix, previous):
    """The path of a ---/+++ header (git quotes odd names and ends a name with a space by a TAB), or previous."""
    text = text.rstrip('\t')
    if text.startswith('"') and text.endswith('"'):
        text = re.sub(r'\\(["\\t])', lambda m: '\t' if m.group(1) == 't' else m.group(1), text[1:-1])
    return text[len(prefix):] if text.startswith(prefix) else previous


def changes(base, target):
    """Yield (path, kind, new line, text) for each added ('+') or removed ('-') line of base..target."""
    # Pin everything a .gitattributes or a diff.* setting could change: text diffs of every file, fixed a/ b/
    # prefixes and no fused hunks, so the parser below reads exactly what it expects.
    out = git('-c', 'core.quotepath=false', 'diff', '-U0', '--no-color', '--no-renames', '--no-ext-diff',
              '--ignore-submodules=none', '--text', '--no-textconv', '--src-prefix=a/', '--dst-prefix=b/',
              '--inter-hunk-context=0', '--no-relative', '--submodule=short',
              base, target, '--').decode('utf-8', 'replace')
    path, old_left, new_left, line = None, 0, 0, 0
    for row in out.split('\n'):
        if old_left <= 0 and new_left <= 0:
            if row.startswith('--- '):
                path = header_path(row[4:], 'a/', path)
            elif row.startswith('+++ '):
                path = header_path(row[4:], 'b/', path)
            else:
                found = HUNK.match(row)
                if found:
                    old_left = int(found.group(2) or 1) if found.group(2) != '0' else 0
                    new_left = int(found.group(4) or 1) if found.group(4) != '0' else 0
                    line = int(found.group(3))
            continue
        if row.startswith('-'):
            old_left -= 1
            yield path, '-', line, row[1:]
        elif row.startswith('+'):
            new_left -= 1
            yield path, '+', line, row[1:]
            line += 1


def tag(path, kind, text):
    """The tag of one changed line, or None."""
    if kind == '-' and TEST_REMOVED.search(text):
        return 'RH-1'
    if kind == '+' and TEST_DISABLED.search(text):
        return 'RH-1'
    code = text.strip()
    if not code:
        return None
    if WORKFLOW.search(path):
        if kind == '-' and CI_REMOVED.search(text):
            return 'RH-3'
        if kind == '+' and CI_RELAXED.search(text):
            return 'RH-3'
    if CONFIG_FILE.search(path) and not code.startswith(('#', '//', ';')):
        if kind == '-' or LOOSENED.search(text):
            return 'RH-2'
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head')
    parser.add_argument('--live', action='store_true', help='compare the working tree (staged+unstaged+untracked) with --base')
    parser.add_argument('--paths', required=True, help='comma-separated globs of the paths to read')
    args = parser.parse_args(argv)
    if args.live == bool(args.head):
        parser.error('give --head, or --live, not both and not neither')
    globs = [glob.strip() for glob in args.paths.split(',') if glob.strip()]
    if not globs:
        parser.error('--paths names no glob')
    try:
        base = resolve(args.base)
        target = live_tree() if args.live else resolve(args.head)
        rows = [row for row in changes(base, target) if row[0] and wanted(row[0], globs)]
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print('gate_integrity: ' + str(error), file=sys.stderr)
        return 2
    listed = 0
    for path, kind, line, text in rows:
        label = tag(path, kind, text)
        if label:
            listed += 1
            print('%s:%d %s %s' % (path, line, label, text.strip()[:120]))
    print('%d hunks listed' % listed)
    return 0


if __name__ == '__main__':
    sys.exit(main())
