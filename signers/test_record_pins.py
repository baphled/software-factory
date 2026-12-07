"""Byte pins of the four signed record types (plan step A1, records (a) and (d)).

`test_attest_plan_approval.py` proves what the signer refuses and which keys a record holds. The pins
here hold the exact bytes the signer writes today, so that a change which moves one signed field by one
character fails here, and in no later diff do these constants change:

  - `REVIEW_PIN` and `EXECUTION_PIN`: `flowstate-agent-review-v1` and `flowstate-review-execution-v1`
    (`attest.py`),
  - `PLAN_APPROVAL_PIN` and `ACTIVATION_PIN`: `flowstate-plan-approval-v1` and
    `flowstate-activation-v1` (`plan_approval.py`).

A pin is the record as written, the canonical payload the key signed (hex) and the attestation
envelope. Every input the bytes depend on is fixed. The keys are minted in the temporary folder from
32-byte seeds, and Ed25519 is deterministic, so one key and one payload always give one signature. The
clock, the Pi session ids, their transcripts, the plan and packet bytes, the owner of the session store
and the store's path are constants; the path is relative to the temporary folder, which is the working
directory while a pin is taken, because the evidence line of an observation names it. These are
characterization tests: each constant was taken from the signer's output, never designed. To move a pin
on purpose, change the signer, run this module and paste the block the failure prints.
"""
import argparse
import collections
import hashlib
import json
import os
import pwd
import unittest
from datetime import datetime
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402  (the signer fixture; also puts trusted-src on the path)

import attest  # noqa: E402
import plan_approval as pa  # noqa: E402
import session_observation as so  # noqa: E402
from scripts.review_signature import canonical_payload, verify_signature  # noqa: E402

Pin = collections.namedtuple("Pin", "record record_sha256 payload payload_sha256 key_id signature")

# The fixed inputs.
FIXED_NOW = 1795773600  # 2026-11-27T10:00:00Z: the integer clock of attest.py and the dated one of plan_approval.py
OWNER = pwd.struct_passwd(("pin-owner", "x", 1000, 1000, "", "/nonexistent", "/bin/sh"))
HEAD_SHA = "2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a"
BASE_SHA = "9a8b7c6d5e4f30415263748596a7b8c9d0e1f2a3"
PR_NUMBER = 733
VERIFIER, IMPLEMENTER = spec.REVIEWER, spec.AUTHOR
FINDINGS = [{"id": "F1", "severity": "P3", "status": "resolved"}]
SUMMARY = "One minor finding, resolved; no blocker."
ORACLE_EVIDENCE = "the negative oracle refused a forged record"
METADATA_REF = "dropbox:/FlowState/Metadata/attempts/" + spec.ATTEMPT + "/review.json"
EXECUTION_REF = "dropbox:/FlowState/Metadata/attempts/" + spec.ATTEMPT + "/execution.json"
EXEMPT = [{"pr_number": 734, "head_sha": BASE_SHA}, {"pr_number": PR_NUMBER, "head_sha": HEAD_SHA}]

# The pins: the four records as the signer wrote them on 7 December 2026, at 2699cbb. Never edit a pin to
# make it pass: a difference here is a change in a signed record, and it belongs to the job that makes
# it on purpose and re-takes it.
REVIEW_PIN = Pin(
    b"""{
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "c945cbf2a5602002141e2fb9d17054d6ca069951df73f49d1f8aca87f9878f60",
    "signature": "74ae971f75804668cd9b87c1aa9a7abb427bc71a735cf78c69176322589048e1179b4ed3a1c06298974e319a246244bf6c8d4393f32d3859d455708d4fdd4808"
  },
  "base_sha": "9a8b7c6d5e4f30415263748596a7b8c9d0e1f2a3",
  "execution_ref": "dropbox:/FlowState/Metadata/attempts/2026-11-27-signer1/execution.json",
  "expires_at": 1795777200,
  "findings": [
    {
      "id": "F1",
      "severity": "P3",
      "status": "resolved"
    }
  ],
  "head_sha": "2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a",
  "implementer": {
    "actor_id": "user:pin-owner:Senior-Engineer",
    "identity_evidence": "local pi harness store sessions: session 01a3c4d5-9e9f-7061-9621-50a9cec592e2 (01a3c4d5-9e9f-7061-9621-50a9cec592e2) transcript references 2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a; answered by anthropic/claude-sonnet-5-5",
    "role": "implementer",
    "run_id": "01a3c4d5-9e9f-7061-9621-50a9cec592e2:2026-11-27T10:00:00.000Z",
    "session_id": "01a3c4d5-9e9f-7061-9621-50a9cec592e2"
  },
  "issued_at": 1795773600,
  "metadata_ref": "dropbox:/FlowState/Metadata/attempts/2026-11-27-signer1/review.json",
  "negative_oracle": {
    "evidence": "the negative oracle refused a forged record",
    "result": "PASS"
  },
  "pr_number": 733,
  "record_type": "flowstate-agent-review-v1",
  "repository": "baphled/FlowState",
  "reviewer": {
    "actor_id": "user:pin-owner:Code-Reviewer",
    "identity_evidence": "local pi harness store sessions: session 01a2b3c4-8d8e-7061-9621-50a9cec592e1 (01a2b3c4-8d8e-7061-9621-50a9cec592e1) transcript references 2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a, 733; answered by anthropic/claude-sonnet-5-5",
    "role": "verifier",
    "run_id": "01a2b3c4-8d8e-7061-9621-50a9cec592e1:2026-11-27T10:00:00.000Z",
    "session_id": "01a2b3c4-8d8e-7061-9621-50a9cec592e1"
  },
  "summary": "One minor finding, resolved; no blocker.",
  "verdict": "PASS"
}""",
    "5c5bb17396f2f29dceda8b613670d85199bf4be6333797fdf4c88deeb8e15802",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f31353a73383a626173655f7368617334303a3961386237"  # payload, hex
    "63366435653466333034313532363337343835393661376238633964306531663261337331333a6578656375"
    "74696f6e5f7265667337303a64726f70626f783a2f466c6f7753746174652f4d657461646174612f61747465"
    "6d7074732f323032362d31312d32372d7369676e6572312f657865637574696f6e2e6a736f6e7331303a6578"
    "70697265735f617469313739353737373230303b73383a66696e64696e677361313a6f333a73323a69647332"
    "3a463173383a736576657269747973323a503373363a73746174757373383a7265736f6c76656473383a6865"
    "61645f7368617334303a32663663396531613462336435633765386639306131623263336434653566363037"
    "3138323933617331313a696d706c656d656e7465726f353a73383a6163746f725f69647333303a757365723a"
    "70696e2d6f776e65723a53656e696f722d456e67696e6565727331373a6964656e746974795f65766964656e"
    "6365733232303a6c6f63616c207069206861726e6573732073746f72652073657373696f6e733a2073657373"
    "696f6e2030316133633464352d396539662d373036312d393632312d35306139636563353932653220283031"
    "6133633464352d396539662d373036312d393632312d35306139636563353932653229207472616e73637269"
    "7074207265666572656e63657320326636633965316134623364356337653866393061316232633364346535"
    "663630373138323933613b20616e73776572656420627920616e7468726f7069632f636c617564652d736f6e"
    "6e65742d352d3573343a726f6c657331313a696d706c656d656e74657273363a72756e5f69647336313a3031"
    "6133633464352d396539662d373036312d393632312d3530613963656335393265323a323032362d31312d32"
    "375431303a30303a30302e3030305a7331303a73657373696f6e5f69647333363a30316133633464352d3965"
    "39662d373036312d393632312d35306139636563353932653273393a6973737565645f617469313739353737"
    "333630303b7331323a6d657461646174615f7265667336373a64726f70626f783a2f466c6f7753746174652f"
    "4d657461646174612f617474656d7074732f323032362d31312d32372d7369676e6572312f7265766965772e"
    "6a736f6e7331353a6e656761746976655f6f7261636c656f323a73383a65766964656e63657334333a746865"
    "206e65676174697665206f7261636c652072656675736564206120666f72676564207265636f726473363a72"
    "6573756c7473343a5041535373393a70725f6e756d626572693733333b7331313a7265636f72645f74797065"
    "7332353a666c6f7773746174652d6167656e742d7265766965772d76317331303a7265706f7369746f727973"
    "31373a626170686c65642f466c6f77537461746573383a72657669657765726f353a73383a6163746f725f69"
    "647332383a757365723a70696e2d6f776e65723a436f64652d52657669657765727331373a6964656e746974"
    "795f65766964656e6365733232353a6c6f63616c207069206861726e6573732073746f72652073657373696f"
    "6e733a2073657373696f6e2030316132623363342d386438652d373036312d393632312d3530613963656335"
    "39326531202830316132623363342d386438652d373036312d393632312d3530613963656335393265312920"
    "7472616e736372697074207265666572656e6365732032663663396531613462336435633765386639306131"
    "6232633364346535663630373138323933612c203733333b20616e73776572656420627920616e7468726f70"
    "69632f636c617564652d736f6e6e65742d352d3573343a726f6c6573383a766572696669657273363a72756e"
    "5f69647336313a30316132623363342d386438652d373036312d393632312d3530613963656335393265313a"
    "323032362d31312d32375431303a30303a30302e3030305a7331303a73657373696f6e5f69647333363a3031"
    "6132623363342d386438652d373036312d393632312d35306139636563353932653173373a73756d6d617279"
    "7334303a4f6e65206d696e6f722066696e64696e672c207265736f6c7665643b206e6f20626c6f636b65722e"
    "73373a7665726469637473343a50415353",
    "9e30a645e811284996cf03b667e4b4002535841bcbf5aa526f9caf72eae5b289",  # payload_sha256
    "c945cbf2a5602002141e2fb9d17054d6ca069951df73f49d1f8aca87f9878f60",  # key_id
    "74ae971f75804668cd9b87c1aa9a7abb427bc71a735cf78c69176322589048e1179b4ed3a1c06298974e319a246244bf6c8d4393f32d3859d455708d4fdd4808",  # signature
)

EXECUTION_PIN = Pin(
    b"""{
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "ba8112fa4ba3d6f934b2ad2aa06966023d56e1eeb0b2d5b74b5dd6ec152ba690",
    "signature": "7da1ffafd7f43674eae4d9cdf5e1611308ecbfadd6e018ee2b572375240e6564700b177ab68c6eb96fabfcb2bff87227b993211ff8b1c459b3135f4f0b2b980b"
  },
  "completed_at": 1795773600,
  "implementer": {
    "actor_id": "user:pin-owner:Senior-Engineer",
    "identity_evidence": "local pi harness store sessions: session 01a3c4d5-9e9f-7061-9621-50a9cec592e2 (01a3c4d5-9e9f-7061-9621-50a9cec592e2) transcript references 2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a; answered by anthropic/claude-sonnet-5-5",
    "role": "implementer",
    "run_id": "01a3c4d5-9e9f-7061-9621-50a9cec592e2:2026-11-27T10:00:00.000Z",
    "session_id": "01a3c4d5-9e9f-7061-9621-50a9cec592e2"
  },
  "issued_at": 1795773600,
  "metadata_ref": "dropbox:/FlowState/Metadata/attempts/2026-11-27-signer1/execution.json",
  "observed_by": "local harness session store corroboration in signers/session_observation.py",
  "record_type": "flowstate-review-execution-v1",
  "review_payload_sha256": "9e30a645e811284996cf03b667e4b4002535841bcbf5aa526f9caf72eae5b289",
  "reviewer": {
    "actor_id": "user:pin-owner:Code-Reviewer",
    "identity_evidence": "local pi harness store sessions: session 01a2b3c4-8d8e-7061-9621-50a9cec592e1 (01a2b3c4-8d8e-7061-9621-50a9cec592e1) transcript references 2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a, 733; answered by anthropic/claude-sonnet-5-5",
    "role": "verifier",
    "run_id": "01a2b3c4-8d8e-7061-9621-50a9cec592e1:2026-11-27T10:00:00.000Z",
    "session_id": "01a2b3c4-8d8e-7061-9621-50a9cec592e1"
  },
  "state": "completed",
  "verdict": "PASS"
}""",
    "8548e8e6a5158ed5c7486a96ef99b0110ad19f4602203f315c9fe3976dbe0fc3",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f31303a7331323a636f6d706c657465645f617469313739"  # payload, hex
    "353737333630303b7331313a696d706c656d656e7465726f353a73383a6163746f725f69647333303a757365"
    "723a70696e2d6f776e65723a53656e696f722d456e67696e6565727331373a6964656e746974795f65766964"
    "656e6365733232303a6c6f63616c207069206861726e6573732073746f72652073657373696f6e733a207365"
    "7373696f6e2030316133633464352d396539662d373036312d393632312d3530613963656335393265322028"
    "30316133633464352d396539662d373036312d393632312d35306139636563353932653229207472616e7363"
    "72697074207265666572656e6365732032663663396531613462336435633765386639306131623263336434"
    "6535663630373138323933613b20616e73776572656420627920616e7468726f7069632f636c617564652d73"
    "6f6e6e65742d352d3573343a726f6c657331313a696d706c656d656e74657273363a72756e5f69647336313a"
    "30316133633464352d396539662d373036312d393632312d3530613963656335393265323a323032362d3131"
    "2d32375431303a30303a30302e3030305a7331303a73657373696f6e5f69647333363a30316133633464352d"
    "396539662d373036312d393632312d35306139636563353932653273393a6973737565645f61746931373935"
    "3737333630303b7331323a6d657461646174615f7265667337303a64726f70626f783a2f466c6f7753746174"
    "652f4d657461646174612f617474656d7074732f323032362d31312d32372d7369676e6572312f6578656375"
    "74696f6e2e6a736f6e7331313a6f627365727665645f62797337353a6c6f63616c206861726e657373207365"
    "7373696f6e2073746f726520636f72726f626f726174696f6e20696e207369676e6572732f73657373696f6e"
    "5f6f62736572766174696f6e2e70797331313a7265636f72645f747970657332393a666c6f7773746174652d"
    "7265766965772d657865637574696f6e2d76317332313a7265766965775f7061796c6f61645f736861323536"
    "7336343a39653330613634356538313132383439393663663033623636376534623430303235333538343162"
    "63626635616135323666396361663732656165356232383973383a72657669657765726f353a73383a616374"
    "6f725f69647332383a757365723a70696e2d6f776e65723a436f64652d52657669657765727331373a696465"
    "6e746974795f65766964656e6365733232353a6c6f63616c207069206861726e6573732073746f7265207365"
    "7373696f6e733a2073657373696f6e2030316132623363342d386438652d373036312d393632312d35306139"
    "6365633539326531202830316132623363342d386438652d373036312d393632312d35306139636563353932"
    "653129207472616e736372697074207265666572656e63657320326636633965316134623364356337653866"
    "393061316232633364346535663630373138323933612c203733333b20616e73776572656420627920616e74"
    "68726f7069632f636c617564652d736f6e6e65742d352d3573343a726f6c6573383a76657269666965727336"
    "3a72756e5f69647336313a30316132623363342d386438652d373036312d393632312d353061396365633539"
    "3265313a323032362d31312d32375431303a30303a30302e3030305a7331303a73657373696f6e5f69647333"
    "363a30316132623363342d386438652d373036312d393632312d35306139636563353932653173353a737461"
    "746573393a636f6d706c6574656473373a7665726469637473343a50415353",
    "4675aa77ff20a7f648c6e797b8e37b03b349f760c5c48547867046b10bc2e2e1",  # payload_sha256
    "ba8112fa4ba3d6f934b2ad2aa06966023d56e1eeb0b2d5b74b5dd6ec152ba690",  # key_id
    "7da1ffafd7f43674eae4d9cdf5e1611308ecbfadd6e018ee2b572375240e6564700b177ab68c6eb96fabfcb2bff87227b993211ff8b1c459b3135f4f0b2b980b",  # signature
)

PLAN_APPROVAL_PIN = Pin(
    b"""{
  "approved_at": "2026-11-27T10:00:00Z",
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",
    "signature": "c071dde934f8de7a94df231e25f0ae8466f5a6506b641d466a71aa4d1f692a014258c3f962a78386be0bc7b94deeafce6f7a60f5de5ba86c10931ee52a18e70c"
  },
  "author_session": "01a3c4d5-9e9f-7061-9621-50a9cec592e2",
  "delivered_commit": "",
  "findings": [
    {
      "id": "F1",
      "severity": "P3",
      "status": "resolved"
    }
  ],
  "packet_id": "PLAN-SDLC-001/SIGNER1",
  "packet_ref": "dropbox:/FlowState/Metadata/attempts/2026-11-27-signer1/packet.json",
  "packet_sha256": "9116b92da6b3a2731b3923f10999a774f32cfe91908713d52be8557d706967d4",
  "plan_ref": "dropbox:/FlowState/Knowledge/Plans/PLAN-SDLC-001-r11-continuous-reconciliation.md",
  "plan_sha256": "8410e7edf94cebcd3e5a4a0930a3fad4c112603a45a1ba4423334e485ec6c1b3",
  "protected_paths_approved": [
    "signers/attest.py",
    "signers/plan_approval.py"
  ],
  "record_type": "flowstate-plan-approval-v1",
  "reviewer": {
    "actor": "user.pin-owner.plan-reviewer",
    "evidence": "local pi harness store: session 01a2b3c4-8d8e-7061-9621-50a9cec592e1 transcript references the plan and packet digests; answered by anthropic/claude-sonnet-5-5",
    "session": "01a2b3c4-8d8e-7061-9621-50a9cec592e1"
  },
  "verdict": "ACCEPT"
}""",
    "64af5f82bef03a960efeeb5419c45abc0ca1af2355138a6169f5278a911816d3",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f31333a7331313a617070726f7665645f61747332303a32"  # payload, hex
    "3032362d31312d32375431303a30303a30305a7331343a617574686f725f73657373696f6e7333363a303161"
    "33633464352d396539662d373036312d393632312d3530613963656335393265327331363a64656c69766572"
    "65645f636f6d6d697473303a73383a66696e64696e677361313a6f333a73323a696473323a463173383a7365"
    "76657269747973323a503373363a73746174757373383a7265736f6c76656473393a7061636b65745f696473"
    "32313a504c414e2d53444c432d3030312f5349474e4552317331303a7061636b65745f7265667336373a6472"
    "6f70626f783a2f466c6f7753746174652f4d657461646174612f617474656d7074732f323032362d31312d32"
    "372d7369676e6572312f7061636b65742e6a736f6e7331333a7061636b65745f7368613235367336343a3931"
    "3136623932646136623361323733316233393233663130393939613737346633326366653931393038373133"
    "64353262653835353764373036393637643473383a706c616e5f7265667338313a64726f70626f783a2f466c"
    "6f7753746174652f4b6e6f776c656467652f506c616e732f504c414e2d53444c432d3030312d7231312d636f"
    "6e74696e756f75732d7265636f6e63696c696174696f6e2e6d647331313a706c616e5f736861323536733634"
    "3a38343130653765646639346365626364336535613461303933306133666164346331313236303361343561"
    "3162613434323333333465343835656336633162337332343a70726f7465637465645f70617468735f617070"
    "726f76656461323a7331373a7369676e6572732f6174746573742e70797332343a7369676e6572732f706c61"
    "6e5f617070726f76616c2e70797331313a7265636f72645f747970657332363a666c6f7773746174652d706c"
    "616e2d617070726f76616c2d763173383a72657669657765726f333a73353a6163746f727332383a75736572"
    "2e70696e2d6f776e65722e706c616e2d726576696577657273383a65766964656e6365733135393a6c6f6361"
    "6c207069206861726e6573732073746f72653a2073657373696f6e2030316132623363342d386438652d3730"
    "36312d393632312d353061396365633539326531207472616e736372697074207265666572656e6365732074"
    "686520706c616e20616e64207061636b657420646967657374733b20616e73776572656420627920616e7468"
    "726f7069632f636c617564652d736f6e6e65742d352d3573373a73657373696f6e7333363a30316132623363"
    "342d386438652d373036312d393632312d35306139636563353932653173373a7665726469637473363a4143"
    "43455054",
    "afce415e082b61a176f97289f90f48712937640032bd589af4179944be8ce311",  # payload_sha256
    "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",  # key_id
    "c071dde934f8de7a94df231e25f0ae8466f5a6506b641d466a71aa4d1f692a014258c3f962a78386be0bc7b94deeafce6f7a60f5de5ba86c10931ee52a18e70c",  # signature
)

ACTIVATION_PIN = Pin(
    b"""{
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",
    "signature": "1a9504087f212d349e6bcce15f64d7d54b61e944e790031980262c20484f2163e51335d5f701e9639a43a5f367cb983ea6cd5f36e73cd19cc1181b124d86a60a"
  },
  "exempt": [
    {
      "head_sha": "2f6c9e1a4b3d5c7e8f90a1b2c3d4e5f60718293a",
      "pr_number": 733
    },
    {
      "head_sha": "9a8b7c6d5e4f30415263748596a7b8c9d0e1f2a3",
      "pr_number": 734
    }
  ],
  "issued_at": "2026-11-27T10:00:00Z",
  "record_type": "flowstate-activation-v1"
}""",
    "c5fc0a316770325cb07938d6b1874a9900c76122040e14ec267323488222b9d0",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f333a73363a6578656d707461323a6f323a73383a686561"  # payload, hex
    "645f7368617334303a3266366339653161346233643563376538663930613162326333643465356636303731"
    "383239336173393a70725f6e756d626572693733333b6f323a73383a686561645f7368617334303a39613862"
    "37633664356534663330343135323633373438353936613762386339643065316632613373393a70725f6e75"
    "6d626572693733343b73393a6973737565645f61747332303a323032362d31312d32375431303a30303a3030"
    "5a7331313a7265636f72645f747970657332333a666c6f7773746174652d61637469766174696f6e2d7631",
    "9d7f7682290dc21d92626f634c8ce435c26c5092afe08596e8612eca7490698f",  # payload_sha256
    "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",  # key_id
    "1a9504087f212d349e6bcce15f64d7d54b61e944e790031980262c20484f2163e51335d5f701e9639a43a5f367cb983ea6cd5f36e73cd19cc1181b124d86a60a",  # signature
)


class FrozenDatetime(datetime):
    """`datetime` as `plan_approval.py` sees it: `now()` is the fixed clock."""

    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(FIXED_NOW, tz)


class PinFixture(spec.SignerFixture):
    """The signer fixture under the fixed inputs: clock, store owner, store path and config."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.review_public = pa.public_key_hex(self.review_key)
        self.execution_public = pa.public_key_hex(self.execution_key)
        patches = [
            mock.patch.object(so, "PI_SESSIONS_DIR", "sessions"),
            mock.patch.object(so.pwd, "getpwuid", return_value=OWNER),
            mock.patch.object(attest.time, "time", return_value=FIXED_NOW),
            mock.patch.object(pa, "datetime", FrozenDatetime),
            # `execution` reads the review key from config.json; the test's own key stands in, so no
            # real config is read.
            mock.patch.object(attest.common, "load_config", return_value={"review_key": self.review_public}),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def code_review_sessions(self):
        """The two Pi sessions of a review: the verifier's transcript names the head and the PR."""
        spec.write_session(self.sessions, VERIFIER, "Code-Reviewer",
                           ["reviewed head {0} of PR {1}: PASS".format(HEAD_SHA, PR_NUMBER)])
        spec.write_session(self.sessions, IMPLEMENTER, "Senior-Engineer", ["implemented head " + HEAD_SHA])

    def review(self, out):
        """`attest.py review` over the fixed inputs."""
        self.code_review_sessions()
        findings = spec.write(os.path.join(self.tmp, "review-findings.json"), json.dumps(FINDINGS))
        options = {"metadata_ref": METADATA_REF, "head_sha": HEAD_SHA, "base_sha": BASE_SHA,
                   "pr_number": str(PR_NUMBER), "reviewer_session": VERIFIER,
                   "implementer_session": IMPLEMENTER, "findings": findings, "summary": SUMMARY,
                   "oracle_evidence": ORACLE_EVIDENCE, "execution_ref": EXECUTION_REF, "ttl": 3600,
                   "out": out}
        with spec.quiet():
            return attest.cmd_review(argparse.Namespace(**options))

    def execution(self, review_raw, out):
        """`attest.py execution` over the given review record bytes."""
        self.code_review_sessions()
        review_file = spec.write(os.path.join(self.attempt, "review.json"), review_raw)
        with spec.quiet():
            return attest.cmd_execution(argparse.Namespace(review_file=review_file, out=out))

    def activation(self, out):
        """`attest.py activation` over EXEMPT."""
        exempt = spec.write(os.path.join(self.tmp, "exempt.json"), json.dumps(EXEMPT))
        with spec.quiet():
            return pa.cmd_activation(argparse.Namespace(exempt=exempt, out=out))


def written_pin(raw):
    """The pin of a record the signer has just written."""
    record = json.loads(raw)
    payload = canonical_payload(record)
    return Pin(raw, hashlib.sha256(raw).hexdigest(), payload.hex(), hashlib.sha256(payload).hexdigest(),
               record["attestation"]["key_id"], record["attestation"]["signature"])


def pin_block(name, written):
    """The constant `name` as the signer wrote the record just now, ready to paste."""
    chunks = ['    "{0}"'.format(written.payload[at:at + 88]) for at in range(0, len(written.payload), 88)]
    chunks = chunks or ['    ""']
    chunks[0] += "  # payload, hex"
    chunks[-1] += ","
    return "\n".join([
        "{0} = Pin(".format(name),
        '    b"""{0}""",'.format(written.record.decode("ascii")),
        '    "{0}",  # record_sha256'.format(written.record_sha256),
        *chunks,
        '    "{0}",  # payload_sha256'.format(written.payload_sha256),
        '    "{0}",  # key_id'.format(written.key_id),
        '    "{0}",  # signature'.format(written.signature),
        ")",
    ])


def assertPinned(test, label, name, raw, pinned, public):
    """Fail naming the fields that differ, printing the record as written today; then verify the pin."""
    written = written_pin(raw)
    differing = [field for field in Pin._fields if getattr(written, field) != getattr(pinned, field)]
    test.assertEqual(differing, [], "the {0} differs from {1} in: {2}. As written today:\n{3}".format(
        label, name, ", ".join(differing), pin_block(name, written)))
    verify_signature(json.loads(raw), public)  # the pin is a record the gate's verifier accepts


class ReviewRecordPinTest(PinFixture, unittest.TestCase):
    def test_review_record_bytes_are_pinned(self):
        out = os.path.join(self.attempt, "review.json")
        self.assertEqual(self.review(out), 0)
        assertPinned(self, "review record", "REVIEW_PIN", spec.read_bytes(out), REVIEW_PIN, self.review_public)

    def test_one_moved_signed_field_fails_the_pin(self):
        out = os.path.join(self.attempt, "review.json")
        with mock.patch.object(attest.common, "REPOSITORY", "other/project"):
            self.review(out)
            with self.assertRaises(AssertionError) as raised:
                assertPinned(self, "review record", "REVIEW_PIN", spec.read_bytes(out), REVIEW_PIN,
                             self.review_public)
        self.assertIn("the review record differs from REVIEW_PIN in: record, record_sha256, payload, "
                     "payload_sha256, signature", str(raised.exception))


class ExecutionRecordPinTest(PinFixture, unittest.TestCase):
    def test_execution_record_bytes_are_pinned(self):
        out = os.path.join(self.attempt, "execution.json")
        # The input is the pinned review record, so the execution record is a function of known bytes.
        self.assertEqual(self.execution(REVIEW_PIN.record, out), 0)
        raw = spec.read_bytes(out)
        assertPinned(self, "execution record", "EXECUTION_PIN", raw, EXECUTION_PIN, self.execution_public)
        self.assertEqual(json.loads(raw)["review_payload_sha256"], REVIEW_PIN.payload_sha256)


class PlanApprovalReceiptPinTest(PinFixture, unittest.TestCase):
    def test_plan_approval_receipt_bytes_are_pinned(self):
        self.assertEqual(self.sign(), 0)
        assertPinned(self, "plan-approval receipt", "PLAN_APPROVAL_PIN", spec.read_bytes(self.out),
                     PLAN_APPROVAL_PIN, self.public)


class ActivationRecordPinTest(PinFixture, unittest.TestCase):
    def test_activation_record_bytes_are_pinned(self):
        out = os.path.join(self.attempt, "activation.json")
        self.assertEqual(self.activation(out), 0)
        assertPinned(self, "activation record", "ACTIVATION_PIN", spec.read_bytes(out), ACTIVATION_PIN,
                     self.public)


if __name__ == "__main__":
    unittest.main()
