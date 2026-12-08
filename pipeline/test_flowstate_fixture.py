"""FlowState's profile fixture against the scripts its values were copied from (job 5 of the project-profile plan).

The fixture validates (`profile.py check --file`) and its sha256 is pinned. Every value in it is the literal of a
pipeline, signer or runner script, output filters, advisory messages and prompt texts included, or sits on a short
list of structural values, each with its reason. The grep patterns the scripts cut output with are held as Python
regexes that select the same lines (proved against the real grep). The loader's schema is the frozen key list.
The scripts are read as text: nothing here runs one, reaches GitHub, opens a home or reads a key.
"""
import hashlib
import os
import re
import subprocess
import sys
import tomllib
import unittest

import profile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOADER = os.path.join(HERE, 'profile.py')
FIXTURE = os.path.join(HERE, 'testdata', 'flowstate-profile.toml')
NEW_FILES = ('pipeline/testdata/flowstate-profile.toml', 'pipeline/test_flowstate_fixture.py')
SHA256 = '6c852e1ec632794ccf1773ab95fb28ba9d3f474553e6ebbe1d0b551bbc08adf1'  # the fixture's sha256, pinned at this landing
COLOUR = r"sed 's/\x1b\[[0-9;]*m//g'"
REAL_FAILURE = r'\[FAIL\]|^--- FAIL|^FAIL\b|panic:|\.go:[0-9]+:[0-9]+: |^make: \*\*\*|DATA RACE'
INFRASTRUCTURE = ('runner has received a shutdown signal|lost communication|exceeded the maximum execution time|'
                  'operation was canceled|TLS handshake timeout|connection reset|503 Service|Unable to resolve action')

# ---- values that are literals ----------------------------------------------------------------------

# (key, script or scripts, literal): the literal is in each script and the fixture holds exactly it.
EXACT = [
    ('repository.slug', 'pipeline/wait-merge.sh', 'baphled/FlowState'),
    ('evidence.root', 'pipeline/record_reads.py', '~/Dropbox'),
    ('evidence.ref_pattern', 'runner/common.py', r'dropbox:/FlowState/.*\.json$'),
    ('evidence.plan_validator', 'signers/plan_approval.py', 'validate_plan.py'),
    ('evidence.plan_index', 'signers/plan_approval.py', 'PLAN-INDEX.md'),
    ('evidence.packets_heading', 'signers/plan_approval.py', '## 9. '),
    ('evidence.release_sets', 'pipeline/release_gate.sh', 'RELEASE-SETS.json'),
    ('evidence.pack_manifest', 'pipeline/record_reads.py', 'SHA256SUMS.txt'),
    ('evidence.pack_exempt[0]', 'pipeline/record_reads.py', '.paper'),
    ('evidence.required_reads[0]', 'pipeline/record_reads.py', '/FlowState/Dev/00-AGENT-READ-FIRST.md'),
    ('evidence.required_reads[1]', 'pipeline/record_reads.py', '/FlowState/Dev/AGENTS.md'),
    ('evidence.required_reads[2]', 'pipeline/record_reads.py',
     '/FlowState/Dev/governance/OWNER-DECISIONS-AND-OPEN-QUESTIONS.md'),
    ('evidence.required_reads[3]', 'pipeline/record_reads.py', '/FlowState/Metadata/ACTIVE.json'),
    ('evidence.repair_hint', 'pipeline/record_reads.py',
     'repair the pack under /FlowState/Dev/governance/CHANGE-LEDGER.md (backup, ledger row, validate, reseal, update ACTIVE)'),
    ('evidence.read_source', 'pipeline/record_reads.py', 'local-sync:dropbox-desktop'),
    ('records.project_metadata_type', ('pipeline/ship.sh', 'pipeline/build_record.py'), 'flowstate-project-metadata-v1'),
    ('records.agent_review_type', 'signers/attest.py', 'flowstate-agent-review-v1'),
    ('records.review_execution_type', 'signers/attest.py', 'flowstate-review-execution-v1'),
    ('records.plan_approval_type', 'signers/plan_approval.py', 'flowstate-plan-approval-v1'),
    ('records.activation_type', 'signers/plan_approval.py', 'flowstate-activation-v1'),
    ('records.delivery_type', ('pipeline/record_delivery.py', 'pipeline/release_gate.py'), 'flowstate-packet-delivery-v1'),
    ('records.admission_file', ('pipeline/ship.sh', 'pipeline/build_record.py'), 'admission.json'),
    ('records.packet_file', ('pipeline/build_record.py', 'pipeline/record_delivery.py'), 'packet.json'),
    ('records.plan_approval_file', ('signers/plan_approval.py', 'pipeline/build_record.py'), 'plan-approval.json'),
    ('records.delivery_file', ('pipeline/record_delivery.py', 'pipeline/release_gate.py'), 'delivery.json'),
    ('checks.required[0]', 'pipeline/wait-merge.sh', 'Lint & Format'),
    ('checks.required[1]', 'pipeline/wait-merge.sh', 'Test (ubuntu-latest)'),
    ('checks.required[2]', 'pipeline/wait-merge.sh', 'Build'),
    ('checks.admission_result', 'pipeline/wait-merge.sh', 'Merge Admission Result'),
    ('checks.red_job_prefix', 'pipeline/next_red.sh', 'Test ('),
    ('checks.repair_env', ('pipeline/ship.sh', 'pipeline/next_red.sh'), 'FLOWSTATE_REPAIR_NEXT'),
    ('checks.repair_note', 'pipeline/ship.sh', 'next-red-repair.txt'),
    ('services.publisher', 'pipeline/wait-merge.sh', 'flowstate-admission.service'),
    ('review.default_agent', 'pipeline/open-pr.sh', 'QA-Engineer'),
    ('review.plan_reviewers[0]', 'signers/plan_approval.py', 'plan-reviewer'),
    ('review.plan_reviewers[1]', 'signers/plan_approval.py', 'QA-Engineer'),
    ('review.review_model', 'pipeline/open-pr.sh', 'router/review'),
    ('review.agent_model', 'pipeline/pi-review.sh', 'flowstate/smart'),
    ('review.rebase_agent', 'pipeline/rebase-confirm.sh', 'QA-Engineer'),
    ('source.modules[0]', 'signers/plan_approval.py', 'scripts/reconcile_records.py'),
    ('source.modules[1]', 'signers/plan_approval.py', 'scripts/review_signature.py'),
    ('docs.citation', 'pipeline/docs_precheck.py', r'`((?:[\w./-]+/)?[\w-]+\.go):(\d+)(?:-(\d+))?`'),
    ('docs.pr_number', 'pipeline/docs_precheck.py', r'(?:Merged in|built in|Built \(|in) #(\d+)'),
    ('app.name', 'app_manifest_flow.py', 'FlowState Merge Admission'),
    ('app.url', 'app_manifest_flow.py', 'https://github.com/baphled/FlowState'),
    ('app.record_type', 'app_manifest_flow.py', 'flowstate-trusted-issuer-app-v1'),
]

# (key, value, how it was derived, sightings): each sighting's literal is in its script; the fixture holds value.
DERIVED = [
    ('name', 'FlowState', 'the project as the review prompts name it',
     [('pipeline/open-pr.sh', 'Exact-head review of FlowState PR'), ('signers/attest.py', '"FlowState", "Metadata", "attempts"')]),
    ('repository.integration_branch', 'next', "the branch of 'fetch -q origin next', '--base next' and every origin/next ref",
     [('pipeline/ship.sh', 'git fetch -q origin next'), ('pipeline/open-pr.sh', 'gh pr create --base next'),
      ('pipeline/release_gate.py', 'default="origin/next"')]),
    ('repository.release_branch', 'main', "the branch of 'fetch -q origin next main' and origin/main",
     [('pipeline/release_gate.sh', 'fetch -q origin next main'), ('pipeline/release_gate.py', 'default="origin/main"')]),
    ('repository.release_worktree', '~/Projects/FlowState.git/main',
     'ROOT=$HOME/Projects/FlowState.git and MAIN_WT=$ROOT/main; $HOME is written ~',
     [('pipeline/release_gate.sh', 'ROOT=$HOME/Projects/FlowState.git'), ('pipeline/release_gate.sh', 'MAIN_WT=$ROOT/main')]),
    ('repository.remote', 'origin', "the remote of 'fetch -q origin next' and of every origin/… ref",
     [('pipeline/ship.sh', 'git fetch -q origin next')]),
    ('evidence.tree', 'FlowState', "the project's folder under the Dropbox root",
     [('signers/attest.py', '"FlowState", "Metadata", "attempts"'), ('pipeline/ship.sh', 'Dropbox/FlowState/Metadata/attempts/$slug')]),
    ('evidence.attempts', 'Metadata/attempts', 'under tree: one folder per delivery',
     [('signers/attest.py', '"Metadata", "attempts"'), ('pipeline/ship.sh', 'Dropbox/FlowState/Metadata/attempts/$slug')]),
    ('evidence.ref_prefix', 'dropbox:/FlowState',
     'the scheme and the tree of every reference: ref_prefix + "/" + attempts + "/$slug/" + admission_file is ship.sh\'s REF',
     [('pipeline/ship.sh', 'REF="dropbox:/FlowState/Metadata/attempts/$slug/admission.json"'),
      ('signers/plan_approval.py', '"dropbox:/FlowState/Metadata/attempts/" + relative')]),
    ('evidence.plans', 'Knowledge/Plans', 'under tree: the plans folder',
     [('signers/plan_approval.py', '~/Dropbox/FlowState/Knowledge/Plans'), ('pipeline/release_gate.sh', 'Knowledge/Plans/RELEASE-SETS.json')]),
    ('evidence.pack', 'Dev', "the sealed pack's folder under tree",
     [('pipeline/record_reads.py', "dev = base + '/Dev'"), ('pipeline/record_reads.py', '/FlowState/Dev/00-AGENT-READ-FIRST.md')]),
    ('evidence.active', 'Metadata/ACTIVE.json', 'under tree: the seal of the pack',
     [('pipeline/record_reads.py', "'/FlowState/Metadata/ACTIVE.json'"), ('pipeline/record_reads.py', "base + '/Metadata/ACTIVE.json'")]),
    ('records.agent_review_file', 'agent-review-{head}.json', "attest.sh's agent-review-$H.json; $H is the reviewed commit, {head}",
     [('pipeline/attest.sh', 'agent-review-$H.json')]),
    ('records.review_execution_file', 'review-execution-{head}.json', "attest.sh's review-execution-$H.json; $H is {head}",
     [('pipeline/attest.sh', 'review-execution-$H.json')]),
    ('records.review_trailer', 'Agent-Review', "the trailer's key; attest.sh writes 'Agent-Review: <reference>'",
     [('pipeline/attest.sh', '^Agent-Review:'), ('pipeline/attest.sh', 'Agent-Review: %s')]),
    ('checks.admission_context', 'flowstate/merge-admission', 'the status context wait-merge.sh polls and admit.py publishes',
     [('pipeline/wait-merge.sh', 'flowstate/merge-admission'), ('runner/admit.py', 'STATUS_CONTEXT = "flowstate/merge-admission"')]),
    ('checks.workflow', '.github/workflows/ci-next.yml',
     "next_red.sh reads the branch's runs from it; ship.sh reads the scanner's version from it",
     [('pipeline/next_red.sh', '".github/workflows/ci-next.yml"'), ('pipeline/ship.sh', '.github/workflows/ci-next.yml')]),
    ('checks.real_failure', REAL_FAILURE, "wait-merge.sh's grep -aE pattern, which is also a Python regex",
     [('pipeline/wait-merge.sh', REAL_FAILURE)]),
    ('checks.infrastructure', '(?i)' + INFRASTRUCTURE,
     "wait-merge.sh's grep -aiE pattern, with grep's -i as a Python flag before it",
     [('pipeline/wait-merge.sh', INFRASTRUCTURE)]),
    ('commands.records_env', 'FLOWSTATE_ADMISSION_RECORDS', 'the variable ship.sh sets to the records file for the push',
     [('pipeline/ship.sh', 'FLOWSTATE_ADMISSION_RECORDS="$P/$slug-records.json"')]),
    ('paths.links', '~/.cache/flowstate-pipeline', 'the folder install.sh links the scripts into; $HOME is written ~',
     [('pipeline/open-pr.sh', 'P=~/.cache/flowstate-pipeline'), ('pipeline/install.sh', 'DEST=${PIPELINE_DIR:-$HOME/.cache/flowstate-pipeline}')]),
    ('paths.work', '~/.cache/flowstate-pipeline', "open-pr.sh's P, where it writes each PR's files; $HOME is written ~",
     [('pipeline/open-pr.sh', 'P=~/.cache/flowstate-pipeline'), ('pipeline/open-pr.sh', '> "$P/$K.sid"')]),
    ('paths.scratch', '~/.cache/flowstate-scratch', 'the mktemp folder of ship.sh and precheck.sh; $HOME is written ~',
     [('pipeline/ship.sh', '"$HOME/.cache/flowstate-scratch/ship.XXXXXX"'), ('pipeline/precheck.sh', '"$HOME/.cache/flowstate-scratch/precheck.XXXXXX"')]),
    ('paths.tools', '~/.cache/flowstate-pipeline', 'the folder whose bin/ holds the linter; $P in both scripts',
     [('pipeline/ship.sh', '"$P/bin/golangci-lint"'), ('pipeline/precheck.sh', '"$P/bin/golangci-lint"')]),
    ('review.review_timeout', 1500, 'seconds: open-pr.sh passes 1500, pi-review.sh defaults to it',
     [('pipeline/open-pr.sh', 'REVIEW_TIMEOUT=1500'), ('pipeline/pi-review.sh', '"${REVIEW_TIMEOUT:-1500}"')]),
    ('review.rebase_timeout', 900, 'seconds: rebase-confirm.sh passes 900',
     [('pipeline/rebase-confirm.sh', 'REVIEW_TIMEOUT=900')]),
    ('review.thinking', 'high', "pi-review.sh's --thinking level",
     [('pipeline/pi-review.sh', '--thinking high')]),
    ('review.bot_reviewer', 'copilot', "the bot reviewer's login, matched without case by copilot_comments.sh",
     [('pipeline/copilot_comments.sh', 'test(\\"copilot\\";\\"i\\")')]),
    ('docs.columns', 120, 'the longest documentation line docs_precheck.py admits',
     [('pipeline/docs_precheck.py', 'len(text) > 120')]),
    ('docs.base_name', 'origin/next', "how the base is named in docs_precheck.py's warning and open-pr.sh's scope line",
     [('pipeline/docs_precheck.py', 'is not on origin/next'), ('pipeline/open-pr.sh', '(origin/next)')]),
    ('app.install_text', 'install the App on baphled/FlowState</a> — choose “Only select repositories”, pick <b>FlowState</b>, click Install.',
     'two string literals of the callback page, joined; the page\'s markup is kept as the script holds it',
     [('app_manifest_flow.py', 'install the App on baphled/FlowState</a> —'),
      ('app_manifest_flow.py', 'choose “Only select repositories”, pick <b>FlowState</b>, click Install.')]),
]

# The grep patterns the scripts cut output with, the Python regex the fixture holds, and the lines both are tried on:
# (grep flags, pattern) per stage, in the order the script pipes them; the regex selects the same lines.
FILTERS = {
    'commit': ([('-a', r'lines,\|FAIL\|rror\|must be\|subject')], r'lines,|FAIL|rror|must be|subject',
               ['subject: feat: x', '12 lines,', 'ai-commit: FAIL (stub)', 'Error: nope', 'must be conventional',
                'made the commit', 'a|b', 'lines']),
    'docs': ([('-E', 'MD[0-9]+|Error|PASS')], 'MD[0-9]+|Error|PASS',
             ['docs/RULES.md:12 MD013 line-length', 'check-documentation: PASS', 'md013 lower case', 'Error: x',
              'passed', 'ok']),
    'lint': ([('-E', r'^[a-z].*\.go:[0-9]+|issues')], r'^[a-z].*\.go:[0-9]+|issues',
             ['pkg/a.go:12:3: nil dereference', '/abs/x.go:1:2: y', 'Pkg/b.go:1:2: y', '0 issues.', 'issues: 2',
              'pkg/x_go:1:2: y', 'pkg/c.go:1-2: z', 'go.go:7']),
    'findings': ([('-a', r'^New findings\|^NEW ')], r'^New findings|^NEW ',
                 ['New findings: 0', 'NEW findings: 1', '  NEW x', 'new findings: 2', 'NEW', 'foundings']),
    'push': ([('-avE', '^PASS|^OK|^ok'), ('-a', r'qualified\|rejected\|rror\|->\|FAIL')],
             r'^(?!(?:PASS|OK|ok)).*(?:qualified|rejected|rror|->|FAIL)',
             ['PASS pkg/a', 'ok pkg/b', 'OK pkg/c', 'PASS qualified', 'ok rejected', 'record qualified for admission',
              '! [remote rejected] feature/x -> feature/x (declined)', 'error: failed to push', 'FAIL\tpkg/d',
              ' To github.com:o/r.git', 'ok', 'everything fine']),
    'real_failure': ([('-aE', REAL_FAILURE)], REAL_FAILURE,
                     ['--- FAIL: TestX (0.00s)', 'FAIL', 'FAIL\tpkg', 'FAILED', 'WARNING FAIL', 'panic: runtime error',
                      'main.go:10:5: undefined: x', 'make: *** [Makefile:10: test] Error 1', 'DATA RACE', 'ok  \tpkg',
                      '[FAIL]', 'all ok']),
    'infrastructure': ([('-aiE', INFRASTRUCTURE)], '(?i)' + INFRASTRUCTURE,
                       ['Runner has received a shutdown signal', 'TLS Handshake Timeout', '503 service unavailable',
                        'connection reset by peer', 'lost communication with the server', 'all good', 'tls handshake']),
}

# ---- gates and commands -----------------------------------------------------------------------------

# the $FACTORY_* inputs and the shell expression each script holds them in
INPUTS = {
    'pipeline/ship.sh': {'FACTORY_BASE_SHA': '$BASE', 'FACTORY_MSG': '$msg', 'FACTORY_RECORD': '$A/admission.json',
                         'FACTORY_TOOLS': '$P', 'FACTORY_REPORT': '$sec_out', 'FACTORY_BRANCH': '$branch',
                         'FACTORY_SLUG': '$slug'},
    'pipeline/precheck.sh': {'FACTORY_BASE_SHA': '$base', 'FACTORY_TOOLS': '$P', 'FACTORY_REPORT': '$scratch/sec'},
    'pipeline/wait-merge.sh': {'FACTORY_PR': '$pr'},
    'pipeline/release_gate.sh': {'FACTORY_RELEASE_WORKTREE': '$MAIN_WT'},
}
GO_TOOLCHAIN = "GOTOOLCHAIN=go$(sed -n 's/^go //p' go.mod)"
LINT_SHIP = GO_TOOLCHAIN + ' "$P/bin/golangci-lint" run --new-from-rev="$BASE" ./...'
LINT_PRECHECK = 'run lint env ' + GO_TOOLCHAIN + ' "$P/bin/golangci-lint" run ./...'
LINT_CONTRACT_BODY = ('c=$(mktemp -d) && python3 -B scripts/base_checkers.py config --base "$0" --dest "$c/g.yml" && '
                      'GOTOOLCHAIN=go$(sed -n "s/^go //p" go.mod) "$1" run --config "$c/g.yml" --new-from-rev="$0" '
                      '--whole-files; r=$?; rm -rf "$c"; exit $r')
LINT_CONTRACT = "run lint-contract bash -c '%s' \"$base\" \"$P/bin/golangci-lint\"" % LINT_CONTRACT_BODY
SECURITY_ARGV = ['python3', '-B', 'scripts/security_gate.py', '--base', '$FACTORY_BASE_SHA', '--output', '$FACTORY_REPORT']
VULN_VERSION = '''vuln=$(sed -n "s/^ *GOVULNCHECK_VERSION: *//p" %s | head -1 | tr -d "\\"'")'''
GOVULNCHECK = 'go run "golang.org/x/vuln/cmd/govulncheck@${vuln:-latest}" ./...'
RELEASE_ARGV = ['python3', '-B', '-m', 'scripts.release_cli', '--worktree', '$FACTORY_RELEASE_WORKTREE']
RELEASE_FUNCTION = 'release() { (cd "$TOOL" && python3 -B -m scripts.release_cli --worktree "$MAIN_WT" "$@"); }'

# Each gate: name, phase and blocking are declared; the rest is traced. line (and more) are in the script; argv is
# the line with its $FACTORY_* inputs put back as the script's shell expressions; pipe is how the script cuts the
# output; filter names a FILTERS entry; the messages are the script's own lines ($src and $sec_rc are the exit status).
GATES = [
    dict(i=0, script='pipeline/ship.sh', name='test-contract', phase='pre-commit', blocking=True,
         line='python3 -B scripts/check_test_contract.py --base "$BASE" --worktree',
         argv=['python3', '-B', 'scripts/check_test_contract.py', '--base', '$FACTORY_BASE_SHA', '--worktree'],
         pipe='| tail -1'),
    dict(i=1, script='pipeline/ship.sh', name='code-contract', phase='pre-push', blocking=True,
         line='make check-code-contract BASE_SHA="$BASE"', argv=['make', 'check-code-contract', 'BASE_SHA=$FACTORY_BASE_SHA'],
         pipe='| tail -9'),
    dict(i=2, script='pipeline/ship.sh', name='dependencies', phase='pre-push', blocking=True, posix=False,
         line='[[ -d node_modules ]] || npm ci --no-audit --no-fund',
         argv=['bash', '-c', '[[ -d node_modules ]] || npm ci --no-audit --no-fund'], pipe='>/dev/null 2>&1'),
    dict(i=3, script='pipeline/ship.sh', name='docs-report', phase='pre-push', blocking=False,
         line='make check-documentation BASE_SHA="$BASE"', argv=['make', 'check-documentation', 'BASE_SHA=$FACTORY_BASE_SHA'],
         pipe='| grep -E "MD[0-9]+|Error|PASS" | tail -6', filter='docs'),
    dict(i=4, script='pipeline/ship.sh', name='docs', phase='pre-push', blocking=True,
         line='make check-documentation BASE_SHA="$BASE"', argv=['make', 'check-documentation', 'BASE_SHA=$FACTORY_BASE_SHA'],
         pipe='>/dev/null 2>&1'),
    dict(i=5, script='pipeline/ship.sh', name='lint', phase='pre-push', blocking=True,
         line=LINT_SHIP,
         argv=['bash', '-c', GO_TOOLCHAIN + ' "$0" run --new-from-rev="$1" ./...',
               '$FACTORY_TOOLS/bin/golangci-lint', '$FACTORY_BASE_SHA'],
         pipe='2>&1 | ' + COLOUR + ' | grep -E "^[a-z].*\\.go:[0-9]+|issues" | head -12', filter='lint', colour=True),
    dict(i=6, script='pipeline/ship.sh', name='security', phase='pre-push', blocking=False, timeout=480,
         line='timeout 480 python3 -B scripts/security_gate.py --base "$BASE" --output "$sec_out"',
         argv=SECURITY_ARGV,
         more=('> "$P/$slug-gosec.txt" 2>&1; src=$?',
               'if [[ $src -eq 124 || $src -eq 137 ]]; then echo "gosec scan timed out after 8 minutes (advisory; '
               'reported, CI still scans)"; elif [[ $src -ne 0 ]]; then echo "gosec scan error (exit $src; advisory, '
               'reported below)"; fi'),
         pipe='grep -a "^New findings\\|^NEW " "$P/$slug-gosec.txt" | head -5 || true', filter='findings',
         log='$slug-gosec.txt', on_timeout='gosec scan timed out after 8 minutes (advisory; reported, CI still scans)',
         on_error='gosec scan error (exit $src; advisory, reported below)', exit_var='$src'),
    dict(i=7, script='pipeline/ship.sh', name='govulncheck', phase='pre-push', blocking=False,
         line=GOVULNCHECK + ' || echo "govulncheck failed (reported; CI enforces it)" >&2',
         argv=['bash', '-c', VULN_VERSION % '"$0"' + '; ' + GOVULNCHECK, '.github/workflows/ci-next.yml'],
         more=(VULN_VERSION % '.github/workflows/ci-next.yml',
               'if git diff --name-only "$BASE" HEAD | grep -qxE "go\\.(mod|sum)"; then'),
         when=r'go\.(mod|sum)', on_error='govulncheck failed (reported; CI enforces it)'),
    dict(i=8, script='pipeline/precheck.sh', name='security', traced='== security', phase='precheck', blocking=False,
         timeout=480, line='timeout 480 python3 -B scripts/security_gate.py --base "$base" --output "$scratch/sec"',
         argv=SECURITY_ARGV,
         more=('> "$scratch/sec.out" 2>&1; sec_rc=$?',
               'if [[ $sec_rc -eq 124 || $sec_rc -eq 137 ]]; then echo "== security: scan timed out after 8 minutes '
               '(advisory)"; elif [[ $sec_rc -ne 0 ]]; then echo "== security: scan error exit $sec_rc (advisory)"; '
               'tail -3 "$scratch/sec.out"; else grep -a "^New findings\\|^NEW " "$scratch/sec.out" | head -5; fi'),
         pipe='grep -a "^New findings\\|^NEW " "$scratch/sec.out" | head -5', filter='findings',
         on_timeout='== security: scan timed out after 8 minutes (advisory)',
         on_error='== security: scan error exit $sec_rc (advisory)', exit_var='$sec_rc'),
    dict(i=9, script='pipeline/precheck.sh', name='code-contract', traced='run code-contract ', phase='precheck',
         blocking=True, line='run code-contract make -s check-code-contract BASE_SHA="$base"',
         argv=['make', '-s', 'check-code-contract', 'BASE_SHA=$FACTORY_BASE_SHA'], pipe='"$@" 2>&1 | tail -4'),
    dict(i=10, script='pipeline/precheck.sh', name='test-contract', traced='run test-contract ', phase='precheck',
         blocking=True, line='run test-contract make -s check-test-contract BASE_SHA="$base"',
         argv=['make', '-s', 'check-test-contract', 'BASE_SHA=$FACTORY_BASE_SHA'], pipe='"$@" 2>&1 | tail -4'),
    dict(i=11, script='pipeline/precheck.sh', name='lint', traced='run lint ', phase='precheck', blocking=True,
         line=LINT_PRECHECK, argv=['bash', '-c', GO_TOOLCHAIN + ' "$0" run ./...', '$FACTORY_TOOLS/bin/golangci-lint'],
         pipe='"$@" 2>&1 | tail -4'),
    dict(i=12, script='pipeline/precheck.sh', name='lint-contract', traced='run lint-contract ', phase='precheck',
         blocking=True, posix=False, line=LINT_CONTRACT,
         argv=['bash', '-c', LINT_CONTRACT_BODY, '$FACTORY_BASE_SHA', '$FACTORY_TOOLS/bin/golangci-lint'],
         pipe='"$@" 2>&1 | tail -4'),
]

COMMANDS = [
    dict(key='commands.free_disk', script='pipeline/ship.sh', line='go clean -cache', argv=['go', 'clean', '-cache']),
    dict(key='commands.commit', script='pipeline/ship.sh', line='make ai-commit FILE="$msg" RECORD="$A/admission.json"',
         argv=['make', 'ai-commit', 'FILE=$FACTORY_MSG', 'RECORD=$FACTORY_RECORD'],
         pipe=r'2>&1 | grep -a "lines,\|FAIL\|rror\|must be\|subject" | tail -4 || true', filter='commit'),
    dict(key='commands.push', script='pipeline/ship.sh',
         line='push_rc=0; PATH=$VENV/bin:$PATH FLOWSTATE_ADMISSION_RECORDS="$P/$slug-records.json" git push -f -u '
              'origin "$branch" > "$push_log" 2>&1 || push_rc=$?',
         argv=['git', 'push', '-f', '-u', 'origin', '$FACTORY_BRANCH'],
         pipe=r'grep -avE "^PASS|^OK|^ok" "$push_log" | grep -a "qualified\|rejected\|rror\|->\|FAIL" | tail -6 || true',
         filter='push'),
    dict(key='commands.merge', script='pipeline/wait-merge.sh', line='bash scripts/merge_pr.sh --pr "$pr" --base next',
         argv=['bash', 'scripts/merge_pr.sh', '--pr', '$FACTORY_PR', '--base', 'next'], pipe='2>&1 | tail -1'),
    dict(key='commands.release', script='pipeline/release_gate.sh',
         line='python3 -B -m scripts.release_cli --worktree "$MAIN_WT"', argv=RELEASE_ARGV,
         pipe='tail -8 "$LOG/release.log"', log='release.log',
         more=('release > "$LOG/release.log" 2>&1; rc=$?', RELEASE_FUNCTION)),
    dict(key='commands.release_dry_run', script='pipeline/release_gate.sh',
         line='release --dry-run > "$LOG/dry-run.log" 2>&1; rc=$?', argv=RELEASE_ARGV + ['--dry-run'], dry_run=True,
         pipe='tail -5 "$LOG/dry-run.log"', log='dry-run.log', more=(RELEASE_FUNCTION,)),
]

# (key, script, the brace placeholders put back as the shell variables the script expands): the text, so
# substituted, is in the script as bash reads it (a heredoc's and a double quote's escapes undone).
TEXTS = [
    ('review.intro', 'pipeline/open-pr.sh', {'name': 'FlowState', 'pr': '$N', 'title': '$TITLE', 'budget': '$BUDGET'}),
    ('review.bot_intro', 'pipeline/open-pr.sh', {}),
    ('review.rules', 'pipeline/open-pr.sh', {}),
    ('review.bar', 'pipeline/open-pr.sh', {}),
    ('review.hunt', 'pipeline/open-pr.sh', {}),
    ('review.report', 'pipeline/open-pr.sh', {}),
    ('review.rebase', 'pipeline/rebase-confirm.sh',
     {'pr': '$PR', 'old_head': '$OLD', 'old_base': '$OB', 'base': '$B', 'head': '$H', 'worktree': '$WT',
      'old_patch_id': '$OLDPID', 'new_patch_id': '$NEWPID', 'test_command': '$TESTCMD'}),
]

# Values that are not a script's literal, each with its reason; a gate's name, phase and blocking are added below.
STRUCTURAL = {
    'schema': ('factory-profile-v1', "the loader's tag"),
    'paths.keys': ('', "the keys move to <home>/keys (plan section 3); the key paths in the scripts are the tool's, "
                       'not the project\'s'),
    'commands.push_env': ({}, 'records_env names the records file, which the tool sets; the hooks need no other variable'),
    'source.worktree': ('/home/baphled/Projects/FlowState.git/.factory/trusted-src',
                        "the home's trusted-src (<project>/.factory/trusted-src), the checkout runner/common.py moves to "
                        "the project's latest origin/next before the signer imports from it; the loader finds the home, so "
                        'no script holds the path as a literal (the hand-set worktree it named was retired)'),
}
for _row in GATES:
    STRUCTURAL['gates[%d].phase' % _row['i']] = (_row['phase'], 'which script runs it, and when: ' + _row['script'])
    STRUCTURAL['gates[%d].blocking' % _row['i']] = (_row['blocking'], 'advisory where the script reports and goes on, '
                                                     'blocking where a failure stops it')
    if 'traced' not in _row:
        STRUCTURAL['gates[%d].name' % _row['i']] = (_row['name'], 'a label: %s prints no name for this gate'
                                                     % os.path.basename(_row['script']))

# The schema, frozen at this landing: every key profile.SCHEMA holds, as dotted paths (a list is one item, []).
FROZEN = [
    'app.install_text', 'app.name', 'app.record_type', 'app.url', 'checks.admission_context', 'checks.admission_result',
    'checks.infrastructure', 'checks.real_failure', 'checks.red_job_prefix', 'checks.repair_env', 'checks.repair_note',
    'checks.required[]', 'checks.workflow', 'commands.commit.argv[]', 'commands.commit.filter', 'commands.commit.log',
    'commands.commit.on_error', 'commands.commit.on_timeout', 'commands.commit.output', 'commands.commit.strip_colour',
    'commands.free_disk.argv[]', 'commands.free_disk.filter', 'commands.free_disk.log', 'commands.free_disk.on_error',
    'commands.free_disk.on_timeout', 'commands.free_disk.output', 'commands.free_disk.strip_colour',
    'commands.merge.argv[]', 'commands.merge.filter', 'commands.merge.log', 'commands.merge.on_error',
    'commands.merge.on_timeout', 'commands.merge.output', 'commands.merge.strip_colour', 'commands.push.argv[]',
    'commands.push.filter', 'commands.push.log', 'commands.push.on_error', 'commands.push.on_timeout',
    'commands.push.output', 'commands.push.strip_colour', 'commands.push_env', 'commands.records_env',
    'commands.release.argv[]', 'commands.release.filter', 'commands.release.log', 'commands.release.on_error',
    'commands.release.on_timeout', 'commands.release.output', 'commands.release.strip_colour',
    'commands.release_dry_run.argv[]', 'commands.release_dry_run.filter', 'commands.release_dry_run.log',
    'commands.release_dry_run.on_error', 'commands.release_dry_run.on_timeout', 'commands.release_dry_run.output',
    'commands.release_dry_run.strip_colour', 'docs.base_name', 'docs.citation', 'docs.columns', 'docs.pr_number',
    'evidence.active', 'evidence.attempts', 'evidence.pack', 'evidence.pack_exempt[]', 'evidence.pack_manifest',
    'evidence.packets_heading', 'evidence.plan_index', 'evidence.plan_validator', 'evidence.plans',
    'evidence.read_source', 'evidence.ref_pattern', 'evidence.ref_prefix', 'evidence.release_sets',
    'evidence.repair_hint', 'evidence.required_reads[]', 'evidence.root', 'evidence.tree', 'gates[].argv[]',
    'gates[].blocking', 'gates[].env', 'gates[].filter', 'gates[].log', 'gates[].name', 'gates[].on_error',
    'gates[].on_timeout', 'gates[].output', 'gates[].phase', 'gates[].strip_colour', 'gates[].timeout',
    'gates[].when_paths[]', 'name', 'paths.keys', 'paths.links', 'paths.scratch', 'paths.tools', 'paths.work',
    'records.activation_type', 'records.admission_file', 'records.agent_review_file', 'records.agent_review_type',
    'records.delivery_file', 'records.delivery_type', 'records.packet_file', 'records.plan_approval_file',
    'records.plan_approval_type', 'records.project_metadata_type', 'records.review_execution_file',
    'records.review_execution_type', 'records.review_trailer', 'repository.integration_branch',
    'repository.release_branch', 'repository.release_worktree', 'repository.remote', 'repository.slug',
    'review.agent_model', 'review.bar', 'review.bot_intro', 'review.bot_reviewer', 'review.default_agent', 'review.hunt',
    'review.intro', 'review.plan_reviewers[]', 'review.rebase', 'review.rebase_agent', 'review.rebase_timeout',
    'review.report', 'review.review_model', 'review.review_timeout', 'review.rules', 'review.thinking', 'schema',
    'services.publisher', 'source.modules[]', 'source.worktree',
]


def fixture_bytes():
    with open(FIXTURE, 'rb') as handle:
        return handle.read()


def fixture_text():
    return fixture_bytes().decode('utf-8')


SCRIPTS = {}


def script(name):
    if name not in SCRIPTS:
        with open(os.path.join(ROOT, name), encoding='utf-8') as handle:
            SCRIPTS[name] = handle.read()
    return SCRIPTS[name]


def unescape(text):
    """What bash does to \\" \\$ \\` \\\\ inside double quotes and in an unquoted heredoc."""
    return re.sub(r'\\(["$`\\])', r'\1', text)


def unquote(text):
    return text.replace('"', '').replace("'", '')


def get(node, dotted):
    """node['a'][0]['b'] for 'a[0].b'."""
    for token in re.findall(r'[^.\[\]]+|\[\d+\]', dotted):
        node = node[int(token[1:-1])] if token.startswith('[') else node[token]
    return node


def leaves(node, prefix=''):
    """Every dotted path to a scalar, a list of scalars or an empty table."""
    if isinstance(node, dict) and node:
        return [key for name, item in node.items()
                for key in leaves(item, '%s.%s' % (prefix, name) if prefix else name)]
    if isinstance(node, list) and node and isinstance(node[0], dict):
        return [key for i, item in enumerate(node) for key in leaves(item, '%s[%d]' % (prefix, i))]
    if isinstance(node, list):
        return ['%s[%d]' % (prefix, i) for i in range(len(node))]
    return [prefix]


def expand(token, name):
    return re.sub(r'\$FACTORY_[A-Z_]+', lambda m: INPUTS[name][m.group(0)[1:]], token)


def cut(pipe):
    """The output field for the way a script cuts a command's output."""
    if '>/dev/null 2>&1' in pipe:
        return 'quiet'
    found = re.search(r'\b(tail|head) -(\d+)', pipe)
    return '%s:%s' % (found.group(1), found.group(2)) if found else 'full'


def grep_lines(flags, pattern, lines):
    argv = ['grep'] + ['-' + letter for letter in flags[1:]] + [pattern]
    return subprocess.run(argv, input='\n'.join(lines) + '\n', capture_output=True, text=True, check=False).stdout.splitlines()


def schema_keys(spec, prefix=''):
    """profile.SCHEMA flattened: an optional key by its spec, a list as one item [], a command table by its fields."""
    if isinstance(spec, profile.Opt):
        return schema_keys(spec.spec, prefix)
    if isinstance(spec, profile.List):
        return schema_keys(spec.item, prefix + '[]')
    if isinstance(spec, profile.MayBeEmpty):
        return schema_keys(spec.spec, prefix)
    if isinstance(spec, str):
        return [prefix]
    return [key for name, item in spec.items()
            for key in schema_keys(item, '%s.%s' % (prefix, name) if prefix else name)]


class FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = tomllib.loads(fixture_text())

    def covered(self):
        """Every path a row or a structural entry accounts for; a value is traced once."""
        traced = [row[0] for row in EXACT] + [row[0] for row in DERIVED] + [row[0] for row in TEXTS]
        self.assertEqual(len(traced), len(set(traced)))
        keys = traced
        keys += [key for row in GATES for key in leaves(self.raw['gates'][row['i']], 'gates[%d]' % row['i'])]
        keys += [key for row in COMMANDS for key in leaves(get(self.raw, row['key']), row['key'])]
        return set(keys) | set(STRUCTURAL)

    def test_the_fixture_passes_check_file_and_its_sha256_is_pinned(self):
        result = subprocess.run([sys.executable, '-I', LOADER, 'check', '--file', FIXTURE], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        self.assertIn('valid factory-profile-v1 profile, sha256 %s' % SHA256, result.stdout)
        self.assertEqual(hashlib.sha256(fixture_bytes()).hexdigest(), SHA256)
        self.assertEqual((self.raw['schema'], self.raw['name']), ('factory-profile-v1', 'FlowState'))

    def test_the_schema_key_list_is_frozen(self):
        self.assertEqual(sorted(schema_keys(profile.SCHEMA)), FROZEN)

    def test_every_literal_value_is_in_its_script(self):
        for key, scripts, literal in EXACT:
            for name in (scripts,) if isinstance(scripts, str) else scripts:
                with self.subTest(key=key, script=name):
                    self.assertIn(literal, script(name))
            self.assertEqual(get(self.raw, key), literal, key)

    def test_every_derived_value_is_its_script_literals(self):
        for key, value, note, sightings in DERIVED:
            for name, literal in sightings:
                with self.subTest(key=key, script=name, note=note):
                    self.assertIn(literal, script(name))
            self.assertEqual(get(self.raw, key), value, key)

    def test_the_parts_fit_as_the_scripts_join_them(self):
        ev, repo, rec, checks = self.raw['evidence'], self.raw['repository'], self.raw['records'], self.raw['checks']
        ref = '%s/%s/$slug/%s' % (ev['ref_prefix'], ev['attempts'], rec['admission_file'])
        self.assertEqual(ref, 'dropbox:/FlowState/Metadata/attempts/$slug/admission.json')
        self.assertIn(ref, script('pipeline/ship.sh'))
        self.assertIn('%s/%s/"' % (ev['ref_prefix'], ev['attempts']), script('signers/plan_approval.py'))
        self.assertEqual('%s/%s/%s' % (ev['root'], ev['tree'], ev['plans']), '~/Dropbox/FlowState/Knowledge/Plans')
        self.assertEqual(ev['plans'] + '/' + ev['release_sets'], 'Knowledge/Plans/RELEASE-SETS.json')
        self.assertEqual('/' + ev['tree'] + '/' + ev['active'], '/FlowState/Metadata/ACTIVE.json')
        self.assertTrue(all(read.startswith('/' + ev['tree'] + '/' + ev['pack'] + '/') or read.endswith(ev['active'])
                            for read in ev['required_reads']))
        self.assertIn('/%s/%s/governance/CHANGE-LEDGER.md' % (ev['tree'], ev['pack']), ev['repair_hint'])
        self.assertEqual(repo['release_worktree'], '~/Projects/FlowState.git/main')
        self.assertEqual([gate for gate in self.raw['gates'] if gate['phase'] == 'pre-commit'],
                         [self.raw['gates'][0]])
        self.assertEqual(checks['infrastructure'], '(?i)' + INFRASTRUCTURE)
        self.assertEqual(checks['real_failure'], REAL_FAILURE)

    def test_each_gate_is_its_script_line_with_its_cut_and_its_messages(self):
        for row in GATES:
            gate = self.raw['gates'][row['i']]
            with self.subTest(gate=row['i'], name=row['name'], script=row['script']):
                self.check_row(row, gate, 'gates[%d]' % row['i'])

    def test_each_command_is_its_script_line_with_its_cut(self):
        for row in COMMANDS:
            with self.subTest(command=row['key']):
                self.check_row(row, get(self.raw, row['key']), row['key'])

    def check_row(self, row, held, where):
        text = script(row['script'])
        lines = '\n'.join((row['line'],) + row.get('more', ()))
        self.assertIn(row['line'], text)
        for more in row.get('more', ()):
            self.assertIn(more, text)
        self.check_argv(row, held['argv'], lines)
        for key in held:
            with self.subTest(field='%s.%s' % (where, key)):
                self.check_field(row, held, key, text, lines)

    def check_argv(self, row, argv, lines):
        self.assertEqual(argv, row['argv'])
        name = row['script']
        if argv[:2] == ['bash', '-c']:
            body, args = argv[2], [expand(arg, name) for arg in argv[3:]]
            if row.get('posix', True):  # the script's line is the command itself; $0, $1... are its arguments
                rendered = re.sub(r'\$(\d)', lambda m: args[int(m.group(1))] if int(m.group(1)) < len(args) else m.group(0), body)
                for statement in rendered.split('; '):
                    self.assertIn(unquote(statement), unquote(lines))
            else:  # the script's line already holds the body, quoted, with the arguments after it
                self.assertIn(unquote(body), unquote(lines))
                for arg in args:
                    self.assertIn(unquote(arg), unquote(lines))
        elif row.get('dry_run'):  # the function's command, then the flag
            self.assertIn(unquote(' '.join(expand(token, name) for token in argv[:-1])), unquote(row['more'][0]))
            self.assertEqual(argv[-1], '--dry-run')
            self.assertIn('release --dry-run', lines)
        else:
            self.assertIn(unquote(' '.join(expand(token, name) for token in argv)), unquote(lines))

    def check_field(self, row, held, key, text, lines):
        value = held[key]
        if key == 'name':
            self.assertEqual(value, row['name'])
            if 'traced' in row:
                self.assertIn(row['traced'], text)
        elif key == 'argv':
            return  # check_argv
        elif key in ('phase', 'blocking'):
            self.assertEqual(value, row[key])
        elif key == 'output':
            self.assertIn(row['pipe'], text)
            self.assertEqual(value, cut(row['pipe']))
        elif key == 'filter':
            self.assertEqual(value, FILTERS[row['filter']][1])
            for flags, pattern in FILTERS[row['filter']][0]:
                self.assertRegex(text, r'grep %s [\'"]%s[\'"]' % (flags, re.escape(pattern)))
        elif key == 'strip_colour':
            self.assertIs(value, True)
            self.assertIn(COLOUR, text)
        elif key == 'timeout':
            self.assertEqual(value, row['timeout'])
            self.assertIn('timeout %d ' % value, lines)
        elif key == 'log':
            self.assertIn(row['log'], text)
            self.assertEqual(value, row['log'].replace('$slug', '$FACTORY_SLUG'))
        elif key == 'when_paths':
            self.assertIn(row['when'], text)
            self.assertEqual(value, ['go.mod', 'go.sum'])
        elif key == 'on_timeout':
            self.assertIn(row['on_timeout'], text)
            self.assertEqual(value, row['on_timeout'])
        elif key == 'on_error':
            self.assertIn(row['on_error'], text)
            self.assertEqual(value, row['on_error'].replace(row['exit_var'], '{exit}') if row.get('exit_var')
                             else row['on_error'])
        else:
            self.fail('unchecked field %s' % key)

    def test_each_prompt_text_is_the_script_text(self):
        for key, name, shell in TEXTS:
            with self.subTest(key=key, script=name):
                put_back = re.sub(r'\{([a-z_]+)\}', lambda m: shell[m.group(1)], get(self.raw, key))
                self.assertIn(put_back, unescape(script(name)))
        self.assertEqual(TEXTS[0][2]['name'], self.raw['name'])  # the prompt says the profile's name

    def test_the_rewritten_filters_select_the_same_lines_as_the_grep(self):
        for name, (stages, regex, lines) in FILTERS.items():
            with self.subTest(filter=name):
                selected = lines
                for flags, pattern in stages:
                    selected = grep_lines(flags, pattern, selected)
                self.assertEqual(selected, [line for line in lines if re.search(regex, line)])
                self.assertTrue(0 < len(selected) < len(lines))  # some line is taken and some is left

    def test_every_value_of_the_fixture_is_covered(self):
        self.assertEqual(set(leaves(self.raw)), self.covered())
        for key, (value, _reason) in STRUCTURAL.items():
            self.assertEqual(get(self.raw, key), value, key)

    def test_the_new_files_are_tracked_and_not_ignored(self):
        for path in NEW_FILES:
            tracked = subprocess.run(['git', '-C', ROOT, 'ls-files', '--error-unmatch', path], capture_output=True)
            ignored = subprocess.run(['git', '-C', ROOT, 'check-ignore', '-q', path]).returncode
            self.assertEqual((tracked.returncode, ignored), (0, 1), path)


if __name__ == '__main__':
    unittest.main()
