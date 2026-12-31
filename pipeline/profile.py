#!/usr/bin/env python3
"""profile.py: read a project's factory.toml from the reviewed commit of its own repository, never from a worktree.

Subcommands (exit 0; 4 for every refusal; 75 when the fetch ran out of tries; 2 for a usage error):
  home      [--worktree DIR] [--home DIR]   print the home's path (needs neither a home nor a profile)
  env       [--worktree DIR] [--home DIR]   print shell assignments for `eval`: FACTORY_<SECTION>_<KEY>
  check     [--worktree DIR] [--home DIR]   print the commit id, the blob's sha256 and the resolved paths
            --home-only                     the home, source.toml, the fetch and the ref; no profile is read
            --file PATH                     validate one profile file (no home, no repository)
  python    [--worktree DIR] [--home DIR]   print the `[python]` declaration as `key=value` lines for install.sh and
            [--requirements-to FILE]        new-project.sh --check (declared, sha256, requirement, import); the
                                            requirements file is read from the profile's commit, never the worktree
  template                                  print the commented blank profile (pipeline/testdata/blank-profile.toml)

How a profile is found:
  home      FACTORY_HOME or --home when set; else `<checkout root>/.factory` in a plain checkout or
            `<bare repository>/.factory` for a bare one, from `git rev-parse --git-common-dir` of the worktree.
            The worktree finds the common dir and nothing else: no file in it is opened, so a worktree copy of
            factory.toml is never read and a differing one changes nothing. A home's path holds neither whitespace
            nor ':' (the scripts pass it as one word and put its venv on PATH), and a home given with a worktree is
            that worktree's repository's own when its parent folder is a repository at all: another repository's
            home is refused, naming both.
  source    `<home>/source.toml`, two keys: `ref` (a 40-hex commit id, or `refs/remotes/<remote>/<branch>`) and
            `path` (the profile's path in the repository, `factory.toml` by default).
  fetch     for a branch ref, `git -C <common dir> fetch -q <remote> <branch>` before every read; a failed fetch
            is a refusal, never a quiet read of the old ref (a network fault is fetched again, three tries at most,
            waits of 5 s then 20 s; the third exits 75; a lost ref lock race is fetched once more at once, on top of
            them). A commit id is a pinned base and is not fetched.
  profile   `git ls-tree` and `git cat-file blob <commit>:<path>` in the common dir; those bytes are the profile.

Refusals, each naming the fix: (a) no home: run install.sh --project; (b) no source.toml, a failed fetch or a ref
that does not resolve: names the ref and the remote; (c) no file at path in the commit: add one through the
project's own review (`template` prints a starting file); (d) a home path holding whitespace or ':', or a home
that is another repository's; then the schema: an unknown or missing key, a wrong type, an unsafe slug or branch, a
path leaving its root; a tracked or unignored home; a keys folder whose mode is not 0700. Nothing is defaulted:
no profile, no values.

`load(worktree=None, home=None)` returns a frozen Profile for signers/ and runner/: `values` holds tables as
read-only mappings and lists as tuples, and `profile['repository.slug']` reads one. A program with no worktree
(the services) gives a home and the repository is looked for beside it. `env` prints scalars as
FACTORY_<SECTION>_<KEY> and lists of scalars as shell arrays, every value quoted with shlex; lists of tables
(`gates`) stay in Python: `gates`, `commands` and `python` also go, as one JSON text, in FACTORY_RUN_JSON, for
pipeline/gates.py, and FACTORY_PYTHON is the interpreter that read the profile. Standard library only; Python 3.14 (tomllib).
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from types import MappingProxyType
from typing import NamedTuple

SCHEMA_TAG = 'factory-profile-v1'
HOME_NAME = '.factory'
SOURCE = 'source.toml'
DEFAULT_PATH = 'factory.toml'
FIXTURE = os.path.join('testdata', 'blank-profile.toml')
REFUSED = 4
GAVE_UP = 75  # a profile fetch that failed on a network fault three times in a row: the command is to be rerun
MAX_PROFILE_BYTES = 1 << 20
MAX_RUN_JSON = 60000  # an environment variable of more than 128 KiB would stop every program the scripts start
COMMIT_ID = re.compile(r'[0-9a-f]{40}')
REMOTE_REF = re.compile(r'refs/remotes/([^/]+)/(.+)')
SOURCE_PATH = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._/-]*')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
OWNER = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?')
REMOTE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
VARIABLE = re.compile(r'[A-Z_][A-Z0-9_]*')
BAD_IN_BRANCH = re.compile(r'[\x00-\x20\x7f~^:?*[\\]')
BAD_IN_HOME = re.compile(r'[\s:]')  # the scripts pass the home as one word and put its venv on PATH
OUTPUT = re.compile(r'full|quiet|(?:tail|head):[1-9][0-9]*')
PHASES = ('pre-commit', 'commit-msg', 'pre-push', 'precheck', 'ci')
GIT_REDIRECTS = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_COMMON_DIR',
                 'GIT_NAMESPACE', 'GIT_GRAFT_FILE', 'GIT_PREFIX')


class Refusal(Exception):
    """The profile cannot be read or is not valid: the message names what is wrong and the fix."""


class WrongProject(Refusal):
    """A home named for a working folder belongs to another repository: two projects, and one's keys must not sign
    for the other. The signer prints it as it is (runner/common.py), not as a home that is missing."""


class NetworkGaveUp(Refusal):
    """A profile fetch failed on a network fault three times in a row (FETCH_WAITS between the tries): exit 75, rerun."""


@dataclass(frozen=True)
class Profile:
    """One project's profile, read from `commit` of its repository; nothing in it can be changed."""
    home: str
    common: str
    root: str
    layout: str
    ref: str
    remote: str
    branch: str
    path: str
    commit: str
    sha256: str
    keys: str
    values: MappingProxyType

    def __getitem__(self, dotted):
        value = self.values
        for key in dotted.split('.'):
            value = value[key]
        return value


def require_records(loaded, keys):
    """Refuse, naming every key of `records` in KEYS the profile leaves empty and the fix; no default is supplied."""
    missing = ['records.' + key for key in keys if not loaded['records.' + key]]
    if missing:
        raise Refusal("the profile names no %s: add them to the project's factory.toml (reviewed on its integration "
                      "branch) before signing" % ', '.join(missing))


# ---- the schema ---------------------------------------------------------------------------------

STR, INT, BOOL = 'str', 'int', 'bool'
ABS, REL, SUB = 'abspath', 'relpath', 'subpath'
REL_OR_EMPTY = 'relpath-or-empty'  # a relative path, or empty for "not set"
SCALAR = 'name'
SLUG, BRANCH, REMOTE_NAME, VARIABLE_NAME, REGEX, OUTPUT_FORM, PHASE, FILE, EACH, TRUSTED_FROM = (
    'slug', 'branch', 'remote', 'variable', 'regex', 'output', 'phase', 'file', 'each', 'trusted_from')
DOMAIN, TRAILER, LOGIN, POLICY_PATH, GLOB, SIZE, HEADING, LINE_PREFIX, MODULE = (
    'signature domain', 'trailer name', 'login', 'policy path', 'glob path', 'size budget', 'markdown heading',
    'line prefix', 'module name')
MODULE_FORM = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*')
HEADING_FORM = re.compile(r'#{1,6} [^\s\x00-\x1f\x7f](?:[^\x00-\x1f\x7f]*[^\s\x00-\x1f\x7f])?')
LOGIN_FORM = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\[bot\])?')
TRAILER_FORM = re.compile(r'[A-Za-z][A-Za-z0-9-]*')
MAX_BUDGET = 999999
MAX_LOG_BYTES = 1 << 30
RELEASE_AUTO, RELEASE_AGE = 'release mode', 'release age'
RELEASE_AUTO_FORM = re.compile(r'off|on-merge|daily|plan|batch\((?:[1-9]|[1-9][0-9])\)')  # matched whole
SHADOW_SUFFIX = '-shadow'  # the shadow publisher's context is the live context plus this
TRUSTED_ORIGINS = ('base', 'tip')
TRUSTED_PATH = 'trusted path'  # a relative path of plain parts, none `.git`, no glob or pathspec magic
ARGV = 'source command'  # an argv list: a relative .py file of the source checkout, then fixed arguments
KIND_SIZES = 'size table'  # a table whose keys are branch prefixes (slugs) and whose values are positive SIZEs
KIND_KEY = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
PLAIN_NAMES, BARE_LIMIT, NOT_CODES = 'plain-names switch', 'bare-code limit', 'not-codes list'
LABEL_KINDS = 'kind words'  # text with at least one word: an empty value is refused, never read as no check
DEFAULT_LABEL_KINDS = 'feature feat fix docs refactor chore test research'
MAX_BARE_CODE_LIMIT = 1000
WORD_TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
# What no not_codes entry may be: a work code (specs/plain-names/settings.md, rule 6), in either letter case.
WORK_CODE = re.compile(r'PLAN-[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]+|REQ-[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]+|[A-Z]+-[A-Z]+-[0-9]{3}',
                       re.IGNORECASE)
QUEUE_DEPTH, QUEUE_TIMEOUT = 'queue depth', 'queue head timeout'
DISPATCH_STALL, DISPATCH_RETRIES, DISPATCH_WAIT = 'dispatch stall minutes', 'dispatch retries', 'dispatch wait minutes'
PITCH_FIELD, DAY = 'pitch field name', 'date'
PITCH_FIELD_FORM = re.compile(r'[A-Z][A-Za-z]*(?:[ -][A-Za-z]+)*')  # compared as text: no pattern character
DAY_FORM = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
DEFAULT_PITCH_FIELDS = ()  # empty: a named method alone asks a plan for no pitch; the profile names the fields
DELIVERIES, LOG_MAX = 'deliveries mode', 'log size limit'
STRINGS = 'variable table'  # a table whose keys are variable names and whose values are strings


class List(NamedTuple):
    item: object


class Opt(NamedTuple):
    """An optional key with its default (the default keeps the tool's built-in behaviour)."""
    spec: object
    default: object


class MayBeEmpty(NamedTuple):
    """A table that may be empty, which means the built-in."""
    spec: dict


def output_fields():
    return {'output': Opt(OUTPUT_FORM, 'full'), 'filter': Opt(REGEX, ''), 'strip_colour': Opt(BOOL, False),
            'log': Opt(FILE, ''), 'on_timeout': Opt(STR, ''), 'on_error': Opt(STR, ''),
            'error_output': Opt(OUTPUT_FORM, '')}  # '': a failed gate shows what output says


GATE = {'name': STR, 'argv': List(STR), 'phase': PHASE, 'blocking': BOOL, 'timeout': Opt(INT, 0),
        'when_paths': Opt(List(STR), ()), 'env': Opt(STRINGS, {}), 'job': Opt(SCALAR, ''), 'each': Opt(EACH, ''),
        'trusted': Opt(List(TRUSTED_PATH), ()), 'trusted_from': Opt(TRUSTED_FROM, ''), **output_fields()}
COMMAND = MayBeEmpty({'argv': List(STR), **output_fields()})
# The ADR gate, defined once (checks/adr.py): a profile whose `adr.dir` is set runs a gate with exactly these words.
ADR_GATE_REPOSITORY = {'argv': ('python3', '-I', 'pipeline/checks/adr.py', '--base', '$FACTORY_BASE_SHA',
                                '--worktree', '$FACTORY_CANDIDATE'),
                       'trusted_from': 'base', 'trusted': ('pipeline/checks/adr.py', 'pipeline/profile.py')}
ADR_GATE_INSTALLED = {'argv': ('python3', '-I', '$FACTORY_PIPELINE/checks/adr.py', '--base', '$FACTORY_BASE_SHA',
                               '--worktree', '.')}
SCHEMA = {
    'schema': SCHEMA_TAG,
    'name': SCALAR,
    'repository': {'slug': SLUG, 'integration_branch': BRANCH, 'release_branch': BRANCH,
                   'release_worktree': ABS, 'remote': REMOTE_NAME},
    # `vault` is optional and absent from the blank profile, the example and this repository's own: a project that
    # does not set it is read as one whose vault is `evidence.root`, so every project keeps one code path.
    'evidence': {'root': ABS, 'vault': Opt('abspath-or-empty', ''), 'tree': REL, 'attempts': REL, 'ref_prefix': STR,
                 'ref_pattern': REGEX, 'plans': REL, 'research': Opt(REL_OR_EMPTY, ''), 'notes': Opt(REL_OR_EMPTY, ''),
                 'reports': Opt(REL_OR_EMPTY, ''), 'jobs': Opt(REL_OR_EMPTY, ''), 'plan_validator': REL, 'plan_index': REL, 'packets_heading': STR,
                 'release_sets': REL, 'pack': REL, 'pack_manifest': REL,
                 'queue_qualification': Opt(REL, 'Knowledge/Plans/QUEUE-QUALIFICATION.json'),
                 'pack_exempt': Opt(List(STR), ()), 'active': REL, 'required_reads': List(SUB),
                 'read_roots': Opt(List(SUB), ()),
                 'deliveries': Opt(DELIVERIES, 'work'), 'log_max_bytes': Opt(LOG_MAX, 65536),
                 'repair_hint': STR, 'read_source': STR},
    'icm': Opt({'entry': Opt(REL_OR_EMPTY, ''), 'stage_globs': Opt(List(GLOB), ()), 'headings': Opt(List(HEADING), ()),
                     'indexes': Opt(List(GLOB), ()), 'skill_dir': Opt(POLICY_PATH, ''),
                     'entry_max_lines': Opt(SIZE, 0), 'pointers': Opt(List(TRUSTED_PATH), ()),
                     'title_globs': Opt(List(GLOB), ()), 'stage_lines': Opt(List(LINE_PREFIX), ()),
                     'step_max_bytes': Opt(SIZE, 0), 'numbered': Opt(List(GLOB), ()), 'check_globs': Opt(List(GLOB), ())}, {}),
    # Optional, and absent from the blank profile, the example and this repository's own profile: a project that does
    # not declare it is valid for every loader, older ones included, which refuse an unknown table by name.
    'python': Opt({'requirements': Opt(POLICY_PATH, ''), 'imports': Opt(List(MODULE), ())}, {}),
    'adr': Opt({'dir': Opt(POLICY_PATH, '')}, {}),  # the ADR folder checks/adr.py judges; empty means none
    # Optional, so a project that does not declare it (and every older loader) is unchanged. Off by default: the
    # owner turns automatic releases on in the project's own reviewed profile.
    'release': Opt({'auto': Opt(RELEASE_AUTO, 'off'), 'live_checkout': Opt('abspath-or-empty', ''),
               'max_age_days': Opt(RELEASE_AGE, 14)}, {}),
    # The merge queue's settings (specs/merge-queue/, pipeline/merge_queue.py); the defaults are the queue's built-in.
    'queue': Opt({'speculative_depth': Opt(QUEUE_DEPTH, 0), 'head_timeout_minutes': Opt(QUEUE_TIMEOUT, 60)}, {}),
    # The dispatcher's settings (pipeline/dispatcher.py); the defaults are its built-in.
    'dispatch': Opt({'stall_minutes': Opt(DISPATCH_STALL, 30), 'retries': Opt(DISPATCH_RETRIES, 3),
                     'wait_minutes': Opt(DISPATCH_WAIT, 5),
                     'start': Opt(List(STR), ())}, {}),
    # Optional, so a project that does not declare it (and every older loader) is unchanged: the planning method the
    # plan lint holds a plan to (checks/plan_method.py). No line names a method, so the check is off by default.
    # `breaker_revisions` is the method's circuit breaker (plans_install.py): 0, the default, is none; above 0, with
    # the method named, a new plan of the run whose revision is past it is refused at install.
    # `wip_limit` is read by next_packet.py alone: 0 holds no packet.
    'method': Opt({'name': Opt(SCALAR, ''), 'packets_max': Opt(SIZE, 2), 'lines_max': Opt(SIZE, 400),
                   'pitch_fields': Opt(List(PITCH_FIELD), DEFAULT_PITCH_FIELDS), 'applies_from': Opt(DAY, ''),
                   'breaker_revisions': Opt(SIZE, 0), 'wip_limit': Opt(SIZE, 0)}, {}),
    'admission': Opt({'policy': Opt(POLICY_PATH, ''), 'gate_cache': Opt('abspath-or-empty', '')}, {}),
    'records': {'project_metadata_type': STR, 'agent_review_type': STR, 'review_execution_type': STR,
                'plan_approval_type': STR, 'activation_type': STR, 'delivery_type': STR,
                'admission_file': REL, 'packet_file': REL, 'plan_approval_file': REL, 'delivery_file': REL,
                'agent_review_file': STR, 'review_execution_file': STR, 'review_trailer': STR,
                'signature_domain': Opt(DOMAIN, ''), 'packet_type': Opt(STR, ''),
                'metadata_trailer': Opt(TRAILER, '')},
    'checks': {'required': List(STR), 'admission_context': STR, 'admission_result': STR, 'workflow': REL,
               'red_job_prefix': STR, 'real_failure': REGEX, 'infrastructure': REGEX,
               'repair_env': VARIABLE_NAME, 'repair_note': REL,
               'commit_policy': Opt(REL_OR_EMPTY, ''), 'branch_pattern': Opt(REGEX, ''),
               'budgets': Opt(REL_OR_EMPTY, ''), 'budget_prefix': Opt(STR, ''), 'change_kinds': Opt(STR, ''),
               'label_kinds': Opt(LABEL_KINDS, DEFAULT_LABEL_KINDS), 'plain_names': Opt(PLAIN_NAMES, 'on'),
               'bare_code_limit': Opt(BARE_LIMIT, 0), 'not_codes': Opt(NOT_CODES, ''),
               'admission_bot_logins': Opt(List(LOGIN), ()), 'size_budget': Opt(SIZE, 0),
               'size_budget_kinds': Opt(KIND_SIZES, {}),
               'size_moved_tests': Opt(List(GLOB), ())},
    'services': {'publisher': STR},  # empty means none
    'paths': {'links': ABS, 'work': ABS, 'scratch': ABS, 'tools': ABS, 'keys': Opt('abspath-or-empty', '')},
    'gates': List(GATE),
    'commands': {'commit': COMMAND, 'merge': COMMAND, 'push': COMMAND, 'release': COMMAND,
                 'release_dry_run': COMMAND, 'free_disk': COMMAND, 'records_env': VARIABLE_NAME,
                 'push_env': STRINGS},
    'review': {'default_agent': SCALAR, 'plan_reviewers': List(SCALAR),
               'signers': Opt(List(SCALAR), ('factory-signer',)), 'review_model': STR,
               'agent_model': STR, 'thinking': STR, 'review_timeout': INT, 'rebase_timeout': INT, 'rebase_agent': SCALAR,
               'intro': STR, 'bot_reviewer': STR, 'bot_intro': STR, 'rules': STR, 'bar': STR, 'hunt': STR,
               'report': STR, 'rebase': STR},
    'source': {'modules': List(REL), 'worktree': ABS, 'packet_ids': Opt(ARGV, ()), 'load_packet': Opt(ARGV, ()),
               'check_approval': Opt(ARGV, ())},
    'docs': {'columns': INT, 'citation': REGEX, 'pr_number': REGEX, 'base_name': STR,
             'evidence_check': Opt(BOOL, False)},
    'app': {'name': STR, 'url': STR, 'record_type': STR, 'install_text': STR},
}


class Bad(Exception):
    """One or more keys of a profile are wrong; str() names each."""

    def __init__(self, *lines):
        super().__init__(*lines)
        self.lines = lines

    def __str__(self):
        return '\n'.join(self.lines)


def _kind(value):
    return {dict: 'a table', list: 'a list', str: 'a string', bool: 'a boolean', int: 'an integer'}.get(
        type(value), type(value).__name__)


def _expand(value):
    return os.path.expanduser(value) if value == '~' or value.startswith('~/') else value


def _relative(value):
    """A non-empty path of non-empty parts, none of them . or .. and none holding a control character."""
    parts = value.split('/')
    return bool(value) and not any(part in ('', '.', '..') or re.search(r'[\x00-\x1f\x7f]', part) for part in parts)


def safe_branch(name):
    """git check-ref-format's rules for a branch, plus no leading dash (it would read as an option)."""
    return (isinstance(name, str) and bool(name) and not name.startswith(('-', '.'))
            and not name.endswith(('/', '.', '.lock')) and name != '@' and '..' not in name and '//' not in name
            and '@{' not in name and not BAD_IN_BRANCH.search(name))


def safe_trusted_path(value):
    """A path gates.py may copy from a commit: relative, plain parts, never `.git`, never a glob or pathspec
    magic, never an option. Whatever is not listed here is refused, not escaped."""
    return (isinstance(value, str) and _relative(value) and not value.startswith('-')
            and not any(part.lower() == '.git' or part.startswith(':') or re.search(r'[*?\[\]\\]', part)
                        for part in value.split('/')))


def _check_size(value, key):
    if isinstance(value, bool) or not isinstance(value, int):
        raise Bad('%s: expected an integer, got %s' % (key, _kind(value)))
    if not 0 <= value <= MAX_BUDGET:
        raise Bad('%s: expected 0 (no budget) or a positive integer of at most %d' % (key, MAX_BUDGET))
    return value


def _check(value, kind, key):
    """Return the checked scalar (a path with ~ expanded); raise Bad naming the key."""
    def fail(expected):
        raise Bad('%s: expected %s, got %s' % (key, expected, _kind(value)))

    if kind == SIZE:
        return _check_size(value, key)
    if kind == INT:
        if isinstance(value, bool) or not isinstance(value, int):
            fail('an integer')
        return value
    if kind == RELEASE_AGE:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
            fail('an integer from 1 to 365')
        return value
    if kind == BARE_LIMIT:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_BARE_CODE_LIMIT:
            fail('an integer from 0 to %d' % MAX_BARE_CODE_LIMIT)
        return value
    if kind in (QUEUE_DEPTH, QUEUE_TIMEOUT, DISPATCH_STALL, DISPATCH_RETRIES, DISPATCH_WAIT):
        low = 0 if kind == QUEUE_DEPTH else 1
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= MAX_BUDGET:
            fail('an integer from %d to %d' % (low, MAX_BUDGET))
        return value
    if kind == LOG_MAX:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_LOG_BYTES:
            fail('a positive integer of at most %d' % MAX_LOG_BYTES)
        return value
    if kind == BOOL:
        if not isinstance(value, bool):
            fail('a boolean')
        return value
    if kind == RELEASE_AUTO and not (isinstance(value, str) and RELEASE_AUTO_FORM.fullmatch(value)):
        fail('off, on-merge, daily, plan or batch(N) with N from 1 to 99')
    if not isinstance(value, str):
        fail('a string')
    if kind == PLAIN_NAMES and value not in ('on', 'off'):
        fail('on or off')
    if kind == DELIVERIES and value not in ('work', 'store'):
        fail('work or store')
    if kind == LABEL_KINDS and not value.strip():
        fail('kind words, or no line at all (an empty value is refused: delete the line to take the default, '
             'or set plain_names = "off" in [checks] to turn the plain-name checks off)')
    if kind == NOT_CODES:
        for word in value.split():
            if not WORD_TOKEN.fullmatch(word):
                fail('word tokens of letters, digits, dot, underscore and hyphen (not %r)' % word)
            if WORK_CODE.fullmatch(word):
                fail('words that are not work codes (%r is shaped as a plan, requirement or ledger id)' % word)
    if kind == SCHEMA_TAG and value != SCHEMA_TAG:
        fail('the schema tag %s' % SCHEMA_TAG)
    if kind in (ABS, 'abspath-or-empty'):
        expanded = _expand(value)
        if kind == 'abspath-or-empty' and expanded == '':
            return ''
        if not expanded.startswith('/') or not _relative(expanded[1:]):
            fail('an absolute path (a leading ~ is expanded)')
        return expanded
    if kind == REL_OR_EMPTY and value and not _relative(value):
        fail('a relative path inside its root, or empty')
    if kind == REL and not _relative(value):
        fail('a relative path inside its root')
    if kind == FILE and value and not _relative(value):
        fail('a file name under paths.work')
    if kind == SUB and not (value.startswith('/') and _relative(value[1:])):
        fail('a path under the root, written with a leading slash')
    if kind == SCALAR and not NAME.fullmatch(value):
        fail('a name of letters, digits, dot, underscore or hyphen')
    if kind == SLUG and not (re.fullmatch(r'[^/]+/[^/]+', value) and '..' not in value
                             and OWNER.fullmatch(value.split('/')[0]) and NAME.fullmatch(value.split('/')[1])):
        fail('a slug owner/name')
    if kind == BRANCH and not safe_branch(value):
        fail('a branch name')
    if kind == REMOTE_NAME and not REMOTE.fullmatch(value):
        fail('a remote name')
    if kind == VARIABLE_NAME and not VARIABLE.fullmatch(value):
        fail('a variable name')
    if kind == REGEX:
        try:
            re.compile(value)
        except re.error as error:
            raise Bad('%s: not a regular expression: %s' % (key, error)) from None
    if kind == OUTPUT_FORM and value != '' and not OUTPUT.fullmatch(value):
        fail('full, quiet, tail:N or head:N')
    if kind == PHASE and value not in PHASES:
        fail(', '.join(PHASES[:-1]) + ' or ' + PHASES[-1])
    if kind == EACH and value != 'commit':
        fail('commit')
    if kind == TRUSTED_FROM and value not in ('',) + TRUSTED_ORIGINS:
        fail(' or '.join(TRUSTED_ORIGINS))
    if kind == DOMAIN and value and not NAME.fullmatch(value):
        fail('empty, or a name of letters, digits, dot, underscore or hyphen')
    if kind == TRAILER and value and not TRAILER_FORM.fullmatch(value):
        fail('empty, or a trailer name of letters, digits and hyphens')
    if kind == LOGIN and not LOGIN_FORM.fullmatch(value):
        fail('a GitHub login (letters, digits, hyphens; a [bot] suffix)')
    if kind == MODULE and not MODULE_FORM.fullmatch(value):
        fail('a module name: identifiers joined by dots')
    if kind == POLICY_PATH and value and not safe_trusted_path(value):
        fail('empty, or a relative path of plain names (no .., no .git, no glob or leading dash)')
    if kind == GLOB and not (_relative(value) and not value.startswith('-')):
        fail('a relative path pattern inside the repository (no .., no leading dash)')
    if kind == HEADING and not HEADING_FORM.fullmatch(value):
        fail('a markdown heading line: one to six # signs, a space, then text with no edge space')
    if kind == LINE_PREFIX and not (value and value == value.strip() and '\n' not in value and '\r' not in value):
        fail('a non-blank single line with no space at either edge')
    if kind == TRUSTED_PATH and not safe_trusted_path(value):
        fail('a relative path of plain names (no .., no .git, no glob or leading dash)')
    if kind == PITCH_FIELD and not PITCH_FIELD_FORM.fullmatch(value):
        fail('a name with a capital first, then letters, single spaces and hyphens (no pattern character)')
    if kind == DAY and value:
        try:
            ok = DAY_FORM.fullmatch(value) and datetime.date.fromisoformat(value)
        except ValueError:  # a day the calendar lacks, as 2026-02-30
            ok = False
        if not ok:
            fail('empty, or a date YYYY-MM-DD')
    return value


def _variables(node, where):
    if not isinstance(node, dict):
        raise Bad('%s: expected a table of variables, got %s' % (where, _kind(node)))
    for key, value in node.items():
        if not VARIABLE.fullmatch(key):
            raise Bad("%s: %r is not a variable name" % (where, key))
        if not isinstance(value, str):
            raise Bad('%s.%s: expected a string, got %s' % (where, key, _kind(value)))
    return dict(node)


def _kind_sizes(node, where):
    """A table of branch prefix -> added-line limit: each prefix a lower-case slug, each limit 1 to MAX_BUDGET."""
    if not isinstance(node, dict):
        raise Bad('%s: expected a table of branch prefixes, got %s' % (where, _kind(node)))
    for key, value in node.items():
        if not KIND_KEY.fullmatch(key):
            raise Bad('%s: %r is not a branch prefix (lower-case letters, digits, hyphens)' % (where, key))
        if _check_size(value, '%s.%s' % (where, key)) == 0:
            raise Bad('%s.%s: expected a positive integer of at most %d' % (where, key, MAX_BUDGET))
    return dict(node)


def _argv(node, where):
    """A source command: empty, or strings whose first is a relative path of the REL kind ending .py."""
    if not isinstance(node, list):
        raise Bad('%s: expected a list, got %s' % (where, _kind(node)))
    items = tuple(_check(item, STR, '%s[%d]' % (where, i)) for i, item in enumerate(node))
    for i, item in enumerate(items):
        if '\x00' in item:
            raise Bad('%s[%d]: an argument cannot hold a NUL character' % (where, i))
    if items and not (_relative(items[0]) and items[0].endswith('.py')):
        raise Bad('%s[0]: expected a relative path inside the source checkout, ending .py' % where)
    return items


def validate(node, spec, where=''):
    """Return the validated copy of node (lists become tuples); raise Bad naming every key that is wrong."""
    if isinstance(spec, Opt):
        return validate(node, spec.spec, where)
    if isinstance(spec, List):
        if not isinstance(node, list):
            raise Bad('%s: expected a list, got %s' % (where, _kind(node)))
        return tuple(validate(item, spec.item, '%s[%d]' % (where, i)) for i, item in enumerate(node))
    if isinstance(spec, MayBeEmpty):
        return {} if node == {} else validate(node, spec.spec, where)
    if spec == STRINGS:
        return _variables(node, where)
    if spec == KIND_SIZES:
        return _kind_sizes(node, where)
    if spec == ARGV:
        return _argv(node, where)
    if isinstance(spec, str):
        return _check(node, spec, where)
    if not isinstance(node, dict):
        raise Bad('%s: expected a table, got %s' % (where, _kind(node)))
    errors, out, wrong = [], {}, set()
    for key, value in node.items():
        dotted = '%s.%s' % (where, key) if where else key
        if key not in spec:
            errors.append("unknown key '%s'" % dotted)
            wrong.add(key)
            continue
        try:
            out[key] = validate(value, spec[key], dotted)
        except Bad as error:
            errors += error.lines
            wrong.add(key)
    for key, sub in spec.items():
        if key not in node:
            if isinstance(sub, Opt) and isinstance(sub.spec, dict):
                out[key] = validate({}, sub.spec, '%s.%s' % (where, key) if where else key)  # an optional table
            elif isinstance(sub, Opt):
                out[key] = dict(sub.default) if isinstance(sub.default, dict) else sub.default
            else:
                errors.append("missing key '%s'" % ('%s.%s' % (where, key) if where else key))
    if not errors and where == '' and 'source' in out:
        errors += _all_or_none(out['source'])
    if not errors and where == '' and 'gates' in out:
        errors += _gate_rules(out['gates'])
    if not errors and where == '' and 'adr' in out and 'gates' in out:
        errors += _adr_rule(out)
    if not errors and where == '' and 'icm' in out:
        errors += _icm_rules(out['icm'])
    if not errors and where == '' and 'admission' in out:
        errors += _admission_rules(out, node)
    if not errors and where == '' and 'release' in out:
        errors += _release_rules(out)
    if not errors and where == '' and 'review' in out:
        errors += _signer_rules(out['review'])
    if errors:
        raise Bad(*errors)
    return out


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip('/') + '/')


def _release_rules(out):
    """The live checkout is a folder of its own: never the evidence folder or the release worktree, nor inside one."""
    live = out['release']['live_checkout']
    errors = []
    for name, folder in (('evidence root', out['evidence']['root']),
                         ('release worktree', out['repository']['release_worktree'])):
        if live and _inside(os.path.normpath(live), os.path.normpath(folder)):
            errors.append('release.live_checkout: %s is the %s or inside it' % (live, name))
    return errors


COMMAND_KEYS = ('packet_ids', 'load_packet', 'check_approval')


def _all_or_none(source):
    """The three work-model commands are set together or not at all: a half-set profile is refused."""
    if 0 < sum(1 for key in COMMAND_KEYS if source[key]) < len(COMMAND_KEYS):
        return ['source.packet_ids, source.load_packet and source.check_approval: set all three or none']
    return []


# The icm keys that ride on the full table: set without `entry`, `stage_globs` and `headings`, a profile is refused.
ICM_EXTRAS = ('entry_max_lines', 'pointers', 'title_globs', 'stage_lines', 'step_max_bytes', 'numbered', 'check_globs')


def _icm_rules(icm):
    """The three icm keys are set together or not at all; an absent or empty table is valid here (a gate refuses it)."""
    if 0 < sum(1 for key in ('entry', 'stage_globs', 'headings') if icm[key]) < 3:
        return ['icm.entry, icm.stage_globs and icm.headings: set all three or none']
    for key in ICM_EXTRAS:
        if icm[key] and not (icm['entry'] and icm['stage_globs'] and icm['headings']):
            return ['icm.%s: set icm.entry, icm.stage_globs and icm.headings too' % key]
    if icm['skill_dir'] and not icm['skill_dir'].startswith('.'):  # a dot-folder is skipped by the link walk
        return ['icm.skill_dir: expected a folder whose first name starts with a dot, such as .agents/skills']
    return []


def _signer_rules(review):
    """A signer is never also a plan reviewer: the two roles stay in different agents (three sessions sign)."""
    both = sorted(set(review['signers']) & set(review['plan_reviewers']))
    if both:
        return ['review.signers, review.plan_reviewers: %s named in both' % ', '.join(map(str, both))]
    return []


def _gate_rules(gates):
    """A job names a CI job, so only a ci gate has one; a per-commit gate needs commits: it runs where a range of
    them exists (pre-push, precheck, ci), not while a message or a first commit is being made."""
    errors = []
    for index, item in enumerate(gates):
        where = 'gates[%d]' % index
        if item['job'] and item['phase'] != 'ci':
            errors.append('%s.job: only a gate of phase ci has a job' % where)
        if item['each'] and item['phase'] in ('pre-commit', 'commit-msg'):
            errors.append('%s.each: a per-commit gate runs in pre-push, precheck or ci, not %s' % (where, item['phase']))
        if bool(item['trusted']) != bool(item['trusted_from']):
            errors.append('%s.trusted, %s.trusted_from: set both (the paths, and base or tip) or neither' % (where, where))
    return errors


def _adr_rule(out):
    """A profile that names an ADR folder runs the ADR gate: one gate is blocking, of phase pre-push or ci, with no
    when_paths and no each, and holds one of the two constants word for word: its argv, its trusted paths and their
    origin (none for the installed gate). Exact lists leave no room for `true`, --write-log, --head or --base HEAD."""
    if not out['adr']['dir']:
        return []
    known = [(gate['argv'], gate.get('trusted', ()), gate.get('trusted_from', ''))
             for gate in (ADR_GATE_REPOSITORY, ADR_GATE_INSTALLED)]
    for gate in out['gates']:
        if (gate['blocking'] and gate['phase'] in ('pre-push', 'ci') and not gate['when_paths'] and not gate['each']
                and (gate['argv'], gate['trusted'], gate['trusted_from']) in known):
            return []
    return ['adr.dir: set, but no gate is the ADR gate: add a blocking gate of phase pre-push or ci, with no when_paths '
            "and no each, whose argv, trusted and trusted_from are ADR_GATE_REPOSITORY's or ADR_GATE_INSTALLED's "
            '(pipeline/profile.py), word for word']


def shadow_context(live):
    """The shadow publisher's status context, derived from the live one; a shadow equal to the live context could
    admit a merge, so that is refused (a Bad)."""
    derived = live + SHADOW_SUFFIX
    if derived == live:
        raise Bad('checks.admission_context: the shadow context %r equals the live one' % derived)
    return derived


def _admission_rules(out, node):
    """What a project that uses admission must also hold; `node` is the file as read, so a key that is set and empty
    can be told from one that is left out."""
    errors = []
    checks = out['checks']
    logins = node.get('checks', {}).get('admission_bot_logins') if isinstance(node.get('checks'), dict) else None
    if logins is not None and not logins:
        errors.append('checks.admission_bot_logins: set but empty: name at least one login, or leave the key out')
    if not out['admission']['policy']:
        return errors
    if not checks['required']:
        errors.append('checks.required: empty while admission.policy is set: admission needs the checks a merge waits for')
    try:
        shadow = shadow_context(checks['admission_context'])
    except Bad as error:
        errors += error.lines
    else:
        for name in ('admission_context', 'admission_result'):
            if shadow == checks[name]:
                errors.append('checks.%s: equals the derived shadow context %r' % (name, shadow))
        if shadow in checks['required']:
            errors.append('checks.required: lists the derived shadow context %r, which a shadow could then admit' % shadow)
    return errors


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    return tuple(value) if isinstance(value, list) else value


# ---- git and the home ---------------------------------------------------------------------------

def git(*args, cwd=None, input=None, timeout=None):
    """Run git without the caller's GIT_DIR-family redirects (they would send every call elsewhere); `input` is stdin; `timeout` bounds the run (subprocess.TimeoutExpired)."""
    env = {key: value for key, value in os.environ.items() if key not in GIT_REDIRECTS}
    env['GIT_TERMINAL_PROMPT'] = '0'
    env['GIT_NO_REPLACE_OBJECTS'] = '1'  # a replace ref in the repository must not change what a commit holds
    return subprocess.run(['git'] + (['-C', cwd] if cwd else []) + list(args), capture_output=True, env=env, input=input,
                          timeout=timeout)


def last_line(text):
    """git's first fatal line (the specific one), else its last line; bounded so a message stays readable."""
    lines = [line for line in text.decode('utf-8', 'replace').strip().splitlines() if line.startswith('fatal')]
    return (lines or text.decode('utf-8', 'replace').strip().splitlines() or [''])[0][:300]


def under(path, root):
    return path == root or path.startswith(root + os.sep)


def common_dir(worktree, timeout=None):
    """The absolute git common dir of a worktree, or a refusal when it is not in a repository."""
    if not os.path.isdir(worktree):
        raise Refusal('%s is not a git worktree: not a directory' % worktree)
    result = git('rev-parse', '--path-format=absolute', '--git-common-dir', cwd=worktree, timeout=timeout)
    if result.returncode:
        raise Refusal('%s is not a git worktree: %s' % (worktree, last_line(result.stderr)))
    return os.path.realpath(result.stdout.decode().strip())


def project_root(common):
    """The plain checkout's root (the folder holding .git) or the bare repository itself, and which."""
    if os.path.basename(common) == '.git':
        return os.path.dirname(common), 'plain'
    return common, 'bare'


def project_name(root):
    return os.path.basename(root).removesuffix('.git')


NO_HOME = ('no home: neither a worktree nor FACTORY_HOME names a project; run install.sh --project DIR or '
            'pass --worktree')


def home_path(worktree=None, home=None):
    """The home's path: FACTORY_HOME or --home, else <project root>/.factory of the worktree's repository; a path
    holding whitespace or ':' is refused, and so is a home given with a worktree when it is another repository's
    (placed_home)."""
    return placed_home(worktree, home)[0]


def checked_home(home):
    """The home's path as the scripts need it: neither whitespace nor ':' in it, as they pass it as one word and
    put its venv on PATH, where a colon separates entries."""
    bad = sorted(set(BAD_IN_HOME.findall(home)))
    if bad:
        raise Refusal("home %s holds %s: a home path holds neither whitespace nor ':' (the scripts pass it as one "
                      "word and put its venv on PATH); move the project, or set FACTORY_HOME to a path without either"
                      % (home, ' '.join(repr(character) for character in bad)))
    return home


def home_of_another_repository(home, common):
    """Refuse a home that is another repository's. The working folder's own default home is not looked at again
    (every helper a script runs is told that home by FACTORY_HOME); any other home's repository is the one its
    parent folder is (a bare repository, or a plain checkout's root). A home beside no repository is anyone's, as it
    always was: its project cannot be known."""
    root = project_root(common)[0]
    if home == os.path.join(root, HOME_NAME):
        return
    try:
        own = common_dir(os.path.dirname(home))
    except Refusal:
        return
    if own != common:
        raise WrongProject("home %s belongs to the repository %s, not to the working folder's (%s): unset "
                           "FACTORY_HOME, or point it at %s" % (home, project_root(own)[0], root,
                                                                os.path.join(root, HOME_NAME)))


def placed_home(worktree, home):
    """(home, common dir): the home FACTORY_HOME or --home names, else <project root>/.factory of the worktree's
    repository, and the worktree's common dir when one is given (None for a service)."""
    given = home or os.environ.get('FACTORY_HOME') or ''
    common = common_dir(worktree) if worktree else None
    if given:
        home = checked_home(os.path.realpath(_expand(given)))
        if common:
            home_of_another_repository(home, common)
    elif common:
        home = checked_home(os.path.join(project_root(common)[0], HOME_NAME))
    else:
        raise Refusal(NO_HOME)
    return home, common


def locate(worktree=None, home=None):
    """Where the home is and the repository it belongs to: (home, common dir, project root, layout)."""
    home, common = placed_home(worktree, home)
    if not common:  # a service: the home sits beside its repository's common dir
        try:
            common = common_dir(os.path.dirname(home))
        except Refusal:
            common = None
        if common is None or project_root(common)[0] != os.path.dirname(home):
            raise Refusal('home %s is not beside a git repository: pass --worktree' % home) from None
    root, layout = project_root(common)
    return home, common, root, layout


def worktrees(common):
    """The paths of every worktree of the repository (the bare repository itself is not one)."""
    result = git('worktree', 'list', '--porcelain', cwd=common)
    if result.returncode:
        raise Refusal('cannot list the worktrees of %s: %s' % (common, last_line(result.stderr)))
    paths = []
    for block in result.stdout.decode().split('\n\n'):
        lines = block.splitlines()
        if lines and lines[0].startswith('worktree ') and 'bare' not in lines:
            paths.append(os.path.realpath(lines[0][len('worktree '):]))
    return paths


def check_home(home, worktree_paths, root, layout):
    """The home exists, is untracked and is ignored; one with a tracked file, or one git would show, is refused.

    In a plain checkout the home sits in the main worktree (the checkout root), so git must ignore it there. In a
    bare repository it must be inside no worktree at all and ignore itself; a linked worktree is where `git add -A`
    runs and where agents work.
    """
    if os.path.lexists(home) and not os.path.isdir(home):
        raise Refusal('home %s is not a folder' % home)
    if not os.path.isdir(home):
        raise Refusal('no home %s: run install.sh --project PROJECT' % home)
    main = root if layout == 'plain' else None
    inside = [path for path in worktree_paths if under(home, path)]
    for path in inside:
        if path != main:
            raise Refusal('home %s is inside the worktree %s: move it out of every worktree (FACTORY_HOME)'
                          % (home, path))
    tracked = []
    for path in inside:
        relative = os.path.relpath(home, path)
        listed = git('ls-files', '-z', '--', relative, cwd=path)  # names paths from the worktree root
        tracked += [name for name in listed.stdout.decode().split('\0') if name] if listed.returncode == 0 else []
        if git('check-ignore', '-q', '--', relative + '/x', cwd=path).returncode != 0:
            raise Refusal('home %s is not ignored by the worktree %s: write a .gitignore holding * in the home'
                          % (home, path))
    if tracked:
        raise Refusal('home %s has tracked files (%s): a branch tracks the home; git rm --cached them and keep it '
                      'untracked' % (home, ', '.join(sorted(tracked))[:200]))
    star = os.path.join(home, '.gitignore')
    try:
        with open(star, encoding='utf-8') as handle:
            holds = any(line.strip() == '*' for line in handle)
    except OSError:
        holds = False
    if not holds and not inside:
        raise Refusal('home %s has no .gitignore holding *: write one (install.sh --project does)' % home)


def keys_folder(setting, home, worktree_paths):
    """paths.keys when set (outside every worktree), else <home>/keys; a folder that exists must be mode 0700."""
    keys = setting or os.path.join(home, 'keys')
    for path in (worktree_paths if setting else []):  # a custom folder must be outside every worktree; the
        if under(keys, path):                                                         # default one is the home's own
            raise Refusal('paths.keys %s is inside the worktree %s: name a folder outside every worktree '
                          '(empty means <home>/keys)' % (keys, path))
    if os.path.lexists(keys):
        if not os.path.isdir(keys):
            raise Refusal('keys folder %s is not a folder' % keys)
        mode = stat.S_IMODE(os.stat(keys).st_mode)
        if mode != 0o700:
            raise Refusal('keys folder %s has mode %04o: chmod 700 it (the keys are for the owner alone)'
                          % (keys, mode))
    return keys


# ---- source.toml, the fetch and the blob ---------------------------------------------------------

FETCH_WAITS = (5, 20)  # seconds before the second and the third try of a fetch that failed on a network fault
FETCH_FAULTS = ('Could not resolve host', 'Temporary failure in name resolution', 'Connection timed out',
                'Operation timed out', 'Connection reset by peer', 'Network is unreachable', 'Failed to connect to')
FETCH_DENIED = ('Permission denied', 'Authentication failed', 'Host key verification failed', 'Repository not found',
                'does not appear to be a git repository', 'could not read Username')  # a denial wins: never retried

def read_source(home):
    """(ref, path) from <home>/source.toml; the ref is a 40-hex commit id or refs/remotes/<remote>/<branch>."""
    path = os.path.join(home, SOURCE)
    if not os.path.isfile(path):
        raise Refusal('%s has no %s: write one with ref = refs/remotes/<remote>/<branch> '
                      '(install.sh --project DIR --profile-ref REF)' % (home, SOURCE))
    try:
        with open(path, 'rb') as handle:
            data = tomllib.load(handle)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as error:
        raise Refusal('%s is not valid TOML: %s' % (path, error)) from None
    for key in data:
        if key not in ('ref', 'path'):
            raise Refusal('%s: unknown key %r (ref and path only)' % (path, key))
    if 'ref' not in data:
        raise Refusal("%s: missing key 'ref'" % path)
    for key in ('ref', 'path'):
        if key in data and not isinstance(data[key], str):
            raise Refusal('%s: %s: expected a string, got %s' % (path, key, _kind(data[key])))
    ref = data['ref']
    if not (COMMIT_ID.fullmatch(ref) or (REMOTE_REF.fullmatch(ref) and REMOTE.fullmatch(ref.split('/')[2])
                                         and safe_branch(ref.split('/', 3)[3]))):
        raise Refusal("%s: ref %r is refused: use a 40-hex commit id or refs/remotes/<remote>/<branch>"
                      % (path, ref))
    profile_path = data.get('path', DEFAULT_PATH)
    if not (SOURCE_PATH.fullmatch(profile_path) and _relative(profile_path)):
        raise Refusal('%s: path %r is refused: use a relative path inside the repository (%s by default)'
                      % (path, profile_path, DEFAULT_PATH))
    return ref, profile_path


def resolve_commit(common, ref):
    """Fetch a branch ref every time, then resolve it; a commit id is pinned and is not fetched. A failed fetch whose
    stderr holds a network fault text (FETCH_FAULTS) is tried again, three tries at most, waiting FETCH_WAITS between
    them; the third raises NetworkGaveUp. A fetch that loses the ref lock race (cannot lock ref, but expected, no denial
    text) is fetched once more at once, on top of the three tries. A denial text, or no fault text, is today's Refusal,
    word for word."""
    remote = branch = ''
    if not COMMIT_ID.fullmatch(ref):
        remote, branch = ref.split('/')[2], ref.split('/', 3)[3]
        raced = False
        for tries in (1, 2, 3):
            fetched = git('fetch', '-q', remote, branch, cwd=common)
            if not fetched.returncode:
                break
            text = fetched.stderr.decode('utf-8', 'replace')
            if not raced and 'cannot lock ref' in text and 'but expected' in text \
                    and not any(d in text for d in FETCH_DENIED):
                raced, fetched = True, git('fetch', '-q', remote, branch, cwd=common)
                if not fetched.returncode:
                    break
                text = fetched.stderr.decode('utf-8', 'replace')
            fault = next((line for line in text.splitlines() if any(f in line for f in FETCH_FAULTS)), '')
            if fault and not any(d in text for d in FETCH_DENIED):
                if tries > len(FETCH_WAITS):
                    raise NetworkGaveUp('fetch of %s from %s failed in %s after %d tries on a network fault (%s): %s; '
                                         'the profile was not read from the old ref; rerun the command'
                                         % (ref, remote, common, tries, fault, last_line(fetched.stderr)))
                time.sleep(FETCH_WAITS[tries - 1])
                continue
            raise Refusal('fetch of %s from %s failed in %s: %s; the profile was not read from the old ref'
                          % (ref, remote, common, last_line(fetched.stderr)))
    resolved = git('rev-parse', '--verify', ref + '^{commit}', cwd=common)
    if resolved.returncode or not COMMIT_ID.fullmatch(resolved.stdout.decode().strip()):
        raise Refusal('ref %s does not resolve to a commit in %s (remote %s)' % (ref, common, remote or 'none'))
    return resolved.stdout.decode().strip(), remote, branch


def read_blob(common, commit, path, project, timeout=None):
    """The bytes of the regular file at path in commit; no file, or not a regular file, is refusal (c)."""
    fix = "add one through the project's own review (profile.py template prints a starting file)"
    entry = git('ls-tree', '-l', '-z', commit, '--', path, cwd=common, timeout=timeout)
    if entry.returncode:
        raise Refusal('cannot read %s at %s in %s: %s' % (path, commit, common, last_line(entry.stderr)))
    fields = entry.stdout.split(b'\0')[0].split(b'\t')[0].split()
    if not fields:
        raise Refusal('%s has no %s at %s; %s' % (project, path, commit, fix))
    mode, kind, _sha, size = (field.decode() for field in fields)
    if kind != 'blob' or mode not in ('100644', '100755'):
        raise Refusal('%s has no regular file %s at %s (a %s); %s'
                      % (project, path, commit, 'symlink' if mode == '120000' else kind, fix))
    if int(size) > MAX_PROFILE_BYTES:
        raise Refusal('%s at %s is %s bytes, over the %d byte bound' % (path, commit, size, MAX_PROFILE_BYTES))
    blob = git('cat-file', 'blob', '%s:%s' % (commit, path), cwd=common, timeout=timeout)
    if blob.returncode:
        raise Refusal('cannot read %s at %s in %s: %s' % (path, commit, common, last_line(blob.stderr)))
    return blob.stdout


def parse(blob, path, where):
    try:
        return tomllib.loads(blob.decode('utf-8'))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise Refusal('%s at %s is not valid TOML: %s' % (path, where, error)) from None


def validate_profile(data, path, where):
    try:
        return validate(data, SCHEMA)
    except Bad as error:
        raise Refusal('%s at %s:\n  %s' % (path, where, '\n  '.join(error.lines))) from None


def load_at(worktree, commit):
    """(values, sha256) of the profile at the commit named by its 40-hex id, home-less: the hooks' and CI's read.

    The same blob reader and schema as load(), with no home, no source.toml and no fetch: the caller names the
    integration tip (or the pull request's base) and that commit's `factory.toml` is the profile, never a file of
    the worktree. A commit that is not in the repository, a missing or invalid profile, is a refusal.
    """
    if not (isinstance(commit, str) and COMMIT_ID.fullmatch(commit)):
        raise Refusal('%r is not a 40-hex commit id' % (commit,))
    common = common_dir(worktree)
    resolved = git('rev-parse', '--verify', '--quiet', commit + '^{commit}', cwd=common)
    if resolved.returncode or resolved.stdout.decode().strip() != commit:
        raise Refusal('commit %s is not in %s: fetch it (a shallow checkout needs the base)' % (commit, common))
    blob = read_blob(common, commit, DEFAULT_PATH, project_name(project_root(common)[0]))
    values = validate_profile(parse(blob, DEFAULT_PATH, commit), DEFAULT_PATH, commit)
    return values, hashlib.sha256(blob).hexdigest()


def load(worktree=None, home=None):
    """The project's profile from the reviewed commit: frozen, validated, with its commit id and sha256."""
    home, common, root, layout = locate(worktree, home)
    return read(home, common, root, layout)


def read(home, common, root, layout, worktree_paths=None):
    """The profile of a home that locate() has already placed: everything load() does after that.

    For a program that has made the loader's home checks already and holds the located home (runner/common.py):
    the home checks run again, then the source ref is resolved and the blob read from the common dir.
    """
    paths = worktree_paths if worktree_paths is not None else worktrees(common)
    check_home(home, paths, root, layout)
    ref, path = read_source(home)
    commit, remote, branch = resolve_commit(common, ref)
    blob = read_blob(common, commit, path, project_name(root))
    values = freeze(validate_profile(parse(blob, path, commit), path, commit))
    keys = keys_folder(values['paths']['keys'], home, paths)
    return Profile(home=home, common=common, root=root, layout=layout, ref=ref, remote=remote, branch=branch,
                   path=path, commit=commit, sha256=hashlib.sha256(blob).hexdigest(), keys=keys, values=values)


# ---- the commands -------------------------------------------------------------------------------

def thaw(value):
    """A frozen value as plain dicts and lists, for JSON."""
    if isinstance(value, (dict, MappingProxyType)):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(item) for item in value]
    return value


def run_json(profile):
    """The gates and commands as one JSON text, for pipeline/gates.py (lists of tables cannot be shell arrays)."""
    text = json.dumps({'gates': thaw(profile.values['gates']), 'commands': thaw(profile.values['commands']),
                       'python': thaw(profile.values['python'])}, sort_keys=True, separators=(',', ':'))
    if len(text.encode()) > MAX_RUN_JSON:
        raise Refusal('the profile\'s gates and commands hold %d bytes: more than the %d that FACTORY_RUN_JSON may '
                      'hold; shorten them' % (len(text.encode()), MAX_RUN_JSON))
    return text


def assignments(profile):
    """`eval`-able lines: the loader's facts first, then every scalar as FACTORY_<SECTION>_<KEY>."""
    def quote(value):
        if value is True or value is False:
            return 'true' if value else 'false'
        return str(value)

    def lines(spec, value, prefix):
        if isinstance(spec, Opt):
            spec = spec.spec
        if spec == ARGV:
            return ['%s=(%s)' % (prefix, ' '.join(shlex.quote(item) for item in value))]
        if isinstance(spec, List):
            if isinstance(spec.item, dict):
                return []  # lists of tables stay in Python
            return ['%s=(%s)' % (prefix, ' '.join(shlex.quote(quote(item)) for item in value))]
        if spec == STRINGS:
            return ['%s=(%s)' % (prefix, ' '.join(shlex.quote('%s=%s' % (key, item))
                                                  for key, item in value.items()))]
        if spec == KIND_SIZES:
            return ['%s=(%s)' % (prefix, ' '.join(shlex.quote('%s=%d' % item) for item in value.items()))]
        if isinstance(spec, MayBeEmpty):
            if not value:
                return ['%s_ARGV=()' % prefix]  # empty means the built-in
            spec = spec.spec
        if isinstance(spec, dict):
            return [line for key, item in value.items()
                    for line in lines(spec[key], item, '%s_%s' % (prefix, key.upper()))]
        return ['%s=%s' % (prefix, shlex.quote(quote(value)))]

    head = [('FACTORY_HOME', profile.home), ('FACTORY_COMMON_DIR', profile.common),
            ('FACTORY_PROJECT_ROOT', profile.root), ('FACTORY_PROFILE_REF', profile.ref),
            ('FACTORY_PROFILE_COMMIT', profile.commit), ('FACTORY_PROFILE_SHA256', profile.sha256),
            ('FACTORY_PROFILE_PATH', profile.path), ('FACTORY_PYTHON', sys.executable),
            ('FACTORY_RUN_JSON', run_json(profile))]
    body = [line for line in lines(SCHEMA, profile.values, 'FACTORY') if not line.startswith('FACTORY_PATHS_KEYS=')]
    body.append('FACTORY_PATHS_KEYS=%s' % shlex.quote(profile.keys))  # resolved, never empty
    live = profile.values['checks']['admission_context']  # the shadow publisher's context; empty when there is none
    body.append('FACTORY_CHECKS_ADMISSION_SHADOW_CONTEXT=%s' % shlex.quote(shadow_context(live) if live else ''))
    return ['%s=%s' % (name, shlex.quote(value)) for name, value in head] + body


def cmd_home(args):
    print(home_path(args.worktree, args.home))
    return 0


def cmd_env(args):
    print('\n'.join(assignments(load(args.worktree, args.home))))
    return 0


def cmd_check(args):
    if args.file:
        with open(args.file, 'rb') as handle:
            blob = handle.read()
        validate_profile(parse(blob, args.file, args.file), args.file, args.file)
        print('%s: valid %s profile, sha256 %s' % (args.file, SCHEMA_TAG, hashlib.sha256(blob).hexdigest()))
        return 0
    if args.home_only:
        home, common, root, layout = locate(args.worktree, args.home)
        worktree_paths = worktrees(common)
        check_home(home, worktree_paths, root, layout)
        ref, path = read_source(home)
        commit, remote, branch = resolve_commit(common, ref)
        keys = keys_folder('', home, worktree_paths)
    else:
        loaded = load(args.worktree, args.home)
        home, common, root, layout, ref, path = (loaded.home, loaded.common, loaded.root, loaded.layout,
                                                 loaded.ref, loaded.path)
        commit, remote, branch, keys = loaded.commit, loaded.remote, loaded.branch, loaded.keys
    print('home: %s' % home)
    print('layout: %s (%s), common dir %s' % (layout, 'checkout root ' + root if layout == 'plain' else root, common))
    print('source: %s (%s), path %s' % (ref, 'fetched from %s %s' % (remote, branch) if remote
                                        else 'pinned commit', path))
    print('commit: %s' % commit)
    if not args.home_only:
        print('%s: sha256 %s' % (loaded.path, loaded.sha256))
        print('evidence: root %s, tree %s, attempts %s, plans %s' % (
            loaded['evidence.root'], loaded['evidence.tree'], loaded['evidence.attempts'], loaded['evidence.plans']))
        print('paths: links %s, work %s, scratch %s, tools %s' % (
            loaded['paths.links'], loaded['paths.work'], loaded['paths.scratch'], loaded['paths.tools']))
    print('keys: %s (%s)' % (keys, 'mode %04o' % stat.S_IMODE(os.stat(keys).st_mode)
                             if os.path.isdir(keys) else 'missing'))
    return 0


def requirement_specs(text):
    """The requirement of each line of a pip requirements file (`name==1.0`), without its options (`--hash=...`) and
    comments, joined continuation lines included: what install.sh names when a package cannot be installed."""
    specs = []
    for line in text.replace('\\\n', ' ').splitlines():
        line = line.strip()
        if line and not line.startswith(('#', '-')):
            specs.append(re.split(r'\s+--|\s+#|\s*;', line)[0].strip())
    return specs


def cmd_python(args):
    loaded = load(args.worktree, args.home)
    table = loaded.values['python']
    path, sha, specs = table['requirements'], '-', []
    if path:
        blob = read_blob(loaded.common, loaded.commit, path, project_name(loaded.root))
        sha = hashlib.sha256(blob).hexdigest()
        specs = requirement_specs(blob.decode('utf-8', 'replace'))
        if args.requirements_to:
            temporary = args.requirements_to + '.new'
            with open(temporary, 'wb') as handle:
                handle.write(blob)
            os.replace(temporary, args.requirements_to)
    print('declared=%s' % ('yes' if path or table['imports'] else 'no'))
    print('sha256=%s' % sha)
    for spec in specs:
        print('requirement=%s' % spec)
    for name in table['imports']:
        print('import=%s' % name)
    return 0


def cmd_template(_args):
    with open(os.path.join(os.path.dirname(os.path.realpath(__file__)), FIXTURE), 'rb') as handle:
        sys.stdout.buffer.write(handle.read())
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='profile.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    sub = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')
    for name, text in (('home', 'print the home path'), ('env', 'print shell assignments for eval'),
                       ('python', 'print the [python] declaration'),
                       ('check', 'print the commit, the sha256 and the resolved paths'),
                       ('template', 'print the commented blank profile')):
        command = sub.add_parser(name, help=text, description=text, allow_abbrev=False)
        if name != 'template':
            command.add_argument('--worktree', help='the project worktree whose common dir finds the home')
            command.add_argument('--home', help='the home (overrides FACTORY_HOME)')
        if name == 'check':
            command.add_argument('--home-only', action='store_true', help='no profile is read')
            command.add_argument('--file', help='validate this profile file alone')
        if name == 'python':
            command.add_argument('--requirements-to', help="write the commit's requirements file here")
    args = parser.parse_args(argv)
    try:
        return {'home': cmd_home, 'env': cmd_env, 'check': cmd_check, 'python': cmd_python,
                 'template': cmd_template}[args.command](args)
    except NetworkGaveUp as error:
        print('profile: %s' % error, file=sys.stderr)
        return GAVE_UP
    except (Refusal, OSError) as error:
        print('profile: %s' % error, file=sys.stderr)
        return REFUSED


if __name__ == '__main__':
    sys.exit(main())
