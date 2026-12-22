#!/usr/bin/env python3
"""plan_labels.py: check that a plan, a job or attempt name and a branch carry a plain label, never a bare code.

  plan_labels.py --kinds WORDS (--plan FILE --plain-names on|off [--policy FILE] [--plans DIR] [--bare-code-limit N]
                                [--not-codes WORDS] [--commit-policy FILE] [--pinned FILE]
                                | --name NAME | --branch NAME | --current [--worktree DIR]
                                | (--title TEXT | --subject TEXT | --body FILE) --plain-names on|off
                                  [--not-codes WORDS] [--commit-policy FILE])
  plan_labels.py --profile-at COMMIT --worktree DIR (--title TEXT | --subject TEXT | --body FILE)

WORDS are the kind words (`checks.label_kinds`: lower-case words of letters and digits, space separated); none is
held here. A label is a kind word, then two or more words joined by `-`, each `[a-z][a-z0-9]*`, at least two of them
letters only: `fix-slug-never-guessed`. A title or packet heading is `<label>` or `<label>: <text>`; a requirement
row's second cell starts `<label>: `. --plan refuses a plan whose title (`# ID — ...`), any packet heading
(`### ID — ...`) or any requirement row (`| REQ-X-NN | ...`) lacks a label, or whose first mention of its plan id, a
packet id or a requirement id (outside the front matter and code fences) is on a line without that code's label;
the codes are read from the plan, never listed here. --name refuses a job or attempt name (an optional `YYYY-MM-DD-`
prefix) that is no label; --branch and --current (the branch checked out in --worktree, default here) refuse a
branch that is not `<kind>/<description>`, one slash. A `\\r` in a plan and a fence that never closes are faults.
With --plain-names on, --plan reads every mention of a code, not the first alone (the full rule, plan section 6 of
the plain-names plan): a plan, packet or requirement id, a code of the shapes the policy (--policy, required) gives
a packet id and a plan id, a requirement id, or a ledger row (`A-B-001`), whether the plan's own or foreign. A code is
plain only beside its own label on the line, or alone in one bracket after two plain words (`the scheduler (PD2)`);
a table row and a `Readiness`, `Test oracle`, `Requirements` or `Dependencies` field are lines like any other. More
bare codes than --bare-code-limit (default 0) are faults. A word of --not-codes is plain text (matched whole and in
its exact case, or in either case when --commit-policy holds a lower-case `subject-case`). A label with a part that
is a code, a packet id the newest revision of another plan of --plans already uses (a superseded revision
claims none), a --not-codes word that is a packet id of the plan or of a newest revision of any plan of --plans, and
a comma inside a plain name of `Requirements` or `Dependencies` are faults. A plan whose
sha256 is a line of the pinned list (--pinned, default plain_names_legacy.txt beside this file) keeps the
first-mention rule. --plain-names off prints one line saying a reviewed profile turned the checks off, and exits 0.
The PR text check (--title, --subject, --body) reads one pull request title, one commit subject or one pull request
body, with no plan and no policy, so its code shapes are fixed (`TEXT_CODE`: a requirement id, a ledger row, or a short
code such as `PD3`, `M5a` or `KA2a`; `python3`, `sha256` and `utf8` are words). A title or subject (one line, no
control character) needs two or more words of letters only besides its `type(scope): ` and its codes, and a code, in
either case, only in one bracket of codes that ends it; the release merge subject is exempt in --subject. A body is
read line by line (a fenced block is not read, a `\\r` before a line end is dropped): a code is plain only alone in one
bracket after a plain word, or as a `### ID — ` heading id. A --not-codes word is plain text. Pass a text that starts
with `-` as `--title=TEXT`. --profile-at COMMIT (40-hex) --worktree DIR takes the kinds, the switch and the not-codes
from the profile at that commit (`profile.py` is imported only then), and the commit policy file from --worktree
(skipped when missing); it is refused beside --kinds, --plain-names, --not-codes and --commit-policy, and a profile
with no label kinds checks nothing. Standard library and `git` only; no home, no network.

Exits: 0 (one OK line on stdout); 1 (one line on stderr per fault, `line N: ...`, after the whole input is read);
2 the check cannot run: empty or malformed kinds, an unreadable plan, policy, plans folder or pinned list, no option or
two, a detached HEAD, a body or commit policy that cannot be read, a profile that cannot be read.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

WORD = re.compile(r'[a-z][a-z0-9]*')
LETTERS = re.compile(r'[a-z]+')
LABEL = re.compile(r'[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)+')
DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}-')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
TITLE = re.compile(r'^# (\S+) \u2014 (.*)$')
HEADING = re.compile(r'^### (\S+) \u2014 (.*)$')
ROW = re.compile(r'^\| (REQ-[A-Z0-9]+-[0-9]{2,3}) \| (.*)$')
FIELD = re.compile(r'^\s*[-*] \*\*(Requirements|Dependencies):\*\* (.*)$')
BRACKET = re.compile(r'\(([^()]*)\)')
PLAIN_WORD = re.compile(r'(?<![A-Za-z0-9_-])[A-Za-z]{2,}\s*$')
TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
DIGEST = re.compile(r'[0-9a-f]{64}')
REVISION = re.compile(r'(?m)^revision: r([0-9]+)$')
REQUIREMENT_ID = r'REQ-[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]+'
LEDGER_ROW = r'[A-Z]+-[A-Z]+-[0-9]{3}'
SHORT = r'[A-Za-z]{1,2}[0-9]+[A-Za-z]?|(?-i:[A-Z]{3,5}[0-9]+[a-z]?)'
TEXT_CODE = re.compile(r'(?<![A-Za-z0-9_-])(?:%s|%s|%s)(?![A-Za-z0-9_-])' % (REQUIREMENT_ID, LEDGER_ROW, SHORT),
                       re.IGNORECASE)
TITLE_SCOPE = re.compile(r'^[A-Za-z]+\([^()\s]+\)!?: ')
HEADER = re.compile(r'^[A-Za-z]+(?:\([^()]*\))?!?: ')
TRAILING = re.compile(r'\(([^()]*)\)\s*\Z')
PLAIN_WORDS = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]{2,}(?![A-Za-z0-9_])')
CONTROL = re.compile(r'[\x00-\x1f\x7f]')
RELEASE_SUBJECT = "Merge branch 'next' into main for release"
MAX_LIMIT = 1000
MAX_BODY = 1 << 20  # a pull request body is far smaller (GitHub's limit is 65536 characters)
PINNED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'plain_names_legacy.txt')
OFF_LINE = 'Plain names: a reviewed profile turned the checks off (checks.plain_names = "off")'


def parse_kinds(text):
    """The kind words of TEXT; ValueError when there are none or one is not `[a-z][a-z0-9]*`."""
    words = text.split(' ')
    words = [word for word in words if word]
    if not words:
        raise ValueError('the kind words are empty')
    for word in words:
        if not WORD.fullmatch(word):
            raise ValueError('a kind word is lower-case letters and digits, starting with a letter: %r' % word)
    return tuple(words)


def is_label(text, kinds):
    """Whether the whole of TEXT is a label of the grammar."""
    if not LABEL.fullmatch(text):
        return False
    kind, *words = text.split('-')
    return kind in kinds and len(words) >= 2 and sum(1 for word in words if LETTERS.fullmatch(word)) >= 2


def label(text, kinds):
    """The label at the start of TEXT (alone, or before `: `), or None."""
    found = LABEL.match(text)
    if not found or text[found.end():] not in ('',) and not text[found.end():].startswith(':'):
        return None
    return found[0] if is_label(found[0], kinds) else None


def check_name(name, kinds):
    """The faults of a job or attempt NAME: a list of `(line, fault)`."""
    body = name[len(DATE.match(name)[0]):] if DATE.match(name) else name
    if is_label(body, kinds):
        return []
    return [(1, 'name %r is not `<kind>-<word>-<word>...` with a kind of %s and two or more plain words'
             % (name, ' '.join(kinds)))]


def check_branch(branch, kinds):
    """The faults of a BRANCH name: it is `<kind>/<description>`, one slash, the description two or more words."""
    kind, slash, description = branch.partition('/')
    if slash and '/' not in description and kind in kinds and is_label(kind + '-' + description, kinds):
        return []
    return [(1, 'branch %r is not `<kind>/<word>-<word>...` with a kind of %s and two or more plain words'
             % (branch, ' '.join(kinds)))]


def _blank(lines, front=True):
    """LINES with the front matter (when FRONT) and every fenced block (markers included) blanked, and the faults of
    a fence."""
    kept, faults, opened = list(lines), [], None
    if front and kept and kept[0] == '---':
        for number in range(1, len(kept)):
            if kept[number] == '---':
                kept[:number + 1] = [''] * (number + 1)
                break
    for number, line in enumerate(lines):
        match = FENCE.match(line) if kept[number] != '' or opened else None
        if opened is None and match and not (match[1][0] == '`' and '`' in match[2]):
            opened = (number, match[1])
        elif opened and match and match[1][0] == opened[1][0] and len(match[1]) >= len(opened[1]) \
                and not match[2].strip():
            kept[opened[0]:number + 1] = [''] * (number + 1 - opened[0])
            opened = None
    if opened:
        faults.append((opened[0] + 1, 'a code fence never closes'))
        kept[opened[0]:] = [''] * (len(kept) - opened[0])
    return kept, faults


class Rules:
    """What the full rule reads: the code shapes of a policy, the limit, the words that are no codes, the plans."""

    def __init__(self, shapes, limit=0, not_codes=(), lower=False, plans=None):
        self.shapes, self.limit, self.lower = shapes, limit, lower
        self.plans = plans or {}  # packet id -> the other plan id that uses it
        self.not_codes = frozenset(word.lower() if lower else word for word in not_codes)

    def exempt(self, word):
        return (word.lower() if self.lower else word) in self.not_codes


class Shapes:
    """The code shapes of a plan policy (`plan.id`, `plan.heading`, `plan.section`) and the two shapes of the tool."""

    def __init__(self, policy):
        try:
            plan = policy['plan']
            self.id_text, self.heading_text, self.section_text = plan['id'], plan['heading'], plan['section']
            plan_id = re.fullmatch(r'\(\?m\)\^id: \((.*)\)\$', self.id_text)[1]
            packet = re.fullmatch(r'\(\?m\)\^### \((.*)\) \u2014 ', self.heading_text)[1]
            self.id, self.heading = re.compile(self.id_text), re.compile(self.heading_text)
            self.section = re.compile(self.section_text)
            self.code = re.compile(r'(?<![A-Za-z0-9_-])(?:%s)(?![A-Za-z0-9_-])' % '|'.join(
                (plan_id, REQUIREMENT_ID, LEDGER_ROW, packet)))
            self.part = re.compile(packet, re.IGNORECASE)
        except (KeyError, TypeError, IndexError, re.error):
            raise ValueError('the policy holds no usable plan.id, plan.section and plan.heading') from None

    def packets(self, text):
        """The packet ids of a plan TEXT: the headings of its packet section (the whole text without one)."""
        found = self.section.search(text)
        return self.heading.findall(found[0] if found else text)


def read_shapes(path):
    try:
        with open(path, 'rb') as handle:
            return Shapes(json.loads(handle.read().decode('utf-8')))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        if isinstance(error, ValueError) and str(error).startswith('the policy holds'):
            raise
        raise ValueError('the policy %s cannot be read: %s' % (path, error)) from None


def lower_case_subjects(path):
    """Whether the commit policy at PATH (a JSON file) holds `subject-case` at level 2 as lower-case."""
    try:
        with open(path, 'rb') as handle:
            rules = json.loads(handle.read().decode('utf-8')).get('rules', {})
    except (OSError, UnicodeDecodeError, ValueError, AttributeError) as error:
        raise ValueError('the commit policy %s cannot be read: %s' % (path, error)) from None
    if not isinstance(rules, dict):
        raise ValueError('the commit policy %s holds `rules` that is not an object' % path)
    rule = rules.get('subject-case')
    return isinstance(rule, list) and len(rule) == 3 and rule[0] == 2 and rule[2] == 'lower-case'


def revision(text):
    """The number of the first `revision: rN` line of TEXT; None when there is none or it is over 18 digits (a file
    whose revision cannot be read is never taken for a superseded one)."""
    found = REVISION.search(text)
    return int(found[1]) if found and len(found[1]) <= 18 else None


def read_plans(folder, shapes, own):
    """The packet ids of the plans of FOLDER but the plans of id OWN: a dict packet id -> its plan id. Of each plan id
    only the files that may be in force are read: the highest revision (every file that shares it) and any file with
    no readable revision."""
    try:
        names = sorted(name for name in os.listdir(folder) if name.endswith('.md'))
        plans = []  # (plan id, revision, packet ids)
        for name in names:
            with open(os.path.join(folder, name), 'rb') as handle:
                text = handle.read().decode('utf-8')
            plan = shapes.id.search(text)
            if plan and plan[1] != own:
                plans.append((plan[1], revision(text), shapes.packets(text)))
        newest = {}
        for plan, number, _ in plans:
            if number is not None:
                newest[plan] = max(number, newest.get(plan, number))
        found = {}
        for plan, number, packets in plans:
            if number is None or number == newest[plan]:
                for packet in packets:
                    found.setdefault(packet, plan)
        return found
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError('the plans folder %s cannot be read: %s' % (folder, error)) from None


def read_pinned(path):
    """The sha256 values of the pinned list at PATH, one per line; ValueError for a line that is not one."""
    try:
        with open(path, encoding='utf-8') as handle:
            lines = [line.strip() for line in handle.read().split('\n') if line.strip()]
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError('the pinned list %s cannot be read: %s' % (path, error)) from None
    for line in lines:
        if not DIGEST.fullmatch(line):
            raise ValueError('the pinned list %s holds a line that is no sha256: %r' % (path, line))
    return frozenset(lines)


def parse_limit(text):
    if not re.fullmatch(r'[0-9]+', text) or int(text) > MAX_LIMIT:
        raise ValueError('--bare-code-limit is a whole number from 0 to %d: %r' % (MAX_LIMIT, text))
    return int(text)


def parse_words(text):
    words = text.split()
    for word in words:
        if not TOKEN.fullmatch(word):
            raise ValueError('a --not-codes word holds letters, digits, dot, underscore and hyphen: %r' % word)
    return words


def _plain(number, line, span, labels, rules, own):
    """Whether the code at SPAN of LINE (the NUMBER-th) is written in a place that keeps a code plain: the id of a
    title, a packet heading or a requirement row; one bracket of codes after a plain word; or a line that holds its own
    label."""
    for pattern, group in ((TITLE, 1), (HEADING, 1), (ROW, 1)):
        found = pattern.match(line)
        if found and found.span(group) == span and (pattern is not TITLE or number == own):
            return True
    word = line[span[0]:span[1]]
    if labels.get(word) and labels[word] in line:
        return True
    for bracket in BRACKET.finditer(line):
        inside = bracket.span(1)
        if inside[0] <= span[0] and span[1] <= inside[1] and PLAIN_WORD.search(line[:bracket.start()]) \
                and not re.sub(r'[\s,;/]+', '', rules.shapes.code.sub('', bracket[1])):
            return True
    return False


def _fields(kept, rules):
    """The faults of the `Requirements` and `Dependencies` fields: an item that is a plain name with no code in its
    bracket is a plain name cut by a comma (the validator splits a field on `, `)."""
    faults = []
    for number, line in enumerate(kept):
        field = FIELD.match(line)
        for item in (field[2].split(', ') if field else ()):
            if item.strip() not in ('', 'none') and not rules.shapes.code.search(item):
                faults.append((number + 1, 'a comma inside a plain name of %s: %r holds no code, and the validator '
                               'splits the field on `, `' % (field[1], item.strip())))
    return faults


def _label_parts(kept, kinds, rules):
    """The faults of a label with a code for a part (`g3`, `pb1`): the first word of a title, heading or row cell."""
    faults = []
    for number, line in enumerate(kept):
        found = TITLE.match(line) or HEADING.match(line) or ROW.match(line)
        cell = LABEL.match(found[2]) if found else None
        if cell and found[2][cell.end():cell.end() + 1] in ('', ':'):
            codes = [part for part in cell[0].split('-') if rules.shapes.part.fullmatch(part)]
            if codes:
                faults.append((number + 1, 'the label %s has a part that is a code (%s): write plain words'
                               % (cell[0], ' '.join(codes))))
    return faults


def _mentions(kept, labels, own, rules):
    """The faults of the full rule: every mention of a code that is not written in a plain place, all of them when
    there are more than the limit."""
    bare = []
    for number, line in enumerate(kept):
        for found in rules.shapes.code.finditer(line):
            if not rules.exempt(found[0]) and not _plain(number, line, found.span(), labels, rules, own):
                bare.append((number + 1, 'the code %s is bare: put its label beside it, or the code alone in one '
                             'bracket after plain words' % found[0]))
    return bare if len(bare) > rules.limit else []


def _packets(kept, rules):
    """The faults of a packet id that another plan already uses."""
    return [(number + 1, 'the packet %s is already a packet of %s: a plan\'s packet ids are its own'
             % (found[1], rules.plans[found[1]]))
            for number, line in enumerate(kept) for found in [HEADING.match(line)] if found and found[1] in rules.plans]


def check_plan(text, kinds, rules=None):
    """The faults of a plan TEXT: a list of `(line, fault)`, in line order. With RULES the full rule reads every
    mention of a code; without, only the first mention of each code needs its label."""
    lines = text.split('\n')
    faults = [(number + 1, 'a carriage return (\\r): the plan must use \\n line ends')
              for number, line in enumerate(lines) if '\r' in line]
    if faults:
        return faults
    kept, faults = _blank(lines)
    codes = {}  # code -> (its label, or None)
    title = next((number for number, line in enumerate(kept) if line.startswith('# ')), None)
    if title is None or not TITLE.match(kept[title]):
        faults.append((1 if title is None else title + 1, 'no title of the form `# ID \u2014 <label>: text`'))
    for number, line in enumerate(kept):
        match = (TITLE.match(line) if number == title else None) or HEADING.match(line)
        cell = match[2] if match else None
        if not match:
            match = ROW.match(line)
            cell = match[2] if match else None
            kind = 'requirement row'
        else:
            kind = 'title' if number == title else 'packet heading'
        if not match:
            continue
        found = label(cell, kinds)
        if found is None or (kind == 'requirement row' and not cell.startswith(found + ': ')):
            faults.append((number + 1, '%s %s has no plain label (`<kind>-<word>-<word>`, then `: text`)'
                           % (kind, match[1])))
            found = None
        codes.setdefault(match[1], found)
    if rules:
        labelled = {code: found for code, found in codes.items() if found}
        faults += _mentions(kept, labelled, title, rules) + _fields(kept, rules) + _packets(kept, rules)
        faults += _label_parts(kept, kinds, rules)
        return sorted(set(faults))
    for code, found in codes.items():
        mention = re.compile(r'(?<![A-Za-z0-9_-])' + re.escape(code) + r'(?![A-Za-z0-9_-])')
        first = next((number for number, line in enumerate(kept) if mention.search(line)), None)
        if found and first is not None and found not in kept[first]:
            faults.append((first + 1, 'the first mention of %s has no label: write %s beside it' % (code, found)))
    return sorted(set(faults))


class TextShapes:
    """The code shapes of the PR text check, which has no plan policy: all `_plain` reads."""
    code = TEXT_CODE


def check_header(text, rules):
    """The faults of a pull request title or a commit subject TEXT: one line; a code only in the one bracket that ends
    it; two or more plain words besides its `type(scope): ` and its codes."""
    if text == RELEASE_SUBJECT:
        return []
    if CONTROL.search(text):
        return [(1, 'the text is not one line of printable characters')]
    tail, faults = TRAILING.search(text), []
    bare = [found[0] for found in TEXT_CODE.finditer(text) if not rules.exempt(found[0]) and not (
        tail and tail.start(1) <= found.start() and found.end() <= tail.end(1)
        and _plain(0, text, found.span(), {}, rules, None))]
    if bare:
        faults.append((1, 'the code %s is bare: write plain words, and a code only in one bracket of codes that ends '
                       'the text' % ' '.join(bare)))
    if len(PLAIN_WORDS.findall(TEXT_CODE.sub(' ', HEADER.sub('', text, count=1)))) < 2:
        faults.append((1, 'the text needs two or more plain words (letters only) besides its type, scope and codes'))
    return faults


def check_body(text, rules):
    """The faults of a pull request body TEXT: every code not written in a plain place (a fenced block is not read)."""
    kept, faults = _blank(text.replace('\r\n', '\n').split('\n'), front=False)
    for number, line in enumerate(kept):
        for found in TEXT_CODE.finditer(line):
            if not rules.exempt(found[0]) and not _plain(number, line, found.span(), {}, rules, None):
                faults.append((number + 1, 'the code %s is bare: put it alone in one bracket after plain words'
                               % found[0]))
    return sorted(faults)


def profile_settings(commit, worktree):
    """(label kinds, plain-names switch, not-codes, commit policy path or None) of the profile at COMMIT of
    WORKTREE's repository, and nothing else. `profile.py` is imported here only; ValueError when it cannot be read."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import profile  # noqa: E402  (beside this file's folder: not the standard library's profiler)
    try:
        checks = profile.load_at(worktree, commit)[0]['checks']
    except (profile.Refusal, OSError) as error:
        raise ValueError('the profile at %s cannot be read: %s' % (commit, error)) from None
    policy = os.path.join(worktree, checks['commit_policy']) if checks['commit_policy'] else None
    return checks['label_kinds'], checks['plain_names'], checks['not_codes'], \
        policy if policy and os.access(policy, os.R_OK) else None


def current(worktree):
    """The branch checked out in WORKTREE (or here)."""
    argv = ['git'] + (['-C', worktree] if worktree else []) + ['symbolic-ref', '--quiet', '--short', 'HEAD']
    try:
        done = subprocess.run(argv, capture_output=True, check=False)
    except OSError as error:
        raise ValueError('git cannot run: %s' % error) from None
    name = done.stdout.decode('utf-8', 'replace').strip()
    if done.returncode or not name:
        raise ValueError('no branch is checked out in %s (a detached HEAD, or not a repository)' % (worktree or 'here'))
    return name


def check_plan_bytes(raw, kinds, policy, plans=None, limit=0, not_codes=(), lower=False, pinned=PINNED):
    """The faults of a plan's bytes RAW under the settings of a reviewed profile: the first-mention rule for a plan
    whose sha256 is in the pinned list at PINNED, the full rule for any other. POLICY and PLANS are paths (the plan
    policy, and a folder of plans or None); ValueError when one cannot be read or a not-codes word is a packet id."""
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError('the plan cannot be read: %s' % error) from None
    shapes = read_shapes(policy)
    if hashlib.sha256(raw).hexdigest() in read_pinned(pinned):
        return check_plan(text, kinds)
    own = shapes.id.search(text)
    taken = read_plans(plans, shapes, own and own[1]) if plans is not None else {}
    for word in not_codes:
        if word.lower() in {packet.lower() for packet in list(taken) + shapes.packets(text)}:
            raise ValueError('a not-codes word is a packet id of a plan: %s' % word)
    return check_plan(text, kinds, Rules(shapes, limit, not_codes, lower, taken))


def read_body(path):
    """The text of the pull request body at PATH (UTF-8, at most MAX_BODY bytes); ValueError when it cannot be read."""
    try:
        with open(path, 'rb') as handle:
            raw = handle.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise ValueError('over %d bytes' % MAX_BODY)
        return raw.decode('utf-8')
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise ValueError('the body cannot be read: %s' % error) from None


def check_text(args, texts):
    """The faults of the one text of ARGS (a title, a subject or a body path), or None when the switch is off or the
    profile sets no label kinds (one line is printed then)."""
    if args.profile_at is not None:
        kinds, args.plain_names, args.not_codes, args.commit_policy = profile_settings(args.profile_at, args.worktree)
        if not kinds.split():
            print('Plain names: the profile at %s sets no label kinds, so nothing is checked' % args.profile_at)
            return None
        args.kinds = kinds
    elif args.kinds is None:
        raise ValueError('a text needs --kinds (checks.label_kinds of the reviewed profile)')
    parse_kinds(args.kinds)
    if args.plain_names is None:
        raise ValueError('a text needs --plain-names on or off (checks.plain_names of the reviewed profile)')
    if args.plain_names == 'off':
        print(OFF_LINE)
        return None
    lower = lower_case_subjects(args.commit_policy) if args.commit_policy else False
    rules = Rules(TextShapes, 0, parse_words(args.not_codes or ''), lower)
    if args.body is not None:
        return check_body(read_body(texts[0]), rules)
    faults = check_header(texts[0], rules)
    if args.title is not None and texts[0] != RELEASE_SUBJECT and not TITLE_SCOPE.match(texts[0]):
        faults.append((1, 'the title needs a scope: write `type(scope): words`'))
    return faults


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--kinds', help='the kind words (checks.label_kinds)')
    parser.add_argument('--plan', help='a plan file')
    parser.add_argument('--name', help='a job or attempt name')
    parser.add_argument('--branch', help='a branch name')
    parser.add_argument('--current', action='store_true', help='the branch checked out here')
    parser.add_argument('--title', help='a pull request title (a text that starts with `-`: --title=TEXT)')
    parser.add_argument('--subject', help='a commit subject')
    parser.add_argument('--body', help='a file holding a pull request body')
    parser.add_argument('--profile-at', help='with a text: the commit (40-hex) whose profile gives the settings')
    parser.add_argument('--worktree', help='with --current: the folder to read the branch from; with --profile-at: '
                        'the repository, and the commit policy file\'s folder')
    parser.add_argument('--plain-names', choices=('on', 'off'), help='with --plan or a text: checks.plain_names')
    parser.add_argument('--policy', help='with --plan: the plan policy (admission-policy.json)')
    parser.add_argument('--plans', help='with --plan: a folder of plans whose packet ids this plan may not use')
    parser.add_argument('--bare-code-limit', help='with --plan: checks.bare_code_limit (default 0)')
    parser.add_argument('--not-codes', help='with --plan or a text: checks.not_codes')
    parser.add_argument('--commit-policy', help='with --plan or a text: the commit policy (lower-case subjects: '
                        'not-codes)')
    parser.add_argument('--pinned', help='with --plan: the pinned list of approved plans (default beside this file)')
    args = parser.parse_args(argv)
    try:
        texts = [option for option in (args.title, args.subject, args.body) if option is not None]
        chosen = [option for option in (args.plan, args.name, args.branch) if option is not None] + texts + \
            (['current'] if args.current else [])
        if len(chosen) != 1:
            raise ValueError('give exactly one of --plan, --name, --branch, --current, --title, --subject and --body')
        if args.profile_at is not None and (
                not texts or args.worktree is None or any(option is not None for option in (
                    args.kinds, args.plain_names, args.not_codes, args.commit_policy))):
            raise ValueError('--profile-at COMMIT goes with --worktree DIR and one text, and with none of --kinds, '
                             '--plain-names, --not-codes and --commit-policy')
        if args.worktree is not None and not (args.current or args.profile_at is not None):
            raise ValueError('--worktree goes with --current or --profile-at')
        if texts and (args.policy or args.plans or args.bare_code_limit is not None or args.pinned is not None):
            raise ValueError('--bare-code-limit, --policy, --plans and --pinned go with --plan')
        if not texts and args.plan is None and (args.policy or args.plans or args.commit_policy):
            raise ValueError('--policy, --plans and --commit-policy go with --plan')
        if texts:
            subject, faults = chosen[0], check_text(args, texts)
            if faults is None:
                return 0
        else:
            kinds = parse_kinds(args.kinds or '')
            if args.plan is not None:
                if args.plain_names is None:
                    raise ValueError('--plan needs --plain-names on or off (checks.plain_names of the reviewed '
                                     'profile)')
                subject = args.plan
                if args.plain_names == 'off':
                    print(OFF_LINE)
                    return 0
                if args.policy is None:
                    raise ValueError('--plan needs --policy: the code shapes are the policy\'s')
                try:
                    with open(args.plan, 'rb') as handle:
                        raw = handle.read()
                except OSError as error:
                    raise ValueError('the plan cannot be read: %s' % error) from None
                lower = lower_case_subjects(args.commit_policy) if args.commit_policy else False
                faults = check_plan_bytes(raw, kinds, args.policy, args.plans, parse_limit(args.bare_code_limit or '0'),
                                          parse_words(args.not_codes or ''), lower, args.pinned or PINNED)
            elif args.name is not None:
                faults, subject = check_name(args.name, kinds), args.name
            else:
                subject = args.branch if args.branch is not None else current(args.worktree)
                faults = check_branch(subject, kinds)
    except ValueError as error:
        print('plan labels: %s' % ' '.join(str(error).split()), file=sys.stderr)
        return 2
    for number, fault in faults:
        print('line %d: %s' % (number, fault), file=sys.stderr)
    if faults:
        return 1
    print('Plain labels OK: %s' % subject)
    return 0


if __name__ == '__main__':
    sys.exit(main())
