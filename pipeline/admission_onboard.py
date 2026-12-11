#!/usr/bin/env python3
"""admission_onboard.py --worktree DIR --token-from PROJECT [--app-home DIR] [--service DIR] [--go] : put a project under
the merge-admission publisher, in shadow mode.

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
Then a pull request of the project gets a shadow status. Going live (projects.toml mode) and requiring the status on
the integration branch are the owner's, after a shadow status is seen. Exit 0 done, 1 refused, 2 usage, 4 no profile.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import publisher_config  # noqa: E402
import publisher_install  # noqa: E402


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
                'dropbox_local_path': fact['root']}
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
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=True) as handle:
        os.chmod(handle.name, 0o600)
        json.dump(old, handle)
        handle.flush()
        configure(fact['name'], fact['slug'], handle.name, service=args.service, home=args.app_home, branch=fact['branch'])
    publisher_install.rebind(args.service, args.unit_dir, out=out, systemctl=systemctl)
    digest = hashlib.sha256(fact['policy']).hexdigest()
    return publisher_install.acknowledge(args.service, fact['name'], digest, out=out, systemctl=systemctl)


def app_slug(app_home):
    """The App's slug from its credentials file (not a secret), for the install link; `<the App's slug>` if unreadable."""
    try:
        with open(os.path.join(app_home, 'app-credentials.json'), encoding='utf-8') as handle:
            return str(json.load(handle)['slug'])
    except (OSError, ValueError, KeyError, TypeError):
        return "<the App's slug>"


def parser():
    found = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    found.add_argument('--worktree', required=True, help='a worktree of the project (its profile and home)')
    found.add_argument('--token-from', required=True, metavar='PROJECT', help='a listed project whose read token is copied')
    found.add_argument('--app-home', help='the folder of app-credentials.json (default: this checkout\'s home)')
    found.add_argument('--service', default=publisher_install.HOME, help='the publisher\'s service home')
    found.add_argument('--unit-dir', default=publisher_install.UNIT_DIR)
    found.add_argument('--go', action='store_true', help='make the changes (without it: print the steps only)')
    return found


def main(argv=None):
    args = parser().parse_args(argv)
    if not publisher_install.NAME.fullmatch(args.token_from):
        parser().error('--token-from takes a project name')
    try:
        fact = facts(profile.load(args.worktree))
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
