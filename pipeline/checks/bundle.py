#!/usr/bin/env python3
"""bundle.py [--root DIR]: refuse a bundle manifest that misses a name the route uses or holds an unclean file.

Reads DIR/templates/pi/bundle.json (software-factory-bundle-v1) and DIR/factory.toml. A source is a regular,
non-link file under templates/pi/; a target is under `~/`; a name is bundled or external, never both; no entry has a
`sha256` key. The agents of `[review]` (default signer `factory-signer`), skills named "the X skill" and agents
named `agents/X.md` in the route's pages must be bundled or external, with the same kind. A bundled file holds no
secret token, no home path and no text owner_routing.py refuses; a Markdown file also no `.pem` or `keys/<file>`.
A source that starts with `---` has front matter a strict YAML subset accepts (`front_matter_faults`).
Exits: 0; 1 (one `path: fault` per fault on stderr); 2 manifest or profile unreadable.
"""
import argparse
import glob
import json
import os
import re
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import owner_routing  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
KINDS = ('agent', 'skill', 'prompt', 'command', 'extension')
PAGES = ('stages/*.md', 'workflow/**/*.md', 'templates/**/*.md', 'README.md', 'AGENTS.md')
SKILL = re.compile(r'\bthe `?([A-Za-z][A-Za-z0-9_-]*)`? skill\b')
AGENT = re.compile(r'\bagents/([A-Za-z0-9_-]+)\.md\b')
SECRET = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?<![A-Za-z0-9])(?:ghp_|gho_|github_pat_|sk-ant-|AKIA'
                    r'|xox[abp]-)')
HOME = re.compile(r'/home/[^/\s]+/|/Users/[^/\s]+/|~/Projects/|~/Dropbox/')
KEYPATH = re.compile(r'\.pem\b|\bkeys/[\w.-]+')
PAIR = re.compile(r'[A-Za-z_][\w-]*:(?: (.*))?$')
QUOTED = {'"': re.compile(r'"(?:[^"\\]|\\.)*"'), "'": re.compile(r"'(?:[^']|'')*'")}
INDICATORS = '?:,[]{}#&*!|>\'"%@`'


def content_faults(path, text):
    """The fault strings of one bundled file's TEXT."""
    rules = [(SECRET, 'holds a secret'), (HOME, 'holds a home path')]
    rules += [(KEYPATH, 'holds a key path')] * path.endswith('.md')
    found = ['%s:%d: %s' % (path, n, why) for n, line in enumerate(text.split('\n'), 1)
             for rule, why in rules if rule.search(line)]
    return found + ['%s:%d: owner routing: %s' % (path, n, s) for n, s in owner_routing.faults(text)]


def scalar_fault(value):
    """Why a strict YAML reader refuses the scalar VALUE, or ''."""
    if not value:
        return ''
    if value[0] in '"\'':
        return '' if QUOTED[value[0]].fullmatch(value) else 'unbalanced %s quote' % value[0]
    if value[0] in INDICATORS or value[0] == '-' and value[1:2] in ('', ' '):
        return 'value starts with %s' % value[0]
    return next((why for bad, why in ((': ', 'unquoted ": "'), (' #', 'unquoted " #"')) if bad in value), '')


def front_matter_faults(path, text):
    """The fault strings of the front matter of TEXT, when it starts with `---`."""
    lines = text.split('\n')
    if not lines[0].startswith('---'):
        return []
    end = next((n for n, line in enumerate(lines[1:], 1) if line.startswith('---')), 0)
    if lines[0] != '---' or not end or lines[end] != '---':
        return ['%s:1: front matter: not closed by a "---" line' % path]
    found = []
    for n, line in enumerate(lines[1:end], 2):
        pair, item = PAIR.match(line), line.startswith('- ')
        why = 'not "key: value" or "- item"'
        if pair or item:
            why = scalar_fault((pair.group(1) or '') if pair else line[2:])
        found += ['%s:%d: front matter: %s' % (path, n, why)] * bool(why)
    return found


def manifest_faults(root, manifest):
    """The faults of MANIFEST's own shape and of the files it names."""
    base = os.path.join(root, 'templates', 'pi')
    found, names = [], {}
    if manifest.get('schema') != 'software-factory-bundle-v1':
        found.append('bundle.json: schema is not software-factory-bundle-v1')
    for group in ('files', 'external'):
        for entry in manifest.get(group, []):
            name = entry.get('name')
            if 'sha256' in entry:
                found.append('bundle.json: %s has a sha256 key' % name)
            if entry.get('kind') not in KINDS:
                found.append('bundle.json: %s has kind %s' % (name, entry.get('kind')))
            if name in names and names[name][0] != group:
                found.append('bundle.json: %s is both bundled and external' % name)
            names[name] = (group, entry.get('kind'))
            if group == 'external' and not entry.get('reason'):
                found.append('bundle.json: external %s has no reason' % name)
    for entry in manifest.get('files', []):
        for where in entry.get('targets', {}).values():
            if not where.startswith('~/') or '..' in where.split('/'):
                found.append('bundle.json: %s target %s is not under ~/' % (entry.get('name'), where))
        path = os.path.join(base, entry.get('source', ''))
        real = os.path.realpath(path)
        if os.path.islink(path) or not os.path.isfile(path) or not real.startswith(os.path.realpath(base) + os.sep):
            found.append('%s: source is missing, not a regular file or outside templates/pi' % entry.get('source'))
            continue
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        found += content_faults(entry['source'], text) + front_matter_faults(entry['source'], text)
    return found, {name: kind for name, (_, kind) in names.items()}


def route(root, review):
    """The (kind, name, where) the route names."""
    names = [review.get(key) for key in ('default_agent', 'rebase_agent')] + review.get('plan_reviewers', [])
    named = [('agent', name, 'factory.toml') for name in names + review.get('signers', ['factory-signer'])]
    for pattern in PAGES:
        for path in sorted(glob.glob(os.path.join(root, pattern), recursive=True)):
            if os.path.isfile(path):
                with open(path, encoding='utf-8') as handle:
                    text = handle.read()
                where = os.path.relpath(path, root)
                named += [('skill', n, where) for n in SKILL.findall(text)]
                named += [('agent', n, where) for n in AGENT.findall(text)]
    return [item for item in named if item[1]]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', default=ROOT)
    root = parser.parse_args(argv).root
    try:
        with open(os.path.join(root, 'templates', 'pi', 'bundle.json'), encoding='utf-8') as handle:
            manifest = json.load(handle)
        with open(os.path.join(root, 'factory.toml'), 'rb') as handle:
            review = tomllib.load(handle).get('review', {})
        found, covered = manifest_faults(root, manifest)
        found += ['%s: %s %s is neither bundled nor external' % (where, kind, name)
                  for kind, name, where in route(root, review) if covered.get(name) != kind]
    except (OSError, ValueError, AttributeError, TypeError) as error:
        print('bundle: cannot read the manifest or the profile: %s' % error, file=sys.stderr)
        return 2
    print('\n'.join(sorted(set(found))) if found else 'OK: the bundle covers the route and is clean',
          file=sys.stderr if found else sys.stdout)
    return int(bool(found))


if __name__ == '__main__':
    sys.exit(main())
