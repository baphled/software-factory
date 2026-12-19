#!/usr/bin/env python3
r"""dataview.py: the rows of a Dataview query, read from the tracked pages of a worktree, outside Obsidian.

  dataview.py --worktree DIR --file PAGE [--format json|md]
  dataview.py --folder DIR --file PAGE [--format json|md]

For each top-level ```dataview block of the tracked PAGE (the reader of `icm.py`) it prints one JSON line
`[{"columns": [...], "rows": [[...]]}]` of what the query selects, or with `--format md` one markdown table per block
(every cell, labels included: a backslash doubled, then a pipe as `\|`, a newline as a space, a list joined by `, `, `true`
and `false`, null empty; tables one blank line apart; zero columns print `|  |` and `| --- |`). Markdown diverges from the
JSON in two ways: a value holding `, ` reads like a list, and a renderer trims a cell's edge spaces. Pages and PAGE come from the index of DIR, never the
folder; nothing is written. Standard library and `git`; the helpers come from `icm.py`.

`--folder DIR` is the same query over a folder that is not a worktree (an evidence store), and exactly one of the two flags
is given. PAGE and every FROM folder are relative to DIR and read from disk: the `.md` files under a FROM folder, in the same
order and outside the same skipped folders. A symbolic link under a FROM folder is not followed and is not a page; PAGE is
a regular file, not a link. Folder mode runs no `git`, and the rest of this page holds for it with "tracked" read as "on disk".

The subset, and nothing else: `TABLE [WITHOUT ID] field [AS "label"], ...` or `LIST [field]`; `FROM "folder"` (tracked
.md files under it, outside dot-folders and the link walk's skipped folders; `"."` or `""` is the repository); `WHERE`
terms `field = literal`, `field != literal`, `field`, `!field` joined by AND and OR (AND binds tighter; no parentheses);
`SORT field [ASC|DESC], ...`; `LIMIT n`; WHERE, SORT and LIMIT run in the order written. A literal is a quoted string, an
unsigned number of at most 30 digits, true, false or null. A field is a front-matter key or `file.name`, `file.path`,
`file.folder`, `file.link`. Anything else (GROUP BY, FLATTEN, TASK, CALENDAR, FROM #tag, two folders, a function, another
operator, a signed number, a duplicate clause, LIST WITHOUT ID, a key named like a keyword) is exit 1 naming the clause.

Front matter is read without a YAML library: `key: value` lines at column 0 (a scalar with quotes, escapes and a trailing
` # comment`; an inline or block list); a nested map, flow map or multi-line scalar is null. Numbers and booleans compare
as such, the rest as text; a missing field is null; a bare field is true unless null, false, 0, "" or [].

This is our reading of the subset, not Dataview's code. Our choices, not observed Dataview behaviour: `!=` negates `=`;
null sorts last ascending and first descending; text sorts by code point; rows without SORT, and ties, keep path order;
`file.link` is the path; `file.folder` of a root file is ""; a TABLE without WITHOUT ID starts with a File column. For
Dataview's exact rendering, use Obsidian.

Exits: 0 rows printed; 1 PAGE not a tracked regular file or without a block, a clause outside the subset, a FROM folder
that leaves the root (by `..` or by a link, in folder mode) or holds no tracked page, an unreadable object or page, a page
that vanishes after the listing or a failed git call (reason on stderr, stdout empty, never a Traceback; a page unmerged in
the index is skipped as a row source); 2 usage, DIR not a worktree's top level (`--worktree`) or not a readable folder
(`--folder`), PAGE leaving DIR (`--folder`), `git`, `icm.py` or `_tools/links.py` missing. DIR is checked before PAGE.
"""
import argparse
import json
import os
import posixpath
import re
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves the script's folder off sys.path
try:
    import icm
except ImportError as error:
    print('dataview cannot start: icm.py (and the loader it imports) must sit beside this file: %s' % error, file=sys.stderr)
    sys.exit(2)

MAX_BYTES = 64 << 20  # the most page bytes under one FROM folder that one query reads
KEYWORD = re.compile(r'(?<![\w.-])(TABLE|LIST|FROM|WHERE|SORT|LIMIT)(?![\w-])', re.I)  # not a dashed or dotted field
FIELD = re.compile(r'[A-Za-z_][A-Za-z0-9_-]*|file\.(?:name|path|folder|link)')
LITERAL = r'"(?:[^"\\]|\\.)*"|[0-9]{1,30}(?:\.[0-9]{1,30})?|true|false|null'
TERM = re.compile(r'(?:(!)?(%s)|(%s)\s*(!=|=)\s*(%s))' % (FIELD.pattern, FIELD.pattern, LITERAL))
KEY_LINE = re.compile(r'([A-Za-z_][A-Za-z0-9_-]*):[ \t]*(.*)')
NUMBER = re.compile(r'-?[0-9]{1,30}(?:\.[0-9]{1,30})?')  # longer digit runs are text: no int limit, no infinity


class Unsupported(Exception):
    """A clause outside the subset: exit 1."""


def closed(string):
    """True when a match of `icm.QUOTED` ends with its own unescaped closing quote (an unclosed one runs to line end)."""
    body = string[:-1]
    return len(string) > 1 and string.endswith('"') and (len(body) - len(body.rstrip('\\'))) % 2 == 0


def blank(text):
    """`text` with each quoted string made of underscores of the same length, so offsets still index the original."""
    return icm.QUOTED.sub(lambda match: '"' + '_' * (len(match.group(0)) - (2 if closed(match.group(0)) else 1)) + (
        '"' if closed(match.group(0)) else ''), text)


def split_on(text, masked, pattern):
    """The slices of `text` between the matches of `pattern` found in `masked` (same offsets)."""
    cuts = [(match.start(), match.end()) for match in re.finditer(pattern, masked, re.I)]
    return [text[start:end] for start, end in zip([0] + [end for _start, end in cuts], [start for start, _end in cuts] + [len(text)])]


def unquote(text):
    return re.sub(r'\\(.)', r'\1', text[1:-1])


def literal(text):
    if text.startswith('"'):
        return unquote(text)
    return {'true': True, 'false': False, 'null': None}.get(text, scalar(text))


def parse(block):
    """The query as {'kind', 'id', 'fields', 'folder', 'terms', 'sort', 'limit'}; Unsupported for anything else."""
    block = re.sub('(%s)|\\s+' % icm.QUOTED.pattern, lambda match: match.group(1) or ' ', block)  # one space per run, quotes kept
    masked = blank(block)
    if re.search(r'\b(GROUP\s+BY|FLATTEN)\b', masked, re.I):
        raise Unsupported(re.search(r'\b(GROUP\s+BY|FLATTEN)\b', masked, re.I).group(1).upper())
    marks = list(KEYWORD.finditer(masked))
    head = block[:marks[0].start()].strip() if marks else block.strip()
    if head or not marks:
        raise Unsupported((head or block.strip()).split()[0] if (head or block.strip()) else 'an empty query')
    clauses = {}
    for number, mark in enumerate(marks):
        end = marks[number + 1].start() if number + 1 < len(marks) else len(block)
        name = mark.group(1).upper()
        name = 'SELECT' if name in ('TABLE', 'LIST') else name
        if name in clauses:
            raise Unsupported('a second %s clause' % mark.group(1).upper())
        clauses[name] = (mark.group(1).upper(), block[mark.end():end], masked[mark.end():end])
    if 'SELECT' not in clauses or 'FROM' not in clauses:
        raise Unsupported('a query without %s' % ('TABLE or LIST' if 'SELECT' not in clauses else 'FROM "folder"'))
    kind, text, mask = clauses['SELECT']
    without_id = re.match(r'\s*WITHOUT\s+ID\b', mask, re.I)
    if without_id and kind == 'LIST':
        raise Unsupported('LIST WITHOUT ID')
    fields = []
    body, body_mask = text[without_id.end():] if without_id else text, mask[without_id.end():] if without_id else mask
    for item in split_on(body, body_mask, ',') if body.strip() else []:
        found = re.fullmatch(r'\s*(\S+)(?:\s+AS\s+("(?:[^"\\]|\\.)*"))?\s*', item, re.I)
        if not found or not FIELD.fullmatch(found.group(1)):
            raise Unsupported('field %s' % item.strip())
        fields.append((found.group(1), unquote(found.group(2)) if found.group(2) else found.group(1)))
    if kind == 'LIST' and len(fields) > 1:
        raise Unsupported('LIST with more than one field')
    folder = re.fullmatch(r'\s*"([^"\n]*)"\s*', clauses['FROM'][1])
    if not folder:
        raise Unsupported('FROM%s' % clauses['FROM'][1].rstrip())
    terms = []
    if 'WHERE' in clauses:
        for group in split_on(clauses['WHERE'][1], clauses['WHERE'][2], r'(?<!\S)OR(?!\S)'):
            row = []
            for text_term in split_on(group, blank(group), r'(?<!\S)AND(?!\S)'):
                found = TERM.fullmatch(text_term.strip())
                if not found:
                    raise Unsupported('WHERE %s' % text_term.strip())
                row.append(('truthy' if not found.group(1) else 'not', found.group(2), None) if found.group(2) else
                           ('eq' if found.group(4) == '=' else 'ne', found.group(3), literal(found.group(5))))
            terms.append(row)
    sort = []
    if 'SORT' in clauses:
        for item in split_on(clauses['SORT'][1], clauses['SORT'][2], ','):
            found = re.fullmatch(r'\s*(%s)(?:\s+(ASC|DESC))?\s*' % FIELD.pattern, item, re.I)
            if not found:
                raise Unsupported('SORT %s' % item.strip())
            sort.append((found.group(1), (found.group(2) or 'ASC').upper() == 'DESC'))
    limit = None
    if 'LIMIT' in clauses:
        if not re.fullmatch(r'\s*[0-9]{1,18}\s*', clauses['LIMIT'][1]):
            raise Unsupported('LIMIT%s' % clauses['LIMIT'][1].rstrip())
        limit = int(clauses['LIMIT'][1])
    ops = [mark.group(1).upper() for mark in marks if mark.group(1).upper() in ('WHERE', 'SORT', 'LIMIT')]
    return {'kind': kind, 'id': not without_id, 'fields': fields, 'folder': folder.group(1), 'terms': terms, 'sort': sort,
            'limit': limit, 'ops': ops}


def outside_quotes(text):
    """The indexes of `text` that are not inside a single- or double-quoted string."""
    quote = None
    for index, char in enumerate(text):
        if quote:
            quote = None if char == quote and text[index - 1] != '\\' else quote
        elif char in ('"', "'"):
            quote = char
        else:
            yield index


def cut_comment(text):
    """`text` without a trailing ` # comment` (a `#` at the start or after a space, outside quotes)."""
    cut = next((i for i in outside_quotes(text) if text[i] == '#' and (i == 0 or text[i - 1] in ' \t')), len(text))
    return text[:cut].rstrip()


def split_top(text):
    """`text` split on commas outside quotes."""
    commas = [i for i in outside_quotes(text) if text[i] == ',']
    return [text[start + 1:end] for start, end in zip([-1] + commas, commas + [len(text)])]


def scalar(text):
    """One YAML scalar: a quoted string (with its escapes), null, a boolean, a number, or text."""
    text = cut_comment(text.strip())
    if text[:1] == '"' and len(text) > 1 and text.endswith('"'):
        return re.sub(r'\\(.)', lambda m: {'n': '\n', 't': '\t'}.get(m.group(1), m.group(1)), text[1:-1])
    if text[:1] == "'" and len(text) > 1 and text.endswith("'"):
        return text[1:-1].replace("''", "'")
    if text in ('null', '~', ''):
        return None
    if text in ('true', 'false'):
        return text == 'true'
    if NUMBER.fullmatch(text):
        return float(text) if '.' in text else int(text)
    return text


def front(text, links):
    """{key: value} of the front matter of `text`: scalars, inline and block lists; anything nested is null."""
    lines, out, index = links.front_matter(text)[0].split('\n'), {}, 0
    while index < len(lines):
        found = KEY_LINE.fullmatch(lines[index].rstrip('\r'))
        index += 1
        if not found:
            continue
        key, value = found.group(1), cut_comment(found.group(2).strip())
        if value and not re.fullmatch(r'[|>][+-]?[0-9]?', value) and value[0] != '{':
            out[key] = [scalar(part) for part in split_top(value[1:-1]) if part.strip()] if value[0] == '[' and value[-1] == ']' \
                else scalar(value)
            continue
        items, nested = [], bool(value)
        while index < len(lines) and (lines[index][:1] in (' ', '\t', '-', '#') or not lines[index].strip()):
            line = lines[index].strip()
            if line.startswith('- ') or line == '-':
                items.append(scalar(line[1:]))
            elif line and line[0] != '#':
                nested = True
            index += 1
        out[key] = items if items and not nested else None
    return out


def read_blobs(root, ids):
    """{object id: bytes} for the ids, from one `git cat-file --batch`; Cannot when one cannot be read."""
    ids = sorted(set(ids))
    done = icm.git(root, 'cat-file', '--batch', input=('\n'.join(ids) + '\n').encode())
    if done.returncode:
        raise icm.Cannot('git cat-file failed: %s' % icm.profile.last_line(done.stderr))
    out, at = {}, 0
    for oid in ids:
        end = done.stdout.find(b'\n', at)
        header = done.stdout[at:end].split()
        if end < 0 or len(header) != 3 or header[1] != b'blob':
            raise icm.Cannot('git cat-file could not read an object')
        out[oid] = done.stdout[end + 1:end + 1 + int(header[2])]
        at = end + 2 + int(header[2])
    return out


def value_of(page, data, field):
    if field.startswith('file.'):
        return {'name': posixpath.basename(page)[:-3], 'path': page, 'folder': posixpath.dirname(page), 'link': page}[field[5:]]
    return data.get(field)


def same(left, right):
    number = (int, float)
    if isinstance(left, number) and isinstance(right, number) and not isinstance(left, bool) and not isinstance(right, bool):
        return left == right
    return type(left) is type(right) and left == right


def truthy(value):
    return not (value is None or value is False or value == '' or value == [] or (
        isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0))


def holds(term, page, data):
    kind, field, wanted = term
    value = value_of(page, data, field)
    return {'truthy': truthy(value), 'not': not truthy(value), 'eq': same(value, wanted), 'ne': not same(value, wanted)}[kind]


def order(value):
    if value is None:
        return (9, 0)
    if isinstance(value, bool):
        return (1, int(value))
    if isinstance(value, (int, float)):
        return (0, value)
    return (3, tuple(str(item) for item in value)) if isinstance(value, list) else (2, value)


def rows_of(query, pages, links):
    """[(page, data)] -> {'columns', 'rows'} for the parsed `query`; WHERE, SORT and LIMIT run in the order written."""
    chosen = list(pages)
    for op in query['ops']:
        if op == 'WHERE':
            chosen = [(page, data) for page, data in chosen if any(
                all(holds(term, page, data) for term in group) for group in query['terms'])]
        elif op == 'SORT':
            for field, descending in reversed(query['sort']):
                chosen.sort(key=lambda pair: order(value_of(pair[0], pair[1], field)), reverse=descending)
        else:
            chosen = chosen[:query['limit']]
    fields, with_id = query['fields'], query['id'] and query['kind'] == 'TABLE'
    if query['kind'] == 'LIST':
        return {'columns': [fields[0][1]] if fields else ['File'],
                'rows': [[value_of(page, data, fields[0][0]) if fields else page] for page, data in chosen]}
    return {'columns': (['File'] if with_id else []) + [label for _field, label in fields],
            'rows': [([page] if with_id else []) + [value_of(page, data, field) for field, _label in fields]
                     for page, data in chosen]}


def inside(root, path):
    """True when `path`, links resolved, is `root` (already resolved) or lies under it."""
    return os.path.commonpath([root, os.path.realpath(path)]) == root


def disk_names(root, folder, links):
    """The regular files under `folder` of `root`, as names relative to `root`; a link is neither followed nor listed."""
    top, out, todo = os.path.join(root, folder), [], []
    if '\0' in folder:
        return out  # no such folder; the file system calls would raise ValueError
    if not inside(root, top):
        raise icm.Cannot('FROM "%s" leaves the root' % folder)
    if os.path.isdir(top):
        todo.append(top)
    while todo:
        here = todo.pop()
        try:
            with os.scandir(here) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if not (entry.name.startswith('.') or entry.name in links.SKIP):
                            todo.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        out.append(os.path.relpath(entry.path, root))
        except OSError as error:
            raise icm.Cannot('%s: cannot be listed: %s' % (os.path.relpath(here, root), error.strerror)) from None
    return out


def read_file(root, name, limit):
    """The bytes of the regular file `name` under `root` (never through a link), at most `limit` of them; Cannot otherwise."""
    try:
        fd = os.open(os.path.join(root, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as handle:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise icm.Cannot('%s: not a regular file' % name)
            data = handle.read(limit + 1)
    except OSError as error:
        raise icm.Cannot('%s: cannot be read: %s' % (name, error.strerror)) from None
    if len(data) > limit:
        raise icm.Cannot('%s: holds more bytes than the %d the evaluator reads: it is over the limit' % (name, MAX_BYTES))
    return data


def evaluate(root, page, on_disk=False):
    """The results of every dataview block of the `page` (tracked, or on disk under `root`); Cannot or Unsupported otherwise."""
    links = icm.load_links()
    if on_disk:
        if not inside(root, os.path.join(root, page)):
            raise icm.Start('--file %s leaves --folder' % page)
        data = read_file(root, os.path.normpath(page), MAX_BYTES)
    else:
        reason, data = icm.tracked_blob(root, page)
        if reason:
            raise icm.Cannot('%s: %s' % (page, icm.REASONS[reason] or 'not tracked'))
    blocks = icm.dataview_blocks(data.decode('utf-8-sig', 'replace'))
    if not blocks:
        raise icm.Cannot('%s: no dataview block' % page)
    queries = [parse(block) for block in blocks]
    regular = {} if on_disk else icm.index_files(root)[1]
    out = []
    for query in queries:
        folder = posixpath.normpath(query['folder'] or '.')
        if folder.startswith(('/', '..')):
            raise icm.Cannot('FROM "%s" leaves the root' % query['folder'])
        found = disk_names(root, folder, links) if on_disk else regular
        names = sorted(name for name in found if name.endswith('.md') and (folder == '.' or name.startswith(folder + '/'))
                       and not any(part.startswith('.') or part in links.SKIP for part in name.split('/')[:-1]))
        if not names:
            raise icm.Cannot('FROM "%s" holds no %spage' % (query['folder'], '' if on_disk else 'tracked '))
        if on_disk:
            texts = {}
            for name in names:
                texts[name] = read_file(root, name, MAX_BYTES - sum(len(text) for text in texts.values()))
        else:
            sizes = icm.object_sizes(root, [regular[name] for name in names])
            if sum(sizes[regular[name]] for name in names) > MAX_BYTES:
                raise icm.Cannot('FROM "%s" holds more page bytes than the %d the evaluator reads: it is over the limit' % (
                    query['folder'], MAX_BYTES))
            blobs = read_blobs(root, [regular[name] for name in names])
            texts = {name: blobs[regular[name]] for name in names}
        out.append(rows_of(query, [(name, front(texts[name].decode('utf-8-sig', 'replace'), links)) for name in names], links))
    return out


def cell(value):
    """One markdown table cell (a list is joined by `, `, its items mapped the same way): backslash escaped first, then pipe."""
    def text(item):
        if isinstance(item, list):
            return ', '.join(text(one) for one in item)
        return 'true' if item is True else 'false' if item is False else '' if item is None else str(item)
    return text(value).replace('\\', '\\\\').replace('|', '\\|').replace('\n', ' ')


def markdown(results):
    """One markdown table per result, one blank line apart, ending with one newline; built whole before any write."""
    tables = []
    for result in results:
        lines = ['|  |', '| --- |'] if not result['columns'] else [
            '| ' + ' | '.join(cell(name) for name in result['columns']) + ' |',
            '| ' + ' | '.join('---' for _name in result['columns']) + ' |']
        lines += ['| ' + ' | '.join(cell(value) for value in row) + ' |' for row in result['rows']] if result['columns'] else []
        tables.append('\n'.join(lines))
    return '\n\n'.join(tables) + '\n'


def readable(folder):
    try:
        os.listdir(folder)
    except OSError:
        return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(prog='dataview.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument('--worktree')
    where.add_argument('--folder')
    parser.add_argument('--file', required=True)
    parser.add_argument('--format', choices=('json', 'md'), default='json')
    args = parser.parse_args(argv)
    try:
        if args.folder is None:
            icm.start(args.worktree)
        elif not os.path.isdir(args.folder) or not readable(args.folder):
            raise icm.Start('--folder %s is not a readable folder' % args.folder)
        results = evaluate(os.path.realpath(args.worktree or args.folder), args.file, args.folder is not None)
    except icm.Start as error:
        print('dataview cannot start: %s' % error, file=sys.stderr)
        return 2
    except (icm.Cannot, Unsupported) as error:
        print('dataview failed: %s%s' % ('unsupported clause: ' if isinstance(error, Unsupported) else '', error), file=sys.stderr)
        return 1
    if args.format == 'md':
        sys.stdout.buffer.write(markdown(results).encode('utf-8', 'backslashreplace'))
    else:
        print(json.dumps(results))
    return 0


if __name__ == '__main__':
    sys.exit(main())
