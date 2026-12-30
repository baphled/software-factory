#!/usr/bin/env python3
"""check_record.py ATTEMPTDIR HEAD BASE: exit 0 only when ATTEMPTDIR/check.md is a pass for this change.

open-pr.sh and attest.sh call it and stop on 1; nothing (no variable, no flag) skips it. The record passes when its
first line (after an optional front matter block) is exactly `pass`, and it holds a line `Head: <HEAD>`, or a line
`Patch-id: <id>` equal to the stable patch-id of `git diff BASE..HEAD` (a rebase moves the head, not the patch).
Any other state exits 1 with one line: missing, fail: <reason>, no Head line, wrong head, or patch changed.
Run in the worktree: the patch-id is read with git there."""
import os
import subprocess
import sys


def refuse(why):
    print("check record: " + why)
    return 1


def body_lines(text):
    lines = text.split('\n')
    if lines and lines[0].rstrip('\r') == '---':
        for i in range(1, len(lines)):
            if lines[i].rstrip('\r') == '---':
                return lines[i + 1:]
    return lines


def patch_id(base, head):
    try:
        diff = subprocess.run(['git', 'diff', base + '..' + head], capture_output=True, check=True).stdout
        out = subprocess.run(['git', 'patch-id', '--stable'], input=diff, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    words = out.split()
    return words[0].decode() if words else None


def main(argv):
    os.environ['GIT_NO_REPLACE_OBJECTS'] = '1'  # a replace ref must not change what a commit holds
    if len(argv) != 3:
        print('usage: check_record.py ATTEMPTDIR HEAD BASE', file=sys.stderr)
        return 2
    folder, head, base = argv
    path = os.path.join(folder, 'check.md')
    try:
        with open(path, encoding='utf-8-sig') as handle:
            lines = [line.rstrip('\r') for line in body_lines(handle.read())]
    except OSError:
        return refuse('missing: no check.md in %s (the independent check has not passed this change)' % folder)
    first = lines[0] if lines else ''
    if first.startswith('fail'):
        reason = first[5:].strip() if first.startswith('fail:') else ''
        return refuse('fail: ' + (reason or '(no reason given)'))
    if first != 'pass':
        return refuse('the first line of check.md is not pass or fail: <why>')
    heads = [line[len('Head: '):] for line in lines if line.startswith('Head: ')]
    ids = [line[len('Patch-id: '):] for line in lines if line.startswith('Patch-id: ')]
    if head and head in heads:
        return 0
    if ids:
        return 0 if patch_id(base, head) in ids else refuse('patch changed since the check (Patch-id differs)')
    if heads:
        return refuse('wrong head: the check was for %s, this is %s' % (heads[0], head))
    return refuse('no Head line (or Patch-id line) in check.md: it names no commit')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
