"""Bounded, read-only monitor that the trusted publisher has reported for a candidate head.

The status context, the publisher's creator logins and its service unit are the project's (its profile's
`checks.admission_context` (and its derived shadow context, which counts too), `checks.admission_bot_logins` and `services.publisher`), passed in; none is named here.

Command line (CI's "Merge Admission Result" job): `python3 -B -E -s -m runner.admission.monitor --watch HEAD [--shadow]`
from the checkout root; the profile is the checkout's `factory.toml`, the reader needs only `GITHUB_TOKEN`."""
import argparse
import os
import sys
import time

from runner.admission.github import GitHub
from runner.admission.metadata import AdmissionError, SHA
from runner.admission.scan import profile_values


def qualified_status(reader, head, context, logins):
    """Read creator-bearing status records for the exact candidate SHA; the newest of `context` (one context, or a
    sequence of them) must come from one of `logins`. A creator not in the list (an empty list trusts nobody) is no publisher: refused, never returned."""
    response = reader.request('GET', f'/statuses/{head}?per_page=100')
    if not isinstance(response, list):
        raise AdmissionError('publisher status records unavailable for the candidate')
    names = (context,) if isinstance(context, str) else tuple(context)
    matches = [s for s in response if s.get('context') in names]
    status = next(iter(matches), {})
    if status and status.get('creator', {}).get('login') not in logins:
        raise AdmissionError('admission status came from the wrong publisher: no trusted publisher has reported')
    return status


def watch(reader, head, context, logins, unit='', timeout=120, clock=time.monotonic, sleep=time.sleep):
    """Monitor publisher liveness for the exact candidate SHA; return its status.

    Any `context` status from a trusted publisher (success, pending, failure or error) proves the publisher is
    running, so it is returned and the job passes: the required status context, not this monitor, decides the merge.
    A status from any other creator raises at once, and so does silence until the deadline, which means the publisher
    is probably not running; `unit`, when the profile names one, is in the hint.
    """
    if not SHA.fullmatch(str(head)):
        raise AdmissionError('monitor requires the exact candidate SHA')
    deadline = clock() + timeout
    while True:
        status = qualified_status(reader, head, context, logins)
        if status:
            return status
        if clock() >= deadline:
            hint = f'; check `systemctl --user status {unit}`' if unit else ''
            raise AdmissionError('the admission publisher has not reported for commit ' + head +
                                 ' and is probably not running' + hint)
        sleep(5)


def report(status, context):
    """Describe a publisher status, stating that the required context decides the merge.

    The description is echoed into the job log and step summary, so it is reduced to
    one bounded line of plain text first: no line can start a workflow command.
    """
    described = ' '.join(str(status.get('description')).split())[:200].replace('::', ': :')
    return ('Admission publisher has reported: ' + context + ' is ' + str(status.get('state')) +
            ' (' + described + ') as of ' + str(status.get('created_at')) + '. The required status '
            'context, not this job, decides the merge.\n')


def main(argv, cwd=None, env=None, out=sys.stdout, reader=GitHub, **options):
    """`--watch HEAD [--shadow] [--profile FILE]` (`--shadow` does nothing: the live and the shadow context both count): 0 when the publisher reported (or the profile names no publisher logins, which is a
    notice; the profile defaults to the working directory's factory.toml), 1 on silence, a wrong creator or an unreadable status, 2 on a usage error or a refused profile."""
    parser = argparse.ArgumentParser(prog='monitor', add_help=False)
    parser.add_argument('--watch', required=True)
    parser.add_argument('--shadow', action='store_true')
    parser.add_argument('--profile')
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    cwd, env = cwd or os.getcwd(), os.environ if env is None else env
    try:
        with open(args.profile or os.path.join(cwd, 'factory.toml'), 'rb') as handle:
            values = profile_values(handle.read(1 << 20), 'HEAD')
        checks = values['checks']
        logins = list(checks['admission_bot_logins'])
        if not logins:
            out.write('::notice::no admission publisher is configured for this repository (checks.admission_bot_logins '
                      'is not set): nothing to watch\n')
            return 0
        context = checks['admission_context']
        shadow = sys.modules['factory_profile'].shadow_context(context)
        status = watch(reader(values['repository']['slug'], env.get('GITHUB_TOKEN', '')), args.watch, (context, shadow), logins,
                       values['services']['publisher'], **options)
    except (AdmissionError, OSError) as error:
        print('admission monitor: ' + str(error), file=sys.stderr)
        return 1
    out.write(report(status, status.get('context', context)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
