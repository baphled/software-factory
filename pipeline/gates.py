#!/usr/bin/env python3
"""gates.py: run a project's gates and commands exactly as its profile (factory.toml) writes them.

  gates.py run --phase PHASE --worktree DIR [--var NAME=VALUE ...]
  gates.py run --phase PHASE --base SHA [--job JOB] [--msgfile FILE] [--worktree DIR] [--var NAME=VALUE ...]
  gates.py command NAME --worktree DIR [--var NAME=VALUE ...] [--capture FILE]

`run` runs the profile's [[gates]] of one phase (pre-commit, commit-msg, pre-push, precheck or ci), in the order
written, in DIR (the current folder with --base).
`command` runs one of the profile's [commands] (commit, push, merge, release, release_dry_run, free_disk); an
empty table is the built-in: commit `git commit -q -F $FACTORY_MSG` (plus one last line, `<TRAILER>: <META_REF>`,
when ship.sh binds those two: the admission record named in the profile's commit trailer; never a second such
line), push `git push -f -u $FACTORY_REMOTE
$FACTORY_BRANCH`, merge `gh pr merge $FACTORY_PR --merge`; free_disk has none and does nothing.

Where the profile comes from: profile.sh's factory_load exports FACTORY_RUN_JSON, the loaded profile's gates and
commands as JSON (profile.py env); nothing here reads a file of the worktree, and nothing is ever evaluated by a
shell. A program that has not called factory_load has no FACTORY_RUN_JSON: exit 2.
With --base SHA (a 40-hex commit id) `run` is the entry of a git hook or a CI job and needs no home, no
FACTORY_RUN_JSON and no network: the profile is the `factory.toml` of that commit (profile.py load_at), the
integration tip or the pull request's base, never the working tree and never the change under review; SHA is also
$FACTORY_BASE_SHA. With --base the commit's profile wins: an inherited FACTORY_RUN_JSON (a hook run by a script that
loaded the profile) is dropped and no gate sees it. A profile that is missing, invalid or at a
commit the repository lacks is exit 4: nothing runs and nothing passes. --job JOB (phase ci only) runs the ci gates
whose `job` is JOB; a job no gate names is exit 2. --msgfile FILE (and only for commit-msg) is bound as
$FACTORY_MSGFILE, made absolute. A gate with `each = "commit"` runs once per commit of SHA..HEAD, oldest first,
with $FACTORY_COMMIT (the id) and $FACTORY_SUBJECT (the subject line) bound; no commit, nothing to run. Those
variables, and $FACTORY_MSGFILE outside commit-msg, are unbound elsewhere: a refusal.

Words: `$FACTORY_NAME` in any word of argv, in a gate's env table and in a log name is replaced by the value bound
to NAME: the `--var`s the caller gives, and from the loaded profile TOOLS (paths.tools), WORK (paths.work), REMOTE,
INTEGRATION_BRANCH and RELEASE_WORKTREE (repository), CHECKS_COMMIT_POLICY, CHECKS_BRANCH_PATTERN, CHECKS_BUDGETS,
CHECKS_BUDGET_PREFIX and CHECKS_CHANGE_KINDS (the optional `checks` keys the generic checks read, empty when not set),
EVIDENCE_REF_PREFIX, EVIDENCE_ATTEMPTS and RECORDS_PROJECT_METADATA_TYPE (the metadata guard's data), and PIPELINE,
the folder of this file (a gate runs `$FACTORY_PIPELINE/checks/subject.py` and the others). One pass: a value is never
expanded again. A name that is not
bound is a refusal, before anything runs. The words go to the program one each, as they are. In `bash -c SCRIPT ARGS...`
SCRIPT is code and is never expanded: values reach it through ARGS ($0, $1...).

Each gate or command: the program runs with stdin closed and its standard output and error together captured
(`timeout SECONDS` goes before it when the gate has a timeout; 124 and 137 mean it ran out of time). `log` (a file
name under paths.work) receives the whole output. Then strip_colour, filter (a Python regex searched in each line)
and output (full, quiet, tail:N, head:N) say what is printed, as bytes, with no decoding. A failed gate with an
error_output (same forms) prints that of the raw output instead (no filter). on_timeout and on_error (with {exit})
are printed before the output, when they apply, and after it when the output is full and unfiltered (the way a shell
script prints its output and then its message). `when_paths`: the gate runs only when `git diff --raw -z --no-renames
$FACTORY_BASE_SHA HEAD` lists one of them whole (exact strings, no glob; both sides of a rename, and a mode or
type change, count; a diff that fails or names a path that is not UTF-8 runs the gate).

`trusted` and `trusted_from` (base or tip) make a gate run from a private copy of those paths at one commit, not from
the change, every copy of the phase made before its first gate runs (trusted_base.py says how, and what is refused: exit 4, never a run from the working tree). $FACTORY_CANDIDATE
is then the worktree.

Phases: precheck prints `== NAME` before each gate (`== NAME (reported, not required)` when it does not block),
runs every gate, prints `FAILED (exit N)` after a blocking one that failed and exits 1 at the end. The other phases
stop at the first blocking failure, naming it on stderr, and exit 1. A gate that does not block never stops
anything. `command` exits with its program's status.

The project's virtualenv: every gate and command runs with `<home>/venv/bin` first on PATH (the home is FACTORY_HOME, else
the working folder's own, as profile.py places it), in the inherited environment, in a gate's own `env` and in a trusted
gate's private one; a home with no venv changes nothing. When the profile declares `[python]` (a requirements file or
imports) `run` first checks that the venv exists, that its record (`venv-installed.txt`) names the sha256 of the
requirements file in the worktree being gated, and that each declared module imports with its python; when one does
not it stops before any gate, exit 4, with one line, `software-factory: run install.sh --project <dir> --profile-ref
<ref> (...)`, the ref being the one in `<home>/source.toml`:
a gate never runs, or skips a check, on a Python that lacks a declared package. `command` puts the venv on PATH and
makes no such check.

A gate is never skipped because its tool is missing: a program that cannot start is exit 127 (126 when it cannot
be run), a failure like any other, so a blocking gate that cannot run stops the phase with exit 1.

Exits: 0 done; 1 a blocking gate failed; 2 usage (no run spec, a bad --var or --base, an unknown phase, command or
job, --msgfile where it does not belong or missing where it is needed, when_paths without BASE_SHA); 4 refused (an
unbound variable, an empty argv, an unsafe log name, a --capture file that cannot be written, a profile that cannot
be read at --base, a gate whose phase does not take its `job` or `each`, a declared venv that is missing or no longer
imports a declared module).
Standard library only.
"""
import argparse
import collections
import contextlib
import hashlib
import importlib.util
import itertools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib

PHASES = ('pre-commit', 'commit-msg', 'pre-push', 'precheck', 'ci')
COMMIT_ID = re.compile(r'[0-9a-f]{40}')
COMMANDS = ('commit', 'merge', 'push', 'release', 'release_dry_run', 'free_disk')
BUILTIN = {'commit': {'argv': ['git', 'commit', '-q', '-F', '$FACTORY_MSG'], 'output': 'full'},
           'push': {'argv': ['git', 'push', '-f', '-u', '$FACTORY_REMOTE', '$FACTORY_BRANCH'], 'output': 'full'},
           'merge': {'argv': ['gh', 'pr', 'merge', '$FACTORY_PR', '--merge'], 'output': 'tail:1'}}
BOUND_FROM_PROFILE = {'TOOLS': 'FACTORY_PATHS_TOOLS', 'WORK': 'FACTORY_PATHS_WORK',
                      'REMOTE': 'FACTORY_REPOSITORY_REMOTE',
                      'INTEGRATION_BRANCH': 'FACTORY_REPOSITORY_INTEGRATION_BRANCH',
                      'RELEASE_WORKTREE': 'FACTORY_REPOSITORY_RELEASE_WORKTREE',
                      'CHECKS_COMMIT_POLICY': 'FACTORY_CHECKS_COMMIT_POLICY',
                      'CHECKS_BRANCH_PATTERN': 'FACTORY_CHECKS_BRANCH_PATTERN',
                      'CHECKS_BUDGETS': 'FACTORY_CHECKS_BUDGETS', 'CHECKS_BUDGET_PREFIX': 'FACTORY_CHECKS_BUDGET_PREFIX',
                      'CHECKS_CHANGE_KINDS': 'FACTORY_CHECKS_CHANGE_KINDS',
                      'CHECKS_LABEL_KINDS': 'FACTORY_CHECKS_LABEL_KINDS',
                      'CHECKS_PLAIN_NAMES': 'FACTORY_CHECKS_PLAIN_NAMES',
                      'CHECKS_BARE_CODE_LIMIT': 'FACTORY_CHECKS_BARE_CODE_LIMIT',
                      'CHECKS_NOT_CODES': 'FACTORY_CHECKS_NOT_CODES',
                      'EVIDENCE_REF_PREFIX': 'FACTORY_EVIDENCE_REF_PREFIX',
                      'EVIDENCE_ATTEMPTS': 'FACTORY_EVIDENCE_ATTEMPTS',
                      'RECORDS_PROJECT_METADATA_TYPE': 'FACTORY_RECORDS_PROJECT_METADATA_TYPE'}
CHECK_KEYS = ('commit_policy', 'branch_pattern', 'budgets', 'budget_prefix', 'change_kinds', 'label_kinds',
              'plain_names', 'bare_code_limit', 'not_codes')
VARIABLE = re.compile(r'\$(FACTORY_[A-Z0-9_]+)')
VAR_NAME = re.compile(r'[A-Z][A-Z0-9_]*')
OUTPUT = re.compile(r'full|quiet|(?:tail|head):[1-9][0-9]*')
COLOUR = re.compile(rb'\x1b\[[0-9;]*m')
TIMED_OUT = (124, 137)  # timeout's own status, and a process it had to kill
USAGE, REFUSED = 2, 4
VENV_BIN = ''  # `<home>/venv/bin` when the home has a venv: set once by main(), first on PATH for every program run
PROBE = ('import importlib, sys\nfor name in sys.argv[1:]:\n    try:\n        importlib.import_module(name)\n'
         '    except Exception:\n        print(name)\n        sys.exit(1)\n')


class Stop(Exception):
    """The run cannot go on: `code` is the exit status, `text` what is said on stderr."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


SHELLS = ('bash', 'sh', 'dash', 'zsh', 'ksh')
TAKES_ARGUMENT = ('-u', '-C', '-S', '-o', '+o', '-O', '+O')


def shell_script(argv):
    """The index of the script in `[env [OPTION|NAME=VALUE]...] SHELL [OPTION...] -c SCRIPT ARGS...`, else -1. -c may
    be in any cluster of options (-c, -lc, -ec, -euc); a script is code, so no value is ever put into it: the profile
    hands values over as the positional arguments after it."""
    index = 0
    if argv and os.path.basename(argv[0]) == 'env':
        index = 1
        while index < len(argv) and (argv[index].startswith('-') or '=' in argv[index]):
            index += 2 if argv[index] in TAKES_ARGUMENT else 1
    if index >= len(argv) or os.path.basename(argv[index]) not in SHELLS:
        return -1
    index += 1
    while index < len(argv) and argv[index][:1] in '-+' and len(argv[index]) > 1 and argv[index] != '--':
        word = argv[index]
        if word[0] == '-' and word[1] != '-' and 'c' in word[1:]:
            return index + 1 if index + 1 < len(argv) else -1
        index += 2 if word in TAKES_ARGUMENT else 1
    return -1


class Step:
    """One gate or command, expanded and checked before anything runs."""

    def __init__(self, kind, name, item, bound, work):
        self.name = name
        self.blocking = item.get('blocking', True)
        self.timeout = item.get('timeout', 0)
        self.when_paths = tuple(item.get('when_paths', ()))
        self.output = item.get('output', 'full')
        try:
            self.filter = re.compile(item['filter'].encode()) if item.get('filter') else None
        except (re.error, AttributeError) as error:
            raise Stop(REFUSED, 'gate %s: filter is not a regular expression: %s' % (name, error)) from None
        self.strip_colour = bool(item.get('strip_colour'))
        self.on_timeout, self.on_error = item.get('on_timeout', ''), item.get('on_error', '')
        self.error_output = item.get('error_output', '')
        self.where = '%s %s' % (kind, name)
        argv = item.get('argv')
        if not (isinstance(argv, list) and argv and all(isinstance(word, str) for word in argv)):
            raise Stop(REFUSED, '%s: argv is not a non-empty list of strings' % self.where)
        if not (OUTPUT.fullmatch(str(self.output)) and (not self.error_output or OUTPUT.fullmatch(str(self.error_output)))
                and isinstance(self.timeout, int) and self.timeout >= 0):
            raise Stop(REFUSED, '%s: output or timeout is not one the schema allows' % self.where)
        script = shell_script(item['argv'])
        self.argv = [word if index == script else self.expand(word, bound) for index, word in enumerate(item['argv'])]
        self.env = {key: self.expand(value, bound) for key, value in item.get('env', {}).items()}
        self.log = self.log_path(self.expand(item.get('log', ''), bound), work)

    def expand(self, text, bound):
        def value(match):
            name = match.group(1)[len('FACTORY_'):]
            if name not in bound:
                raise Stop(REFUSED, '%s: %s is not bound' % (self.where, match.group(1)))
            return bound[name]
        return VARIABLE.sub(value, text)

    def log_path(self, name, work):
        if not name:
            return ''
        if '/' in name or name in ('.', '..') or re.search(r'[\x00-\x1f\x7f]', name) or not work:
            raise Stop(REFUSED, '%s: %r is not a file name under paths.work' % (self.where, name))
        return os.path.join(work, name)


def bind(pairs):
    """The variables a program may name: the caller's --vars and the loaded profile's own."""
    bound = {name: os.environ[source] for name, source in BOUND_FROM_PROFILE.items() if source in os.environ}
    bound['PIPELINE'] = os.path.dirname(os.path.realpath(__file__))  # the factory's own folder: checks/ is under it
    given = set()
    for pair in pairs:
        name, equals, value = pair.partition('=')
        if not equals or not VAR_NAME.fullmatch(name):
            raise Stop(USAGE, '--var %r: expected NAME=VALUE with NAME in capitals' % pair)
        if name in given or name in bound:
            raise Stop(USAGE, '--var %s is bound already' % name)
        given.add(name)
        bound[name] = value
    return bound


def spec():
    text = os.environ.get('FACTORY_RUN_JSON')
    if text is None:
        raise Stop(USAGE, 'FACTORY_RUN_JSON is not set: run this through profile.sh (factory_load), which exports it')
    try:
        found = json.loads(text)
        well_formed = (isinstance(found['commands'], dict) and isinstance(found['gates'], list)
                       and all(isinstance(item, dict) and isinstance(item.get('name'), str)
                               and item.get('phase') in PHASES for item in found['gates']))
    except (ValueError, KeyError, TypeError):
        well_formed = False
    if not well_formed:
        raise Stop(USAGE, 'FACTORY_RUN_JSON is not the profile\'s gates and commands')
    return found


def sibling(name):
    """A module of this folder, by its path: `-I` keeps the folder off the path, and `profile` is also a library."""
    where = os.path.join(os.path.dirname(os.path.realpath(__file__)), name + '.py')
    found = importlib.util.spec_from_file_location('factory_' + name, where)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module


def profile_module():
    return sibling('profile')


def committed(args):
    """The gates of the profile at --base, and the profile's own bindings put in the environment as profile.sh does."""
    if not COMMIT_ID.fullmatch(args.base):
        raise Stop(USAGE, '--base %r: expected a 40-hex commit id' % args.base)
    os.environ.pop('FACTORY_RUN_JSON', None)  # a nested run under a factory run: the commit's profile wins
    module = profile_module()
    try:
        values, _sha = module.load_at(args.worktree, args.base)
    except module.Refusal as error:
        raise Stop(REFUSED, 'the profile at %s: %s' % (args.base, error)) from None
    folders, remote = values['paths'], values['repository']['remote']
    os.environ.update(FACTORY_PATHS_TOOLS=folders['tools'], FACTORY_PATHS_WORK=folders['work'],
                      FACTORY_REPOSITORY_REMOTE=remote,
                      FACTORY_REPOSITORY_INTEGRATION_BRANCH=values['repository']['integration_branch'],
                      FACTORY_REPOSITORY_RELEASE_WORKTREE=values['repository']['release_worktree'],
                      FACTORY_EVIDENCE_REF_PREFIX=values['evidence']['ref_prefix'],
                      FACTORY_EVIDENCE_ATTEMPTS=values['evidence']['attempts'],
                      FACTORY_RECORDS_PROJECT_METADATA_TYPE=values['records']['project_metadata_type'],
                      **{'FACTORY_CHECKS_' + key.upper(): str(values['checks'][key]) for key in CHECK_KEYS})
    return {'gates': module.thaw(values['gates']), 'commands': module.thaw(values['commands']),
            'python': module.thaw(values['python'])}


def first_on_path(env, folder):
    """env with `folder` first on its PATH (once), whatever PATH the environment or a gate's own env gave."""
    if not folder:
        return env
    rest = [part for part in env.get('PATH', os.defpath).split(os.pathsep) if part and part != folder]
    return dict(env, PATH=os.pathsep.join([folder] + rest))


def home_of(args):
    """The project's home: FACTORY_HOME (profile.sh exports it), else, for a hook or CI job (`run --base`, which has
    no loaded profile), the working folder's own as profile.py places it; else none."""
    given = os.environ.get('FACTORY_HOME', '')
    if given:
        return given
    if args.mode != 'run' or args.base is None:
        return ''
    module = profile_module()
    try:
        return module.home_path(args.worktree)
    except module.Refusal:
        return ''


def install_command(home, project):
    """The install.sh command that rebuilds the venv, as typed: the ref (and path) are the ones <home>/source.toml
    holds; with no readable source.toml the usage form with a placeholder, and the line says so."""
    base = 'install.sh --project %s --profile-ref ' % shlex.quote(project)
    try:
        with open(os.path.join(home, 'source.toml'), 'rb') as handle:
            source = tomllib.load(handle)
        ref = source['ref']
        if not isinstance(ref, str) or not ref:
            raise ValueError(ref)
    except (OSError, ValueError, KeyError):
        return base + '<ref> (no readable source.toml in %s, name the profile ref yourself)' % (home or 'the home')
    extra = ' --profile-path %s' % shlex.quote(source['path']) if isinstance(source.get('path'), str) else ''
    return base + shlex.quote(ref) + extra


def recorded_sha(home):
    """The requirements sha256 install.sh recorded in <home>/venv-installed.txt, or '' when there is no record."""
    try:
        with open(os.path.join(home, 'venv-installed.txt'), encoding='utf-8') as handle:
            first = handle.readline().strip()
    except (OSError, ValueError):
        return ''
    return first[len('requirements-sha256 '):] if first.startswith('requirements-sha256 ') else ''


def requirements_sha(worktree, commit, relative):
    """sha256 of the requirements file at `commit` (the commit the run's profile came from), read as install.sh's
    profile.py python does, so the gate and the installer agree; '-' when it cannot be read. The worktree's own copy
    is never read: a change that edits the file is gated with the venv the base's file built."""
    module = profile_module()
    try:
        blob = module.read_blob(module.common_dir(worktree), commit, relative, '')
    except module.Refusal:
        return '-'
    return hashlib.sha256(blob).hexdigest()


def use_venv(args, found, check):
    """Fix VENV_BIN for the run and, for `run` (`check`), refuse before any gate when the profile declares packages
    and the venv is missing or cannot import one of them: no gate runs on a Python that lacks what it needs."""
    global VENV_BIN
    home = home_of(args)
    folder = os.path.join(home, 'venv', 'bin') if home else ''
    python = os.path.join(folder, 'python')
    VENV_BIN = folder if folder and os.path.isdir(folder) else ''
    declared = found.get('python') or {}
    modules = [name for name in declared.get('imports') or [] if isinstance(name, str)]
    if not check or not (declared.get('requirements') or modules):
        return
    project = os.environ.get('FACTORY_PROJECT_ROOT') or (os.path.dirname(home) if home else os.path.realpath(args.worktree))
    fix = 'software-factory: run %s' % install_command(home, project)
    if not (folder and os.access(python, os.X_OK)):
        raise Stop(REFUSED, '%s (no venv at %s)' % (fix, os.path.join(home, 'venv') if home else 'the project home'))
    wanted = declared.get('requirements')
    commit = getattr(args, 'base', None) or os.environ.get('FACTORY_PROFILE_COMMIT', '')
    if wanted and recorded_sha(home) != requirements_sha(args.worktree, commit, wanted):
        raise Stop(REFUSED, '%s (venv not built from the current requirements)' % fix)
    if modules:
        try:
            probe = subprocess.run([python, '-I', '-c', PROBE, *modules], cwd=home, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, check=False)
        except OSError as error:
            raise Stop(REFUSED, '%s (cannot run %s: %s)' % (fix, python, error.strerror or error)) from None
        if probe.returncode:
            raise Stop(REFUSED, '%s (the venv cannot import %s)' % (fix, probe.stdout.strip() or 'a declared module'))


def private(path, flags):
    """open()'s opener for a file the output is kept in: created as a shell's redirection would, never through a link."""
    return os.open(path, flags | os.O_NOFOLLOW, 0o666)


# git exports these to a hook (GIT_DIR and GIT_PREFIX at least; in a worktree GIT_DIR is .git/worktrees/<name>). A gate
# that inherited them would run every git command, its tests' own temporary repositories included, against the
# repository the hook runs for. Each gate finds its repository from its own working directory instead.
REPOSITORY_VARIABLES = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX', 'GIT_COMMON_DIR',
                        'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_GRAFT_FILE',
                        'GIT_SHALLOW_FILE', 'GIT_CONFIG')


def without_repository_variables(env):
    """env without git's repository-locating variables, so a program finds its repository from its own folder."""
    return {key: value for key, value in env.items() if key not in REPOSITORY_VARIABLES}


def execute(step, cwd, env=None):
    """(status, a file holding the program's whole output, rewound): the output is also written to the step's log.
    The output lives in a temporary file, so a program that prints a great deal costs no memory here."""
    out = tempfile.TemporaryFile()
    try:
        with contextlib.ExitStack() as stack:
            sink = stack.enter_context(open(step.log, 'wb', opener=private)) if step.log else None
            command = (['timeout', str(step.timeout)] if step.timeout else []) + step.argv
            try:
                # The inherited environment loses git's repository variables; an env the caller built (a trusted
                # gate's private one, which names its candidate on purpose) is used exactly as given.
                given = without_repository_variables(dict(os.environ, **step.env)) if env is None else env
                given = first_on_path(given, VENV_BIN)  # the home's venv before whatever PATH a gate or hook gave
                done = subprocess.run(command, cwd=cwd, env=given, stdin=subprocess.DEVNULL,
                                      stdout=out, stderr=subprocess.STDOUT, check=False)
                status = done.returncode if done.returncode >= 0 else 128 - done.returncode
            except (OSError, ValueError) as error:
                status = 127 if isinstance(error, FileNotFoundError) else 126
                out.write(('%s: %s\n' % (step.argv[0], getattr(error, 'strerror', None) or error)).encode())
            out.seek(0)
            if sink:
                shutil.copyfileobj(out, sink)
                out.seek(0)
        return status, out
    except OSError as error:
        out.seek(0)
        out.truncate()
        out.write(('%s: cannot write %s: %s\n' % (step.where, step.log, error.strerror)).encode())
        out.seek(0)
        return 1, out


def shown(step, output, failed=False):
    """The lines of output (a rewound binary file) that the step's fields let through, as an iterator. A failed step
    with an error_output shows that form of the raw output instead: no filter, no colour stripping."""
    raw = failed and step.error_output
    form, _, count = (step.error_output if raw else step.output).partition(':')
    if form == 'quiet':
        return iter(())
    lines = (line[:-1] if line.endswith(b'\n') else line for line in output)
    if step.strip_colour and not raw:
        lines = (COLOUR.sub(b'', line) for line in lines)
    if step.filter and not raw:
        lines = (line for line in lines if step.filter.search(line))
    if form == 'tail':
        return iter(collections.deque(lines, maxlen=int(count)))
    if form == 'head':
        return itertools.islice(lines, int(count))
    return lines


def say(text, stream=None):
    stream = stream or sys.stdout
    stream.flush()
    stream.buffer.write(text if isinstance(text, bytes) else text.encode('utf-8', 'replace'))
    stream.flush()


def report(step, status, output, header=False):
    """Print what the step's run says; returns whether it ran out of time."""
    timed_out = bool(step.timeout) and status in TIMED_OUT
    if header:
        say('== %s%s\n' % (step.name, '' if step.blocking else ' (reported, not required)'))
    message = step.on_timeout if timed_out else step.on_error if status else ''
    after = step.output == 'full' and not step.filter  # a script's own output comes first, its message last
    if message and not after:
        say(message.replace('{exit}', str(status)) + '\n')
    for line in shown(step, output, failed=bool(status)):
        say(line + b'\n')
    if message and after:
        say(message.replace('{exit}', str(status)) + '\n')
    return timed_out


def listed(base, cwd):
    """The paths `git diff --raw -z --no-renames BASE HEAD` lists, whole: every added, deleted, modified and
    type- or mode-changed path, and both sides of a rename or copy (renames are not followed, so a rename into docs/
    still lists the code path it removed). None when the diff fails, or names a path that is not UTF-8 or a record
    that is not understood: every gate then runs, never fewer."""
    if base.startswith('-'):
        return None  # an option, not a revision: never handed to git
    env = {key: value for key, value in without_repository_variables(os.environ).items()
           if not key.startswith(('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_')) and key not in (
               'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT')}
    env.update(GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0')
    try:
        done = subprocess.run(['git', 'diff', '--raw', '-z', '--no-renames', '--no-ext-diff', '--ignore-submodules=none',
                               base, 'HEAD', '--'], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                              check=False, env=env)
    except OSError:
        return None  # git missing or the folder unusable
    if done.returncode:
        return None
    tokens = done.stdout.split(b'\0')
    if tokens and tokens[-1] == b'':
        tokens.pop()
    paths, at = set(), 0
    while at < len(tokens):
        meta = tokens[at].split(b' ')  # :old-mode new-mode old-id new-id STATUS
        count = 2 if len(meta) == 5 and meta[4][:1] in (b'R', b'C') else 1
        if len(meta) != 5 or not meta[0].startswith(b':') or at + count >= len(tokens):
            return None
        for name in tokens[at + 1:at + 1 + count]:
            try:
                paths.add(name.decode('utf-8'))
            except UnicodeDecodeError:
                return None
        at += 1 + count
    return paths


def commits_of(base, cwd):
    """[(id, subject)] of BASE..HEAD, oldest first; a range git cannot list is a refusal, never an empty pass."""
    done = subprocess.run(['git', 'log', '--reverse', '--format=%H %s', '%s..HEAD' % base], cwd=cwd,
                          stdin=subprocess.DEVNULL, capture_output=True, check=False)
    if done.returncode:
        raise Stop(REFUSED, 'cannot list the commits of %s..HEAD: %s' % (base, done.stderr.decode(
            'utf-8', 'replace').strip()[:200]))
    lines = done.stdout.decode('utf-8', 'replace').splitlines()
    return [tuple(line.partition(' ')[::2]) for line in lines if line]


def planned(args, found, bound, work):
    """[(gate item, Step)] of the run, every gate expanded and checked before anything runs. A per-commit gate is
    expanded once with stand-in values (an unbound name is a refusal now); it is expanded again for each commit."""
    plan = []
    for item in found['gates']:
        if item['phase'] != args.phase or (args.job is not None and item.get('job') != args.job):
            continue
        each = item.get('each', '')
        if each not in ('', 'commit') or (each and args.phase in ('pre-commit', 'commit-msg')) or (
                item.get('job') and args.phase != 'ci'):
            raise Stop(REFUSED, 'gate %s: a phase %s gate takes no job or each of that kind' % (
                item['name'], args.phase))
        stand_in = dict(bound, COMMIT='0' * 40, SUBJECT='') if each else bound
        plan.append((item, Step('gate', item['name'], item, stand_in, work)))
    if args.job is not None and not plan:
        raise Stop(USAGE, 'the profile has no ci gate with job %s' % args.job)
    return plan


def is_trusted(item):
    """A gate that sets `trusted` or `trusted_from` to anything is a trusted gate, whatever else it holds: half of the
    pair, an empty list or an unknown origin is a refusal, not a run from the working tree. (A loaded profile has both
    keys, empty, on every gate that is not one.)"""
    return bool(item.get('trusted') or item.get('trusted_from'))


def trusted_commit(args, item, bound):
    """The commit a trusted gate's copy is taken from, checked before any gate of the run starts."""
    module = sibling('trusted_base')
    try:
        if not (isinstance(item.get('trusted'), list) and item['trusted']):
            raise module.Refused('trusted is not a non-empty list of paths')
        return module.resolve(args.worktree, item.get('trusted_from'), bound)
    except module.Refused as error:
        raise Stop(REFUSED, 'gate %s: %s' % (item['name'], error)) from None


def copies(args, plan, origins, stack):
    """{id(item): folder} of the private copy of every trusted gate's paths of the run, all made now, before the first
    gate executes (a gate that runs the change's code could otherwise rewrite the objects a later copy reads), and
    held by `stack` until the run ends. A copy that cannot be made is a refusal, never a run from the working tree."""
    module = sibling('trusted_base')
    made = {}
    for item, _step in plan:
        if id(item) in origins and id(item) not in made:
            try:
                made[id(item)] = stack.enter_context(module.copy(args.worktree, origins[id(item)], item['trusted']))
            except module.Refused as error:
                raise Stop(REFUSED, 'gate %s: %s' % (item['name'], error)) from None
    return made


def executions(args, item, runs, where):
    """(step, commit id, status, output) of each run of a gate, in order, as it goes. A trusted gate (`where` is its
    copy, from copies()) runs in that folder with the checker's environment."""
    module = sibling('trusted_base')
    try:
        for one, sha in runs:
            env = module.environment(args.worktree, where, one.env, VENV_BIN) if where else None
            yield (one, sha) + execute(one, where or args.worktree, env)
    except module.Refused as error:
        raise Stop(REFUSED, 'gate %s: %s' % (item['name'], error)) from None


def run_phase(args, found, bound):
    with contextlib.ExitStack() as stack:
        return run_gates(args, found, bound, stack)


def run_gates(args, found, bound, stack):
    work = os.environ.get('FACTORY_PATHS_WORK', '')
    if any(is_trusted(item) for item in found['gates'] if item['phase'] == args.phase):
        if 'CANDIDATE' in bound:
            raise Stop(USAGE, '--var CANDIDATE is the change\'s worktree, bound by gates.py for a trusted gate')
        bound = dict(bound, CANDIDATE=os.path.realpath(args.worktree))
    plan = planned(args, found, bound, work)
    if 'BASE_SHA' not in bound and any(step.when_paths or item.get('each') for item, step in plan):
        raise Stop(USAGE, 'a gate with when_paths or each needs --var BASE_SHA=<commit> (or --base)')
    every = args.phase == 'precheck'
    failed, listing, range_ = False, [], []  # each asked for once, when the first gate that needs it is reached
    origins = {id(item): trusted_commit(args, item, bound) for item, _step in plan if is_trusted(item)}
    folders = copies(args, plan, origins, stack)
    for item, step in plan:
        if step.when_paths:
            if not listing:
                listing.append(listed(bound['BASE_SHA'], args.worktree))
            if listing[0] is not None and not listing[0].intersection(step.when_paths):
                continue
        if item.get('each'):
            if not range_:
                range_.append(commits_of(bound['BASE_SHA'], args.worktree))
            runs = [(Step('gate', step.name, item, dict(bound, COMMIT=sha, SUBJECT=subject), work), sha)
                    for sha, subject in range_[0]]
        else:
            runs = [(step, '')]
        if every:
            say('== %s%s\n' % (step.name, '' if step.blocking else ' (reported, not required)'))
        with contextlib.closing(executions(args, item, runs, folders.get(id(item)))) as done:
            for one, sha, status, output in done:
                with output:
                    timed_out = report(one, status, output)
                if status == 0:
                    continue
                what = ('timed out after %d s' % step.timeout) if timed_out else 'failed (exit %d)' % status
                what += ' on commit %s' % sha[:12] if sha else ''
                if step.blocking:
                    failed = True
                    if every:
                        say('FAILED (exit %d)\n' % status)
                        break
                    say('gate %s %s\n' % (step.name, what), sys.stderr)
                    return 1
                if not (step.on_timeout if timed_out else step.on_error):
                    say('gate %s: %s (not blocking)\n' % (step.name, 'timed out after %d s' % step.timeout
                                                          if timed_out else 'exit %d' % status))
    return 1 if failed else 0


def trailed_message(bound):
    """A private copy of the message file `$FACTORY_MSG` with `<TRAILER>: <META_REF>` as its last line, or None.

    None (commit the message as it is) when the trailer is empty or either variable is unbound (a direct call), or when
    the message already holds a line the admission publisher reads as the trailer (`^<trailer>: (.+)$`), so an amend
    never adds a second. The copy sits beside the message file's real path, mode 0600; the caller removes it. An empty
    reference or one holding a line break, an unreadable message or an unwritable copy is a refusal, before git runs.
    """
    trailer, reference, message = bound.get('TRAILER', ''), bound.get('META_REF'), bound.get('MSG')
    if not trailer or reference is None or message is None:
        return None
    if not reference.strip() or re.search(r'[\r\n]', reference):
        raise Stop(REFUSED, 'commit: META_REF %r is not one line naming the admission record' % reference)
    try:
        with open(message, encoding='utf-8') as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise Stop(REFUSED, 'commit: the message %s cannot be read: %s' % (message, error)) from None
    if re.search('^' + re.escape(trailer) + ': .+$', text, flags=re.M):
        return None
    folder = os.path.dirname(os.path.realpath(message))
    try:
        handle, path = tempfile.mkstemp(prefix='.commit-msg.', dir=folder)
        with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as out:
            out.write(text + ('' if text.endswith('\n') or not text else '\n') + '\n%s: %s\n' % (trailer, reference))
    except OSError as error:
        raise Stop(REFUSED, 'commit: the message copy cannot be written in %s: %s' % (folder, error)) from None
    return path


def run_command(args, found, bound):
    commands = found['commands']
    item = commands.get(args.name) if args.name in COMMANDS else None
    if not isinstance(item, dict):
        raise Stop(USAGE, 'the profile has no command %r (one of %s)' % (args.name, ', '.join(COMMANDS)))
    if not item:
        if args.name == 'free_disk':
            return 0  # its built-in is nothing
        if args.name not in BUILTIN:
            raise Stop(USAGE, 'the profile gives %s no command and there is no built-in' % args.name)
        item = dict(BUILTIN[args.name])
    work = os.environ.get('FACTORY_PATHS_WORK', '')
    trailed = None
    if args.name == 'commit' and item.get('argv') == BUILTIN['commit']['argv']:
        trailed = trailed_message(bound)  # the built-in names the admission record in the profile's trailer
        if trailed:
            item['argv'] = BUILTIN['commit']['argv'][:-1] + [trailed]  # a new list: BUILTIN's own is never changed
    step = Step('command', args.name, item, bound, work)
    if args.name == 'push':
        step.env = {key: step.expand(value, bound) for key, value in commands.get('push_env', {}).items()}
    try:
        status, output = execute(step, args.worktree)
    finally:
        if trailed:
            os.unlink(trailed)  # committed or not, the copy goes
    with output:
        if args.capture:
            try:
                with open(args.capture, 'wb', opener=private) as sink:
                    shutil.copyfileobj(output, sink)
            except OSError as error:
                raise Stop(REFUSED, 'cannot write %s: %s' % (args.capture, error.strerror)) from None
            output.seek(0)
        report(step, status, output)
    return status


def parser():
    top = argparse.ArgumentParser(prog='gates.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = top.add_subparsers(dest='mode', required=True)
    for mode in ('run', 'command'):
        one = sub.add_parser(mode, allow_abbrev=False)
        if mode == 'run':
            one.add_argument('--phase', required=True, choices=PHASES)
            one.add_argument('--base', help='a 40-hex commit id: read the profile from it (hooks and CI)')
            one.add_argument('--job', help='phase ci: run the gates of this job')
            one.add_argument('--msgfile', help='phase commit-msg: the commit message file')
        else:
            one.add_argument('name')
            one.add_argument('--capture', help='also write the whole output to this file')
        one.add_argument('--worktree', help='the folder the programs run in (with --base: the current folder)')
        one.add_argument('--var', action='append', default=[], dest='vars', metavar='NAME=VALUE')
    return top


def check_options(args):
    """--job, --msgfile and --base go with the phases they belong to; a misuse is a usage error."""
    if args.job is not None and args.phase != 'ci':
        raise Stop(USAGE, '--job is for phase ci')
    if args.phase == 'commit-msg' and args.msgfile is None:
        raise Stop(USAGE, 'phase commit-msg needs --msgfile')
    if args.msgfile is not None and args.phase != 'commit-msg':
        raise Stop(USAGE, '--msgfile is for phase commit-msg')
    if args.msgfile is not None and not os.path.isfile(args.msgfile):
        raise Stop(USAGE, '--msgfile %s is not a file' % args.msgfile)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.worktree is None and getattr(args, 'base', None) is None:
            raise Stop(USAGE, '--worktree is required')
        args.worktree = '.' if args.worktree is None else args.worktree
        if not os.path.isdir(args.worktree):
            raise Stop(USAGE, '--worktree %s is not a folder' % args.worktree)
        if args.mode == 'run':
            check_options(args)
        found = committed(args) if args.mode == 'run' and args.base is not None else spec()
        use_venv(args, found, check=args.mode == 'run')
        bound = bind(args.vars)
        if args.mode == 'run' and args.base is not None:
            if 'BASE_SHA' in bound:
                raise Stop(USAGE, '--var BASE_SHA is bound already by --base')
            bound['BASE_SHA'] = args.base
        if args.mode == 'run' and args.msgfile is not None:
            bound['MSGFILE'] = os.path.abspath(args.msgfile)
        return (run_phase if args.mode == 'run' else run_command)(args, found, bound)
    except Stop as stop:
        say(('%s\n' if stop.text.startswith('software-factory:') else 'gates: %s\n') % stop.text, sys.stderr)
        return stop.code


if __name__ == '__main__':
    sys.exit(main())
