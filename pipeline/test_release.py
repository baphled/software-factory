"""release.sh and protection_compare.py against stub gh and git: the restore is read back and compared,
a mismatch or failed restore exits 6, and a missing payload refuses before protection is lifted."""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

import protection_compare

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'release.sh')

GH = r'''#!/bin/bash
echo "gh $*" >> "$STUB_DIR/calls.log"
if [[ $1 == api && $2 == -X ]]; then
  [[ $3 == PUT && -n ${PUT_FAILS:-} ]] && exit 1
  exit 0
fi
if [[ $1 == api ]]; then cat "$LIVE_JSON"; exit 0; fi
if [[ $1 == run ]]; then echo "completed success"; fi
exit 0
'''
GIT = '''#!/bin/bash
echo "git $*" >> "$STUB_DIR/calls.log"
case $1 in rev-parse) echo deadbeef;; log) echo "chore(release): 1.0.0";; tag) echo v1.0.0;; esac
exit 0
'''

PUT_PAYLOAD = {
    'required_status_checks': {'strict': True, 'contexts': ['Build', 'Lint & Format']},
    'enforce_admins': True,
    'required_pull_request_reviews': {'dismiss_stale_reviews': True, 'required_approving_review_count': 1},
    'restrictions': None, 'allow_force_pushes': False, 'allow_deletions': False,
    'required_conversation_resolution': True,
}


def get_shape(**overrides):
    body = {
        'url': 'https://api.github.com/x',
        'required_status_checks': {'strict': True, 'contexts': ['Lint & Format', 'Build'],
                                   'checks': [{'context': 'Build', 'app_id': 1},
                                              {'context': 'Lint & Format', 'app_id': 1}]},
        'required_pull_request_reviews': {'dismiss_stale_reviews': True, 'required_approving_review_count': 1,
                                          'require_code_owner_reviews': False},
        'enforce_admins': {'enabled': True}, 'allow_force_pushes': {'enabled': False},
        'allow_deletions': {'enabled': False}, 'required_conversation_resolution': {'enabled': True},
        'lock_branch': {'enabled': False},
    }
    body.update(overrides)
    return body


class NormaliseTest(unittest.TestCase):
    def test_put_and_get_shapes_compare_equal(self):
        self.assertEqual(protection_compare.differences(PUT_PAYLOAD, get_shape()), [])

    def test_a_flag_and_a_context_difference_are_named(self):
        live = get_shape(enforce_admins={'enabled': False})
        live['required_status_checks'] = {'strict': True, 'contexts': ['Build']}
        names = [d.split(':')[0] for d in protection_compare.differences(PUT_PAYLOAD, live)]
        self.assertEqual(names, ['enforce_admins', 'required_contexts'])

    def test_an_omitted_flag_means_false(self):
        payload = dict(PUT_PAYLOAD)
        del payload['allow_deletions']
        self.assertEqual(protection_compare.differences(payload, get_shape()), [])


class ReleaseScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='release-test.', dir='/tmp')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bindir = os.path.join(self.tmp, 'bin')
        self.evidence = os.path.join(self.tmp, 'evidence')
        self.wt = os.path.join(self.tmp, 'wt')
        for path in (self.bindir, self.evidence, self.wt):
            os.makedirs(path)
        for name, body in (('gh', GH), ('git', GIT)):
            with open(os.path.join(self.bindir, name), 'w') as handle:
                handle.write(body)
            os.chmod(os.path.join(self.bindir, name), stat.S_IRWXU)
        self.live = os.path.join(self.tmp, 'live.json')

    def dump(self, path, body):
        with open(path, 'w') as handle:
            json.dump(body, handle)

    def run_script(self, live=None, payload=PUT_PAYLOAD, put_fails=False):
        if payload is not None:
            self.dump(self.evidence + '/main-protection-restore.json', payload)
        self.dump(self.live, live or get_shape())
        env = dict(os.environ, PATH=self.bindir + ':' + os.environ['PATH'], STUB_DIR=self.tmp, LIVE_JSON=self.live)
        if put_fails:
            env['PUT_FAILS'] = '1'
        return subprocess.run(['bash', SCRIPT, self.evidence, self.wt], env=env, capture_output=True,
                              text=True, timeout=120)

    def calls(self):
        path = self.tmp + '/calls.log'
        if not os.path.exists(path):
            return ''
        with open(path) as handle:
            return handle.read()

    def read(self, name):
        with open(self.evidence + '/' + name) as handle:
            return handle.read()

    def test_matching_restore_writes_match_and_exits_zero(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read('protection-compare.txt').strip(), 'MATCH')
        self.assertEqual(json.loads(self.read('main-protection-readback.json')), get_shape())
        self.assertIn('git push origin HEAD:main --no-verify', self.calls())

    def test_differing_restore_exits_six_and_names_the_field(self):
        result = self.run_script(live=get_shape(enforce_admins={'enabled': False}))
        self.assertEqual(result.returncode, 6)
        self.assertIn('enforce_admins', self.read('protection-compare.txt'))

    def test_failed_restore_exits_six(self):
        with open(SCRIPT) as handle:
            script = handle.read().replace('sleep 5', 'sleep 0')
        patched = os.path.join(self.tmp, 'release.sh')
        with open(patched, 'w') as handle:
            handle.write(script)
        shutil.copy(os.path.join(HERE, 'protection_compare.py'), self.tmp)
        self.dump(self.evidence + '/main-protection-restore.json', PUT_PAYLOAD)
        self.dump(self.live, get_shape())
        env = dict(os.environ, PATH=self.bindir + ':' + os.environ['PATH'], STUB_DIR=self.tmp,
                   LIVE_JSON=self.live, PUT_FAILS='1')
        result = subprocess.run(['bash', patched, self.evidence, self.wt], env=env, capture_output=True,
                                text=True, timeout=120)
        self.assertEqual(result.returncode, 6)
        self.assertIn('RESTORE FAILED', self.read('protection-compare.txt'))

    def test_missing_payload_refuses_before_any_delete(self):
        result = self.run_script(payload=None)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn('DELETE', self.calls())
        self.assertNotIn('git push', self.calls())

    def test_invalid_json_payload_refuses_before_any_delete(self):
        with open(self.evidence + '/main-protection-restore.json', 'w') as handle:
            handle.write('{not json')
        self.dump(self.live, get_shape())
        env = dict(os.environ, PATH=self.bindir + ':' + os.environ['PATH'], STUB_DIR=self.tmp, LIVE_JSON=self.live)
        result = subprocess.run(['bash', SCRIPT, self.evidence, self.wt], env=env, capture_output=True,
                                text=True, timeout=120)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn('DELETE', self.calls())


if __name__ == '__main__':
    unittest.main()
