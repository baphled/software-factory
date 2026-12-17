"""Every command the docs show as a bare `pipeline/<name>.py|.sh ...` is runnable as written: the file is executable
and starts with a shebang. A command shown with `python3` or `bash` before it is not held to this."""

import glob
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = ('README.md', 'AGENTS.md', 'stages/*.md', 'workflow/**/*.md', 'templates/**/*.md')
# A command: optional `$ `, optional NAME=value words, then the path as the first word.
COMMAND = re.compile(r'(?:\$ )?(?:[A-Z_]+=\S+\s+)*(pipeline/[A-Za-z0-9_-]+\.(?:py|sh))(?=\s|$)')
SPAN = re.compile(r'`([^`]+)`')


def documents():
    for pattern in DOCS:
        yield from sorted(glob.glob(os.path.join(ROOT, pattern), recursive=True))


def commands(text):
    """(line number, script) of each bare command: a fenced line, or an inline span with an argument (a span that is
    only the path names the file and is not a command)."""
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith('```'):
            fenced = not fenced
            continue
        for span in [line.strip()] if fenced else SPAN.findall(line):
            found = COMMAND.match(span)
            if found and (fenced or len(span.split()) > 1):
                yield number, found.group(1)


class DocumentedCommands(unittest.TestCase):
    def test_the_scan_finds_the_known_commands(self):
        text = '`pipeline/a.py X` and `pipeline/b.py`\n```sh\nFOO=1 pipeline/c.sh  # x\npython3 pipeline/d.py\n```\n'
        self.assertEqual(list(commands(text)), [(1, 'pipeline/a.py'), (3, 'pipeline/c.sh')])

    def test_every_documented_bare_command_is_executable_and_has_a_shebang(self):
        found = {}
        for path in documents():
            with open(path, encoding='utf-8') as handle:
                for number, script in commands(handle.read()):
                    found.setdefault(script, '%s:%d' % (os.path.relpath(path, ROOT), number))
        self.assertTrue(found)
        bad = []
        for script, where in sorted(found.items()):
            full = os.path.join(ROOT, script)
            if not os.path.isfile(full):
                bad.append('%s (%s): no such file' % (script, where))
                continue
            with open(full, 'rb') as handle:
                shebang = handle.read(2) == b'#!'
            if not os.access(full, os.X_OK) or not shebang:
                bad.append('%s (%s): not executable or no #! line' % (script, where))
        self.assertEqual(bad, [], 'a documented command must run as written: chmod +x and a #! line')


if __name__ == '__main__':
    unittest.main()
