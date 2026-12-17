#!/usr/bin/env python3
"""owner_decision.py FILE... [--proceeding]: check the decision lines of a job's decide.md.

A decision is `Owner decision: <question>` or `Owner decision: none`. Until the next decision it holds exactly one
of `Default: <what the agent does>` and `Owner-only: <kind>` (a kind of KINDS). The agent proceeds on a default and
writes `Assumed: <default>, <YYYY-MM-DD>, session <id>`; an `Owner's answer:` wins. --proceeding also refuses a
default with neither `Assumed:` nor an answer, and an owner-only decision with no answer (it stops). KINDS and
RESERVED are the one lists of owner-only stops, repeated on workflow/stages/01-decide.md (its spec compares).
Exits: 0; 1 (`FILE: line N: ...` per fault on stderr); 2 a file cannot be read.
"""
import argparse, re, sys

KINDS = ('secret', 'login', 'physical', 'outward', 'scope', 'owner-reserved')
RESERVED = ('App creation', 'branch protection', 'the project list', 'a size exception', 'a policy pin',
            'generating or rotating a key', 'setting release.auto', 'setting release.live_checkout',
            'the content of RELEASE-SETS.json', 'a hand edit of the live checkout')
REQUIRED = ('App creation', 'branch protection', 'project list', 'size exception', 'policy pin',
            'generating or rotating a key', 'release.auto', 'release.live_checkout')
ASSUMED = re.compile(r'\S.*, [0-9]{4}-[0-9]{2}-[0-9]{2}, session \S+$')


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


def main(argv):
    parser = argparse.ArgumentParser(prog='owner_decision.py')
    parser.add_argument('files', nargs='+')
    parser.add_argument('--proceeding', action='store_true')
    args = parser.parse_args(argv)
    faults = []
    for path in args.files:
        try:
            with open(path, encoding='utf-8') as handle:
                lines = handle.read().splitlines()
        except (OSError, UnicodeDecodeError) as error:
            print('owner_decision.py: cannot read %s: %s' % (path, error), file=sys.stderr)
            return 2
        faults += ['%s: line %d: %s' % (path, n, m) for n, m in faults_of(lines, args.proceeding)]
    print('\n'.join(faults) if faults else 'OK: %d file(s)' % len(args.files), file=sys.stderr if faults else sys.stdout)
    return 1 if faults else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
