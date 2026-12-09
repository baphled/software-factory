"""pipeline/checks/scan_compare.py: reject a finding the head has and the base does not, never waive one.

Specs are ported from the original gate's (a real scanner there, canned reports here): the scanner is the project's
argv, the command only compares the two reports. Each spec runs the command as a gate would, with no home and no
network. The comparison against the original itself is `test_check_differential.py`.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMMAND = os.path.join(HERE, 'checks', 'scan_compare.py')
CODE = '3: return md5.Sum([]byte("value"))'


def issue(root, file='fixture.go', rule='G401', details='Use of weak cryptographic primitive', code=CODE, line='3',
          severity='HIGH', confidence='HIGH', **more):
    """One gosec JSON issue in the shape the scanner writes it."""
    found = {'file': file if file.startswith('/') else root + '/' + file, 'rule_id': rule, 'details': details,
             'code': code, 'line': line, 'severity': severity, 'confidence': confidence, 'column': '2',
             'nosec': False, 'suppressions': None}
    found.update(more)
    return found


def report(issues, files=1, found=None, errors=None):
    """The scanner's JSON report; `found` and `errors` default to a consistent report."""
    return {'Golang errors': {} if errors is None else errors, 'Issues': issues,
            'Stats': {'files': files, 'lines': 9, 'nosec': 0, 'found': len(issues or []) if found is None else found}}


def sarif(count, **more):
    """The scanner's SARIF report with `count` results."""
    run = {'tool': {'driver': {'name': 'gosec'}}, 'results': [{} for _ in range(count)]}
    run.update(more)
    return {'runs': [run]}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='scan.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.base_root, self.head_root = self.tmp + '/base', self.tmp + '/head'
        os.mkdir(self.base_root)
        os.mkdir(self.head_root)
        self.count = 0

    def put(self, data):
        """A report file holding `data` (text as given, else JSON); its path."""
        self.count += 1
        path = '%s/report%d' % (self.tmp, self.count)
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def compare(self, base, head, base_exit=None, head_exit=None, extra=(), roots=True):
        """Run the command; base and head are issue lists (a consistent report is made) or whole reports."""
        def whole(side, root):
            return side if isinstance(side, (dict, str)) else report([issue(root, **i) if isinstance(i, dict) else i
                                                                      for i in side])
        base_data, head_data = whole(base, self.base_root), whole(head, self.head_root)
        guess = lambda side: 1 if isinstance(side, list) and side else 0
        argv = [sys.executable, '-I', COMMAND, '--base-report', self.put(base_data), '--head-report', self.put(head_data),
                '--base-exit', str(guess(base) if base_exit is None else base_exit),
                '--head-exit', str(guess(head) if head_exit is None else head_exit)]
        if roots:
            argv += ['--base-root', self.base_root, '--head-root', self.head_root]
        return subprocess.run(argv + list(extra), capture_output=True, text=True, cwd='/tmp')

    def verdict(self, base, head, expect, **kwargs):
        done = self.compare(base, head, **kwargs)
        self.assertEqual(done.returncode, expect, done.stdout + done.stderr)
        return done


BAD = {}
OTHER = {'file': 'other.go'}


class Verdicts(Case):
    def test_identical_reports_pass_and_print_both_totals(self):
        done = self.verdict([BAD], [BAD], 0)
        self.assertIn("Inherited findings (unresolved debt, not a security clearance): 1; rules={'G401': 1}; "
                      "severity={'HIGH': 1}", done.stdout)
        self.assertIn('New findings: 0; rules={}; severity={}', done.stdout)

    def test_a_clean_head_passes(self):
        self.verdict([], [], 0)

    def test_a_new_finding_fails_and_is_named(self):
        done = self.verdict([], [BAD], 1)
        self.assertIn("New findings: 1; rules={'G401': 1}; severity={'HIGH': 1}", done.stdout)
        self.assertIn("NEW x1: ('fixture.go', 'G401', 'Use of weak cryptographic primitive', "
                      "'return md5.Sum([]byte(\"value\"))', 'HIGH', 'HIGH')", done.stdout)

    def test_a_removed_finding_passes(self):
        self.verdict([BAD], [], 0)

    def test_a_finding_moved_to_another_line_is_inherited(self):
        moved = {'code': '5: return md5.Sum([]byte("value"))', 'line': '5'}
        done = self.verdict([BAD], [moved], 0)
        self.assertIn('Inherited findings (unresolved debt, not a security clearance): 1', done.stdout)

    def test_a_finding_in_a_renamed_file_is_new(self):
        self.verdict([BAD], [{'file': 'renamed.go'}], 1)

    def test_a_finding_in_a_moved_folder_is_new(self):
        self.verdict([BAD], [{'file': 'sub/fixture.go'}], 1)

    def test_reordered_findings_pass(self):
        self.verdict([BAD, OTHER], [OTHER, BAD], 0)

    def test_a_duplicate_of_a_finding_is_new(self):
        done = self.verdict([BAD], [BAD, {'line': '9', 'code': '9: return md5.Sum([]byte("value"))'}], 1)
        self.assertIn('New findings: 1;', done.stdout)

    def test_multiplicity_is_kept_when_both_have_the_same_count(self):
        self.verdict([BAD, BAD], [BAD, BAD], 0)

    def test_a_third_copy_is_new_and_prints_its_count(self):
        done = self.verdict([BAD, BAD], [BAD, BAD, BAD], 1)
        self.assertIn('NEW x1:', done.stdout)

    def test_fewer_copies_pass(self):
        self.verdict([BAD, BAD], [BAD], 0)

    def test_a_changed_rule_details_code_severity_or_confidence_is_new(self):
        for change in ({'rule': 'G501'}, {'details': 'other'}, {'code': '3: return sha1.Sum(x)'},
                       {'severity': 'MEDIUM'}, {'confidence': 'LOW'}):
            with self.subTest(change=change):
                self.verdict([BAD], [change], 1)

    def test_the_line_number_and_column_are_not_part_of_the_identity(self):
        self.verdict([BAD], [{'column': '9', 'line': '3', 'code': '3:   return md5.Sum([]byte("value"))  '}], 0)

    def test_a_range_takes_the_lines_inside_it_only(self):
        code = '2: func f() {\n3: x := 1\n4: y := 2\n5: z := 3'
        self.verdict([{'line': '3-4', 'code': code}], [{'line': '10-11', 'code': code.replace('2:', '9:').replace(
            '3:', '10:').replace('4:', '11:').replace('5:', '12:')}], 0)
        self.verdict([{'line': '3-4', 'code': code}], [{'line': '3-4', 'code': code.replace('z := 3', 'z := 4')}], 0)
        self.verdict([{'line': '3-4', 'code': code}], [{'line': '3-4', 'code': code.replace('y := 2', 'y := 9')}], 1)

    def test_a_path_with_dot_dot_that_stays_inside_the_root_is_the_same_file(self):
        self.verdict([BAD], [{'file': 'sub/../fixture.go'}], 0)

    def test_a_null_issues_list_is_no_findings(self):
        self.verdict(report(None), report(None), 0, base_exit=0, head_exit=0)

    def test_a_finding_suppressed_by_a_comment_in_the_head_is_still_new(self):
        for waived in ({'nosec': True}, {'suppressions': [{'kind': 'inSource', 'justification': 'synthetic'}]}):
            with self.subTest(waived=waived):
                self.verdict([], [waived], 1)

    def test_a_suppressed_base_finding_is_inherited_not_a_waiver_of_new_ones(self):
        self.verdict([{'nosec': True}], [{'nosec': True}, OTHER], 1)

    def test_new_findings_are_listed_in_order_with_counts(self):
        done = self.verdict([], [OTHER, BAD, BAD], 1)
        lines = [line for line in done.stdout.splitlines() if line.startswith('NEW ')]
        self.assertEqual([line[:7] for line in lines], ['NEW x2:', 'NEW x1:'])
        self.assertIn("rules={'G401': 3}", done.stdout)


def honoured(count, issues=()):
    """A report of a scan that honoured nosec comments: gosec counts the findings it hid in Stats.nosec."""
    data = report(list(issues))
    if count is not None:
        data['Stats']['nosec'] = count
    else:
        del data['Stats']['nosec']
    return data


class NosecHonoured(Case):
    """A scan run without gosec's -nosec=true hides a commented finding; such a report is refused unless allowed."""

    def refused(self, base, head, **kwargs):
        done = self.verdict(base, head, 2, **kwargs)
        self.assertIn('nosec', done.stdout)
        self.assertEqual(len(done.stdout.splitlines()), 1, done.stdout)
        return done

    def test_a_head_report_that_honoured_nosec_comments_is_refused(self):
        done = self.refused(report([]), honoured(1), base_exit=0, head_exit=0)
        self.assertIn('head', done.stdout)

    def test_a_base_report_that_honoured_nosec_comments_is_refused(self):
        done = self.refused(honoured(2), report([]), base_exit=0, head_exit=0)
        self.assertIn('base', done.stdout)

    def test_a_report_with_no_nosec_count_or_zero_is_fine(self):
        for count in (None, 0):
            with self.subTest(count=count):
                self.verdict(honoured(count), honoured(count), 0, base_exit=0, head_exit=0)

    def test_a_nosec_count_that_is_not_a_count_is_refused(self):
        for count in (True, '1', -1, 1.5, None):
            with self.subTest(count=count):
                data = honoured(0)
                data['Stats']['nosec'] = count
                self.verdict(report([]), data, 2, base_exit=0, head_exit=0)

    def test_allow_nosec_gives_the_original_behaviour(self):
        self.verdict(report([]), honoured(3), 0, base_exit=0, head_exit=0, extra=['--allow-nosec'])
        self.verdict(honoured(3), report([]), 0, base_exit=0, head_exit=0, extra=['--allow-nosec'])
        self.verdict([], honoured(1, [issue(self.head_root)]), 1, head_exit=1, extra=['--allow-nosec'])

    def test_a_new_finding_beside_a_nosec_count_is_still_refused_not_reported(self):
        self.refused([], honoured(1, [issue(self.head_root)]))


class FailsClosed(Case):
    """Anything that is not a clean, consistent pair of reports is exit 2, whichever side is bad."""

    def closed(self, base, head, **kwargs):
        done = self.verdict(base, head, 2, **kwargs)
        self.assertTrue(done.stdout.startswith('Scan comparison failed closed: ') or
                        done.stderr.startswith('Scan comparison failed closed: '), done.stdout + done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        return done

    def closed_raw(self, found):
        """A head report holding `found` exactly as given (no defaults filled in)."""
        self.closed(report([]), report([found]), base_exit=0, head_exit=1)

    def both_sides(self, bad, **kwargs):
        good = report([])
        self.closed(bad, good, **kwargs)
        self.closed(good, bad, **kwargs)

    def test_a_malformed_report(self):
        self.both_sides('{', base_exit=0, head_exit=0)

    def test_an_empty_file_and_a_json_scalar_or_list(self):
        for text in ('', '1', '[]', 'null', '"x"'):
            with self.subTest(text=text):
                self.both_sides(text, base_exit=0, head_exit=0)

    def test_a_missing_report_file(self):
        argv = [sys.executable, '-I', COMMAND, '--base-report', self.tmp + '/none', '--head-report',
                self.put(report([])), '--base-exit', '0', '--head-exit', '0', '--base-root', self.base_root,
                '--head-root', self.head_root]
        self.assertEqual(subprocess.run(argv, capture_output=True, text=True).returncode, 2)

    def test_scanner_errors_in_the_report(self):
        self.both_sides(report([], errors={'pkg': [{'error': 'cannot find'}]}), base_exit=0, head_exit=0)

    def test_a_report_without_the_errors_key_or_the_issues_key(self):
        broken = report([])
        del broken['Golang errors']
        self.both_sides(broken, base_exit=0, head_exit=0)
        broken = report([])
        del broken['Issues']
        self.both_sides(broken, base_exit=0, head_exit=0)

    def test_nothing_scanned(self):
        self.both_sides(report([], files=0), base_exit=0, head_exit=0)
        self.both_sides(report([], files=True), base_exit=0, head_exit=0)
        self.both_sides(report([], files='3'), base_exit=0, head_exit=0)

    def test_the_stats_are_missing(self):
        broken = report([])
        del broken['Stats']
        self.both_sides(broken, base_exit=0, head_exit=0)

    def test_the_found_count_disagrees_with_the_issues(self):
        self.both_sides(report([], found=1), base_exit=0, head_exit=0)
        self.closed(report([]), report([issue(self.head_root)], found=2), base_exit=0, head_exit=1)

    def test_issues_that_are_not_a_list(self):
        self.both_sides(report({}, found=0), base_exit=0, head_exit=0)

    def test_an_invalid_severity_or_confidence(self):
        for change in ({'severity': 'CRITICAL'}, {'severity': ''}, {'confidence': 'high'}, {'severity': None}):
            with self.subTest(change=change):
                self.closed([], [change])

    def test_an_incomplete_finding(self):
        for change in ({'rule': ''}, {'details': ''}, {'code': ''}, {'code': '1: elsewhere'}, {'line': '2'},
                       {'code': '3:    \n4:'}, {'line': 'x'}, {'line': ''}, {'line': '-3'}, {'line': '4-3'}):
            with self.subTest(change=change):
                self.closed([], [change])

    def test_a_finding_missing_a_key(self):
        for key in ('file', 'rule_id', 'details', 'code', 'line', 'severity', 'confidence'):
            with self.subTest(key=key):
                found = issue(self.head_root)
                del found[key]
                self.closed_raw(found)

    def test_fields_of_the_wrong_type(self):
        for change in ({'code': 3}, {'rule_id': 7}, {'details': ['x']}, {'line': 3}, {'file': 3}, {'file': ['a']},
                       {'severity': ['HIGH']}):
            with self.subTest(change=change):
                self.closed_raw(dict(issue(self.head_root), **change))
        self.closed_raw(3)

    def test_a_file_outside_the_scanned_root_or_relative(self):
        for name in ('/etc/passwd', '../outside.go', self.tmp + '/basefoo/x.go', self.base_root + '-x/a.go',
                     self.base_root, 'relative.go'):
            with self.subTest(name=name):
                self.closed_raw(dict(issue(self.head_root), file=name))

    def test_a_head_file_under_the_base_root_is_outside_the_head_root(self):
        self.closed([], [issue(self.base_root)])

    def test_a_dot_dot_that_leaves_the_root(self):
        self.closed([], [{'file': 'sub/../../x.go'}])

    def test_the_scanner_exit_status_must_be_zero_or_one(self):
        for status in (2, 7, 124, 137, 139, -9, 255):
            with self.subTest(status=status):
                self.closed([], [BAD], head_exit=status)
                self.closed([BAD], [BAD], base_exit=status)

    def test_a_scanner_timeout_or_kill_is_closed_even_with_a_complete_looking_report(self):
        for status in (124, 137):
            self.closed([BAD], [BAD], head_exit=status)

    def test_the_exit_status_must_agree_with_the_findings(self):
        self.closed([], [BAD], head_exit=0)
        self.closed([BAD], [BAD], base_exit=0)
        self.closed([], [], head_exit=1)
        self.closed([], [], base_exit=1)

    def test_the_exit_flags_are_required_and_numeric(self):
        good = [self.put(report([])), self.put(report([]))]
        base = [sys.executable, '-I', COMMAND, '--base-report', good[0], '--head-report', good[1], '--base-root',
                self.base_root, '--head-root', self.head_root]
        for more in ([], ['--base-exit', '0'], ['--head-exit', '0'], ['--base-exit', 'x', '--head-exit', '0'],
                     ['--base-exit', '', '--head-exit', '0'], ['--base-exit', '0,0', '--head-exit', '0'],
                     ['--base-exit', '0', '--head-exit', ' 0'], ['--base-exit', '00', '--head-exit', '0']):
            with self.subTest(more=more):
                self.assertEqual(subprocess.run(base + more, capture_output=True, text=True).returncode, 2)

    def test_the_same_report_file_for_both_sides(self):
        path = self.put(report([]))
        argv = [sys.executable, '-I', COMMAND, '--base-report', path, '--head-report', path, '--base-exit', '0',
                '--head-exit', '0', '--base-root', self.base_root, '--head-root', self.head_root]
        self.assertEqual(subprocess.run(argv, capture_output=True, text=True).returncode, 2)

    def test_the_same_root_for_both_sides_is_a_caller_bug(self):
        argv = [sys.executable, '-I', COMMAND, '--base-report', self.put(report([])), '--head-report',
                self.put(report([])), '--base-exit', '0', '--head-exit', '0', '--base-root', self.base_root,
                '--head-root', self.base_root]
        self.assertEqual(subprocess.run(argv, capture_output=True, text=True).returncode, 2)

    def test_a_root_that_is_not_a_folder_or_is_relative(self):
        for root in (self.tmp + '/nothing', 'relative', ''):
            with self.subTest(root=root):
                argv = [sys.executable, '-I', COMMAND, '--base-report', self.put(report([])), '--head-report',
                        self.put(report([])), '--base-exit', '0', '--head-exit', '0', '--base-root', root,
                        '--head-root', self.head_root]
                self.assertEqual(subprocess.run(argv, capture_output=True, text=True).returncode, 2)

    def test_a_report_nested_past_the_parser_is_closed_not_a_traceback(self):
        self.both_sides('[' * 100000, base_exit=0, head_exit=0)

    def test_a_report_over_the_size_cap_is_refused(self):
        self.both_sides('{"x": "' + 'a' * (64 * 1024 * 1024 + 1) + '"}', base_exit=0, head_exit=0)

    def test_json_constants_that_are_not_json(self):
        self.both_sides('{"Golang errors": {}, "Issues": [], "Stats": {"files": NaN, "found": 0}}',
                        base_exit=0, head_exit=0)

    def test_the_command_writes_nothing(self):
        before = sorted(os.listdir(self.tmp))
        self.verdict([], [BAD], 1)
        self.assertEqual(sorted(os.listdir(self.tmp))[:len(before)], before)


class Companion(Case):
    """The SARIF run of the same scan: a cross-check, never a second source of findings."""

    def run_with(self, base_sarif, head_sarif, base_issues=(), head_issues=(), base_exit='0,0', head_exit='0,0'):
        argv = [sys.executable, '-I', COMMAND, '--base-report', self.put(report(list(base_issues))), '--head-report',
                self.put(report([issue(self.head_root)] * len(head_issues))), '--base-root', self.base_root,
                '--head-root', self.head_root, '--base-exit', base_exit, '--head-exit', head_exit]
        if base_sarif is not None:
            argv += ['--base-sarif', self.put(base_sarif)]
        if head_sarif is not None:
            argv += ['--head-sarif', self.put(head_sarif)]
        return subprocess.run(argv, capture_output=True, text=True, cwd='/tmp')

    def test_agreeing_sarif_passes(self):
        done = self.run_with(sarif(0), sarif(1), head_issues=[1], head_exit='1,1')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        done = self.run_with(sarif(0), sarif(0))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_sarif_count_that_disagrees_is_closed(self):
        self.assertEqual(self.run_with(sarif(0), sarif(1), head_exit='0,0').returncode, 2)
        self.assertEqual(self.run_with(sarif(0), sarif(0), head_issues=[1], head_exit='1,1').returncode, 2)

    def test_sarif_for_one_side_only_is_closed(self):
        self.assertEqual(self.run_with(sarif(0), None).returncode, 2)
        self.assertEqual(self.run_with(None, sarif(0)).returncode, 2)

    def test_the_exit_list_must_have_one_status_per_report(self):
        self.assertEqual(self.run_with(sarif(0), sarif(0), head_exit='0').returncode, 2)
        self.assertEqual(self.run_with(None, None, head_exit='0,0').returncode, 2)

    def test_a_sarif_run_that_failed_or_notified_or_is_malformed_is_closed(self):
        bad = [sarif(0, invocations=[{'executionSuccessful': False}]),
               sarif(0, invocations=[{'toolExecutionNotifications': [{'message': 'x'}]}]),
               {'runs': []}, {'runs': [sarif(0)['runs'][0], sarif(0)['runs'][0]]}, {'runs': [{'results': []}]},
               {}, [], {'runs': [{'tool': {}, 'results': 'x'}]}]
        for data in bad:
            with self.subTest(data=data):
                self.assertEqual(self.run_with(sarif(0), data).returncode, 2)
                self.assertEqual(self.run_with(data, sarif(0)).returncode, 2)

    def test_a_successful_invocation_is_fine(self):
        data = sarif(0, invocations=[{'executionSuccessful': True, 'toolExecutionNotifications': []}])
        self.assertEqual(self.run_with(data, data).returncode, 0)

    def test_a_sarif_exit_that_is_not_zero_or_one_is_closed(self):
        self.assertEqual(self.run_with(sarif(0), sarif(0), head_exit='0,124').returncode, 2)


class StandAloneSarif(Case):
    """SARIF is never a source of findings: gosec's drops a package's taint findings (G701, G706) when the head
    has a type error there, and exits 1 all the same, so only the JSON (`Golang errors`) shows the failed scan."""

    def sarif_of(self, rules):
        return {'runs': [{'tool': {'driver': {'name': 'gosec'}}, 'results': [{'ruleId': r} for r in rules]}]}

    def run_with(self, *extra, **files):
        argv = [sys.executable, '-I', COMMAND, '--base-root', self.base_root, '--head-root', self.head_root,
                '--base-exit', files.get('base_exit', '1,1'), '--head-exit', files.get('head_exit', '1,1')]
        return subprocess.run(argv + list(extra), capture_output=True, text=True, cwd='/tmp')

    def test_a_head_with_a_type_error_and_a_sarif_without_the_finding_is_closed(self):
        base = report([issue(self.base_root, rule='G104')])
        head = report([issue(self.head_root, rule='G104')], errors={'p': [{'line': 1, 'column': 1, 'error': 'x'}]})
        done = self.run_with('--base-report', self.put(base), '--head-report', self.put(head),
                             '--base-sarif', self.put(self.sarif_of(['G104'])),
                             '--head-sarif', self.put(self.sarif_of(['G104'])))
        self.assertEqual((done.returncode, 'scanner/import errors' in done.stdout), (2, True))

    def test_the_same_head_without_a_companion_is_closed_too(self):
        base = report([issue(self.base_root, rule='G104')])
        head = report([issue(self.head_root, rule='G104')], errors={'p': [{'error': 'x'}]})
        done = self.run_with('--base-report', self.put(base), '--head-report', self.put(head),
                             base_exit='1', head_exit='1')
        self.assertEqual(done.returncode, 2)

    def test_the_stand_alone_sarif_format_is_a_usage_error(self):
        sar = self.put(self.sarif_of([]))
        for extra in (('--format', 'sarif'), ('--format', 'sarif', '--sarif-reports-load-errors'),
                      ('--sarif-reports-load-errors',)):
            with self.subTest(extra=extra):
                done = self.run_with('--base-report', sar, '--head-report', self.put(self.sarif_of([])), *extra,
                                     base_exit='0', head_exit='0')
                self.assertEqual((done.returncode, done.stdout), (2, ''))

    def test_the_contract_page_and_the_docstring_offer_no_stand_alone_sarif(self):
        page = os.path.join(HERE, '..', 'stages', '00-project-contract.md')
        for path in (page, COMMAND, os.path.join(HERE, 'testdata', 'example-profile.toml')):
            with open(path, encoding='utf-8') as handle:
                with self.subTest(path=path):
                    self.assertNotIn('sarif-reports-load-errors', handle.read())
        with open(page, encoding='utf-8') as handle:
            self.assertIn('SARIF is never a stand-alone source', handle.read())


class ContextLines(Case):
    """A line the scanner's source holds that `str.splitlines` splits (form feed, U+2028) reads as the original does."""

    def test_a_separator_in_the_source_line_reads_as_the_original_does(self):
        for mark in ('\x0c', '\u2028', '\x1c', '\x85'):
            with self.subTest(mark=repr(mark)):
                base = [{'code': '3: call(a)%sb' % mark}]
                head = [{'code': '9: call(a)%sb' % mark, 'line': '9'}]
                self.verdict(base, head, 0)

    def test_the_text_after_a_separator_is_not_part_of_the_finding(self):
        self.verdict([{'code': '3: call(a)\x0cone'}], [{'code': '3: call(a)\x0ctwo'}], 0)


class Usage(Case):
    def test_an_unknown_format_or_option_is_exit_two(self):
        self.assertEqual(self.compare([], [], extra=['--format', 'xml']).returncode, 2)
        self.assertEqual(self.compare([], [], extra=['--waive', 'all']).returncode, 2)

    def test_there_is_no_waiver_flag_and_the_environment_is_not_read(self):
        env = dict(os.environ, SCAN_COMPARE_ALLOW='1', GOSEC_ALLOW_NEW='1')
        argv = [sys.executable, '-I', COMMAND, '--base-report', self.put(report([])), '--head-report',
                self.put(report([issue(self.head_root)])), '--base-exit', '0', '--head-exit', '1', '--base-root',
                self.base_root, '--head-root', self.head_root]
        self.assertEqual(subprocess.run(argv, capture_output=True, text=True, env=env).returncode, 1)


if __name__ == '__main__':
    unittest.main()
