"""Specs for pipeline/checks/widget_rules.py: each widget line that breaks a rule a script can read (rules 3, 5 and 7
of the owner's dashboard rule) is one fault line, comments skipped; exit 0, 1 and 2; nothing written. Each spec runs
the check as a command; no store, no network."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'checks', 'widget_rules.py')
FROZEN = 'factory-home' + '.js'  # the frozen Home widget and a plan id, joined nowhere: neither source names them
PLAN = 'PLAN' + '-SF'
USAGE = 'usage: widget_rules.py FILE...\n'
PASS = 'widgets: %d files, no fault\n'
CANNOT = 'widget_rules: cannot read '
HEAD = 'const { Modal } = require("obsidian");\n'
FAULTY = HEAD + r'''box.innerHTML = draw();
const art = `<svg viewBox="0 0 9 9"></svg>`;
el.style.color = "#3b7dd8";
bar.createEl("button", { text: "\u2190 Back" });
head.createEl("button", { text: "Close" });
'''
# FAULTY's faults as (line, rule, WHAT); line 1 only names Modal.
FIVE = ((2, 7, "innerHTML write; draw with Obsidian's DOM"),
        (3, 7, "<svg in a string; draw with the Charts plugin or Obsidian's DOM"),
        (4, 7, 'colour literal #3b7dd8; use a CSS variable'),
        (5, 3, 'a Back control; pop-ups stack, no back buttons'),
        (6, 5, 'a second close control in a Modal; one close control per pop-up'))
BOTH = 'el.innerHTML = "#fff";\nlist.insertAdjacentHTML("beforeend", s);\n'
IAH = 'insertAdjacentHTML write; draw with Obsidian\'s DOM'  # the method branch of pattern 1
BOTH_OUT = ((1, 7, FIVE[0][2]), (1, 7, 'colour literal #fff; use a CSS variable'), (2, 7, IAH))
SPARSE = ''.join(line + '\n\n' for line in FAULTY.splitlines())  # FAULTY, a blank line after each line
SPARSE_OUT = tuple((2 * n - 1, rule, what) for n, rule, what in FIVE)  # each fault two lines further down
ALL_FIVE = HEAD + 'head.innerHTML = `<svg fill="#fff" stroke="#abc">`; b("\\u2190 Back"); c("Close");\n'
# One spelling per line, each the only hit of its pattern on that line, so a one-point break of the pattern drops
# that line's fault: `+=` (innerHTML); the ← and ‹ characters and the written \\u2039 (Back); the single
# quote and the backtick (Back and Close). The file names Modal.
KINDS = HEAD + 'box.innerHTML += x;\na("← Back");\nb(\'‹ Back\');\nc(`\\u2039 Back`);\nd(\'Close\');\ne(`×`);\n'
KINDS_OUT = ((2, 7, FIVE[0][2]), (3, 3, FIVE[3][2]), (4, 3, FIVE[3][2]), (5, 3, FIVE[3][2]), (6, 5, FIVE[4][2]),
             (7, 5, FIVE[4][2]))
ALL_OUT = ((2, 7, FIVE[0][2]), (2, 7, FIVE[1][2]), (2, 7, BOTH_OUT[1][2]), (2, 3, FIVE[3][2]), (2, 5, FIVE[4][2]))
CLEAN = HEAD + r'''tone = "var(--text-normal, #222)"; shade = 'var(--a, rgba(0,0,0,.1))';
ink = "rgb(var(--sf-purple))"; mark = "&#215;"; tip = "url(#sf-tip)";
if (el.innerHTML === "") text = "Backlog";
chip = "sf2-back"; glyph = "\u2715"; pad = "#ffff"; wide = "#ffffffff"; tint = "hsl( var(--x) )";
tag = "<svgview/>";
chip = "rgba(var(--c, var(--sf-grey)), .2)";
'''
# A block comment over lines 4 to 6 and a `//` line (7) that ends at its line; the `//` after `:` (line 8) and the
# `/*` after a letter (line 9) open none.
COMMENTED = r'''// box.innerHTML = x
x(); // "Back"
/* "#fff" */ y();
/*
const art = `<svg viewBox="0 0 9 9"></svg>`;
*/ el.outerHTML = s
y(); // "Close"
const u = "https://x/y"; el.innerHTML = u;
const g = "Plans/*.md"; el.style.color = "#fff";
'''
COMMENTED_OUT = ((6, 7, "outerHTML write; draw with Obsidian's DOM"), (8, 7, FIVE[0][2]), (9, 7, BOTH_OUT[1][2]))
COLOURS = ('rgba(0,0,0,.45)', '"#fff"', 'hsl(200, 50%, 50%)', 'v("--c", "#08b94e")',
           'var(--a, #222); color: rgba(0,0,0,.3)')
LITERAL = ('rgba(', '#fff', 'hsl(', '#08b94e', 'rgba(')
LABELS = 'x("Close");\ny("×");\nz("\\u00d7");\nw("&times;");\n'
# Long bait for every pattern and no fault: the check must read it in linear time.
HOSTILE = '\n'.join(('"' + ' ' * 20000, 'var(--a, ' + 'x' * 20000 + '(', '#' + 'f' * 20000 + 'g', 'rgb(var(' * 5000,
                     '.innerHTML ' * 5000, '<sv' * 5000)) + '\n'


def run(*args):
    done = subprocess.run([sys.executable, '-I', '-B', TOOL, *args], capture_output=True, text=True, check=False,
                          timeout=60)
    return done.returncode, done.stdout, done.stderr


def read(path):
    with open(path, 'rb') as handle:
        return handle.read()


def show(path, faults):
    """The stdout that lists FAULTS, each a (line, rule, WHAT), of the file at PATH."""
    return ''.join('%s:%d: rule %d: %s\n' % (path, n, rule, what) for n, rule, what in faults)


def state(root):
    """Every file under ROOT: its name relative to ROOT and its bytes."""
    return {os.path.relpath(path, root): read(path)
            for base, _, names in os.walk(root) for path in (os.path.join(base, name) for name in names)}


class WidgetRulesTest(unittest.TestCase):
    """Each case runs the check on fixtures in a temporary folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def put(self, rel, data):
        """Write DATA, text or bytes, at REL under the fixture folder; its path."""
        path = os.path.join(self.root, rel)
        with open(path, 'wb') as handle:
            handle.write(data if isinstance(data, bytes) else data.encode('utf-8'))
        return path

    def check_order(self, a, b, c, d, e, k):
        self.assertEqual(run(a), (1, show(a, FIVE), ''))
        self.assertEqual(run(a, b), (1, show(a, FIVE) + show(b, FIVE), ''))
        self.assertEqual(run(b, a), (1, show(b, FIVE) + show(a, FIVE), ''))
        self.assertEqual(run(c), (1, show(c, BOTH_OUT), ''))
        self.assertEqual(run(d), (1, show(d, SPARSE_OUT), ''))
        self.assertEqual(run(e), (1, show(e, ALL_OUT), ''))
        self.assertEqual(run(k), (1, show(k, KINDS_OUT), ''))

    def check_clean(self, clean, empty):
        self.assertEqual(run(clean), (0, PASS % 1, ''))
        self.assertEqual(run(clean, empty), (0, PASS % 2, ''))

    def check_unreadable(self, faulty, bad, missing, locked=None):
        for path in filter(None, (missing, self.root, bad, locked, '-h')):
            code, out, err = run(path)
            self.assertEqual((code, out, err.count('\n'), err.startswith(CANNOT)), (2, '', 1, True), path)
        code, out, err = run(faulty, missing)
        self.assertEqual((code, out, err.count('\n'), err.startswith(CANNOT + missing + ': ')), (2, '', 1, True))
        code, out, err = run(missing, bad)  # one line per file it cannot read, in argument order
        self.assertEqual((code, out, [line.startswith(CANNOT + path + ': ') for line, path in
                                      zip(err.splitlines(), (missing, bad))]), (2, '', [True, True]))
        self.assertEqual(run(), (2, '', USAGE))

    def test_each_fault_is_one_line_in_file_order(self):
        self.check_order(self.put('a.js', FAULTY), self.put('b.js', FAULTY), self.put('c.js', BOTH),
                         self.put('d.js', SPARSE), self.put('e.js', ALL_FIVE), self.put('k.js', KINDS))

    def test_a_clean_widget_passes(self):
        self.check_clean(self.put('clean.js', CLEAN), self.put('empty.js', ''))

    def test_a_pattern_inside_a_comment_is_no_fault(self):
        p = self.put('c.js', COMMENTED)
        self.assertEqual(run(p), (1, show(p, COMMENTED_OUT), ''))

    def test_colour_literals_and_their_exceptions(self):
        p = self.put('c.js', ''.join(line + '\n' for line in COLOURS))
        self.assertEqual(run(p), (1, show(p, [(n, 7, 'colour literal %s; use a CSS variable' % lit)
                                              for n, lit in enumerate(LITERAL, 1)]), ''))

    def test_close_labels_count_only_in_a_modal_file(self):
        p = self.put('m.js', HEAD + LABELS)
        self.assertEqual(run(p), (1, show(p, [(n, 5, FIVE[4][2]) for n in (2, 3, 4, 5)]), ''))
        # Modal only in a comment, inside a longer word, in another case, then absent: the word `Modal`, as written
        for text in ('// ' + HEAD + LABELS, 'class MyModal extends Plugin {}\n' + LABELS, 'const m = modal;\n' + LABELS,
                     LABELS):
            self.assertEqual(run(self.put('m.js', text)), (0, PASS % 1, ''))

    def test_a_file_that_cannot_be_read_is_exit_2(self):
        locked = self.put('locked.js', FAULTY)
        os.chmod(locked, 0)  # permission denied; root reads anything, so it is left out there
        self.check_unreadable(self.put('a.js', FAULTY), self.put('bad.js', b'\xff\n'),
                              os.path.join(self.root, 'missing.js'), locked if os.geteuid() else None)

    def test_nothing_is_written(self):
        a, b = self.put('a.js', FAULTY), self.put('b.js', FAULTY)
        c, d, e = self.put('c.js', BOTH), self.put('d.js', SPARSE), self.put('e.js', ALL_FIVE)
        k = self.put('k.js', KINDS)
        clean, empty = self.put('clean.js', CLEAN), self.put('empty.js', '')
        bad, missing = self.put('bad.js', b'\xff\n'), os.path.join(self.root, 'missing.js')
        before = state(self.root)
        self.check_order(a, b, c, d, e, k)
        self.check_clean(clean, empty)
        self.check_unreadable(a, bad, missing)
        self.assertEqual(state(self.root), before)

    def test_the_file_runs_as_a_command_and_names_no_frozen_home(self):
        script, spec = read(TOOL).decode('utf-8'), read(os.path.join(HERE, 'test_check_widget_rules.py')).decode()
        self.assertTrue(script.startswith('#!'), 'no shebang')
        self.assertTrue(os.stat(TOOL).st_mode & 0o111, 'not executable')
        self.assertEqual({line.split()[1] for line in script.splitlines() if line.startswith('import ')},
                         {'re', 'sys'})
        for text in (script, spec):
            for word in (FROZEN, PLAN):
                self.assertNotIn(word, text)
        for word in ('subprocess', 'eval(', 'exec('):  # no shell, no evaluation of what it reads
            self.assertNotIn(word, script)
        for word in ('widgets/', '.js'):  # no default path: the script names no widget and no folder of its own
            self.assertNotIn(word, script)
        self.assertEqual(run(self.put('long.js', HOSTILE)), (0, PASS % 1, ''))


if __name__ == '__main__':
    unittest.main()
