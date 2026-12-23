#!/usr/bin/env python3
"""research.py: a research note is evidence, so it carries its question, its base and proof for each finding.

  research.py --base SHA --worktree DIR            every note in the project's research folder
  research.py --file NOTE --worktree DIR           one note (its own `base` is the commit its refs resolve at)
  research.py --cites FILE --base SHA --worktree DIR   a plan or ADR: every cited research note is pinned and final

SHA is a 40-hex commit id; DIR is the top level of a worktree (the repository the notes read). The research folder is
`<evidence.root>/<evidence.tree>/<evidence.research>` of the profile at SHA, read through `profile.load_at`, so a change
cannot move the folder or loosen the rules: the rules are this file, run as a trusted copy of the base. A folder that is
absent, an unset `evidence.research` and an absent evidence root pass (a repository with no store has no research); a
folder that resolves outside the tree (a link) cannot be checked. Only `*.md` files directly in the folder are notes;
`README.md` and `*-template.md` are not.

A note starts with a front matter block (`---`, `key: value` lines, `---`) holding id, question, decision, base, author,
created and status. Findings sit under `## Findings`, one `### ` heading each, the rest of the note under `## Questions`
(a table whose header names `id` and `answer`), `## Ran` and `## Inferred`.
- G1 (every note): the seven fields are present, not empty or a placeholder; base is a 40-hex commit of DIR; created is a
  YYYY-MM-DD date; status is draft or final. A draft is checked no further. A final note also holds the four sections.
- G2 (final): each finding has one or more `Evidence:` lines of an allowed kind: `` `path:LINE` `` or `` `path:A-B` ``
  (comma separated), resolved at the note's base with `git ls-tree` and `git cat-file` (a regular file, the lines inside
  it, no `..`); `PR #N`, `issue #N` or `#N`; or `Evidence: command` followed by a fenced block whose first line is
  `$ command` and that holds at least one line of output. Anything else, or a ref that resolves to nothing, fails.
- G4 (final): every row of the Questions table has an id (once) and an answer that is not empty or a placeholder, or
  `unanswered: <reason>` with a reason; `TBD` and `TODO` appear nowhere outside a fence (the plan validator's placeholder
  words: tbd, todo, n/a, unknown, none, as a whole answer).
- G3 (final): a block (paragraph, list item or table row) with a figure, outside fences, `## Findings` and
  `## Inferred`, names a code span, `#N` or one of the note's finding ids (`F<n>`); `## Ran` and `## Inferred` are not empty.
  Ids, dates, `#N` and code spans are not figures. A source is checked for presence, not for truth.
- G5 (`--cites`): each cited note has `<evidence.attempts>/NAME/research-review.md`: ACCEPT or APPROVE first, a
  `reviewer:` other than the note's author and the note's sha256. An uncited note needs none. The text is not attested.
- G7 (`--base`): no tracked or unignored `.md` of DIR is a research note (`RES-*.md`, or front matter with question,
  decision and base), except `*-template.md`. Skipped when `evidence.research` is unset.
- G6 (`cite_problems`, `--cites`): each `<evidence.research>/NAME.md` in the text is followed by `sha256:<64 hex>`; the file
  is a regular file inside the folder, its bytes hash to that digest and its status is final. A missing digest, a changed
  or missing file, a draft or a path that climbs out of the folder fails. Not yet called by the plan validator.
Exits: 0 passes (prints `{"notes": N}` or `{"cites": N}`, or that there is no research folder), 1 a rule broken or the
data unusable (each problem on stderr, `file: what`; a profile the loader refuses, a short or unknown id), 2 cannot start
(argparse error, DIR not the top level of a worktree, `git` not found, a store folder that is a link out of the tree).
Writes nothing; every git call is `git -C DIR`. Standard library and `git`; no home, no network.
"""
import argparse
import datetime
import hashlib
import os
import posixpath
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import profile  # noqa: E402  (the factory's loader; found beside this folder, not the standard library's)

COMMIT_ID = re.compile(r'[0-9a-f]{40}')
FIELDS = ('id', 'question', 'decision', 'base', 'author', 'created', 'status')
PLACEHOLDERS = ('tbd', 'todo', 'n/a', 'unknown', 'none')  # validate_plan.py's placeholder values
WORDS = re.compile(r'\b(TBD|TODO)\b', re.IGNORECASE)
REF = re.compile(r'([^\s:`]+):([0-9]+)(?:-([0-9]+))?')
NUMBER = re.compile(r'(?:(?:PR|pr|issue|Issue) )?#[0-9]+')
FENCE = re.compile(r'\s*(```|~~~)(.*)')
SECTIONS = ('Findings', 'Questions', 'Ran', 'Inferred')
# G3: what only looks like a figure (a code span, a date, `#N`, an id such as F1 or PR-12, a commit), and a figure
NOT_FIGURES = re.compile(r'`[^`]*`|[0-9]{4}-[0-9]{2}-[0-9]{2}|#[0-9]+|\b[A-Z]+-?[0-9][\w-]*|\b(?=[0-9]*[a-f])[0-9a-f]{7,}\b'
                         r'|^\s*[0-9]+[.)]\s')
FIGURE = re.compile(r'(?<![\w.])\.?[0-9]')
SOURCE = re.compile(r'`[^`]+`|#[0-9]+')
REVIEW = 'research-review.md'
VERDICT = re.compile(r'(?:VERDICT:\s*)?(?:ACCEPT|APPROVE)')
REGULAR = ('100644', '100755')


class Cannot(Exception):
    """The check cannot be made from the data: exit 1, never a pass."""


class Start(Exception):
    """The check cannot start: exit 2."""


def git(worktree, *args):
    try:
        return profile.git(*args, cwd=worktree)
    except FileNotFoundError:
        raise Start('git was not found on PATH') from None


def front_matter(text):
    """({key: value}, body lines) of a note, or (None, lines) when it has no `---` block. A repeated key is None.
    A leading BOM and CRLF line ends are ignored."""
    lines = text.lstrip('\ufeff').replace('\r\n', '\n').split('\n')
    if not lines or lines[0].rstrip() != '---':
        return None, lines
    stop = next((i for i, line in enumerate(lines) if i and line.rstrip() == '---'), None)
    if stop is None:
        return None, lines
    meta = {}
    for line in lines[1:stop]:
        key, sep, value = line.partition(':')
        if sep and key.strip():
            meta[key.strip()] = None if key.strip() in meta else value.strip()
    return meta, lines[stop + 1:]


def walk(lines):
    """([(number, text, inside)], open fence): `inside` is true on fenced lines and fence lines. A fence closes only with
    its own kind (``` or ~~~) and nothing after it; the open fence is the kind left open at the end, else None."""
    out, opened = [], None
    for number, line in enumerate(lines):
        fence = FENCE.match(line)
        if opened is None and fence:
            opened = fence[1]
            out.append((number, line, True))
        elif opened and fence and fence[1] == opened and not fence[2].strip():
            opened = None
            out.append((number, line, True))
        else:
            out.append((number, line, opened is not None))
    return out, opened


def outside_fences(lines):
    """[(line number within `lines`, text)] of the lines that are not in a fenced block or on a fence."""
    return [(number, line) for number, line, inside in walk(lines)[0] if not inside]


def sections(lines):
    """{heading: [lines]} of the `## ` sections outside fences."""
    found, current = {}, None
    for (number, line, inside) in walk(lines)[0]:
        if not inside and line.startswith('## '):
            current = line[3:].strip()
            found.setdefault(current, [])
            continue
        if current is not None:
            found[current].append(line)
    return found


def commit_ok(worktree, base):
    return COMMIT_ID.fullmatch(base) and not git(worktree, 'cat-file', '-e', base + '^{commit}').returncode


def front_problems(meta, worktree):
    if meta is None:
        return ['no front matter: the note starts with a --- block of %s' % ', '.join(FIELDS)]
    out = []
    for key in FIELDS:
        value = meta.get(key, '')
        if key not in meta:
            out.append('front matter: %s is missing' % key)
        elif key in meta and value is None:
            out.append('front matter: %s is given twice' % key)
        elif not value or value.lower() in PLACEHOLDERS or WORDS.search(value):
            out.append('front matter: %s is empty or a placeholder' % key)
    if meta.get('base') and not commit_ok(worktree, meta['base']):
        out.append('front matter: base %r is not a 40-hex commit of this repository' % meta['base'][:40])
    if meta.get('created'):
        try:
            datetime.date(*map(int, re.fullmatch(r'([0-9]{4})-([0-9]{2})-([0-9]{2})', meta['created']).groups()))
        except (AttributeError, ValueError):
            out.append('front matter: created %r is not a YYYY-MM-DD date' % meta['created'])
    if meta.get('status') and meta['status'] not in ('draft', 'final'):
        out.append('front matter: status %r is not draft or final' % meta['status'])
    return out


def resolve(worktree, base, path, start, end):
    """None when `path` lines start..end exist at `base`, else why not."""
    parts = path.split('/')
    if path.startswith('/') or any(part in ('', '.', '..') for part in parts) or posixpath.normpath(path) != path:
        return 'the path leaves the repository or is not plain'
    if start < 1 or end < start:
        return 'the lines %d-%d are not a range from line 1' % (start, end)
    listed = git(worktree, 'ls-tree', '-z', base, '--', path)
    rows = [row for row in listed.stdout.split(b'\0') if row]
    if listed.returncode or len(rows) != 1:
        return 'no such path at base %s' % base[:12]
    meta, name = rows[0].decode('utf-8', 'surrogateescape').split('\t', 1)
    mode, kind, blob = meta.split(' ')
    if name != path or kind != 'blob' or mode not in REGULAR:
        return 'not a regular file at base %s' % base[:12]
    shown = git(worktree, 'cat-file', 'blob', blob)
    if shown.returncode:
        return 'git cat-file failed: %s' % profile.last_line(shown.stderr)
    count = shown.stdout.count(b'\n') + (0 if shown.stdout.endswith(b'\n') or not shown.stdout else 1)
    return None if end <= count else 'the file has %d lines at base %s' % (count, base[:12])


def evidence_problems(worktree, base, body):
    """G2: the problems of the Findings section of a final note."""
    lines = sections(body).get('Findings')
    if lines is None:
        return []  # the missing section is reported with the other sections
    out, findings = [], []
    for number, line, inside in walk(lines)[0]:
        if not inside and line.startswith('### '):
            findings.append((line[4:].strip(), []))
            continue
        if findings:
            findings[-1][1].append(line)
    if not findings:
        return ['Findings: no `### ` finding (each finding is a heading with its Evidence)']
    for title, rows in findings:
        label = 'finding %r' % title.split(' ')[0] if title else 'a finding'
        found = 0
        for number, line in outside_fences(rows):
            if not line.startswith('Evidence:'):
                continue
            found += 1
            value = line[len('Evidence:'):].strip()
            if value.lower() == 'command':
                tail = rows[number + 1:]
                skipped = [i for i, row in enumerate(tail) if row.strip()]
                block = []
                if skipped and FENCE.match(tail[skipped[0]]):
                    opener = FENCE.match(tail[skipped[0]])[1]
                    for row in tail[skipped[0] + 1:]:
                        closing = FENCE.match(row)
                        if closing and closing[1] == opener and not closing[2].strip():
                            break
                        if row.strip():
                            block.append(row)
                if len(block) < 2 or not block[0].startswith('$ '):
                    out.append('%s: Evidence: command needs a fenced block: a `$ command` line, then its output' % label)
                continue
            for token in (part.strip().strip('`').strip() for part in value.split(',')):
                ref = REF.fullmatch(token)
                if NUMBER.fullmatch(token):
                    continue
                if not ref:
                    out.append('%s: Evidence %r is not path:LINE, a PR or issue number, or a command block' % (label, token))
                    continue
                why = resolve(worktree, base, ref[1], int(ref[2]), int(ref[3] or ref[2]))
                if why:
                    out.append('%s: %s does not resolve: %s' % (label, token, why))
        if not found:
            out.append('%s: no Evidence: line' % label)
    return out


def placeholder(answer):
    """True for an answer with no words in it, or a placeholder word with punctuation around it."""
    return not re.search(r'\w', answer) or answer.strip(' .!?;:,-').lower() in PLACEHOLDERS or bool(WORDS.search(answer))


def table_rows(lines):
    """The first table of `lines`: its consecutive `|` lines outside fences."""
    rows = []
    for number, line in outside_fences(lines):
        if line.strip().startswith('|'):
            rows.append(line)
        elif rows:
            break
    return rows


def question_problems(body, offset=0):
    """G4: the Questions table and the placeholder words of a final note; `offset` is the front matter's line count."""
    out = [('line %d: placeholder %s' % (number + 1 + offset, WORDS.search(line)[1])) for number, line in outside_fences(body)
           if WORDS.search(line)]
    rows = table_rows(sections(body).get('Questions', []))
    cells = [[cell.strip() for cell in row.strip().strip('|').split('|')] for row in rows]
    if len(cells) < 3 or not re.fullmatch(r'[-: |]+', rows[1]):
        return out + ['Questions: no table of questions (a header with id and answer, a --- row, one row per question)']
    head = [cell.lower() for cell in cells[0]]
    if 'id' not in head or 'answer' not in head:
        return out + ['Questions: the header names no id and answer column']
    seen = set()
    for row in cells[2:]:
        row += [''] * (len(head) - len(row))
        number, answer = row[head.index('id')], row[head.index('answer')]
        if not number:
            out.append('Questions: a row has no id')
        elif number in seen:
            out.append('Questions: %s is listed twice' % number)
        seen.add(number)
        reason = re.fullmatch(r'(?i)unanswered:(.*)', answer)
        if reason:
            if placeholder(reason[1]):
                out.append('Questions: %s is unanswered with no reason' % number)
        elif not answer or placeholder(answer):
            out.append('Questions: %s has no answer (answer it, or write `unanswered: <reason>`)' % number)
    return out


def number_problems(body, offset=0):
    """G3: each block (paragraph, list item, table row) holding a figure outside `## Findings` (G2 asks its evidence) and
    `## Inferred` (said to be no measurement) names a source: a code span, `#N` or the id of a finding of the note."""
    walked = walk(body)[0]
    ids = {found[1] for line in sections([line for _, line, _ in walked]).get('Findings', [])
           if (found := re.match(r'### (F[0-9]+)\b', line))}
    blocks, current, section = [], [], None
    for number, line, inside in walked:
        heading = not inside and re.match(r'#{1,6}\s', line)
        if heading and line.startswith('## '):
            section = line[3:].strip()
        if inside or heading or not line.strip() or section in ('Findings', 'Inferred'):
            current = []
            continue
        if not current or re.match(r'\s*(?:[-*+]|[0-9]+[.)]|\|)\s?', line):
            current = []
            blocks.append(current)
        current.append((number, line))
    out = []
    for block in blocks:
        text = '\n'.join(line for _, line in block)
        if (any(FIGURE.search(NOT_FIGURES.sub(' ', line)) for _, line in block) and not SOURCE.search(text)
                and not ids.intersection(re.findall(r'\w+', text))):
            out.append('line %d: a figure does not say how it was measured (name a `command`, a `path:LINE`, #N or a '
                       'finding, or move it to ## Inferred)' % (block[0][0] + 1 + offset))
    return out


def note_problems(worktree, text):
    """The problems of one note's text; [] when it passes."""
    meta, body = front_matter(text)
    out = front_problems(meta, worktree)
    if out or meta['status'] == 'draft':
        return out
    if walk(body)[1]:
        return ['a %s code fence is never closed (it would hide the lines after it)' % walk(body)[1]]
    found = sections(body)
    out += ['section ## %s is missing' % name for name in SECTIONS if name not in found]
    out += ['section ## %s is empty' % name for name in ('Ran', 'Inferred')
            if name in found and not any(line.strip() for line in found[name])]
    offset = len(text.lstrip('\ufeff').replace('\r\n', '\n').split('\n')) - len(body)
    return (out + evidence_problems(worktree, meta['base'], body) + question_problems(body, offset)
            + number_problems(body, offset))


def research_folder(values):
    """(tree top, research folder) as real paths, or None when there is nothing to check; Start when the folder leaves the tree."""
    evidence = values['evidence']
    if not evidence['research']:
        return None
    top = os.path.realpath(os.path.join(evidence['root'], evidence['tree']))
    folder = os.path.realpath(os.path.join(top, evidence['research']))
    if not profile.under(folder, top) or os.path.relpath(folder, top) == '.':
        raise Start('the research folder %s is not inside the tree %s (a link out of it)' % (folder, top))
    return (top, folder) if os.path.isdir(folder) else None


def is_note(name):
    return name.endswith('.md') and name != 'README.md' and not name.endswith('-template.md')


def read_text(path):
    with open(path, encoding='utf-8', errors='replace') as handle:
        return handle.read()


def review_problems(top, attempts, name, author, digest):
    """G5: why the cited note NAME.md has no independent review: `<attempts>/NAME/research-review.md` in the tree, its
    first line ACCEPT or APPROVE, a `reviewer:` that is not the note's author, and the sha256 of the bytes it read."""
    label = '%s/%s/%s' % (attempts, name[:-len('.md')], REVIEW)
    path = os.path.join(top, label)
    if os.path.realpath(path) != os.path.normpath(os.path.join(os.path.realpath(top), label)) or not os.path.isfile(path):
        return ['%s: a cited note needs this review, a regular file' % label]
    lines = [line.strip() for line in read_text(path).lstrip('\ufeff').split('\n') if line.strip()]
    if not lines or not VERDICT.fullmatch(lines[0]):
        return ['%s: the first line is not the verdict ACCEPT' % label]
    reviewer = next((line[len('reviewer:'):].strip() for line in lines if line.startswith('reviewer:')), '')
    if not reviewer or reviewer.lower() == (author or '').lower():
        return ['%s: no `reviewer:` other than the note\'s author' % label]
    if digest not in '\n'.join(lines):
        return ['%s: it does not name the sha256 of the note it read' % label]
    return []


def cite_problems(text, research, top, attempts):
    """G6 and G5: the problems of the research notes `text` cites as `<research>/NAME.md sha256:<hex>`; `top` is the tree
    and `attempts` the folder under it that holds the reviews."""
    folder = os.path.realpath(os.path.join(top, research))
    out = []
    pattern = re.compile(re.escape(research) + r'/([^\s`)\]>,;"\']+?\.md)(?:[\s`)\]:,(-]*sha256:([0-9a-f]{64}))?')
    for match in pattern.finditer(text):
        name, digest = match.group(1), match.group(2)
        label = '%s/%s' % (research, name)
        path = os.path.realpath(os.path.join(folder, name))
        if any(part in ('', '.', '..') for part in name.split('/')) or not profile.under(path, folder):
            out.append('%s: the path leaves the research folder' % label)
        elif not digest:
            out.append('%s: no sha256:<64 hex> follows the citation' % label)
        elif os.path.islink(os.path.join(folder, name)) or not os.path.isfile(path):
            out.append('%s: not a regular file in the research folder' % label)
        else:
            with open(path, 'rb') as handle:
                data = handle.read()
            meta, _ = front_matter(data.decode('utf-8', 'replace'))
            if hashlib.sha256(data).hexdigest() != digest:
                out.append('%s: sha256 does not match the file (it changed after it was cited)' % label)
            elif not meta or meta.get('status') != 'final':
                out.append('%s: status is not final' % label)
            else:
                out += review_problems(top, attempts, name, meta.get('author'), digest)
    return out


def misplaced(worktree, top):
    """G7: the research notes in the repository: a `RES-*.md`, or a page with a note's question, decision and base. The
    store (`top`), when it is inside the worktree, and `*-template.md` are not looked at."""
    listed = git(worktree, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')
    if listed.returncode:
        raise Cannot('git ls-files failed: %s' % profile.last_line(listed.stderr))
    out = []
    for name in sorted(set(listed.stdout.decode('utf-8', 'surrogateescape').split('\0'))):
        path = os.path.join(worktree, name)
        if not name.endswith('.md') or name.endswith('-template.md') or profile.under(os.path.realpath(path), top):
            continue
        meta = None
        if not os.path.islink(path) and os.path.isfile(path):
            meta = front_matter(read_text(path))[0]
        if os.path.basename(name).startswith('RES-') or {'question', 'decision', 'base'} <= set(meta or ()):
            out.append('%s: a research note belongs in the store (evidence.research), not in the repository' % name)
    return out


def start(worktree):
    if not os.path.isdir(worktree):
        raise Start('--worktree %s is not a directory' % worktree)
    done = git(worktree, 'rev-parse', '--show-toplevel')
    if done.returncode or os.path.realpath(done.stdout.decode('utf-8', 'surrogateescape').strip()) != os.path.realpath(worktree):
        raise Start('--worktree %s is not the top level of a git worktree' % worktree)


def profile_at(worktree, base):
    if not COMMIT_ID.fullmatch(base or ''):
        raise Cannot('--base: expected a 40-hex commit id')
    try:
        return profile.load_at(worktree, base)[0]
    except profile.Refusal as error:
        raise Cannot('profile at the base: %s' % error) from None


def run(args):
    """(message, problems): the verdict of the mode `args` names."""
    if args.file:
        return '{"notes": 1}', ['%s: %s' % (os.path.basename(args.file), why)
                               for why in note_problems(args.worktree, read_text(args.file))]
    values = profile_at(args.worktree, args.base)
    placed = research_folder(values)
    if args.cites:
        if placed is None:
            return 'no research folder: nothing to pin', []
        text = read_text(args.cites)
        return '{"cites": %d}' % len(re.findall(re.escape(values['evidence']['research']) + '/', text)), [
            '%s: %s' % (os.path.basename(args.cites), why)
            for why in cite_problems(text, values['evidence']['research'], placed[0], values['evidence']['attempts'])]
    evidence = values['evidence']
    top = os.path.realpath(os.path.join(evidence['root'], evidence['tree']))
    problems, count = misplaced(args.worktree, top) if evidence['research'] else [], 0
    if placed is None:
        return 'no research folder: nothing to check', problems
    for name in sorted(os.listdir(placed[1])):
        path = os.path.join(placed[1], name)
        if not is_note(name):
            continue
        count += 1
        if os.path.islink(path) or not os.path.isfile(path):
            problems.append('%s: not a regular file' % name)
            continue
        problems += ['%s: %s' % (name, why) for why in note_problems(args.worktree, read_text(path))]
    return '{"notes": %d}' % count, problems


def main(argv=None):
    parser = argparse.ArgumentParser(prog='research.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--base')
    parser.add_argument('--file')
    parser.add_argument('--cites')
    parser.add_argument('--worktree', default='.')
    args = parser.parse_args(argv)
    if args.file and (args.cites or args.base):
        parser.error('--file stands alone (its own base is in the note)')
    if not (args.file or args.base):
        parser.error('--base (or --file) is required')
    try:
        start(args.worktree)
        message, problems = run(args)
    except Start as error:
        print('research check cannot start: %s' % error, file=sys.stderr)
        return 2
    except (Cannot, OSError) as error:
        print('research check failed: %s' % error, file=sys.stderr)
        return 1
    if not problems:
        print(message)
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
