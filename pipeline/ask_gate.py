#!/usr/bin/env python3
"""ask_gate.py QUESTION_FILE, in a worktree (profile.load(".")): search the store before an owner question, print what
holds, append the run to the job's asked.md. Store: FACTORY_PLAN_HOME, else evidence.root expanded; jobs folder,
evidence.jobs. Question file: UTF-8, at most 16 KB (16384 bytes), `key: value` lines; blank and `#` lines skipped. Once:
question (3 to 300 characters, no control character), job (YYYY-MM-DD-, then letters, digits, `.`, `_`, `-`, no `..`),
keywords (2 to 8 terms), area ([a-z][a-z0-9-]{1,30}), scope (local, process, architecture). Optional: option (0 to 9
times, 1 to 200 characters), kind (once: a KIND, security, gate, release, irreversible, none). Anything else, an empty
value or a bad term: exit 1, one stderr line per fault. Terms: an ADR number, never an id; an id; a word (no stop word);
held whole, alone (no letter or digit before, no digit after), or as ADR-NNNN, ADR NNNN, a file name NNNN-; a page not
UTF-8: replacement characters. Groups, in order: (1) workspace pages (the store and its folders but the tree and the
jobs folder), (2) adr.dir, then ADRs beside the plans folder, (3) Decisions, (4) evidence.notes, else Notes, (5) Epics,
(6) the plans parent's own pages, then every other folder beside it, (7) each job's decide.md, (8) the jobs folder
itself; .md directly in a folder only, each folder once, absent skipped, the plans folder never. Covers (holds every
term): a bullet under a ## heading holding a year, in a group (1) page whose first # holds "owner"; or another job's
decide.md block (Owner decision: to the next, other than none, a non-empty Owner's answer:); never the asking job's own.
Owner-only: a kind other than none, a question word of OWNER_WORDS, a RESERVED act in the question; the reason is the
first of kind, word, act. The setup question (factory_detect.py, the act "the project list", before any job folder
exists) is owner-only by class; FACTORY_SETUP=owner-session is the owner's switch. Output: `match: <held>/<terms>
<path>` by group, held descending, path, at most 20, then `match: <N> more`; `answer: <path>` per answer in that order,
none when owner-only, which prints `owner-only: <reason>, always the owner's (pipeline/checks/owner_decision.py)`; one
`next: answered: <first answer>` or `next: ask: owner`; `empty: <term>` per term no page holds. Record: asked.md in the
job folder, one append before stdout: a blank line, ## ask <UTC time>, the question, kind, keywords, area, scope and
option lines, then each stdout line folded at 120 columns; an empty line stays one; never rewritten or read. An
answered run (never owner-only) then writes one register entry through decision_register.py (REGISTER, loaded by path),
prints, and appends to asked.md in a second append, one line: `register: wrote <id>`, `register: kept <id>`,
`register: skipped, no Decisions folder` (exit 0) or `register: not written: <reason>` (exit 2: refused, busy,
unreadable or not loadable). The printed outcome and the first entry stay, also when that second append fails (exit 2).
Exits: 0; 1, one stderr line per fault; 2, one stderr line when it cannot run; 1 and 2 print nothing else on stdout."""
import os, re, runpy, sys, textwrap, time, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # pipeline/: the profile loader

import profile  # noqa: E402

OWNER_DECISION = os.path.join(HERE, 'checks', 'owner_decision.py')  # KINDS and RESERVED: the owner-only lists
REGISTER = os.path.join(HERE, 'decision_register.py')  # loaded by path: an answered run's register entry
REQUIRED, OTHER_KINDS = 'question job keywords area scope'.split(), 'security gate release irreversible none'.split()
RULE = {'question': lambda v: 3 <= len(v) <= 300 and not any(unicodedata.category(c) == 'Cc' for c in v),
        'job': lambda v: re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}-[A-Za-z0-9._-]+', v) and '..' not in v,
        'area': lambda v: re.fullmatch(r'[a-z][a-z0-9-]{1,30}', v), 'option': lambda v: 1 <= len(v) <= 200,
        'scope': lambda v: v in ('local', 'process', 'architecture')}
ADR, ID, WORD, YEAR = (re.compile(p) for p in
                       (r'ADR-[0-9]{4}', r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+', r'[a-z0-9]{3,}', r'20[0-9]{2}'))
STOP = ('the', 'and', 'for', 'with', 'from', 'into', 'that', 'this', 'not', 'are', 'its', 'has', 'was', 'when', 'then',
        'than', 'which', 'what', 'should', 'would', 'could', 'owner', 'decision', 'question', 'answer', 'default',
        'plan', 'packet', 'job')
OWNER_WORDS = ('security', 'secret', 'secrets', 'credential', 'credentials', 'password', 'login', 'physical', 'outward',
               'scope', 'gate', 'gates', 'release', 'releases', 'releasing', 'irreversible', 'delete', 'deleting',
               'force', 'spend', 'merge', 'merging')
words = lambda text: set(re.findall(r'[a-z0-9]+', text.lower()))
FOLD = dict(subsequent_indent='  ', break_long_words=False, break_on_hyphens=False)  # textwrap.wrap's, at 120 columns


def tell(code, lines):
    sys.stderr.write(''.join('ask_gate: %s\n' % ' '.join(str(line).split()) for line in lines))
    return code  # 2: one line, cannot run; 1: one per fault; nothing on stdout either way


def held(term, text, name=''):
    if ADR.fullmatch(term):  # ADR-NNNN or ADR NNNN in the text, or a file name NNNN-
        return bool(re.search('adr[- ]%s' % term[-4:], text, re.I) or name.startswith(term[-4:] + '-'))
    if ID.fullmatch(term):
        return re.search(r'(?<![A-Za-z0-9])%s(?![0-9])' % term, text) is not None  # alone: no letter or digit before
    return term in words(text)  # a word whole: gate is not held by gates


def term_is(term):  # an ADR number, never an id; else an id with a digit, to 40 characters; else a word, no stop word
    return bool(ADR.fullmatch(term) or (ID.fullmatch(term) and len(term) <= 40 and any(c.isdigit() for c in term))
                or (WORD.fullmatch(term) and not term.isdigit() and term not in STOP))


def read_question(raw, kinds):
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return {}, ['the file is not UTF-8']
    fields, faults = {}, ['the file is over 16 KB'] * (len(raw) > 1 << 14)  # 16384 bytes: the most
    for number, line in enumerate(text.splitlines(), 1):
        key, sep, value = line.partition(':')
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if not sep or key not in REQUIRED + ['option', 'kind']:
            faults.append('line %d is not key: value' % number)
        elif (key != 'option' and fields.get(key)) or not value.strip():
            faults.append('%s: repeated' % key if key != 'option' and fields.get(key) else '%s: empty' % key)
        else:
            fields.setdefault(key, []).append(value.strip())
    faults += ['%s: missing' % key for key in REQUIRED if not fields.get(key)]
    for key, values in fields.items():
        faults += ['%s: off the grammar: %s' % (key, value[:40]) for value in values if (
            key in RULE and not RULE[key](value) or key == 'kind' and value not in kinds)]
    faults += ['option: more than 9'] * (len(fields.get('option', [])) > 9)
    terms = (fields.get('keywords') or [''])[0].split()
    faults += ['keywords: %d terms, 2 to 8' % len(terms)] * ('keywords' in fields and not 2 <= len(terms) <= 8)
    faults += ['keywords: %s is not a term' % term for term in terms if not term_is(term)]
    fields.update(keywords=terms, option=fields.get('option', []))
    return dict((key, values if key in ('keywords', 'option') else values[0]) for key, values in fields.items()), faults


def covering(group, text, path, asking):
    """The parts of a page that may cover: group (1), its dated bullets; group (7), its answered blocks, another job."""
    lines = text.splitlines()
    if group == 1:
        bullets, dated, current = [], False, None  # current: [a bullet's text, whether it opened under a year]
        for line in lines:
            if line.startswith('## '):
                dated = YEAR.search(line) is not None
            if line.startswith('- '):
                bullets.append(current := [line, dated])
            elif current and line[:1].isspace() and line.strip():
                current[0] += ' ' + line.strip()  # its indented lines
            else:
                current = None
        title = next((line for line in lines if line.startswith('# ')), '')  # the first # heading must hold "owner"
        return [bullet for bullet, under in bullets if under] if 'owner' in words(title) else []
    if group != 7 or os.path.basename(os.path.dirname(path)) == asking:  # the asking job's own never covers
        return []
    starts = [n for n, line in enumerate(lines) if line.startswith('Owner decision:')] + [len(lines)]
    value = lambda line: line.split(':', 1)[1].strip()  # the text after a line's key
    return ['\n'.join(lines[a:b]) for a, b in zip(starts, starts[1:]) if value(lines[a]).lower().rstrip('.') != 'none'
            and any(value(line) for line in lines[a:b] if line.startswith("Owner's answer:"))]


def answer_of(group, text, path, part):  # a covering part's (decision, follows), the register entry's
    lines = text.splitlines()
    if group == 7:  # another job's decision: its Owner's answer: value, and its job folder
        value = next(l[15:].strip() for l in part.splitlines() if l.startswith("Owner's answer:") and l[15:].strip())
        return value, "owner's answer: %s" % os.path.basename(os.path.dirname(path))
    at = next(n for n, l in enumerate(lines) if l.startswith('- ') and part.startswith(l))  # the bullet's own line
    return part[2:], 'owner direction: ' + next(l[3:] for l in reversed(lines[:at]) if l.startswith('## '))


def pages(store, plans, jobs, values):
    evidence, parent, found, read = values['evidence'], os.path.dirname(plans), [], set()
    tree, beside = os.path.join(store, evidence['tree']), lambda name: os.path.join(parent, name)

    def under(folder, skip):
        return [os.path.join(folder, name) for name in sorted(os.listdir(folder))
                if os.path.isdir(os.path.join(folder, name)) and os.path.join(folder, name) not in skip]

    rows = [(1, store, store, None)] + [(1, p, store, None) for p in under(store, (tree, jobs))]
    rows += [(2, values['adr']['dir'], '.', None)] * bool(values['adr']['dir'])
    rows += [(g, beside(n), store, None) for g, n in ((2, 'ADRs'), (3, 'Decisions'), (5, 'Epics'))]
    rows += [(4, os.path.join(tree, evidence['notes']) if evidence['notes'] else beside('Notes'), store, None)]
    rows += [(6, parent, store, None)] + [(6, p, store, None) for p in under(parent, (plans, jobs))]
    rows += [(7, p, store, 'decide.md') for p in under(jobs, ())] + [(8, jobs, store, None)]
    for group, full, base, only in rows:
        if os.path.isdir(full) and full not in read:  # a named folder that is absent is skipped; each read once
            read.add(full)
            found.extend((group, os.path.relpath(os.path.join(full, n), base), os.path.join(full, n))
                         for n in ([only] if only else sorted(os.listdir(full))) if n.endswith('.md')
                         and not n.startswith('.') and os.path.isfile(os.path.join(full, n)))
    return found


def run(fields, checker):
    values = profile.load('.').values
    evidence = values['evidence']
    if not evidence['jobs']:
        return tell(2, ['evidence.jobs is empty'])
    store = os.environ.get('FACTORY_PLAN_HOME') or os.path.expanduser(evidence['root'])
    plans, jobs = os.path.join(store, evidence['tree'], evidence['plans']), os.path.join(store, evidence['jobs'])
    job = os.path.join(jobs, fields['job'])
    for folder in (job, os.path.dirname(plans)):
        if not os.path.isdir(folder):
            return tell(2, ['%s is missing' % folder])
    terms, question, kind = fields['keywords'], fields['question'], fields.get('kind', 'none')
    acts = (a for a in checker['RESERVED'] if re.sub(r'^(a|the) ', '', a.lower()) in question.lower())
    reasons = ['kind ' + kind] * (kind != 'none') + ['word ' + w for w in OWNER_WORDS if w in words(question)]
    reason = reasons[0] if reasons else next(('act ' + a for a in acts), None)
    matches, answers, held_any = [], [], set()
    for group, shown, path in pages(store, plans, jobs, values):
        with open(path, encoding='utf-8', errors='replace') as handle:
            text = handle.read()
        hits = [term for term in terms if held(term, text, os.path.basename(path))]
        held_any.update(hits)
        if hits:
            matches.append((group, -len(hits), shown))
            answers += [(group, -len(hits), shown, answer_of(group, text, path, p)) for p in covering(
                group, text, path, fields['job']) if all(held(term, p) for term in terms)][:1]
    matches, answers = sorted(matches), sorted(answers)
    lines = ['match: %d/%d %s' % (-count, len(terms), shown) for _, count, shown in matches[:20]]
    lines += ['match: %d more' % (len(matches) - 20)] * (len(matches) > 20)
    lines += ["owner-only: %s, always the owner's (pipeline/checks/owner_decision.py)" % reason] if reason else [
        'answer: ' + a[2] for a in answers]  # owner-only: never answered, its matches still printed
    lines.append('next: answered: ' + answers[0][2] if answers and not reason else 'next: ask: owner')
    lines += ['empty: %s' % term for term in terms if term not in held_any]
    entry = ['', '## ask ' + time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime()), 'question: %s' % question,
             'kind: %s' % kind, 'keywords: %s' % ' '.join(terms), 'area: %s' % fields['area'],
             'scope: %s' % fields['scope']] + ['option: %s' % o for o in fields['option']] + lines
    fold = lambda line: textwrap.wrap(line, 120, **FOLD) or ['']  # an empty line stays one: textwrap.wrap('') is []
    with open(os.path.join(job, 'asked.md'), 'a', encoding='utf-8') as handle:  # one append, before stdout
        handle.write('\n'.join([part for line in entry for part in fold(line)]) + '\n')
    print('\n'.join(lines))
    if not answers or reason:  # an ask run, or an owner-only run: no register entry
        return 0
    try:  # an answered run: one entry; whatever the register does, the printed outcome and the first entry stand
        code, said = runpy.run_path(REGISTER)['add'](dict(
            date=time.strftime('%Y-%m-%d', time.gmtime()), area=fields['area'], scope=fields['scope'], overrulable='no',
            decision=answers[0][3][0], follows=answers[0][3][1], source=answers[0][2], question=question))
    except Exception as error:  # noqa: BLE001  a module loaded by path may raise anything: the outcome stands
        code, said = 2, [error]
    if said == ['no Decisions folder']:
        code, said = 0, ['skipped, no Decisions folder']
    elif code:  # refused (1), busy, unreadable or not loadable (2): exit 2
        code, said = 2, ['not written: %s' % said[0]]
    print(line := 'register: ' + said[0])
    try:
        with open(os.path.join(job, 'asked.md'), 'a', encoding='utf-8') as handle:  # the second append
            handle.write('\n'.join(fold(line)) + '\n')  # folded as every line of the record
    except OSError as error:
        return tell(2, ['the register line was not appended to asked.md, %s (%s)' % (line, error)])
    return code


def main(argv):
    """Exit status: 0 printed; 1 the question file is malformed, one stderr line per fault; 2 cannot run, one line."""
    try:
        if len(argv) != 1:
            return tell(2, ['usage: ask_gate.py QUESTION_FILE'])
        checker = runpy.run_path(OWNER_DECISION)
        with open(argv[0], 'rb') as handle:
            fields, faults = read_question(handle.read(), checker['KINDS'] + tuple(OTHER_KINDS))
        if faults:
            return tell(1, faults)
        return run(fields, checker)
    except (profile.Refusal, OSError, SyntaxError, ValueError, AttributeError) as error:
        return tell(2, [error])


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
