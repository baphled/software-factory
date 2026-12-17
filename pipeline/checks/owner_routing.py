#!/usr/bin/env python3
"""owner_routing.py: refuse text that hands an install or a signature to a person instead of an agent.

  owner_routing.py [--file PATH...]

Agents run every install and every signature through the factory's own commands. Without --file the set is
`stages/*.md`, `workflow/**/*.md`, `templates/**/*.md`, `README.md`, `AGENTS.md`, `factory.toml`, the leading comment
of `pipeline/*.sh`, and the module and function docstrings of `pipeline/**/*.py` and `signers/*.py`, read from the
repository this file sits in. A `.py` file is read by its docstrings, a `.sh` file by its leading comment, any other
file whole. Text splits into sentences at `.` before a space or the end, at `;` and at a blank line. A sentence is a
fault when it holds two kinds of word. The first kind is the word owner (not `owner/name`). The second kind is a
signing or install object: a command of the pipeline (plans_install, approve.sh, attest.sh, attest.py), a step
(plan-approval, plan approval, PLAN-INDEX, go-ahead, ack-validator, as-written), the installer, or a form of the verb
sign. The phrase `agents never` counts as the first kind. The phrase `agents never` followed by `run` is a fault alone.
Phrases that stay are blanked first: owner-only, owner only, its owner, owner alone, owner-session, `signing key`, and
the owner's words. A prohibition aimed at that person is blanked too (the NEGATED pattern below spells out the three
forms). A sentence that held one is also a fault when what remains still holds a signing object. No marker exempts a
sentence. Standard library only; no home, no network.

Exits: 0 (one OK line on stdout); 1 (one `path:line: sentence` per fault on stderr, after every file is read);
2 a file cannot be read or parsed.
"""
import argparse
import ast
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT = ('stages/*.md', 'workflow/**/*.md', 'templates/**/*.md', 'README.md', 'AGENTS.md', 'factory.toml',
           'pipeline/*.sh', 'pipeline/**/*.py', 'signers/*.py')
KEPT = re.compile(r"owner-only|owner only|its owner|owner alone|owner's words|owner-session|signing key",
                  re.IGNORECASE)
OWNER = re.compile(r'\bowner\b(?!/)', re.IGNORECASE)
OBJECT = re.compile(r'plans_install|approve\.sh|attest\.sh|attest\.py|plan-approval|plan approval|PLAN-INDEX'
                    r'|ack-validator|as-written|go-ahead|\binstaller\b'
                    r'|\bsign(?:s|ed|ing|ature|atures)?\b', re.IGNORECASE)
NEVER = re.compile(r'\bagents never\b', re.IGNORECASE)
NEVER_RUN = re.compile(r'\bagents never run\b', re.IGNORECASE)
_VERB = r'(?:sign|run|install)(?:s|ed|ing)?|ran'
_STOP = (r'(?:but|and|or|then|until|unless|before|after|when|once|while|if|so|without|yet|except|because|since'
         r'|though|although)')
_REST = r'(?:(?!,|:|\s+' + _STOP + r'\s).)*'
# Forms: `owner` + never/does not/doesn't/need not/must not/will not + sign|run|install; `owner` + sign|run|install
# + nothing; no|nothing + up to six words + waits on|for the owner. A span runs to the sentence end or the first
# comma or colon, or a joining word such as but, and, then, until, unless, before, when, if or because. The `no`
# form starts the sentence.
NEGATED = re.compile(r'\bowner\s+(?:never|does\s+not|doesn[\'\u2019]t|need\s+not|must\s+not|will\s+not)\s+(?:'
                     + _VERB + r')\b'
                     + _REST + r'|\bowner\s+(?:' + _VERB + r')\s+nothing\b' + _REST
                     + r'|\A[\s*>#-]*(?:no|nothing)\s+(?:(?!' + _STOP + r'\b)\w+\s+){0,6}?'
                     + r'waits\s+(?:on|for)\s+the\s+owner\b' + _REST,
                     re.IGNORECASE | re.DOTALL)
SPLIT = re.compile(r'\.(?=\s|$)|;|\n\s*\n')


def _space(match):
    return re.sub(r'[^\n]', ' ', match[0])


def faults(text, first=1):
    """The (line, sentence) of every fault in TEXT, whose first line is number FIRST."""
    found = []
    start = 0
    for end in [m.end() for m in SPLIT.finditer(text)] + [len(text)]:
        sentence = text[start:end]
        kept = KEPT.sub(_space, sentence)
        seen = NEGATED.sub(_space, kept)
        negated = seen != kept
        if (NEVER_RUN.search(kept) or (NEVER.search(kept) and OBJECT.search(kept))
                or (OBJECT.search(seen) and (negated or OWNER.search(seen)))):
            lead = len(sentence) - len(sentence.lstrip())
            found.append((first + text.count('\n', 0, start + lead),
                          ' '.join(sentence.split())))
        start = end
    return found


def docstrings(source):
    """The (first line, text) of the module and every function and class docstring in SOURCE."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            head = node.body[0]
            if (isinstance(head, ast.Expr) and isinstance(head.value, ast.Constant)
                    and isinstance(head.value.value, str)):
                out.append((head.value.lineno, head.value.value))
    return out


def leading_comment(source):
    """The (first line, text) of the comment block at the top of a shell file, after any `#!` line."""
    lines = source.split('\n')
    begin = 1 if lines and lines[0].startswith('#!') else 0
    block = []
    for line in lines[begin:]:
        if not line.startswith('#'):
            break
        block.append(line[1:])
    return [(begin + 1, '\n'.join(block))]


def check_file(path):
    """The faults of one file as (line, sentence); OSError, UnicodeDecodeError or SyntaxError when unreadable."""
    with open(path, encoding='utf-8') as handle:
        source = handle.read()
    if path.endswith('.py'):
        parts = docstrings(source)
    elif path.endswith('.sh'):
        parts = leading_comment(source)
    else:
        parts = [(1, source)]
    return [fault for first, text in parts for fault in faults(text, first)]


def default_files():
    """The default set, sorted."""
    found = set()
    for pattern in DEFAULT:
        found.update(glob.glob(os.path.join(ROOT, pattern), recursive=True))
    return sorted(path for path in found if os.path.isfile(path))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--file', nargs='+', metavar='PATH', help='check these files instead of the default set')
    args = parser.parse_args(argv)
    bad = 0
    unreadable = 0
    for path in args.file or default_files():
        try:
            found = check_file(path)
        except (OSError, UnicodeDecodeError, SyntaxError) as error:
            print('owner_routing: cannot read %s: %s' % (path, error), file=sys.stderr)
            unreadable += 1
            continue
        for line, sentence in found:
            print('%s:%d: %s' % (os.path.relpath(path, ROOT) if not args.file else path, line, sentence),
                  file=sys.stderr)
            bad += 1
    if unreadable:
        return 2
    if bad:
        return 1
    print('OK: no text routes a signature or an install to the owner')
    return 0


if __name__ == '__main__':
    sys.exit(main())
