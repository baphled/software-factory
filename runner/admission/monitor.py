"""Bounded, read-only monitor that the trusted publisher has reported for a candidate head.

The status context, the publisher's creator logins and its service unit are the project's (its profile's
`checks.admission_context`, `checks.admission_bot_logins` and `services.publisher`), passed in; none is named here."""
import time

from runner.admission.metadata import AdmissionError, SHA


def qualified_status(reader, head, context, logins):
    """Read creator-bearing status records for the exact candidate SHA; the newest of `context` must come from one of
    `logins`. A creator not in the list (an empty list trusts nobody) is no publisher: refused, never returned."""
    response = reader.request('GET', f'/statuses/{head}?per_page=100')
    if not isinstance(response, list):
        raise AdmissionError('publisher status records unavailable for the candidate')
    matches = [s for s in response if s.get('context') == context]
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
