#!/usr/bin/env python3
"""evidence_docs.py: the pages of a project's evidence store against its documentation rules, read and never written.

  evidence_docs.py --file FACTORY_TOML [--jobs DIR]

FACTORY_TOML is a profile file (read as it is, with no repository). The store is `<evidence.root>/<evidence.tree>`. One
rule per kind of the rules page (`templates/evidence/documentation-rules.md`):
- plan (`PLAN-*.md` in `evidence.plans`): every front-matter value is one-line YAML, as `validate_plan.py` reads it; any
  other plan fault is the validator's. A plan the installed validator holds as written (its `AS_WRITTEN`, read from the
  `evidence.plan_validator` file in the plans folder, never run) is skipped.
- research note (`*.md` in `evidence.research`): the lines `checks/research.py` gives, none restated here.
- note and report (`*.md` in the folder `evidence.notes` or `evidence.reports` names, only when that key is set): the keys
  `status` (draft or final) and `created`, the width `docs.columns`, ISO dates, the file name and relative links.
- job file (`*/*.md` in --jobs DIR, else in `<evidence.root>/<evidence.jobs>` when that key is set; the option wins):
  the same, with no front matter required. The jobs folder's own `CONTEXT.md` is not a job file and is not read.
Skipped: templates, README.md, files that are not Markdown (`*.json` too), `PLAN-INDEX.md`, the delivery work folder
(`<evidence.attempts>/SLUG/work`), links of any kind (a link is never followed). A relative link must resolve inside the
store: the tree, the --jobs folder or the `jobs` folder beside `evidence.root`.

Prints one line per fault, `path:line: fault`. Exits 0 clean (also with `docs.evidence_check` off, which prints one line
and reads nothing), 1 faults, 2 unavailable (a profile that cannot be read, no evidence tree). A page it cannot decode or
a folder it cannot list is a fault line, and the run goes on. Standard library only.
"""
import argparse
import ast
import datetime
import hashlib
import os
import re
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
for folder in (os.path.dirname(HERE), HERE):
    sys.path.insert(0, folder)
import profile  # noqa: E402  (the factory's loader, beside this folder)
import research  # noqa: E402
import validate_plan  # noqa: E402

NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\.md')
ISO = re.compile(r'(?<![\w/.-])([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})(?![0-9])')
SLASH = re.compile(r'(?<![\w/.-])[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}(?![0-9])')
LINK = re.compile(r'\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)')
SCHEME = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*:')
PINS = re.compile(r'(?ms)^AS_WRITTEN = (\(.*?\))$')


def is_page(name):
    return name.endswith('.md') and name != 'README.md' and not name.lower().endswith('-template.md')


def is_plan(name):
    return is_page(name) and name.startswith('PLAN-') and name != 'PLAN-INDEX.md'


def pinned(path):
    """The sha256 digests the validator at `path` holds as written; read as text, never run. () when it is not there."""
    try:
        with open(path, encoding='utf-8') as handle:
            found = PINS.search(handle.read())
        value = ast.literal_eval(found[1]) if found else ()
    except (OSError, UnicodeDecodeError, ValueError, SyntaxError):
        return ()
    return tuple(item for item in value if isinstance(item, str)) if isinstance(value, tuple) else ()


class Check:
    def __init__(self, values, worktree, jobs):
        evidence = values['evidence']
        self.columns = values['docs']['columns']
        self.top = os.path.realpath(os.path.join(evidence['root'], evidence['tree']))
        self.attempts = os.path.realpath(os.path.join(self.top, evidence['attempts']))
        self.values, self.worktree, self.jobs = values, worktree, jobs
        beside = os.path.join(os.path.dirname(os.path.realpath(evidence['root'])), 'jobs')
        self.roots = [self.top, beside] + ([os.path.realpath(jobs)] if jobs else [])
        self.found = []

    def add(self, path, line, fault):
        if (path, line, fault) not in self.found:
            self.found.append((path, line, fault))

    def listing(self, folder, keep):
        """The paths of the regular, unlinked files of `folder` that `keep` takes; a folder it cannot list is a fault."""
        if not os.path.lexists(folder):
            return []
        try:
            names = sorted(os.listdir(folder))
        except OSError as error:
            self.add(folder, 1, 'cannot read the folder: %s' % (error.strerror or error))
            return []
        paths = [os.path.join(folder, name) for name in names if keep(name)]
        return [path for path in paths if os.path.isfile(path) and not os.path.islink(path)]

    def in_work(self, path):
        parts = os.path.relpath(os.path.realpath(path), self.attempts).split(os.sep)
        return parts[0] != '..' and len(parts) > 2 and parts[1] == 'work'

    def pages(self, folder, keep, rule):
        for path in self.listing(folder, keep):
            if self.in_work(path):
                continue
            try:
                with open(path, 'rb') as handle:
                    raw = handle.read()
                rule(path, raw, raw.decode('utf-8'))
            except OSError as error:
                self.add(path, 1, 'cannot read the page: %s' % (error.strerror or error))
            except UnicodeDecodeError:
                self.add(path, 1, 'cannot decode the page: it is not UTF-8')

    def sub(self, rel):
        """The real folder `rel` names under the tree, or None (with a fault) when it leaves the tree."""
        folder = os.path.realpath(os.path.join(self.top, rel))
        if profile.under(folder, self.top) and folder != self.top:
            return folder
        self.add(os.path.join(self.top, rel), 1, 'the folder leaves the tree (a link out of it)')
        return None

    # -- the rules, one per kind --------------------------------------------------------------------------------

    def plan(self, path, raw, text):
        if hashlib.sha256(raw).hexdigest() in self.held:
            return
        lines = text.split('\n')
        if lines[:1] != ['---'] or '---' not in lines[1:]:
            return  # no front matter is the validator's to refuse
        for number, line in enumerate(lines[1:lines.index('---', 1)], 2):
            found = re.fullmatch(r'([a-z]+): (\S.*)', line)
            try:
                if found:
                    validate_plan._yaml(found[1], found[2])
            except ValueError as error:
                self.add(path, number, str(error))

    def research(self, path, raw, text):
        try:
            for why in research.note_problems(self.worktree, text):
                self.add(path, 1, why)
        except (research.Start, research.Cannot, OSError) as error:
            self.add(path, 1, 'the research check cannot run: %s' % error)

    def keys(self, path, text):
        lines = text.split('\n')
        meta, _ = research.front_matter(text)
        if meta is None:
            return self.add(path, 1, 'no front matter: start with a --- block holding status and created')
        for key in ('status', 'created'):
            number = next((i for i, line in enumerate(lines, 1) if line.startswith(key + ':')), 1)
            value = (meta.get(key) or '').strip('"\'')
            if key not in meta or not value:
                self.add(path, number, 'front matter: %s is missing or empty' % key)
            elif key == 'status' and value not in ('draft', 'final'):
                self.add(path, number, 'front matter: status %r is not draft or final' % value)
            elif key == 'created' and not ISO.search(value):
                self.add(path, number, 'front matter: created %r is not a YYYY-MM-DD date' % value)

    def writing(self, path, text, front):
        """The rules of a note, a report and a job file: the file name, the width, the dates and the links."""
        if not NAME.fullmatch(os.path.basename(path)):
            self.add(path, 1, 'file name is not lowercase words joined by hyphens, then .md')
        if front:
            self.keys(path, text)
        for number, line, inside in research.walk(text.split('\n'))[0]:
            if inside:
                continue
            number += 1
            if len(line) > self.columns and not line.lstrip().startswith('|') and ' ' in line[self.columns:]:
                self.add(path, number, 'line is %d columns, over %d' % (len(line), self.columns))
            for match in ISO.finditer(line):
                try:
                    if len(match[2]) != 2 or len(match[3]) != 2:
                        raise ValueError
                    datetime.date(*map(int, match.groups()))
                except ValueError:
                    self.add(path, number, 'date %s is not a valid YYYY-MM-DD date' % match[0])
            if SLASH.search(line):
                self.add(path, number, 'date %s is not YYYY-MM-DD' % SLASH.search(line)[0])
            for match in LINK.finditer(line):
                self.link(path, number, match[1])

    def link(self, path, number, target):
        target = urllib.parse.unquote(re.split('[#?]', target)[0])
        if not target or SCHEME.match(target):
            return
        full = os.path.realpath(os.path.join(os.path.dirname(path), target))
        if not any(profile.under(full, root) for root in self.roots):
            self.add(path, number, 'link target %s is outside the store' % target)
        elif not os.path.exists(full):
            self.add(path, number, 'link target %s does not resolve' % target)

    def run(self):
        evidence = self.values['evidence']
        plans = os.path.realpath(os.path.join(self.top, evidence['plans']))
        self.held = pinned(os.path.join(plans, evidence['plan_validator']))
        self.pages(plans, is_plan, self.plan)
        for key, rule in (('research', self.research), ('notes', None), ('reports', None)):
            folder = evidence[key] and self.sub(evidence[key])
            if folder:
                self.pages(folder, is_page, rule or (lambda path, raw, text: self.writing(path, text, True)))
        if self.jobs:
            for name in self.listing_dirs(self.jobs):
                self.pages(os.path.join(self.jobs, name), is_page, lambda path, raw, text: self.writing(path, text, False))

    def listing_dirs(self, folder):
        if not os.path.lexists(folder):
            return []
        try:
            names = sorted(os.listdir(folder))
        except OSError as error:
            self.add(folder, 1, 'cannot read the folder: %s' % (error.strerror or error))
            return []
        return [name for name in names if os.path.isdir(os.path.join(folder, name))
                and not os.path.islink(os.path.join(folder, name))]


def main(argv=None):
    parser = argparse.ArgumentParser(prog='evidence_docs.py', description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument('--file', required=True)
    parser.add_argument('--jobs')
    parser.add_argument('--worktree', default='.')  # the repository a research note's base is looked up in
    args = parser.parse_args(argv)
    try:
        with open(args.file, 'rb') as handle:
            values = profile.validate_profile(profile.parse(handle.read(), args.file, 'the file'), args.file, 'the file')
    except (OSError, profile.Refusal) as error:
        print('evidence_docs: unavailable: %s' % ' '.join(str(error).split()), file=sys.stderr)
        return 2
    if not values['docs']['evidence_check']:
        print('evidence_docs: docs.evidence_check is off: no page was read')
        return 0
    evidence = values['evidence']
    top = os.path.join(evidence['root'], evidence['tree'])
    if not os.path.isdir(top):
        print('evidence_docs: unavailable: no evidence tree at %s' % top, file=sys.stderr)
        return 2
    jobs = args.jobs
    if not jobs and evidence['jobs']:
        jobs = os.path.realpath(os.path.join(evidence['root'], evidence['jobs']))
        if not profile.under(jobs, os.path.realpath(evidence['root'])):
            print('evidence_docs: unavailable: evidence.jobs leaves the evidence root', file=sys.stderr)
            return 2
    check = Check(values, args.worktree, jobs)
    check.run()
    for path, number, fault in check.found:
        print('%s:%d: %s' % (path, number, fault))
    if not jobs:
        print('evidence_docs: no --jobs folder named: job files were not read')
    return 1 if check.found else 0


if __name__ == '__main__':
    sys.exit(main())
