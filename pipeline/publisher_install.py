#!/usr/bin/env python3
"""publisher_install.py: put a checked copy of a factory release into the publisher's service home, or acknowledge a policy.

  publisher_install.py --release vX.Y.Z --commit <40-hex> [--home DIR] [--checkout DIR] [--source URL]
                       [--settings FILE]... [--unit-dir DIR] [--go]
  publisher_install.py --ack-policy PROJECT --sha256 <64-hex> [--home DIR]
  publisher_install.py --gate-cache PROJECT --path DIR [--home DIR] [--unit-dir DIR]
  publisher_install.py --projects-repair [--home DIR] [--go]

Run from the live checkout only (the owner's order of 2026-12-17: install only from the live checkout). Without --go it
stops after the checks and the list of changed files, so the owner reads them first. Refused (exit 1, nothing changed),
in this order: a --checkout that is not the profile's `release.live_checkout` (key unset: a linked worktree); a harness settings file (the three defaults, where Pi's
is the guard extension that holds its rule, or each --settings) that does not exist or does not name the service home (the deny rule); a checkout that is not clean or
whose HEAD is not the commit; a tag that is not the commit; a commit that is not on `main` of the fetched mirror; a
file of `runner/` or the profile loader whose git objects do not hash (trusted_base.py reads them); requirements
without hashes. Then it writes `releases/<commit>.partial/`, a sha256 list, renames it to `releases/<commit>/` read-
only, builds `venv/<commit>/`, writes the unit and last the pin (`service.toml`, replaced atomically) and restarts the
unit. An interruption before the pin leaves the old pin and its release as they were; a leftover `.partial` is deleted
by the next run. The pin moves by this command only. `--ack-policy` sets `policy_sha256` in
`projects/<name>/config.json` and restarts a running unit (`try-restart`), because the worker reads the pin once, at
its start. `--gate-cache` sets `gate_cache` the same way, after the checks `gate_cache_roots` makes (an existing
folder, absolute, no symbolic link, clear of the service home) and a pin, then re-renders the unit and restarts it; a
refusal leaves the config as it was. The unit binds each project's `dropbox_local_path` and, when the folder exists,
its `gate_cache` (the hooks' cache) in, read-only. Exit 0 done, 1 refused or failed, 2 usage. `--projects-repair` reads
`projects.toml` and, for a table that fails only the name rule, proposes the repository slug lower-cased with `/` and
`.` turned to `-` (a valid name no other table uses), printing each `name "A" -> "b"`; it writes (through the validated
writer) only with --go, and names, never guesses, any other fault (exit 1, nothing written). `main` holds an exclusive
`flock` on `<home>/.install.lock` for the whole of each verb (a second one is refused: "another install is running");
the kernel drops the lock with the process, so a leftover file never blocks. Standard library and git; never calls
systemctl itself in a test (it is passed in).
"""
import argparse
import contextlib
import fcntl
import glob
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser('~/.local/share/software-factory/publisher')
SETTINGS = ('~/.claude/settings.json', '~/.config/opencode/opencode.json', '~/.pi/agent/extensions/factory-home-guard.ts')
UNIT_DIR = '~/.config/systemd/user'
PATHS = ['runner', 'pipeline/profile.py']
REQUIREMENTS = 'runner/requirements-admission.txt'
RELEASE = re.compile(r'v?[0-9][0-9A-Za-z._-]*')
COMMIT_ID, DIGEST, NAME = re.compile(r'[0-9a-f]{40}'), re.compile(r'[0-9a-f]{64}'), re.compile(r'[a-z0-9][a-z0-9_-]*')


class Refused(Exception):
    """A precondition is not met; nothing was changed."""


MODULES = {}


def sibling(name):
    if name in MODULES:
        return MODULES[name]
    found = importlib.util.spec_from_file_location('factory_' + name, os.path.join(HERE, name + '.py'))
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    MODULES[name] = module
    return module


def git(folder, *args, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    done = subprocess.run(['git', '-C', folder, *args], capture_output=True, env=dict(env, GIT_NO_REPLACE_OBJECTS='1'))
    if check and done.returncode:
        raise Refused('git %s failed: %s' % (args[0], done.stderr.decode(errors='replace').strip()[:200]))
    return done.returncode, done.stdout.decode(errors='replace').strip()


@contextlib.contextmanager
def lock(home):
    """Hold an exclusive flock on `<home>/.install.lock` for the block; Refused when another process holds it. flock
    keeps no pid, and a file left behind without a holder does not block."""
    home = os.path.expanduser(home)
    os.makedirs(home, mode=0o700, exist_ok=True)
    descriptor = os.open(os.path.join(home, '.install.lock'), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('another install is running') from None
        yield
    finally:
        os.close(descriptor)


def write_private(path, data):
    """Replace `path` atomically with a 0600 file holding `data`."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(dir=folder, prefix='.new-')
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(data)
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        os.unlink(temp)
        raise


def deny_rules(home, files):
    """Every harness settings file exists and names the service home (the deny rule of plan section 2)."""
    for name in files:
        path = os.path.expanduser(name)
        try:
            with open(path, encoding='utf-8') as handle:
                text = handle.read()
        except OSError:
            raise Refused('no deny rule: %s cannot be read' % name) from None
        if home not in text and home.replace(os.path.expanduser('~'), '~', 1) not in text:
            raise Refused('no deny rule: %s does not name %s' % (name, home))


def evidence_roots(home):
    """The `dropbox_local_path` of each project's service config, as absolute paths that exist (the unit binds them in)."""
    roots = []
    for config in sorted(glob.glob(os.path.join(home, 'projects', '*', 'config.json'))):
        try:
            with open(config, encoding='utf-8') as handle:
                value = json.load(handle).get('dropbox_local_path')
        except (OSError, ValueError, AttributeError):
            raise Refused('%s is missing or not a JSON object' % config) from None
        if value is None:
            continue
        path = os.path.realpath(os.path.expanduser(str(value)))
        if not os.path.isdir(path):
            raise Refused('the evidence root of %s does not exist' % os.path.basename(os.path.dirname(config)))
        if path not in roots:
            roots.append(path)
    return roots


def cache_path(home, name, value):
    """The checked absolute path of project `name`'s `gate_cache` `value`, or None when no such folder exists. Refused:
    not a string, not absolute, through a symbolic link, or overlapping the service home. The one copy of the rules."""
    if not isinstance(value, str):
        raise Refused('the gate_cache of %s is not a string' % name)
    given = os.path.normpath(os.path.expanduser(value))
    if not os.path.isabs(given):
        raise Refused('the gate_cache of %s is not an absolute path' % name)
    if not os.path.isdir(given):
        return None
    path = os.path.realpath(given)
    if path != given:
        raise Refused('the gate_cache of %s goes through a symbolic link' % name)
    inside = os.path.realpath(home)
    if path == inside or path.startswith(inside + os.sep) or inside.startswith(path + os.sep):
        raise Refused('the gate_cache of %s overlaps the service home' % name)
    return path


def gate_cache_roots(home):
    """The `gate_cache` of each project's service config (the hooks' cache folder), as absolute paths that exist; one
    that does not is skipped. The unit binds them in read-only: the gate reads them and never writes there."""
    roots = []
    for config in sorted(glob.glob(os.path.join(home, 'projects', '*', 'config.json'))):
        try:
            with open(config, encoding='utf-8') as handle:
                value = json.load(handle).get('gate_cache')
        except (OSError, ValueError, AttributeError):
            raise Refused('%s is missing or not a JSON object' % config) from None
        if not value:
            continue
        path = cache_path(home, os.path.basename(os.path.dirname(config)), value)
        if path and path not in roots:
            roots.append(path)
    return roots


def configured_live(top, commit):
    """The `release.live_checkout` of the profile at `commit` ('' when unset, or when that commit holds no `factory.toml`).
    Read with the loader's home-less `load_at`: no home, no fetch."""
    if not COMMIT_ID.fullmatch(commit or '') or git(top, 'cat-file', '-e', commit + ':factory.toml', check=False)[0]:
        return ''
    loader = sibling('profile')
    try:
        return loader.load_at(top, commit)[0]['release']['live_checkout']
    except loader.Refusal as error:
        raise Refused('the profile at %s cannot be read: %s' % (commit, str(error)[:200])) from None


def live_only(checkout, commit=None):
    """Refuse a checkout that is not the live checkout: the profile's `release.live_checkout` when set (compared as real
    paths with the checkout's top folder, so a link to it is it and a subfolder of a clone is that clone), else any
    linked worktree of the repository."""
    top = os.path.realpath(git(checkout, 'rev-parse', '--show-toplevel')[1])
    live = configured_live(top, commit)
    if live:
        if os.path.realpath(live) != top:
            raise Refused('%s is not the live checkout %s: install only from the live checkout' % (checkout, live))
        return
    gitdir = git(checkout, 'rev-parse', '--path-format=absolute', '--git-dir')[1]
    common = git(checkout, 'rev-parse', '--path-format=absolute', '--git-common-dir')[1]
    if os.path.realpath(gitdir) != os.path.realpath(common):
        raise Refused('%s is a linked worktree: install only from the live checkout, the repository\'s own checkout '
                      '(%s)' % (checkout, os.path.dirname(common) if os.path.basename(common) == '.git' else common))


def checkout_state(checkout, commit):
    if git(checkout, 'status', '--porcelain', '--ignored=no')[1]:
        raise Refused('the release checkout is not clean')
    if git(checkout, 'rev-parse', 'HEAD')[1] != commit:
        raise Refused('the release checkout is not at %s' % commit)


def fetch(home, source, release, commit):
    """Fetch `main` and the tags of `source` into the mirror; the tag must be the commit and the commit on main."""
    mirror = os.path.join(home, 'mirror.git')
    if not os.path.isdir(mirror):
        os.makedirs(home, mode=0o700, exist_ok=True)
        git(home, 'init', '--bare', '-q', mirror)
    git(mirror, 'fetch', '-q', '--no-tags', source, '+refs/heads/main:refs/heads/main', '+refs/tags/*:refs/tags/*')
    tag = git(mirror, 'rev-parse', '--verify', '-q', 'refs/tags/%s^{commit}' % release, check=False)[1]
    if tag != commit:
        raise Refused('tag %s is %s, not %s' % (release, tag or 'missing', commit))
    if git(mirror, 'merge-base', '--is-ancestor', commit, 'refs/heads/main', check=False)[0]:
        raise Refused('%s is not on main' % commit)
    return mirror


def pinned(home):
    """The commit of the current pin, or None."""
    try:
        with open(os.path.join(home, 'service.toml'), encoding='utf-8') as handle:
            found = re.search(r'^commit = "([0-9a-f]{40})"$', handle.read(), re.M)
    except OSError:
        return None
    return found.group(1) if found else None


def changed(mirror, old, commit):
    """The files under runner/ and the loader that differ from the current pin (all of them without a pin)."""
    if old is None or git(mirror, 'cat-file', '-e', old + '^{commit}', check=False)[0]:
        return git(mirror, 'ls-tree', '-r', '--name-only', commit, '--', *PATHS)[1].splitlines()
    return git(mirror, 'diff', '--name-only', old, commit, '--', *PATHS)[1].splitlines()


def seal(partial, final):
    """Write the sha256 list, make every file and folder read-only and rename `partial` to `final`."""
    rows = []
    for folder, _dirs, names in sorted(os.walk(partial)):
        for name in sorted(names):
            path = os.path.join(folder, name)
            with open(path, 'rb') as handle:
                rows.append('%s  %s' % (hashlib.sha256(handle.read()).hexdigest(), os.path.relpath(path, partial)))
    with open(os.path.join(partial, 'SHA256SUMS'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(rows) + '\n')
    for folder, _dirs, names in os.walk(partial, topdown=False):
        for name in names:
            os.chmod(os.path.join(folder, name), 0o444)
        os.chmod(folder, 0o555)
    os.rename(partial, final)


def remove(path):
    for folder, _dirs, _names in os.walk(path):
        os.chmod(folder, 0o700)
    shutil.rmtree(path)


def hashed(requirements):
    """True when the requirements name at least one package and each carries a --hash."""
    lines = [line for line in requirements.replace('\\\n', ' ').splitlines() if line.strip() and not line.lstrip().startswith('#')]
    return bool(lines) and all('--hash=sha256:' in line for line in lines)


def make_venv(home, commit):
    """Build venv/<commit>/ from the release's own requirements with --require-hashes."""
    release = os.path.join(home, 'releases', commit)
    with open(os.path.join(release, REQUIREMENTS), encoding='utf-8') as handle:
        if not hashed(handle.read()):
            raise Refused('%s has a requirement without a hash' % REQUIREMENTS)
    target = os.path.join(home, 'venv', commit)
    subprocess.run([sys.executable, '-m', 'venv', target], check=True)
    subprocess.run([os.path.join(target, 'bin', 'python'), '-m', 'pip', 'install', '--require-hashes', '-r',
                    os.path.join(release, REQUIREMENTS)], check=True)


def install(args, systemctl=lambda *a: subprocess.run(['systemctl', '--user', *a]).returncode, venv=make_venv,
            out=sys.stdout):
    """The whole install; `systemctl` and `venv` are passed in so a test calls neither. Returns the exit code."""
    home = os.path.realpath(os.path.expanduser(args.home))
    live_only(args.checkout, args.commit)
    deny_rules(home, args.settings)
    checkout_state(args.checkout, args.commit)
    source = args.source or git(args.checkout, 'remote', 'get-url', 'origin')[1]
    mirror = fetch(home, source, args.release, args.commit)
    roots = evidence_roots(home) + gate_cache_roots(home)
    files = changed(mirror, pinned(home), args.commit)
    print('changed since the current pin (%d):' % len(files), file=out)
    for name in files:
        print('  ' + name, file=out)
    if not args.go:
        print('nothing installed; read the list, then run again with --go', file=out)
        return 0
    releases = os.path.join(home, 'releases')
    os.makedirs(releases, mode=0o700, exist_ok=True)
    partial, final = os.path.join(releases, args.commit + '.partial'), os.path.join(releases, args.commit)
    if os.path.lexists(partial):
        remove(partial)
    if not os.path.isdir(final):
        sibling('trusted_base').materialise(mirror, args.commit, PATHS, partial)
        seal(partial, final)
    complete = os.path.join(home, 'venv', args.commit, 'COMPLETE')
    if not os.path.exists(complete):
        if os.path.lexists(os.path.dirname(complete)):
            remove(os.path.dirname(complete))
        venv(home, args.commit)
        os.makedirs(os.path.dirname(complete), mode=0o700, exist_ok=True)
        write_private(complete, b'')
    unit = sibling('publisher_unit')
    unit_path = os.path.join(os.path.expanduser(args.unit_dir), unit.NAME)
    write_private(unit_path, unit.render(home, args.commit, roots).encode())
    write_private(os.path.join(home, 'service.toml'), ('release = "%s"\ncommit = "%s"\n' % (args.release, args.commit)).encode())
    for step in (('daemon-reload',), ('restart', unit.NAME)):
        if systemctl(*step):
            raise Refused('systemctl --user %s failed; the pin is written, restart the unit by hand' % ' '.join(step))
    print('installed %s (%s)' % (args.release, args.commit), file=out)
    return 0


def rebind(home, unit_dir, out=sys.stdout, systemctl=None):
    """Re-render the unit for the current pin, with every listed project's evidence root bound in, and ask it to
    restart (`systemctl` passed in); a new project's root is otherwise hidden from the sandbox. No pin: refused."""
    home = os.path.realpath(os.path.expanduser(home))
    commit = pinned(home)
    if commit is None:
        raise Refused('no release is pinned in %s: install one first (--release, --commit)' % home)
    unit, roots = sibling('publisher_unit'), evidence_roots(home) + gate_cache_roots(home)
    write_private(os.path.join(os.path.expanduser(unit_dir), unit.NAME), unit.render(home, commit, roots).encode())
    if systemctl and (systemctl('daemon-reload') or systemctl('try-restart', unit.NAME)):
        raise Refused('systemctl --user failed; the unit is written, restart %s by hand' % unit.NAME)
    print('unit re-rendered for %s with %d evidence root(s)' % (commit, len(roots)), file=out)
    return 0


def acknowledge(home, project, digest, out=sys.stdout, systemctl=None):
    """Store `digest` as the project's policy pin, keeping the rest of its config; `systemctl` (when given) asks a running
    unit to restart, because a worker reads the pin once, at its start."""
    if not NAME.fullmatch(project) or not DIGEST.fullmatch(digest):
        raise Refused('a project name and a 64-hex sha256 are required')
    path = os.path.join(os.path.expanduser(home), 'projects', project, 'config.json')
    try:
        with open(path, encoding='utf-8') as handle:
            config = json.load(handle)
    except (OSError, ValueError):
        raise Refused('%s is missing or not JSON' % path) from None
    if not isinstance(config, dict):
        raise Refused('%s is not a JSON object' % path)
    config['policy_sha256'] = digest
    write_private(path, json.dumps(config).encode())
    print('policy of %s acknowledged: %s' % (project, digest), file=out)
    if systemctl:
        unit_name = sibling('publisher_unit').NAME
        print('asked %s to restart' % unit_name if not systemctl('try-restart', unit_name) else 'restart %s by hand' % unit_name, file=out)
    return 0


def set_gate_cache(home, unit_dir, project, path, out=sys.stdout, systemctl=None):
    """Store `path` as the project's `gate_cache` (checked as `gate_cache_roots` checks it, and it must exist), keeping the
    rest of its config, re-render the unit for the current pin and ask a running unit to restart. Refused with the config
    as it was: unknown project, a failed check, nothing pinned, or a unit that cannot be rendered."""
    if not NAME.fullmatch(project):
        raise Refused('a project name is required')
    home = os.path.expanduser(home)
    config_path = os.path.join(home, 'projects', project, 'config.json')
    try:
        with open(config_path, 'rb') as handle:
            before = handle.read()
        config = json.loads(before)
    except (OSError, ValueError):
        raise Refused('%s is missing or not JSON' % config_path) from None
    if not isinstance(config, dict):
        raise Refused('%s is not a JSON object' % config_path)
    checked = cache_path(home, project, path)
    if checked is None:
        raise Refused('the gate_cache of %s is not an existing folder' % project)
    if pinned(os.path.realpath(home)) is None:
        raise Refused('no release is pinned in %s: install one first (--release, --commit)' % home)
    config['gate_cache'] = checked
    write_private(config_path, json.dumps(config).encode())
    try:
        rebind(home, unit_dir, out=io.StringIO())
    except BaseException:
        write_private(config_path, before)
        raise
    print('gate_cache of %s set to %s; unit re-rendered' % (project, checked), file=out)
    if systemctl:
        unit_name = sibling('publisher_unit').NAME
        if systemctl('daemon-reload') or systemctl('try-restart', unit_name):
            raise Refused('systemctl --user failed; the config and unit are written, restart %s by hand' % unit_name)
        print('asked %s to restart' % unit_name, file=out)
    return 0


def repair_projects(home, go, out=sys.stdout):
    """Propose (and with `go` write) the name fixes for projects.toml; 0 repaired or nothing to do, 1 a fault it will not guess."""
    projects = sibling('publisher_projects')
    home = os.path.expanduser(home)
    try:
        with open(os.path.join(home, 'projects.toml'), encoding='utf-8') as handle:
            text = handle.read()
    except OSError:
        raise Refused('projects.toml is unreadable') from None
    try:
        new, changes, unresolved = projects.repair(text)
    except projects.Invalid as error:
        raise Refused(str(error)) from None
    for old, name in changes:
        print('name "%s" -> "%s"' % (old, name), file=out)
    for number, field in unresolved:
        print('[[project]] %d: field %s is invalid; not guessed' % (number, field), file=out)
    if unresolved:
        print('nothing written', file=out)
        return 1
    if not changes:
        print('nothing to repair', file=out)
    elif go:
        projects.rewrite_projects(home, new)
        print('projects.toml repaired', file=out)
    else:
        print('nothing written; run again with --go', file=out)
    return 0


def parser():
    found = argparse.ArgumentParser(description='Install a checked factory release for the publisher, or acknowledge a policy.')
    found.add_argument('--release')
    found.add_argument('--commit')
    found.add_argument('--ack-policy', metavar='PROJECT')
    found.add_argument('--sha256')
    found.add_argument('--gate-cache', metavar='PROJECT')
    found.add_argument('--projects-repair', action='store_true')
    found.add_argument('--path')
    found.add_argument('--home', default=HOME)
    found.add_argument('--checkout', default=os.getcwd())
    found.add_argument('--source')
    found.add_argument('--settings', action='append')
    found.add_argument('--unit-dir', default=UNIT_DIR)
    found.add_argument('--go', action='store_true')
    return found


def main(argv=None):
    args = parser().parse_args(argv)
    args.settings = args.settings or list(SETTINGS)
    try:
        if args.release and not (args.projects_repair or args.ack_policy or args.gate_cache):
            live_only(args.checkout, args.commit)  # before the lock: a refusal must not create the home or its lock file
        with lock(args.home):
            return verb(args)
    except (Refused, sibling('trusted_base').Refused, sibling('publisher_projects').Invalid) as error:
        print('refused: %s' % error, file=sys.stderr)
        return 1


def verb(args):
    """The one verb the arguments name; `main` holds the lock around it."""
    if args.projects_repair:
        if args.release or args.commit or args.sha256 or args.ack_policy or args.gate_cache or args.path:
            parser().error('--projects-repair takes --home and --go and nothing else')
        return repair_projects(args.home, args.go, out=sys.stdout)
    if args.ack_policy:
        if not args.sha256 or args.release or args.commit:
            parser().error('--ack-policy takes --sha256 and nothing else of the install')
        return acknowledge(args.home, args.ack_policy, args.sha256,
                           systemctl=lambda *a: subprocess.run(['systemctl', '--user', *a]).returncode)
    if args.gate_cache:
        if not args.path or args.release or args.commit or args.sha256 or args.ack_policy:
            parser().error('--gate-cache takes --path (and --home, --unit-dir) and nothing else of the install')
        return set_gate_cache(args.home, args.unit_dir, args.gate_cache, args.path,
                              systemctl=lambda *a: subprocess.run(['systemctl', '--user', *a]).returncode)
    if args.path or not args.release or not args.commit or not COMMIT_ID.fullmatch(args.commit) or not RELEASE.fullmatch(args.release) or args.sha256:
        parser().error('--release and --commit (40 hex) are required')
    return install(args)


if __name__ == '__main__':
    sys.exit(main())
