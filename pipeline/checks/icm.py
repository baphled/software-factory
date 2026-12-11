#!/usr/bin/env python3
"""icm.py: the documentation tree's rules, checked on the tracked files of a worktree.

  icm.py --base SHA --worktree DIR

The rules are the profile's `icm` table (`entry`, `stage_globs`, `headings`) read at BASE (a 40-hex commit id that is
an ancestor of HEAD), so a change cannot loosen the rules that judge it. The pages are the files in DIR's index
(`git ls-files`), not the folder: a page that is not staged is not tracked. Checked, in this order: every link, `@`
import and `Inputs` path of a tracked page resolves to a tracked file and stays inside DIR (`_tools/links.py`, found
beside this checkout's `pipeline/`, does the walk; a tracked .md symlink that points out counts as leaving the root);
the entry page is tracked; every stage page (a tracked .md matching a `stage_globs` pattern, `fnmatch` with `*`
crossing `/`) holds each heading as a line outside code fences (trailing spaces, tabs and CR ignored; nothing else);
every stage page is reachable from the entry through the .md links (a visited set ends a cycle). Pages in a skipped
folder (`node_modules`, `_archive`, `_templates`, `raw`, any dot-folder) are not checked; a stage glob matching one
is reported. Only stage pages are checked for reachability: a stray page can still drift.

`indexes` (optional globs, same matching as `stage_globs`) names index pages that must be generated, not kept by
hand: each holds no table line (`|` outside fences), has a fenced `dataview` block, every block has `FROM "folder"`
with a tracked .md under that folder inside the root, and each plain field it selects (`TABLE`/`LIST`; `AS "x"` is
dropped; `file.*` and anything holding a parenthesis, quote or operator is skipped) is a front-matter key of a
tracked .md there; a page with none of those problems must also be readable as rows by `dataview.py` (loaded by path from the
folder beside this file, list it under `trusted`; missing or failing to load is exit 1 with no JSON), else `cannot be read
outside Obsidian: <clause>`. A Dataview string that is not closed runs to the end of its line. Not checked, because only Obsidian renders Dataview: the query is not run, `WHERE`/`SORT` and
expressions are not read, and an agent reading the raw file sees the query, not the rows. Problems go to
`index_problems` (exit 1); `indexes` without the three keys, or a glob matching nothing, is exit 1 with no JSON line.

`entry_max_lines` (a cap on the entry's lines; 0 means none) and `pointers` (the files other agents read instead of the
entry) are extras of the full table. The entry is counted as its bytes split on newline, one trailing empty piece
dropped, so blank lines and front matter count and a last line without a newline counts; it must be a regular tracked
stage-0 file when a cap is set (an untracked one is reported once, by the entry rule above). Each pointer is a
regular tracked file of exactly one non-blank line holding a whitespace-separated token that is the entry's path
after the token's ends are stripped repeatedly of backticks, brackets and `.,;:` and one leading `@` and one leading
`./` are dropped (case-sensitive; `@docs/AGENTS.md` and `AGENTS.md.bak` do not name it, an entry path with a space
never matches); the entry itself or a path listed twice is not a pointer. Problems go to `entry_problems`, present
only when either key is set. Only the length and the shape are checked: not that the entry routes rather than holds
content, nor that a pointer's syntax works in a given tool.

`skill_dir` (optional, alone or with the other keys) makes the icm-architect skill a dependency of the project: the
index must track `<skill_dir>/icm-architect/SKILL.md` as a regular file (mode 100644 or 100755, stage 0) whose front
matter `name` is `icm-architect`; a problem goes to `skill_problems`. A table of `skill_dir` alone gets only that rule
and prints `{"skill_problems": [...]}`; `skill_dir` with one or two of the other three keys is refused. This proves a
skill of that name is carried; it does not read its content, version or origin (the factory carries and fetches
nothing), and a git submodule is a gitlink, not a file, so it fails.

`title_globs` (globs) and `stage_lines` (line prefixes) are extras of the full table too. Each tracked .md a title glob
matches, outside the skipped folders, must start, after a BOM, optional front matter and blank lines, with a line of one
`#`, a space and a non-space character, unindented: stricter than upstream's `grep -m1`, so a setext title, an HTML
comment or prose before it, a `##` heading, an empty `# `, a fence and a `title:` with no heading all fail. Each stage
page must hold, outside code fences, a line starting (after leading spaces) with every `stage_lines` prefix, such as
`One job:` and `Do NOT load`; not checked: that the line says anything useful. These pages are read from the index
(a link, a gitlink or an unmerged one is a problem). A title glob that matches no tracked page cannot be checked (exit
1, no JSON). Problems go to `page_problems`, present only when either key is set.

`step_max_bytes` (0 means none; an extra of the full table) caps a stage page's step: the bytes of the entry, the page
and every distinct tracked regular file named in the page's `## Inputs` section, sized from the index. The section
runs from a heading whose text is `inputs` to the next heading, outside fences; an input is a backticked path on a
bullet (`-` or `*`) or on its wrapped continuation lines (indented, up to a blank line, the next bullet or an
unindented line); a line starting `Do NOT load` is never counted. A path resolves from the page's folder, else from
the root (the first that is tracked, never both); a folder counts every file below it and `.` the repository; a
missing, untracked, unmerged, linked, gitlinked or out-of-root target adds nothing (the link rule reports it), and so
does a bare name that resolves nowhere: an undercount. Page links and `consumes:` are not counted. Bytes are a proxy
for upstream's tokens (about 4 bytes of English prose each, so 32000 for its 8,000); this is not a tokenizer.
Problems go to `budget_problems`, present only when the key is set.

`numbered` (globs) and `check_globs` (globs) are extras of the full table too. For each `numbered` glob the tested path
component is the one at the glob's first wildcard component (`*`, `?` or `[`): `stages/*.md` tests the file name,
`stages/*/CONTEXT.md` the folder; a glob with no wildcard tests its last component and one that starts with a wildcard
the top-level name. It must start with two or more ASCII digits and then `-` or `_` (`01_a`, `00-x.md`, `100_a`;
not `1_a`, `01a`, `01.x`, `01`), reported once per component. Duplicates and gaps in the numbers are not checked, and
a glob that matches no tracked file cannot be checked (exit 1, no JSON). Each tracked file a `check_globs` glob
matches is judged by its first line, from the index, after a BOM and a trailing CR: exactly `pass`, or `fail: ` and a
non-blank reason; the format only, so a committed `fail:` passes this gate. A `check_globs` glob matching nothing is
not an error (the files appear per run), so a mistyped glob passes forever. Skipped folders are skipped by both. The
keys print `name_problems` and `verdict_problems`, each only when its own key is set.

Prints one JSON line `{"pages", "stage_pages", "checked", "broken", "missing_headings", "unreachable"}` when the rules
were evaluated, and each problem on stderr. Exits: 0 pass; 1 a rule is broken, or the check cannot be made from the
data and is never a pass (no or partial `icm` table, a glob matching no tracked page, a profile the loader refuses
at the base, a short or unknown base, a base that is no ancestor, an unreadable tracked file), with no JSON line for
the data cases; 2 usage or cannot start (argparse error, DIR not a directory, not a git worktree or not its top level,
`_tools/links.py` missing, `git` not found). DIR is checked (exit 2) before BASE (exit 1). `check(root, table)` is the
entry function the gate wraps. Writes nothing; every git call is `git -C DIR`, free of `GIT_DIR` and `GIT_WORK_TREE`,
so a trusted run (a copy of this file, cwd the copy) judges DIR. Standard library and `git`; no home, no network.
Not applicable: goroutines and channels (no concurrency). As a gate: `python3 -I pipeline/checks/icm.py --base
$FACTORY_BASE_SHA --worktree $FACTORY_CANDIDATE`; `precheck.sh` commits untracked files first, so the index rule
bites in a direct run and in CI.
"""
import argparse
import fnmatch
import importlib.util
import json
import os
import posixpath
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import profile  # noqa: E402  (the factory's loader; found beside this folder, not the standard library's)

COMMENT = re.compile(r'<!--.*?-->', re.S)
# A Dataview string: `\"` does not end it, and an unclosed one runs to the end of its line, so every attempt succeeds and
# is never retried from a later quote (a closing-quote-or-fail form was quadratic on an unclosed quote and many `\"`).
STRING = r'"(?:[^"\\\n]|\\.|\\(?=\n|\Z))*(?:"|(?=\n)|\Z)'
FROM = re.compile(STRING + r'|\bFROM\s+"([^"\n]*)"', re.I)  # a quoted label is skipped whole
QUOTED = re.compile(STRING)
SELECT = re.compile(r'\s*(?:TABLE|LIST)(?:\s+WITHOUT\s+ID)?(?:\s+(.*))?', re.I)
# The result lists whose entries each count as a problem (the unreachable pages are named with a prefix).
PROBLEM_KEYS = ('broken', 'missing_headings', 'index_problems', 'skill_problems', 'entry_problems', 'page_problems', 'budget_problems',
                'name_problems', 'verdict_problems')
COMMIT_ID = re.compile(r'[0-9a-f]{40}')
LINKS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '_tools', 'links.py')


class Cannot(Exception):
    """The check cannot be made from the data: exit 1, never a pass."""


class Start(Exception):
    """The check cannot start: exit 2."""


def git(worktree, *args, input=None):
    try:
        done = profile.git(*args, cwd=worktree, input=input)
    except FileNotFoundError:
        raise Start('git was not found on PATH') from None
    return done


def tracked_files(root):
    done = git(root, 'ls-files', '-z', '--')
    if done.returncode:
        raise Cannot('git ls-files failed: %s' % profile.last_line(done.stderr))
    return {name.decode('utf-8', 'surrogateescape') for name in done.stdout.split(b'\0') if name}


def load_links():
    if not os.path.isfile(LINKS):
        raise Start('%s is missing: the gate needs a whole factory checkout' % LINKS)
    spec = importlib.util.spec_from_file_location('icm_links', LINKS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def reachable(entry, edges):
    seen, todo = {entry}, [entry]
    while todo:
        here = todo.pop()
        for source, target in edges:
            if source == here and target not in seen:
                seen.add(target)
                todo.append(target)
    return seen


def dataview_blocks(text):
    """The bodies of the top-level ```dataview fences of `text` (an unclosed one is dropped; HTML comments are removed)."""
    blocks, fence, body = [], None, None
    for line in COMMENT.sub('', text).splitlines():
        s = line.strip()
        if fence is None and s[:3] in ('```', '~~~'):
            fence, body = s[:3], [] if s == '```dataview' else None
        elif fence is not None and s == fence:
            blocks += [body] if body is not None else []
            fence = body = None
        elif body is not None:
            body.append(line)
    return ['\n'.join(block) for block in blocks]


def selected(block):
    """The select list of a TABLE or LIST query, labels blanked to "": the text after the keyword up to FROM."""
    out, started = [], False
    for line in block.splitlines():
        if not started:
            match = SELECT.fullmatch(line)
            if not match:
                continue
            started, line = True, match.group(1) or ''
        line = QUOTED.sub('""', line)  # a label's commas and words are not the query's
        cut = re.search(r'\bFROM\b', line, re.I)
        out.append(line[:cut.start()] if cut else line)
        if cut:
            break
    return ','.join(out)


def load_dataview():
    """The module `dataview.py` beside this file, loaded by path; Cannot when it is missing or fails to load."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dataview.py')
    if not os.path.isfile(path):
        raise Cannot('%s is missing: icm.indexes needs it beside icm.py (list it under trusted)' % path)
    sys.modules.setdefault('icm', sys.modules[__name__])  # when this file is __main__, its Cannot and Start are the evaluator's
    try:
        spec = importlib.util.spec_from_file_location('dataview', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as error:
        raise Cannot('%s cannot be loaded: %s' % (path, error)) from None
    return module


def rows_problems(root, name):
    """An index page that dataview.py cannot read as rows: a listed problem; Cannot for anything unexpected."""
    reason, _data = tracked_blob(root, name)
    if reason:
        return ['%s: %s' % (name, REASONS[reason] or 'not tracked')]
    dataview = load_dataview()
    try:
        dataview.evaluate(root, name)
    except dataview.Unsupported as error:
        return ['%s: cannot be read outside Obsidian: %s' % (name, error)]
    return []


def index_problems(root, name, links, inside):
    """The Dataview rules for the index page `name`: a list of problems, empty when it is a generated view."""
    with open(os.path.join(root, name), encoding='utf-8-sig', errors='replace') as handle:
        text = handle.read()
    problems = []
    if any(line.lstrip().startswith('|') for line in links.lines_outside_fences(text)):
        problems.append('%s: a hand-kept table line (use a dataview query)' % name)
    blocks = dataview_blocks(text)
    if not blocks:
        problems.append('%s: no dataview block' % name)
    for block in blocks:
        folder = next((m for m in FROM.finditer(block) if m.group(1) is not None), None)
        if not folder:
            problems.append('%s: a dataview block without FROM "folder"' % name)
            continue
        where = os.path.normpath(folder.group(1)).strip('/')
        pages = [n for n in inside if n.endswith('.md') and n.startswith(where + '/')]
        if where.startswith('..') or not pages:
            reason = 'leaves the root' if where.startswith('..') else 'holds no tracked page'
            problems.append('%s: FROM "%s" %s' % (name, folder.group(1), reason))
            continue
        keys = set()
        for page in pages:
            with open(os.path.join(root, page), encoding='utf-8-sig', errors='replace') as handle:
                keys |= set(re.findall(r'^([A-Za-z_][\w-]*):', links.front_matter(handle.read())[0], re.M))
        for item in selected(block).split(','):
            item = re.sub(r'\s+AS\s+"[^"]*"\s*$', '', item.strip())
            if re.fullmatch(r'[A-Za-z_][\w-]*', item) and item not in keys:
                problems.append('%s: field %s is in no front matter under %s' % (name, item, where))
    return problems or rows_problems(root, name)


REASONS = {'missing': None, 'unmerged': 'the entry is unmerged', 'irregular': 'not a regular tracked file'}


def tracked_blob(root, path):
    """(reason, bytes) of the file `path` in the index of `root`: reason is '' for a regular stage-0 file, else
    'missing', 'unmerged' or 'irregular' (a link, a gitlink, a folder's files do not count); Cannot when git fails."""
    done = git(root, 'ls-files', '-s', '-z', '--', path)
    if done.returncode:
        raise Cannot('git ls-files failed: %s' % profile.last_line(done.stderr))
    rows = [name.decode('utf-8', 'surrogateescape') for name in done.stdout.split(b'\0') if name]
    entries = [row.split('\t', 1)[0].split(' ') for row in rows if row.split('\t', 1)[1] == path]  # not a folder's files
    if not entries:
        return 'missing', b''
    if any(stage != '0' for _mode, _blob, stage in entries):
        return 'unmerged', b''
    mode, blob, _stage = entries[0]
    if mode not in ('100644', '100755'):
        return 'irregular', b''
    done = git(root, 'cat-file', 'blob', blob)
    if done.returncode:
        raise Cannot('git cat-file failed: %s' % profile.last_line(done.stderr))
    return '', done.stdout


def names_entry(line, entry):
    """True when a whitespace-separated token of `line` is the path `entry` once decoration is stripped."""
    for token in line.split():
        before = None
        while before != token:
            before, token = token, token.lstrip('`([').rstrip('`)].,;:')
        token = token[1:] if token.startswith('@') else token
        token = token[2:] if token.startswith('./') else token
        if token == entry:
            return True
    return False


def entry_problems(root, entry, cap, pointers):
    """The problems of the entry's size (when `cap` > 0) and of each pointer file, read from the index."""
    problems = []
    if cap > 0:
        reason, data = tracked_blob(root, entry)
        if reason in ('unmerged', 'irregular'):
            problems.append('%s: %s' % (entry, REASONS[reason]))
        elif not reason:
            lines = data.split(b'\n')
            count = len(lines) - (1 if lines[-1] == b'' else 0)
            if count > cap:
                problems.append('%s: %d lines, over icm.entry_max_lines %d' % (entry, count, cap))
    seen = set()
    for pointer in pointers:
        if pointer == entry or pointer in seen:
            problems.append('%s: %s' % (pointer, 'is the entry itself' if pointer == entry else 'is listed twice'))
            continue
        seen.add(pointer)
        reason, data = tracked_blob(root, pointer)
        if reason:
            problems.append('%s: %s' % (pointer, REASONS[reason] or 'not tracked (a pointer to %s must be a file)' % entry))
            continue
        lines = [line.strip() for line in data.decode('utf-8-sig', 'replace').split('\n') if line.strip()]
        if len(lines) != 1:
            problems.append('%s: expected one line naming %s, found %d' % (pointer, entry, len(lines)))
        elif not names_entry(lines[0], entry):
            problems.append('%s: its line does not name %s' % (pointer, entry))
    return problems


def skill_problems(root, skill_dir, links):
    """The problems of the icm-architect skill under `skill_dir`, read from the index; Cannot when git fails."""
    path = '%s/icm-architect/SKILL.md' % skill_dir
    reason, data = tracked_blob(root, path)
    if reason == 'missing':
        return ['%s: the icm-architect skill is not tracked (include it under icm.skill_dir)' % path]
    if reason:
        return ['%s: %s' % (path, REASONS[reason])]
    front = links.front_matter(data.decode('utf-8-sig', 'replace'))[0]
    if links.field(front, 'name') != 'icm-architect':
        return ['%s: its front matter name is not icm-architect' % path]
    return []


def index_files(root):
    """({every tracked path}, {regular stage-0 file: object id}) of the index of `root`; Cannot when git fails."""
    done = git(root, 'ls-files', '-s', '-z', '--')
    if done.returncode:
        raise Cannot('git ls-files failed: %s' % profile.last_line(done.stderr))
    names, regular = set(), {}
    for row in done.stdout.split(b'\0'):
        if not row:
            continue
        meta, name = row.decode('utf-8', 'surrogateescape').split('\t', 1)
        mode, blob, stage = meta.split(' ')
        names.add(name)
        if stage == '0' and mode in ('100644', '100755'):
            regular[name] = blob
    return names, regular


def object_sizes(root, blobs):
    """{object id: bytes} for the ids in `blobs`, from one `git cat-file --batch-check`; Cannot when one is missing."""
    ids = sorted(set(blobs))
    if not ids:
        return {}
    done = git(root, 'cat-file', '--batch-check=%(objectname) %(objectsize)', input=('\n'.join(ids) + '\n').encode())
    if done.returncode:
        raise Cannot('git cat-file failed: %s' % profile.last_line(done.stderr))
    sizes = dict(line.split()[:2] for line in done.stdout.decode().splitlines() if line.strip())
    if len(sizes) != len(ids) or any(not value.isdigit() for value in sizes.values()):
        raise Cannot('git cat-file could not size every object')
    return {key: int(value) for key, value in sizes.items()}


def input_paths(text, links):
    """The backticked path-like tokens on the bullets (and their continuation lines) of the `## Inputs` section."""
    out, current, in_inputs = [], None, False
    for line in links.lines_outside_fences(links.front_matter(text)[1]):
        heading = links.HEADING.match(line)
        if heading:
            in_inputs, current = heading.group(2).strip().lower() == 'inputs', None
        elif not in_inputs or line.lstrip().startswith('Do NOT load'):
            current = None
        elif re.match(r'\s*[-*]\s', line):
            current = True
        elif current and line.strip() and line[:1] in ' \t':
            pass
        else:
            current = None
        if in_inputs and current and not heading:
            out += [m.group(1) for m in links.TICK.finditer(line) if links.looks_like_path(m.group(1))]
    return out


def resolve_input(page, path, names, regular):
    """The regular files an input path adds: from the page's folder, else from the root; never both."""
    if posixpath.normpath(path) == '.':  # a literal `.` or `./` is the repository, whichever folder the page is in
        return set(regular)
    for candidate in (posixpath.normpath(posixpath.join(posixpath.dirname(page), path)), posixpath.normpath(path)):
        if candidate == '.':  # `../` from a page one folder down is the repository too
            return set(regular)
        if candidate.startswith(('/', '..')):
            continue
        if candidate in names or any(name.startswith(candidate + '/') for name in names):
            return {candidate} & set(regular) or {name for name in regular if name.startswith(candidate + '/')}
    return set()


def budget_problems(root, entry, cap, stage, links):
    """The stage pages whose step (entry, page, inputs) is over `cap` bytes, from the index."""
    names, regular = index_files(root)
    sizes = object_sizes(root, regular.values())
    problems = []
    for page in sorted(stage):
        if page not in regular:
            problems.append('%s: not a regular tracked file (cannot size its step)' % page)
            continue
        reason, data = tracked_blob(root, page)
        files = {page} | ({entry} & set(regular))
        for path in input_paths(data.decode('utf-8-sig', 'replace'), links):
            files |= resolve_input(page, path, names, regular)
        total = sum(sizes[regular[name]] for name in files)
        if total > cap:
            problems.append('%s: %d bytes (entry, page, inputs), over icm.step_max_bytes %d' % (page, total, cap))
    return problems


def name_problems(globs, tracked, skipped):
    """One problem per path component that a `numbered` glob tests and that is not numbered; Cannot for no match."""
    problems = set()
    for glob in globs:
        parts = glob.split('/')
        index = next((i for i, part in enumerate(parts) if re.search(r'[*?\[]', part)), len(parts) - 1)
        matches = [name for name in tracked if fnmatch.fnmatchcase(name, glob) and not skipped(name)]
        if not matches:
            raise Cannot('numbered glob %s matches no tracked file' % glob)
        for name in matches:
            pieces = name.split('/')
            at = min(index, len(pieces) - 1)
            if not re.match(r'[0-9]{2,}[-_]', pieces[at]):
                problems.add('%s: expected a numbered name such as 01_name' % '/'.join(pieces[:at + 1]))
    return sorted(problems)


def verdict_problems(root, globs, tracked, skipped):
    """The check-verdict files whose first line is not `pass` or `fail: <why>`, read from the index."""
    problems = []
    for name in sorted({n for n in tracked for glob in globs if fnmatch.fnmatchcase(n, glob) and not skipped(n)}):
        reason, data = tracked_blob(root, name)
        if reason:
            problems.append('%s: %s' % (name, REASONS[reason] or 'not tracked'))
            continue
        line = data.decode('utf-8-sig', 'replace').split('\n')[0].rstrip('\r')
        if not (line == 'pass' or (line.startswith('fail: ') and line[6:].strip())):
            problems.append('%s: the first line is not pass or fail: <why>' % name)
    return problems


def page_problems(root, titles, prefixes, stage, links):
    """The title and stage-line problems of the pages, read from the index; Cannot when git fails."""
    problems = []
    for name in sorted(set(titles) | (set(stage) if prefixes else set())):
        reason, data = tracked_blob(root, name)
        if reason:
            problems.append('%s: %s' % (name, REASONS[reason] or 'not tracked'))
            continue
        text = data.decode('utf-8-sig', 'replace')
        if name in titles and not re.fullmatch(r'# \S.*', next(
                (line.rstrip('\r') for line in links.front_matter(text)[1].split('\n') if line.strip()), '')):
            problems.append('%s: the first line is not a # heading' % name)
        if name in stage:
            lines = [line.lstrip() for line in links.lines_outside_fences(links.front_matter(text)[1])]
            problems += ['%s: no line starting "%s"' % (name, prefix) for prefix in prefixes
                         if not any(line.startswith(prefix) for line in lines)]
    return problems


def check(root, table):
    """The result dict for the tracked files of the worktree `root` under the icm `table`; Cannot when unusable."""
    entry, globs, headings = table.get('entry', ''), list(table.get('stage_globs', ())), list(table.get('headings', ()))
    skill = table.get('skill_dir', '')
    if skill and not (entry or globs or headings or table.get('indexes') or any(table.get(key) for key in profile.ICM_EXTRAS)):
        return {'skill_problems': skill_problems(os.path.realpath(root), skill, load_links())}
    if not (entry and globs and headings):
        raise Cannot('the icm table must set entry, stage_globs and headings: nothing to check')
    links = load_links()
    root = os.path.realpath(root)
    tracked = tracked_files(root)
    broken, inside = [], set()
    for name in sorted(tracked):
        if name.endswith('.md') and not os.path.realpath(os.path.join(root, name)).startswith(root + os.sep):
            broken.append('%s (leaves the root)' % name)
        else:
            inside.add(name)

    def skipped(name):
        return any(part.startswith('.') or part in links.SKIP for part in name.split('/')[:-1])

    stage = set()
    for glob in globs:
        matches = {n for n in inside if n.endswith('.md') and fnmatch.fnmatchcase(n, glob)}
        if not matches:
            raise Cannot('stage glob %s matches no tracked page' % glob)
        stage |= matches
    for name in sorted(n for n in stage if skipped(n)):
        broken.append('%s (stage page in a skipped folder)' % name)
    stage = sorted(n for n in stage if not skipped(n))
    try:
        found = links.scan(root, tracked=inside)
        missing = []
        for name in stage:
            with open(os.path.join(root, name), encoding='utf-8-sig', errors='replace') as handle:
                body = links.front_matter(handle.read())[1]
            lines = {line.rstrip(' \t\r') for line in links.lines_outside_fences(body)}
            missing += ['%s: %s' % (name, heading) for heading in headings if heading not in lines]
    except OSError as error:
        raise Cannot('a tracked file cannot be read: %s' % error) from None
    broken += found.broken
    if entry not in inside:
        broken.append('%s: the entry page is not tracked' % entry)
    seen = reachable(entry, found.edges)
    result = {'pages': len(found.files), 'stage_pages': len(stage), 'checked': found.checked, 'broken': broken,
            'missing_headings': missing, 'unreachable': [name for name in stage if name not in seen]}
    if table.get('indexes'):
        pages = set()
        for glob in table['indexes']:
            matches = {n for n in inside if n.endswith('.md') and fnmatch.fnmatchcase(n, glob)}
            if not matches:
                raise Cannot('index glob %s matches no tracked page' % glob)
            pages |= matches
        try:
            result['index_problems'] = [p for name in sorted(pages) for p in index_problems(root, name, links, inside)]
        except OSError as error:
            raise Cannot('a tracked file cannot be read: %s' % error) from None
    if table.get('numbered'):
        result['name_problems'] = name_problems(list(table['numbered']), tracked, skipped)
    if table.get('check_globs'):
        result['verdict_problems'] = verdict_problems(root, list(table['check_globs']), tracked, skipped)
    if table.get('step_max_bytes'):
        result['budget_problems'] = budget_problems(root, entry, table['step_max_bytes'], stage, links)
    if table.get('title_globs') or table.get('stage_lines'):
        titles = set()
        for glob in table.get('title_globs', ()):
            matches = {n for n in inside if n.endswith('.md') and fnmatch.fnmatchcase(n, glob) and not skipped(n)}
            if not matches:
                raise Cannot('title glob %s matches no tracked page' % glob)
            titles |= matches
        result['page_problems'] = page_problems(root, titles, list(table.get('stage_lines', ())), set(stage), links)
    if table.get('entry_max_lines') or table.get('pointers'):
        result['entry_problems'] = entry_problems(root, entry, table.get('entry_max_lines', 0), list(table.get('pointers', ())))
    if skill:
        result['skill_problems'] = skill_problems(root, skill, links)
    return result


def start(worktree):
    if not os.path.isdir(worktree):
        raise Start('--worktree %s is not a directory' % worktree)
    done = git(worktree, 'rev-parse', '--show-toplevel')
    if done.returncode:
        raise Start('--worktree %s is not a git worktree' % worktree)
    if os.path.realpath(done.stdout.decode('utf-8', 'surrogateescape').strip()) != os.path.realpath(worktree):
        raise Start('--worktree %s is not the top level of its worktree' % worktree)
    load_links()


def table_at(worktree, base):
    if not COMMIT_ID.fullmatch(base):
        raise Cannot('--base: expected a 40-hex commit id')
    if git(worktree, 'merge-base', '--is-ancestor', base, 'HEAD').returncode:
        raise Cannot('base %s is not an ancestor of HEAD' % base[:12])
    try:
        values, _ = profile.load_at(worktree, base)
    except profile.Refusal as error:
        raise Cannot('profile at the base: %s' % error) from None
    return values['icm']


def main(argv=None):
    parser = argparse.ArgumentParser(prog='icm.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--base', required=True)
    parser.add_argument('--worktree', required=True)
    args = parser.parse_args(argv)
    try:
        start(args.worktree)
        result = check(args.worktree, table_at(args.worktree, args.base))
    except Start as error:
        print('icm check cannot start: %s' % error, file=sys.stderr)
        return 2
    except Cannot as error:
        print('icm check failed: %s' % error, file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    problems = [problem for key in PROBLEM_KEYS for problem in result.get(key, [])] \
        + ['unreachable: ' + name for name in result.get('unreachable', [])]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
