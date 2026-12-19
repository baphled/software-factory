"""The generic checks run as the profile's gates, from hooks and CI, with the project's data named by `checks.*`.

`gates.py run --base SHA` reads the profile at SHA and binds `$FACTORY_PIPELINE` (the folder of the factory's
pipeline, so a gate can name `checks/*.py`) and `$FACTORY_CHECKS_<KEY>` for the optional keys `commit_policy`,
`branch_pattern`, `budgets`, `budget_prefix`, `change_kinds` and `label_kinds`: data, never a literal of the factory. Specs run on a
stub project (a temporary git repository) with no home and no network, as a hook or a CI job does.
"""
import json
import os
import re
import subprocess
import sys
import unittest

from test_hook_ci_phases import GATES, Stub, toml_gate

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = '$FACTORY_PIPELINE/checks/'
POLICY = {'rules': {'type-enum': [2, 'always', ['feat', 'fix']], 'scope-enum': [2, 'always', ['app']]}}
BRANCHES = r'^(feature|fix)/[a-z0-9]+(-[a-z0-9]+)*$'
BUDGETS = 'DEMO_PR_MAX_LINES=40\nDEMO_PR_MAX_LINES_FEAT=80\nDEMO_PR_MAX_FILES=3\n'
KEYS = {'commit_policy': 'policy.json', 'branch_pattern': BRANCHES, 'budgets': 'budgets.env',
        'budget_prefix': 'DEMO_PR_MAX', 'change_kinds': 'feat=feature fix=fix', 'label_kinds': 'feature fix'}


def with_keys(text, **keys):
    """The profile text with the optional `checks` keys set (a key the blank profile lacks is added)."""
    for key, value in keys.items():
        line = '%s = %s' % (key, json.dumps(value))
        text, count = re.subn(r'(?m)^%s = .*$' % key, lambda _: line, text)
        if not count:
            text, count = re.subn(r'(?m)^\[checks\]\n', lambda _: '[checks]\n%s\n' % line, text, count=1)
        assert count == 1, key
    return text


class GateCase(Stub):
    def put(self, name, text):
        with open(os.path.join(self.wt, name), 'w', encoding='utf-8') as handle:
            handle.write(text)

    def setUp(self):
        super().setUp()
        self.put('policy.json', json.dumps(POLICY))
        self.put('budgets.env', BUDGETS)
        self.message = os.path.join(self.tmp, 'MSG')

    def adopt(self, *gates, **keys):
        self.base = self.commit('chore(config): profile', with_keys(self.profile(*gates), **(keys or KEYS)))

    def run_phase(self, phase, *more):
        extra = ['--msgfile', self.message] if phase == 'commit-msg' else []
        return self.run_gates('--phase', phase, '--base', self.base, *extra, *more)

    def say(self, text):
        with open(self.message, 'w', encoding='utf-8') as handle:
            handle.write(text)


class ChecksAsGates(GateCase):
    def subject_gate(self):
        return toml_gate('subject', ['python3', '-I', CHECKS + 'subject.py', '--config', '$FACTORY_CHECKS_COMMIT_POLICY',
                                     '--at', '$FACTORY_BASE_SHA', '--message-file', '$FACTORY_MSGFILE'], 'commit-msg')

    def test_the_subject_check_runs_as_a_commit_msg_gate_on_the_policy_the_profile_names(self):
        self.adopt(self.subject_gate())
        self.say('feat(app): fine\n')
        self.assertEqual(self.run_phase('commit-msg').returncode, 0)
        self.say('feat(cli): not in the enum\n')
        run = self.run_phase('commit-msg')
        self.assertEqual(run.returncode, 1)
        self.assertIn("scope must be one of ['app']: feat(cli): not in the enum", run.stdout)

    def test_a_policy_the_change_under_review_loosens_is_not_the_policy_that_judges_it(self):
        self.adopt(self.subject_gate())
        self.put('policy.json', json.dumps({'rules': {'scope-enum': [0]}}))  # the working tree, not the base
        self.say('feat(cli): not in the enum\n')
        self.assertEqual(self.run_phase('commit-msg').returncode, 1)

    def test_each_commit_of_a_range_is_checked_once_with_its_subject(self):
        self.adopt(toml_gate('subjects', ['python3', '-I', CHECKS + 'subject.py', '--config',
                                          '$FACTORY_CHECKS_COMMIT_POLICY', '--at', '$FACTORY_BASE_SHA', '--header',
                                          '$FACTORY_SUBJECT'], 'pre-push', each='commit'))
        self.commit('feat(app): one')
        self.commit('fix(cli): two')
        run = self.run_phase('pre-push')
        self.assertEqual(run.returncode, 1)
        self.assertIn('fix(cli): two', run.stdout)

    def test_the_branch_check_reads_the_pattern_from_the_profile(self):
        self.adopt(toml_gate('branch', ['python3', '-I', CHECKS + 'branch.py', '--pattern',
                                        '$FACTORY_CHECKS_BRANCH_PATTERN', '--current'], 'pre-push'))
        self.git('checkout', '-q', '-b', 'fix/ok-name')
        self.assertEqual(self.run_phase('pre-push').returncode, 0)
        self.git('checkout', '-q', '-b', 'fix/Not_Ok')
        self.assertEqual(self.run_phase('pre-push').returncode, 1)

    def test_the_plain_labels_check_reads_its_kind_words_from_the_profile(self):
        self.adopt(toml_gate('labels', ['python3', '-I', CHECKS + 'plan_labels.py', '--kinds',
                                        '$FACTORY_CHECKS_LABEL_KINDS', '--current'], 'pre-push'))
        self.git('checkout', '-q', '-b', 'fix/two-words')
        self.assertEqual(self.run_phase('pre-push').returncode, 0)
        self.git('checkout', '-q', '-b', 'chore/two-words')  # a kind the profile does not list
        self.assertEqual(self.run_phase('pre-push').returncode, 1)

    def test_the_plain_labels_gate_fails_when_the_profile_leaves_the_kinds_empty(self):
        self.adopt(toml_gate('labels', ['python3', '-I', CHECKS + 'plan_labels.py', '--kinds',
                                        '$FACTORY_CHECKS_LABEL_KINDS', '--current'], 'pre-push'), label_kinds='')
        run = self.run_phase('pre-push')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('delete the line to take the default', run.stdout + run.stderr)

    def test_the_plain_labels_gate_takes_the_default_kinds_when_the_profile_has_no_line(self):
        self.adopt(toml_gate('labels', ['python3', '-I', CHECKS + 'plan_labels.py', '--kinds',
                                        '$FACTORY_CHECKS_LABEL_KINDS', '--current'], 'pre-push'), plain_names='on')
        self.git('checkout', '-q', '-b', 'research/two-words')  # a kind only the default lists
        self.assertEqual(self.run_phase('pre-push').returncode, 0)
        self.git('checkout', '-q', '-b', 'wibble/two-words')
        self.assertEqual(self.run_phase('pre-push').returncode, 1)

    def test_budget_and_size_run_together_in_one_gate_and_a_change_over_its_kind_s_budget_fails(self):
        script = ('b=$(python3 -I "$0/budget.py" --policy "$1" --at "$2" --prefix "$3" --kinds "$4" --title "$5" '
                  '--branch "$6") && f=$(python3 -I "$0/budget.py" --policy "$1" --at "$2" --prefix "$3" --kinds "$4" '
                  '--title "$5" --branch "$6" --files) && python3 -I "$0/size.py" --base "$2" --head "$(git rev-parse HEAD)" '
                  '--max-lines "$b" --max-files "$f"')
        self.adopt(toml_gate('size', ['bash', '-c', script, CHECKS.rstrip('/'), '$FACTORY_CHECKS_BUDGETS',
                                      '$FACTORY_BASE_SHA', '$FACTORY_CHECKS_BUDGET_PREFIX',
                                      '$FACTORY_CHECKS_CHANGE_KINDS', 'feat(app): wide', 'feature/wide'], 'pre-push'))
        self.put('f', 'line\n' * 70)
        self.commit('feat(app): wide')
        self.assertEqual(self.run_phase('pre-push').returncode, 0)  # 70 <= 80, the feature budget
        self.put('f', 'line\n' * 90)
        self.commit('feat(app): wider')
        run = self.run_phase('pre-push')
        self.assertEqual(run.returncode, 1)
        self.assertIn('"exceeded": ["changed_lines"]', run.stdout)

    def test_a_gate_whose_key_the_profile_leaves_empty_fails_instead_of_passing(self):
        self.adopt(toml_gate('branch', ['python3', '-I', CHECKS + 'branch.py', '--pattern',
                                        '$FACTORY_CHECKS_BRANCH_PATTERN', '--current'], 'pre-push'), branch_pattern='')
        run = self.run_phase('pre-push')
        self.assertEqual(run.returncode, 1)

    def test_the_keys_are_bound_from_the_environment_a_loaded_profile_exports(self):
        found = {'gates': [json.loads(json.dumps({'name': 'g', 'argv': [
            'python3', '-I', CHECKS + 'branch.py', '--pattern', '$FACTORY_CHECKS_BRANCH_PATTERN', '--branch', 'fix/a'],
            'phase': 'precheck', 'blocking': True}))], 'commands': {}}
        env = dict(self.env, FACTORY_RUN_JSON=json.dumps(found), FACTORY_CHECKS_BRANCH_PATTERN=BRANCHES)
        run = subprocess.run([sys.executable, '-I', GATES, 'run', '--phase', 'precheck', '--worktree', self.wt],
                             env=env, capture_output=True, text=True)
        self.assertEqual((run.returncode, 'Branch name OK: fix/a' in run.stdout), (0, True), run.stderr)

    def test_the_metadata_guard_runs_as_a_ci_gate_on_the_evidence_keys_the_profile_holds(self):
        guard = toml_gate('metadata', ['python3', '-I', CHECKS + 'metadata.py', '--ref-prefix',
                                       '$FACTORY_EVIDENCE_REF_PREFIX', '--attempts', '$FACTORY_EVIDENCE_ATTEMPTS',
                                       '--changed', '--base', '$FACTORY_BASE_SHA'], 'ci')
        self.adopt(guard)
        reference = 'Project-Metadata: local:/blank/Metadata/attempts/a/r.json'
        self.put('f', 'x\n')
        self.commit('docs: fine\n\n' + reference)
        run = self.run_phase('ci')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.put('receipt-run.txt', 'x\n')
        self.commit('docs: record\n\n' + reference)
        run = self.run_phase('ci')
        self.assertEqual(run.returncode, 1)
        self.assertIn('project metadata file must be stored in the evidence store: receipt-run.txt', run.stdout + run.stderr)

    def test_the_metadata_guard_refuses_a_commit_without_the_reference(self):
        self.adopt(toml_gate('metadata', ['python3', '-I', CHECKS + 'metadata.py', '--ref-prefix',
                                          '$FACTORY_EVIDENCE_REF_PREFIX', '--attempts', '$FACTORY_EVIDENCE_ATTEMPTS',
                                          '--changed', '--base', '$FACTORY_BASE_SHA'], 'ci'))
        self.put('f', 'x\n')
        self.commit('docs: bare')
        self.assertEqual(self.run_phase('ci').returncode, 1)

    def test_the_pipeline_variable_cannot_be_given_by_the_caller(self):
        self.adopt(self.subject_gate())
        self.say('feat(app): fine\n')
        run = self.run_phase('commit-msg', '--var', 'PIPELINE=/elsewhere')
        self.assertEqual(run.returncode, 2)


SCANNER = '''#!/usr/bin/env python3
import json, os, sys
out = sys.argv[sys.argv.index('-out') + 1]
found = os.path.exists('bad.go')
issue = {'file': os.getcwd() + '/bad.go', 'rule_id': 'G401', 'details': 'weak', 'code': '1: md5.Sum(x)', 'line': '1',
         'severity': 'HIGH', 'confidence': 'HIGH'}
with open(out, 'w') as handle:
    json.dump({'Golang errors': {}, 'Issues': [issue] if found else [],
               'Stats': {'files': 1, 'found': int(found)}}, handle)
raise SystemExit(int(found))
'''
WRAPPER = '''set -u
base=$1; candidate=$2; compare=$3
tmp=$(mktemp -d) || exit 2
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/base" "$tmp/head"
git -C "$candidate" archive "$base" | tar -x -C "$tmp/base" || exit 2
git -C "$candidate" archive HEAD | tar -x -C "$tmp/head" || exit 2
for side in base head; do
  (cd "$tmp/$side" && scanner -nosec=true -fmt json -out "$tmp/$side.json" ./...; echo $? > "$tmp/$side.exit")
done
python3 -I "$compare" --base-report "$tmp/base.json" --head-report "$tmp/head.json" --base-root "$tmp/base" \\
  --head-root "$tmp/head" --base-exit "$(cat "$tmp/base.exit")" --head-exit "$(cat "$tmp/head.exit")"
'''


class ScanAsAGate(GateCase):
    """The base report is produced by the project's wrapper, run from the base commit as a trusted gate."""

    def setUp(self):
        super().setUp()
        scanner = os.path.join(self.bin, 'scanner')
        with open(scanner, 'w', encoding='utf-8') as handle:
            handle.write(SCANNER)
        os.chmod(scanner, 0o755)
        os.makedirs(os.path.join(self.wt, 'tools'))
        self.put('tools/scan.sh', WRAPPER)
        self.adopt(toml_gate('scan', ['bash', 'tools/scan.sh', '$FACTORY_BASE_SHA', '$FACTORY_CANDIDATE',
                                      CHECKS + 'scan_compare.py'], 'ci', job='security', trusted=['tools/scan.sh'],
                             trusted_from='base'))

    def scan(self):
        return self.run_phase('ci', '--job', 'security')

    def test_a_head_with_no_new_finding_passes(self):
        self.commit('feat(app): clean')
        run = self.scan()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('New findings: 0', run.stdout)

    def test_a_head_with_a_new_finding_fails_and_says_so(self):
        self.put('bad.go', 'md5\n')
        self.commit('feat(app): weak')
        run = self.scan()
        self.assertEqual(run.returncode, 1)
        self.assertIn("New findings: 1; rules={'G401': 1}", run.stdout)

    def test_a_finding_the_base_already_has_is_inherited(self):
        self.put('bad.go', 'md5\n')
        self.adopt(toml_gate('scan', ['bash', 'tools/scan.sh', '$FACTORY_BASE_SHA', '$FACTORY_CANDIDATE',
                                      CHECKS + 'scan_compare.py'], 'ci', job='security', trusted=['tools/scan.sh'],
                             trusted_from='base'))
        self.commit('feat(app): more')
        run = self.scan()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('Inherited findings (unresolved debt, not a security clearance): 1', run.stdout)

    def test_a_change_that_rewrites_the_wrapper_is_still_judged_by_the_base_s(self):
        self.put('bad.go', 'md5\n')
        self.put('tools/scan.sh', 'exit 0\n')
        self.commit('feat(app): weak and silent')
        self.assertEqual(self.scan().returncode, 1)

    def test_a_scanner_that_cannot_run_is_closed_not_a_pass(self):
        os.unlink(os.path.join(self.bin, 'scanner'))
        self.commit('feat(app): clean')
        run = self.scan()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('failed closed', run.stdout)


class Schema(unittest.TestCase):
    def test_the_keys_are_optional_strings_the_blank_profile_leaves_empty_but_the_kinds(self):
        import profile
        for key in KEYS:
            self.assertIsInstance(profile.SCHEMA['checks'][key], profile.Opt, key)
            want = profile.DEFAULT_LABEL_KINDS if key == 'label_kinds' else ''
            self.assertEqual(profile.SCHEMA['checks'][key].default, want, key)


if __name__ == '__main__':
    unittest.main()
