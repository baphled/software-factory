#!/usr/bin/env python3
"""owner_decision.py FILE... [--proceeding] [--asked]: check the decision lines of a job's decide.md.

A decision is `Owner decision: <question>` or `Owner decision: none`. Until the next decision it holds exactly one
of `Default: <what the agent does>` and `Owner-only: <kind>` (a kind of KINDS). The agent proceeds on a default and
writes `Assumed: <default>, <YYYY-MM-DD>, session <id>`; an `Owner's answer:` wins. --proceeding also refuses a
default with neither `Assumed:` nor an answer, and an owner-only decision with no answer (it stops). KINDS and
RESERVED are the one lists of owner-only stops, repeated on workflow/stages/01-decide.md (its spec compares).
The ask gate: in a job folder dated after ASK_FROM (2026-12-26, the commit's day) each decision other than none
needs an entry for its question in the asked.md beside its decide.md (pipeline/ask_gate.py's record): one saying
`next: ask: owner`, or, when every entry says `next: answered`, an `Owner's answer:` line of its own. --asked
reports only these faults (the lint). Exits: 0; 1 (`FILE: line N: ...` per fault on stderr); 2 a file cannot be
read, asked.md too, before any fault.
"""
import argparse, os, re, sys

KINDS = ('secret', 'login', 'physical', 'outward', 'scope', 'owner-reserved')
RESERVED = ('App creation', 'branch protection', 'the project list', 'a size exception', 'a policy pin',
            'generating or rotating a key', 'setting release.auto', 'setting release.live_checkout',
            'the content of RELEASE-SETS.json', 'a hand edit of the live checkout')
REQUIRED = ('App creation', 'branch protection', 'project list', 'size exception', 'policy pin',
            'generating or rotating a key', 'release.auto', 'release.live_checkout')
ASSUMED = re.compile(r'\S.*, [0-9]{4}-[0-9]{2}-[0-9]{2}, session \S+$')
ASK_FROM = '2026-12-26'  # the day of the commit that adds it; job folders dated after it are judged


def list_faults(kinds, reserved):
    """The faults of the two lists: a kind or required act missing, an act that names signing or the key."""
    faults = ['KINDS lacks %s' % k for k in ('secret', 'login', 'physical', 'outward', 'scope', 'owner-reserved')
              if k not in kinds]
    faults += ['RESERVED lacks %s' % r for r in REQUIRED if not any(r in act for act in reserved)]
    return faults + ['RESERVED holds %r' % a for a in reserved if 'signing' in a.lower() or 'using the key' in a.lower()]


def faults_of(lines, proceeding):
    """The (line number, message) faults of the decisions in LINES."""
    starts = [n for n, line in enumerate(lines) if line.startswith('Owner decision:')]
    found = []
    for i, start in enumerate(starts):
        if lines[start].split(':', 1)[1].strip().lower().rstrip('.') == 'none':
            continue
        body = lines[start + 1:(starts[i + 1] if i + 1 < len(starts) else len(lines))]

        def get(key):
            return [(start + 2 + j, t.split(':', 1)[1].strip()) for j, t in enumerate(body) if t.startswith(key + ':')]
        default, only, assumed, answer = get('Default'), get('Owner-only'), get('Assumed'), get("Owner's answer")
        here = start + 1
        if bool(default) == bool(only):
            found.append((here, 'a decision holds exactly one of a Default: and an Owner-only: line'))
        found += [(n, 'Default: names nothing') for n, t in default if not t]
        found += [(n, 'Owner-only: %r is not a kind of %s' % (t, ', '.join(KINDS))) for n, t in only if t not in KINDS]
        found += [(n, 'Assumed: is `<default>, <YYYY-MM-DD>, session <id>`') for n, t in assumed if not ASSUMED.match(t)]
        if proceeding and not any(t for _, t in answer):
            if default and not assumed:
                found.append((here, 'a default needs an Assumed: line (or an answer) before the agent proceeds'))
            if only:
                found.append((here, 'an owner-only decision waits for its Owner\'s answer:'))
    return found


def unasked(path, lines):
    """The (line number, message) ask-gate faults of the decisions in LINES; none outside a judged folder."""
    folder = os.path.dirname(os.path.abspath(path))
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', day := os.path.basename(folder)[:10]) or day <= ASK_FROM:
        return []  # undated, or dated on ASK_FROM or before: not judged
    starts = [n for n, line in enumerate(lines) if line.startswith('Owner decision:')] + [len(lines)]
    blocks = [(a, b, ' '.join(lines[a].split(':', 1)[1].split())) for a, b in zip(starts, starts[1:])]
    blocks = [block for block in blocks if block[2].lower().rstrip('.') != 'none']  # white space runs made one space
    if not blocks:
        return []  # only none: asked.md is not read
    record, text = os.path.join(folder, 'asked.md'), ''  # the ask gate's record: no file is no entry
    if os.path.exists(record):
        try:
            with open(record, encoding='utf-8') as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError) as error:  # a folder, or bytes that are not UTF-8
            raise OSError('asked.md: %s' % error) from None
    text = text.replace('\n  ', ' ')  # the record folds at 120 columns: a continuation line joins its own
    pairs = [(' '.join(q.split()), bool(answered)) for entry in re.split(r'(?m)^## ask ', text)[1:]
             for q, answered in re.findall(r'^question: ([^\n]*)\n.*?^next: (answered: )?', entry, re.M | re.S)]
    found = []
    for a, b, question in blocks:
        outcomes = [answered for asked, answered in pairs if asked == question]
        answers = [line[15:].strip() for line in lines[a:b] if line.startswith("Owner's answer:")]
        if not outcomes:  # no asked.md, an empty one, or no entry for this question
            found.append((a + 1, 'no ask-gate entry for this question: run pipeline/ask_gate.py first'))
        elif all(outcomes) and not any(answers):  # answered: the answer is quoted, the owner is not asked again
            found.append((a + 1, "the ask gate answered this question: quote its answer as the Owner's answer: "
                           'line, do not ask'))
    return found


def main(argv):
    parser = argparse.ArgumentParser(prog='owner_decision.py')
    parser.add_argument('files', nargs='+')
    parser.add_argument('--proceeding', action='store_true')
    parser.add_argument('--asked', action='store_true')  # the lint: only the ask-gate faults
    args = parser.parse_args(argv)
    faults = []
    for path in args.files:
        try:
            with open(path, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
            asked = unasked(path, lines)
        except (OSError, UnicodeDecodeError) as error:
            print('owner_decision.py: cannot read %s: %s' % (path, error), file=sys.stderr)
            return 2
        found = ([] if args.asked else faults_of(lines, args.proceeding)) + asked
        faults += ['%s: line %d: %s' % (path, n, m) for n, m in found]
    print('\n'.join(faults) if faults else 'OK: %d file(s)' % len(args.files), file=sys.stderr if faults else sys.stdout)
    return 1 if faults else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
