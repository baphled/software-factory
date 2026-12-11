"""publisher_projects.py: the one gate every write of the publisher's projects.toml goes through.

`check(text)` applies the publisher's own rules (`runner.admission.supervisor`: NAME, MODES, valid_branch, imported, not
copied) to the NEW text and raises `Invalid` naming the offending table's field and nothing else (never a value, a token
or the file). `rewrite_projects(home, text)` checks, then replaces `<home>/projects.toml` atomically, owner-only; a text
that fails is never written. `faults(text)` lists every (table number, field) that fails, for `--projects-repair`.
"""
import os
import re
import sys
import tempfile
import tomllib

FACTORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Invalid(ValueError):
    """The text would be refused by the publisher; the message names a field only."""


def rules():
    if FACTORY not in sys.path:
        sys.path.insert(0, FACTORY)
    from runner.admission import supervisor
    return supervisor


def tables_of(text):
    try:
        tables = tomllib.loads(text).get('project', [])
    except tomllib.TOMLDecodeError:
        raise Invalid('projects.toml is not valid TOML') from None
    return tables if isinstance(tables, list) else []


def faults(text):
    """(table number from 1, field) for each rule a table breaks, in file order; a repeated name or repository is
    reported on the later table."""
    rule, found, names, repositories = rules(), [], set(), set()
    for number, table in enumerate(tables_of(text), 1):
        if not isinstance(table, dict):
            found.append((number, 'project'))
            continue
        mode = table.get('mode')
        bad = []
        if not isinstance(table.get('name'), str) or not rule.NAME.fullmatch(table['name']):
            bad.append('name')
        if mode not in rule.MODES:
            bad.append('mode')
        if not isinstance(table.get('repository'), str) or not table['repository']:
            bad.append('repository')
        for field, value in (('repository_id', table.get('repository_id')),
                             ('poll', table.get('poll', 60 if mode == 'shadow' else 15))):
            if type(value) is not int or value <= 0:
                bad.append(field)
        if not rule.valid_branch(table.get('branch')):
            bad.append('branch')
        if 'name' not in bad and table['name'] in names:
            bad.append('name')
        if 'repository' not in bad and table['repository'] in repositories:
            bad.append('repository')
        if 'name' not in bad:
            names.add(table['name'])
        if 'repository' not in bad:
            repositories.add(table['repository'])
        found.extend((number, field) for field in bad)
    return found


def check(text):
    found = faults(text)
    if found:
        number, field = found[0]
        raise Invalid('projects.toml: [[project]] %d has an invalid or repeated field: %s' % (number, field))


def rewrite_projects(home, text):
    """Write `text` as `<home>/projects.toml` only when it passes `check`."""
    check(text)
    home = os.path.expanduser(home)
    os.makedirs(home, mode=0o700, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(dir=home, prefix='.new-')
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(text.encode('utf-8'))
        os.chmod(temp, 0o600)
        os.replace(temp, os.path.join(home, 'projects.toml'))
    except BaseException:
        os.unlink(temp)
        raise


def proposed_name(table):
    """The repository slug lower-cased with `/` and `.` turned to `-`, or None when that is not a valid NAME."""
    slug = table.get('repository')
    if not isinstance(slug, str):
        return None
    name = slug.lower().replace('/', '-').replace('.', '-')
    return name if rules().NAME.fullmatch(name) else None


def repair(text):
    """(new text, [(old name, new name)], [(table number, field)] it will not guess). A table failing only `name` gets
    the proposed name when no other table uses it; every other fault is returned, and the text is then unchanged."""
    found = faults(text)
    tables = tables_of(text)
    fields = {}
    for number, field in found:
        fields.setdefault(number, []).append(field)
    chunks = re.split(r'(?m)^(?=\[\[project\]\])', text)
    editable = len(chunks) == len(tables) + 1 if tables else False
    used = {t.get('name') for n, t in enumerate(tables, 1) if t.get('name') is not None and 'name' not in fields.get(n, ())}
    changes, unresolved = [], []
    for number, bad in sorted(fields.items()):
        new = proposed_name(tables[number - 1]) if bad == ['name'] else None
        old = tables[number - 1].get('name')
        pattern = re.compile(r'(?m)^name = ".*"$')
        if new is None or new in used or not editable or not isinstance(old, str) or not pattern.search(chunks[number]):
            unresolved.extend((number, field) for field in bad)
            continue
        used.add(new)
        chunks[number] = pattern.sub(lambda _m: 'name = "%s"' % new, chunks[number], count=1)
        changes.append((old, new))
    return (text if unresolved else ''.join(chunks)), changes, unresolved
