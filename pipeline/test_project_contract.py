"""The contract page and the profile schema agree.

`stages/00-project-contract.md` is the one page that says what the factory needs from a project: the profile's keys,
the commands and gates a project supplies, the runtime home, the harness it assumes, and the gaps still open. Its table
of profile keys is checked against the schema of `profile.py`, which this spec imports and never copies: every key
the schema defines is in the table, every key in the table is in the schema, and a key the table calls required or
optional is so in the schema. A table row may name several keys that share a reader. A key is `section.key`; the
top-level `schema`, `name` and `gates` are bare, and a gate's fields are `gates[].field` (a command table's fields
are those of a gate's output, described in the page's prose, so only its name is a key). The page has the
contract headings, the entry file and the README's profile section link it, and each file:line it cites for a
known gap exists.
"""

import os
import re
import unittest

import profile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STEM = '00-project-contract'
PAGE = os.path.join(ROOT, 'stages', STEM + '.md')
HEADINGS = ('## Inputs', '## Process', '## Outputs', '## Check', '## Known gaps')
TABLE = '### Profile keys'
KEY = re.compile(r'`([a-z_]+(?:\[\])?(?:\.[a-z_]+)*)`')
CITED = re.compile(r'`([A-Za-z0-9_./-]+\.(?:sh|py)):([0-9]+)(?:-([0-9]+))?`')


def read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def page():
    """The page's text; a missing page is a failure naming it, never an error."""
    if not os.path.isfile(PAGE):
        raise AssertionError('stages/%s.md is missing' % STEM)
    return read(PAGE)


def schema_keys():
    """Every key the schema defines, as {name: 'required' or 'optional'}, from profile.SCHEMA itself."""
    found = {}

    def status(spec):
        return 'optional' if isinstance(spec, profile.Opt) else 'required'

    for name, spec in profile.SCHEMA.items():
        if isinstance(spec, dict):
            for key, inner in spec.items():
                found['%s.%s' % (name, key)] = status(inner)
        elif isinstance(spec, profile.List) and isinstance(spec.item, dict):
            found[name] = 'required'
            for key, inner in spec.item.items():
                found['%s[].%s' % (name, key)] = status(inner)
        else:
            found[name] = status(spec)
    return found


def table_rows():
    """The profile-key table's rows as (keys named in the first cell, status word of the second cell)."""
    text = page()
    if TABLE not in text:
        raise AssertionError('the page has no %r heading' % TABLE)
    body = text[text.index(TABLE) + len(TABLE):]
    end = re.search(r'\n#', body)
    rows = []
    for line in (body[:end.start()] if end else body).splitlines():
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if line.startswith('|') and len(cells) > 1 and KEY.search(cells[0]):
            rows.append((KEY.findall(cells[0]), (re.match(r'[a-z]+', cells[1]) or [''])[0]))
    return rows


def section(text, heading):
    if heading not in text:
        raise AssertionError('no %s heading' % heading)
    start = text.index(heading)
    end = text.find('\n## ', start + len(heading))
    return text[start:] if end < 0 else text[start:end]


class ProjectContractTest(unittest.TestCase):
    def test_the_page_has_the_contract_headings_in_order_and_its_do_not_load_line(self):
        text = page()
        found = [text.find(heading) for heading in HEADINGS]
        self.assertNotIn(-1, found, 'the page lacks a heading of %s' % (HEADINGS,))
        self.assertEqual(found, sorted(found))
        self.assertIn('\nDo NOT load: ', text)

    def test_every_key_the_schema_defines_is_in_the_table(self):
        named = {key for keys, _ in table_rows() for key in keys}
        self.assertEqual(sorted(set(schema_keys()) - named), [], 'in the schema, not in the page')

    def test_every_key_in_the_table_is_in_the_schema(self):
        named = {key for keys, _ in table_rows() for key in keys}
        self.assertEqual(sorted(named - set(schema_keys())), [], 'in the page, not in the schema')

    def test_a_key_is_named_once(self):
        named = [key for keys, _ in table_rows() for key in keys]
        self.assertEqual(sorted({key for key in named if named.count(key) > 1}), [])

    def test_the_table_says_required_or_optional_as_the_schema_does(self):
        wanted = schema_keys()
        wrong = sorted(key for keys, word in table_rows() for key in keys if key in wanted and wanted[key] != word)
        self.assertEqual(wrong, [], 'the status word differs from the schema (required or optional)')

    def test_the_entry_file_and_the_readme_profile_section_link_the_page(self):
        link = 'stages/%s.md' % STEM
        self.assertIn('](%s)' % link, read(os.path.join(ROOT, 'AGENTS.md')))
        self.assertIn('](%s)' % link, section(read(os.path.join(ROOT, 'README.md')), '## The profile'))

    def test_each_file_and_line_the_page_cites_exists(self):
        cited = CITED.findall(page())
        self.assertTrue(cited, 'the known gaps cite no file:line')
        for name, first, last in cited:
            path = os.path.join(ROOT, name) if '/' in name else os.path.join(HERE, name)
            self.assertTrue(os.path.isfile(path), '%s is cited and is not a file' % name)
            lines = len(read(path).splitlines())
            self.assertLessEqual(int(last or first), lines, '%s:%s is past the end (%d lines)' % (name, first, lines))
            self.assertLessEqual(int(first), int(last or first))


if __name__ == '__main__':
    unittest.main()
