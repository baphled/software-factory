#!/usr/bin/env python3
"""prepush_reconcile.py: run a project's pre-push gate for HEAD, then a follow-up command, with nothing hard-coded.

  prepush_reconcile.py --base SHA --gate-cmd JSON [--packet-cmd JSON] [--packet-pattern REGEX] [--then-cmd JSON]
                       [--needs MODULE] [--venv-bin RELPATH]

Every command is a JSON list of words (an argv; no shell, stdin closed), and a placeholder is replaced inside one word
only: `{head}` (HEAD's commit id, from `git rev-parse --verify HEAD^{commit}`) in all three, `{packet}` in the gate,
`{base}` in the then-command. The steps, in order:

1. With --needs MODULE, choose the interpreter that imports MODULE: `$HOME/RELPATH/python3` (--venv-bin) when it is
   executable and imports it, else the `python3` on PATH. That directory goes first on PATH for every command below.
2. The API token: GITHUB_TOKEN, else GH_TOKEN, else `gh auth token`. It is never printed.
3. --packet-cmd's stdout, trimmed of trailing newlines, must be one id that fully matches --packet-pattern (default
   graphic characters `WORD/WORD`); anything else, a failing exit or no command binds the packet `unbound`.
4. --gate-cmd runs with the token as GH_TOKEN in that child's environment alone; its exit code is this check's.
5. Only when the gate passed, --then-cmd runs on the same PATH with both token variables removed.

Standard library only. Run from the repository root.

Exits: 0 both passed; 1 a refusal this check makes (no interpreter, no token, HEAD unresolved, a command not found);
2 a usage error (bad --base, malformed JSON argv, bad pattern); otherwise the gate's or then-command's own code.
"""
import argparse
import json
import os
import re
import subprocess
import sys

UNBOUND = 'unbound'
DEFAULT_PACKET = r'[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9._-]+'  # never starts with a dash
SHA = re.compile(r'[0-9a-f]{40}')
MODULE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*')
TOKENS = ('GITHUB_TOKEN', 'GH_TOKEN')


def code_of(done):
    """The exit status a shell would show: 128 plus the signal number for a child a signal killed."""
    return 128 - done.returncode if done.returncode < 0 else done.returncode


def say(text):
    """One diagnostic line on stderr; the token is never passed here."""
    print(text, file=sys.stderr)


def start(argv, env, capture=False):
    """Run argv without a shell, stdin closed; the result, or None when the command cannot start."""
    try:
        return subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, check=False,
                              stdout=subprocess.PIPE if capture else None, text=True)
    except OSError:
        return None


def imports(python, module, env):
    """True when `python` (a name looked up on env's PATH, or a path) imports `module`."""
    done = None
    try:
        done = subprocess.run([python, '-c', 'import ' + module], env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    except OSError:
        return False
    return done.returncode == 0


def choose_path(module, venv_bin, env):
    """The PATH every command gets: the venv first when it imports `module`, else the caller's; None when none does."""
    caller = env.get('PATH', os.defpath)
    if module is None:
        return caller
    home = env.get('HOME', '')
    if venv_bin and os.path.isabs(home):  # a missing or relative HOME must never name a folder of the checkout
        venv = os.path.join(home, venv_bin)
        python = os.path.join(venv, 'python3')
        if os.path.isfile(python) and os.access(python, os.X_OK) and imports(python, module, env):
            return venv + os.pathsep + caller
    return caller if imports('python3', module, dict(env, PATH=caller)) else None


def find_token(env):
    """GITHUB_TOKEN, else GH_TOKEN, else the logged-in gh; empty when there is none."""
    for name in TOKENS:
        if env.get(name):
            return env[name]
    try:
        done = subprocess.run(['gh', 'auth', 'token'], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, check=False)
    except OSError:
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def fill(words, values):
    """Each word with its `{name}` placeholders replaced; a value is never re-read or split."""
    out = []
    for word in words:
        for name, value in values.items():
            word = word.replace('{%s}' % name, value)
        out.append(word)
    return out


def argv_list(parser, flag, text):
    """A non-empty JSON list of non-empty strings, else a usage error."""
    try:
        words = json.loads(text)
    except ValueError:
        words = None
    if not (isinstance(words, list) and words and all(isinstance(w, str) and w for w in words)):
        parser.error('%s must be a JSON list of non-empty strings' % flag)
    return words


def parse(argv):
    """Read and validate the options; a bad one is a usage error (exit 2)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--base', required=True, help='the integration tip, 40 lower-case hex digits')
    parser.add_argument('--needs', help='a python module the commands import')
    parser.add_argument('--venv-bin', help='a directory under HOME whose python3 is tried first for --needs')
    parser.add_argument('--packet-cmd', help='JSON argv; {head}; prints one packet id')
    parser.add_argument('--packet-pattern', default=DEFAULT_PACKET, help='regex the id must fully match')
    parser.add_argument('--gate-cmd', required=True, help='JSON argv; {packet} {head}; runs with GH_TOKEN')
    parser.add_argument('--then-cmd', help='JSON argv; {base} {head}; runs only when the gate passed')
    options = parser.parse_args(argv)
    if not SHA.fullmatch(options.base):
        parser.error('--base must be 40 lower-case hex digits')
    if options.needs is not None and not MODULE.fullmatch(options.needs):
        parser.error('--needs must be a python module name')
    if options.venv_bin is not None and (options.venv_bin.startswith('/') or '..' in options.venv_bin.split('/')):
        parser.error('--venv-bin must be a path relative to HOME')
    try:
        options.packet_re = re.compile(options.packet_pattern)
    except re.error as error:
        parser.error('--packet-pattern: %s' % error)
    options.gate = argv_list(parser, '--gate-cmd', options.gate_cmd)
    options.packet_argv = argv_list(parser, '--packet-cmd', options.packet_cmd) if options.packet_cmd else None
    options.then = argv_list(parser, '--then-cmd', options.then_cmd) if options.then_cmd else None
    return options


def bind_packet(options, head, env):
    """The helper's one id when it exits 0 and prints a match; otherwise `unbound`."""
    if options.packet_argv is None:
        return UNBOUND
    done = start(fill(options.packet_argv, {'head': head}), env, capture=True)
    if done is None:
        say('prepush: the packet command %r cannot be started; the packet is unbound' % options.packet_argv[0])
        return UNBOUND
    text = (done.stdout or '').rstrip('\n')
    return text if done.returncode == 0 and options.packet_re.fullmatch(text) else UNBOUND


def main(argv=None, environ=None):
    """Gate, then the follow-up, for HEAD; the process exit code."""
    options = parse(argv)
    env = dict(os.environ if environ is None else environ)
    path = choose_path(options.needs, options.venv_bin, env)
    if path is None:
        say('prepush: no python3 imports %s; install it (or the virtualenv --venv-bin names) first' % options.needs)
        return 1
    token = find_token(env)
    if not token:
        say('prepush: no GITHUB_TOKEN, GH_TOKEN or gh login; set one')
        return 1
    done = start(['git', 'rev-parse', '--verify', 'HEAD^{commit}'], env, capture=True)
    head = (done.stdout or '').strip() if done is not None and done.returncode == 0 else ''
    if not head:
        say('prepush: HEAD does not resolve to a commit')
        return 1
    env['PATH'] = path
    packet = bind_packet(options, head, env)
    done = start(fill(options.gate, {'packet': packet, 'head': head}), dict(env, GH_TOKEN=token))
    if done is None:
        say('prepush: the gate command %r cannot be started' % options.gate[0])
        return 1
    if done.returncode != 0:
        say('prepush: the gate stopped HEAD (%s), exit %d; nothing was pushed' % (head, code_of(done)))
        return code_of(done)
    if options.then is None:
        return 0
    clean = {key: value for key, value in env.items() if key not in TOKENS}
    done = start(fill(options.then, {'base': options.base, 'head': head}), clean)
    if done is None:
        say('prepush: the follow-up command %r cannot be started' % options.then[0])
        return 1
    return code_of(done)


if __name__ == '__main__':
    sys.exit(main())
