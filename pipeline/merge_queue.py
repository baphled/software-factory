#!/usr/bin/env python3
"""The reference merge queue: the pure step of specs/merge-queue/ and the commands around it (enqueue, step, status, speculate, prune, hold, release).

    python3 -B merge_queue.py [--worktree DIR] enqueue --attempt NAME --pr N --head SHA --base SHA
    python3 -B merge_queue.py [--worktree DIR] step < event.json | status | prune | hold PR | release PR

``step(settings, state, event)`` is the contract's step: no clock, forge or disk. A command holds the target's
``flock`` (rule 15), writes ``state.json``, then the changed ``queue-entry.json`` files (rule 14), and prints one
action per line. ``holds.json`` beside the state file is the hold file. ``speculate`` runs the profile's pre-push gates on each projection
the step names (the tip with the entries ahead merged, in a scratch worktree) and reports each result as an event: a
failed run ejects its entry, a pass is advisory. Qualification ``mode`` is on only in a pilot run (``pilot_mode``).
Exit codes: 0 acted or nothing to do, 1 refused, 2 cannot run (no profile, or a corrupt file, named).
"""
import argparse
import contextlib
import copy
import fcntl
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

import profile

PILOT_SLUG = 'fixture/queue-pilot'  # the sentinel slug a live project never names
PILOT_TOKENS = ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN')
PHASES = {'q': 'queued', 'r': 'rebasing', 'a': 're-attesting', 'c': 'checking'}
ENTRY = ('pr', 'head', 'base', 'arrived', 'phase', 'since')
EJECTING = (2, 5, 6, 7)  # stage 06 exits that end the entry; 3 and 4 leave it at the head
QUALIFICATION_FIELDS = ('kind', 'queue_digest', 'commit', 'max_value', 'result', 'baseline', 'pilot', 'pilot_run',
                        'review', 'written_by', 'date')


class Cannot(Exception):
    """The command cannot run (exit 2)."""


class Held(Exception):
    """Another writer holds the queue's lock."""


def projection(tip, live, index):
    """What the entry at ``index`` of the live entries is speculated on: the tip, then each head ahead."""
    return [tip] + [e['head'] for e in live[:index]]


def pilot_mode(env, slug):
    """Qualification mode: the pilot marker, the sentinel slug, no forge token and a stand-in ``gh`` first on PATH."""
    found = shutil.which('gh', path=env.get('PATH', ''))
    return (env.get('FACTORY_QUEUE_PILOT_RUN') == '1' and slug == PILOT_SLUG and not any(env.get(t) for t in PILOT_TOKENS)
            and found is not None and os.path.dirname(found) == env.get('PATH', '').split(':')[0])


def due(live, tip, depth):
    """The ``speculate`` actions: places 1 to ``depth`` with no result and known paths disjoint from every entry ahead."""
    out = []
    for index, entry in enumerate(live):
        ahead = [p for e in live[:index] for p in (e.get('paths') or [None])]
        if (1 <= index <= depth and 'spec' not in entry and entry.get('paths') is not None and None not in ahead
                and not set(entry['paths']) & set(ahead)):
            out.append(['speculate', entry['pr'], projection(tip, live, index)])
    return out


def step(settings, state, event):
    """The contract's step: (settings, state, event) -> (state, actions); the input state is never changed."""
    depth, timeout = settings['depth'], settings['head_timeout_minutes']
    for name, value, low in (('speculative_depth', depth, 0), ('head_timeout_minutes', timeout, 1)):
        if isinstance(value, bool) or not isinstance(value, int) or value < low:
            return state, [['refused', 'queue.%s must be an integer of %d or more' % (name, low)]]
    allowed = settings['qualified'] or settings['mode']
    if depth > 0 and not allowed:
        return state, [['refused', 'queue.speculative_depth %d without the qualification record' % depth]]
    if event.get('lock') == 'held':
        return state, [['refused', 'another writer holds the queue of %s' % settings.get('target', 'next')]]
    new, kind = copy.deepcopy(state), event.get('kind')
    entries, head_actions, records = new['entries'], [], []
    note = lambda pr: records.append(pr) if pr not in records else None  # noqa: E731

    def acting(pr=None):
        """The head: the first entry that is not held (and, with ``pr``, only when it is that pull request)."""
        first = next((e for e in entries if not e.get('held')), None)
        return first if first is not None and pr in (None, first['pr']) else None

    def eject(entry, reason):
        entries.remove(entry)
        head_actions.append(['eject', entry['pr'], reason])
        note(entry['pr'])

    if kind == 'enqueue':
        pr, head, at = event['pr'], event['head'], event['at']
        live = next((e for e in entries if e['pr'] == pr), None)
        if live and live['head'] == head:
            pass
        elif live and live['phase'] == 'a' and live.get('new') == head:
            live.update(head=head, base=event['base'], phase='c', since=at)
            live.pop('new')
            note(pr)
        elif live is None and entries and not allowed:
            return state, [['refused', 'second entry: no qualification record']]
        else:
            if live:
                entries.remove(live)
            entries.append({'pr': pr, 'head': head, 'base': event['base'], 'arrived': at, 'phase': 'q', 'since': None,
                            **{k: event[k] for k in ('attempt', 'paths') if event.get(k)}})
            entries.sort(key=lambda e: (e['arrived'], e['pr']))
            new['tip'] = new['tip'] or event['base']
            note(pr)
    elif kind == 'rebased':
        entry = acting(event['pr'])
        if entry is None or entry['phase'] != 'r':
            pass
        elif event['exit'] == 0:
            entry.update(phase='a', new=event['head'])
            head_actions.append(['re-attest', entry['pr'], event['head']])
            note(entry['pr'])
        else:
            eject(entry, 'rebase-confirm exit %d: %s' % (event['exit'], event.get('line', '')))
    elif kind == 'merged':
        entry = next((e for e in entries if e['pr'] == event['pr']), None)  # merged by any route, wherever it sits
        if entry is not None:
            if entry is acting():
                new['tip'] = event['commit']
            entries.remove(entry)
            note(entry['pr'])
    elif kind == 'failed':
        entry = acting(event['pr'])
        if entry is not None and event['exit'] in EJECTING:
            eject(entry, 'wait-merge exit %d: %s' % (event['exit'], event.get('line', '')))
        elif entry is not None:
            head_actions.append(['wait'])
    elif kind == 'speculated':
        live = [e for e in entries if not e.get('held')]
        for index, entry in enumerate(live):
            if entry['pr'] == event['pr'] and event['of'] == projection(new['tip'], live, index):
                if event['result'] == 'fail' and index:
                    eject(entry, 'speculative gates failed: %s' % event.get('line', ''))
                else:
                    entry['spec'] = {'of': event['of'], 'result': event['result']}
                    note(entry['pr'])
                break
    elif kind == 'observe':
        now, branch = event['now'], event.get('branch', {})
        new['tip'] = event['tip']
        for entry in entries:
            if (entry['pr'] in event.get('holds', [])) != bool(entry.get('held')):
                if entry.pop('held', None):
                    entry['since'] = None if entry['since'] is None else now
                else:
                    entry['held'] = True
                note(entry['pr'])
        for entry in list(entries):
            seen = branch.get(str(entry['pr']))
            if entry['phase'] != 'r' and seen not in (None, entry['head'], entry.get('new')):
                eject(entry, 'pushed by someone else: %s' % seen)
        head = acting()
        if head_actions or head is None:
            head_actions = head_actions or [['wait']]
        else:
            if head['phase'] == 'q':
                head.update(phase='c', since=now)
                note(head['pr'])
            if now - head['since'] >= timeout:
                eject(head, 'timed out after %d minutes at the head' % timeout)
            elif head['phase'] in 'ra':
                head_actions.append(['wait'] if head['phase'] == 'r' else ['re-attest', head['pr'], head['new']])
            elif head['base'] != new['tip']:
                head.update(base=new['tip'], phase='r', since=now)
                head_actions.append(['rebase', head['pr']])
                note(head['pr'])
            elif (event.get('ci', {}).get(str(head['pr'])) == 'pass'
                  and [head['pr'], head['head'], new['tip']] in event.get('admission', [])):
                head_actions.append(['merge', head['pr'], head['head'], new['tip']])
            else:
                head_actions.append(['wait'])
        for entry in [e for e in entries if e['pr'] in event.get('stale', [])]:
            note(entry['pr'])
    else:
        return state, [['refused', 'unknown event %r' % kind]]
    live = [e for e in entries if not e.get('held')]
    for index, entry in enumerate(live):
        if entry.get('spec') and entry['spec']['of'] != projection(new['tip'], live, index):
            entry.pop('spec')
            note(entry['pr'])
    speculate = due(live, new['tip'], depth) if kind in ('observe', 'speculated') else []
    return new, head_actions + [['record', pr] for pr in records] + speculate


def text_of(action):
    return ' '.join(json.dumps(w) if isinstance(w, list) else str(w) for w in action)


def write_json(path, value):
    """Write ``value`` whole: a temporary file, flushed, then renamed over ``path``."""
    temporary = '%s.%d.tmp' % (path, os.getpid())
    with open(temporary, 'w') as handle:
        handle.write(json.dumps(value, indent=1, sort_keys=True) + '\n')
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def read_json(path, what, default):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as error:
        raise Cannot('%s %s cannot be read: %s' % (what, path, error)) from None


@contextlib.contextmanager
def writer(directory, target):
    """The queue's exclusive, non-blocking lock (rule 15); the kernel drops it with the process."""
    os.makedirs(directory, exist_ok=True)
    fd = os.open(os.path.join(directory, 'lock'), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Held('another writer holds the queue of %s' % target) from None
        yield
    finally:
        os.close(fd)  # closing drops the lock


def qualified(path, source):
    """Whether the record at ``path`` passes for the queue in ``source``; none is not qualified, a bad one is refused."""
    record = read_json(path, 'qualification record', None)
    if record is None:
        return False
    if not isinstance(record, dict) or set(QUALIFICATION_FIELDS) - set(record) or record['kind'] != 'queue-qualification':
        raise Cannot('qualification record %s is not a queue-qualification with %s' % (path, QUALIFICATION_FIELDS))
    digest = hashlib.sha256(pathlib.Path(source).read_bytes()).hexdigest()
    return record['result'] == 'pass' and record['queue_digest'] == digest


def config_from(loaded):
    """Where the queue lives and what it is set to, from a loaded profile (the base's, validated)."""
    evidence = loaded['evidence']
    tree = os.path.join(evidence['root'], evidence['tree'])
    return {'attempts': os.path.join(tree, evidence['attempts']), 'target': loaded['repository']['integration_branch'],
            'qualification': os.path.join(tree, evidence['queue_qualification']),
            'slug': loaded['repository']['slug'], 'depth': loaded['queue']['speculative_depth'], 'timeout': loaded['queue']['head_timeout_minutes']}


def record_of(entry, status, reason=None):
    return dict(entry, state=status, **({'reason': reason} if reason else {}))


def write_records(attempts, old, new, actions):
    ejected = {a[1]: a[2] for a in actions if a[0] == 'eject'}
    live, was = {e['pr']: e for e in new['entries']}, {e['pr']: e for e in old['entries']}
    for pr in [a[1] for a in actions if a[0] == 'record']:
        entry, old = live.get(pr) or was.get(pr), was.get(pr)
        if old and pr in live and old.get('attempt') not in (None, live[pr].get('attempt')) and os.path.isdir(
                os.path.join(attempts, old['attempt'])):  # a void-and-rejoin: the old attempt's record ends too
            write_json(os.path.join(attempts, old['attempt'], 'queue-entry.json'),
                       record_of(old, 'ejected', 'voided by a newer attest'))
        if entry and entry.get('attempt'):
            made = (record_of(entry, PHASES[entry['phase']]) if pr in live else record_of(entry, 'ejected', ejected[pr])
                    if pr in ejected else record_of(entry, 'merged'))
            write_json(os.path.join(attempts, entry['attempt'], 'queue-entry.json'), made)


def stale_entries(attempts, state):
    """The entries whose ``queue-entry.json`` is missing or unlike what the state says it should hold."""
    return [e['pr'] for e in state['entries'] if e.get('attempt') and read_json(
        os.path.join(attempts, e['attempt'], 'queue-entry.json'), 'record', None) != record_of(e, PHASES[e['phase']])]


def last_line(text):
    """The last line of ``text``, without control characters: one action stays one line."""
    lines = text.strip().splitlines()
    return ''.join(c for c in (lines[-1] if lines else '') if c.isprintable() or c == ' ')[-200:]


def check_projection(repo, of, head, gates_argv):
    """Merge ``of[1:]`` then ``head`` onto ``of[0]`` in a scratch worktree and run the gates there: (result, line)."""
    if any(str(sha).startswith('-') for sha in [*of, head]):
        raise Cannot('a commit name %r starts with a dash' % [*of, head])
    with tempfile.TemporaryDirectory(prefix='queue-speculate-') as scratch:
        tree = os.path.join(scratch, 'tree')
        git = lambda *a, cwd=tree: subprocess.run(['git', '-c', 'user.name=queue', '-c', 'user.email=queue@localhost', *a],  # noqa: E731
                                                  cwd=cwd, capture_output=True, text=True)
        branch = 'queue-speculate-%d-%s' % (os.getpid(), os.path.basename(scratch)[len('queue-speculate-'):])  # gates that read the branch need one
        added = git('worktree', 'add', '-b', branch, tree, of[0], cwd=repo)
        if added.returncode:
            raise Cannot('the scratch worktree of %s cannot be made: %s' % (of[0], added.stderr.strip()))
        try:
            for sha in [*of[1:], head]:
                merged = git('-c', 'commit.gpgsign=false', 'merge', '--no-verify', '--no-edit', '-q', sha)
                if merged.returncode:
                    if not git('diff', '--name-only', '--diff-filter=U').stdout.strip():  # no conflict: it could not run
                        raise Cannot('merging %s failed without a conflict: %s' % (sha, last_line(merged.stdout + merged.stderr)))
                    return 'fail', 'merging %s: %s' % (sha, last_line(merged.stdout + merged.stderr))
            ran = subprocess.run(gates_argv(tree), cwd=tree, capture_output=True, text=True, timeout=3600)
            if ran.returncode not in (0, 1):  # gates.py: 1 is the only "a blocking gate failed"; 2 and 4 could not run
                raise Cannot('the gates could not run (exit %d): %s' % (ran.returncode, last_line(ran.stdout + ran.stderr)))
            return ('pass', '') if ran.returncode == 0 else ('fail', last_line(ran.stdout + ran.stderr))
        except subprocess.TimeoutExpired:
            return 'fail', 'the gates ran out of time'
        finally:
            git('worktree', 'remove', '--force', tree, cwd=repo)
            git('branch', '-D', branch, cwd=repo)


def run(argv, config, source=__file__, out=sys.stdout, stdin=sys.stdin, now=lambda: int(time.time() // 60)):
    """One command against ``config`` (see ``config_from``); returns the exit code and prints its lines to ``out``."""
    parser = argparse.ArgumentParser(prog='merge_queue')
    parser.add_argument('--worktree')
    parser.add_argument('--target', default=config['target'])
    commands = parser.add_subparsers(dest='command', required=True)
    enqueue = commands.add_parser('enqueue')
    enqueue.add_argument('--attempt', required=True)
    enqueue.add_argument('--pr', required=True, type=int)
    enqueue.add_argument('--head', required=True)
    enqueue.add_argument('--base', required=True)
    enqueue.add_argument('--at', type=int)
    enqueue.add_argument('--path', action='append', help='a path the change touches; none given means unknown')
    for word in ('step', 'status', 'speculate', 'prune', 'hold', 'release'):
        parsed = commands.add_parser(word)
        parsed.add_argument('pr', type=int) if word in ('hold', 'release') else None
    args = parser.parse_args(argv)
    if not profile.safe_branch(args.target):
        raise Cannot('target %r is not a safe branch name' % args.target)
    directory = os.path.join(config['attempts'], 'merge-queue', args.target)
    try:
        with writer(directory, args.target):
            code, lines = act(args, config, directory, source, stdin, now)
    except Held as error:
        code, lines = 1, ['refused ' + str(error)]
    print(*lines, sep='\n', file=out) if lines else None
    return code


def act(args, config, directory, source, stdin, now):
    state_path, holds_path = (os.path.join(directory, name) for name in ('state.json', 'holds.json'))
    state = read_json(state_path, 'state file', {'target': args.target, 'tip': None, 'entries': []})
    if not (isinstance(state, dict) and 'tip' in state and isinstance(state.get('entries'), list)
            and all(isinstance(e, dict) and set(ENTRY) <= set(e) for e in state['entries'])):
        raise Cannot('state file %s is not a queue state (target, tip, entries)' % state_path)
    holds = read_json(holds_path, 'hold file', [])
    if not (isinstance(holds, list) and all(isinstance(pr, int) for pr in holds)):
        raise Cannot('hold file %s is not a list of pull requests' % holds_path)
    if args.command == 'status':
        return 0, ['tip %s' % state['tip']] + ['%(pr)s %(head)s %(phase)s since %(since)s' % e for e in state['entries']]
    if args.command in ('hold', 'release'):
        holding = args.command == 'hold'
        if (args.pr in holds) == holding:
            return 0, ['nothing to do: %d is already %s' % (args.pr, 'held' if holding else 'released')]
        write_json(holds_path, sorted(set(holds) | {args.pr} if holding else set(holds) - {args.pr}))
        return 0, ['%s %d' % (args.command, args.pr)]
    if args.command == 'prune':
        return prune(args, config, directory, state)
    if args.command == 'enqueue':
        if '/' in args.attempt or not profile.safe_branch(args.attempt) or not os.path.isdir(os.path.join(config['attempts'], args.attempt)):
            return 1, ['refused attempt folder %s is not a folder of the attempts' % args.attempt]
        event = dict(kind='enqueue', pr=args.pr, head=args.head, base=args.base, attempt=args.attempt,
                     at=now() if args.at is None else args.at, **({'paths': sorted(args.path)} if args.path else {}))
    elif args.command == 'speculate':
        event = {'kind': 'speculated', 'pr': 0, 'of': [], 'result': 'pass'}  # no entry: the step names what is due
    else:
        try:
            event = json.load(stdin)
        except ValueError:
            event = None
        if not isinstance(event, dict):
            raise Cannot('the event is not a JSON object')
        for key in ('holds', 'lock', 'stale'):
            event.pop(key, None)  # the command's own words, never the caller's
        if event.get('kind') == 'observe':
            event.setdefault('now', now())
            event.update(holds=holds, stale=stale_entries(config['attempts'], state))
    settings = {'qualified': qualified(config['qualification'], source), 'depth': config['depth'],
                'head_timeout_minutes': config['timeout'], 'mode': pilot_mode(os.environ, config.get('slug')),
                'target': args.target}
    if args.command == 'speculate':
        return speculate(args, config, directory, state, settings)
    new, actions = step(settings, state, event)
    if any(a[0] == 'refused' for a in actions):
        head = next((e for e in state['entries'] if not e.get('held')), None) or next(iter(state['entries']), None)
        if head and actions[0][1].startswith('second entry'):
            actions[0][1] += '; the head is pull request %d; run python3 -B pipeline/merge_queue.py prune' % head['pr']
        return 1, ['refused ' + a[1] for a in actions]
    write_json(state_path, new)
    write_records(config['attempts'], state, new, actions)
    return 0, [text_of(a) for a in actions]


def gh_state(pr, slug=None):
    """The pull request's state (OPEN, MERGED or CLOSED) from ``gh pr view``; None when it cannot be read."""
    argv = ['gh', 'pr', 'view', str(pr), '--json', 'state', '--jq', '.state'] + (['--repo', slug] if slug else [])
    try:
        ran = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ran.stdout.strip() or None if ran.returncode == 0 else None


def prune(args, config, directory, state):
    """Drop every entry whose pull request is merged or closed (the lock is held): records first, the state last."""
    read = config.get('pr_state') or (lambda pr: gh_state(pr, config.get('slug')))
    kept, lines, new = [], [], copy.deepcopy(state)
    for entry in state['entries']:
        found = read(entry['pr'])
        if found not in ('MERGED', 'CLOSED'):
            kept.append(entry)
            if found != 'OPEN':
                lines.append('keep %d state unreadable' % entry['pr'])
            continue
        lines.append('drop %d %s' % (entry['pr'], found.lower()))
        if entry.get('attempt') and os.path.isdir(os.path.join(config['attempts'], entry['attempt'])):
            made = record_of(entry, 'merged') if found == 'MERGED' else record_of(entry, 'ejected', 'pull request closed')
            write_json(os.path.join(config['attempts'], entry['attempt'], 'queue-entry.json'), made)
    new['entries'] = kept
    if len(kept) != len(state['entries']):
        write_json(os.path.join(directory, 'state.json'), new)
    else:
        lines.append('nothing to prune')
    return 0, lines


def gates_argv(tree, tip):
    """The default gates run: the profile is read from the ``tip`` commit (--base), so no factory_load is needed."""
    return [sys.executable, '-I', os.path.join(os.path.dirname(__file__), 'gates.py'), 'run', '--phase', 'pre-push',
            '--worktree', tree, '--base', tip]


def speculate(args, config, directory, state, settings):
    """Run the gates on each projection the step names; a failed run ejects its entry. Holds the lock throughout."""
    actions = step(settings, state, {'kind': 'speculated', 'pr': 0, 'of': [], 'result': 'pass'})[1]
    if any(a[0] == 'refused' for a in actions):
        return 1, ['refused ' + a[1] for a in actions]
    here, new, done = state, state, []
    gates = config.get('gates') or (lambda tree: gates_argv(tree, state['tip']))
    for _, pr, of in (a for a in actions if a[0] == 'speculate'):
        head = next((e['head'] for e in new['entries'] if e['pr'] == pr), None)
        if head is None:  # ejected by an earlier result in this run
            continue
        result, line = check_projection(args.worktree or os.getcwd(), of, head, gates)
        new, more = step(settings, new, {'kind': 'speculated', 'pr': pr, 'of': of, 'result': result, 'line': line})
        done += [a for a in more if a[0] != 'speculate']
    write_json(os.path.join(directory, 'state.json'), new)
    write_records(config['attempts'], here, new, done)
    return 0, [text_of(a) for a in done]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    worktree = argparse.ArgumentParser(add_help=False)
    worktree.add_argument('--worktree')
    try:
        return run(argv, config_from(profile.load(worktree.parse_known_args(argv)[0].worktree)))
    except (Cannot, profile.Bad) as error:
        print('merge_queue: cannot run: %s' % (error if isinstance(error, Cannot) else '; '.join(error.lines)),
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
