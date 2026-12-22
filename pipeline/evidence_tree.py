#!/usr/bin/env python3
"""evidence_tree.py: make a project's tree in the evidence store, or list what it lacks.

  evidence_tree.py (--worktree DIR [--base SHA] | --file FACTORY_TOML) [--check]

The tree is `<evidence.root>/<evidence.tree>/`: the attempts and plans folders, each of `evidence.research`,
`evidence.notes` and `evidence.reports` that is set, and each template TEMPLATES names, copied from `templates/evidence/`
beside this file's real path (so a run through a link works). The profile is `factory.toml` at a commit, read through
`profile.load_at` and never from the working file: SHA with --base (a gate's case, so a change cannot redirect its own
check), else the commit at HEAD in DIR. --file reads one file, with no repository and no home.

Without --check it makes what is absent and prints each path. It never makes the root, never replaces a file (a template
whose bytes differ is the project's own edit and counts as present), never follows a link out of the tree, never deletes.
--check writes nothing: it prints `missing: PATH` for each absent folder and template, then one `fix: ` line, the command
that makes them: this file's real path and absolute paths, each word quoted, so it runs as printed from any folder.

With --check and `docs.evidence_check` on, `checks/evidence_docs.py` then runs on the same profile and its fault lines
follow the tree's own (and the `fix:` line, which mends only what is missing); a check that cannot run prints one line,
`store check cannot run: WHY`, and the exit is 2.

With `evidence.jobs` set (a folder under the root) `CONTEXT.md` there lists the job folders, one table row each (name,
first line of the body of `decide.md`, last file), between the two MARKS lines; only that part is rewritten, through a temporary file
and a rename. The body is the text after any front-matter block (`front_matter.py`); its first line is the first non-blank
one, stripped. A block makes the Dataview reader load: when it cannot, the run exits 2 with one line and writes no page.
--check names the page `missing:` or `stale:`. A page with no markers is the project's own: left alone, with
a `notice:` line. A folder that is a link out of the root is refused like the tree's.

Exits: 0 made, or complete; 1 --check found something missing or a page at fault; 2 refused with nothing written: no evidence root, a
folder of the tree that is a link out of it or a file, a profile that cannot be read, a usage error. `make(values)` and
`missing(values)` take a validated profile's values and raise the first two as OSError. Standard library and `git`.
"""
import argparse
import contextlib
import errno
import io
import os
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import front_matter  # noqa: E402  (the one reading of front matter, beside this file's real path)
import profile  # noqa: E402  (the factory's loader, beside this file's real path; not the standard library's)

# Template file -> the evidence key of the folder it lands in ('' is the tree's top). A folder whose key is empty is
# not made, and gets no template.
TEMPLATES = {'README.md': '', 'PLAN-TEMPLATE.md': '', 'PLAN-REVIEW-TEMPLATE.md': '',
             'DEVILS-ADVOCATE-TEMPLATE.md': '', 'NOTE-TEMPLATE.md': '', 'RECORDS.md': '',
             'documentation-rules.md': '',
             'research-template.md': 'research'}
TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'templates', 'evidence')
STORE_CHECK = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'checks', 'evidence_docs.py')
MARKS = ('<!-- jobs-index:start (written by evidence_tree.py; edit outside these lines) -->', '<!-- jobs-index:end -->')
FOLDERS = ('attempts', 'plans', 'research', 'notes', 'reports')


def absent(values):
    """(folders, {file: template name}) the tree lacks, the top first. Refused before anything is read or written, as
    an OSError: a root that is not a folder, and a folder of the tree that is a file or resolves outside the tree."""
    evidence = values['evidence']
    root = os.path.realpath(evidence['root'])
    if not os.path.isdir(root):
        raise FileNotFoundError(errno.ENOENT, 'the evidence root is not a folder (it is never made here: make it, or '
                                'mount the store)', root)
    top = os.path.join(root, evidence['tree'])
    placed = {'': top, **{key: os.path.join(top, evidence[key]) for key in FOLDERS if evidence[key]}}
    for path in placed.values():
        if not profile.under(os.path.realpath(path), top) or (os.path.lexists(path) and not os.path.isdir(path)):
            raise NotADirectoryError(errno.ENOTDIR, 'not a folder inside the tree %s (a link out of it, or a file)' % top, path)
    files = {os.path.join(placed[key], name): name for name, key in TEMPLATES.items() if key in placed}
    return ([path for path in sorted(set(placed.values())) if not os.path.isdir(path)],
            {path: name for path, name in files.items() if not os.path.lexists(path)})


def body(text):
    """The body of TEXT after any front-matter block. When the reader cannot load, the RuntimeError holds one line: its
    own message and what the reader printed to stderr before it left (no second line of stderr)."""
    seen = io.StringIO()
    try:
        with contextlib.redirect_stderr(seen):
            return front_matter.split(text)[1]
    except RuntimeError as error:
        raise RuntimeError(' '.join(' '.join([str(error), seen.getvalue()]).split())) from None


def row(folder, name):
    """One table row for the job folder `name`: the first non-blank body line of decide.md, stripped, and its last file.
    Never raises, except RuntimeError when a note holds a front-matter block and the Dataview reader cannot be loaded."""
    cell = lambda value: value.replace('|', '\\|')  # noqa: E731
    try:
        if os.path.islink(os.path.join(folder, name, 'decide.md')):
            raise IsADirectoryError  # a link is never followed: it could lead out of the store
        with open(os.path.join(folder, name, 'decide.md'), 'rb') as handle:
            first = body(handle.read().decode('utf-8')).strip().split('\n')[0].strip()
    except FileNotFoundError:
        first = 'no decide.md'
    except UnicodeDecodeError:
        first = 'decide.md cannot be decoded'
    except OSError:
        first = 'decide.md cannot be read'
    try:
        files = sorted(entry for entry in os.listdir(os.path.join(folder, name))
                       if os.path.isfile(os.path.join(folder, name, entry))
                       and not os.path.islink(os.path.join(folder, name, entry)))
    except OSError:
        files = ['cannot list the folder']
    return '| %s | %s | %s |' % (cell(name), cell(first), cell(files[-1] if files else 'none'))


def jobs_page(values):
    """(path, the page's new bytes, notice) of the jobs page; (None, None, None) when the key is empty or the folder is
    not there. The new bytes are None for a page with no markers (the notice says it is left alone). A folder that
    resolves outside the root, or a page that is a link, is refused as an OSError."""
    evidence = values['evidence']
    if not evidence.get('jobs'):
        return None, None, None
    root = os.path.realpath(evidence['root'])
    folder = os.path.join(root, evidence['jobs'])
    if not profile.under(os.path.realpath(folder), root):
        raise NotADirectoryError(errno.ENOTDIR, 'evidence.jobs resolves outside the evidence root', folder)
    if not os.path.isdir(folder):
        return None, None, None
    page = os.path.join(os.path.realpath(folder), 'CONTEXT.md')
    if os.path.islink(page):
        raise OSError(errno.ELOOP, 'the jobs page is a link', page)
    names = sorted(name for name in os.listdir(folder)
                   if os.path.isdir(os.path.join(folder, name)) and not os.path.islink(os.path.join(folder, name)))
    block = '\n'.join([MARKS[0], '| Job | Decision | Last file |', '| --- | --- | --- |'] +
                       [row(folder, name) for name in names] + [MARKS[1]])
    if not os.path.lexists(page):
        return page, ('# Jobs\n\n%s\n' % block).encode(), None
    with open(page, 'rb') as handle:
        old = handle.read().decode('utf-8', 'surrogateescape')  # any byte outside the markers comes back as it was
    lines = old.split('\n')
    begin, end = [[n for n, line in enumerate(lines) if line.strip().startswith(mark[:20])] for mark in MARKS]
    if len(begin) != 1 or len(end) != 1 or begin[0] > end[0]:
        return page, None, '%s has no markers: it is the project\'s own and is left alone' % page
    return page, '\n'.join(lines[:begin[0]] + block.split('\n') + lines[end[0] + 1:]).encode('utf-8', 'surrogateescape'), None


def stale(values):
    """The jobs page path when it is absent or differs from what the folders give, else None."""
    page, blob, _ = jobs_page(values)
    if blob is None:
        return None
    return page if not os.path.lexists(page) or read_bytes(page) != blob else None


def read_bytes(path):
    with open(path, 'rb') as handle:
        return handle.read()


def write_page(page, blob):
    """Write the page through a temporary file beside it and a rename: a killed run leaves the old page."""
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(page), prefix='.CONTEXT.')
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(blob)
        os.replace(temporary, page)
    except BaseException:
        if os.path.lexists(temporary):
            os.unlink(temporary)
        raise


def missing(values):
    """The folders and templates the tree lacks, and the jobs page when absent or stale, as paths; nothing is written."""
    folders, files = absent(values)
    page = stale(values)
    return folders + list(files) + ([page] if page else [])


def make(values):
    """Make what the tree lacks and return those paths. Every template is read before anything is made."""
    folders, files = absent(values)
    page = stale(values)
    blobs = {}
    for path, name in files.items():
        with open(os.path.join(TEMPLATE_DIR, name), 'rb') as handle:
            blobs[path] = handle.read()
    for path in folders:
        os.makedirs(path, exist_ok=True)
    for path, blob in blobs.items():
        with open(path, 'xb') as handle:  # exclusive: a file that appeared meanwhile is refused, never replaced
            handle.write(blob)
    if page:
        write_page(page, jobs_page(values)[1])
    return folders + list(blobs) + ([page] if page else [])


def read(args):
    """The validated profile: the file --file names, else factory.toml at --base or at HEAD of the worktree."""
    if args.file:
        with open(args.file, 'rb') as handle:
            return profile.validate_profile(profile.parse(handle.read(), args.file, args.file), args.file, args.file)
    values, args.blob = read_commit(args)
    return values


def read_commit(args):
    """(values, the bytes of factory.toml) at --base or at HEAD of the worktree."""
    commit = args.base
    if not commit:
        head = profile.git('rev-parse', '--verify', '--quiet', 'HEAD^{commit}', cwd=args.worktree)
        if head.returncode:
            raise profile.Refusal('no commit at HEAD in %s: not a worktree, or nothing is committed' % args.worktree)
        commit = head.stdout.decode().strip()
    values = profile.load_at(args.worktree, commit)[0]
    blob = profile.git('show', '%s:%s' % (commit, profile.DEFAULT_PATH), cwd=args.worktree)
    return values, blob.stdout


def store_check(args):
    """(exit, lines) of the store check on the profile this run read; the commit's bytes go in on stdin."""
    named = ['--file', args.file] if args.file else ['--file', '/dev/stdin', '--worktree', args.worktree]
    done = subprocess.run([sys.executable, '-I', STORE_CHECK, *named], input=None if args.file else args.blob,
                          capture_output=True, check=False)
    lines = done.stdout.decode(errors='replace').splitlines()
    if done.returncode not in (0, 1):
        why = ' '.join(done.stderr.decode(errors='replace').split()) or 'exit %d' % done.returncode
        return 2, ['store check cannot run: %s' % why]
    return done.returncode, lines


def main(argv=None):
    parser = argparse.ArgumentParser(prog='evidence_tree.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--worktree', metavar='DIR', help='read factory.toml at a commit of this worktree')
    source.add_argument('--file', metavar='FACTORY_TOML', help='read this profile file: no repository, no home')
    parser.add_argument('--base', metavar='SHA', help='the commit whose profile is read (HEAD without it)')
    parser.add_argument('--check', action='store_true', help='list what is missing and the fix; write nothing')
    args = parser.parse_args(argv)
    if args.base and args.file:
        parser.error('--base goes with --worktree')
    try:
        values = read(args)
        paths = missing(values) if args.check else make(values)
    except (OSError, profile.Refusal) as error:
        print('evidence-tree: %s' % error, file=sys.stderr)
        return 2
    except RuntimeError as error:  # the reader of a block cannot load: its message is one line already
        print('evidence-tree: %s' % error, file=sys.stderr)
        return 2
    notice = jobs_page(values)[2]
    for path in paths:
        print('%s: %s' % ('made' if not args.check else 'stale' if path == stale(values) and os.path.exists(path)
                          else 'missing', path))
    if notice:
        print('notice: ' + notice)
    if not paths:
        print('complete: %s' % os.path.join(values['evidence']['root'], values['evidence']['tree']))
    code = 0
    if args.check and paths:
        named = (['--file', os.path.abspath(args.file)] if args.file else
                 ['--worktree', os.path.abspath(args.worktree)] + (['--base', args.base] if args.base else []))
        print('fix: ' + shlex.join(['python3', '-I', os.path.realpath(__file__)] + named))
        code = 1
    if args.check and values['docs']['evidence_check']:
        found, lines = store_check(args)
        for line in lines:
            print(line)
        code = max(code, found)
    return code


if __name__ == '__main__':
    sys.exit(main())
