#!/usr/bin/env python3
"""evidence_imports.py: re-derive the import order of a project's admission modules at one commit and fail on a back-edge.

  evidence_imports.py --repo DIR --commit SHA [--root scripts] [--figures]

Reads every non-test module of the admission family (`admission_*`, `reconcile_*`, `review_*`, `status_issuer`,
`app_credentials`, `base_checkers`) from the folder `--root` of the commit (a 40-hex id; `git show`, never the working
tree), parses each with `ast` (every import statement, nested ones included) and keeps the edges between family
modules. Each module that the publisher design's job order places (ORDER, below, job by job) must import only modules of
the same or an earlier job: an import of a later job is a back-edge, printed as `BAD <module> <job> imports
<module> <job>`, and the exit is 1. A module that no job places (the family's other modules) is listed, not judged.
DROPPED names the one edge the design removes on purpose: a back-edge that is in DROPPED is printed as `dropped`
and does not fail. `--figures` also prints the module, line, test-file and `def test` counts the design quotes.

Exit 0 no back-edge; 1 a back-edge, or the commit cannot be read; 2 usage. Standard library and `git` only.
"""
import argparse
import ast
import re
import subprocess
import sys

COMMIT_ID = re.compile(r'[0-9a-f]{40}')
FAMILY = re.compile(r'(?:admission|reconcile|review)_[a-z_]+|status_issuer|app_credentials|base_checkers')
TEST_FAMILY = re.compile(r'test_(?:admission|reconcile|review|status|app|base)_?[a-z_]*')
# The job order of the design, earliest first: (job, modules). One deliberate difference from the design's table:
# `reconcile_config` is in 5a, not 5b, because three 5a modules (protect, disposition, target) import it; the design's
# own import evidence missed those edges. A 5a job that then passes 600 lines splits at a module boundary.
ORDER = (
    ('2', ('admission_transport', 'admission_metadata', 'admission_manifest', 'review_signature', 'app_credentials',
           'status_issuer')),
    ('3', ('admission_budget', 'admission_publish', 'review_execution', 'admission_review',
           'admission_authentication', 'admission_config')),
    ('4a', ('admission_tip', 'admission_trees', 'admission_changes', 'admission_checks', 'admission_candidate')),
    ('4b', ('admission_io', 'admission_local_dropbox')),
    ('5a', ('reconcile_config', 'reconcile_glob', 'reconcile_paths', 'reconcile_protect', 'reconcile_classify', 'reconcile_disposition',
            'reconcile_target')),
    ('5b', ('reconcile_records', 'reconcile_approval', 'reconcile_evidence')),
    ('6a', ('reconcile_scope', 'reconcile_changes')),
    ('6b', ('reconcile_gate', 'reconcile_wiring')),
    ('7', ('reconcile_runner', 'admission_preflight', 'admission_local', 'admission_monitor')),
    ('8a', ('admission_runner',)),
    ('8c', ('admission_service',)),
)
DROPPED = {('reconcile_runner', 'admission_service'),  # `paired` (the install check) is replaced by the policy pin
           ('admission_runner', 'admission_service')}  # `ready` moves into the worker
JOB = {module: (rank, job) for rank, (job, modules) in enumerate(ORDER) for module in modules}


def git(repo, *args):
    done = subprocess.run(['git', '-C', repo, *args], capture_output=True, check=False)
    if done.returncode:
        raise ValueError('git %s failed: %s' % (' '.join(args[:2]), done.stderr.decode('utf-8', 'replace').strip()))
    return done.stdout


def family_files(repo, commit, root):
    """{module name: path} of the non-test family modules, and the paths of the family's test files."""
    names = git(repo, 'ls-tree', '-r', '--name-only', '-z', commit).decode('utf-8').split('\0')
    modules, tests = {}, []
    for path in filter(None, names):
        parent, _, name = path.rpartition('/')
        if not name.endswith('.py'):
            continue
        stem = name[:-3]
        if parent == root and FAMILY.fullmatch(stem):
            modules[stem] = path
        elif parent.startswith(root + '/') and TEST_FAMILY.fullmatch(stem):
            tests.append(path)
    return modules, tests


def targets(tree, root_package, known):
    """The family modules a parsed module imports, by any import statement at any depth."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split('.')
                if len(parts) > 1 and parts[0] == root_package:
                    found.add(parts[1])
        elif isinstance(node, ast.ImportFrom):
            parts = (node.module or '').split('.') if node.module else []
            if node.level == 0 and parts and parts[0] == root_package:
                if len(parts) > 1:
                    found.add(parts[1])
                else:
                    found.update(alias.name for alias in node.names)
            elif node.level == 1:
                if parts:
                    found.add(parts[0])
                else:
                    found.update(alias.name for alias in node.names)
    return {name for name in found if name in known}


def edges(repo, commit, root):
    """({module: sorted imports among the family}, test paths) at the commit."""
    modules, tests = family_files(repo, commit, root)
    package = root.rpartition('/')[2]
    graph = {}
    for name, path in modules.items():
        tree = ast.parse(git(repo, 'show', '%s:%s' % (commit, path)).decode('utf-8'), filename=path)
        graph[name] = sorted(targets(tree, package, modules) - {name})
    return graph, modules, tests


def back_edges(graph):
    """[(importer, imported)] where an imported module's job is later than its importer's."""
    return sorted((a, b) for a, imported in graph.items() for b in imported
                  if a in JOB and b in JOB and JOB[b][0] > JOB[a][0])


def count_lines(repo, commit, paths):
    return sum(len(git(repo, 'show', '%s:%s' % (commit, path)).splitlines()) for path in paths)


def count_defs(repo, commit, paths):
    return sum(git(repo, 'show', '%s:%s' % (commit, path)).decode('utf-8').count('def test') for path in paths)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='evidence_imports.py', description=__doc__.splitlines()[0],
                                     allow_abbrev=False)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--root', default='scripts')
    parser.add_argument('--figures', action='store_true')
    args = parser.parse_args(argv)
    if not COMMIT_ID.fullmatch(args.commit):
        print('evidence_imports: --commit must be a 40-hex commit id', file=sys.stderr)
        return 2
    try:
        graph, modules, tests = edges(args.repo, args.commit, args.root.strip('/'))
        if args.figures:
            print('modules %d lines %d' % (len(modules), count_lines(args.repo, args.commit, modules.values())))
            print('test files %d lines %d def test %d' % (len(tests), count_lines(args.repo, args.commit, tests),
                                                           count_defs(args.repo, args.commit, tests)))
        bad = back_edges(graph)
    except (ValueError, SyntaxError, UnicodeDecodeError) as error:
        print('evidence_imports: %s' % error, file=sys.stderr)
        return 1
    failed = 0
    for a, b in bad:
        if (a, b) in DROPPED:
            print('dropped %s %s imports %s %s' % (a, JOB[a][1], b, JOB[b][1]))
        else:
            print('BAD %s %s imports %s %s' % (a, JOB[a][1], b, JOB[b][1]))
            failed += 1
    print('modules placed %d of %d; unplaced %s' % (sum(1 for name in graph if name in JOB), len(graph),
                                                    ', '.join(sorted(set(graph) - set(JOB))) or 'none'))
    print('job-order import check: back-edges %d' % failed)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
