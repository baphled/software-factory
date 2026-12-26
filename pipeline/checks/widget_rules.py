#!/usr/bin/env python3
"""widget_rules.py FILE...: name each widget line that breaks a rule of the owner's dashboard rule a script can read.

Reads every FILE, a widget's JavaScript, and prints one `FILE:N: rule R: WHAT` line per fault: by line, then by
pattern, files in argument order. The code text of a line is the line without its comments; `//` to the line's end and
`/*` to the first `*/` open only at the start of a line or after a space or a tab. No JavaScript is parsed.
- rule 7 ("drawn with the Charts plugin and Obsidian's DOM, Modal and CSS variables"): an `innerHTML`, `outerHTML` or
  `insertAdjacentHTML` write; `<svg` on a line; a colour literal (`#rgb`, `#rrggbb`, `rgb(`, `rgba(`, `hsl(`, `hsla(`)
  outside a `var(--...)` fallback. `rgb(var(...))` and `hsl(var(...))` take their colour from a variable: no fault.
- rule 3 ("there are no back buttons"): a string whose text is `Back`, beside it only spaces and at most one arrow.
- rule 5 ("One close control per pop-up (Obsidian's own)"): a string `Close`, `×`, a written `\\u00d7` or `&times;`
  in a file whose code names `Modal`.
The script opens each file to read only, writes nothing, starts no process and has no default path.
Exits: 0 (`widgets: N files, no fault`); 1 (one stdout line per fault); 2 (nothing on stdout: no argument gives a
usage line, a file that is missing, a folder, unreadable or not UTF-8 gives one `widget_rules: cannot read` line,
on stderr).
"""
import re
import sys

WRITE = re.compile(r'\.(innerHTML|outerHTML)\s*\+?=(?!=)|\.insertAdjacentHTML\s*\(')
SVG = re.compile(r'<svg\b')
FALLBACK = re.compile(r'var\(\s*--[\w-]+\s*,[^()]*(?:\([^()]*\)[^()]*)*\)')
COLOUR = re.compile(r'(?<![&\w])#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![\w-])|\b(?:rgb|hsl)a?\((?!\s*var\()')
# An arrow (U+2190 or U+2039): the character, or its `\u` text as written in the file.
BACK = re.compile(r'([\'"`])(?:\s*(?:\u2190|\u2039|\\u2190|\\u2039))?\s*Back\s*\1')
CLOSE = re.compile(r'([\'"`])(?:Close|×|\\u00d7|&times;)\1')
MODAL = re.compile(r'\bModal\b')


def code(lines):
    """The code text of each line of LINES, its comments dropped; the count of lines stays."""
    out, block = [], False
    for line in lines:
        text, n = '', 0
        while n < len(line):
            if block:
                end = line.find('*/', n)
                if end < 0:
                    break
                block, n = False, end + 2
            elif line[n:n + 2] in ('//', '/*') and (not n or line[n - 1] in ' \t'):
                if line[n + 1] == '/':
                    break
                block, n = True, n + 2
            else:
                text += line[n]
                n += 1
        out.append(text)
    return out


def faults(path, text):
    """The fault lines of the widget file PATH whose text is TEXT, in line and pattern order."""
    lines = code(text.split('\n'))
    modal = MODAL.search('\n'.join(lines))
    found = []
    for n, line in enumerate(lines, 1):
        hit = WRITE.search(line)
        if hit:
            found.append('%s:%d: rule 7: %s write; draw with Obsidian\'s DOM'
                         % (path, n, hit.group(1) or 'insertAdjacentHTML'))
        if SVG.search(line):
            found.append("%s:%d: rule 7: <svg in a string; draw with the Charts plugin or Obsidian's DOM" % (path, n))
        hit = COLOUR.search(FALLBACK.sub('var()', line))
        if hit:
            found.append('%s:%d: rule 7: colour literal %s; use a CSS variable' % (path, n, hit.group()))
        if BACK.search(line):
            found.append('%s:%d: rule 3: a Back control; pop-ups stack, no back buttons' % (path, n))
        if modal and CLOSE.search(line):
            found.append('%s:%d: rule 5: a second close control in a Modal; one close control per pop-up' % (path, n))
    return found


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print('usage: widget_rules.py FILE...', file=sys.stderr)
        return 2
    texts, errors = [], []
    for path in args:
        try:
            with open(path, encoding='utf-8') as handle:
                texts.append(handle.read())
        except (OSError, UnicodeDecodeError) as error:
            errors.append('widget_rules: cannot read %s: %s' % (path, error))
    if errors:
        print('\n'.join(errors), file=sys.stderr)
        return 2
    found = [fault for path, text in zip(args, texts) for fault in faults(path, text)]
    print('\n'.join(found) if found else 'widgets: %d files, no fault' % len(args))
    return int(bool(found))


if __name__ == '__main__':
    sys.exit(main())
