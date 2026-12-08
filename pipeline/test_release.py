"""protection_compare.py: the protection a release puts back is read back and compared, a mismatch is named, and
a flag omitted from the payload means false. (release.sh, the retired stub these tests once ran too, is gone: the
release is the project's own tool, run by release_gate.sh.)"""
import unittest

import protection_compare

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


if __name__ == '__main__':
    unittest.main()
