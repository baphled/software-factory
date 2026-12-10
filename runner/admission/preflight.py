"""Read-only commit evidence and exact-head PR preflight using admission validators.

Run through `python3 -B -m runner.admission.cli preflight` from the checkout root. No mode publishes statuses, signs
reviews or grants merge authorisation. The ready phase runs the reconciliation gate for the head first, through the
same verb as the pre-push hook. Nothing here names a project: its facts are the profile's `values`, the gate's `rules`
and the service `home` (`Project`), and an unreachable evidence root or API is a refusal, never a pass.
"""
import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

from runner.admission.candidate import candidate_snapshot, verify_candidate, verify_commit_chain
from runner.admission.checks import required_from_profile, verify_required_checks
from runner.admission.config import present, private_directory, private_file
from runner.admission.dropbox import LocalDropbox, governance_reads, sha256_under, verify_read_evidence
from runner.admission.github import Dropbox, GitHub, record_readset
from runner.admission.local import CachedRecords, LocalGit, local_commits
from runner.admission.metadata import AdmissionError, metadata_reference
from runner.admission.reconcile.changes import GitSource
from runner.admission.reconcile.gate import dropbox_reader
from runner.admission.reconcile.wiring import UNBOUND, packet_id
from runner.admission.review.agent import agent_review_reference
from runner.admission.review.authentication import authenticate_review
from runner.admission.review.execution import ReviewGrammar, validate_review_scope
from runner.admission.transport import strict_json

GATE_TIMEOUT = 300
TOKEN_VARIABLES = ('GITHUB_TOKEN', 'GH_TOKEN')
NO_TOKEN = 'no GITHUB_TOKEN, GH_TOKEN or gh login; set one'
TOOL = str(Path(__file__).resolve().parents[2])  # the folder holding `runner/`: the gate child imports from it


class Project(NamedTuple):
    """The project's facts for one run: the profile's values, the gate's `Rules` and the service home."""
    values: object
    rules: object
    home: str


def commit_preflight(base, head, records, grammar):
    """Check each commit's parent-bound metadata and complete content manifest."""
    commits = local_commits(base, head)
    read, recheck = record_readset(records.record)
    verify_commit_chain(base, commits, read, LocalGit(), grammar)
    recheck()


def dropbox_root(config):
    """Take the sync root from the private configuration; fail closed naming the setting."""
    try:
        value = strict_json(private_file(config))
        if not isinstance(value, dict) or not present(value.get('dropbox_local_path')):
            raise AdmissionError('the setting is absent')
        return str(private_directory(value['dropbox_local_path']))
    except AdmissionError as error:
        raise AdmissionError(f'read evidence needs the dropbox_local_path setting in {config}: {error}') from error


def verify_live(record, root, values):
    """Compare one record's read evidence with the live Dropbox bytes under the sync root. The read roots, the
    governance reads and ACTIVE's path are the profile's; an unreachable root raises, it never passes."""
    roots, reference = values['evidence']['read_roots'], re.compile(values['evidence']['ref_pattern'])
    governance, active = governance_reads(values)
    declared_record = strict_json(LocalDropbox(root, roots, reference).read_bytes(active))
    declared = declared_record.get('docs_pack_manifest_sha256') if isinstance(declared_record, dict) else None
    if not isinstance(declared, str):
        raise AdmissionError(f'{active} does not declare docs_pack_manifest_sha256')
    verify_read_evidence(record, lambda path: sha256_under(root, path, roots), declared, governance, active)


def live_evidence_preflight(base, head, records, root, project):
    """Check every commit's record against live Dropbox bytes; shape checks run separately."""
    for commit in local_commits(base, head):
        reference = metadata_reference(commit['commit']['message'], project.rules.metadata)
        verify_live(records.record(reference), root, project.values)


def api_token(environ=os.environ):
    """The API token: GITHUB_TOKEN, else GH_TOKEN, else `gh auth token`; empty when there is none."""
    for name in TOKEN_VARIABLES:
        if environ.get(name):
            return environ[name]
    try:
        done = subprocess.run(['gh', 'auth', 'token'], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def head_packet(head, project):
    """The head's packet id through `wiring.packet_id` alone, bound as the gate binds it: the message from the
    checkout's repository and the record from the private configuration's Dropbox root. Any failure is `unbound`."""
    try:
        read = dropbox_reader(os.path.join(project.home, 'admission.json'), project.rules)
        return packet_id(GitSource(os.getcwd()).commit_message(head), read, project.rules.metadata)
    except Exception:  # no checkout, no such commit or no private setting: nothing to bind, and the gate names it
        return UNBOUND


def gate(checkpoint, packet, candidate, timeout=None):
    """Run the gate (`runner.admission.cli gate`) for one candidate from the checkout root, the verb the pre-push hook
    runs. The child is this interpreter with the tool's folder on PYTHONPATH, and the API token reaches this command
    alone. A refused or unusable gate, a timeout and an unrunnable verb are AdmissionErrors naming no token; the
    gate's own diagnostic has already gone to stderr."""
    token, timeout = api_token(), timeout or GATE_TIMEOUT
    if not token:
        raise AdmissionError(NO_TOKEN)
    command = [sys.executable, '-B', '-m', 'runner.admission.cli', 'gate', '--checkpoint', checkpoint,
               '--packet', packet, '--candidate', candidate]
    env = dict(os.environ, GH_TOKEN=token, PYTHONPATH=TOOL,
               PATH=os.path.dirname(sys.executable) + os.pathsep + (os.environ.get('PATH') or os.defpath))
    try:
        done = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AdmissionError(f'the reconciliation gate did not finish within {timeout} seconds') from None
    except OSError as error:
        raise AdmissionError('the reconciliation gate could not run: ' + str(error)) from error
    if done.returncode:
        raise AdmissionError(f'the reconciliation gate exited {done.returncode} for {candidate}')


def ready_preflight(number, base, head, github, records, keys, clock, project, gate_timeout=None):
    """Recheck live PR/evidence/checks and authenticate review without a publisher; the reconciliation gate judges
    the head first, in the preflight checkpoint, through the hook's verb. `keys` is `(review, execution)` public keys."""
    values, grammar = project.values, project.rules.metadata
    review_grammar = ReviewGrammar.from_values(values)
    gate('preflight', head_packet(head, project), head, gate_timeout)
    pr = github.pr(number)
    initial = candidate_snapshot(pr)
    if pr.get('number') != number or (pr.get('base') or {}).get('sha') != base:
        raise AdmissionError('PR number or base differs from local candidate')
    read, recheck = record_readset(records.record)
    reference = agent_review_reference(pr.get('body') or '', review_grammar)
    review = read(reference)
    commits = github.pages(f'/pulls/{number}/commits')
    verify_candidate(pr, review, commits, read, head, github, values['repository']['integration_branch'], grammar, review_grammar)
    candidate = {'repository': github.repository, 'pr_number': number, 'head_sha': head, 'base_sha': base}
    authenticate_review(review, reference, candidate, keys[0], keys[1], read, int(clock()), review_grammar)
    recheck()
    if candidate_snapshot(github.pr(number)) != initial:
        raise AdmissionError('PR state changed during preflight')
    verify_required_checks(head, github, required_from_profile(values))
    validate_review_scope(review, candidate, int(clock()))


def parser(project):
    arguments = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    arguments.add_argument('--base', required=True)
    arguments.add_argument('--head', required=True)
    arguments.add_argument('--phase', choices=('commits', 'ready'), default='commits')
    arguments.add_argument('--records', default=os.environ.get('FACTORY_ADMISSION_RECORDS'),
                           help='external JSON reference-to-record map; commits phase only')
    arguments.add_argument('--config', default=os.path.join(project.home, 'admission.json'),
                           help='private runner configuration naming dropbox_local_path; commits phase')
    arguments.add_argument('--repo', default=project.values['repository']['slug'])
    arguments.add_argument('--pr', type=int)
    return arguments


def run(args, project):
    reference = project.rules.metadata.reference
    if args.phase == 'commits':
        records = CachedRecords(args.records) if args.records else Dropbox(
            os.environ.get('DROPBOX_READ_TOKEN', ''), reference)
        root = dropbox_root(args.config)
        commit_preflight(args.base, args.head, records, project.rules.metadata)
        live_evidence_preflight(args.base, args.head, records, root, project)
        return 'Commit evidence preflight passed; review and live admission still required'
    if args.records or not args.pr or args.pr <= 0:
        raise AdmissionError('ready phase requires --pr and live Dropbox reads (no cache)')
    github = GitHub(args.repo, os.environ.get('GITHUB_TOKEN', ''))
    keys = (os.environ.get('FACTORY_REVIEW_PUBLIC_KEY', ''), os.environ.get('FACTORY_EXECUTION_PUBLIC_KEY', ''))
    ready_preflight(args.pr, args.base, args.head, github, Dropbox(os.environ.get('DROPBOX_READ_TOKEN', ''), reference),
                    keys, time.time, project)
    return 'Read-only PR preflight passed; trusted admission status still required'


def main(argv, project):
    """Exit 0 only when every check passed; any refusal, an unreachable root or API included (AdmissionPending is an
    AdmissionError), is one `FAIL:` line and exit 1."""
    args = parser(project).parse_args(argv)
    try:
        print(run(args, project))
        return 0
    except (AdmissionError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print('FAIL: ' + str(error), file=sys.stderr)
        return 1
