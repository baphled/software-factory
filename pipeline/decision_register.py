#!/usr/bin/env python3
"""decision_register.py append ENTRY_FILE, in a worktree (profile.load(".")): one entry of the decisions register,
register.md in the Decisions folder beside the plans folder (FACTORY_PLAN_HOME, else evidence.root), append-only.
ENTRY_FILE: UTF-8 `key: value` lines, blank and # lines skipped, once each: date (YYYY-MM-DD), area
([a-z][a-z0-9-]{1,30}), scope (local, process, architecture), decision, follows, source, overrulable (yes, no); optional
question. A line: `- DEC-YYYYMMDD-NNN`, then ` | ` and `date:`, `area:`, `scope:`, `decision:`, `follows:`, `source:`,
`overrulable:`, `superseded by: <id>|none`, `question: <text>|none`. Id: the entry's date, then 001 up, one more than
that day's highest (999 the last: past it, exit 2). A text is cleaned: `|` made `/`, a control character one space,
white space runs one space, ends stripped, cut to 300 ending `...`; an empty one is refused. Source: a store-relative
path (no `..`, no leading `/`) or `pr:N`. An id's latest line is its entry, others stay, ignored; a `- DEC-` line that
does not parse stops a read. Lock: the register opened for append and reading, fcntl.flock(LOCK_EX | LOCK_NB); held
elsewhere, 5 tries 0.2 s apart (time.sleep), then `register: busy`, nothing written; ids, once and supersession are read
under it, and every line is written in one call. Once: the same source and question (question none: source and
decision) as a latest line writes nothing and prints kept. Supersession: the same question, not none, from another
source: the old entry again with `superseded by: <new id>`, in the same write. After a write, over the latest lines,
once an id and a reason, `ADR candidate: <id>: <reason>`: architecture (scope), overruled (superseded), recurs (the same
decision and follows, lower-cased, under two or more areas). Nothing is written into docs/adr. Exits: 0 wrote or kept,
flags printed; 1 a malformed entry (a missing, unknown or repeated key, a bad date, area, scope, overrulable or source,
an empty text), nothing written; 2 the profile fails, no Decisions folder, busy, a bad or unreadable register (one
whose last line has no new line: an append would glue onto it), a failed write, one stderr line. A missing
register.md in the folder is made by the append."""
import fcntl, os, re, sys, time, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # pipeline/: the profile loader

import profile  # noqa: E402

KEYS = ['date', 'area', 'scope', 'decision', 'follows', 'source', 'overrulable', 'superseded by', 'question']
LINE = '- DEC-%(id)s' + ''.join(' | %s: %%(%s)s' % (key, key) for key in KEYS)
RULE = {'date': r'[0-9]{4}-[0-9]{2}-[0-9]{2}', 'area': r'[a-z][a-z0-9-]{1,30}', 'scope': 'local|process|architecture',
        'overrulable': 'yes|no', 'source': r'pr:[0-9]+|(?!/)(?!.*\.\.).+'}  # a pull request, or a store-relative path
norm = lambda text: ' '.join(re.findall(r'[a-z0-9]+', text.lower()))  # lower-cased, other runs made one space


def clean(text):  # each `|` made `/`, each control character a space, white space runs one space, ends stripped, to 300
    text = ' '.join(''.join(' ' if unicodedata.category(c) == 'Cc' else c for c in text.replace('|', '/')).split())
    return text if len(text) <= 300 else text[:297] + '...'


def entry_of(text):  # ENTRY_FILE's (fields, faults); `superseded by` is the register's own, never an input
    fields, faults = {}, []
    for line in text.splitlines():
        key, sep, value = line.partition(':')
        if key in KEYS and key != 'superseded by' and sep and key not in fields:
            fields[key] = value
        elif line.strip() and not line.lstrip().startswith('#'):
            faults.append('not `key: value` once, with a key of the entry: %s' % line[:60])
    return fields, faults + ['%s: missing' % key for key in KEYS[:7] if key not in fields]


def latest(text):  # {id: the fields of its latest line}; a `- DEC-` line that does not parse stops the read
    found = {}
    for line in (l for l in text.splitlines() if l.startswith('- DEC-')):
        head, *rest = line.split(' | ')
        fields = dict(part.split(': ', 1) for part in rest if ': ' in part)
        if list(fields) != KEYS or not re.fullmatch(r'- DEC-[0-9]{8}-[0-9]{3}', head):
            raise ValueError('cannot read the register, a line that does not parse: %s' % line[:80])
        found[head[2:]] = fields
    return found


def candidates(state):  # (id, reason) over the latest lines: architecture, overruled, recurs
    found = [(id_, 'architecture') for id_, e in state.items() if e['scope'] == 'architecture']
    found += [(id_, 'overruled') for id_, e in state.items() if e['superseded by'] != 'none']
    groups = {}
    for id_, e in state.items():  # the same decision and the same follows (norm), by area
        groups.setdefault((norm(e['decision']), norm(e['follows'])), []).append((id_, e['area']))
    return sorted(found + [(id_, 'recurs') for g in groups.values() if len({a for _, a in g}) > 1 for id_, _ in g])


def add(fields):
    entry = {key: clean(fields.get(key, 'none' if key in KEYS[-2:] else '')) for key in KEYS}
    faults = ['%s: empty once cleaned' % key for key in ('decision', 'follows', 'question') if not entry[key]] + [
        '%s: off the grammar: %s' % (key, entry[key][:40]) for key in RULE if not re.fullmatch(RULE[key], entry[key])]
    if faults:
        return 1, faults
    evidence = profile.load('.').values['evidence']
    store = os.environ.get('FACTORY_PLAN_HOME') or os.path.expanduser(evidence['root'])
    folder = os.path.join(os.path.dirname(os.path.join(store, evidence['tree'], evidence['plans'])), 'Decisions')
    if not os.path.isdir(folder):
        return 2, ['no Decisions folder']
    with open(os.path.join(folder, 'register.md'), 'a+', encoding='utf-8') as handle:  # append, and reading
        for tries in range(5):  # the lock: 5 tries, 0.2 s apart; then busy, nothing written
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.2 * (tries < 4))
        else:
            return 2, ['busy']
        handle.seek(0)
        text = handle.read()
        if text and not text.endswith('\n'):  # an append would glue onto the last line, and the new id be lost
            return 2, ['last line has no new line']
        old, day = latest(text), entry['date'].replace('-', '')
        kept = [id_ for id_, e in old.items() if (e['source'], e['question']) == (entry['source'], entry['question'])
                and (entry['question'] != 'none' or e['decision'] == entry['decision'])]  # once
        if kept:
            return 0, ['kept %s' % kept[0]]
        top = max([int(id_[-3:]) for id_ in old if id_[4:12] == day] or [0])
        if top == 999:  # the day's last id is taken
            raise ValueError('no id left on %s' % entry['date'])
        new = 'DEC-%s-%03d' % (day, top + 1)
        lines = [LINE % dict(entry, id=new[4:])] + [LINE % dict(e, id=id_[4:], **{'superseded by': new}) for id_, e in
                old.items() if entry['question'] != 'none' and e['question'] == entry['question'] and
                e['source'] != entry['source'] and e['superseded by'] == 'none']  # supersession: the old entry again
        flags = ['ADR candidate: %s: %s' % pair for pair in candidates(latest('\n'.join([text] + lines)))]
        flags = [flag for flag in flags if flag not in text.splitlines()]  # once an id and a reason
        handle.write('\n'.join(lines + flags) + '\n')  # one call, under the lock
        return 0, ['wrote %s' % new] + flags


def main(argv):
    try:
        if len(argv) != 2 or argv[0] != 'append':
            raise ValueError('usage: decision_register.py append ENTRY_FILE')
        fields, faults = entry_of(open(argv[1], encoding='utf-8').read())
        code, lines = (1, faults) if faults else add(fields)
    except (profile.Refusal, OSError, ValueError) as error:
        code, lines = 2, [error]
    print('\n'.join('register: %s' % line if code or n == 0 else line for n, line in enumerate(lines)),
          file=sys.stderr if code else sys.stdout)
    return code


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
