#!/usr/bin/env python3
"""protection_compare.py RESTORE_JSON LIVE_JSON : compare a branch-protection PUT payload with the live GET body.

The two shapes differ: the PUT payload carries plain booleans (`"enforce_admins": true`) and may omit
flags, while the GET body wraps flags as `{"enabled": true}` and lists contexts under both `contexts` and
`checks`. Both are normalised first; an omitted flag means false, which is what GitHub applies.
Prints MATCH, or one `field: restore=... live=...` line per difference. Exit 0 on a match, 1 on a
difference, 2 when an input cannot be read.
"""
import json
import sys

FIELDS = ('enforce_admins', 'required_approving_review_count', 'dismiss_stale_reviews', 'strict',
          'required_contexts', 'allow_force_pushes', 'allow_deletions', 'required_conversation_resolution')


def _flag(value):
    if isinstance(value, dict):
        value = value.get('enabled')
    return bool(value)


def normalise(body):
    """Reduce either protection shape to the fields the release restore check compares."""
    checks = body.get('required_status_checks') or {}
    reviews = body.get('required_pull_request_reviews') or {}
    contexts = set(checks.get('contexts') or [])
    contexts |= {c.get('context') for c in checks.get('checks') or [] if isinstance(c, dict)}
    return {
        'enforce_admins': _flag(body.get('enforce_admins')),
        'required_approving_review_count': reviews.get('required_approving_review_count'),
        'dismiss_stale_reviews': _flag(reviews.get('dismiss_stale_reviews')),
        'strict': _flag(checks.get('strict')),
        'required_contexts': sorted(contexts),
        'allow_force_pushes': _flag(body.get('allow_force_pushes')),
        'allow_deletions': _flag(body.get('allow_deletions')),
        'required_conversation_resolution': _flag(body.get('required_conversation_resolution')),
    }


def differences(restore, live):
    want, got = normalise(restore), normalise(live)
    return ['%s: restore=%s live=%s' % (f, json.dumps(want[f]), json.dumps(got[f]))
            for f in FIELDS if want[f] != got[f]]


def main(argv):
    try:
        bodies = []
        for path in argv[1:3]:
            with open(path, encoding='utf-8') as handle:
                body = json.load(handle)
            if not isinstance(body, dict):
                raise ValueError(path + ' is not a JSON object')
            bodies.append(body)
        diffs = differences(*bodies)
    except (OSError, ValueError, IndexError) as error:
        print('UNREADABLE: %s' % error)
        return 2
    print('\n'.join(diffs) if diffs else 'MATCH')
    return 1 if diffs else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
