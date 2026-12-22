"""pipeline/checks/subject.py: a commit subject against the policy file a project names.

Ported from the behaviour of the first project's own checker (its specs, translated), plus what the port closes: a
policy that cannot be read or used is exit 2, never a silent default; no subject to check is exit 2, never a pass; a
rule at level 2 in a form the tool does not enforce is refused, never ignored; the policy can be read from a commit.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from checks import subject

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'subject.py')
POLICY = {'rules': {
    'type-enum': [2, 'always', ['feat', 'fix', 'docs', 'chore']],
    'scope-enum': [2, 'always', ['session', 'app', 'store']],
    'subject-case': [2, 'always', 'lower-case'],
    'subject-empty': [2, 'never'],
    'subject-max-length': [2, 'always', 72],
    'header-max-length': [2, 'always', 100],
    'scope-empty': [1, 'never'],
    'body-max-line-length': [2, 'always', 200]}}


class Rules(unittest.TestCase):
    def setUp(self):
        self.config = dict(POLICY['rules'])

    def errors(self, header):
        return subject.validate_header(header, self.config)

    def test_a_valid_subject_passes(self):
        self.assertEqual(self.errors('feat(session): child sessions via session new --parent'), [])

    def test_an_unknown_type_is_rejected(self):
        self.assertEqual(self.errors('feature(session): wrong type word'),
                         ["type must be one of ['feat', 'fix', 'docs', 'chore']"])

    def test_an_unknown_scope_is_rejected(self):
        self.assertEqual(self.errors('feat(cli): not in the enum'),
                         ["scope must be one of ['session', 'app', 'store']"])

    def test_no_scope_is_accepted_when_the_scope_rule_does_not_require_one(self):
        self.assertEqual(self.errors('feat: plain subject'), [])

    def test_a_missing_scope_is_rejected_when_the_scope_rule_is_an_error(self):
        self.config['scope-empty'] = [2, 'never']
        self.assertEqual(self.errors('feat: plain subject'), ['scope may not be empty'])
        self.assertIn('scope may not be empty', self.errors('feat(): plain subject'))
        self.assertEqual(self.errors('feat(app): plain subject'), [])
        self.assertEqual(self.errors("Merge branch 'next' into main"), [])

    def test_the_scope_rule_must_be_in_the_form_the_tool_enforces(self):
        with self.assertRaises(subject.PolicyError):
            subject.check_rule('scope-empty', [2, 'always'])

    def test_the_projects_own_policy_requires_a_scope(self):
        config = subject.load_config(os.path.join(os.path.dirname(HERE), '.commitlintrc.json'))
        self.assertEqual(subject.validate_header('fix: no scope here', config), ['scope may not be empty'])
        self.assertEqual(subject.validate_header('fix(next): a scope here', config), [])

    def test_an_upper_case_subject_is_rejected(self):
        self.assertEqual(self.errors('feat(session): Budget Reservations'), ['subject must be lower-case'])

    def test_a_subject_of_73_characters_is_rejected_and_72_passes(self):
        self.assertEqual(self.errors('feat(app): ' + 'x' * 72), [])
        self.assertEqual(self.errors('feat(app): ' + 'x' * 73), ['subject must be at most 72 characters'])

    def test_a_header_over_the_header_limit_is_rejected(self):
        self.config['subject-max-length'] = [0]
        self.assertEqual(self.errors('feat(app): ' + 'x' * 90), ['header must be at most 100 characters'])

    def test_a_header_that_is_not_conventional_reads_as_an_empty_subject(self):
        self.assertEqual(self.errors('just words'), ['subject may not be empty'])

    def test_a_blank_subject_is_empty(self):
        self.assertEqual(self.errors('feat(app):  '), ['subject may not be empty'])

    def test_merge_and_revert_headers_are_accepted(self):
        self.assertEqual(self.errors("Merge branch 'next' into main for release"), [])
        self.assertEqual(self.errors('Revert "feat(session): something"'), [])

    def test_a_rule_below_level_two_is_not_enforced(self):
        self.config['type-enum'] = [1, 'always', ['feat']]
        self.assertEqual(self.errors('fix: anything'), [])

    def test_a_header_with_a_line_break_inside_is_not_a_subject(self):
        self.assertEqual(self.errors('feat: one\nline two'), ['subject may not be empty'])


class Policy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='subject.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, 'policy.json')

    def write(self, data):
        with open(self.path, 'w', encoding='utf-8') as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))

    def refused(self, fragment):
        with self.assertRaisesRegex(subject.PolicyError, fragment):
            subject.load_config(self.path)

    def test_rules_the_file_does_not_name_take_the_conventional_default(self):
        self.write({'rules': {'subject-max-length': [2, 'always', 10]}})
        config = subject.load_config(self.path)
        self.assertEqual(config['subject-max-length'], [2, 'always', 10])
        self.assertIn('feat', config['type-enum'][2])

    def test_a_file_without_rules_is_the_default_policy(self):
        self.write({'extends': ['x']})
        self.assertEqual(subject.load_config(self.path), subject.DEFAULT_CONFIG)

    def test_a_missing_file_is_refused(self):
        self.refused('cannot read')

    def test_a_file_that_is_not_json_is_refused(self):
        self.write('{not json')
        self.refused('not JSON')

    def test_a_file_that_is_not_utf8_is_refused(self):
        with open(self.path, 'wb') as handle:
            handle.write(b'\xff\xfe{}')
        self.refused('cannot read')

    def test_rules_that_are_not_an_object_are_refused(self):
        self.write({'rules': [1]})
        self.refused('rules')
        self.write([1])
        self.refused('rules')

    def test_a_malformed_rule_is_refused_whatever_its_level(self):
        for rule in ([], [3], [True, 'always', 1], ['2'], 5):
            self.write({'rules': {'subject-empty': rule}})
            self.refused('level')

    def test_a_rule_of_level_two_in_a_form_that_is_not_enforced_is_refused(self):
        for name, rule in (('type-enum', [2, 'never', ['feat']]), ('type-enum', [2, 'always']),
                           ('type-enum', [2, 'always', 'feat']), ('type-enum', [2, 'always', [1]]),
                           ('subject-max-length', [2, 'always', '72']), ('subject-max-length', [2, 'always', True]),
                           ('subject-max-length', [2, 'always', -1]), ('subject-empty', [2, 'always']),
                           ('subject-case', [2, 'always', 'upper-case'])):
            self.write({'rules': {name: rule}})
            self.refused(name)

    def test_a_policy_file_over_one_mebibyte_is_refused_unread(self):
        with open(self.path, 'w', encoding='utf-8') as handle:
            handle.write('{"rules": {}, "pad": "' + 'x' * (1 << 20) + '"}')
        self.refused('larger than')

    def test_the_policy_can_be_read_from_a_commit_instead_of_the_working_tree(self):
        repo = os.path.join(self.tmp, 'repo')
        for args in (['init', '-q', repo], ['-C', repo, 'config', 'user.name', 't'],
                     ['-C', repo, 'config', 'user.email', 't@t'], ['-C', repo, 'config', 'commit.gpgsign', 'false']):
            subprocess.run(['git', *args], check=True, capture_output=True)
        with open(os.path.join(repo, 'p.json'), 'w', encoding='utf-8') as handle:
            json.dump({'rules': {'type-enum': [2, 'always', ['feat']]}}, handle)
        subprocess.run(['git', '-C', repo, 'add', '-A'], check=True)
        subprocess.run(['git', '-C', repo, 'commit', '-qm', 'x'], check=True, capture_output=True)
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], check=True, capture_output=True,
                             text=True).stdout.strip()
        with open(os.path.join(repo, 'p.json'), 'w', encoding='utf-8') as handle:
            handle.write('{"rules": {"type-enum": [0]}}')  # the change under review loosens the policy
        cwd = os.getcwd()
        os.chdir(repo)
        self.addCleanup(os.chdir, cwd)
        self.assertEqual(subject.load_config('p.json', sha)['type-enum'], [2, 'always', ['feat']])
        self.assertEqual(subject.load_config('p.json')['type-enum'], [0])

    def test_the_repository_to_read_the_commit_from_can_be_named(self):
        repo = os.path.join(self.tmp, 'named')
        subprocess.run(['git', 'init', '-q', repo], check=True, capture_output=True)
        with open(os.path.join(repo, 'p.json'), 'w', encoding='utf-8') as handle:
            handle.write('{"rules": {}}')
        subprocess.run(['git', '-C', repo, 'add', '-A'], check=True)
        subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false',
                        'commit', '-qm', 'x'], check=True, capture_output=True)
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual(subject.load_config('p.json', sha, repo=os.path.join(repo, '.git')), subject.DEFAULT_CONFIG)

    def test_at_takes_only_a_full_commit_id_and_a_path_inside_the_repository(self):
        for at, path in (('--output=x', 'p.json'), ('HEAD', 'p.json'), ('a' * 40, '../p.json'), ('a' * 40, '/p.json')):
            with self.assertRaises(subject.PolicyError):
                subject.policy_text(path, at)

    def test_a_policy_missing_at_the_commit_is_refused(self):
        with self.assertRaisesRegex(subject.PolicyError, 'cannot read'):
            subject.policy_text('nope.json', 'a' * 40)


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='subject.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.policy = os.path.join(self.tmp, 'policy.json')
        with open(self.policy, 'w', encoding='utf-8') as handle:
            json.dump(POLICY, handle)

    def run_check(self, *args, policy=None):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--config', policy or self.policy, *args],
                              capture_output=True, text=True, cwd=self.tmp)
        return done.returncode, done.stdout, done.stderr

    def message(self, text):
        path = os.path.join(self.tmp, 'MSG')
        with open(path, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        return path

    def test_a_valid_subject_exits_zero_and_prints_nothing(self):
        self.assertEqual(self.run_check('--header', 'feat(app): fine'), (0, '', ''))

    def test_a_violation_exits_one_naming_the_rule_and_the_subject(self):
        self.assertEqual(self.run_check('--header', 'feat(cli): x'),
                         (1, '', "scope must be one of ['session', 'app', 'store']: feat(cli): x\n"))

    def test_every_subject_is_checked_and_every_violation_printed(self):
        code, _, err = self.run_check('--header', 'nope', '--header', 'feat(app): ok', '--header', 'Fix: A')
        self.assertEqual((code, err.splitlines()), (1, ['subject may not be empty: nope',
                                                        "type must be one of ['feat', 'fix', 'docs', 'chore']: Fix: A",
                                                        'subject must be lower-case: Fix: A']))

    def test_the_message_file_is_judged_by_its_first_line_only(self):
        self.assertEqual(self.run_check('--message-file', self.message('feat(app): fine\n\nBody Line IS Free\n'))[0], 0)
        self.assertEqual(self.run_check('--message-file', self.message('feat(app): Bad\n\nok\n'))[0], 1)

    def test_a_message_file_with_windows_line_ends_is_read_as_text(self):
        self.assertEqual(self.run_check('--message-file', self.message('feat(app): ' + 'x' * 72 + '\r\n'))[0], 0)

    def test_an_empty_message_file_has_an_empty_subject(self):
        self.assertEqual(self.run_check('--message-file', self.message(''))[::2], (1, 'subject may not be empty: \n'))

    def test_the_message_file_subject_is_checked_before_the_headers_given(self):
        code, _, err = self.run_check('--header', 'bad one', '--message-file', self.message('also bad\n'))
        self.assertEqual((code, err.splitlines()), (1, ['subject may not be empty: also bad',
                                                        'subject may not be empty: bad one']))

    def test_nothing_to_check_is_exit_two_never_a_pass(self):
        code, _, err = self.run_check()
        self.assertEqual((code, 'nothing to check' in err), (2, True))

    def test_an_unreadable_message_file_is_exit_two(self):
        self.assertEqual(self.run_check('--message-file', os.path.join(self.tmp, 'absent'))[0], 2)

    def test_a_message_file_that_is_not_utf8_is_exit_two(self):
        path = os.path.join(self.tmp, 'MSG')
        with open(path, 'wb') as handle:
            handle.write(b'feat: \xff\n')
        self.assertEqual(self.run_check('--message-file', path)[0], 2)

    def test_a_missing_or_broken_policy_is_exit_two_not_the_default_policy(self):
        self.assertEqual(self.run_check('--header', 'feat(anything): fine', policy=os.path.join(self.tmp, 'x'))[0], 2)
        with open(self.policy, 'w', encoding='utf-8') as handle:
            handle.write('{')
        self.assertEqual(self.run_check('--header', 'feat(app): fine')[0], 2)

    def test_the_policy_option_is_required(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, '--header', 'feat: x'], capture_output=True)
        self.assertEqual(done.returncode, 2)


if __name__ == '__main__':
    unittest.main()
