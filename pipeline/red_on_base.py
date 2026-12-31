#!/usr/bin/env python3
"""red_on_base.py BASE HEAD [SECONDS] | red_on_base.py --count BASE HEAD: ship.sh's red-on-base check
(stages/02-ship.md). A spec file is a path of the diff BASE..HEAD whose last part matches test_*.py; each of its new or
changed cases (a method named test* of a top-level class, by the AST digest of its arguments, decorators and body,
matching no case at BASE) runs on HEAD and on BASE with the head's spec file, in throwaway worktrees, and is refused
unless it fails on the base and passes on the head. Findings are stderr lines, `red-on-base: PATH: CASE ...`; exit 0
passes, 1 is refused, 2 cannot check or usage, a `git` that cannot start included; SIGTERM and SIGHUP exit 128 plus the
signal; the scratch and the worktrees go on every exit. `--count BASE HEAD` takes exactly two arguments, neither
starting with `-`, and runs no case: it prints `red-on-base: count: N new or changed cases`, the cases a run would
judge, and exits 0, or prints one stderr line, `red-on-base: cannot count: WHY`, and exits 2; it makes no scratch or
worktree and reads no profile."""
import ast, fnmatch, importlib, json, os, shutil, signal, subprocess, sys, tempfile, unittest
from contextlib import suppress

LIMIT = 900  # seconds one child may run, as run_tests.py allows one spec process
USAGE = "usage: red_on_base.py BASE HEAD [SECONDS] | red_on_base.py --count BASE HEAD"

class Cannot(Exception):
    """The check could not finish: its one line, never a pass."""

def bail(number, _frame):
    """SIGTERM and SIGHUP: out through main's cleanup with 128 plus the signal; from here both are held off."""
    for held in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(held, signal.SIG_IGN)
    raise SystemExit(128 + number)

def git(*argv):
    """`git ARGV...` in the cwd: its output, or Cannot `git SUBCOMMAND: ...` (stderr's first line) on a failure, or
    `git cannot start: ...` (the system's words) when it cannot start."""
    try:
        done = subprocess.run(["git", *argv], capture_output=True)
    except OSError as why:
        raise Cannot("git cannot start: %s" % why.strerror) from None
    if done.returncode:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Cannot("git %s: %s" % (argv[2] if argv[0] == "-c" else argv[0],  # past a -c KEY=VALUE pair
                                     lines[0] if lines else "exit %d" % done.returncode))
    return done.stdout

def specs(base, head):
    """The spec files of the diff BASE..HEAD: the changed (added or modified), and the base side (modified or deleted)."""
    tokens = git("diff", "-z", "--name-status", "--no-renames", base, head).decode("utf-8", "surrogateescape").split("\0")
    added, modified, gone = [], [], []
    for status, path in zip(tokens[::2], tokens[1::2]):
        if fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], "test_*.py"):
            (added if status == "A" else gone if status == "D" else modified).append(path)
    return added + modified, modified + gone

def cases(rev, path):
    """`{Class.method: digest}` of the spec at REV: the methods named test* of its top-level classes."""
    try:
        tree = ast.parse(git("cat-file", "blob", "%s:%s" % (rev, path)))
    except (SyntaxError, ValueError) as why:
        raise Cannot("%s does not parse at %s: %s" % (path, rev, why)) from None
    return {"%s.%s" % (cls.name, item.name): repr((ast.dump(item.args), [ast.dump(n) for n in item.decorator_list + item.body]))
            for cls in tree.body if isinstance(cls, ast.ClassDef)
            for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test")}

def case_of(test):
    """`Class.method`, by the class of the test's MRO that defines the method; None for what is no case."""
    name = getattr(test, "_testMethodName", None)
    return next(("%s.%s" % (cls.__name__, name) for cls in type(test).__mro__ if name in vars(cls)), None)


class Record(unittest.TestResult):
    """`{case: [statuses]}` of the wanted cases: ok, fail, error and skip."""

    def __init__(self, wanted):
        super().__init__()
        self.wanted, self.statuses = wanted, {}

    def mark(self, test, status):
        if case_of(test) in self.wanted:
            self.statuses.setdefault(case_of(test), []).append(status)

    def addSuccess(self, test): self.mark(test, "ok")
    def addFailure(self, test, err): self.mark(test, "fail")
    def addError(self, test, err): self.mark(test, "error")
    def addSkip(self, test, reason): self.mark(test, "skip")

def child(path, top, out, wanted):
    """The child's run, in its worktree: `top` first on sys.path, the spec imported by its module name, only its
    wanted cases run. An import that fails or exits leaves every case `error`."""
    sys.path.insert(0, top)
    json.dump({case: ["error"] for case in wanted}, open(out, "w"))  # an import that fails or exits: every case error
    try:
        module = importlib.import_module(os.path.relpath(path, top)[:-3].replace(os.sep, "."))
    except BaseException:
        return
    open(out, "w").close()  # from here a case without a status is a case that stopped
    record = Record(wanted)
    unittest.TestSuite(test for group in unittest.defaultTestLoader.loadTestsFromModule(module) for test in group
                       if case_of(test) in wanted).run(record)
    json.dump(record.statuses, open(out, "w"))

def run(tree, path, top, wanted, seconds, out):
    """`{case: [statuses]}` from the child running the spec in the worktree `tree`: a session of its own with no
    FACTORY_ or GIT_ variable, its session killed while it runs (what a spec leaves behind after it exits is not
    chased); one that overruns or stops before a result is Cannot."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("FACTORY_", "GIT_"))}
    with suppress(OSError): os.remove(out)  # no status left by the spec file before may pass for this one's
    proc = subprocess.Popen([sys.executable, "-B", "-I", os.path.abspath(__file__), "--child", path, top, out, *wanted],
                            cwd=tree, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # a spec's print is no evidence
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        raise Cannot("%s timed out after %d s" % (path, seconds)) from None
    finally:
        if proc.returncode is None:  # still running: its whole session goes
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
    try:
        with open(out, encoding="utf-8") as handle:
            statuses = json.load(handle)
    except (OSError, ValueError):
        statuses = {}
    if proc.returncode and any(case not in statuses for case in wanted):
        raise Cannot("%s stopped before its result (exit %d)" % (path, proc.returncode))
    return statuses

def judge(base, head):
    """`{path: [case, ...]}`: the new or changed cases of each spec file of BASE..HEAD, by git and the AST alone."""
    changed, was = specs(base, head)
    old = {digest for path in was for digest in cases(base, path).values()}
    judged = {}
    for path in sorted(changed):
        wanted = [case for case, digest in cases(head, path).items() if digest not in old]
        if wanted:
            judged[path] = wanted
    return judged

def count(argv):
    """`--count BASE HEAD`: one line, the number of cases `judge` finds; exit 0, else one line and exit 2."""
    if len(argv) != 2 or any(arg.startswith("-") for arg in argv):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        total = sum(len(wanted) for wanted in judge(*argv).values())
    except Cannot as why:
        print("red-on-base: cannot count: %s" % why, file=sys.stderr)
        return 2
    print("red-on-base: count: %d new or changed cases" % total)
    return 0

def main(argv):
    if not 2 <= len(argv) <= 3 or any(arg.startswith("-") for arg in argv) or (len(argv) == 3 and not argv[2].isdecimal()):
        print(USAGE, file=sys.stderr)
        return 2
    base, head = argv[:2]
    seconds = int(argv[2]) if len(argv) == 3 else LIMIT
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) != signal.SIG_IGN:  # an ignore inherited, as under nohup, stays as it is
            signal.signal(number, bail)
    scratch = tempfile.mkdtemp(prefix="tmp.")  # under TMPDIR, which ship.sh sets under its scratch
    trees = [os.path.join(scratch, name) for name in ("head", "base")]
    try:
        judged = judge(base, head)
        if not judged:
            return 0
        for tree, rev in zip(trees, (head, base)):
            git("-c", "core.hooksPath=/dev/null", "worktree", "add", "-q", "--detach", tree, rev)
        for path in judged:  # the base side runs the head's spec files, a file new at the head put there too
            os.makedirs(os.path.dirname(os.path.join(trees[1], path)), exist_ok=True)
            shutil.copyfile(os.path.join(trees[0], path), os.path.join(trees[1], path))
        findings, total = [], 0
        for path, wanted in judged.items():
            total += len(wanted)
            folder = os.path.dirname(path)
            top = "." if os.path.exists(os.path.join(trees[0], folder, "__init__.py")) else (folder or ".")
            on_head = run(trees[0], path, top, wanted, seconds, os.path.join(scratch, "head.json"))
            on_base = run(trees[1], path, top, wanted, seconds, os.path.join(scratch, "base.json"))
            for case in wanted:
                here, there = set(on_head.get(case, [])), set(on_base.get(case, []))
                if there and not there & {"fail", "error"}:
                    findings.append("%s: %s %s" % (path, case, "passed on the base" if there == {"ok"} else "was skipped on the base"))
                elif here != {"ok"}:
                    findings.append("%s: %s did not pass on the head (%s)" % (path, case, ", ".join(sorted(here)) or "no result"))
        if findings:
            print("\n".join("red-on-base: " + finding for finding in findings), file=sys.stderr)
            print("red-on-base: refused: %d of %d new or changed cases" % (len(findings), total), file=sys.stderr)
            return 1
        print("red-on-base: ok: %d new or changed cases, none passed on the base, all passed on the head" % total)
        return 0
    except Cannot as why:
        print("red-on-base: cannot check: %s" % why, file=sys.stderr)
        return 2
    finally:
        for tree in trees:
            with suppress(Cannot):
                git("worktree", "remove", "--force", tree)
        shutil.rmtree(scratch, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(child(*sys.argv[2:5], sys.argv[5:]) if sys.argv[1:2] == ["--child"] else
             count(sys.argv[2:]) if sys.argv[1:2] == ["--count"] else main(sys.argv[1:]))
