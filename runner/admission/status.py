"""Publish protected admission statuses using a separate ephemeral App token.

The project's facts are passed in as a `Target` (its profile's `checks.admission_context`,
`repository.integration_branch` and `checks.required`); no value here names a project. A shadow publisher publishes
the shadow context and can never admit a merge: before any shadow success it checks that protection does not
require that context."""
import re
from typing import NamedTuple
from urllib.parse import quote

from runner.admission.metadata import AdmissionError, SHA

REPOSITORY = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')
BRANCH = re.compile(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*')


class Target(NamedTuple):
    """What to publish and where: `live` is the profile's context, `context` the one published (the live one,
    or the shadow one, which must differ), `required` the profile's required checks."""
    live: str
    context: str
    branch: str
    required: tuple

    @property
    def shadow(self):
        return self.context != self.live


def checked_target(target):
    """Refuse an empty or unsafe target; a shadow and a live context are never the same name by accident."""
    if not isinstance(target, Target) or not all(isinstance(v, str) and v for v in (target.live, target.context)):
        raise AdmissionError('status target malformed')
    if not isinstance(target.branch, str) or not BRANCH.fullmatch(target.branch) or '..' in target.branch:
        raise AdmissionError('status target branch unsafe')
    if not target.required or not all(isinstance(name, str) and name for name in target.required):
        raise AdmissionError('status target required checks missing')
    return target


def listed(value, what):
    if value is None:
        return []
    if not isinstance(value, list):
        raise AdmissionError(what + ' unavailable')
    return value


def ruleset_checks(rules):
    """The required status checks and the strict flags that branch rulesets impose: (checks, stricts)."""
    checks, stricts = [], []
    for rule in listed(rules, 'branch rules'):
        if not isinstance(rule, dict):
            raise AdmissionError('branch rule malformed')
        if rule.get('type') != 'required_status_checks':
            continue
        parameters = rule.get('parameters')
        items = parameters.get('required_status_checks') if isinstance(parameters, dict) else None
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise AdmissionError('branch rule required checks malformed')
        checks += [{'context': item.get('context'), 'app_id': item.get('integration_id')} for item in items]
        stricts.append(parameters.get('strict_required_status_checks_policy') is True)
    return checks, stricts


def protection_view(protection, rules):
    """Classic protection and rulesets as one: (required, checks, strict, classic_checks)."""
    if not isinstance(protection, dict):
        raise AdmissionError('integration branch protection unavailable')
    required = protection.get('required_status_checks') or {}
    if not isinstance(required, dict):
        raise AdmissionError('required status protection malformed')
    classic = listed(required.get('checks'), 'required status checks')
    contexts = listed(required.get('contexts'), 'required status contexts')
    extra, stricts = ruleset_checks(rules)
    # GitHub names each required check twice: in `checks`, with its app id, and again in the plain `contexts`
    # list. A name of `checks` is the same check seen again, so it is not added a second time as a source
    # without an app id (that made every pin look unpinned); a name only in `contexts` has no app id.
    named = {item.get('context') for item in classic if isinstance(item, dict)}
    checks = classic + extra + [{'context': name, 'app_id': None} for name in contexts
                                if isinstance(name, str) and name not in named]
    return required, checks, required.get('strict') is True or any(stricts), classic


def verify_status_source(protection, app_id, target, rules=None):
    """Require the live rule to pin the live context to the exact App ID (classic protection and rulesets)."""
    required, checks, strict, classic = protection_view(protection, rules)
    context = target.live
    named = [item for item in classic if isinstance(item, dict) and item.get('context') == context]
    sources = [item.get('app_id') for item in checks if isinstance(item, dict) and item.get('context') == context]
    if type(app_id) is not int or app_id <= 0 or len(named) > 1 or not sources or set(sources) != {app_id}:
        raise AdmissionError('required admission status is not pinned to trusted GitHub App')
    verify_protection_controls(protection, checks, strict, target)


def verify_shadow(protection, target, rules=None):
    """A shadow never admits: its context must not be required, and the live controls must hold as for a live success."""
    required, checks, strict, classic = protection_view(protection, rules)
    if any(isinstance(item, dict) and item.get('context') == target.context for item in checks):
        raise AdmissionError('shadow admission status is required by branch protection')
    verify_protection_controls(protection, checks, strict, target)


def verify_protection_controls(protection, checks, strict, target):
    """Preserve strict required checks, administrator and linear-history protection."""
    names = {item.get('context') for item in checks if isinstance(item, dict)}
    if strict is not True or not names.intersection(target.required):
        raise AdmissionError('strict required-check protection required')
    controls = (protection.get('enforce_admins'), protection.get('required_linear_history'))
    if not all(isinstance(value, dict) and value.get('enabled') is True for value in controls):
        raise AdmissionError('administrator and linear history protection required')


class StatusIssuer:
    """Write only admission statuses; the independent read client has no key."""
    def __init__(self, repository, credentials, reader, target):
        if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
            raise AdmissionError('invalid trusted repository')
        self.repository = repository
        self.credentials = credentials
        self.reader = reader
        self.target = checked_target(target)

    def verify_success_allowed(self):
        """Read protection and rulesets; any unreadable answer raises, so no success follows."""
        branch = quote(self.target.branch, safe='/')
        protection = self.reader.request('GET', '/branches/' + branch + '/protection')
        rules = self.reader.request('GET', '/rules/branches/' + branch)
        if self.target.shadow:
            verify_shadow(protection, self.target, rules)
        else:
            verify_status_source(protection, self.credentials.app_id, self.target, rules)

    def status(self, sha, state, description):
        """Fail on unsafe targets, expiry, wrong issuer or failed publication."""
        if not isinstance(sha, str) or not SHA.fullmatch(sha) or state not in ('pending', 'success', 'failure'):
            raise AdmissionError('unsafe admission status target')
        credentials = self.credentials
        if not credentials.token or credentials.clock() >= credentials.expires_at:
            raise AdmissionError('installation status credential expired or revoked')
        if state == 'success':
            self.verify_success_allowed()
        context = self.target.context
        result = credentials.request('POST', f'/repos/{self.repository}/statuses/{sha}',
                                     credentials.token,
                                     {'state': state, 'context': context,
                                      'description': str(description)[:140]})
        if not isinstance(result, dict):
            raise AdmissionError('status publication response missing')
        creator = result.get('creator') or {}
        if not isinstance(creator, dict):
            raise AdmissionError('status creator malformed')
        expected = (state, context, credentials.bot_login, 'Bot')
        actual = (result.get('state'), result.get('context'), creator.get('login'), creator.get('type'))
        if actual != expected:
            raise AdmissionError('status publication issuer or result differs from trusted App')
