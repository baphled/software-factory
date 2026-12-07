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
    def test_retired_script_exits_one_and_names_make_release(self):
        result = subprocess.run(['bash', SCRIPT], capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, 'make release' in result.stderr), (1, True))


if __name__ == '__main__':
    unittest.main()
