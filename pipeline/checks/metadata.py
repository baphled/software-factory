#!/usr/bin/env python3
"""metadata.py: reject project run records committed to Git; a commit keeps only one neutral reference to them.

  metadata.py --ref-prefix P --attempts A [mode] [options]

Data (the profile's `evidence.ref_prefix`, `evidence.attempts`, `records.project_metadata_type` and
`evidence.required_reads`; the gate binds them): a reference is P + "/" + A + "/<attempt>/<record>.json", carried by
exactly one trailer line (`--trailer`, default Project-Metadata). --store NAME is how messages call the place records
live (default "the evidence store"); --mirror DIR is a local copy of P: a trailer must then name a readable JSON file in it.
--forbid-bdd also refuses Cucumber/Godog feature files, dependencies and workflow steps.

Modes (the first that applies):
  --receipt FILE                       validate an attempt receipt (needs --type)
  --prepare-message SRC --external-record FILE --output OUT   bind the validated record's reference into a message
  --message-file FILE                  one commit message alone
  --tree-root DIR                      a plain folder instead of Git state
  otherwise                            --changed --base B [--head H]: each blob touched by a commit of B..H and each
                                       message; --base B alone: every tree and message of B..H; --staged or no base: the
                                       index.  --external-record FILE adds a record check (needs --type, --required-reads).

Exits: 0 pass (PASS line, then a LIMIT line on stdout); 1 a record or a message breaks the policy (`FAIL:` lines on
stderr); 2 the check cannot run: a missing or empty option, an unreadable file, a git failure. Standard library and `git` only.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
from pathlib import PurePosixPath

# Indentation is `[^\S\n]*`, never `\s*`: a run of blank lines would make the latter quadratic.
CLAIM = re.compile(r'^[^\S\n]*(?:AI-Generated-By|Reviewed-By|AI-Agent|AI-Model|Co-authored-by)\s*:', re.I | re.M)
RECORD_PATH = re.compile(
    r'(^|/)(?:receipts?|qualifications?|evidence|reports?|agent-metadata|project-metadata|tasks?|plans?|handoffs?|'
    r'progress)(?:/|[._-])|(?:^|/)[^/]*(?:qualification|receipt|attestation|validation-evidence|review-result)[^/]*'
    r'\.(?:md|json|ya?ml|txt|log|zip|db|sqlite)$', re.I)
LEGACY_RECORD = re.compile(r'(^|/)(?:HANDOFF|PROGRESS|PLAN)\.md$', re.I)
GHERKIN = re.compile(rb'github\.com/(?:cucumber/|DATA-DOG/godog)', re.I)
WORKFLOW_BDD = re.compile(rb'(?:\bgodog\b|\bcucumber-js\b|make[ \t]+bdd(?:[-\s;]|$))', re.I)
VERSION_RECORD = re.compile(r'(?:acceptance-receipt|work-packet|qualification|project-metadata)')
CODE_SUFFIXES = {'.go', '.py', '.sh', '.js', '.ts', '.tsx', '.vue'}
TEXT_SUFFIXES = {'.md', '.txt', '.log'}
SEGMENT = r'[A-Za-z0-9][A-Za-z0-9._-]*'
DIGEST = re.compile(r'[0-9a-f]{64}')
ATTRIBUTION = ('agent', 'provider', 'model', 'harness', 'source')
REQUIRED = ('record_type', 'metadata_ref', 'dropbox_reads', 'docs_pack_manifest_sha256', 'attribution')
GITLINK = '160000'


class Cannot(Exception):
    """The check cannot run (exit 2): bad data, an unreadable file, a git failure."""


def git(*args):
    done = subprocess.run(['git', *args], capture_output=True, check=False)
    if done.returncode:
        raise Cannot('git %s: %s' % (args[0], done.stderr.decode('utf-8', 'replace').strip() or 'failed'))
    return done.stdout


def read_text(path):
    try:
        with open(path, encoding='utf-8') as handle:
            return handle.read()
    except (OSError, UnicodeError) as error:
        raise Cannot('%s: %s' % (path, error)) from None


def load_json(path):
    try:
        return json.loads(read_text(path))
    except (ValueError, RecursionError):
        raise Cannot('%s: not readable JSON' % path) from None


class Policy:
    """The rules for one project: its reference grammar, its trailer and what a blob may be."""

    def __init__(self, ref_prefix, attempts, trailer='Project-Metadata', store='the evidence store', mirror='',
                 forbid_bdd=False, record_type='', reads=()):
        attempts = attempts.strip('/')
        if not ref_prefix or not attempts or not trailer or ':/' not in ref_prefix:
            raise Cannot('--ref-prefix (scheme:/root), --attempts and --trailer must be given and not empty')
        self.prefix, self.store, self.type, self.reads, self.forbid_bdd = ref_prefix, store, record_type, set(reads), forbid_bdd
        self.root = '/' + ref_prefix.split(':/', 1)[1].strip('/') + '/'
        self.shape = '%s/%s/<attempt>/<record>.json' % (ref_prefix, attempts)
        self.reference = re.compile(re.escape('%s/%s/' % (ref_prefix, attempts)) + SEGMENT + '/' + SEGMENT + r'\.json')
        self.trailer = trailer
        self.trailer_line = re.compile('^' + re.escape(trailer) + ': (.+)$', re.M)
        self.in_text = re.compile(r'^[^\S\n]*' + re.escape(trailer) + r':\s*(\S+)\s*$', re.M)
        self.mirror = mirror
        if mirror and not os.path.isdir(mirror):
            raise Cannot('--mirror %s is not a folder' % mirror)

    def referenced_errors(self, reference):
        if not self.mirror:
            return []
        path = os.path.join(self.mirror, reference[len(self.prefix) + 1:])
        if not os.path.isfile(path):
            return ['trailer reference is missing on the evidence mirror: ' + reference]
        try:
            json.loads(read_text(path))
        except (Cannot, ValueError, RecursionError):
            return ['trailer reference is not readable JSON: ' + reference]
        return []

    def message_errors(self, message):
        errors = []
        if CLAIM.search(message):
            errors.append('identity/review trailers belong in %s, not commit messages' % self.store)
        references = self.trailer_line.findall(message)
        if len(references) >= 2:
            errors.append('merge commit carries multiple %s trailers' % self.trailer)
        elif not references or not self.reference.fullmatch(references[0]):
            errors.append('one valid %s: %s is required' % (self.trailer, self.shape))
        else:
            errors.extend(self.referenced_errors(references[0]))
        return errors

    def toolchain_errors(self, path, item, content):
        suffix = item.suffix.lower()
        if suffix == '.feature':
            return ['Cucumber/Gherkin feature files are forbidden: ' + path]
        if (item.name.lower() in ('go.mod', 'go.sum') or suffix == '.go') and GHERKIN.search(content):
            return ['Cucumber/Godog dependencies and imports are forbidden: ' + path]
        if '.github/workflows/' in path and suffix in ('.yml', '.yaml') and WORKFLOW_BDD.search(content):
            return ['Cucumber/Godog workflow execution is forbidden: ' + path]
        return []

    def record_errors(self, path, content):
        """The whole policy for one blob: toolchain, path-name and content rules."""
        item, suffix = PurePosixPath(path), PurePosixPath(path).suffix.lower()
        errors = self.toolchain_errors(path, item, content) if self.forbid_bdd else []
        if errors:
            return errors
        value = None
        if suffix == '.json':
            try:
                value = json.loads(content)
            except RecursionError:
                return ['project metadata JSON is nested too deep to read: ' + path]
            except ValueError:
                value = None
        if item.suffix in CODE_SUFFIXES or item.name.endswith('.schema.json'):  # exact case: an upper-case suffix is no code
            return []
        if {'testdata', 'fixtures'} & set(item.parts) and isinstance(value, dict) and value.get('synthetic_fixture') is True:
            return []
        if RECORD_PATH.search(path) or LEGACY_RECORD.search(path):
            return ['project metadata file must be stored in %s: %s' % (self.store, path)]
        return self.text_errors(path, suffix, content) + self.content_errors(path, value)

    def text_errors(self, path, suffix, content):
        if suffix not in TEXT_SUFFIXES:
            return []
        found = self.in_text.findall(content.decode('utf-8', 'replace'))
        if any(self.reference.fullmatch(reference) for reference in found):
            return ['executed delivery record must be stored in %s: %s' % (self.store, path)]
        return []

    def content_errors(self, path, value):
        if not isinstance(value, dict):
            return []
        if VERSION_RECORD.search(str(value.get('schema_version', value.get('record_type', '')))):
            return ['project metadata content must be stored in %s: %s' % (self.store, path)]
        if {'gate_outcome', 'repo_state', 'evidence'} <= value.keys():
            return ['executed evidence receipt must be stored in %s: %s' % (self.store, path)]
        return []

    def receipt_errors(self, value):
        """The attempt receipt's schema, checked here in full (never by an optional library)."""
        if not isinstance(value, dict):
            return ['receipt must be a JSON object']
        errors = ['missing required key: ' + key for key in REQUIRED if key not in value]
        if value.get('record_type') != self.type:
            errors.append('record_type must be ' + self.type)
        if not self.reference.fullmatch(str(value.get('metadata_ref', ''))):
            errors.append('metadata_ref must be a valid %s attempt reference' % self.store)
        if 'base_sha' in value and not re.fullmatch(r'[0-9a-f]{40,64}', str(value['base_sha'])):
            errors.append('base_sha must be a 40 to 64 hex commit id')
        if not DIGEST.fullmatch(str(value.get('docs_pack_manifest_sha256', ''))):
            errors.append('docs_pack_manifest_sha256 must be a 64-hex digest')
        attribution = value.get('attribution')
        if not isinstance(attribution, dict) or not all(
                isinstance(attribution.get(key), str) and attribution[key] for key in ATTRIBUTION):
            errors.append('attribution requires agent/provider/model/harness/source')
        reads = value.get('dropbox_reads', [])
        if not isinstance(reads, list) or (not reads and 'dropbox_reads' in value):
            errors.append('dropbox_reads must be a non-empty list')
            reads = []
        for read in reads:
            if not isinstance(read, dict):
                errors.append('dropbox_read must be an object: ' + str(read))
                continue
            path = str(read.get('path'))
            if not DIGEST.fullmatch(str(read.get('sha256', ''))):
                errors.append('dropbox_read sha256 must be 64-hex: ' + path)
            if not path.startswith(self.root):
                errors.append('dropbox_read path must start with %s: %s' % (self.root, path))
            if not isinstance(read.get('file_id'), (int, str)) or isinstance(read.get('file_id'), bool):
                errors.append('dropbox_read file_id is required: ' + path)
        return errors

    def observed_reads(self, reads):
        return {re.sub(r'^ns:[0-9]+//', '/', str(item.get('path'))) for item in reads if isinstance(item, dict)
                and DIGEST.fullmatch(str(item.get('sha256', ''))) and item.get('file_id')}

    def external_errors(self, path):
        """The cached external record: outside the checkout, current, and read-pinned."""
        root = pathlib.Path(git('rev-parse', '--show-toplevel').decode('utf-8', 'surrogateescape').strip()).resolve()
        if pathlib.Path(path).resolve().is_relative_to(root):
            return ['metadata record/cache must be outside the code checkout']
        value = load_json(path)
        if not isinstance(value, dict):
            return ['external record must be a JSON object']
        errors = []
        if value.get('record_type') != self.type or not self.reference.fullmatch(str(value.get('metadata_ref', ''))):
            errors.append('invalid external project metadata record/reference')
        if value.get('base_sha') != git('rev-parse', 'HEAD').decode().strip():
            errors.append('external record base differs from current HEAD')
        reads = value.get('dropbox_reads', [])
        if not isinstance(reads, list):
            return errors + ['dropbox_reads must be a list']
        if not self.reads <= self.observed_reads(reads):
            errors.append('current %s required reads and hashes are required' % self.store)
        if not DIGEST.fullmatch(str(value.get('docs_pack_manifest_sha256', ''))):
            errors.append('current pack manifest digest is required')
        attribution = value.get('attribution', {})
        if not isinstance(attribution, dict) or not all(
                isinstance(attribution.get(key), str) and attribution[key].strip() for key in ATTRIBUTION):
            errors.append('observed attribution or explicit unverified values and source are required')
        return errors

    def prepare(self, source, record, output):
        """Bind a validated record's reference into a message; the output is written only when nothing failed."""
        errors = self.external_errors(record)
        if errors:
            return errors
        if pathlib.Path(output).resolve() in (pathlib.Path(source).resolve(), pathlib.Path(record).resolve()):
            return ['output must differ from the source message and external record']
        reference = load_json(record).get('metadata_ref')
        message = read_text(source).rstrip()
        if not message or message == '...':
            errors.append('a substantive commit message is required')
        found = self.trailer_line.findall(message)
        if found and found != [reference]:
            errors.append('message reference differs from the validated external record')
        if not found:
            message += '\n\n%s: %s' % (self.trailer, reference)
        errors.extend(self.message_errors(message))
        if not errors:
            try:
                with open(output, 'w', encoding='utf-8') as handle:
                    handle.write(message + '\n')
            except OSError as error:
                raise Cannot('%s: %s' % (output, error)) from None
        return errors

    def blobs(self, rows):
        """Errors of (path, mode, loader) rows; a submodule has no content, only a path."""
        errors = []
        for path, mode, load in rows:
            errors.extend(self.record_errors(path, b'' if mode == GITLINK else load()))
        return errors


def name(raw):
    return raw.decode('utf-8', 'surrogateescape')


def index_errors(policy):
    errors, rows = [], []
    for row in filter(None, git('ls-files', '--stage', '-z').split(b'\0')):
        fields, path = row.split(b'\t', 1)
        mode, sha, stage = fields.decode().split()
        if stage != '0':
            errors.append('unmerged index entry: ' + name(path))
        else:
            rows.append((name(path), mode, lambda sha=sha: git('cat-file', 'blob', sha)))
    return errors + policy.blobs(rows)


def tree_errors(policy, tree):
    rows = []
    for row in filter(None, git('ls-tree', '-r', '-z', tree).split(b'\0')):
        fields, path = row.split(b'\t', 1)
        mode, kind, sha = fields.decode().split()
        if kind in ('blob', 'commit'):
            rows.append((name(path), mode, lambda sha=sha: git('cat-file', 'blob', sha)))
    return policy.blobs(rows)


def touched(commit):
    """(path, mode, blob id) of what one commit adds, copies, modifies or retypes (every parent of a merge)."""
    parts = git('diff-tree', '--root', '-m', '--no-commit-id', '--raw', '--no-abbrev', '--diff-filter=ACMT',
                '--no-renames', '-r', '-z', commit).split(b'\0')
    rows = []
    for meta, path in zip(parts[0::2], parts[1::2]):
        fields = meta.decode().lstrip(':').split()
        rows.append((name(path), fields[1], fields[3]))
    return rows


def changed_errors(policy, base, head):
    errors = []
    for commit in git('rev-list', '%s..%s' % (base, head)).decode().split():
        rows = [(path, mode, lambda sha=sha: git('cat-file', 'blob', sha)) for path, mode, sha in touched(commit)]
        errors.extend('%s: %s' % (commit[:12], error) for error in policy.blobs(rows))
    return errors


def directory_errors(policy, root):
    if not os.path.isdir(root):
        raise Cannot('--tree-root %s is not a folder' % root)
    errors = []
    for item in sorted(pathlib.Path(root).rglob('*')):
        if item.is_file():
            try:
                content = item.read_bytes()
            except OSError as error:
                raise Cannot('%s: %s' % (item, error)) from None
            errors.extend(policy.record_errors(item.relative_to(root).as_posix(), content))
    return errors


def range_errors(policy, args):
    for ref in (args.base, args.head):
        if ref and ref.startswith('-'):
            raise Cannot('%r is not a commit' % ref)
    if args.changed:
        errors = changed_errors(policy, args.base, args.head)
    else:
        errors = tree_errors(policy, args.head) if args.base is not None and not args.staged else index_errors(policy)
    if args.base is not None:
        for commit in git('rev-list', '%s..%s' % (args.base, args.head)).decode().split():
            if not args.changed:
                errors.extend('%s: %s' % (commit[:12], e) for e in tree_errors(policy, commit))
            message = git('show', '-s', '--format=%B', commit).decode('utf-8', 'replace')
            errors.extend('%s: %s' % (commit[:12], e) for e in policy.message_errors(message))
    if args.message_file is not None:
        errors.extend(policy.message_errors(read_text(args.message_file)))
    if args.external_record is not None:
        errors.extend(policy.external_errors(args.external_record))
    return errors


def report(errors, success='', store=None):
    """Print the failures, or the success line (and, given a store, the offline limit); the exit status."""
    for error in errors:
        print('FAIL: ' + error, file=sys.stderr)
    if not errors and success:
        print(success)
        if store:
            print('LIMIT: offline checks cannot authenticate %s reads, serving identity or review' % store)
    return 1 if errors else 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    for option in ('--ref-prefix', '--attempts'):
        parser.add_argument(option, required=True)
    parser.add_argument('--trailer', default='Project-Metadata')
    parser.add_argument('--store', default='the evidence store')
    parser.add_argument('--mirror')
    parser.add_argument('--type')
    parser.add_argument('--required-reads', help='newline-separated paths')
    parser.add_argument('--forbid-bdd', action='store_true')
    parser.add_argument('--base')
    parser.add_argument('--head', default='HEAD')
    parser.add_argument('--staged', action='store_true')
    parser.add_argument('--changed', action='store_true')
    for option in ('--prepare-message', '--output', '--message-file', '--external-record', '--receipt', '--tree-root'):
        parser.add_argument(option)
    return parser


def refuse_blank(parser, args):
    """One check of the parsed namespace: a given value option is never empty or blank (a gate's empty `$VAR`)."""
    for action in parser._actions:
        value = getattr(args, action.dest, None)
        if action.option_strings and action.nargs != 0 and isinstance(value, str) and not value.strip():
            raise Cannot('%s is empty' % action.option_strings[0])


def run(args, parser):
    refuse_blank(parser, args)
    args.mirror, args.type, args.required_reads = args.mirror or '', args.type or '', args.required_reads or ''
    reads = [line for line in args.required_reads.split('\n') if line]
    need_data = any(getattr(args, o) is not None for o in ('receipt', 'external_record', 'prepare_message'))
    if need_data and not args.type:
        raise Cannot('--type is needed for a receipt or an external record')
    if (args.external_record is not None or args.prepare_message is not None) and not reads:
        raise Cannot('--required-reads is needed for an external record')
    policy = Policy(args.ref_prefix, args.attempts, args.trailer, args.store, args.mirror, args.forbid_bdd, args.type, reads)
    if args.receipt is not None:
        errors = policy.receipt_errors(load_json(args.receipt))
        return report(errors, 'PASS: receipt conforms to %s schema' % args.type)
    if args.prepare_message is not None:
        if args.external_record is None or args.output is None:
            parser.error('--prepare-message requires --external-record and --output')
        return report(policy.prepare(args.prepare_message, args.external_record, args.output))
    if args.message_file is not None and not (args.tree_root is not None or args.base is not None or args.staged
                                              or args.external_record is not None):
        return report(policy.message_errors(read_text(args.message_file)),
                      'PASS: commit message carries only a neutral %s reference' % args.store, args.store)
    if args.tree_root is not None:
        return report(directory_errors(policy, args.tree_root), 'PASS: no project run records in the checked tree', args.store)
    return report(range_errors(policy, args), 'PASS: checked blobs and commit references satisfy metadata policy', args.store)


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    sys.stderr.reconfigure(errors='backslashreplace')
    sys.stdout.reconfigure(errors='backslashreplace')
    try:
        if args.changed and args.base is None:
            parser.error('--changed requires --base')
        return run(args, parser)
    except Cannot as error:
        print('project metadata check: %s' % error, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
