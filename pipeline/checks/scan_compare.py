#!/usr/bin/env python3
"""scan_compare.py: fail on a finding the head's scan has and the base's scan does not; never waive one.

  scan_compare.py --base-report F --head-report F --base-root DIR --head-root DIR --base-exit N --head-exit N
                  [--base-sarif F --head-sarif F] [--format gosec|sarif]

The scanner is the project's: its argv (and its version pin) lives in the profile and writes the two reports, the
base's from the trusted base copy (a gate with `trusted`), each scan run from its own root folder. This command only
reads them. It runs no scanner, reads no environment, writes no file and takes no waiver: a `nosec` comment, a
suppression entry, a baseline or an allow flag cannot remove a new finding. The scan should be made with the
scanner's comment-suppression off (gosec: `-nosec=true`), so that a comment cannot hide a finding in the report.

Reports: `--format gosec` (the default) reads gosec's JSON (`Golang errors`, `Issues`, `Stats`); `--base-sarif` and
`--head-sarif` (both or neither) name each side's SARIF run of the same scan, a cross-check whose result count must
equal the JSON's. `--format sarif` reads the SARIF reports alone (rule, level, message, snippet). `--base-root` and
`--head-root` are the absolute folders the two scans ran in: a finding's file must be an absolute path inside its root
(lexically; `..` is folded, links are not followed) and is identified by the path relative to it.

`--base-exit` and `--head-exit` are the scanner's exit statuses, one per report of that side in the order JSON then
SARIF (a comma list: `1,1`). Each must be 0 or 1, and 1 exactly when the report holds findings: a timeout (124), a kill
(137) or any other status, with whatever partial report it left, is a failure of the scan, never a pass.

A finding is identified by its file (relative to the root), rule, details, the stripped text of the lines the finding
covers (so a move to another line does not change it), severity and confidence, counted with multiplicity: a copy
beyond the base's count is new. Standard library only; no home, no network.

Prints `Inherited findings (unresolved debt, not a security clearance): N; rules=...; severity=...`, then
`New findings: N; rules=...; severity=...` and one `NEW xCOUNT: finding` line per new finding. Exits: 0 no new
finding; 1 a new finding; 2 the comparison cannot be made (a bad option, a missing, oversized, malformed, inconsistent
or failed report or scan): `Scan comparison failed closed: REASON`. A gate that should only report sets `blocking =
false` and the messages for 2 (`on_error`) and a timeout (`on_timeout`) in the profile; the exit is the same.
"""
import argparse
from collections import Counter
import json
import os
import re
import sys
import urllib.parse

MAX_REPORT_BYTES = 64 * 1024 * 1024
GRADES = ('LOW', 'MEDIUM', 'HIGH')
LEVELS = ('error', 'warning', 'note')
EXIT = re.compile(r'0|-?[1-9][0-9]{0,2}')
LINE = re.compile(r'([0-9]+)(?:-([0-9]+))?', re.ASCII)
NUMBERED = re.compile(r'^(\d+):\s?(.*)$')


class Closed(Exception):
    """The comparison cannot be made."""


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write('%s: error: %s\n' % (self.prog, message))
        raise SystemExit(2)


def load(path, label):
    """The JSON of a report file, refusing an oversized file and the constants JSON does not have."""
    try:
        with open(path, 'rb') as handle:
            raw = handle.read(MAX_REPORT_BYTES + 1)
    except OSError as error:
        raise Closed('%s: cannot read the report: %s' % (label, error.strerror or error))
    if len(raw) > MAX_REPORT_BYTES:
        raise Closed('%s: the report is over %d bytes' % (label, MAX_REPORT_BYTES))

    def constant(name):
        raise ValueError('not JSON: ' + name)
    try:
        return json.loads(raw.decode('utf-8'), parse_constant=constant)
    except (ValueError, RecursionError) as error:
        raise Closed('%s: the report is not valid JSON (%s)' % (label, type(error).__name__))


def text(value, what):
    if not isinstance(value, str):
        raise Closed('%s is not text' % what)
    return value


def inside(root, name, what):
    """`name` relative to `root`: an absolute path that stays inside it once `.` and `..` are folded."""
    if not name or '\0' in name or not os.path.isabs(name):
        raise Closed('%s is not an absolute path' % what)
    folded = os.path.normpath(name)
    if not folded.startswith(root + '/'):
        raise Closed('%s is outside the scanned root' % what)
    return folded[len(root) + 1:]


def context(lines, start, end):
    """The stripped text of the numbered lines inside start..end; lines with no number are kept as they are."""
    kept = []
    for line in lines:
        found = NUMBERED.match(line)
        if found is None:
            kept.append(line.strip())
        elif start <= int(found[1]) <= end:
            kept.append(found[2].strip())
    if not any(kept):
        raise Closed('a finding has no code context')
    return '\n'.join(kept)


def gosec_findings(data, root, label):
    """A Counter of the findings of gosec's JSON report, after the report's own consistency checks."""
    if not isinstance(data, dict):
        raise Closed('%s: the report is not an object' % label)
    if data.get('Golang errors') != {} or 'Issues' not in data:
        raise Closed('%s: scanner/import errors or invalid JSON report' % label)
    issues = [] if data['Issues'] is None else data['Issues']
    stats = data.get('Stats')
    if not isinstance(issues, list) or not isinstance(stats, dict):
        raise Closed('%s: invalid issues or stats' % label)
    scanned, found = stats.get('files'), stats.get('found')
    if type(scanned) is not int or scanned <= 0:
        raise Closed('%s: no scanned files' % label)
    findings = Counter()
    for issue in issues:
        if not isinstance(issue, dict):
            raise Closed('%s: a finding is not an object' % label)
        try:
            keys = [issue[key] for key in ('file', 'rule_id', 'details', 'code', 'line', 'severity', 'confidence')]
        except KeyError as error:
            raise Closed('%s: a finding lacks %s' % (label, error))
        name, rule, details, code, line, severity, confidence = [text(value, label + ': a finding field')
                                                                 for value in keys]
        if severity not in GRADES or confidence not in GRADES:
            raise Closed('%s: invalid severity or confidence' % label)
        span = LINE.fullmatch(line)
        if span is None or not rule or not details:
            raise Closed('%s: incomplete finding' % label)
        start = int(span[1])
        end = int(span[2] or span[1])
        findings[(inside(root, name, label + ': a finding\'s file'), rule, details,
                  context(code.splitlines(), start, end), severity, confidence)] += 1
    if type(found) is not int or found != sum(findings.values()):
        raise Closed('%s: inconsistent finding count' % label)
    return findings


def sarif_results(data, label):
    """The results list of a SARIF report with one run, after its execution checks."""
    runs = data.get('runs') if isinstance(data, dict) else None
    if not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0], dict) or 'tool' not in runs[0]:
        raise Closed('%s: invalid SARIF report' % label)
    invocations = runs[0].get('invocations', [])
    if not isinstance(invocations, list):
        raise Closed('%s: invalid SARIF invocations' % label)
    for invocation in invocations:
        if not isinstance(invocation, dict):
            raise Closed('%s: invalid SARIF invocation' % label)
        if invocation.get('executionSuccessful') is False:
            raise Closed('%s: SARIF execution failed' % label)
        if invocation.get('toolExecutionNotifications'):
            raise Closed('%s: SARIF tool notifications' % label)
    results = runs[0].get('results', [])
    if not isinstance(results, list):
        raise Closed('%s: invalid SARIF results' % label)
    return results


def sarif_findings(results, root, label):
    """A Counter of the findings of a SARIF report (its results, one run)."""
    findings = Counter()
    for result in results:
        try:
            rule, level, message = result['ruleId'], result['level'], result['message']['text']
            place = result['locations'][0]['physicalLocation']
            uri, region = place['artifactLocation']['uri'], place['region']
            start, snippet = region['startLine'], region['snippet']['text']
            end = region.get('endLine', start)
        except (KeyError, IndexError, TypeError):
            raise Closed('%s: incomplete SARIF result' % label)
        for value in (rule, level, message, uri, snippet):
            text(value, label + ': a SARIF result field')
        if not rule or not message or level not in LEVELS or any(type(n) is not int for n in (start, end)):
            raise Closed('%s: incomplete SARIF result' % label)
        if uri.startswith('file://'):
            uri = urllib.parse.unquote(uri[len('file://'):])
        elif not uri.startswith('/') and uri:
            uri = root + '/' + uri
        name = inside(root, uri, label + ": a result's file")
        findings[(name, rule, message, context(snippet.splitlines(), start, end), level, '')] += 1
    return findings


def scan(side, args):
    """The findings of one side, or the reasons it cannot be used."""
    label = side
    report, root = getattr(args, side + '_report'), getattr(args, side + '_root')
    companion, statuses = getattr(args, side + '_sarif'), getattr(args, side + '_exit')
    if args.format == 'sarif':
        results = sarif_results(load(report, label), label)
        findings = sarif_findings(results, root, label)
    else:
        findings = gosec_findings(load(report, label), root, label)
        if companion is not None:
            results = sarif_results(load(companion, label + ' SARIF'), label + ' SARIF')
            if len(results) != sum(findings.values()):
                raise Closed('%s: JSON/SARIF scans disagree' % label)
    expected = 1 if findings else 0
    for status in statuses:
        if status not in (0, 1):
            raise Closed('%s: scanner exit %d' % (label, status))
        if status != expected:
            raise Closed('%s: inconsistent scanner exit/report' % label)
    return findings


def describe(label, findings):
    """The totals of a set of findings, counted by rule and by severity."""
    rules, severities = Counter(), Counter()
    for finding, count in findings.items():
        rules[finding[1]] += count
        severities[finding[4]] += count
    print('%s: %d; rules=%s; severity=%s' % (label, sum(findings.values()), dict(sorted(rules.items())),
                                             dict(sorted(severities.items()))))


def exits(value):
    """A comma list of scanner exit statuses."""
    words = value.split(',')
    if not all(EXIT.fullmatch(word) for word in words):
        raise argparse.ArgumentTypeError('must be exit statuses such as 1 or 1,1')
    return [int(word) for word in words]


def root_folder(value):
    """An absolute folder, folded; a folder that is `/` cannot bound anything."""
    if not os.path.isabs(value) or not os.path.isdir(value) or os.path.normpath(value) == '/':
        raise argparse.ArgumentTypeError('must be an absolute folder other than /')
    return os.path.normpath(value)


def options(argv):
    parser = Usage(description=__doc__, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--format', choices=('gosec', 'sarif'), default='gosec')
    for side in ('base', 'head'):
        parser.add_argument('--%s-report' % side, required=True)
        parser.add_argument('--%s-root' % side, required=True, type=root_folder)
        parser.add_argument('--%s-exit' % side, required=True, type=exits)
        parser.add_argument('--%s-sarif' % side)
    args = parser.parse_args(argv)
    if (args.base_sarif is None) != (args.head_sarif is None):
        parser.error('--base-sarif and --head-sarif go together')
    if args.format == 'sarif' and args.base_sarif is not None:
        parser.error('--format sarif reads the SARIF report as the report; no companion')
    if args.base_root == args.head_root:
        parser.error('the base and the head were scanned in the same folder')
    for side in ('base', 'head'):
        wanted = 1 + (getattr(args, side + '_sarif') is not None)
        if len(getattr(args, side + '_exit')) != wanted:
            parser.error('--%s-exit needs one status per report (%d)' % (side, wanted))
    return args


def same_file(names):
    """True when two of the named files are the same file (a caller that gave one report for both sides)."""
    seen = []
    for name in names:
        try:
            stat = os.stat(name)
        except OSError:
            continue
        if any(os.path.samestat(stat, other) for other in seen):
            return True
        seen.append(stat)
    return False


def main(argv):
    args = options(argv)
    try:
        if same_file([n for n in (args.base_report, args.head_report, args.base_sarif, args.head_sarif) if n]):
            raise Closed('two reports are the same file')
        reports, failures = {}, []
        for side in ('base', 'head'):
            try:
                reports[side] = scan(side, args)
            except Closed as error:
                failures.append(str(error))
        if failures:
            raise Closed('; '.join(failures))
        inherited = reports['base'] & reports['head']
        new = reports['head'] - reports['base']
        describe('Inherited findings (unresolved debt, not a security clearance)', inherited)
        describe('New findings', new)
        for finding, count in sorted(new.items()):
            print('NEW x%d: %s' % (count, finding))
        return 1 if new else 0
    except Exception as error:  # a comparison that cannot be made is never a pass, whatever raised
        print('Scan comparison failed closed: %s' % (error if isinstance(error, Closed) else type(error).__name__))
        return 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
