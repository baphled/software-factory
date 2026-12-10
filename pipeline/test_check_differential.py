"""The factory's checks against the originals they were ported from: same verdict, same output lines.

The first project's scripts (and the workflow that holds its branch rule) are taken, read-only, from a `git archive`
of its integration branch into a temporary folder, and run next to the factory's commands on a fixture set that
includes adversarial inputs. For each input the exit status, stdout and stderr must be equal; where the factory
differs on purpose, the spec says so and shows both sides (the list is in the job's change.md). The project is named
only as the sources are located: the spec skips when the repository or the ref is absent (CI of the factory has none).
Override: SOURCES_REPO (a git directory) and SOURCES_REF (the default is a frozen commit).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_check_scan_compare import issue, report, sarif
from test_check_size import Repository

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, 'checks')
FIRST = 'flow' + 'state'
REPO = os.environ.get('SOURCES_REPO') or os.path.expanduser('~/Projects/%s.git' % (FIRST[:4].title() + FIRST[4:].title()))
# Frozen: the originals at the commit these checks were ported and verified against, so a later change to the
# first project's own copies (it is deleting them) cannot turn this suite red. Override with SOURCES_REF.
FROZEN = '44a78ef996bddd64b3329b2c1af0d3491b1e4020'
REF = os.environ.get('SOURCES_REF') or FROZEN
WANTED = ('scripts/check_commit_subject.py', 'scripts/pr_size.py', 'scripts/pr_review_budget.py', '.commitlintrc.json',
          '.env.ci', '.github/workflows/pr-validation.yml', 'scripts/security_gate.py')
KINDS = 'feat=feature fix=fix chore=chore docs=docs refactor=refactor test=test perf=perf revert=revert'
PREFIX = FIRST.upper() + '_PR_MAX'


SOURCES = WANTED + ('scripts/project_metadata.py', 'scripts/project_metadata')


def missing():
    """The source paths absent at REF in REPO (all of them when the repository or the ref is absent)."""
    return [path for path in SOURCES
            if subprocess.run(['git', '-C', REPO, 'cat-file', '-e', '%s:%s' % (REF, path)],
                              capture_output=True).returncode]


def available():
    return not missing()


def run(argv, cwd, env=None):
    done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, errors='surrogateescape')
    return done.returncode, done.stdout, done.stderr


@unittest.skipUnless(available(), 'the originals are not at %s %s (missing: %s)' % (REPO, REF, ', '.join(missing()[:3])))
class Differential(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='originals.', dir='/tmp')
        archive = subprocess.run(['git', '-C', REPO, 'archive', REF, *WANTED], capture_output=True, check=True)
        subprocess.run(['tar', '-x', '-C', cls.tmp], input=archive.stdout, check=True)
        cls.original = lambda cls_, name: os.path.join(cls.tmp, 'scripts', name)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def same(self, theirs, mine, label=''):
        self.assertEqual(mine, theirs, label)
        return theirs


class Subject(Differential):
    HEADERS = [
        'feat(server): add a thing', 'feat: no scope', 'feat(server)!: breaking', 'fix(oauth): ok', 'feat(cli): bad scope',
        'feature(server): bad type', 'Feat(server): capital type', 'feat(server): Capital', 'feat(server):  ',
        'feat(server): ' + 'x' * 58, 'feat(server): ' + 'x' * 59, 'feat(server): ' + 'x' * 60, 'feat: ' + 'x' * 72,
        'feat: ' + 'x' * 73, 'feat(): empty scope', 'feat(a)(b): double scope', 'feat(server) : space', 'feat:nospace',
        'feat(server): ', '', ' ', 'just words', "Merge branch 'next'", 'Merge pull request #1 from x/y', 'Merge ',
        'Merge', 'Merged x', 'Revert "feat: x"', 'Revert \u201cfeat: x\u201d', 'Revert: x', 'revert: ok',
        'feat: \u0130stanbul', 'feat: stra\u00dfe', 'feat: caf\u00e9', 'feat: CAF\u00c9', 'feat: \U0001f600 smile',
        'feat: tab\tinside', 'feat: trailing space ', 'feat: line\nbreak', 'feat: trailing\n', 'feat: carriage\rreturn',
        'feat(server): a' * 9, 'chore(deps): bump', 'chore(Deps): bump', 'chore(deps,ci): two scopes', 'style: x',
        'build(ci): x', 'feat\u2009(server): thin space', 'feat: \u00e9' * 40, '\ufefffeat: bom']

    def both(self, *args):
        config = self.path('.commitlintrc.json')
        theirs = run([sys.executable, '-B', self.original('check_commit_subject.py'), '--config', config, *args],
                     self.tmp)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'subject.py'), '--config', config, *args], self.tmp)
        return theirs, mine

    def test_every_header_has_the_same_verdict_and_lines(self):
        for header in self.HEADERS:
            self.same(*self.both('--header=' + header), label=repr(header))

    def test_all_headers_given_at_once_print_the_same_lines_in_the_same_order(self):
        theirs, mine = self.both(*['--header=' + header for header in self.HEADERS])
        self.same(theirs, mine)
        self.assertEqual(theirs[0], 1)

    def test_message_files_are_judged_alike(self):
        for number, text in enumerate(('feat(server): ok\n\nbody\n', 'feat(cli): bad\n', '', '\n', '\nfeat: x\n',
                                       'feat: x', 'feat: x\r\n', 'Merge branch x\n', '# comment\nfeat: x\n',
                                       'feat: X\n\n' + 'y' * 500 + '\n', 'feat: ' + 'x' * 100)):
            path = self.path('MSG%d' % number)
            with open(path, 'w', encoding='utf-8', newline='') as handle:
                handle.write(text)
            self.same(*self.both('--message-file', path), label=repr(text))

    def test_a_message_file_and_headers_together_are_judged_alike(self):
        path = self.path('MSGMIX')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('feat(cli): bad\n')
        self.same(*self.both('--message-file', path, '--header=Bad', '--header=feat: ok'))

    def test_other_policies_are_enforced_alike(self):
        policies = [{'rules': {}}, {'rules': {'type-enum': [2, 'always', ['feat']]}},
                    {'rules': {'scope-enum': [1, 'always', ['a']]}}, {'rules': {'subject-case': [0]}},
                    {'rules': {'subject-max-length': [2, 'always', 5], 'header-max-length': [2, 'always', 8]}},
                    {'rules': {'subject-empty': [0], 'type-enum': [0]}}]
        for number, policy in enumerate(policies):
            path = self.path('policy%d.json' % number)
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump(policy, handle)
            for header in ('feat: abc', 'fix(x): Abcdefghij', 'x: y', 'feat(server): '):
                theirs = run([sys.executable, '-B', self.original('check_commit_subject.py'), '--config', path,
                              '--header=' + header], self.tmp)
                mine = run([sys.executable, '-I', os.path.join(CHECKS, 'subject.py'), '--config', path,
                            '--header=' + header], self.tmp)
                self.same(theirs, mine, label='%r %r' % (policy, header))

    # Deliberate differences: the original fails open, the factory fails closed.
    def test_difference_nothing_to_check_passes_in_the_original_and_is_exit_two_here(self):
        theirs, mine = self.both()
        self.assertEqual((theirs[0], mine[0]), (0, 2))

    def test_difference_an_unreadable_policy_falls_back_to_defaults_in_the_original_and_is_exit_two_here(self):
        args = ['--config', self.path('absent.json'), '--header=feat(any): fine']
        theirs = run([sys.executable, '-B', self.original('check_commit_subject.py'), *args], self.tmp)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'subject.py'), *args], self.tmp)
        self.assertEqual((theirs[0], mine[0]), (0, 2))

    def test_difference_a_malformed_rule_is_a_traceback_in_the_original_and_exit_two_here(self):
        path = self.path('bad.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'rules': {'type-enum': [2, 'always']}}, handle)
        args = ['--config', path, '--header=feat: x']
        theirs = run([sys.executable, '-B', self.original('check_commit_subject.py'), *args], self.tmp)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'subject.py'), *args], self.tmp)
        self.assertEqual((theirs[0], 'Traceback' in theirs[2], mine[0]), (1, True, 2))

    def test_difference_a_rule_not_enforced_is_ignored_by_the_original_and_refused_here(self):
        path = self.path('case.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump({'rules': {'subject-case': [2, 'always', 'upper-case']}}, handle)
        args = ['--config', path, '--header=feat: x']
        theirs = run([sys.executable, '-B', self.original('check_commit_subject.py'), *args], self.tmp)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'subject.py'), *args], self.tmp)
        self.assertEqual((theirs[0], mine[0]), (0, 2))

    def test_difference_a_rule_level_other_than_zero_one_or_two_is_enforced_or_ignored_there_and_refused_here(self):
        # Level 3 and 2.0 are enforced by the original, `true` is ignored by it; each is malformed policy here.
        for name, level in (('three', 3), ('float', 2.0), ('bool', True)):
            with self.subTest(name):
                path = self.path('level-%s.json' % name)
                with open(path, 'w', encoding='utf-8') as handle:
                    json.dump({'rules': {'type-enum': [level, 'always', ['fix']]}}, handle)
                args = ['--config', path, '--header=feat: x']
                theirs = run([sys.executable, '-B', self.original('check_commit_subject.py'), *args], self.tmp)
                mine = run([sys.executable, '-I', os.path.join(CHECKS, 'subject.py'), *args], self.tmp)
                self.assertEqual((theirs[0] in (0, 1), theirs[0] == 0, mine[0]), (True, name == 'bool', 2), theirs[2])


class Branch(Differential):
    """The original is a shell step of a workflow: its script is cut from the workflow text and run as it is."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with open(os.path.join(cls.tmp, '.github', 'workflows', 'pr-validation.yml'), encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        start = next(i for i, line in enumerate(lines) if 'Validate source branch name' in line)
        begin = next(i for i in range(start, len(lines)) if lines[i].strip() == 'run: |') + 1
        indent = len(lines[begin]) - len(lines[begin].lstrip())
        body = []
        for line in lines[begin:]:
            if line.strip() and len(line) - len(line.lstrip()) < indent:
                break
            body.append(line[indent:])
        cls.script = '\n'.join(body)
        cls.pattern = re.search(r"pattern='([^']+)'", cls.script).group(1)

    BRANCHES = ['feature/session-engine', 'fix/a', 'chore/ci-20261028', 'docs/x1-y2', 'refactor/provider-registry',
                'test/ginkgo-cmd-suites', 'perf/render-cache', 'revert/54-ginkgo-guards', 'feature_provider-registry',
                'Feature/ProviderRegistry', 'my-feature', 'patch-1', 'feature/session_engine', 'main', 'next', '',
                ' ', 'fix/a ', ' fix/a', 'fix/a\n', 'fix/a\nfix/b', '\nfix/a', 'fix/a\r', 'fix/', '/a', 'fix//a',
                'fix/a--b', 'fix/-a', 'fix/a-', 'fix/a-1234567', 'fix/a-12345678', 'fix/a-123456789', 'fix/a-\u0661'
                * 8, 'fix/\u00e9', 'fix/A', 'fix/' + 'a' * 5000, 'feature/a/b', 'fixx/a', 'fi/a', 'fix/a b', 'fix/a\tb',
                'fix/a;b', 'fix/$(id)', '-fix/a', '--fix/a', 'fix/a.b', 'fix/0', 'fix/00000000', 'fix/a-00000000-00000000',
                'FIX/a', 'fix/\uff41']

    def both(self, branch):
        env = {'PATH': os.environ['PATH'], 'LC_ALL': 'C', 'BRANCH': branch}
        theirs = run(['bash', '-c', self.script], self.tmp, env)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'branch.py'), '--pattern', self.pattern,
                    '--branch=' + branch], self.tmp)
        return theirs, mine

    def test_every_name_has_the_same_verdict(self):
        for branch in self.BRANCHES:
            theirs, mine = self.both(branch)
            self.assertEqual((mine[0] == 0), (theirs[0] == 0), repr(branch))

    def test_a_name_that_conforms_prints_the_same_line(self):
        passing = 0
        for branch in self.BRANCHES:
            theirs, mine = self.both(branch)
            if theirs[0] == 0:
                passing += 1
                self.assertEqual(mine[1], theirs[1], repr(branch))
        self.assertGreater(passing, 8)

    def test_difference_a_name_that_does_not_conform_gets_the_factory_s_generic_line_not_the_project_s_hint(self):
        theirs, mine = self.both('Bad_Name')
        self.assertEqual((theirs[0], mine[0]), (1, 1))
        self.assertIn('violates rules/branch-naming.md', theirs[1])
        self.assertEqual(mine[2], "Branch 'Bad_Name' does not match the project's branch pattern %s\n" % self.pattern)


class Budget(Differential):
    POLICIES = {
        'shipped': None,
        'plain': '{P}_LINES=600\n{P}_LINES_FEAT=1200\n{P}_LINES_FIX=800\n{P}_FILES=10\n',
        'malformed': '{P}_LINES\n',
        'duplicate': '{P}_LINES=1\n{P}_LINES=2\n',
        'zero': '{P}_LINES=0\n{P}_FILES=0\n',
        'leading zero': '{P}_LINES=01\n{P}_FILES=01\n',
        'seven digits': '{P}_LINES=1000000\n{P}_FILES=1000000\n',
        'six digits': '{P}_LINES=999999\n{P}_FILES=999999\n',
        'trailing newline value': '{P}_LINES=5\n\n\n',
        'spaces': '{P}_LINES = 5\n{P}_FILES = 5\n',
        'padded': '  {P}_LINES=5  \n\t{P}_FILES=7\t\n',
        'comments': '# c\n\n#{P}_LINES=9\n{P}_LINES=5\n{P}_FILES=3\n',
        'unicode digits': '{P}_LINES=\u0665\n{P}_FILES=\u0665\n',
        'empty value': '{P}_LINES=\n{P}_FILES=\n',
        'equals in value': '{P}_LINES=5=6\n',
        'empty file': '',
        'crlf': '{P}_LINES=5\r\n{P}_FILES=6\r\n',
    }
    SUBJECTS = [('feat(app): a', 'feature/a'), ('fix(app): a', 'fix/a'), ('chore: a', 'chore/a'),
                ('docs(adr): a', 'docs/a'), ('refactor!: a', 'refactor/a'), ('test: a', 'test/a'), ('perf: a', 'perf/a'),
                ('revert: a', 'revert/a'), ('feat: a', 'fix/a'), ('feat: a', 'feat/a'), ('feat: a', None),
                ('fix: a', 'fix'), ('fix: a', ''), ('fix: a', 'fix/'), ('fix: a', 'fixes/a'), ('fix: a', 'Fix/a'),
                ('style: a', 'style/a'), ('feature: a', 'feature/a'), ('Feat: a', 'feature/a'), ('feat(App): a', None),
                ('feat(a b): a', None), ('feat(a-1): a', None), ('feat(): a', None), ('feat: ', None), ('feat:a', None),
                ('', None), ('v1.2.3 release', None), ('feat: a\nb', None), ('feat: \u00e9', 'feature/\u00e9'),
                ('feat!: a', 'feature/a'), ('feat(a)!: a', 'feature/a/b/c')]

    def policy_file(self, name):
        text = self.POLICIES[name]
        if text is None:
            return self.path('.env.ci'), PREFIX
        text = text.replace('{P}', PREFIX)
        path = self.path('policy-%s' % re.sub(r'\W', '_', name))
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        return path, PREFIX

    def both(self, name, title, branch, files):
        path, prefix = self.policy_file(name)
        tail = (['--branch=' + branch] if branch is not None else []) + (['--files'] if files else [])
        theirs = run([sys.executable, '-B', self.original('pr_review_budget.py'), '--policy', path, '--title=' + title,
                      *tail], self.tmp)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'budget.py'), '--policy', path, '--prefix', prefix,
                    '--kinds', KINDS, '--title=' + title, *tail], self.tmp)
        return theirs, mine

    def test_every_policy_subject_and_branch_gives_the_same_budget_or_the_same_refusal(self):
        for name in self.POLICIES:
            # The shipped and a plain policy meet every subject; the policies that are broken in some way, a handful.
            for title, branch in (self.SUBJECTS if name in ('shipped', 'plain') else self.SUBJECTS[::6] + self.SUBJECTS[1:3]):
                for files in (False, True):
                    theirs, mine = self.both(name, title, branch, files)
                    self.same(theirs, mine, label='%s %r %r files=%s' % (name, title, branch, files))

    def test_the_shipped_policy_still_has_its_tiers(self):
        got = {title: self.both('shipped', title, branch, False)[1][1].strip() for title, branch in self.SUBJECTS[:8]}
        self.assertEqual(got['feat(app): a'], '1200')
        self.assertEqual(got['docs(adr): a'], '2000')


class Size(Differential):
    LIMITS = (50, 10)

    def make(self):
        case = Repository('setUp')
        case.setUp()
        self.addCleanup(case.tearDown) if hasattr(case, 'tearDown') else None
        self.addCleanup(shutil.rmtree, case.tmp)
        return case

    def compare(self, case, *extra, cwd=None):
        lines, files = self.LIMITS
        env = dict(os.environ, **{PREFIX + '_LINES': str(lines), PREFIX + '_FILES': str(files)})
        env.pop('MAX_LINES', None)
        cwd = cwd or case.root
        theirs = run([sys.executable, '-B', self.original('pr_size.py'), *extra], cwd, env)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'size.py'), *extra, '--max-lines', str(lines),
                    '--max-files', str(files)], cwd)
        return theirs, mine

    def committed(self, case, **options):
        case.git('add', '-A')
        case.git('commit', '--allow-empty', '-qm', 'candidate')
        head = case.git('rev-parse', 'HEAD').strip()
        return self.compare(case, '--base', options.get('base', case.base), '--head', head)

    def test_the_committed_scenarios(self):
        def lines(case, count=50):
            case.write('a.go', 'line\n' * count)

        def many(case, count):
            for number in range(count):
                case.write('f%d' % number, '')

        def mix(case):
            case.write('a.go', 'old\n' * 26)
            case.settle()
            case.write('a.go', 'new\n' * 26)

        def delete(case, count=51):
            case.write('doomed.go', 'line\n' * count)
            case.settle()
            os.unlink(os.path.join(case.root, 'doomed.go'))

        def rename(case):
            case.write('before.go', 'line\n' * 26)
            case.settle()
            os.rename(os.path.join(case.root, 'before.go'), os.path.join(case.root, 'after.go'))

        def hidden(case):
            for path in ('t_test.go', 'g.md', 'go.sum', 'd.lock'):
                case.write(path, 'line\n' * 13)
            case.write('.gitattributes', '* -diff\n')

        def binary(case, size=131072):
            case.write('x.bin', b'\0' * size)

        def blob(case):
            case.write('big.txt', b'x' * 1048577)

        def crlf(case):
            case.write('w.txt', 'a\r\n' * 30 + 'b\rc\r' * 30)

        def invalid_utf8(case):
            case.write('l.txt', b'\xff\xfe\n' * 40)

        def odd_names(case):
            case.write('space and\nnewline.go', 'line\n' * 51)
            case.write('\u00e9.txt', 'x\n')
            case.write('"quoted".txt', 'x\n')

        def symlink(case):
            os.symlink('target', os.path.join(case.root, 'link'))

        def exec_bit(case):
            case.write('run.sh', 'echo\n')
            os.chmod(os.path.join(case.root, 'run.sh'), 0o755)

        def mode_only(case):
            case.write('run.sh', 'echo\n')
            case.settle()
            os.chmod(os.path.join(case.root, 'run.sh'), 0o755)

        def empty_commit(case):
            pass

        def gitlink(case):
            case.git('update-index', '--add', '--cacheinfo', '160000', case.base, 'sub')

        for name, build in (('exact lines', lines), ('one over', lambda c: lines(c, 51)), ('files at limit',
                            lambda c: many(c, 10)), ('files over', lambda c: many(c, 11)), ('mix', mix),
                            ('delete over', delete), ('delete at', lambda c: delete(c, 50)), ('rename', rename),
                            ('hidden', hidden), ('binary at', binary), ('binary over', lambda c: binary(c, 131073)),
                            ('blob', blob), ('crlf', crlf), ('invalid utf8', invalid_utf8), ('odd names', odd_names),
                            ('symlink', symlink), ('exec bit', exec_bit), ('mode only', mode_only),
                            ('empty', empty_commit), ('gitlink', gitlink)):
            with self.subTest(name):
                case = self.make()
                build(case)
                theirs, mine = self.committed(case)
                self.assertEqual(mine, theirs, name)

    def test_refusals_are_the_same(self):
        case = self.make()
        case.write('a.go', 'x\n')
        case.git('add', '-A')
        case.git('commit', '-qm', 'c')
        head = case.git('rev-parse', 'HEAD').strip()
        case.git('checkout', '-q', '-b', 'other', case.base)
        case.git('commit', '--allow-empty', '-qm', 'o')
        other = case.git('rev-parse', 'HEAD').strip()
        for base, tip in (('f' * 40, head), (case.base, 'f' * 40), (other, head), ('HEAD', head), (case.base[:12], head),
                          (case.base.upper(), head), ('', head), (case.base, 'HEAD'), (case.base, case.base),
                          (head, case.base), (case.base, '')):
            theirs, mine = self.compare(case, '--base', base, '--head', tip)
            # A usage error (exit 2) is argparse's own text, which names each program: the verdict and stdout only.
            keep = slice(0, 2) if theirs[0] == 2 else slice(0, 3)
            self.assertEqual(mine[keep], theirs[keep], repr((base, tip)))

    def test_live_mode_is_the_same_from_the_top_of_the_working_tree(self):
        for name, build in (('clean', lambda c: None), ('untracked', lambda c: c.write('u.txt', 'u\n' * 7)),
                            ('over', lambda c: c.write('u.txt', 'u\n' * 53)),
                            ('files over', lambda c: [c.write('f%d' % n, '') for n in range(12)]),
                            ('bytes over', lambda c: c.write('b.bin', b'\0' * 140000)),
                            ('staged', lambda c: (c.write('s.txt', 's\n' * 3), c.git('add', 's.txt'))),
                            ('ignored', lambda c: (c.write('.gitignore', 'skip.txt\n'), c.write('skip.txt', 'x\n' * 99)))):
            with self.subTest(name):
                case = self.make()
                build(case)
                theirs, mine = self.compare(case, '--live', '--base', 'HEAD')
                self.assertEqual(mine, theirs, name)

    def test_difference_live_from_a_subfolder_measures_the_whole_tree_here(self):
        case = self.make()
        case.write('sub/a.txt', 'a\n' * 4)
        case.write('b.txt', 'b\n' * 5)
        theirs, mine = self.compare(case, '--live', '--base', 'HEAD', cwd=os.path.join(case.root, 'sub'))
        self.assertEqual(json.loads(mine[1].splitlines()[0])['totals']['changed_lines'], 9)
        self.assertNotEqual(theirs[1], mine[1])

    def test_difference_head_with_live_is_ignored_by_the_original_and_a_usage_error_here(self):
        case = self.make()
        case.write('a.txt', 'a\n' * 4)
        head = case.git('rev-parse', 'HEAD').strip()
        env = {k: v for k, v in os.environ.items() if not k.startswith(PREFIX)}
        env[PREFIX + '_LINES'], env[PREFIX + '_FILES'] = '50', '10'
        theirs = run([sys.executable, '-B', self.original('pr_size.py'), '--base', case.base, '--head', head, '--live'],
                     case.root, env)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'size.py'), '--base', case.base, '--head', head, '--live',
                    '--max-lines', '50', '--max-files', '10'], case.root, env)
        self.assertEqual((theirs[0], json.loads(theirs[1].splitlines()[0])['totals']['changed_lines'], mine[0]), (0, 4, 2))

    def test_difference_the_limits_are_flags_here_and_the_environment_there(self):
        case = self.make()
        case.write('a.go', 'x\n' * 20)
        case.git('add', '-A')
        case.git('commit', '-qm', 'c')
        head = case.git('rev-parse', 'HEAD').strip()
        env = {k: v for k, v in os.environ.items() if not k.startswith(PREFIX)}
        theirs = run([sys.executable, '-B', self.original('pr_size.py'), '--base', case.base, '--head', head],
                     case.root, env)  # no environment: the original falls back to its own 500 and 10
        self.assertEqual(json.loads(theirs[1])['limits']['changed_lines'], 500)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'size.py'), '--base', case.base, '--head', head],
                   case.root, env)
        self.assertEqual(mine[0], 2)


FAKE_SCANNER = '''#!/usr/bin/env python3
import json, os, pathlib, sys
fmt = sys.argv[sys.argv.index('-fmt') + 1]
out = pathlib.Path(sys.argv[sys.argv.index('-out') + 1])
side = 'base' if pathlib.Path.cwd().name == 'base' else 'head'
plan = json.load(open(os.environ['SCAN_FIXTURE']))[side][fmt]
out.write_text(plan['text'].replace('@ROOT@', str(pathlib.Path.cwd())))
raise SystemExit(plan['exit'])
'''
ROOT = '@ROOT@'


def one(plain, found, exit_status=None, sarif_data=None, sarif_exit=None):
    """The scanner's two runs for one side: JSON (a report, or text as is) then SARIF (the matching count)."""
    count = len(found) if isinstance(found, list) else 0
    status = (1 if count else 0) if exit_status is None else exit_status
    data = plain if isinstance(plain, str) else json.dumps(plain)
    return {'json': {'text': data, 'exit': status},
            'sarif': {'text': json.dumps(sarif(count) if sarif_data is None else sarif_data),
                      'exit': status if sarif_exit is None else sarif_exit}}


def side(found, **more):
    """A side of a scenario from issue overrides (rooted at @ROOT@), or a whole report given as it is."""
    if isinstance(found, (dict, str)):
        return one(found, found, **more)
    return one(report([issue(ROOT, **item) for item in found]), found, **more)


@unittest.skipUnless(available(), 'the originals are not at %s %s (missing: %s)' % (REPO, REF, ', '.join(missing()[:3])))
class ScanCompare(Differential):
    """The base-versus-head comparison of the original gate (which runs the scanner) on canned reports: the original
    runs a stand-in scanner that writes the scenario's reports; the factory command reads the same reports."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.repo = os.path.join(cls.tmp, 'repo')
        os.mkdir(cls.repo)
        cls.git('init', '-q')
        cls.git('config', 'commit.gpgsign', 'false')
        for name, text in (('go.mod', 'module example.com/fixture\n\ngo 1.26.0\n'), ('fixture.go', 'package fixture\n')):
            with open(os.path.join(cls.repo, name), 'w') as handle:
                handle.write(text)
        cls.git('add', '.')
        cls.git('-c', 'user.name=n', '-c', 'user.email=n@example.invalid', 'commit', '-qm', 'base')
        cls.base = cls.git('rev-parse', 'HEAD').strip()
        with open(os.path.join(cls.repo, 'next.go'), 'w') as handle:
            handle.write('package fixture\n')
        cls.git('add', '.')
        cls.git('-c', 'user.name=n', '-c', 'user.email=n@example.invalid', 'commit', '-qm', 'head')
        cls.scanner = os.path.join(cls.tmp, 'scanner')
        with open(cls.scanner, 'w') as handle:
            handle.write(FAKE_SCANNER)
        os.chmod(cls.scanner, 0o755)
        cls.number = 0

    @classmethod
    def git(cls, *args):
        return subprocess.run(['git', '-C', cls.repo, *args], capture_output=True, text=True, check=True).stdout

    def both(self, base, head, extra=()):
        """(original, factory) as (exit, stdout lines) for one scenario of two sides, each from side()."""
        type(self).number += 1
        plan = os.path.join(self.tmp, 'plan%d.json' % self.number)
        with open(plan, 'w') as handle:
            json.dump({'base': base, 'head': head}, handle)
        env = dict(os.environ, SCAN_FIXTURE=plan)
        status, out, _ = run([sys.executable, '-B', self.original('security_gate.py'), '--repo', self.repo, '--base',
                              self.base, '--scanner', self.scanner, '--output', os.path.join(self.tmp, 'out%d' % self.number)],
                             self.repo, env)
        theirs = (status, [line for line in out.splitlines() if not line.startswith('Immutable')])
        folder = os.path.join(self.tmp, 'mine%d' % self.number)
        roots = {'base': os.path.join(folder, 'base'), 'head': os.path.join(folder, 'head')}
        os.makedirs(roots['base'])
        os.makedirs(roots['head'])
        argv = [sys.executable, '-I', os.path.join(CHECKS, 'scan_compare.py')]
        for name, plan_side in (('base', base), ('head', head)):
            for kind, flag in (('json', '--%s-report'), ('sarif', '--%s-sarif')):
                path = os.path.join(folder, '%s.%s' % (name, kind))
                with open(path, 'w') as handle:
                    handle.write(plan_side[kind]['text'].replace(ROOT, roots[name]))
                argv += [flag % name, path]
            argv += ['--%s-root' % name, roots[name], '--%s-exit' % name,
                     '%d,%d' % (plan_side['json']['exit'], plan_side['sarif']['exit'])]
        status, out, _ = run(argv + list(extra), self.tmp)
        return theirs, (status, out.splitlines())

    def alike(self, base, head, label=''):
        theirs, mine = self.both(base, head)
        if theirs[0] == 2:  # the failure line is worded differently on purpose; the verdict is the same
            self.assertEqual(mine[0], 2, label)
            self.assertTrue(mine[1][0].startswith('Scan comparison failed closed: '), label)
        else:
            self.assertEqual(mine, theirs, label)
        return theirs

    MOVED = {'code': '9: return md5.Sum([]byte("value"))', 'line': '9'}

    def test_findings_that_move_rename_reorder_or_repeat_have_the_same_verdict_and_lines(self):
        other = {'file': 'other.go', 'rule': 'G501'}
        scenarios = {
            'same': ([{}], [{}]), 'new': ([], [{}]), 'removed': ([{}], []), 'clean': ([], []), 'moved': ([{}], [self.MOVED]),
            'renamed': ([{}], [{'file': 'renamed.go'}]), 'reordered': ([{}, other], [other, {}]),
            'duplicate': ([{}], [{}, self.MOVED]), 'same count': ([{}, {}], [{}, {}]), 'third': ([{}, {}], [{}, {}, {}]),
            'fewer': ([{}, {}], [{}]), 'severity': ([{}], [{'severity': 'LOW'}]), 'confidence': ([{}], [{'confidence': 'LOW'}]),
            'rule': ([{}], [{'rule': 'G402'}]), 'details': ([{}], [{'details': 'x'}]), 'code': ([{}], [{'code': '3: x'}]),
            'dot dot': ([{}], [{'file': 'a/../fixture.go'}]), 'column': ([{}], [{'column': '99'}]),
            'indent': ([{}], [{'code': '3:      return md5.Sum([]byte("value"))   '}]),
            'range': ([{'line': '3-4', 'code': '2: a\n3: b\n4: c\n5: d'}], [{'line': '3-4', 'code': '2: a\n3: b\n4: c\n5: e'}]),
            'range changed': ([{'line': '3-4', 'code': '3: b\n4: c'}], [{'line': '3-4', 'code': '3: b\n4: d'}]),
            'suppressed': ([], [{'nosec': True, 'suppressions': [{'kind': 'inSource', 'justification': 'x'}]}]),
            'suppressed base': ([{'nosec': True}], [{'nosec': True}, other]), 'many': ([{}] * 5 + [other], [other] + [{}] * 7),
            'unicode': ([{'details': 'caf\u00e9', 'code': '3: caf\u00e9'}], [{'details': 'caf\u00e9', 'code': '3: caf\u00e9'}, {}]),
            'multi digit line': ([{'line': '12', 'code': '11: a\n12: b'}], [{'line': '112', 'code': '111: a\n112: b'}]),
        }
        for name, (base, head) in scenarios.items():
            self.alike(side(base), side(head), name)

    def test_the_counts_and_lines_printed_are_the_same(self):
        theirs = self.alike(side([{}, {}, {'file': 'o.go'}]), side([{}, {}, {}, {'file': 'o.go'}, {'file': 'p.go', 'rule': 'G9'}]))
        self.assertEqual(theirs[0], 1)
        self.assertTrue(any(line.startswith('NEW x') for line in theirs[1]))

    def test_a_null_issues_list(self):
        self.alike(side(report(None), exit_status=0), side(report(None), exit_status=0))
        self.alike(side(report(None), exit_status=0), side([{}]))

    def test_scanner_exit_statuses_are_judged_alike(self):
        for status in (0, 1, 2, 7, 124, 137, 139, 255):
            self.alike(side([{}]), side([{}], exit_status=status), 'head %d' % status)
            self.alike(side([{}], exit_status=status), side([{}]), 'base %d' % status)
            self.alike(side([]), side([], exit_status=status), 'clean %d' % status)

    def test_the_sarif_run_is_cross_checked_alike(self):
        for count in (0, 1, 2):
            self.alike(side([{}]), side([{}], sarif_data=sarif(count)), 'count %d' % count)
        for data in (sarif(1, invocations=[{'executionSuccessful': False}]),
                     sarif(1, invocations=[{'toolExecutionNotifications': [{'message': 'x'}]}]),
                     sarif(1, invocations=[{'executionSuccessful': True}]), {'runs': []}, {'runs': [{'results': []}]},
                     {'runs': [sarif(1)['runs'][0]] * 2}):
            self.alike(side([{}]), side([{}], sarif_data=data), repr(data))
        self.alike(side([{}]), side([{}], sarif_exit=124))
        self.alike(side([{}]), side([{}], sarif_exit=0))

    def test_difference_a_report_that_honoured_nosec_comments(self):
        """The original forces -nosec=true itself; the factory's wrapper supplies it, so a report that says comments
        were honoured (Stats.nosec > 0) is refused unless --allow-nosec, which restores the original's verdict."""
        hidden = report([])
        hidden['Stats']['nosec'] = 1
        base, head = side(report([]), exit_status=0), side(hidden, exit_status=0)
        theirs, mine = self.both(base, head)
        self.assertEqual(theirs[0], 0)
        self.assertEqual(mine[0], 2)
        self.assertIn('nosec', mine[1][0])
        theirs, allowed = self.both(base, head, ['--allow-nosec'])
        self.assertEqual(allowed, theirs)

    def test_a_line_separator_in_the_source_line_is_read_alike(self):
        for mark in ('\x0c', '\u2028', '\x1c', '\x85'):
            old = report([issue(ROOT, code='3: call(a)%sb' % mark)])
            new = report([issue(ROOT, code='9: call(a)%sb' % mark, line='9')])
            self.alike(side(old, exit_status=1, sarif_data=sarif(1)), side(new, exit_status=1, sarif_data=sarif(1)),
                       repr(mark))

    def test_broken_reports_are_closed_alike(self):
        good = report([issue(ROOT)])
        broken = [
            '{', '', report([], errors={'p': [{'e': 1}]}), report([], files=0), report([], found=1),
            dict(good, Stats={'files': 1, 'found': 2}), {k: v for k, v in good.items() if k != 'Issues'},
            {k: v for k, v in good.items() if k != 'Golang errors'}, {k: v for k, v in good.items() if k != 'Stats'},
            report([issue(ROOT, severity='CRITICAL')]), report([issue(ROOT, confidence='')]),
            report([issue(ROOT, rule='')]), report([issue(ROOT, details='')]), report([issue(ROOT, code='')]),
            report([issue(ROOT, code='1: other')]), report([issue(ROOT, line='x')]), report([issue(ROOT, line='')]),
            report([issue(ROOT, line='4-3')]), report([issue('/etc', file='/etc/passwd')]),
            report([issue(ROOT, file='../outside.go')]), report({}, found=0), report('x', found=0),
        ]
        for data in broken:
            count = 1 if isinstance(data, dict) and data.get('Issues') else 0
            self.alike(side([{}]), side(data, exit_status=count, sarif_data=sarif(count)), repr(data)[:80])
            self.alike(side(data, exit_status=count, sarif_data=sarif(count)), side([{}]), repr(data)[:80])

    # Deliberate differences: the original fails open (or crashes, exit 1 as a finding does), the factory is closed.
    def test_difference_a_finding_with_no_code_but_blank_lines(self):
        data = report([issue(ROOT, code='3:    ')])
        theirs, mine = self.both(side([]), side(data, exit_status=1, sarif_data=sarif(1)))
        self.assertEqual((theirs[0], mine[0]), (1, 2))

    def test_difference_a_field_of_the_wrong_type_is_a_traceback_there_and_closed_here(self):
        data = report([issue(ROOT, code=3)])
        theirs, mine = self.both(side([]), side(data, exit_status=1, sarif_data=sarif(1)))
        self.assertEqual((theirs[0], mine[0]), (1, 2))
        self.assertEqual(theirs[1], [])

    def test_difference_a_report_that_is_not_an_object_is_a_traceback_there_and_closed_here(self):
        for text in ('[]', 'null', '1', '"x"'):
            theirs, mine = self.both(side([]), side(text, exit_status=0))
            self.assertEqual((theirs[0], mine[0]), (1, 2), text)

    def test_difference_a_boolean_for_the_scanned_file_count_passes_there(self):
        data = report([], files=True)
        theirs, mine = self.both(side([]), side(data, exit_status=0))
        self.assertEqual((theirs[0], mine[0]), (0, 2))

    def test_difference_a_line_in_unicode_digits_is_read_there_and_closed_here(self):
        data = report([issue(ROOT, line='\u0663', code='3: x')])
        theirs, mine = self.both(side([]), side(data, exit_status=1, sarif_data=sarif(1)))
        self.assertEqual((theirs[0], mine[0]), (1, 2))


STORE = FIRST[:4].title() + FIRST[4:].title()  # the first project's evidence folder, as its references spell it
META_TYPE = FIRST + '-project-metadata-v1'
META_READS = ['/%s/Dev/00-AGENT-READ-FIRST.md' % STORE, '/%s/Dev/AGENTS.md' % STORE,
              '/%s/Dev/governance/OWNER-DECISIONS-AND-OPEN-QUESTIONS.md' % STORE, '/%s/Metadata/ACTIVE.json' % STORE]
META_REF = 'dropbox:/%s/Metadata/attempts/synthetic/record.json' % STORE
META_DATA = ['--ref-prefix', 'dropbox:/' + STORE, '--attempts', 'Metadata/attempts', '--store', 'Dropbox', '--type',
             META_TYPE, '--required-reads', '\n'.join(META_READS), '--forbid-bdd']


class Metadata(Differential):
    """scripts/project_metadata.py (and its package) against pipeline/checks/metadata.py."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='originals.', dir='/tmp')
        archive = subprocess.run(['git', '-C', REPO, 'archive', REF, 'scripts/project_metadata.py',
                                  'scripts/project_metadata'], capture_output=True, check=True)
        subprocess.run(['tar', '-x', '-C', cls.tmp], input=archive.stdout, check=True)

    def make(self):
        case = Repository('setUp')
        case.setUp()
        self.addCleanup(shutil.rmtree, case.tmp)
        return case

    def both(self, cwd, *args):
        theirs = run([sys.executable, '-B', os.path.join(self.tmp, 'scripts', 'project_metadata.py'), *args], cwd)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'metadata.py'), *META_DATA, *args], cwd)
        return theirs, mine

    def tree(self, files):
        case = self.make()
        root = os.path.join(case.tmp, 'tree')
        for path, data in files.items():
            target = os.path.join(root, path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'wb') as handle:
                handle.write(data if isinstance(data, bytes) else data.encode())
        return case, root

    BLOBS = {
        'README.md': 'text', 'reports/run.txt': 'x', 'a/receipt.json': '{}', 'docs/qualification-x.md': 'x',
        'receipts/a': 'x', 'x/Evidence/y': 'x', 'HANDOFF.md': 'x', 'a/progress.md': 'x', 'plan/a.txt': 'x',
        'tasks-1/a': 'x', 'x/agent-metadata.json': '{}', 'a/b/review-result.log': 'x', 'REPORTS/x.md': 'x',
        'docs/plans.md': 'x', 'a/replan.txt': 'x', 'reportsx/a.txt': 'x', 'scripts/receipts/run.py': 'x',
        'reports/x.go': 'x', 'plan/a.sh': 'x', 'reports/a.schema.json': '{}', 'reports/A.PY': 'x',
        'testdata/receipts/a.json': '{"synthetic_fixture": true, "evidence": 1}',
        'docs/a.json': '{"synthetic_fixture": true, "evidence": 1, "gate_outcome": 1, "repo_state": 1}',
        'n.md': 'x\n  Project-Metadata:   %s  \n' % META_REF, 'n.TXT': 'Project-Metadata: %s\n' % META_REF,
        'j.log': 'Project-Metadata: %s' % META_REF, 'n.rst': 'Project-Metadata: %s\n' % META_REF,
        't.txt': 'Project-Metadata: dropbox:/%s/Metadata/attempts/<a>/<r>.json\n' % STORE,
        't2.md': 'Project-Metadata: %s extra\n' % META_REF, 't3.md': 'Project-Metadata: dropbox:/other/x.json\n',
        'c/x.json': '{"schema_version": "x-qualification-v1"}', 'c/y.json': '{"record_type": "a-work-packet-1"}',
        'c/z.json': '{"gate_outcome": 1, "repo_state": 2, "evidence": 3}', 'c/w.json': '{"gate_outcome": 1}',
        'c/l.json': '[1]', 'c/s.json': '"x"', 'c/n.json': 'null', 'c/bad.json': '{', 'c/bom.json': b'\xef\xbb\xbf{}',
        'c/u16.json': '{"record_type": "project-metadata"}'.encode('utf-16'), 'c/ver.json': '{"schema_version": 5}',
        'a.feature': '', 'go.mod': 'require github.com/cucumber/godog v1', 'x/go.sum': 'github.com/DATA-DOG/godog v1',
        'a.go': 'import "github.com/cucumber/x"', 'b.go': 'import "fmt"', 'docs/godog.md': 'godog',
        '.github/workflows/ci.yml': 'run: make bdd', '.github/workflows/ok.yml': 'run: make build',
        '.github/workflows/ci.yaml': 'run: godog\n', '.github/workflows/x.txt': 'godog', 'x.js': 'cucumber-js',
        'sp ace/receipt x.md': 'x', 'caf\u00e9/report.txt': 'x', 'a\nb/reports.txt': 'x'}

    def test_every_blob_gets_the_same_verdict_and_lines_in_a_plain_tree(self):
        for path, data in self.BLOBS.items():
            with self.subTest(path):
                case, root = self.tree({path: data})
                self.same(*self.both(case.root, '--tree-root', root), label=path)

    def test_the_whole_set_at_once_prints_the_same_lines_in_the_same_order(self):
        case, root = self.tree(self.BLOBS)
        theirs, mine = self.both(case.root, '--tree-root', root)
        self.same(theirs, mine)
        self.assertEqual(theirs[0], 1)

    def test_every_blob_is_judged_alike_in_the_index_and_in_committed_ranges(self):
        for path, data in self.BLOBS.items():
            if '\n' in path:
                continue
            with self.subTest(path):
                case = self.make()
                case.write(path, data)
                case.git('add', '-A')
                self.same(*self.both(case.root, '--staged'), label='staged ' + path)
                case.git('commit', '-qm', 'docs: x\n\nProject-Metadata: ' + META_REF)
                for args in (('--changed', '--base', case.base), ('--base', case.base)):
                    self.same(*self.both(case.root, *args), label=path)

    MESSAGES = [
        'fix: x\n\nProject-Metadata: ' + META_REF + '\n', 'fix: x', '', '\n', 'Project-Metadata: ' + META_REF,
        'Project-Metadata: ' + META_REF + ' ', 'Project-Metadata: ' + META_REF + '\r\n', 'project-metadata: ' + META_REF,
        'x\nProject-Metadata: ' + META_REF + '\nProject-Metadata: ' + META_REF, 'Project-Metadata:' + META_REF,
        'Project-Metadata: ' + META_REF.replace('synthetic', '.s'), 'Project-Metadata: ' + META_REF.replace('record', 'r/x'),
        'Project-Metadata: ' + META_REF.replace('.json', '.JSON'), 'Project-Metadata: ' + META_REF + '\u00e9',
        'Project-Metadata: ' + META_REF.replace(STORE, 'Other'), 'Project-Metadata: ' + META_REF.replace('dropbox', 'file'),
        'Project-Metadata: ' + META_REF.replace('Metadata/attempts', 'Metadata/attempt'), '  Project-Metadata: ' + META_REF,
        'x\n\nProject-Metadata: %s\nAI-Agent: x' % META_REF, 'Project-Metadata: %s\n  reviewed-by : x' % META_REF,
        'Project-Metadata: %s\nCo-authored-by: a' % META_REF, 'Project-Metadata: %s\nAI-Model: m\nAI-Generated-By: g' % META_REF,
        'Signed-off-by: a\nProject-Metadata: ' + META_REF, 'Project-Metadata: ' + META_REF.replace('synthetic', 'a' * 300),
        'Project-Metadata: ' + META_REF.replace('synthetic', '\u0661'), 'Project-Metadata: ' + META_REF + '\n\n\n']

    def test_every_message_gets_the_same_verdict_and_lines(self):
        case = self.make()
        for number, text in enumerate(self.MESSAGES):
            path = os.path.join(case.tmp, 'M%d' % number)
            with open(path, 'w', encoding='utf-8', newline='') as handle:
                handle.write(text)
            with self.subTest(repr(text)):
                self.same(*self.both(case.root, '--message-file', path), label=repr(text))

    def test_commit_messages_of_a_range_are_judged_alike(self):
        for text in self.MESSAGES:
            with self.subTest(repr(text)):
                case = self.make()
                case.write('f.txt', 'x')
                case.git('add', '-A')
                if not text.strip():
                    continue
                case.git('commit', '-q', '--cleanup=verbatim', '-m', text)
                for args in (('--changed', '--base', case.base), ('--base', case.base)):
                    self.same(*self.both(case.root, *args), label=repr(text))

    def test_range_shapes_are_judged_alike(self):
        def clean(case):
            case.write('a.txt', 'x')

        def record_then_delete(case):
            case.write('receipts/a.txt', 'x')
            case.settle()
            case.git('rm', '-q', '-r', 'receipts')

        def many(case):
            for n in range(4):
                case.write('f%d.txt' % n, 'x')
                case.write('reports/r%d.txt' % n, 'x')
                case.settle()

        def odd(case):
            for path in ('-n.txt', ':c.txt', 'sp ace/x.txt', '\u00e9.txt', 'reports/a b.txt', 'a"b/reports.txt'):
                case.write(path, 'x')

        def merge(case):
            case.git('checkout', '-q', '-b', 'side')
            case.write('receipts/s.txt', 'x')
            case.settle()
            case.git('checkout', '-q', '-')
            case.write('m.txt', 'x')
            case.settle()
            case.git('merge', '--no-ff', '-q', '-m', 'merge\n\nProject-Metadata: ' + META_REF, 'side')

        def merge_two_trailers(case):
            case.git('checkout', '-q', '-b', 'side')
            case.write('s.txt', 'x')
            case.git('add', '-A')
            case.git('commit', '-qm', 'a\n\nProject-Metadata: ' + META_REF)
            case.git('checkout', '-q', '-')
            case.write('m.txt', 'x')
            case.git('add', '-A')
            case.git('commit', '-qm', 'b\n\nProject-Metadata: ' + META_REF)
            case.git('merge', '--no-ff', '-q', '-m', 'merge\n\nProject-Metadata: ' + META_REF + '\nProject-Metadata: ' + META_REF,
                     'side')

        def symlink(case):
            os.symlink('reports/x', os.path.join(case.root, 'link'))
            case.write('receipts-ln', 'x')

        def mode_and_type(case):
            case.write('run.sh', 'x')
            case.settle()
            os.chmod(os.path.join(case.root, 'run.sh'), 0o755)

        for name, build in (('clean', clean), ('record then delete', record_then_delete), ('many', many), ('odd', odd),
                            ('merge', merge), ('merge two trailers', merge_two_trailers), ('symlink', symlink),
                            ('mode only', mode_and_type), ('empty', lambda case: None)):
            with self.subTest(name):
                case = self.make()
                start = case.git('rev-parse', 'HEAD').strip()
                build(case)
                case.git('add', '-A')
                if name not in ('merge', 'merge two trailers', 'record then delete', 'many'):
                    case.git('commit', '--allow-empty', '-qm', 'docs: x\n\nProject-Metadata: ' + META_REF)
                elif name in ('record then delete',):
                    case.git('commit', '-qm', 'docs: x\n\nProject-Metadata: ' + META_REF)
                for args in (('--changed', '--base', start), ('--base', start), ('--staged',), ()):
                    self.same(*self.both(case.root, *args), label='%s %s' % (name, args))

    def test_refusals_and_usage_have_the_same_verdict(self):
        case = self.make()
        case.write('f.txt', 'x')
        case.settle()
        for args in (('--changed',), ('--changed', '--base', '0' * 40), ('--changed', '--base', 'nope'),
                     ('--base', 'nope'), ('--nope',), ('--prepare-message', 'x'), ('--message-file', '/nonexistent/m')):
            theirs, mine = self.both(case.root, *args)
            self.assertEqual((mine[0] != 0, mine[1]), (theirs[0] != 0, theirs[1]), repr(args))

    def receipt(self, case, **change):
        value = {'record_type': META_TYPE, 'metadata_ref': META_REF, 'base_sha': case.git('rev-parse', 'HEAD').strip(),
                 'docs_pack_manifest_sha256': 'a' * 64,
                 'attribution': dict.fromkeys(('agent', 'provider', 'model', 'harness', 'source'), 'unverified'),
                 'dropbox_reads': [{'path': p, 'sha256': 'b' * 64, 'file_id': 'id'} for p in META_READS]}
        value.update(change)
        path = os.path.join(case.tmp, 'record%d.json' % len(os.listdir(case.tmp)))
        with open(path, 'w') as handle:
            json.dump(value, handle)
        return path

    def library_original(self, case, path):
        """The original's receipt check, run by an interpreter that has jsonschema: without one its fallback is a
        TypeError (`manual_errors()` is called with two arguments), so it validates nothing at all."""
        return run(['python3', '-B', os.path.join(self.tmp, 'scripts', 'project_metadata.py'), '--receipt', path], case.root)

    def test_receipts_are_given_the_same_verdict(self):
        """Verdict only: the original's lines are the library's own wording."""
        if subprocess.run(['python3', '-c', 'import jsonschema']).returncode:
            self.skipTest('no python3 with jsonschema to run the original\'s receipt check')
        case = self.make()
        reads = lambda p, d='b' * 64, f='id': {'path': p, 'sha256': d, 'file_id': f}
        cases = [{}, {'record_type': 'x'}, {'metadata_ref': 'x'}, {'metadata_ref': 5}, {'docs_pack_manifest_sha256': 'abc'},
                 {'docs_pack_manifest_sha256': 'A' * 64}, {'attribution': {'agent': 'a'}}, {'attribution': 'a'},
                 {'attribution': dict.fromkeys(('agent', 'provider', 'model', 'harness', 'source'), '')},
                 {'dropbox_dummy': 1}, {'dropbox_reads': [reads('/%s/x' % STORE, 'zz')]},
                 {'dropbox_reads': [reads('/%s/x' % STORE), reads('/%s/y' % STORE, 'q')]},
                 {'dropbox_reads': []}, {'dropbox_reads': 'x'}, {'dropbox_reads': [1]}, {'base_sha': 'xyz'},
                 {'dropbox_reads': [reads('/other/x')]}, {'dropbox_reads': [{'path': '/%s/x' % STORE, 'sha256': 'b' * 64}]},
                 {'record_type': 'x', 'metadata_ref': 'y', 'docs_pack_manifest_sha256': 'z', 'attribution': {}}]
        for change in cases:
            with self.subTest(change):
                path = self.receipt(case, **change)
                theirs = self.library_original(case, path)
                mine = run([sys.executable, '-I', os.path.join(CHECKS, 'metadata.py'), *META_DATA, '--receipt', path], case.root)
                self.assertEqual((mine[0], mine[1]), (theirs[0], theirs[1]), repr(change))
        for key in ('record_type', 'metadata_ref', 'dropbox_reads', 'docs_pack_manifest_sha256', 'attribution'):
            path = self.receipt(case)
            with open(path) as handle:
                value = json.load(handle)
            del value[key]
            with open(path, 'w') as handle:
                json.dump(value, handle)
            mine = run([sys.executable, '-I', os.path.join(CHECKS, 'metadata.py'), *META_DATA, '--receipt', path], case.root)
            self.assertEqual(mine[0], self.library_original(case, path)[0], key)

    def test_difference_without_the_library_the_original_crashes_and_here_the_schema_applies_in_full(self):
        case = self.make()
        path = self.receipt(case)
        blocker = tempfile.mkdtemp(prefix='nolib.', dir='/tmp')  # first on sys.path: `import jsonschema` fails, as on a bare CI
        self.addCleanup(shutil.rmtree, blocker)
        with open(os.path.join(blocker, 'jsonschema.py'), 'w') as handle:
            handle.write('raise ImportError("jsonschema is absent")\n')
        env = dict(os.environ, PYTHONPATH=blocker)
        theirs = run([sys.executable, '-B', os.path.join(self.tmp, 'scripts', 'project_metadata.py'), '--receipt', path],
                     case.root, env)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'metadata.py'), *META_DATA, '--receipt', path], case.root)
        self.assertEqual((theirs[0], mine[0]), (1, 0))
        self.assertIn('TypeError', theirs[2])
        self.assertEqual(mine[1], 'PASS: receipt conforms to %s schema\n' % META_TYPE)

    def external(self, case, **change):
        return self.receipt(case, **change)

    def test_external_records_are_judged_alike(self):
        case = self.make()
        case.write('f.txt', 'x')
        case.settle()
        ns = [{'path': 'ns:12//%s' % p.lstrip('/'), 'sha256': 'c' * 64, 'file_id': 1} for p in META_READS]
        good_reads = [{'path': p, 'sha256': 'c' * 64, 'file_id': 1} for p in META_READS]
        cases = [{}, {'base_sha': '0' * 40}, {'record_type': 'x'}, {'metadata_ref': 'x'}, {'dropbox_reads': ns},
                 {'dropbox_reads': good_reads}, {'dropbox_reads': good_reads[:3]}, {'dropbox_reads': 'x'},
                 {'dropbox_reads': [dict(good_reads[0], file_id=0)] + good_reads[1:]},
                 {'dropbox_reads': [dict(good_reads[0], sha256='z')] + good_reads[1:]},
                 {'docs_pack_manifest_sha256': 'x'}, {'attribution': {}}, {'attribution': 'x'},
                 {'attribution': dict.fromkeys(('agent', 'provider', 'model', 'harness', 'source'), ' ')},
                 {'record_type': 'x', 'base_sha': 'y', 'attribution': 3}]
        for change in cases:
            with self.subTest(change):
                theirs, mine = self.both(case.root, '--external-record', self.external(case, **change))
                theirs = (theirs[0], theirs[1], theirs[2].replace('Dropbox entry/rules/decisions/ACTIVE', 'Dropbox required'))
                self.same(theirs, mine, label=repr(change))

    def test_difference_the_required_reads_line_names_no_specific_files(self):
        case = self.make()
        theirs, mine = self.both(case.root, '--external-record', self.external(case, dropbox_reads=[]))
        self.assertIn('current Dropbox entry/rules/decisions/ACTIVE reads and hashes are required', theirs[2])
        self.assertIn('current Dropbox required reads and hashes are required', mine[2])

    def test_an_external_record_inside_the_checkout_and_unreadable_ones(self):
        case = self.make()
        inside = os.path.join(case.root, 'cache.json')
        shutil.copy(self.receipt(case), inside)
        self.same(*self.both(case.root, '--external-record', inside))
        text = os.path.join(case.tmp, 'list.json')
        with open(text, 'w') as handle:
            handle.write('[]')
        self.same(*self.both(case.root, '--external-record', text))

    def test_prepared_messages_are_judged_alike_and_written_alike(self):
        case = self.make()
        case.write('f.txt', 'x')
        case.settle()
        record = self.external(case)
        for number, text in enumerate(('fix: thing\n', 'fix: thing', '...\n', '\n', '', 'fix: a\n\nProject-Metadata: ' + META_REF,
                                       'fix: a\n\nProject-Metadata: ' + META_REF.replace('synthetic', 'other'),
                                       'fix: a\nAI-Agent: x\n', 'fix: a\n\n\n\n', 'fix: \u00e9\u0661\n')):
            source = os.path.join(case.tmp, 'src%d' % number)
            with open(source, 'w', encoding='utf-8') as handle:
                handle.write(text)
            outputs = []
            for runner in (0, 1):
                out = os.path.join(case.tmp, 'out%d_%d' % (number, runner))
                outputs.append(out)
            theirs = run([sys.executable, '-B', os.path.join(self.tmp, 'scripts', 'project_metadata.py'),
                          '--prepare-message', source, '--external-record', record, '--output', outputs[0]], case.root)
            mine = run([sys.executable, '-I', os.path.join(CHECKS, 'metadata.py'), *META_DATA, '--prepare-message', source,
                        '--external-record', record, '--output', outputs[1]], case.root)
            self.same(theirs, mine, label=repr(text))
            self.assertEqual(os.path.exists(outputs[0]), os.path.exists(outputs[1]))
            if os.path.exists(outputs[0]):
                with open(outputs[0], 'rb') as one, open(outputs[1], 'rb') as two:
                    self.assertEqual(one.read(), two.read())
        theirs, mine = self.both(case.root, '--prepare-message', os.path.join(case.tmp, 'src0'), '--external-record', record,
                                 '--output', record)
        self.same(theirs, mine)

    # Deliberate differences: fail-closed where the original fails open, or neutral where it named the project.
    def test_difference_upper_case_suffixes_are_not_a_way_around_the_content_and_toolchain_rules(self):
        for path, data in (('c/x.JSON', '{"schema_version": "x-qualification-v1"}'), ('a.FEATURE', ''), ('a.Go', 'x')):
            case, root = self.tree({path: data})
            theirs, mine = self.both(case.root, '--tree-root', root)
            self.assertEqual((theirs[0], mine[0]), (0, 1) if path != 'a.Go' else (0, 0), path)

    def test_difference_json_too_deeply_nested_is_refused_here_and_a_crash_there(self):
        case, root = self.tree({'c/x.json': '[' * 3000000 + ']' * 3000000})
        theirs, mine = self.both(case.root, '--tree-root', root)
        self.assertIn(theirs[0], (0, 1))
        self.assertIn(mine[0], (0, 1))

    def test_a_submodule_entry_in_a_commit_is_judged_alike_and_in_the_index_by_its_path_here(self):
        for path, verdict in (('receipts-x/sub', 1), ('ok/sub', 0)):
            case = self.make()
            case.git('update-index', '--add', '--cacheinfo', '160000,%s,%s' % (case.base, path))
            theirs, mine = self.both(case.root, '--staged')
            self.assertEqual((theirs[0], mine[0]), (1, verdict))  # the original: `cat-file blob` of a commit fails
            case.git('commit', '-qm', 'docs: y\n\nProject-Metadata: ' + META_REF)
            self.same(*self.both(case.root, '--changed', '--base', case.base), label=path)

    def test_difference_a_submodule_in_a_walked_tree_is_judged_by_its_path_here_and_skipped_there(self):
        case = self.make()
        case.git('update-index', '--add', '--cacheinfo', '160000,%s,receipts-x/sub' % case.base)
        case.git('commit', '-qm', 'docs: y\n\nProject-Metadata: ' + META_REF)
        theirs, mine = self.both(case.root, '--base', case.base)
        self.assertEqual((theirs[0], mine[0]), (0, 1))

    def test_difference_a_git_failure_or_an_unreadable_file_cannot_run_here_and_is_exit_one_there(self):
        case = self.make()
        theirs, mine = self.both(case.root, '--changed', '--base', 'nope')
        self.assertEqual((theirs[0], mine[0]), (1, 2))
        path = os.path.join(case.tmp, 'bin')
        with open(path, 'wb') as handle:
            handle.write(b'\xff\xfe')
        theirs, mine = self.both(case.root, '--message-file', path)
        self.assertEqual((theirs[0], mine[0]), (1, 2))

    def test_difference_the_mirror_is_named_not_read_from_the_environment(self):
        """The original looked for /<STORE> or $<PROJECT>_DROPBOX_ROOT (and joined the reference to it twice); here
        --mirror DIR is the local copy of the reference prefix and a trailer must name a file in it."""
        case = self.make()
        mirror = os.path.join(case.tmp, 'mirror')
        os.makedirs(os.path.join(mirror, 'Metadata/attempts/synthetic'))
        path = os.path.join(case.tmp, 'm.txt')
        with open(path, 'w') as handle:
            handle.write('fix: x\n\nProject-Metadata: ' + META_REF)
        self.assertEqual(self.both(case.root, '--message-file', path)[1][0], 0)
        mine = run([sys.executable, '-I', os.path.join(CHECKS, 'metadata.py'), *META_DATA, '--mirror', mirror,
                    '--message-file', path], case.root)
        self.assertEqual(mine[0], 1)
        self.assertIn('missing on the evidence mirror', mine[2])


class FrozenSources(unittest.TestCase):
    """The default ref is frozen and a source missing at the ref skips the differential, naming the file."""

    def run_suite(self, repo, ref):
        env = dict(os.environ, SOURCES_REPO=repo, SOURCES_REF=ref)
        return subprocess.run([sys.executable, '-B', '-m', 'unittest', 'test_check_differential.Size', '-v'], cwd=HERE,
                              env=env, capture_output=True, text=True)

    def test_the_default_ref_is_the_frozen_commit(self):
        self.assertEqual(FROZEN, '44a78ef996bddd64b3329b2c1af0d3491b1e4020')
        self.assertRegex(FROZEN, r'^[0-9a-f]{40}$')

    def test_a_ref_lacking_a_source_skips_and_names_it(self):
        with tempfile.TemporaryDirectory() as repo:
            for command in (['init', '-q'], ['config', 'user.email', 'a@b.c'], ['config', 'user.name', 'a']):
                subprocess.run(['git', '-C', repo, *command], check=True)
            os.makedirs(os.path.join(repo, 'scripts'))
            with open(os.path.join(repo, 'scripts', 'pr_size.py'), 'w') as handle:
                handle.write('x = 1\n')
            subprocess.run(['git', '-C', repo, 'add', '-A'], check=True)
            subprocess.run(['git', '-C', repo, 'commit', '-qm', 'x'], check=True)
            done = self.run_suite(repo, 'HEAD')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('skipped', done.stderr)
        self.assertIn('scripts/check_commit_subject.py', done.stderr)

    def test_a_missing_repository_skips(self):
        done = self.run_suite('/nonexistent/repository', 'HEAD')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('skipped', done.stderr)


if __name__ == '__main__':
    unittest.main()
