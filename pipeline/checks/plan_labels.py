#!/usr/bin/env python3
"""plan_labels.py: check that a plan, a job or attempt name and a branch carry a plain label, never a bare code.

  plan_labels.py --kinds WORDS (--plan FILE | --name NAME | --branch NAME | --current [--worktree DIR])

WORDS are the kind words (`checks.label_kinds`: lower-case words of letters and digits, space separated); none is
held here. A label is a kind word, then two or more words joined by `-`, each `[a-z][a-z0-9]*`, at least two of them
letters only: `fix-slug-never-guessed`. A title or packet heading is `<label>` or `<label>: <text>`; a requirement
row's second cell starts `<label>: `. --plan refuses a plan whose title (`# ID — ...`), any packet heading
(`### ID — ...`) or any requirement row (`| REQ-X-NN | ...`) lacks a label, or whose first mention of its plan id, a
packet id or a requirement id (outside the front matter and code fences) is on a line without that code's label;
the codes are read from the plan, never listed here. --name refuses a job or attempt name (an optional `YYYY-MM-DD-`
prefix) that is no label; --branch and --current (the branch checked out in --worktree, default here) refuse a
branch that is not `<kind>/<description>`, one slash. A `\\r` in a plan and a fence that never closes are faults.
Standard library and `git` (for --current) only; no home, no network.

Exits: 0 (one OK line on stdout); 1 (one line on stderr per fault, `line N: ...`, after the whole input is read);
2 the check cannot run: empty or malformed kinds, an unreadable plan, no option or two, a detached HEAD.
"""
import argparse
import re
import subprocess
import sys

WORD = re.compile(r'[a-z][a-z0-9]*')
LETTERS = re.compile(r'[a-z]+')
LABEL = re.compile(r'[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)+')
DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}-')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
TITLE = re.compile(r'^# (\S+) \u2014 (.*)$')
HEADING = re.compile(r'^### (\S+) \u2014 (.*)$')
ROW = re.compile(r'^\| (REQ-[A-Z0-9]+-[0-9]{2,3}) \| (.*)$')


def parse_kinds(text):
    """The kind words of TEXT; ValueError when there are none or one is not `[a-z][a-z0-9]*`."""
    words = text.split(' ')
    words = [word for word in words if word]
    if not words:
        raise ValueError('the kind words are empty')
    for word in words:
        if not WORD.fullmatch(word):
            raise ValueError('a kind word is lower-case letters and digits, starting with a letter: %r' % word)
    return tuple(words)


def is_label(text, kinds):
    """Whether the whole of TEXT is a label of the grammar."""
    if not LABEL.fullmatch(text):
        return False
    kind, *words = text.split('-')
    return kind in kinds and len(words) >= 2 and sum(1 for word in words if LETTERS.fullmatch(word)) >= 2


def label(text, kinds):
    """The label at the start of TEXT (alone, or before `: `), or None."""
    found = LABEL.match(text)
    if not found or text[found.end():] not in ('',) and not text[found.end():].startswith(':'):
        return None
    return found[0] if is_label(found[0], kinds) else None


def check_name(name, kinds):
    """The faults of a job or attempt NAME: a list of `(line, fault)`."""
    body = name[len(DATE.match(name)[0]):] if DATE.match(name) else name
    if is_label(body, kinds):
        return []
    return [(1, 'name %r is not `<kind>-<word>-<word>...` with a kind of %s and two or more plain words'
             % (name, ' '.join(kinds)))]


def check_branch(branch, kinds):
    """The faults of a BRANCH name: it is `<kind>/<description>`, one slash, the description two or more words."""
    kind, slash, description = branch.partition('/')
    if slash and '/' not in description and kind in kinds and is_label(kind + '-' + description, kinds):
        return []
    return [(1, 'branch %r is not `<kind>/<word>-<word>...` with a kind of %s and two or more plain words'
             % (branch, ' '.join(kinds)))]


def _blank(lines):
    """LINES with the front matter and every fenced block (markers included) blanked, and the faults of a fence."""
    kept, faults, opened = list(lines), [], None
    if kept and kept[0] == '---':
        for number in range(1, len(kept)):
            if kept[number] == '---':
                kept[:number + 1] = [''] * (number + 1)
                break
    for number, line in enumerate(lines):
        match = FENCE.match(line) if kept[number] != '' or opened else None
        if opened is None and match and not (match[1][0] == '`' and '`' in match[2]):
            opened = (number, match[1])
        elif opened and match and match[1][0] == opened[1][0] and len(match[1]) >= len(opened[1]) \
                and not match[2].strip():
            kept[opened[0]:number + 1] = [''] * (number + 1 - opened[0])
            opened = None
    if opened:
        faults.append((opened[0] + 1, 'a code fence never closes'))
        kept[opened[0]:] = [''] * (len(kept) - opened[0])
    return kept, faults


def check_plan(text, kinds):
    """The faults of a plan TEXT: a list of `(line, fault)`, in line order."""
    lines = text.split('\n')
    faults = [(number + 1, 'a carriage return (\\r): the plan must use \\n line ends')
              for number, line in enumerate(lines) if '\r' in line]
    if faults:
        return faults
    kept, faults = _blank(lines)
    codes = {}  # code -> (its label, or None)
    title = next((number for number, line in enumerate(kept) if line.startswith('# ')), None)
    if title is None or not TITLE.match(kept[title]):
        faults.append((1 if title is None else title + 1, 'no title of the form `# ID \u2014 <label>: text`'))
    for number, line in enumerate(kept):
        match = (TITLE.match(line) if number == title else None) or HEADING.match(line)
        cell = match[2] if match else None
        if not match:
            match = ROW.match(line)
            cell = match[2] if match else None
            kind = 'requirement row'
        else:
            kind = 'title' if number == title else 'packet heading'
        if not match:
            continue
        found = label(cell, kinds)
        if found is None or (kind == 'requirement row' and not cell.startswith(found + ': ')):
            faults.append((number + 1, '%s %s has no plain label (`<kind>-<word>-<word>`, then `: text`)'
                           % (kind, match[1])))
            found = None
        codes.setdefault(match[1], found)
    for code, found in codes.items():
        mention = re.compile(r'(?<![A-Za-z0-9_-])' + re.escape(code) + r'(?![A-Za-z0-9_-])')
        first = next((number for number, line in enumerate(kept) if mention.search(line)), None)
        if found and first is not None and found not in kept[first]:
            faults.append((first + 1, 'the first mention of %s has no label: write %s beside it' % (code, found)))
    return sorted(set(faults))


def current(worktree):
    """The branch checked out in WORKTREE (or here)."""
    argv = ['git'] + (['-C', worktree] if worktree else []) + ['symbolic-ref', '--quiet', '--short', 'HEAD']
    try:
        done = subprocess.run(argv, capture_output=True, check=False)
    except OSError as error:
        raise ValueError('git cannot run: %s' % error) from None
    name = done.stdout.decode('utf-8', 'replace').strip()
    if done.returncode or not name:
        raise ValueError('no branch is checked out in %s (a detached HEAD, or not a repository)' % (worktree or 'here'))
    return name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--kinds', required=True, help='the kind words (checks.label_kinds)')
    parser.add_argument('--plan', help='a plan file')
    parser.add_argument('--name', help='a job or attempt name')
    parser.add_argument('--branch', help='a branch name')
    parser.add_argument('--current', action='store_true', help='the branch checked out here')
    parser.add_argument('--worktree', help='with --current: the folder to read the branch from')
    args = parser.parse_args(argv)
    try:
        kinds = parse_kinds(args.kinds)
        chosen = [option for option in (args.plan, args.name, args.branch) if option is not None] + \
            (['current'] if args.current else [])
        if len(chosen) != 1:
            raise ValueError('give exactly one of --plan, --name, --branch and --current')
        if args.worktree is not None and not args.current:
            raise ValueError('--worktree goes with --current')
        if args.plan is not None:
            try:
                with open(args.plan, 'rb') as handle:
                    faults = check_plan(handle.read().decode('utf-8'), kinds)
            except (OSError, UnicodeDecodeError) as error:
                raise ValueError('the plan cannot be read: %s' % error) from None
            subject = args.plan
        elif args.name is not None:
            faults, subject = check_name(args.name, kinds), args.name
        else:
            subject = args.branch if args.branch is not None else current(args.worktree)
            faults = check_branch(subject, kinds)
    except ValueError as error:
        print('plan labels: %s' % ' '.join(str(error).split()), file=sys.stderr)
        return 2
    for number, fault in faults:
        print('line %d: %s' % (number, fault), file=sys.stderr)
    if faults:
        return 1
    print('Plain labels OK: %s' % subject)
    return 0


if __name__ == '__main__':
    sys.exit(main())
