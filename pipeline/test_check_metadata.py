"""pipeline/checks/metadata.py: the project metadata guard (run records stay out of Git; a commit carries one neutral
reference). Real git repositories and the real command, with an invented project (`local:/example`).

Exits: 0 pass; 1 a record or a message breaks the policy (`FAIL: ...` lines on stderr); 2 the check cannot run (a
missing option, an unreadable file, a git failure, an empty data value). Nothing passes unchecked.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from checks import metadata

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'checks', 'metadata.py')
PREFIX, ATTEMPTS, TYPE = 'local:/example', 'Metadata/attempts', 'example-project-metadata-v1'
REF = 'local:/example/Metadata/attempts/a-1/record.json'
READS = ['/example/Dev/START.md', '/example/Dev/AGENTS.md', '/example/Metadata/ACTIVE.json']
COMMON = ['--ref-prefix', PREFIX, '--attempts', ATTEMPTS]
FULL = COMMON + ['--type', TYPE, '--required-reads', '\n'.join(READS), '--store', 'Vault']
SHORT = 'a' * 64


def policy(**more):
    return metadata.Policy(PREFIX, ATTEMPTS, **more)


class Messages(unittest.TestCase):
    def test_one_valid_reference_passes(self):
        self.assertEqual(policy().message_errors('fix: x\n\nProject-Metadata: ' + REF + '\n'), [])

    def test_no_reference_or_a_malformed_one_is_refused_naming_the_shape(self):
        for message in ('fix: x', 'fix: x\n\nProject-Metadata: nowhere', 'Project-Metadata: ' + REF + ' ',
                        'Project-Metadata: ' + REF.replace('a-1', '.a-1'), 'Project-Metadata: ' + REF + '\r\n',
                        'Project-Metadata: ' + REF.replace('example', 'other'), 'project-metadata: ' + REF,
                        'Project-Metadata: ' + REF.replace('.json', '.jsonx')):
            with self.subTest(message=message):
                self.assertEqual(policy().message_errors(message),
                                 ['one valid Project-Metadata: local:/example/Metadata/attempts/<attempt>/<record>.json'
                                  ' is required'])

    def test_two_references_are_the_merge_error(self):
        errors = policy().message_errors('Project-Metadata: ' + REF + '\nProject-Metadata: ' + REF)
        self.assertEqual(errors, ['merge commit carries multiple Project-Metadata trailers'])

    def test_identity_trailers_are_refused_in_any_case_and_indent(self):
        for claim in ('AI-Generated-By', 'reviewed-by', 'Co-authored-by', 'AI-Agent', '  AI-Model'):
            with self.subTest(claim=claim):
                errors = policy(store='Vault').message_errors('x\n\nProject-Metadata: ' + REF + '\n' + claim + ': me')
                self.assertEqual(errors, ['identity/review trailers belong in Vault, not commit messages'])

    def test_a_message_of_blank_lines_is_read_in_linear_time(self):
        def too_slow(*_):
            raise AssertionError('quadratic: the blank-line message was still being read after 10 seconds')
        previous = signal.signal(signal.SIGALRM, too_slow)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        signal.setitimer(signal.ITIMER_REAL, 10)
        started = time.monotonic()
        policy().message_errors('x' + '\n' * 200000 + 'Project-Metadata: ' + REF)
        policy().text_errors('a.md', '.md', ('x' + '\n' * 200000).encode())
        self.assertLess(time.monotonic() - started, 5)

    def test_an_identity_trailer_after_unusual_indentation_is_still_found(self):
        for message in ('\u00a0AI-Agent: x', '\tReviewed-By: x', '\r\nAI-Model: x', 'a\n\n  \n  Co-authored-by: x',
                        'AI-Agent \n : x'):
            with self.subTest(message=message):
                self.assertIn('identity/review trailers belong in the evidence store, not commit messages',
                              policy().message_errors(message + '\nProject-Metadata: ' + REF))

    def test_the_trailer_name_is_data(self):
        self.assertEqual(policy(trailer='Evidence').message_errors('Evidence: ' + REF), [])
        self.assertNotEqual(policy(trailer='Evidence').message_errors('Project-Metadata: ' + REF), [])

    def test_a_reference_must_resolve_on_the_mirror_when_one_is_named(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as mirror:
            self.assertEqual(policy(mirror=mirror).message_errors('Project-Metadata: ' + REF),
                             ['trailer reference is missing on the evidence mirror: ' + REF])
            os.makedirs(os.path.join(mirror, 'Metadata/attempts/a-1'))
            path = os.path.join(mirror, 'Metadata/attempts/a-1/record.json')
            with open(path, 'w') as handle:
                handle.write('{')
            self.assertEqual(policy(mirror=mirror).message_errors('Project-Metadata: ' + REF),
                             ['trailer reference is not readable JSON: ' + REF])
            with open(path, 'w') as handle:
                handle.write('{}')
            self.assertEqual(policy(mirror=mirror).message_errors('Project-Metadata: ' + REF), [])

    def test_a_mirror_that_is_not_a_folder_is_refused(self):
        with self.assertRaises(metadata.Cannot):
            policy(mirror='/nonexistent-mirror')

    def test_empty_data_is_refused(self):
        for prefix, attempts in (('', ATTEMPTS), (PREFIX, ''), (PREFIX, '/'), ('noroot', ATTEMPTS)):
            with self.subTest(prefix=prefix, attempts=attempts), self.assertRaises(metadata.Cannot):
                metadata.Policy(prefix, attempts)


class Blobs(unittest.TestCase):
    def errors(self, path, content=b'', **more):
        return policy(store='Vault', **more).record_errors(path, content)

    def test_record_looking_paths_are_refused(self):
        for path in ('reports/run.txt', 'a/receipt.json', 'docs/qualification-x.md', 'receipts/a', 'x/Evidence/y',
                     'HANDOFF.md', 'a/progress.md', 'plan/a.txt', 'tasks-1/a', 'x/agent-metadata.json',
                     'a/b/review-result.log', 'REPORTS/x.md'):
            with self.subTest(path=path):
                self.assertEqual(self.errors(path), ['project metadata file must be stored in Vault: ' + path])

    def test_ordinary_paths_pass(self):
        for path in ('README.md', 'src/main.go', 'docs/planning.md', 'a/replan.txt', 'reportsx/a.txt', 'a/b.json'):
            with self.subTest(path=path):
                self.assertEqual(self.errors(path, b'{}' if path.endswith('.json') else b'text'), [])

    def test_code_and_schemas_are_not_records(self):
        for path in ('scripts/receipts/run.py', 'reports/x.go', 'plan/a.sh', 'reports/a.schema.json'):
            with self.subTest(path=path):
                self.assertEqual(self.errors(path), [])

    def test_an_upper_case_suffix_is_not_code(self):
        self.assertEqual(len(self.errors('reports/A.PY')), 1)

    def test_a_synthetic_fixture_is_not_a_record(self):
        content = json.dumps({'synthetic_fixture': True, 'evidence': 1}).encode()
        self.assertEqual(self.errors('testdata/receipts/a.json', content), [])
        self.assertNotEqual(self.errors('docs/a.json', json.dumps({'evidence': 1, 'gate_outcome': 1,
                                                                     'repo_state': 1, 'synthetic_fixture': True}).encode()), [])

    def test_a_reference_hiding_in_a_text_file_is_refused(self):
        for name in ('n.md', 'n.TXT', 'deep/j.log'):
            with self.subTest(name=name):
                self.assertEqual(self.errors(name, ('x\n  Project-Metadata:   ' + REF + '  \n').encode()),
                                 ['executed delivery record must be stored in Vault: ' + name])

    def test_a_placeholder_in_a_text_file_is_allowed(self):
        self.assertEqual(self.errors('t.txt', b'Project-Metadata: local:/example/Metadata/attempts/<a>/<r>.json\n'), [])

    def test_a_structured_record_is_refused_by_content_in_any_case_of_suffix(self):
        for name in ('x.json', 'x.JSON'):
            for body in ({'schema_version': 'example-qualification-v1'}, {'record_type': 'a-work-packet-1'},
                         {'gate_outcome': 1, 'repo_state': 2, 'evidence': 3}):
                with self.subTest(name=name, body=body):
                    self.assertEqual(len(self.errors(name, json.dumps(body).encode())), 1)

    def test_other_json_passes(self):
        for body in ({'a': 1}, [1], 'x', None, {'gate_outcome': 1}):
            with self.subTest(body=body):
                self.assertEqual(self.errors('c/x.json', json.dumps(body).encode()), [])

    def test_json_nested_too_deep_to_read_is_refused_not_skipped(self):
        with mock.patch.object(metadata.json, 'loads', side_effect=RecursionError):  # the depth limit is per interpreter
            errors = self.errors('c/x.json', b'[[]]')
        self.assertEqual(errors, ['project metadata JSON is nested too deep to read: c/x.json'])

    def test_forbidden_test_toolchains_only_when_asked(self):
        cases = {'a.feature': b'', 'A.FEATURE': b'', 'go.mod': b'require github.com/cucumber/godog v1',
                 'x/go.sum': b'github.com/DATA-DOG/godog v1', 'a.go': b'import "github.com/cucumber/x"',
                 '.github/workflows/ci.yml': b'run: make bdd', '.github/workflows/ci.yaml': b'run: godog\n'}
        for path, content in cases.items():
            with self.subTest(path=path):
                self.assertEqual(self.errors(path, content), [])
                self.assertEqual(len(self.errors(path, content, forbid_bdd=True)), 1)
        self.assertEqual(self.errors('docs/godog.md', b'godog', forbid_bdd=True), [])

    def test_a_go_toolchain_file_without_godog_or_cucumber_passes(self):
        for path, content in {'go.mod': b'module x\n\ngo 1.22\n', 'x/go.sum': b'github.com/a/b v1 h1:x\n',
                              'a.go': b'package a\n'}.items():
            with self.subTest(path=path):
                self.assertEqual(self.errors(path, content, forbid_bdd=True), [])


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='metadata space.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, 'repo')
        os.mkdir(self.repo)
        self.git('init', '-q')
        self.git('config', 'user.name', 'T')
        self.git('config', 'user.email', 't@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('commit', '--allow-empty', '-qm', 'chore: base')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, capture_output=True, text=True, check=True).stdout

    def write(self, name, text, root=None):
        path = os.path.join(root or self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as handle:
            handle.write(text)
        return path

    def commit(self, subject='docs: x', ref=REF):
        self.git('add', '-A')
        self.git('commit', '-qm', subject + ('\n\nProject-Metadata: ' + ref if ref else ''))

    def run_check(self, *args, common=COMMON, cwd=None):
        done = subprocess.run([sys.executable, '-I', SCRIPT, *common, *args], cwd=cwd or self.repo,
                              capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    def failures(self, *args):
        code, out, err = self.run_check(*args)
        self.assertEqual((code, out), (1, ''), err)
        return err.splitlines()


class Range(Repo):
    def test_a_clean_range_passes_and_says_what_it_cannot_know(self):
        self.write('file with space.txt', 'x\n')
        self.commit()
        code, out, err = self.run_check('--changed', '--base', self.base)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out.splitlines()[0], 'PASS: checked blobs and commit references satisfy metadata policy')
        self.assertTrue(out.splitlines()[1].startswith('LIMIT: offline checks cannot authenticate'))

    def test_a_record_path_in_a_commit_is_named_with_its_commit(self):
        self.write('reports/actual run.txt', 'captured')
        self.commit()
        short = self.git('rev-parse', 'HEAD').strip()[:12]
        self.assertEqual(self.failures('--changed', '--base', self.base, '--store', 'Vault'),
                         ['FAIL: %s: project metadata file must be stored in Vault: reports/actual run.txt' % short])

    def test_a_commit_without_a_reference_is_refused_even_when_its_file_is_later_deleted(self):
        self.write('f.txt', 'x')
        self.commit(ref=None)
        self.git('rm', '-q', 'f.txt')
        self.commit()
        self.assertEqual(len(self.failures('--changed', '--base', self.base)), 1)

    def test_a_record_added_then_deleted_is_still_found(self):
        self.write('receipts/a.txt', 'x')
        self.commit()
        self.git('rm', '-q', '-r', 'receipts')
        self.commit()
        self.assertEqual(len(self.failures('--changed', '--base', self.base)), 1)

    def test_without_changed_every_commit_tree_is_walked_but_only_the_head_deleted_file_escapes(self):
        self.write('receipts/a.txt', 'x')
        self.commit()
        self.git('rm', '-q', '-r', 'receipts')
        self.commit()
        self.assertEqual(len(self.failures('--base', self.base)), 1)  # the middle commit's tree holds it

    def test_a_file_name_starting_with_a_dash_or_colon_and_odd_bytes_is_read(self):
        self.write('-n.txt', 'x')
        self.write(':c.txt', 'x')
        self.write('é\u00e9.txt', 'x')
        self.commit()
        self.assertEqual(self.run_check('--changed', '--base', self.base)[0], 0)

    def test_a_submodule_entry_does_not_stop_the_check_and_its_path_is_judged(self):
        sha = self.base
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,receipts-x/sub' % sha)
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,ok/sub' % sha)
        self.git('commit', '-qm', 'docs: y\n\nProject-Metadata: ' + REF)
        self.assertEqual(len(self.failures('--changed', '--base', self.base)), 1)

    def test_a_submodule_entry_in_a_walked_tree_is_judged_by_its_path(self):
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,receipts-x/sub' % self.base)
        self.git('commit', '-qm', 'docs: y\n\nProject-Metadata: ' + REF)
        self.assertGreaterEqual(len(self.failures('--base', self.base)), 1)

    def test_a_pure_rename_into_a_record_path_is_found(self):
        self.write('a.txt', 'same content\n')
        self.commit()
        base = self.git('rev-parse', 'HEAD').strip()
        os.makedirs(os.path.join(self.repo, 'receipts'))
        self.git('mv', 'a.txt', 'receipts/a.txt')
        self.commit()
        self.assertEqual(len(self.failures('--changed', '--base', base)), 1)

    def test_a_base_or_head_that_is_an_option_or_unknown_cannot_run(self):
        for args in (('--changed', '--base', '--all'), ('--changed', '--base', self.base, '--head', '--x'),
                     ('--changed', '--base', '0' * 40), ('--changed', '--base', 'nope')):
            with self.subTest(args=args):
                self.assertEqual(self.run_check(*args)[0], 2)

    def test_changed_needs_a_base(self):
        self.assertEqual(self.run_check('--changed')[0], 2)

    def test_the_staged_index_is_checked_without_a_base(self):
        self.write('reports/a.txt', 'x')
        self.git('add', '-A')
        self.assertEqual(len(self.failures('--staged')), 1)
        self.assertEqual(self.failures()[0].split(': ', 1)[0], 'FAIL')

    def test_an_unmerged_index_entry_is_refused(self):
        self.git('checkout', '-q', '-b', 'side')
        self.write('f.txt', 'one')
        self.commit()
        self.git('checkout', '-q', '-')
        self.write('f.txt', 'two')
        self.commit()
        subprocess.run(['git', 'merge', 'side'], cwd=self.repo, capture_output=True)
        self.assertEqual(set(self.failures('--staged')), {'FAIL: unmerged index entry: f.txt'})  # one per stage

    def test_a_merge_commit_touched_blobs_are_checked(self):
        self.git('checkout', '-q', '-b', 'side')
        self.write('receipts/s.txt', 'x')
        self.commit()
        self.git('checkout', '-q', '-')
        self.write('m.txt', 'x')
        self.commit()
        subprocess.run(['git', 'merge', '--no-ff', '-m', 'merge\n\nProject-Metadata: ' + REF, 'side'],
                       cwd=self.repo, capture_output=True, check=True)
        self.assertGreaterEqual(len(self.failures('--changed', '--base', self.base)), 1)

    def test_not_a_repository_cannot_run(self):
        self.assertEqual(self.run_check('--changed', '--base', self.base, cwd=self.tmp)[0], 2)


class Modes(Repo):
    def test_message_file_mode(self):
        path = self.write('m.txt', 'fix: x\n\nProject-Metadata: ' + REF + '\n', self.tmp)
        code, out, _err = self.run_check('--message-file', path, '--store', 'Vault')
        self.assertEqual((code, out.splitlines()[0]), (0, 'PASS: commit message carries only a neutral Vault reference'))
        self.write('m.txt', 'fix: x\n', self.tmp)
        self.assertEqual(len(self.failures('--message-file', path)), 1)

    def test_message_file_that_is_missing_or_not_utf8_cannot_run(self):
        self.assertEqual(self.run_check('--message-file', os.path.join(self.tmp, 'none'))[0], 2)
        with open(os.path.join(self.tmp, 'b.txt'), 'wb') as handle:
            handle.write(b'\xff\xfe\x00bad')
        self.assertEqual(self.run_check('--message-file', os.path.join(self.tmp, 'b.txt'))[0], 2)

    def test_tree_root_mode_walks_a_plain_folder(self):
        root = os.path.join(self.tmp, 'tree')
        self.write('ok/a.txt', 'x', root)
        self.assertEqual(self.run_check('--tree-root', root)[0], 0)
        self.write('receipts/a.txt', 'x', root)
        self.assertEqual(self.failures('--tree-root', root), ['FAIL: project metadata file must be stored in the evidence store: receipts/a.txt'])

    def test_a_missing_tree_root_cannot_run(self):
        self.assertEqual(self.run_check('--tree-root', os.path.join(self.tmp, 'none'))[0], 2)

    def receipt(self, **change):
        value = {'record_type': TYPE, 'metadata_ref': REF, 'base_sha': self.base, 'docs_pack_manifest_sha256': SHORT,
                 'attribution': dict.fromkeys(('agent', 'provider', 'model', 'harness', 'source'), 'unverified'),
                 'dropbox_reads': [{'path': path, 'sha256': 'b' * 64, 'file_id': 'id'} for path in READS]}
        value.update(change)
        return self.write('record.json', json.dumps(value), self.tmp)

    def test_a_conforming_receipt_passes(self):
        self.assertEqual(self.run_check('--receipt', self.receipt(), common=FULL)[:2],
                         (0, 'PASS: receipt conforms to %s schema\n' % TYPE))

    def test_a_receipt_that_breaks_the_schema_is_named_line_by_line(self):
        cases = [({'record_type': 'x'}, 'record_type must be ' + TYPE),
                 ({'metadata_ref': 'x'}, 'metadata_ref must be a valid Vault attempt reference'),
                 ({'docs_pack_manifest_sha256': 'abc'}, 'docs_pack_manifest_sha256 must be a 64-hex digest'),
                 ({'attribution': {'agent': 'a'}}, 'attribution requires agent/provider/model/harness/source'),
                 ({'attribution': 'a'}, 'attribution requires agent/provider/model/harness/source'),
                 ({'dropbox_reads': [{'path': '/example/x', 'sha256': 'zz', 'file_id': 1}]},
                  'dropbox_read sha256 must be 64-hex: /example/x')]
        for change, line in cases:
            with self.subTest(change=change):
                self.assertEqual(self.failures('--receipt', self.receipt(**change), '--type', TYPE,
                                               '--store', 'Vault'), ['FAIL: ' + line])

    def test_a_receipt_the_schema_would_refuse_is_refused_whatever_is_installed(self):
        for change in ({'dropbox_reads': []}, {'dropbox_reads': 'x'}, {'dropbox_reads': [1]},
                       {'dropbox_reads': [{'path': '/other/x', 'sha256': 'b' * 64, 'file_id': 1}]},
                       {'dropbox_reads': [{'path': '/example/x', 'sha256': 'b' * 64}]}, {'base_sha': 'xyz'}):
            with self.subTest(change=change):
                code, _out, _err = self.run_check('--receipt', self.receipt(**change), common=FULL)
                self.assertEqual(code, 1)

    def test_a_receipt_that_is_not_an_object_or_not_json_or_missing_keys(self):
        path = self.write('r.json', '[]', self.tmp)
        self.assertEqual(self.run_check('--receipt', path, common=FULL)[0], 1)
        self.write('r.json', '{', self.tmp)
        self.assertEqual(self.run_check('--receipt', path, common=FULL)[0], 2)
        self.write('r.json', '{}', self.tmp)
        self.assertGreaterEqual(len(self.failures('--receipt', path, '--type', TYPE)), 5)

    def test_a_receipt_needs_the_record_type(self):
        self.assertEqual(self.run_check('--receipt', self.receipt(), common=COMMON)[0], 2)

    def external(self, **change):
        return self.receipt(**dict({'base_sha': self.git('rev-parse', 'HEAD').strip()}, **change))

    def test_an_external_record_is_checked_against_head_and_the_reads(self):
        self.write('f.txt', 'x')
        self.commit()
        self.assertEqual(self.run_check('--external-record', self.external(), '--message-file',
                                        self.write('m.txt', 'a: b\n\nProject-Metadata: ' + REF, self.tmp), common=FULL)[0], 0)
        cases = [({'base_sha': '0' * 40}, 'external record base differs from current HEAD'),
                 ({'record_type': 'x'}, 'invalid external project metadata record/reference'),
                 ({'metadata_ref': 'x'}, 'invalid external project metadata record/reference'),
                 ({'dropbox_reads': READS[:1]}, 'current Vault required reads and hashes are required'),
                 ({'dropbox_reads': [{'path': 'ns:12/' + p, 'sha256': 'c' * 64, 'file_id': 1} for p in READS]}, None),
                 ({'dropbox_reads': [{'path': p, 'sha256': 'c' * 64, 'file_id': 0} for p in READS]},
                  'current Vault required reads and hashes are required'),
                 ({'docs_pack_manifest_sha256': 'x'}, 'current pack manifest digest is required'),
                 ({'attribution': {}}, 'observed attribution or explicit unverified values and source are required'),
                 ({'attribution': dict.fromkeys(('agent', 'provider', 'model', 'harness', 'source'), ' ')},
                  'observed attribution or explicit unverified values and source are required')]
        for change, line in cases:
            with self.subTest(change=change):
                code, _out, err = self.run_check('--external-record', self.external(**change), common=FULL)
                self.assertEqual((code, err.splitlines()), (1, ['FAIL: ' + line]) if line else (0, []))

    def test_an_external_record_inside_the_checkout_is_refused(self):
        with open(self.external()) as handle:
            inside = self.write('cache.json', handle.read())
        self.assertEqual(self.run_check('--external-record', inside, common=FULL)[2],
                         'FAIL: metadata record/cache must be outside the code checkout\n')

    def test_an_external_record_needs_the_reads_and_the_type(self):
        self.assertEqual(self.run_check('--external-record', self.external(), common=COMMON + ['--type', TYPE])[0], 2)
        self.assertEqual(self.run_check('--external-record', self.external(),
                                        common=COMMON + ['--required-reads', '\n'.join(READS)])[0], 2)

    def test_an_external_record_that_is_not_an_object_or_not_json(self):
        path = self.write('r.json', '[]', self.tmp)
        self.assertEqual(self.run_check('--external-record', path, common=FULL)[2],
                         'FAIL: external record must be a JSON object\n')
        self.write('r.json', '{', self.tmp)
        self.assertEqual(self.run_check('--external-record', path, common=FULL)[0], 2)

    def test_prepare_message_binds_the_reference_and_writes_the_output(self):
        self.write('f.txt', 'x')
        self.commit()
        source = self.write('src.txt', 'fix: thing\n', self.tmp)
        out = os.path.join(self.tmp, 'out.txt')
        self.assertEqual(self.run_check('--prepare-message', source, '--external-record', self.external(),
                                        '--output', out, common=FULL)[:2], (0, ''))
        with open(out) as handle:
            self.assertEqual(handle.read(), 'fix: thing\n\nProject-Metadata: ' + REF + '\n')

    def test_prepare_message_refusals_write_nothing(self):
        self.write('f.txt', 'x')
        self.commit()
        out = os.path.join(self.tmp, 'out.txt')
        record = self.external()
        for text, line in (('...\n', 'a substantive commit message is required'), ('\n', 'a substantive commit message is required'),
                           ('fix: a\n\nProject-Metadata: ' + REF.replace('a-1', 'b-2'),
                            'message reference differs from the validated external record')):
            with self.subTest(text=text):
                source = self.write('src.txt', text, self.tmp)
                code, _o, err = self.run_check('--prepare-message', source, '--external-record', record, '--output', out,
                                               common=FULL)
                self.assertEqual((code, err.splitlines()[0], os.path.exists(out)), (1, 'FAIL: ' + line, False))
        source = self.write('src.txt', 'fix: a\n', self.tmp)
        self.assertEqual(self.run_check('--prepare-message', source, '--external-record', record, '--output', record,
                                        common=FULL)[2], 'FAIL: output must differ from the source message and external record\n')

    def test_prepare_message_needs_its_options(self):
        source = self.write('src.txt', 'fix: a\n', self.tmp)
        self.assertEqual(self.run_check('--prepare-message', source, common=FULL)[0], 2)

    def test_a_path_option_given_empty_cannot_run(self):
        record = self.external()
        for option in ('--message-file', '--receipt', '--tree-root', '--external-record', '--prepare-message', '--output'):
            with self.subTest(option=option):
                code, out, _err = self.run_check(option, '', common=FULL)
                self.assertEqual((code, out), (2, ''))
        for extra in ('--message-file', '--receipt', '--tree-root'):
            with self.subTest(option=extra, with_record=True):
                self.assertEqual(self.run_check('--external-record', record, extra, '', common=FULL)[0], 2)
        with self.subTest(option='--external-record', with_base=True):
            self.assertEqual(self.run_check('--changed', '--base', self.base, '--external-record', '', common=FULL)[0], 2)

    def test_difference_a_nonexistent_tree_root_passes_in_the_original_and_cannot_run_here(self):
        self.assertEqual(self.run_check('--tree-root', os.path.join(self.tmp, 'nothing'))[0], 2)

    def test_difference_a_submodule_under_changed_is_judged_by_its_path(self):
        sha = self.git('rev-parse', 'HEAD').strip()
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,lib/sub' % sha)
        self.git('commit', '-qm', 'docs: x\n\nProject-Metadata: ' + REF)
        self.assertEqual(self.run_check('--changed', '--base', self.base)[0], 0)
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,receipts/sub' % sha)
        self.git('commit', '-qm', 'docs: y\n\nProject-Metadata: ' + REF)
        self.assertEqual(len(self.failures('--changed', '--base', self.base)), 1)

    def test_difference_unmerged_entries_are_listed_before_the_record_failures(self):
        self.write('z.txt', 'a\n')
        self.commit()
        self.git('checkout', '-qb', 'side')
        self.write('z.txt', 'b\n')
        self.commit()
        self.git('checkout', '-q', '-')
        self.write('z.txt', 'c\n')
        self.commit()
        subprocess.run(['git', 'merge', 'side'], cwd=self.repo, capture_output=True)
        self.write('receipts/x.txt', 'x')
        self.git('add', 'receipts/x.txt')
        lines = self.failures('--staged')
        self.assertTrue(lines[0].startswith('FAIL: unmerged index entry'))
        self.assertTrue(lines[-1].startswith('FAIL: project metadata file'))

    def test_difference_abbreviated_options_are_a_usage_error(self):
        self.assertEqual(self.run_check('--chang', '--bas', self.base)[0], 2)
        self.assertEqual(self.run_check('--stag')[0], 2)

    def test_difference_upper_case_code_and_workflow_names_are_toolchain_files(self):
        bad = 'github.com/cucumber/godog\n'
        for path in ('a.GO', 'GO.MOD', 'go.mod', 'GO.SUM', '.github/workflows/ci.YML', '.github/workflows/ci.Yaml'):
            with self.subTest(path=path):
                self.write(path, bad if 'workflows' not in path else 'run: godog\n')
                self.git('add', '-A')
                self.assertTrue(any(line.endswith(': ' + path) for line in self.failures('--staged', '--forbid-bdd')))

    def test_difference_a_receipt_value_ending_in_a_newline_or_a_float_file_id_fails(self):
        for change in ({'base_sha': self.base + '\n'}, {'docs_pack_manifest_sha256': SHORT + '\n'},
                       {'metadata_ref': REF + '\n'}):
            with self.subTest(change=change):
                self.assertEqual(self.run_check('--receipt', self.receipt(**change), common=FULL)[0], 1)
        reads = [{'path': path, 'sha256': 'b' * 64, 'file_id': 1.0} for path in READS]
        self.assertEqual(self.run_check('--receipt', self.receipt(dropbox_reads=reads), common=FULL)[0], 1)

    def test_a_path_option_given_empty_cannot_run(self):
        record = self.external()
        for option in ('--message-file', '--receipt', '--tree-root', '--external-record', '--prepare-message', '--output'):
            with self.subTest(option=option):
                code, out, _err = self.run_check(option, '', common=FULL)
                self.assertEqual((code, out), (2, ''))
        for extra in ('--message-file', '--receipt', '--tree-root'):
            with self.subTest(option=extra, with_record=True):
                self.assertEqual(self.run_check('--external-record', record, extra, '', common=FULL)[0], 2)
        with self.subTest(option='--external-record', with_base=True):
            self.assertEqual(self.run_check('--changed', '--base', self.base, '--external-record', '', common=FULL)[0], 2)

    def test_an_empty_base_or_head_cannot_run(self):
        for args in (('--base', ''), ('--head', ''), ('--base', self.base, '--head', ''), ('--base', '', '--staged'),
                     ('--changed', '--base', ''), ('--changed', '--base', self.base, '--head', '')):
            with self.subTest(args=args):
                code, out, _err = self.run_check(*args)
                self.assertEqual((code, out), (2, ''))

    def test_every_string_option_refuses_an_empty_or_blank_value_in_every_mode(self):
        options = [a.option_strings[0] for a in metadata.build_parser()._actions
                   if a.option_strings and a.nargs != 0 and a.option_strings[0] != '--help']
        self.assertGreaterEqual(len(options), 12)
        for option in options:
            for value in ('', '  '):
                for extra in ((), ('--staged',), ('--changed', '--base', self.base)):
                    with self.subTest(option=option, value=value, extra=extra):
                        code, out, err = self.run_check(*extra, option, value, common=FULL)
                        self.assertEqual((code, out), (2, ''), err)
                        self.assertEqual(len(err.splitlines()), 1)
                        self.assertIn(option, err)


class Options(Repo):
    def test_the_data_options_are_required_and_not_empty(self):
        for common in ([], ['--ref-prefix', PREFIX], ['--attempts', ATTEMPTS], ['--ref-prefix', '', '--attempts', ATTEMPTS],
                       ['--ref-prefix', PREFIX, '--attempts', '']):
            with self.subTest(common=common):
                self.assertEqual(self.run_check('--changed', '--base', self.base, common=common)[0], 2)

    def test_standard_library_only_no_home_needed(self):
        done = subprocess.run([sys.executable, '-I', SCRIPT, *COMMON, '--changed', '--base', self.base], cwd=self.repo,
                              env={'PATH': os.environ['PATH'], 'HOME': '/nonexistent'}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_unknown_options_are_a_usage_error(self):
        self.assertEqual(self.run_check('--nope')[0], 2)


if __name__ == '__main__':
    unittest.main()
