#!/usr/bin/env python3
"""admission_onboard.py --worktree DIR (--token-from PROJECT | --check | --live | --require) [--app-home DIR]
[--service DIR] [--go] : put a project under the merge-admission publisher, check it, go live, require its checks.

`--check` is for agents: it reads the profile, asks GitHub (GET only, with the caller's `gh`) and asks the publisher's
health command (the unit's own interpreter, as `_tools/publisher-health.sh` does); it reads no credential, key or token
file: only the profile (`profile.load`, which reads the home's non-secret source.toml) and the publisher's health answer
(its non-secret projects.toml and the project's health state, the same view as `_tools/publisher-health.sh`). It prints no secret, and reports one line per item: `ok`, `missing` (a change to make) or
`OWNER` (the exact command the owner runs). Exit 0 all ok, 1 a gap. `--live --go` and `--require --go` are the OWNER's:
see the end of this text.

Run by the OWNER: agents are denied every credential file it reads or writes, and it prints no secret. Run it under a
Python that has `cryptography` (the project home's `venv/bin/python`): the App's installation is looked up with a JWT.

First the owner adds the project's repository to the App's installation (GitHub has no API for that). Without --go the
tool prints that link and the steps, and changes nothing. With --go, from the project's profile at its integration tip:
  1. publisher_config.py writes the project's service config and lists it in projects.toml, mode shadow: the repository,
     its id and the review and execution public keys come from the project home's config.json, the read token from
     PROJECT's service config, and the evidence root is the local record folder (refused unless it is a folder of the
     owner's, mode 0700, as the publisher requires);
  2. publisher_install.rebind re-renders the unit for the current pin, so it binds the new evidence root read-only;
  3. publisher_install.acknowledge pins the policy: the sha256 of `[admission] policy` at the profile's commit.
Then a pull request of the project gets a shadow status. Then, by the owner with --go (without it, nothing changes):
  --live     sets the project's mode to live in projects.toml and restarts the unit, only after a shadow status of the
             publisher's bot (`checks.admission_bot_logins`) is seen on the head of a pull request of the project;
  --require  one PATCH of the integration branch's required status checks to `checks.required` plus the admission
             context and result, keeping `strict` and every other protection setting; refused unless the project is
             live (a required context nobody publishes holds every merge); run twice it changes nothing.
Exit 0 done, 1 refused or a gap, 2 usage, 4 no profile.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import tomllib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import publisher_config  # noqa: E402
import publisher_install  # noqa: E402
import publisher_projects  # noqa: E402


def facts(loaded):
    """What the onboarding reads from a loaded profile: name, slug, evidence root and the policy's bytes."""
    values = loaded.values
    policy = values['admission']['policy']
    if not policy:
        raise publisher_install.Refused('the profile names no [admission] policy: add it through a reviewed change')
    try:
        blob = profile.read_blob(loaded.common, loaded.commit, policy, values['name'])
    except profile.Refusal as error:
        raise publisher_install.Refused(str(error)) from None
    fact = {'name': values['name'], 'slug': values['repository']['slug'],
            'branch': values['repository']['integration_branch'], 'root': os.path.expanduser(values['evidence']['root']),
            'gate_cache': os.path.expanduser(values['admission'].get('gate_cache', '')),
            'policy': blob, 'home': loaded.home}
    consumer_rules(fact['name'], fact['branch'])
    return fact


def consumer_rules(name, branch):
    """The publisher's own rules for a listed project (runner/admission/supervisor.py NAME, tip.py valid_branch), checked
    before anything is written: a project it would refuse would make it refuse every project's projects.toml."""
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', name):
        raise publisher_install.Refused('the publisher lists a project by a name of [a-z0-9-] (at most 40, no `_`): '
                                        'the profile\'s name %r is not one' % name)
    if not (re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./-]*', branch) and '..' not in branch and '//' not in branch
            and not branch.endswith(('/', '.', '.lock'))):
        raise publisher_install.Refused('the publisher refuses the integration branch %r' % branch)


def owner_only_folder(path):
    """The evidence root the publisher binds in: an existing folder of the owner, mode 0700."""
    try:
        found = os.stat(path)
    except OSError:
        raise publisher_install.Refused('the evidence root %s does not exist' % path) from None
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid() or found.st_mode & 0o077:
        raise publisher_install.Refused('the evidence root %s must be your folder of mode 0700 (chmod 700 it)' % path)


def old_config(fact, token_from, service):
    """The fields publisher_config.py carries over, from the project's home and the token's project (no value printed)."""
    try:
        with open(os.path.join(fact['home'], 'config.json'), encoding='utf-8') as handle:
            home = json.load(handle)
        with open(os.path.join(service, 'projects', token_from, 'config.json'), encoding='utf-8') as handle:
            token = json.load(handle)['github_read_token']
        return {'repository': home['repository'], 'repository_id': home['repository_id'], 'github_read_token': token,
                'review_public_key': home['review_key'], 'execution_public_key': home['execution_key'],
                'dropbox_local_path': fact['root'], **({'gate_cache': fact['gate_cache']} if fact.get('gate_cache') else {})}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise publisher_install.Refused('a config is missing or lacks a field: %s' % type(error).__name__) from None


def onboard(fact, args, out=sys.stdout, configure=publisher_config.main, systemctl=None):
    """Steps 1 to 3; `configure` and `systemctl` are passed in by a test."""
    owner_only_folder(fact['root'])
    if publisher_install.pinned(os.path.realpath(args.service)) is None:
        raise publisher_install.Refused('no release is pinned in %s: install one first (publisher_install.py)' % args.service)
    publisher_install.evidence_roots(args.service)
    old = old_config(fact, args.token_from, args.service)
    if old['repository'] != fact['slug']:
        raise publisher_install.Refused('the home\'s config.json is for another repository')
    with publisher_install.lock(args.service):
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=True) as handle:
            os.chmod(handle.name, 0o600)
            json.dump(old, handle)
            handle.flush()
            configure(fact['name'], fact['slug'], handle.name, service=args.service, home=args.app_home, branch=fact['branch'])
        publisher_install.rebind(args.service, args.unit_dir, out=out, systemctl=systemctl)
    digest = hashlib.sha256(fact['policy']).hexdigest()
    with publisher_install.lock(args.service):
        return publisher_install.acknowledge(args.service, fact['name'], digest, out=out, systemctl=systemctl)


def app_slug(app_home):
    """The App's slug from its credentials file (not a secret), for the install link; `<the App's slug>` if unreadable."""
    try:
        with open(os.path.join(app_home, 'app-credentials.json'), encoding='utf-8') as handle:
            return str(json.load(handle)['slug'])
    except (OSError, ValueError, KeyError, TypeError):
        return "<the App's slug>"


def real_gh(path, method='GET', body=None, raw=False):
    """`(exit code, stdout)` of `gh api` with the caller's own token; stderr is never shown (it could echo a header)."""
    argv = ['gh', 'api', '-X', method, path] + (['-H', 'Accept: application/vnd.github.raw+json'] if raw else [])
    if body is not None:
        argv += ['--input', '-']
    done = subprocess.run(argv, input=None if body is None else json.dumps(body), capture_output=True, text=True)
    return done.returncode, done.stdout


def real_health(unit, slug, service=publisher_install.HOME):
    """`(exit code, one line)` of the publisher's health command for `slug`, run by the unit's interpreter in its working
    folder (nothing is read here: the command prints no secret)."""
    def show(prop):
        return subprocess.run(['systemctl', '--user', 'show', unit, '-p', prop, '--value'], capture_output=True,
                              text=True).stdout.strip()
    found = re.search(r'path=([^ ;]+)', show('ExecStart'))
    folder = show('WorkingDirectory').lstrip('!')  # systemd marks a folder it fell back to (the home) with `!`
    if not found or not folder:
        return 1, 'the unit %s has no interpreter or working folder' % unit
    try:
        done = subprocess.run([found.group(1), '-B', '-m', 'runner.admission.health', slug, '--home', os.path.expanduser(service)],
                              cwd=folder, capture_output=True, text=True)
    except OSError as error:
        return 1, 'cannot run the unit\'s interpreter: %s' % type(error).__name__
    return done.returncode, (done.stdout.strip() or 'no output')[:200]


def get_json(gh, path, what):
    """The decoded JSON of a GET, or Refused naming `what` (never the response)."""
    code, text = gh(path)
    try:
        if code:
            raise ValueError
        return json.loads(text)
    except ValueError:
        raise publisher_install.Refused('cannot read %s from GitHub (is gh logged in with access?)' % what) from None


def rules_load(loaded):
    """The project's policy through the publisher's own rules, and the commit policy when the profile names one."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:0] = [root, os.path.join(root, 'pipeline', 'checks')]
    from runner.admission.reconcile import gate  # noqa: E402
    import subject  # noqa: E402
    values = profile.thaw(loaded.values)
    try:
        blob = profile.read_blob(loaded.common, loaded.commit, values['admission']['policy'], values['name'])
        gate.Rules.from_values(values, json.loads(blob), loaded.path)
        if values['checks'].get('commit_policy'):
            subject.load_config(values['checks']['commit_policy'], at=loaded.commit, repo=loaded.common)
    except Exception as error:  # the loaders raise their own classes: any refusal is a gap
        raise publisher_install.Refused(str(error)[:200]) from None


def wanted(values):
    checks = values['checks']
    return list(checks['required']) + [checks['admission_context'], checks['admission_result']]


def protection_path(values):
    return '/repos/%s/branches/%s/protection/required_status_checks' % (
        values['repository']['slug'], values['repository']['integration_branch'])


def present(protection):
    """The contexts a protection requires, in order, from `contexts` and `checks`."""
    found = list(protection.get('contexts') or [])
    for item in protection.get('checks') or []:
        if item.get('context') not in found:
            found.append(item.get('context'))
    return found


def check(values, gh, health, load_rules, out=sys.stdout, worktree='DIR'):
    """One line per item (ok / missing / OWNER), and 0 when all are ok, else 1. Read-only: `gh` is only asked to GET."""
    gaps = []
    owner = 'python3 pipeline/admission_onboard.py --worktree %s %%s' % shlex.quote(worktree)

    def line(kind, item, text=''):
        print('%s %s%s' % (kind, item, ': ' + text if text else ''), file=out)
        if kind != 'ok':
            gaps.append(item)
    checks, slug, branch = values['checks'], values['repository']['slug'], values['repository']['integration_branch']
    absent = [name for name, value in (('admission.policy', values['admission']['policy']),
                                       ('checks.admission_bot_logins', checks.get('admission_bot_logins')),
                                       ('evidence.read_roots', values.get('evidence', {}).get('read_roots')),
                                       ('checks.admission_context', checks['admission_context']),
                                       ('checks.admission_result', checks['admission_result']),
                                       ('checks.required', checks['required'])) if not value]
    wrong = ['unset: ' + ', '.join(absent)] if absent else []
    evidence = values.get('evidence', {})
    # The publisher opens a reference's path (after the scheme) under the evidence root, inside a read root only.
    record = '%s/%s/' % (str(evidence.get('ref_prefix', '')).partition(':')[2].rstrip('/'), evidence.get('attempts', ''))
    if evidence.get('read_roots') and not any(record.startswith(root.rstrip('/') + '/') for root in evidence['read_roots']):
        wrong.append('a delivery record at %s is outside evidence.read_roots' % record)
    line('missing' if wrong else 'ok', 'profile', '%s (a reviewed change)' % '; '.join(wrong) if wrong else '')
    try:
        load_rules()
        line('ok', 'policy')
    except publisher_install.Refused as error:
        line('missing', 'policy', 'does not load: %s' % error)
    try:
        listing = get_json(gh, '/repos/%s/contents/.github/workflows?ref=%s' % (slug, branch), 'the workflows')
        result = checks['admission_result']
        names = ("name: %s" % result, 'name: "%s"' % result, "name: '%s'" % result)
        found = any(any(row.strip() in names for row in gh('/repos/%s/contents/%s?ref=%s' % (slug, item['path'], branch),
                                                           raw=True)[1].splitlines()) for item in listing)
        line('ok' if found else 'missing', 'workflow', '' if found else 'no job named %r on %s' % (result, branch))
    except publisher_install.Refused as error:
        line('missing', 'workflow', str(error))
    unit, own = values['services']['publisher'], publisher_install.sibling('publisher_unit').NAME
    line('ok' if unit == own else 'missing', 'publisher unit',
         '' if unit == own else 'services.publisher is %r, not %s (reviewed change)' % (unit, own))
    if unit == own:
        code, text = health(unit, slug)
        if code:
            line('OWNER', 'health', '%s; run %s' % (text, owner % ('--token-from %s --go' % shlex.quote(values['name']))))
        else:
            line('ok', 'health', text)
    try:
        missing = [c for c in wanted(values) if c not in present(get_json(gh, protection_path(values), 'the branch protection'))]
        if missing:
            line('OWNER', 'protection', '%s lacks %s; run %s' % (branch, ', '.join(missing), owner % '--require --go'))
        else:
            line('ok', 'protection')
    except publisher_install.Refused as error:
        line('missing', 'protection', str(error))
    return 1 if gaps else 0


def projects_path(args):
    return os.path.join(os.path.expanduser(args.service), 'projects.toml')


def project_table(text, slug):
    """The project's projects.toml table, found by its repository (the profile's slug): the publisher's name for it is
    its own (`[a-z0-9-]`) and need not equal the profile's `name`."""
    for table in tomllib.loads(text).get('project', []):
        if table.get('repository') == slug:
            return table
    raise publisher_install.Refused('%s is not listed in projects.toml: onboard it first' % slug)


def project_mode(text, slug):
    return project_table(text, slug).get('mode')


def read_projects(args):
    try:
        with open(projects_path(args), encoding='utf-8') as handle:
            return handle.read()
    except (OSError, ValueError):
        raise publisher_install.Refused('projects.toml is unreadable') from None


def set_mode(text, slug, mode):
    """`text` with the mode line of the project whose repository is `slug` replaced; other tables byte for byte."""
    name = project_table(text, slug)['name']
    tables = re.split(r'(?m)^(?=\[\[project\]\])', text)
    done = False
    for index, table in enumerate(tables):
        if re.search(r'(?m)^name = "%s"$' % re.escape(name), table):
            tables[index], count = re.subn(r'(?m)^mode = ".*"$', 'mode = "%s"' % mode, table, count=1)
            done = bool(count)
    if not done:
        raise publisher_install.Refused('%s has no mode line in projects.toml' % name)
    new = ''.join(tables)
    try:
        publisher_projects.check(new)
    except publisher_projects.Invalid as error:
        raise publisher_install.Refused(str(error)) from None
    return new


def publisher_login(args, name):
    """The publisher's own bot login for the project (its service config's `bot_login`), or None."""
    try:
        with open(os.path.join(os.path.expanduser(args.service), 'projects', name, 'config.json'), encoding='utf-8') as handle:
            login = json.load(handle).get('bot_login')
    except (OSError, ValueError, AttributeError):
        return None
    return login if isinstance(login, str) and login else None


def shadow_seen(values, gh, extra=()):
    """The head sha of a recent pull request that carries a shadow status from the publisher's bot, or None. The bot is
    one of the profile's logins or `extra` (the publisher's own login, which differs from the profile's until a project
    that moved publishers updates its profile)."""
    logins = tuple(values['checks'].get('admission_bot_logins') or ()) + tuple(extra)
    if not logins:
        raise publisher_install.Refused('the profile names no checks.admission_bot_logins')
    shadow = profile.shadow_context(values['checks']['admission_context'])
    slug = values['repository']['slug']
    for pull in get_json(gh, '/repos/%s/pulls?state=all&per_page=20' % slug, 'the pull requests'):
        sha = pull['head']['sha']
        for status in get_json(gh, '/repos/%s/commits/%s/statuses' % (slug, sha), 'a head\'s statuses'):
            if status.get('context') == shadow and (status.get('creator') or {}).get('login') in logins:
                return sha
    return None


def go_live(values, args, gh, out=sys.stdout, systemctl=None):
    """Set the project live and restart the unit, once a shadow status of the bot is seen; live already: nothing."""
    slug, text = values['repository']['slug'], read_projects(args)
    name = project_table(text, slug)['name']
    if project_mode(text, slug) == 'live':
        print('%s is already live' % name, file=out)
        return 0
    own = publisher_login(args, name)
    sha = shadow_seen(values, gh, (own,) if own else ())
    if sha is None:
        raise publisher_install.Refused('no shadow status of %s on a pull request head yet: open one, wait, run again'
                                        % ', '.join(tuple(values['checks']['admission_bot_logins']) + ((own,) if own else ())))
    with publisher_install.lock(args.service):
        publisher_projects.rewrite_projects(os.path.dirname(projects_path(args)), set_mode(text, slug, 'live'))
    print('%s is live (shadow status seen on %s)' % (name, sha[:12]), file=out)
    unit = publisher_install.sibling('publisher_unit').NAME
    if systemctl:
        print('asked %s to restart' % unit if not systemctl('try-restart', unit) else 'restart %s by hand' % unit, file=out)
    return 0


def require(values, args, gh, out=sys.stdout):
    """PATCH the integration branch's required checks to hold every wanted context; `strict` and the existing checks
    (with their app ids) are kept, nothing else is sent; a project that is not live, or nothing missing: no PATCH."""
    if project_mode(read_projects(args), values['repository']['slug']) != 'live':
        raise publisher_install.Refused('%s is not live: a required context nobody publishes holds every merge (--live first)'
                                        % values['name'])
    path = protection_path(values)
    before = get_json(gh, path, 'the branch protection')
    have = present(before)
    after = have + [c for c in wanted(values) if c not in have]
    print('before: %s' % ', '.join(have), file=out)
    print('after: %s' % ', '.join(after), file=out)
    if after == have:
        print('already required: nothing to change', file=out)
        return 0
    apps = {item.get('context'): item.get('app_id') for item in before.get('checks') or []}
    body = {'strict': bool(before.get('strict')),
            'checks': [{'context': c, 'app_id': apps.get(c) if apps.get(c) is not None else -1} for c in after]}
    code, _ = gh(path, method='PATCH', body=body)
    if code:
        raise publisher_install.Refused('the PATCH was refused (an admin token is needed)')
    print('required status checks updated', file=out)
    return 0


def parser():
    found = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    found.add_argument('--worktree', required=True, help='a worktree of the project (its profile and home)')
    found.add_argument('--token-from', metavar='PROJECT', help='a listed project whose read token is copied')
    found.add_argument('--check', action='store_true', help='agent-safe: report each gap, one line each (exit 1 on a gap)')
    found.add_argument('--live', action='store_true', help='owner: set the project live (with --go)')
    found.add_argument('--require', action='store_true', help='owner: require the admission checks (with --go)')
    found.add_argument('--app-home', help='the folder of app-credentials.json (default: this checkout\'s home)')
    found.add_argument('--service', default=publisher_install.HOME, help='the publisher\'s service home')
    found.add_argument('--unit-dir', default=publisher_install.UNIT_DIR)
    found.add_argument('--go', action='store_true', help='make the changes (without it: print the steps only)')
    return found


def other_mode(args, loaded):
    """--check, --live or --require for the loaded profile; --live and --require change nothing without --go."""
    values = profile.thaw(loaded.values)
    args.service = os.path.expanduser(args.service)
    if args.check:
        return check(values, real_gh, real_health, lambda: rules_load(loaded), worktree=os.path.abspath(args.worktree))
    if not args.go:
        print('%s would act on %s; run again with --go (owner). Nothing changed.'
              % ('--live' if args.live else '--require', values['name']))
        return 0
    try:
        if args.live:
            return go_live(values, args, real_gh, systemctl=lambda *a: subprocess.run(['systemctl', '--user', *a]).returncode)
        return require(values, args, real_gh)
    except publisher_install.Refused as error:
        print('refused: %s' % error, file=sys.stderr)
        return 1


def main(argv=None):
    args = parser().parse_args(argv)
    modes = [args.check, args.live, args.require, args.token_from is not None]
    if sum(modes) != 1:
        parser().error('give exactly one of --token-from PROJECT, --check, --live, --require')
    if args.token_from is not None and not publisher_install.NAME.fullmatch(args.token_from):
        parser().error('--token-from takes a project name')
    try:
        loaded = profile.load(args.worktree)
        if args.token_from is None:
            return other_mode(args, loaded)
        fact = facts(loaded)
    except (profile.Refusal, OSError) as error:
        print('admission_onboard: %s' % error, file=sys.stderr)
        return profile.REFUSED
    except publisher_install.Refused as error:
        print('refused: %s' % error, file=sys.stderr)
        return 1
    args.app_home = args.app_home or publisher_config.factory_home()
    print('project %s (%s), evidence root %s' % (fact['name'], fact['slug'], fact['root']))
    print('1. Add %s to the App\'s installation: https://github.com/apps/%s/installations/new'
          % (fact['slug'], app_slug(args.app_home)))
    if not args.go:
        print('2. Then run again with --go: config (shadow), unit rebind, policy pin. Nothing changed.')
        return 0
    args.service = os.path.expanduser(args.service)
    try:
        return onboard(fact, args, systemctl=lambda *a: subprocess.run(['systemctl', '--user', *a]).returncode)
    except (publisher_install.Refused, OSError, SystemExit) as error:
        print('refused: %s' % error, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
