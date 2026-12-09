#!/usr/bin/env python3
"""gates.py: run a project's gates and commands exactly as its profile (factory.toml) writes them.

  gates.py run --phase PHASE --worktree DIR [--var NAME=VALUE ...]
  gates.py command NAME --worktree DIR [--var NAME=VALUE ...] [--capture FILE]

`run` runs the profile's [[gates]] of one phase (pre-commit, pre-push or precheck), in the order written, in DIR.
`command` runs one of the profile's [commands] (commit, push, merge, release, release_dry_run, free_disk); an
empty table is the built-in: commit `git commit -q -F $FACTORY_MSG`, push `git push -f -u $FACTORY_REMOTE
$FACTORY_BRANCH`, merge `gh pr merge $FACTORY_PR --merge`; free_disk has none and does nothing.

Where the profile comes from: profile.sh's factory_load exports FACTORY_RUN_JSON, the loaded profile's gates and
commands as JSON (profile.py env); nothing here reads a file of the worktree, and nothing is ever evaluated by a
shell. A program that has not called factory_load has no FACTORY_RUN_JSON: exit 2.

Words: `$FACTORY_NAME` in any word of argv, in a gate's env table and in a log name is replaced by the value bound
to NAME: the `--var`s the caller gives, and from the loaded profile TOOLS (paths.tools), WORK (paths.work), REMOTE,
INTEGRATION_BRANCH and RELEASE_WORKTREE (repository). One pass: a value is never expanded again. A name that is not
bound is a refusal, before anything runs. The words go to the program one each, as they are. In `bash -c SCRIPT ARGS...`
SCRIPT is code and is never expanded: values reach it through ARGS ($0, $1...).

Each gate or command: the program runs with stdin closed and its standard output and error together captured
(`timeout SECONDS` goes before it when the gate has a timeout; 124 and 137 mean it ran out of time). `log` (a file
name under paths.work) receives the whole output. Then strip_colour, filter (a Python regex searched in each line)
and output (full, quiet, tail:N, head:N) say what is printed, as bytes, with no decoding. A failed gate with an
error_output (same forms) prints that of the raw output instead (no filter). on_timeout and on_error (with {exit})
are printed before the output, when they apply, and after it when the output is full and unfiltered (the way a shell
script prints its output and then its message). `when_paths`: the gate runs only when `git diff --name-only
$FACTORY_BASE_SHA HEAD` lists one of them whole (a diff that fails runs the gate).

Phases: precheck prints `== NAME` before each gate (`== NAME (reported, not required)` when it does not block),
runs every gate, prints `FAILED (exit N)` after a blocking one that failed and exits 1 at the end. The other phases
stop at the first blocking failure, naming it on stderr, and exit 1. A gate that does not block never stops
anything. `command` exits with its program's status.

Exits: 0 done; 1 a blocking gate failed; 2 usage (no run spec, a bad --var, an unknown phase or command, when_paths
without BASE_SHA); 4 refused (an unbound variable, an empty argv, an unsafe log name, a --capture file that cannot be
written).
Standard library only.
"""
import argparse
import collections
import contextlib
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

PHASES = ('pre-commit', 'pre-push', 'precheck')
COMMANDS = ('commit', 'merge', 'push', 'release', 'release_dry_run', 'free_disk')
BUILTIN = {'commit': {'argv': ['git', 'commit', '-q', '-F', '$FACTORY_MSG'], 'output': 'full'},
           'push': {'argv': ['git', 'push', '-f', '-u', '$FACTORY_REMOTE', '$FACTORY_BRANCH'], 'output': 'full'},
           'merge': {'argv': ['gh', 'pr', 'merge', '$FACTORY_PR', '--merge'], 'output': 'tail:1'}}
BOUND_FROM_PROFILE = {'TOOLS': 'FACTORY_PATHS_TOOLS', 'WORK': 'FACTORY_PATHS_WORK',
                      'REMOTE': 'FACTORY_REPOSITORY_REMOTE',
                      'INTEGRATION_BRANCH': 'FACTORY_REPOSITORY_INTEGRATION_BRANCH',
                      'RELEASE_WORKTREE': 'FACTORY_REPOSITORY_RELEASE_WORKTREE'}
VARIABLE = re.compile(r'\$(FACTORY_[A-Z0-9_]+)')
VAR_NAME = re.compile(r'[A-Z][A-Z0-9_]*')
OUTPUT = re.compile(r'full|quiet|(?:tail|head):[1-9][0-9]*')
COLOUR = re.compile(rb'\x1b\[[0-9;]*m')
TIMED_OUT = (124, 137)  # timeout's own status, and a process it had to kill
USAGE, REFUSED = 2, 4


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


def private(path, flags):
    """open()'s opener for a file the output is kept in: created as a shell's redirection would, never through a link."""
    return os.open(path, flags | os.O_NOFOLLOW, 0o666)


def execute(step, cwd):
    """(status, a file holding the program's whole output, rewound): the output is also written to the step's log.
    The output lives in a temporary file, so a program that prints a great deal costs no memory here."""
    out = tempfile.TemporaryFile()
    try:
        with contextlib.ExitStack() as stack:
            sink = stack.enter_context(open(step.log, 'wb', opener=private)) if step.log else None
            command = (['timeout', str(step.timeout)] if step.timeout else []) + step.argv
            try:
                done = subprocess.run(command, cwd=cwd, env=dict(os.environ, **step.env), stdin=subprocess.DEVNULL,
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
    """The paths `git diff --name-only BASE HEAD` lists, whole; None when the diff fails (every gate then runs)."""
    done = subprocess.run(['git', 'diff', '--name-only', base, 'HEAD'], cwd=cwd, stdin=subprocess.DEVNULL,
                          capture_output=True, check=False)
    return set(done.stdout.decode('utf-8', 'replace').split('\n')) if done.returncode == 0 else None


def run_phase(args, found, bound):
    work = os.environ.get('FACTORY_PATHS_WORK', '')
    steps = [Step('gate', item['name'], item, bound, work) for item in found['gates'] if item['phase'] == args.phase]
    if 'BASE_SHA' not in bound and any(step.when_paths for step in steps):
        raise Stop(USAGE, 'a gate with when_paths needs --var BASE_SHA=<commit>')
    every = args.phase == 'precheck'
    failed, listing = False, []  # the diff is asked for once, when the first gate that needs it is reached
    for step in steps:
        if step.when_paths:
            if not listing:
                listing.append(listed(bound['BASE_SHA'], args.worktree))
            if listing[0] is not None and not listing[0].intersection(step.when_paths):
                continue
        status, output = execute(step, args.worktree)
        with output:
            timed_out = report(step, status, output, header=every)
        if status == 0:
            continue
        what = ('timed out after %d s' % step.timeout) if timed_out else 'failed (exit %d)' % status
        if step.blocking:
            failed = True
            if every:
                say('FAILED (exit %d)\n' % status)
            else:
                say('gate %s %s\n' % (step.name, what), sys.stderr)
                break
        elif not (step.on_timeout if timed_out else step.on_error):
            say('gate %s: %s (not blocking)\n' % (step.name, 'timed out after %d s' % step.timeout if timed_out
                                                  else 'exit %d' % status))
    return 1 if failed else 0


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
    step = Step('command', args.name, item, bound, work)
    if args.name == 'push':
        step.env = {key: step.expand(value, bound) for key, value in commands.get('push_env', {}).items()}
    status, output = execute(step, args.worktree)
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
        else:
            one.add_argument('name')
            one.add_argument('--capture', help='also write the whole output to this file')
        one.add_argument('--worktree', required=True, help='the folder the programs run in')
        one.add_argument('--var', action='append', default=[], dest='vars', metavar='NAME=VALUE')
    return top


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if not os.path.isdir(args.worktree):
            raise Stop(USAGE, '--worktree %s is not a folder' % args.worktree)
        found, bound = spec(), bind(args.vars)
        return (run_phase if args.mode == 'run' else run_command)(args, found, bound)
    except Stop as stop:
        say('gates: %s\n' % stop.text, sys.stderr)
        return stop.code


if __name__ == '__main__':
    sys.exit(main())
