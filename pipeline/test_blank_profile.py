"""A second project runs the delivery scripts end to end with no name of the first project anywhere.

The project is the example of pipeline/testdata/example-profile.toml, a profile that names no real project: the
stub harness (test_support.py) installs it, byte for byte, as the fixture project's own, and here one delivery is
taken from an uncommitted change to a merged pull request through every script that reads a project: precheck.sh,
ship.sh, open-pr.sh, wait-merge.sh (not merged), rebase-confirm.sh (ship.sh amend inside it, the same reviewer
session) and attest.sh (the signer's Python is a stub; wait-merge.sh inside it merges). What each script prints is
recorded in the other test_*_sh.py files; this file asserts what holds across them, against the profile as the
loader reads it from the reviewed commit.

Every run starts sealed. The launcher a script is started through asks the kernel (Landlock) to refuse every
write, removal and creation outside the project's temporary HOME and /dev/null, for the script and for everything
it starts. A script that wrote to the real ~/.cache, to the tool's own tree or to /tmp would be refused, and the
refusal would be in its output; none is. A kernel without Landlock, or an architecture with other syscall numbers,
fails every sealed run with the launcher's message: nothing runs unsealed and nothing is skipped.

Per run:
  - every logged call is one of: the tool's own script or helper (the scripts and the Python files linked in
    paths.links, and the tool's inline Python); a gate of the profile's [[gates]] for the script's phases or one
    of its [commands], matched by its program and every literal word of its arguments (the `$FACTORY_*` inputs are
    the run's values); a git call on the profile's remote and branches, a push being the profile's push command; a
    gh call on the profile's repository; or a systemctl or journalctl call on the profile's publisher unit. A call
    that is none of these is a failure, and so is a listed gate or command the script never runs (when_paths and a
    full disk excepted).
  - no trace line, no output, no path written under HOME and no written file's bytes name the first project (in
    any case), a home under /home, or the account running the tests as a path part of a slug or a remote.
  - nothing was refused by the seal (a bytecode cache holds a source file's constants, so it is not read for
    refusal words), and every file written is under a folder the profile names, the project, or
    the harness's own temporary files.

After the chain: the records are where the profile puts them and carry its names (the admission record, the
records map, the review and execution records, the PR body's trailer, the delivery note, the logs in paths.work);
both prompts are built from the profile's texts and end with the sentence of profile.sh that no profile holds; the
worktree is clean and its status shows no home; the tool's own tree is as it was.

Negatives, each on a harness of its own: a scratch profile missing one required key stops every script with the
loader's refusal (exit 4) naming the key, before any gh call, writing nothing; a first project's slug written back
into a scratch copy of one script fails the audit; the seal refuses a write outside HOME and allows one inside; a
profile with every review text emptied still gets the never-read sentence; a pull request that ships a loosened
factory.toml of its own changes nothing the scripts read.
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_support
from test_support import Harness, write_executable, yaml_path

ROOT = os.path.dirname(test_support.HERE)  # the tool's own tree, which no run may change
FIRST_PROJECT = 'flow' + 'state'  # the first project's name, built in two parts so this file never holds it
USER = os.environ.get('USER', '')
SLUG = test_support.SLUG  # the delivery's key: the folder of its records under attempts
TITLE = 'fixture: a change to review'  # the title of a PR that is already open (the stub answers it)
HEADING = 'feature-a-change-to-review: a change to review'  # a packet's plain title: no change kinds, so `feature` is feat
BUILT = 'feat(pipeline): a change to review (%s)' % test_support.PACKET.replace('/', ' ')  # what open-pr.sh builds from it
TASK = 'Task: review the fixture change.\n'
SCRIPTS = ('ship.sh', 'precheck.sh', 'open-pr.sh', 'rebase-confirm.sh', 'attest.sh', 'wait-merge.sh')
SHIP_PHASES = ('pre-commit', 'pre-push')  # the phases ship.sh runs (rebase-confirm.sh through it)
STUBS = ('date', 'sleep', 'nohup', 'pi')  # the harness's stubs: no profile lists them, the tool's scripts call them
LIMIT = 20 << 20  # the largest written file that is read whole
# How the integration branch moves after the PR was opened: one commit rewriting the first line of docs/RULES.md,
# far from the approved patch (README.md and a new page), so the patch-id survives the rebase.
MOVED_NEXT = '# The rules\n\nA short rule.\n\nA second rule, merged to next.\n'

# The seal, run by the launcher with `python -I -c`: the kernel's Landlock, through the raw syscalls (no C library
# wraps them yet). 444, 445 and 446 are the asm-generic numbers of landlock_create_ruleset, landlock_add_rule and
# landlock_restrict_self (x86_64, aarch64, riscv). Every kind of write is handled (WRITE_FILE, REMOVE_*, MAKE_*,
# REFER from ABI 2, TRUNCATE from ABI 3); EXECUTE and the reads are not, so the script runs its tools and reads
# what it likes. One rule: everything beneath the given folder; /dev/null may be written. restrict_self needs
# no_new_privs. Any failure is reported and exits 97: the command is never run unsealed.
SEAL = r'''
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
libc.syscall.restype = ctypes.c_long
libc.prctl.restype = ctypes.c_int
libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]


class Ruleset(ctypes.Structure):
    _fields_ = [('handled_access_fs', ctypes.c_uint64), ('handled_access_net', ctypes.c_uint64)]


class Beneath(ctypes.Structure):
    _fields_ = [('allowed_access', ctypes.c_uint64), ('parent_fd', ctypes.c_int32)]


def syscall(number, *args):
    ctypes.set_errno(0)
    result = libc.syscall(ctypes.c_long(number), *args)
    if result < 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))
    return result


home, argv = sys.argv[1], sys.argv[2:]
try:
    version = syscall(444, None, ctypes.c_size_t(0), ctypes.c_uint32(1))  # the ABI the kernel offers
    write_file, remove_dir, remove_file, make_char, make_dir, make_reg, make_sock, make_fifo, make_block, make_sym = (
        1 << 1, 1 << 4, 1 << 5, 1 << 6, 1 << 7, 1 << 8, 1 << 9, 1 << 10, 1 << 11, 1 << 12)
    writes = (write_file | remove_dir | remove_file | make_char | make_dir | make_reg | make_sock | make_fifo
              | make_block | make_sym)
    if version >= 2:
        writes |= 1 << 13  # REFER: link and rename across a boundary
    if version >= 3:
        writes |= 1 << 14  # TRUNCATE
    size = ctypes.sizeof(Ruleset) - 8 if version < 4 else ctypes.sizeof(Ruleset)  # the network field: ABI 4
    fd = syscall(444, ctypes.byref(Ruleset(writes, 0)), ctypes.c_size_t(size), ctypes.c_uint32(0))
    for rights, path in ((writes, home), (write_file, '/dev/null')):
        rule = Beneath(rights, os.open(path, os.O_PATH))
        syscall(445, ctypes.c_int(fd), ctypes.c_int(1), ctypes.byref(rule), ctypes.c_uint32(0))
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS, which restrict_self requires
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))
    syscall(446, ctypes.c_int(fd), ctypes.c_uint32(0))
except OSError as error:
    sys.stderr.write('seal: this run cannot be confined to the temporary home: %s\n' % error)
    sys.exit(97)
os.execvp(argv[0], argv)
'''


class Project(Harness):
    """The harness, able to take a profile as text: a scratch copy of a file of pipeline/testdata (a key dropped,
    a text emptied, a value loosened), installed the way use_profile installs a file."""

    def use_profile(self, name=test_support.PROFILE, text=None):
        if text is None:
            return super().use_profile(name)
        with mock.patch.object(test_support, 'fixture_text', return_value=text):
            return super().use_profile(name)

    def loaded(self):
        """The project's profile as the loader returns it, read in-process under the temporary HOME, so that a
        path written with ~ is the one a script gets."""
        import profile
        with mock.patch.dict(os.environ, {'HOME': self.home}):
            return profile.load(self.wt, self.factory)

    def seal(self):
        """Write the launcher: a script started through it is sealed to this HOME before it runs."""
        path = os.path.join(self.home, 'sealed-start')
        write_executable(path, '#!/bin/bash\nexec %s -I -c %s %s "$@"\n' % (
            shlex.quote(sys.executable), shlex.quote(SEAL), shlex.quote(self.home)))
        return path


def write_packet(harness, key):
    """The packet record of the delivery KEY, where the profile's evidence tables put it: open-pr.sh builds a new PR's
    title from it. It also writes the independent check's pass for the worktree's head (check_record.py reads it)."""
    harness._write(os.path.relpath(os.path.join(os.path.dirname(harness.attempt), key, 'check.md'), harness.home),
                   'pass\nHead: %s\n' % harness.git(harness.wt, 'rev-parse', 'HEAD'))
    return harness._write(os.path.relpath(os.path.join(os.path.dirname(harness.attempt), key, 'packet.json'),
                                          harness.home),
                          json.dumps({'packet_id': test_support.PACKET, 'title': HEADING}) + '\n')


def drop_line(text, prefix):
    """The text without the one line that starts with prefix (its comment goes with it)."""
    lines = text.splitlines(True)
    kept = [line for line in lines if not line.startswith(prefix)]
    assert len(kept) == len(lines) - 1, prefix
    return ''.join(kept)


def replace_line(text, prefix, line):
    """The text with the one line that starts with prefix replaced by line."""
    lines = text.splitlines(True)
    found = [i for i, item in enumerate(lines) if item.startswith(prefix)]
    assert len(found) == 1, prefix
    lines[found[0]] = line
    return ''.join(lines)


def filled(text, **values):
    """A profile text with every {name} replaced by its value."""
    for name, value in values.items():
        text = text.replace('{%s}' % name, value)
    return text


def forbidden_in(data):
    """The names that no text of the second project's run may hold: the first project's (in any case), a home
    under /home (the real one included), and the account running the tests as a path part of a slug or a remote
    (`/name/`, `:name/`), never as a bare word (a CI account could be `runner`)."""
    if isinstance(data, bytes):
        data = data.decode('utf-8', 'replace')
    low = data.lower()
    found = []
    if FIRST_PROJECT in low:
        found.append(FIRST_PROJECT)
    if '/home/' in low:
        found.append('/home/')
    if USER:
        for part in ('/' + USER.lower() + '/', ':' + USER.lower() + '/'):
            if part in low:
                found.append(part)
    return found


def files(home):
    """path -> what it is, for every file under home: a regular file's (mtime_ns, size), a link's target."""
    found = {}
    for here, _dirs, names in os.walk(home):
        for name in names:
            path = os.path.join(here, name)
            info = os.lstat(path)
            if stat.S_ISLNK(info.st_mode):
                found[path] = ('link', os.readlink(path))
            elif stat.S_ISREG(info.st_mode):
                found[path] = (info.st_mtime_ns, info.st_size)
    return found


def written_since(home, before):
    """{path under home: bytes} of the files new or changed since the snapshot; a link is its target's text."""
    written = {}
    for path, state in files(home).items():
        if before.get(path) == state:
            continue
        if state[0] == 'link':
            written[os.path.relpath(path, home)] = state[1].encode()
        elif state[1] <= LIMIT:
            with open(path, 'rb') as handle:
                written[os.path.relpath(path, home)] = handle.read()
    return written


def tree_status():
    """`git status --porcelain` of the tool's own tree, read without touching its index."""
    result = subprocess.run(['git', '--no-optional-locks', '-C', ROOT, 'status', '--porcelain'],
                            capture_output=True, text=True, check=True)
    return result.stdout


def tree_unchanged(status):
    """A cleanup: the tool's own tree is as it was when the status was taken."""
    now = tree_status()
    if now != status:
        raise AssertionError('the tool\'s own tree changed:\n%s' % ''.join(
            line for line in now.splitlines(True) if line not in status.splitlines(True)))


def never_read(harness):
    """The sentence profile.sh ends every prompt with, read from the library as a script reads it."""
    result = subprocess.run(['bash', '-c', '. "$1"; printf %s "$FACTORY_NEVER_READ"', 'bash',
                             os.path.join(test_support.HERE, 'profile.sh')],
                            env=harness.env(), capture_output=True, text=True, timeout=60)
    assert (result.returncode, result.stderr) == (0, ''), result.stderr
    return result.stdout


def digest_of(path):
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def untimeout(line):
    """(seconds or None, the command) of a trace line: `timeout [--option...] SECONDS cmd...` runs cmd."""
    words = line.split(' ')
    if words[0] != 'timeout':
        return None, line
    rest = [word for word in words[1:] if not word.startswith('--')]
    if rest and rest[0].isdigit():
        return int(rest[0]), ' '.join(rest[1:])
    return None, ' '.join(words[1:])


class Calls:
    """The logged calls of one run, each classed against the profile. `problems` holds every call that is none of
    the allowed kinds or names another project (and, once the audit is done, every text that names the first
    project or was refused by the seal); `matched` the gates and commands of the profile that were run."""

    def __init__(self, profile, harness, run, phases=()):
        self.profile, self.harness, self.run = profile, harness, run
        self.phases = phases  # the gate phases the script runs: pre-commit and pre-push, or precheck
        self.home = harness.home
        self.links = self.short(profile['paths.links'])
        self.branch = harness.git(harness.wt, 'branch', '--show-current')  # the PR's branch: a value of the run
        linked = os.listdir(harness.pipeline)
        self.scripts = {name for name in linked if name.endswith('.sh')}
        self.helpers = {name for name in linked if name.endswith('.py')}
        self.signer_path = self.short(os.path.join(harness.tool, 'signers', 'attest.py'))
        self.loader = self.short(os.path.join(harness.tool, 'pipeline', 'profile.py'))  # as the scripts call it
        self.pr_body = self.short(os.path.join(harness.tool, 'pipeline', 'checks', 'pr_body.py'))  # open-pr.sh's own check
        self.plain_names = self.short(os.path.join(harness.tool, 'pipeline', 'checks', 'plan_labels.py'))  # and ship.sh's
        self.pr_title = self.short(os.path.join(harness.tool, 'pipeline', 'pr_title.py'))  # open-pr.sh's title builder
        self.check_record = self.short(os.path.join(harness.tool, 'pipeline', 'check_record.py'))  # the check record gate
        self.entries = [(('gate', index), gate['phase'], gate['argv'], gate['timeout'])
                         for index, gate in enumerate(profile['gates'])]
        self.entries += [(('command', name), None, command['argv'], 0)
                         for name, command in profile['commands'].items() if 'argv' in command]
        self.problems, self.scandal, self.matched = [], [], set()
        self.repositories, self.units = set(), set()

    def short(self, path):
        return path.replace(self.home, '~')

    def value(self, word):
        """A word that is this run's and not the profile's or the script's: a path under HOME, an object's name
        as the normaliser writes it, a number, a session id, the PR's branch."""
        if word.startswith('~/') or re.match(r'^(NEXT|HEAD|MAIN|<[a-z]+>)', word) or word.isdigit():
            return True
        return bool(test_support.UUID7.fullmatch(word)) or word in (self.branch, 'refs/heads/' + self.branch)

    def literal(self, word):
        """The part of a word that must come from the profile: the word, the name before = when the value is the
        run's, nothing when the whole word is the run's."""
        if self.value(word):
            return ''
        name, equals, given = word.partition('=')
        return name + '=' if equals and self.value(given) else word

    def place(self, line):
        """One normalised trace line, put in its class."""
        line = re.sub(r' \(GOTOOLCHAIN=[^)]*\)$', '', line)  # the linter stub's own note
        seconds, command = untimeout(line)
        words = command.split(' ')
        name, args = words[0], words[1:]
        if name in self.scripts:
            self.tool(name, args)
        elif name in ('python', 'python3'):
            self.python(line, command, args, seconds)
        elif name == 'git':
            self.git(command, args)
        elif name == 'gh':
            self.gh(command, args)
        elif name in ('systemctl', 'journalctl'):
            self.unit(command, args)
        elif name in STUBS:
            if name == 'nohup':  # `nohup pi-review.sh ...` or `nohup bash release_gate.sh ...`: always a tool script
                started = args[1:2] if args[:1] == ['bash'] else args[:1]
                if len(started) < 1 or os.path.basename(started[0]) not in self.scripts:
                    self.problems.append('%s: starts something that is not the tool\'s' % line)
        else:
            self.command(line, command, seconds)

    def tool(self, name, args):
        """A script of the tool, started by its link: the two helpers that take a repository take the profile's,
        and next_red.sh the profile's repair variable."""
        profile = self.profile
        wanted = {'next_red.sh': (profile['repository.slug'], profile['checks.repair_env']),
                  'review_threads.sh': (profile['repository.slug'],)}.get(name)
        if wanted is not None and tuple(args[1:]) != wanted:
            self.problems.append('%s %s: asked about %s, not the profile\'s %s'
                                 % (name, ' '.join(args), args[1:], wanted))

    def python(self, line, command, args, seconds):
        """The tool's inline Python, one of its helpers, the signer, or a project script (which is then a gate)."""
        if not args or args[0] in ('-c', '-'):
            return  # uuid7, the JSON parses of next_red.sh, the agent file parse of pi-review.sh
        script = next((word for word in args if word.endswith('.py')), '')
        folder, name = os.path.split(script)
        if (folder == self.links and name in self.helpers) or script in (self.loader, self.pr_body, self.plain_names, self.pr_title, self.check_record):
            return
        if script == self.signer_path:
            return self.signer_call(args)
        self.command(line, command, seconds)

    def signer_call(self, args):
        """The signer's Python is a stub; the tool's own is what it is given: the profile's references, and files
        under the profile's attempts folder."""
        profile, records = self.profile, self.profile['records']
        prefix = '%s/%s/%s' % (profile['evidence.ref_prefix'], profile['evidence.attempts'], SLUG)
        evidence = profile['evidence']
        folder = self.short(os.path.join(evidence['root'], evidence['tree'], evidence['attempts'], SLUG))
        head = self.harness.git(self.harness.wt, 'rev-parse', 'HEAD')
        for option, key in (('--metadata-ref', 'agent_review_file'), ('--execution-ref', 'review_execution_file')):
            if option not in args:
                continue  # the review call carries both references, the execution call the second
            given = args[args.index(option) + 1]
            expected = self.run.normalised('%s/%s' % (prefix, records[key].replace('{head}', head)))
            if given != expected:
                self.problems.append('signer: %s %s is not the profile\'s %s' % (option, given, expected))
        for option in ('--findings', '--out', '--review-file'):  # each call has two of the three
            if option in args and not args[args.index(option) + 1].startswith(folder + '/'):
                self.problems.append('signer: %s is not under the profile\'s attempts folder' % option)

    def git(self, command, args):
        """A git call: a remote it names is the profile's, a branch the profile's or the PR's, a push the profile's
        push command."""
        if args[:1] == ['-C']:
            args = args[2:]
        while args[:1] == ['-c']:  # a configuration given on the command line: `git -c name=value ...`
            args = args[2:]
        if not args:
            self.problems.append('%s: a git call with nothing to run' % command)
            return
        sub, rest = args[0], [word for word in args[1:] if not word.startswith('-')]
        repository = self.profile['repository']
        if sub in ('fetch', 'pull', 'push', 'ls-remote', 'remote'):
            remote, refs = (rest[0] if rest else ''), rest[1:]
            allowed = {repository['integration_branch'], repository['release_branch'], self.branch,
                       'refs/heads/' + self.branch, 'HEAD'}
            if remote != repository['remote'] or any(ref not in allowed for ref in refs):
                self.problems.append('%s: not on the profile\'s remote %s and its branches'
                                     % (command, repository['remote']))
        if sub == 'push':
            self.command(command, command, None, only='push')

    def gh(self, command, args):
        """A gh call: the repository is the profile's (in every api path, in --repo or -R, in the graphql
        arguments), and a PR is opened against the profile's integration branch."""
        slug = self.profile['repository.slug']
        owner, name = slug.split('/')
        for option in ('-R', '--repo'):
            if option in args and args[args.index(option) + 1] != slug:
                self.problems.append('%s: another repository' % command)
        found = re.findall(r'repos/([^/\s]+)/([^/\s]+)/', command)
        if any(pair != (owner, name) for pair in found):
            self.problems.append('%s: another repository' % command)
        if 'graphql' in args and ('o=%s' % owner not in args or 'n=%s' % name not in args):
            self.problems.append('%s: another repository' % command)
        base = args[args.index('--base') + 1] if '--base' in args else self.profile['repository.integration_branch']
        if args[0] == 'pr' and base != self.profile['repository.integration_branch']:
            self.problems.append('%s: opened against another branch' % command)
        self.repositories.update('/'.join(pair) for pair in found)

    def unit(self, command, args):
        """systemctl or journalctl: asked about the profile's publisher unit, when the profile names one."""
        publisher = self.profile['services.publisher']
        unit = args[args.index('-u') + 1] if '-u' in args else (args[-1] if args else '')
        if not publisher or unit != publisher:
            self.problems.append('%s: not the profile\'s publisher unit' % command)
        self.units.add(unit)

    def command(self, line, command, seconds, only=None):
        """A gate or a command of the profile: the call's program is a word of the entry's argv and every literal
        word of its arguments is in the entry's text; under `timeout N`, the entry's timeout is N."""
        words = command.split(' ')
        if not words[0]:  # `timeout 5` with nothing to run: no call of anything
            self.problems.append('%s: no program' % line)
            return
        literals = [words[0]] + [part for part in (self.literal(word) for word in words[1:]) if part]
        hits = []
        for key, phase, argv, timeout in self.entries:
            if (only and key[1] != only) or (phase is not None and phase not in self.phases):
                continue
            if seconds is not None and seconds != timeout:
                continue
            text = ' '.join(argv)
            program = r'(?<![\w.-])%s(?![\w.-])' % re.escape(words[0])  # the program, as a word of the entry
            if all(part in text for part in literals) and re.search(program, text):
                hits.append(key)
        if not hits:
            self.problems.append('%s: neither the tool\'s own nor in the profile\'s lists' % line)
        self.matched.update(hits)


REFUSALS = (b'Permission denied', b'Read-only file system')


def compiled(where):
    """True for a written path that is compiled bytecode: it ends `.pyc` and a parent part is `__pycache__`."""
    parts = where.split(os.sep)
    return parts[-1].endswith('.pyc') and '__pycache__' in parts[:-1]


def scan(texts):
    """(names, refusals) for a list of (where, bytes) texts, in the texts' order: the lines of the name scan, for
    every text, and the lines of the refusal scan, for every text but compiled bytecode."""
    names = ['%s: %s' % (where, found) for where, data in texts
             for found in [forbidden_in(data) + forbidden_in(where)] if found]
    refusals = ['%s: the seal refused a write' % where for where, data in texts
                if not compiled(where) and any(word in data for word in REFUSALS)]
    return names, refusals


def audit(profile, harness, run, written, phases=()):
    """One run against the profile: every call classed (Calls.problems), and every text of the run (the raw trace,
    the output, each written path and its bytes) scanned for the first project's names and for a refusal by the
    seal; a bytecode cache is not read for refusal words, as it holds a source file's constants and is no outcome
    of a write. Returns the Calls."""
    calls = Calls(profile, harness, run, phases)
    for line in run.trace:
        calls.place(line)
    texts = [('trace', run.raw_trace.encode()), ('stdout', run.process.stdout.encode()),
             ('stderr', run.process.stderr.encode())] + sorted(written.items())
    names, refusals = scan(texts)
    calls.scandal = names
    calls.problems += refusals
    return calls


class ScanTest(unittest.TestCase):
    """The audit's two scans on plain texts: no harness, no run."""

    def test_a_bytecode_cache_holding_a_refusal_is_no_refusal(self):
        for word in REFUSALS:
            where = os.path.join('pipeline', '__pycache__', 'x.cpython-314.pyc')
            self.assertEqual(scan([(where, b'\x00' + word + b'\x00')])[1], [], word)

    def test_a_note_and_the_output_holding_a_refusal_are_still_refusals(self):
        self.assertEqual(scan([]), ([], []))
        for where in (os.path.join('work', 'note.md'), os.path.join('work', 'note.txt'), 'trace', 'stdout', 'stderr'):
            for word in REFUSALS:
                self.assertEqual(scan([(where, b'ls: ' + word)])[1], ['%s: the seal refused a write' % where], where)

    def test_the_name_scan_still_reads_a_bytecode_cache(self):
        where = os.path.join('pipeline', '__pycache__', 'x.cpython-314.pyc')
        self.assertEqual(scan([(where, FIRST_PROJECT.encode())])[0], ['%s: %s' % (where, [FIRST_PROJECT])])

    def test_only_a_pyc_inside_a_pycache_folder_is_left_out(self):
        wheres = ['x.pyc', os.path.join('pipeline', 'x.pyc'), os.path.join('pipeline', '__pycache__', 'notes.txt'),
                  os.path.join('pipeline', '__pycache__x', 'x.pyc')]
        refusals = scan([(where, b'Permission denied') for where in wheres])[1]
        self.assertEqual(refusals, ['%s: the seal refused a write' % where for where in wheres])

    def test_written_since_still_lists_a_bytecode_cache(self):
        with tempfile.TemporaryDirectory() as home:
            before = files(home)
            path = os.path.join(home, 'pipeline', '__pycache__', 'x.cpython-314.pyc')
            os.makedirs(os.path.dirname(path))
            with open(path, 'wb') as handle:
                handle.write(b'Permission denied')
            self.assertEqual(written_since(home, before),
                             {os.path.join('pipeline', '__pycache__', 'x.cpython-314.pyc'): b'Permission denied'})


class Case(unittest.TestCase):
    """What a test with a harness has: the sealed start, the audit of a run, and the tool's own tree compared at
    the end. The harness is RefusalTest's per test (HarnessCase) and DeliveryTest's per class."""

    def work(self, name, text):
        """Write a file of paths.work, as a caller of the scripts does (the PR body, the task, a session)."""
        return self.h._write(os.path.relpath(os.path.join(self.h.pipeline, name), self.h.home), text)

    def record(self, name):
        with open(os.path.join(self.h.attempt, name)) as handle:
            return json.load(handle)

    def sealed(self, script, *args, **extra):
        """One sealed run of a script, and what it wrote under HOME. The caller reads the run's normalised texts
        only after naming what the run made that is no object (a patch-id), as the normaliser demands."""
        before = files(self.h.home)
        self.h.forget_trace()
        run = self.h.run(self.seal, os.path.join(self.h.pipeline, script), *args, **extra)
        return run, written_since(self.h.home, before)

    def areas(self):
        """The folders under HOME a run may write to: the ones the profile names, the project's repository, and
        the harness's own (the temporary files, the stubs' log and state)."""
        paths, evidence = self.profile['paths'], self.profile['evidence']
        named = [paths[key] for key in ('links', 'work', 'scratch', 'tools')] + [evidence['root'], self.h.factory]
        return [os.path.relpath(folder, self.h.home) for folder in named] + [
            'Projects',  # the project: its repository, its origin, its other clones
            'tmp', 'stub.log', 'stub-state']  # TMPDIR, the stubs' log and state

    def assert_written_inside(self, step, written):
        outside = [path for path in written if not any(path == area or path.startswith(area + os.sep)
                                                      for area in self.areas())]
        self.assertEqual(outside, [], step)


class HarnessCase(Case):
    """A harness of its own per test: the example profile, the launcher, and the tree compared at the end."""

    def setUp(self):
        self.status = tree_status()
        self.addCleanup(tree_unchanged, self.status)
        self.h = Project()
        self.addCleanup(self.h.cleanup)
        self.seal = self.h.seal()
        self.profile = self.h.loaded()


class DeliveryTest(Case):
    """One delivery of the second project, taken through every script. The runs are made once and shared: the
    tests only read them."""

    @classmethod
    def setUpClass(cls):
        cls.status = tree_status()
        cls.addClassCleanup(tree_unchanged, cls.status)
        cls.h = Project()
        cls.addClassCleanup(cls.h.cleanup)
        cls.h._write("msg.txt", "test(pipeline): ship the fixture\n\nA body line.\n")  # one scope on the branch for the PR title
        cls.seal = cls.h.seal()
        cls.profile = cls.h.loaded()
        cls.runs, cls.audits = {}, {}  # step -> (Run, what it wrote); step -> Calls
        cls.chain()

    @classmethod
    def step(cls, name, script, code, phases, *args, names=None, **extra):
        """One sealed run, its exit code, what it wrote, and its audit. `names` is called after the run and before
        the audit, to name an object the run made that is no git object (a patch-id): the normaliser refuses an
        unnamed one."""
        before = files(cls.h.home)
        cls.h.forget_trace()
        run = cls.h.run(cls.seal, os.path.join(cls.h.pipeline, script), *args, **extra)
        written = written_since(cls.h.home, before)
        if names:
            cls.h.names = names()
        if run.code != code:
            raise AssertionError('%s exited %d, not %d:\n%s' % (script, run.code, code, run.pin()))
        cls.runs[name] = (run, written)
        cls.audits[name] = audit(cls.profile, cls.h, run, written, phases)

    @classmethod
    def patch_id(cls, base, head):
        """What `git diff base head | git patch-id --stable` prints: the value rebase-confirm.sh writes twice."""
        git = cls.h.real['git']
        diff = subprocess.run([git, '-C', cls.h.wt, 'diff', base, head], capture_output=True, check=True).stdout
        out = subprocess.run([git, '-C', cls.h.wt, 'patch-id', '--stable'], input=diff, capture_output=True, check=True)
        return out.stdout.decode().split()[0]

    @classmethod
    def chain(cls):
        """The delivery: precheck, ship, open the PR, wait (not merged), next moves, rebase-confirm, attest."""
        h = cls.h
        cls.step('precheck', 'precheck.sh', 0, ('precheck',), h.wt, h.next_sha)
        cls.step('ship', 'ship.sh', 0, SHIP_PHASES, h.wt, SLUG, h.message, 'Pi')
        for name, text in (('fx-body.md', '## What\nx\n\n## Why\ny\n\n## How it is checked\nz\n\n## Not in this change\nn\n'), ('fx-task.txt', TASK)):
            h._write(os.path.relpath(os.path.join(h.pipeline, name), h.home), text)
        write_packet(h, 'fx')
        record = 'pass\nPatch-id: %s\n' % cls.patch_id(h.git(h.wt, 'rev-parse', 'HEAD~1'), h.git(h.wt, 'rev-parse', 'HEAD'))
        for folder in (os.path.join(os.path.dirname(h.attempt), 'fx'), h.attempt):  # the independent check's pass, per key: the patch, not the head, so the rebase below keeps it
            with open(os.path.join(folder, 'check.md'), 'w') as handle:
                handle.write(record)
        cls.step('open-pr', 'open-pr.sh', 0, (), 'fx', h.wt, '20', GH_COPILOT_REVIEWS='1', GH_PR_CREATE='1')
        cls.step('wait-merge', 'wait-merge.sh', 4, (), h.wt, '7', WAIT_MERGE_ITERS='1',
                 GH_ADMISSION_STATE='pending', GH_ADMISSION_DESCRIPTION='rescanning')
        mover = os.path.join(h.home, 'Projects', 'next-mover')  # another clone of the project: next moves
        h.git(h.home, 'clone', '-q', '-b', 'next', os.path.join(h.home, 'Projects', 'origin.git'), mover)
        h._write('Projects/next-mover/docs/RULES.md', MOVED_NEXT)
        h.git(mover, 'commit', '-q', '-am', 'next moves')
        h.git(mover, 'push', '-q', 'origin', 'next')
        old, base = h.git(h.wt, 'rev-parse', 'HEAD'), h.git(h.wt, 'rev-parse', 'HEAD~1')  # the approved patch
        with open(os.path.join(h.pipeline, 'fx.sid')) as handle:
            session = handle.read().strip()  # the session open-pr.sh opened: the same reviewer confirms
        cls.step('rebase-confirm', 'rebase-confirm.sh', 0, SHIP_PHASES, h.wt, SLUG, h.message, 'Pi', '7', 'fx',
                 'go test ./...', PYTHONPATH=yaml_path(), PI_REPLY='APPROVE',
                 names=lambda: {'PATCHID': cls.patch_id(base, old)})
        cls.step('attest', 'attest.sh', 0, (), h.wt, SLUG, '7', session, 'implementer-session-0001', h.attempt + '/findings.json',
                 'No findings', 'nothing was run', h.attempt + '/body.md')

    def listed(self, phases):
        """The profile's gates of these phases that a run must execute (when_paths spares one)."""
        return {('gate', index) for index, gate in enumerate(self.profile['gates'])
                if gate['phase'] in phases and not gate['when_paths']}

    def test_the_delivery_ends_merged_and_every_step_exited_as_its_record_says(self):
        self.assertEqual({step: run.code for step, (run, _written) in self.runs.items()},
                         {'precheck': 0, 'ship': 0, 'open-pr': 0, 'wait-merge': 4, 'rebase-confirm': 0, 'attest': 0})
        h = self.h
        self.assertIn('NOT MERGED after 1 polls: PR 7 is OPEN, admission=pending rescanning',
                      self.runs['wait-merge'][0].stderr)
        self.assertEqual(self.runs['rebase-confirm'][0].stdout, 'confirmed: HEAD\n')
        attest = self.runs['attest'][0]
        self.assertEqual(attest.stdout.splitlines()[-1], attest.normalised('delivery P/fixture ' + h.next_sha))
        origin = os.path.join(h.home, 'Projects', 'origin.git')
        self.assertEqual(h.git(origin, 'rev-parse', 'refs/heads/feature/x'), h.git(h.wt, 'rev-parse', 'HEAD'))
        self.assertEqual(h.git(h.wt, 'rev-parse', 'HEAD~1'), h.git(h.wt, 'rev-parse', 'origin/next'))

    def test_every_call_is_the_tool_s_own_or_the_profile_s_and_every_listed_gate_ran(self):
        """Per run: no call outside the classes (problems), and the gates and commands the profile lists for the
        script were run (matched)."""
        ship = self.listed(SHIP_PHASES) | {('command', 'commit'), ('command', 'push')}
        expected = {'precheck': self.listed(('precheck',)), 'ship': ship, 'open-pr': set(), 'wait-merge': set(),
                    'rebase-confirm': ship, 'attest': {('command', 'merge')}}
        for step, calls in self.audits.items():
            self.assertEqual(calls.problems, [], step)
            self.assertLessEqual(expected[step], calls.matched, step)
        self.assertEqual((len(self.listed(('precheck',))), len(self.listed(SHIP_PHASES))), (5, 7))
        self.assertEqual((self.audits['open-pr'].matched, self.audits['wait-merge'].matched), (set(), set()))

    def test_github_git_and_the_publisher_are_asked_about_the_profile_s_project_only(self):
        """Positive form: the repository every gh call names, the unit every systemctl call names, the context the
        status is asked under, the branch the PR was opened against and the remote the branch was pushed to."""
        repository, checks, publisher = (self.profile['repository'], self.profile['checks'],
                                        self.profile['services.publisher'])
        slug = repository['slug']
        for step, calls in self.audits.items():
            self.assertLessEqual(calls.repositories, {slug}, step)
            self.assertLessEqual(calls.units, {publisher}, step)
        status = [line for line in self.runs['attest'][0].trace if '/status --jq ' in line]
        self.assertEqual(len(status), 2)
        self.assertTrue(all('repos/%s/commits/' % slug in line for line in status), status)
        self.assertIn('select(.context=="%s")' % checks['admission_context'], status[0])
        created = [line for line in self.runs['open-pr'][0].trace if line.startswith('gh pr create')]
        self.assertEqual(len(created), 1)
        self.assertIn('--base %s --head feature/x --title %s' % (repository['integration_branch'], BUILT), created[0])
        self.assertIn('systemctl --user is-active %s' % publisher, self.runs['attest'][0].trace)
        self.assertEqual([line for line in self.runs['ship'][0].trace if line.startswith('git push')],
                         ['git push -f -u %s feature/x' % repository['remote']])

    def test_no_trace_line_output_written_path_or_record_value_names_the_first_project_or_this_account(self):
        for step, calls in self.audits.items():
            self.assertEqual(calls.scandal, [], step)

    def test_nothing_was_written_outside_the_temporary_home_and_only_where_the_profile_names(self):
        """The seal refused nothing (a refusal would be in an output, and is a problem of the run), every file a
        run wrote is under a folder the profile names, the project or the harness's own temporary files, and the
        tool's own tree is as it was (compared when the class ends)."""
        for step, (run, written) in self.runs.items():
            self.assertFalse([problem for problem in self.audits[step].problems if 'the seal refused' in problem], step)
            self.assertTrue(written, step)  # each step wrote something: the checks are not vacuous
            self.assert_written_inside(step, written)
        self.assertEqual(tree_status(), self.status)

    def test_the_records_are_in_the_profile_s_folders_and_carry_its_names(self):
        profile, h = self.profile, self.h
        evidence, records, paths = profile['evidence'], profile['records'], profile['paths']
        attempt = os.path.join(evidence['root'], evidence['tree'], evidence['attempts'], SLUG)
        self.assertEqual(attempt, h.attempt)  # the harness built the folder the profile names
        prefix = '%s/%s/%s' % (evidence['ref_prefix'], evidence['attempts'], SLUG)
        head = h.git(h.wt, 'rev-parse', 'HEAD')
        admission = self.record(records['admission_file'])
        manifest = os.path.join(evidence['root'], evidence['tree'], evidence['pack'], evidence['pack_manifest'])
        self.assertEqual(admission, {
            'record_type': records['project_metadata_type'],
            'metadata_ref': prefix + '/' + records['admission_file'],
            'base_sha': h.git(h.wt, 'rev-parse', 'origin/next'),  # the tip at the last ship (the amend)
            'docs_pack_manifest_sha256': digest_of(manifest),
            'attribution': {'agent': 'Pi session (role unverified)', 'provider': 'unverified', 'model': 'unverified',
                            'harness': 'unverified', 'source': 'Pi', 'session_id': 'implementer-session-0001'},
            'dropbox_reads': [{'path': path, 'sha256': digest_of(evidence['root'] + path),
                               'file_id': evidence['read_source']} for path in evidence['required_reads']],
            'local_candidate': {'patch_path': 'commit %s' % head[:8], 'paths': admission['local_candidate']['paths']},
            'packet_id': 'P/fixture', 'packet_ref': prefix + '/' + records['packet_file'],
            'approval_ref': prefix + '/' + records['plan_approval_file'],
            'packet_sha256': digest_of(os.path.join(attempt, records['packet_file']))})
        self.assertEqual(sorted(admission['local_candidate']['paths']), ['README.md', 'docs/NEW.md'])
        with open(os.path.join(paths['work'], SLUG + '-records.json')) as handle:
            self.assertEqual(json.load(handle), {prefix + '/' + records['admission_file']: admission})
        review = records['agent_review_file'].replace('{head}', head)
        execution = records['review_execution_file'].replace('{head}', head)
        for name in (review, execution):
            with open(os.path.join(attempt, name)) as handle:
                self.assertEqual(handle.read(), '{}\n')  # the signer's stub wrote it; the name is the profile's
        self.assertEqual(self.record(records['delivery_file']), {
            'commit': h.next_sha, 'packet_id': 'P/fixture',  # the merge commit the gh stub reports
            'packet_sha256': digest_of(os.path.join(attempt, records['packet_file'])),
            'record_type': records['delivery_type']})
        with open(os.path.join(attempt, 'body.md')) as handle:
            body = handle.read()
        self.assertEqual(body.splitlines()[-1], '%s: %s/%s' % (records['review_trailer'], prefix, review))
        self.assertEqual(sorted(os.listdir(attempt)), sorted([
            'body.md', 'check.md', 'findings.json', records['packet_file'], records['admission_file'], review, execution,
            records['delivery_file'], 'queue-entry.json']))  # the queue's record of the attested head
        logs = [gate['log'].replace('$FACTORY_SLUG', SLUG) for gate in profile['gates'] if gate['log']]
        self.assertEqual(sorted(name for name in os.listdir(paths['work']) if name.startswith(SLUG)),
                         sorted([SLUG + '-records.json', SLUG + '-release.log'] + logs))  # the gate's log, by its name

    def test_the_prompts_are_the_profile_s_texts_and_end_with_the_never_read_sentence(self):
        profile, h = self.profile, self.h
        review = profile['review']
        sentence = never_read(h)
        self.assertIn('.factory', sentence)
        prompt = self.read('fx-review.txt')
        self.assertEqual(prompt.splitlines()[0], filled(review['intro'], name=profile['name'], pr='7', title=BUILT,
                                                        budget='20'))
        for text in (review['rules'], review['bar'], review['hunt'], review['bot_intro'], review['report']):
            self.assertIn(text, prompt)
        self.assertTrue(prompt.endswith('\n\n' + sentence + '\n'), prompt[-200:])
        confirm = self.read('fx-rebase.txt')
        self.assertEqual(confirm.splitlines()[0], review['rebase'].splitlines()[0].replace('{pr}', '7'))
        self.assertIn('Worktree: %s.' % h.wt, confirm)
        self.assertIn('this passes: go test ./... ;', confirm)
        self.assertTrue(confirm.endswith('\n\n' + sentence + '\n'), confirm[-200:])
        with open(os.path.join(h.state, 'pi.argv'), 'rb') as handle:  # what pi was given, by rebase-confirm.sh
            argv = handle.read().split(b'\0')
        self.assertEqual(argv[-2].decode(), confirm.rstrip('\n'))  # `$(cat file)`: the newlines are stripped
        with open(os.path.join(h.state, 'pi.system-prompt')) as handle:
            self.assertEqual(handle.read(), test_support.agent_body('QA-Engineer'))
        with open(os.path.join(h.pipeline, 'fx.sid')) as handle:  # the session open-pr.sh opened
            self.assertEqual(argv[argv.index(b'--session-id') + 1].decode(), handle.read().strip())

    def read(self, name):
        with open(os.path.join(self.h.pipeline, name)) as handle:
            return handle.read()

    def test_the_worktree_is_clean_and_its_status_shows_no_home(self):
        h = self.h
        self.assertEqual(h.git(h.wt, 'status', '--porcelain'), '')
        self.assertEqual(h.git(h.wt, 'ls-files', '--', '.factory', 'factory.toml'), '')
        self.assertFalse(os.path.exists(os.path.join(h.wt, '.factory')))
        self.assertEqual(stat.S_IMODE(os.stat(h.factory).st_mode), 0o700)


class RefusalTest(HarnessCase):
    """The negatives, each on a harness of its own."""

    # Every script's arguments after its name, in its own order (the worktree is not always first); the loader
    # refuses before any of them is used. WORKTREE stands for the fixture's.
    ARGUMENTS = {'ship.sh': ('WORKTREE', SLUG, 'msg', 'Pi'), 'precheck.sh': ('WORKTREE', 'NEXT'),
                 'open-pr.sh': ('fx', 'WORKTREE', '20'),
                 'rebase-confirm.sh': ('WORKTREE', SLUG, 'msg', 'Pi', '7', 'fx', 'true'),
                 'attest.sh': ('WORKTREE', SLUG, '7', 's', 'i', 'findings', 'summary', 'oracle', 'body'),
                 'wait-merge.sh': ('WORKTREE', '7')}

    def test_a_profile_missing_a_required_key_stops_every_script_before_any_gh_call_naming_the_key(self):
        """A scratch copy of the profile without its `slug` line, installed in the home: every script exits 4,
        names the key, runs the loader only (no gh, no gate, nothing of another script) and writes nothing."""
        h = self.h
        h.use_profile(text=drop_line(test_support.fixture_text(test_support.PROFILE), 'slug = '))
        for script in SCRIPTS:
            with self.subTest(script=script):
                args = [h.wt if arg == 'WORKTREE' else arg for arg in self.ARGUMENTS[script]]
                run, written = self.sealed(script, *args)
                self.assertEqual(run.code, 4)
                self.assertEqual(run.stderr, 'profile: factory.toml at <commit>:\n  missing key \'repository.slug\'\n')
                self.assertEqual([line.split(' ')[0] for line in run.trace][:2], [script, 'python3'])
                self.assertTrue(all(line.startswith('git -C ') for line in run.trace[2:]), run.trace)
                self.assertEqual(sorted(written), ['stub.log'])
        self.assertEqual(sorted(os.listdir(h.attempt)), ['body.md', 'findings.json', 'packet.json'])

    def test_a_first_project_slug_written_back_into_a_script_copy_fails_the_audit(self):
        """The harness's copy of wait-merge.sh (never the repository's file) with the repository taken from a
        literal again: the audit of its run names the line and the name; with the file as it was, it passes."""
        h = self.h
        script = os.path.join(h.tool, 'pipeline', 'wait-merge.sh')
        with open(script) as handle:
            text = handle.read()
        self.assertEqual(text.count('$FACTORY_REPOSITORY_SLUG'), 4)
        literal = (USER or 'someone') + '/Flow' + 'State'  # the first project's repository, built in two parts
        with open(script, 'w') as handle:
            handle.write(text.replace('$FACTORY_REPOSITORY_SLUG', literal))
        run, written = self.sealed('wait-merge.sh', h.wt, '7', WAIT_MERGE_ITERS='1', GH_ADMISSION_STATE='pending')
        self.assertEqual(run.code, 4)  # the script still runs to its not-merged end
        calls = audit(self.profile, h, run, written)
        self.assertTrue(any('another repository' in problem for problem in calls.problems), calls.problems)
        self.assertTrue(any(FIRST_PROJECT in scandal for scandal in calls.scandal), calls.scandal)
        with open(script, 'w') as handle:
            handle.write(text)
        run, written = self.sealed('wait-merge.sh', h.wt, '7', WAIT_MERGE_ITERS='1', GH_ADMISSION_STATE='pending')
        self.assertEqual(audit(self.profile, h, run, written).problems, [])

    def test_the_seal_refuses_a_write_outside_the_temporary_home_and_allows_one_inside(self):
        """The control of every sealed run: through the launcher, touch cannot create a file beside HOME and can
        create one in it; the refusal is the kernel's."""
        h = self.h
        touch = shutil.which('touch', path=h.path)
        outside = os.path.join(test_support.SCRATCH, 'seal-probe-%d' % os.getpid())
        self.addCleanup(lambda: os.path.exists(outside) and os.remove(outside))
        run = h.run(self.seal, touch, outside)
        self.assertEqual((run.code, os.path.exists(outside)), (1, False))
        self.assertIn('Permission denied', run.process.stderr)
        inside = os.path.join(h.home, 'seal-probe')
        self.assertEqual(h.run(self.seal, touch, inside).code, 0)
        self.assertTrue(os.path.exists(inside))

    def test_no_review_text_of_a_profile_removes_the_never_read_sentence(self):
        """The sentence is the tool's (profile.sh), not a profile's: a scratch profile with every review text
        emptied still gets it, last, in the prompt open-pr.sh builds."""
        h = self.h
        h.git(h.wt, 'add', '-A')
        h.git(h.wt, 'commit', '-q', '-m', 'fixture(pipeline): open the PR')
        h.git(h.wt, 'push', '-q', '-u', 'origin', 'feature/x')
        for name, text in (('fy-body.md', '# Fixture PR\n'), ('fy-task.txt', TASK)):
            self.work(name, text)
        text = test_support.fixture_text(test_support.PROFILE)
        for key in ('intro', 'bot_intro', 'rules', 'bar', 'hunt', 'report'):
            text = replace_line(text, key + ' = ', '%s = ""\n' % key)
        h.use_profile(text=text)
        write_packet(h, 'fy')
        run, written = self.sealed('open-pr.sh', 'fy', h.wt, '20', GH_COPILOT_REVIEWS='1')
        self.assertEqual(run.code, 0, run.pin())
        self.assertEqual(audit(self.profile, h, run, written).problems, [])
        with open(os.path.join(h.pipeline, 'fy-review.txt')) as handle:
            prompt = handle.read()
        sentence = never_read(h)
        self.assertEqual(prompt.count(sentence), 1)
        self.assertEqual([line for line in prompt.splitlines() if line][-1], sentence)  # last, and once
        self.assertEqual(prompt.splitlines()[0], '')  # the intro: empty, from the profile

    def test_a_pull_request_that_ships_its_own_loosened_profile_changes_nothing_the_scripts_read(self):
        """The PR's change adds a factory.toml of its own at the root (another repository, no required check,
        another context, another record file name, no publisher): the scripts read the reviewed commit's profile,
        so the record, the gh calls and the unit are the reviewed profile's, and the audit passes against it."""
        h = self.h
        evidence, records, repository, checks = (self.profile['evidence'], self.profile['records'],
                                                self.profile['repository'], self.profile['checks'])
        loosened = test_support.fixture_text(test_support.PROFILE)
        for prefix, line in (('slug = ', 'slug = "other/loosened"\n'),
                             ('required = ', 'required = []\n'),
                             ('admission_context = ', 'admission_context = "loosened/status"\n'),
                             ('admission_file = ', 'admission_file = "loosened-admission.json"\n'),
                             ('ref_prefix = ', 'ref_prefix = "local:/loosened"\n'),
                             ('publisher = ', 'publisher = ""\n')):
            loosened = replace_line(loosened, prefix, line)
        h._write(os.path.relpath(os.path.join(h.wt, 'factory.toml'), h.home), loosened)
        run, written = self.sealed('ship.sh', h.wt, SLUG, h.message, 'Pi')
        self.assertEqual(run.code, 0, run.pin())
        self.assertIn('factory.toml', h.git(h.wt, 'show', '--stat', '--format=', 'HEAD'))
        self.assertEqual(sorted(os.listdir(h.attempt)), ['admission.json', 'body.md', 'findings.json', 'packet.json'])
        metadata_ref = '%s/%s/%s/%s' % (evidence['ref_prefix'], evidence['attempts'], SLUG,
                                        records['admission_file'])
        self.assertEqual(self.record('admission.json')['metadata_ref'], metadata_ref)
        calls = audit(self.profile, h, run, written, SHIP_PHASES)
        self.assertEqual((calls.problems, calls.repositories), ([], {repository['slug']}))
        self.work('fx-body.md', '# Fixture PR\n')
        self.work('fx-task.txt', TASK)
        write_packet(h, 'fx')
        run, written = self.sealed('open-pr.sh', 'fx', h.wt, '20', GH_COPILOT_REVIEWS='1')
        self.assertEqual(run.code, 0, run.pin())
        self.assertEqual(audit(self.profile, h, run, written).problems, [])
        run, written = self.sealed('wait-merge.sh', h.wt, '7', WAIT_MERGE_ITERS='1', GH_ADMISSION_STATE='pending')
        self.assertEqual(run.code, 4, run.pin())
        calls = audit(self.profile, h, run, written)
        self.assertEqual(calls.problems, [])
        self.assertEqual((calls.repositories, calls.units),
                         ({repository['slug']}, {self.profile['services.publisher']}))
        status = [line for line in run.trace if '/status --jq ' in line]
        self.assertIn('select(.context=="%s")' % checks['admission_context'], status[0])


class ReleaseTableTest(unittest.TestCase):
    """The blank profile shows the optional [release] table as a comment: it still loads, and what it shows is valid."""

    def text(self):
        return test_support.fixture_text('blank-profile.toml')

    def test_the_commented_table_is_shown_and_the_profile_loads_with_auto_off(self):
        import tomllib
        import profile
        text = self.text()
        for line in ('# [release]', '# auto = "off"', '# live_checkout = ""', '# max_age_days = 14'):
            self.assertIn(line, text)
        self.assertNotIn('\n[release]', text)
        self.assertEqual(profile.validate(tomllib.loads(text), profile.SCHEMA)['release'],
                         {'auto': 'off', 'live_checkout': '', 'max_age_days': 14})

    def test_uncommenting_the_table_gives_a_valid_profile(self):
        import tomllib
        import profile
        text = self.text()
        for line in ('[release]', 'auto = "off"', 'live_checkout = ""', 'max_age_days = 14'):
            text = text.replace('# ' + line, line, 1)
        self.assertIn('\n[release]', text)
        self.assertEqual(profile.validate(tomllib.loads(text), profile.SCHEMA)['release']['auto'], 'off')

    def test_no_line_of_the_table_passes_120_columns(self):
        lines = [line for line in self.text().splitlines() if line.startswith(('# [release]', '# auto =',
                                                                              '# live_checkout =',
                                                                              '# max_age_days ='))]
        self.assertEqual(len(lines), 4)
        self.assertEqual([len(line) for line in lines if len(line) > 120], [])


if __name__ == '__main__':
    unittest.main()
