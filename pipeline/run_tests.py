#!/usr/bin/env python3
"""Run the README's three test suites: each pipeline spec file in its own process, in parallel.

Pull request CI (ci.yml) and the push workflows (ci-next.yml, release.yml) run this with `--jobs 4 --all`;
`make check` runs the README commands as written. Here test_check_differential.py (about two of the
eight minutes) is left out unless `--all`, FACTORY_TESTS_ALL=1, an unknown change set, or a change to what it
depends on (see DEPENDENCIES) against --base (default origin/next, working tree included). Standard library only.
    python3 -B pipeline/run_tests.py [--jobs N] [--timeout S] [--all] [--base REF] [--only signers|pipeline|admission]
"""
import argparse
import concurrent.futures
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIFFERENTIAL = 'test_check_differential.py'
# What test_check_differential.py depends on, so a change to any of it brings the spec back: the checks it runs
# (everything under pipeline/checks/), pipeline/profile.py (the checks import it), the spec itself, and the two
# helper specs it imports (test_check_scan_compare, test_check_size). It reads nothing else from this repository.
CHECKS = 'pipeline/checks/'
DEPENDENCIES = ('pipeline/profile.py', 'pipeline/test_check_differential.py', 'pipeline/test_check_scan_compare.py',
                'pipeline/test_check_size.py')
# Seconds one spec process may run before it counts as failed (a hung spec must not hang the run).
TIMEOUT = 900
# git exports these to a hook; kept in step with pipeline/gates.py REPOSITORY_VARIABLES.
REPOSITORY_VARIABLES = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_PREFIX', 'GIT_COMMON_DIR',
                        'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_GRAFT_FILE',
                        'GIT_SHALLOW_FILE', 'GIT_CONFIG')


def select(files, changed, everything):
    """The spec files to run: all, or all but the differential when nothing under pipeline/checks/ changed
    (`changed` None means unknown, so all)."""
    if everything or changed is None or any(path.startswith(CHECKS) or path in DEPENDENCIES for path in changed):
        return list(files)
    return [name for name in files if name != DIFFERENTIAL]


def changed_paths(base, root=ROOT):
    """Paths changed against `base` (commits, working tree and new files), or None when git cannot say."""
    def lines(*argv):
        # -z: git quotes a non-ASCII path otherwise. The hook variables go, as in gates.py, so git finds `root`.
        env = {key: value for key, value in os.environ.items() if key not in REPOSITORY_VARIABLES}
        done = subprocess.run(['git', '-C', root, *argv], capture_output=True, text=True, errors='surrogateescape',
                              env=env)
        return None if done.returncode else done.stdout.split('\0')
    committed, working, new = (lines('diff', '-z', '--name-only', '--no-renames', base),
                               lines('diff', '-z', '--name-only', '--no-renames'),
                               lines('ls-files', '-z', '-o', '--exclude-standard'))
    if committed is None or working is None or new is None:
        return None
    return [path for path in committed + working + new if path]


def run_tasks(tasks, jobs, out, timeout=TIMEOUT):
    """tasks: (label, argv, cwd). Returns 1 if any exits nonzero or runs past `timeout` seconds, else 0.
    A failing task's output is printed."""
    def one(task):
        label, argv, cwd = task
        try:
            done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, errors='replace', timeout=timeout)
        except subprocess.TimeoutExpired:
            return label, 124, 'timed out after %s s' % timeout
        return label, done.returncode, done.stdout + done.stderr
    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for label, code, text in pool.map(one, tasks):
            if code:
                failed.append(label)
                print('FAILED %s (exit %d)\n%s' % (label, code, text), file=out)
    print('%d of %d suites failed%s' % (len(failed), len(tasks), ': ' + ', '.join(failed) if failed else ''), file=out)
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--all', action='store_true', help='include test_check_differential.py')
    parser.add_argument('--timeout', type=int, default=TIMEOUT, help='seconds a spec process may run')
    parser.add_argument('--base', default='origin/next')
    parser.add_argument('--only', choices=('signers', 'pipeline', 'admission'))
    args = parser.parse_args(argv)
    py = [sys.executable, '-B', '-m', 'unittest', 'discover']
    files = sorted(os.path.basename(path) for path in glob.glob(os.path.join(ROOT, 'pipeline', 'test_*.py')))
    everything = args.all or os.environ.get('FACTORY_TESTS_ALL') == '1'
    chosen = select(files, None if everything else changed_paths(args.base), everything)
    if DIFFERENTIAL not in chosen and DIFFERENTIAL in files and args.only in (None, 'pipeline'):
        print('skipping %s (no change under %s; --all runs it)' % (DIFFERENTIAL, CHECKS))
    tasks = []
    if args.only in (None, 'pipeline'):
        # longest first, so the pool is not left waiting on it at the end
        chosen.sort(key=lambda name: name != DIFFERENTIAL)
        tasks += [('pipeline/' + name, py + ['-s', 'pipeline', '-p', name], ROOT) for name in chosen]
        for path in sorted(glob.glob(os.path.join(ROOT, 'workflow', 'tools', 'test_*.py'))):
            name = os.path.basename(path)
            tasks.append(('workflow/tools/' + name, py + ['-s', 'workflow/tools', '-p', name], ROOT))
    if args.only in (None, 'signers'):
        tasks.append(('signers', py + ['-s', 'signers', '-p', 'test_*.py'], ROOT))
    if args.only in (None, 'admission'):
        tasks.append(('runner/admission', py + ['-s', 'runner/admission', '-t', '.', '-p', 'test_*.py'], ROOT))
    return run_tasks(tasks, args.jobs, sys.stdout, args.timeout)


if __name__ == '__main__':
    sys.exit(main())
