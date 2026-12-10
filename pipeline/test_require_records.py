"""profile.require_records: a signer refuses at load, naming every missing records key and the fix, with no project
name and no default in code."""
import unittest
from types import MappingProxyType

import profile


def loaded(**records):
    values = MappingProxyType({'records': MappingProxyType(records)})
    return profile.Profile('h', 'c', 'r', 'l', 'ref', 'o', 'b', 'p', 'x', 's', 'k', values)


class RequireRecordsTest(unittest.TestCase):
    def refusal(self, **records):
        with self.assertRaises(profile.Refusal) as caught:
            profile.require_records(loaded(**records), ('signature_domain', 'packet_type'))
        return str(caught.exception)

    def test_both_keys_empty_names_both_and_the_fix(self):
        message = self.refusal(signature_domain='', packet_type='')
        self.assertEqual(
            message, "the profile names no records.signature_domain, records.packet_type: add them to the "
            "project's factory.toml (reviewed on its integration branch) before signing")

    def test_one_missing_names_only_that_key(self):
        message = self.refusal(signature_domain='D-V1', packet_type='')
        self.assertIn('no records.packet_type:', message)
        self.assertNotIn('records.signature_domain', message)

    def test_both_present_is_accepted(self):
        profile.require_records(loaded(signature_domain='D-V1', packet_type='t-v1'),
                                ('signature_domain', 'packet_type'))

    def test_only_the_asked_keys_are_required(self):
        profile.require_records(loaded(signature_domain='D-V1', packet_type=''), ('signature_domain',))
