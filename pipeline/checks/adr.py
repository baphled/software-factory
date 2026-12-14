#!/usr/bin/env python3
"""adr.py: an accepted decision is frozen. Compares the ADR folder of --base with that of --head, by commit.

  adr.py --base SHA [--head REV] [--worktree DIR]
  adr.py --write-log [--head REV] [--worktree DIR]

SHA is a 40-hex commit id; REV defaults to HEAD; DIR (the current folder by default) is the top level of a worktree.
The folder is the profile's `adr.dir` and the column limit its `docs.columns`, both read at SHA through `profile.load_at`,
so a change cannot move the folder or loosen the rules that judge it. Every ADR is a blob of the base or of REV's tree:
the index and the working files are never read. What REV may do depends on the ADR at the base:
- absent: add it as proposed, accepted or rejected, with one Status line (a bullet before the first `## ` heading) and a
  number no other ADR has at REV;
- proposed: change any line, and become accepted or rejected; it is never deleted or renamed;
- accepted: change the Status line only, to deprecated or `superseded by ADR-NNNN` (written plain or with ADR-NNNN a link
  to that file), the other ADR being another one, tracked at REV and accepted there;
- rejected, deprecated or superseded: change nothing.
Anything else fails naming the file and, for an edit, the first line: a deletion or rename of any ADR, an ADR that is not a
regular file (a link or a submodule, at either end), two files with one number, and any entry of the folder that is not
`template.md`, `README.md` or `NNNN-title.md` (a sub-folder too). A new ADR, or a proposed one whose first heading changes,
fails when its log line, `* [ADR-NNNN](file) - title - [superseded by ADR-NNNN]`, is longer than `docs.columns`.
Lines are compared without line endings and trailing spaces; a status is read case-blind with a trailing `<!-- ... -->`
dropped. The decision log is the folder's `README.md`: between its `<!-- toc -->` and `<!-- tocstop -->` lines, one line per
ADR at REV, sorted by number, `* [ADR-NNNN](file) - first heading - [plain status]` (a file name holding `)` in angle
brackets). The gate fails a log block at REV that differs from that, naming the log and its first differing line; a folder
with no README.md at the base or at REV has no log to judge, and a README.md that was at the base is not deleted.
`--write-log` rewrites that block in DIR's README.md (and nothing else) for the ADRs at REV, with the folder and column limit
of the profile at REV; it refuses (exit 1, nothing written) a README.md that is missing or has no marker pair, an ADR
without exactly one Status line, and a line longer than `docs.columns`. Not checked here: the Date line of a new ADR.

Exits: 0 allowed, or REV is an ancestor of SHA (nothing on top of the base; prints so); 1 a rule broken, or the check cannot
be made from the data (no `adr.dir` at the base, a profile the loader refuses, a short or unknown id, REV unknown or neither
ahead of nor behind SHA: rebase onto the base); 2 usage or cannot start (argparse error, DIR not the top level of a worktree,
`git` not found). Prints one JSON line `{"adrs": N}` when the rules were evaluated and each problem on stderr. `status_of(text)`
is the plain, lower-case status of a document with exactly one Status line (None otherwise). Writes nothing; every git call
is `git -C DIR` without the GIT_DIR family, so a trusted run (a copy of this file beside `profile.py`) judges DIR. Standard
library and `git`; no home, no network. As a gate: `ADR_GATE_REPOSITORY` and `ADR_GATE_INSTALLED` in `profile.py`.
"""
import argparse
import os
import posixpath
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import profile  # noqa: E402  (the factory's loader; found beside this folder, not the standard library's)

COMMIT_ID = re.compile(r'[0-9a-f]{40}')
NAME = re.compile(r'([0-9]{4})-.+\.md')
KEEP = ('template.md', 'README.md')
REGULAR = ('100644', '100755')
STATUS = re.compile(r'\s*[-*]\s+Status:\s*(.*)', re.I)
COMMENT = re.compile(r'\s*<!--.*?-->\s*$')
SUPERSEDED = re.compile(r'superseded by (?:ADR-([0-9]{4})|\[ADR-([0-9]{4})\]\(<?(.*?)>?\))', re.I)
SUPERSEDED_PLAIN = re.compile(r'superseded by ADR-([0-9]{4})')
LONGEST = 'superseded by ADR-0000'
TOC, TOCSTOP = '<!-- toc -->', '<!-- tocstop -->'


class Cannot(Exception):
    """The check cannot be made from the data: exit 1, never a pass."""


class Start(Exception):
    """The check cannot start: exit 2."""


def git(worktree, *args):
    try:
        return profile.git(*args, cwd=worktree)
    except FileNotFoundError:
        raise Start('git was not found on PATH') from None


def entry(name, title, status):
    """The log line of ADR file `name`."""
    return '* [ADR-%s](%s) - %s - [%s]' % (name[:4], '<%s>' % name if ')' in name else name, title, status)


def lines_of(text):
    return [line.rstrip(' \r') for line in text.split('\n')][:-1] if text.endswith('\n') else [line.rstrip(' \r') for line in text.split('\n')]


def status_lines(lines):
    """[(line number, plain status, link target or None)] of the Status bullets before the first `## ` heading."""
    found = []
    for number, line in enumerate(lines, 1):
        if line.startswith('## '):
            break
        match = STATUS.fullmatch(line)
        if match:
            value = COMMENT.sub('', match.group(1)).strip()
            linked = SUPERSEDED.fullmatch(value)
            found.append((number, 'superseded by ADR-' + (linked.group(1) or linked.group(2)) if linked else value.lower(),
                          linked.group(3) if linked else None))
    return found


def status_of(text):
    """The plain, lower-case status of `text` when it has exactly one Status line, else None."""
    found = status_lines(lines_of(text))
    return found[0][1] if len(found) == 1 else None


def title_of(lines):
    return next((line.lstrip('#').strip() for line in lines if re.match(r'#{1,6}\s', line)), '')


def first_difference(old, new, skip=None):
    """The 1-based number of the first line that differs (not `skip`), or the length past the shorter one."""
    return next((i for i, (a, b) in enumerate(zip(old, new), 1) if a != b and i != skip), min(len(old), len(new)) + 1)


def entries(worktree, commit, folder):
    """{name: (mode, git type, object id)} of the entries directly in `folder` at `commit`."""
    done = git(worktree, 'ls-tree', '-z', commit, '--', folder + '/')
    if done.returncode:
        raise Cannot('git ls-tree failed: %s' % profile.last_line(done.stderr))
    out = {}
    for row in done.stdout.split(b'\0'):
        if row:
            meta, name = row.decode('utf-8', 'surrogateescape').split('\t', 1)
            mode, kind, blob = meta.split(' ')
            out[posixpath.relpath(name, folder)] = (mode, kind, blob)
    return out


def judge(read, folder, base, head, columns):
    """The problems of the change from the entries `base` to the entries `head`; `read(id)` is a blob's text."""
    problems = []

    def bad(name, why, line=None):
        problems.append('%s/%s%s: %s' % (folder, name, ':%d' % line if line else '', why))

    adrs = lambda tree: sorted(name for name in tree if NAME.fullmatch(name))  # noqa: E731
    for name, (mode, _kind, _blob) in sorted(head.items()):
        if not (NAME.fullmatch(name) or name in KEEP):
            bad(name, 'not template.md, README.md or NNNN-title.md: nothing in %s may sit outside the ADR rules' % folder)
        elif mode not in REGULAR:
            bad(name, 'not a regular file (mode %s)' % mode)
    for name in adrs(base):
        if base[name][0] not in REGULAR:
            bad(name, 'not a regular file at the base (mode %s)' % base[name][0])
    numbers = {}
    for name in adrs(head):
        numbers.setdefault(name[:4], []).append(name)
    for number, names in sorted(numbers.items()):
        if len(names) > 1:
            bad(names[0], 'shares the number %s with %s' % (number, ', '.join(names[1:])))
    text = {name: read(head[name][2]) for name in adrs(head) if head[name][0] in REGULAR}
    state = {name: status_of(data) for name, data in text.items()}

    def log_line(name, lines):
        line = entry(name, title_of(lines), LONGEST)
        if len(line) > columns:
            bad(name, 'its log line would be %d columns, over docs.columns %d: use a shorter title or file name' % (
                len(line), columns))

    def one_status(name, lines, allowed):
        found = status_lines(lines)
        if len(found) != 1:
            bad(name, 'no Status line before the first ## heading' if not found else 'more than one Status line',
                found[1][0] if found else None)
        elif found[0][1] not in allowed:
            bad(name, 'status %r: expected %s' % (found[0][1], ' or '.join(allowed)), found[0][0])
        else:
            return found[0]
        return None

    def supersede(name, status, target, line):
        other = [n for n in adrs(head) if n[:4] == SUPERSEDED_PLAIN.fullmatch(status).group(1)]
        if other == [name] or not other:
            bad(name, 'superseded by %s: %s' % (status[-8:], 'itself' if other else 'not tracked'), line)
        elif state.get(other[0]) != 'accepted':
            bad(name, '%s is not accepted at the new commit' % other[0], line)
        elif target is not None and target.removeprefix('./') != other[0]:
            bad(name, 'the link %s must point at %s' % (target, other[0]), line)

    for name in sorted(set(adrs(base)) | set(adrs(head))):
        old, new = base.get(name), head.get(name)
        if new is None:
            bad(name, 'deleted or renamed: an ADR is never removed')
        elif new[0] not in REGULAR or (old and old[0] not in REGULAR):
            continue  # reported above
        elif old is None:
            if one_status(name, lines_of(text[name]), ('proposed', 'accepted', 'rejected')):
                log_line(name, lines_of(text[name]))
        elif old[2] != new[2] and lines_of(read(old[2])) != lines_of(text[name]):
            before, after = lines_of(read(old[2])), lines_of(text[name])
            kind, found = status_of(read(old[2])), status_lines(after)
            if kind == 'proposed':
                if one_status(name, after, ('proposed', 'accepted', 'rejected')) and title_of(before) != title_of(after):
                    log_line(name, after)
            elif kind != 'accepted' or len(before) != len(after) or len(found) != 1:
                word = kind or 'malformed'
                bad(name, '%s %s ADR is frozen' % ('an' if word[0] in 'aeiou' else 'a', word), first_difference(before, after))
            else:
                at = status_lines(before)[0][0]
                if first_difference(before, after, at) <= len(before):
                    bad(name, 'an accepted ADR changes its Status line only', first_difference(before, after, at))
                elif SUPERSEDED_PLAIN.fullmatch(found[0][1]):
                    supersede(name, found[0][1], found[0][2], at)
                elif found[0][1] != 'deprecated':
                    bad(name, 'an accepted ADR becomes deprecated or superseded, not %r' % found[0][1], at)
    return problems


def start(worktree):
    if not os.path.isdir(worktree):
        raise Start('--worktree %s is not a directory' % worktree)
    done = git(worktree, 'rev-parse', '--show-toplevel')
    if done.returncode or os.path.realpath(done.stdout.decode('utf-8', 'surrogateescape').strip()) != os.path.realpath(worktree):
        raise Start('--worktree %s is not the top level of a git worktree' % worktree)


def commit_of(worktree, rev):
    done = git(worktree, 'rev-parse', '--verify', '--quiet', rev + '^{commit}')
    if done.returncode:
        raise Cannot('--head %s is not a commit' % rev)
    return done.stdout.decode().strip()


def reader(worktree):
    def read(blob):
        shown = git(worktree, 'cat-file', 'blob', blob)
        if shown.returncode:
            raise Cannot('git cat-file failed: %s' % profile.last_line(shown.stderr))
        return shown.stdout.decode('utf-8', 'replace')
    return read


def log_of(folder, tree, read):
    """The log lines of the ADRs of `tree`, by number."""
    out = []
    for name in sorted(name for name in tree if NAME.fullmatch(name) and tree[name][0] in REGULAR):
        data = read(tree[name][2])
        if status_of(data) is None:
            raise Cannot('%s/%s: not exactly one Status line: it cannot be logged' % (folder, name))
        out.append(entry(name, title_of(lines_of(data)), status_of(data)))
    return out


def markers(lines):
    """(toc index, tocstop index) of the log block's two marker lines, or None."""
    top = next((i for i, line in enumerate(lines) if line == TOC), None)
    stop = next((i for i, line in enumerate(lines) if line == TOCSTOP and top is not None and i > top), None)
    return None if stop is None else (top, stop)


def check_log(folder, base, tree, read):
    """The problems of the log at `tree`: README.md is the log; with none at either end there is nothing to judge."""
    path = folder + '/README.md'
    if 'README.md' not in tree:
        return [path + ': deleted: the log is part of the folder'] if 'README.md' in base else []
    lines, want = lines_of(read(tree['README.md'][2])), log_of(folder, tree, read)
    found = markers(lines)
    if not found:
        return ['%s: no %s and %s lines: add them, then run adr.py --write-log' % (path, TOC, TOCSTOP)]
    have = lines[found[0] + 1:found[1]]
    if have == want:
        return []
    at = first_difference(have, want) - 1
    return ['%s:%d: the log differs from adr.py --write-log: found %r, expected %r: run adr.py --write-log' % (
        path, found[0] + 2 + at, have[at] if at < len(have) else '(nothing)', want[at] if at < len(want) else '(nothing)')]


def write_log(worktree, rev):
    """Rewrite the log block of DIR's README.md for the ADRs at `rev`; Cannot, with nothing written, when it cannot."""
    head = commit_of(worktree, rev)
    try:
        values, _ = profile.load_at(worktree, head)
    except profile.Refusal as error:
        raise Cannot('profile at %s: %s' % (rev, error)) from None
    folder = values['adr']['dir']
    if not folder:
        raise Cannot('the profile at %s sets no adr.dir: nothing to write' % rev)
    want = log_of(folder, entries(worktree, head, folder), reader(worktree))
    for line in want:
        if len(line) > values['docs']['columns']:
            raise Cannot('%r is %d columns, over docs.columns %d: use a shorter title or file name' % (
                line, len(line), values['docs']['columns']))
    path = os.path.join(worktree, folder, 'README.md')
    if os.path.islink(path) or not os.path.isfile(path):
        raise Cannot('%s/README.md is not a regular file: the log cannot be written' % folder)
    with open(path, encoding='utf-8', newline='') as handle:
        old = handle.read().splitlines(keepends=True)
    found = markers([line.rstrip(' \r\n') for line in old])
    if not found:
        raise Cannot('%s/README.md has no %s and %s lines: nothing written' % (folder, TOC, TOCSTOP))
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        handle.write(''.join(old[:found[0] + 1] + [line + '\n' for line in want] + old[found[1]:]))
    return len(want)


def run(worktree, base, rev):
    """(message, problems, adr count): the verdict of the change base..rev; Cannot when it cannot be made."""
    if not COMMIT_ID.fullmatch(base):
        raise Cannot('--base: expected a 40-hex commit id')
    head = commit_of(worktree, rev)
    if git(worktree, 'cat-file', '-e', base + '^{commit}').returncode:
        raise Cannot('base %s is not a commit here: fetch it' % base[:12])
    if git(worktree, 'merge-base', '--is-ancestor', base, head).returncode:
        if git(worktree, 'merge-base', '--is-ancestor', head, base).returncode == 0:
            return 'nothing on top of the base: %s is behind %s' % (head[:12], base[:12]), [], 0
        raise Cannot('%s and the base %s have diverged: rebase onto the base' % (head[:12], base[:12]))
    try:
        values, _ = profile.load_at(worktree, base)
    except profile.Refusal as error:
        raise Cannot('profile at the base: %s' % error) from None
    folder = values['adr']['dir']
    if not folder:
        raise Cannot('the profile at the base sets no adr.dir: nothing to check')

    read, tree, before = reader(worktree), entries(worktree, head, folder), entries(worktree, base, folder)
    problems = judge(read, folder, before, tree, values['docs']['columns'])
    return '', problems or check_log(folder, before, tree, read), sum(1 for name in tree if NAME.fullmatch(name))


def main(argv=None):
    parser = argparse.ArgumentParser(prog='adr.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--base')
    parser.add_argument('--write-log', action='store_true')
    parser.add_argument('--head', default='HEAD')
    parser.add_argument('--worktree', default='.')
    args = parser.parse_args(argv)
    if args.write_log == bool(args.base):
        parser.error('exactly one of --base and --write-log')
    try:
        start(args.worktree)
        if args.write_log:
            print('{"log": %d}' % write_log(args.worktree, args.head))
            return 0
        message, problems, count = run(args.worktree, args.base, args.head)
    except Start as error:
        print('adr check cannot start: %s' % error, file=sys.stderr)
        return 2
    except Cannot as error:
        print('adr check failed: %s' % error, file=sys.stderr)
        return 1
    if message:
        print(message)
        return 0
    print('{"adrs": %d}' % count)
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
