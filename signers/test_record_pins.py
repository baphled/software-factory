"""Byte pins of the four signed record types (plan step A1, records (a) and (d)).

`test_attest_plan_approval.py` proves what the signer refuses and which keys a record holds. The pins
here hold the exact bytes the signer writes today under the import home's profile (a copy of the blank one), so
that a change which moves one signed field by one character fails here, and in no later diff do these constants
change:

  - `REVIEW_PIN` and `EXECUTION_PIN`: the agent-review and review-execution records, of the profile's
    `records.agent_review_type` and `records.review_execution_type` (`attest.py`),
  - `PLAN_APPROVAL_PIN` and `ACTIVATION_PIN`: the plan-approval receipt and the activation record, of the
    profile's `records.plan_approval_type` and `records.activation_type` (`plan_approval.py`).

The record type, the repository, the references and the packet reference inside each pin are the profile's
values: with another profile they are other bytes, by design, and the pins would be re-taken for it.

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
import test_plan_approval_commands as commands  # noqa: E402  (the stand-in project commands)

import attest  # noqa: E402
import plan_approval as pa  # noqa: E402
import session_observation as so  # noqa: E402
canonical_payload, verify_signature = attest.canonical_payload, spec.verify_signature

Pin = collections.namedtuple("Pin", "record record_sha256 payload payload_sha256 key_id signature")

REVIEW_SIGNER = "01a4d5e6-aeaf-7061-9621-50a9cec592e4"  # the signer turn that runs `review` and `execution`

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
METADATA_REF = spec.ATTEMPTS_REF + "/" + spec.ATTEMPT + "/review.json"
EXECUTION_REF = spec.ATTEMPTS_REF + "/" + spec.ATTEMPT + "/execution.json"
EXEMPT = [{"pr_number": 734, "head_sha": BASE_SHA}, {"pr_number": PR_NUMBER, "head_sha": HEAD_SHA}]

# The pins: the four records as the signer wrote them on 8 December 2026 under the blank profile, at the
# job project-agnostic. Never edit a pin to make it pass: a difference here is a change in a signed record, and
# it belongs to the job that makes it on purpose and re-takes it.
REVIEW_PIN = Pin(
    b"""{
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "c945cbf2a5602002141e2fb9d17054d6ca069951df73f49d1f8aca87f9878f60",
    "signature": "2bb3da6b867a972794ebef3282e1befe8bb93db17d648519144e12fde6b449a67a8cd9bec95495b99d37fbb41663cb3cd50513ccad6081be2c8568da7fef6a0b"
  },
  "base_sha": "9a8b7c6d5e4f30415263748596a7b8c9d0e1f2a3",
  "execution_ref": "local:/blank/Metadata/attempts/2026-11-27-signer1/execution.json",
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
  "metadata_ref": "local:/blank/Metadata/attempts/2026-11-27-signer1/review.json",
  "negative_oracle": {
    "evidence": "the negative oracle refused a forged record",
    "result": "PASS"
  },
  "pr_number": 733,
  "record_type": "blank-agent-review-v1",
  "repository": "example/blank",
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
    "bf1162da12d4ffbd393ec49bdfba847e69ca82d8c674492e4b560cc8e4973712",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f31353a73383a626173655f7368617334303a3961386237"  # payload, hex
    "63366435653466333034313532363337343835393661376238633964306531663261337331333a6578656375"
    "74696f6e5f7265667336343a6c6f63616c3a2f626c616e6b2f4d657461646174612f617474656d7074732f32"
    "3032362d31312d32372d7369676e6572312f657865637574696f6e2e6a736f6e7331303a657870697265735f"
    "617469313739353737373230303b73383a66696e64696e677361313a6f333a73323a696473323a463173383a"
    "736576657269747973323a503373363a73746174757373383a7265736f6c76656473383a686561645f736861"
    "7334303a32663663396531613462336435633765386639306131623263336434653566363037313832393361"
    "7331313a696d706c656d656e7465726f353a73383a6163746f725f69647333303a757365723a70696e2d6f77"
    "6e65723a53656e696f722d456e67696e6565727331373a6964656e746974795f65766964656e636573323230"
    "3a6c6f63616c207069206861726e6573732073746f72652073657373696f6e733a2073657373696f6e203031"
    "6133633464352d396539662d373036312d393632312d35306139636563353932653220283031613363346435"
    "2d396539662d373036312d393632312d35306139636563353932653229207472616e73637269707420726566"
    "6572656e63657320326636633965316134623364356337653866393061316232633364346535663630373138"
    "323933613b20616e73776572656420627920616e7468726f7069632f636c617564652d736f6e6e65742d352d"
    "3573343a726f6c657331313a696d706c656d656e74657273363a72756e5f69647336313a3031613363346435"
    "2d396539662d373036312d393632312d3530613963656335393265323a323032362d31312d32375431303a30"
    "303a30302e3030305a7331303a73657373696f6e5f69647333363a30316133633464352d396539662d373036"
    "312d393632312d35306139636563353932653273393a6973737565645f617469313739353737333630303b73"
    "31323a6d657461646174615f7265667336313a6c6f63616c3a2f626c616e6b2f4d657461646174612f617474"
    "656d7074732f323032362d31312d32372d7369676e6572312f7265766965772e6a736f6e7331353a6e656761"
    "746976655f6f7261636c656f323a73383a65766964656e63657334333a746865206e65676174697665206f72"
    "61636c652072656675736564206120666f72676564207265636f726473363a726573756c7473343a50415353"
    "73393a70725f6e756d626572693733333b7331313a7265636f72645f747970657332313a626c616e6b2d6167"
    "656e742d7265766965772d76317331303a7265706f7369746f72797331333a6578616d706c652f626c616e6b"
    "73383a72657669657765726f353a73383a6163746f725f69647332383a757365723a70696e2d6f776e65723a"
    "436f64652d52657669657765727331373a6964656e746974795f65766964656e6365733232353a6c6f63616c"
    "207069206861726e6573732073746f72652073657373696f6e733a2073657373696f6e203031613262336334"
    "2d386438652d373036312d393632312d353061396365633539326531202830316132623363342d386438652d"
    "373036312d393632312d35306139636563353932653129207472616e736372697074207265666572656e6365"
    "7320326636633965316134623364356337653866393061316232633364346535663630373138323933612c20"
    "3733333b20616e73776572656420627920616e7468726f7069632f636c617564652d736f6e6e65742d352d35"
    "73343a726f6c6573383a766572696669657273363a72756e5f69647336313a30316132623363342d38643865"
    "2d373036312d393632312d3530613963656335393265313a323032362d31312d32375431303a30303a30302e"
    "3030305a7331303a73657373696f6e5f69647333363a30316132623363342d386438652d373036312d393632"
    "312d35306139636563353932653173373a73756d6d6172797334303a4f6e65206d696e6f722066696e64696e"
    "672c207265736f6c7665643b206e6f20626c6f636b65722e73373a7665726469637473343a50415353",
    "84e0385fbb5c362d2a200101e0243021bdff2b573c0aef45f8ac21ca12a41676",  # payload_sha256
    "c945cbf2a5602002141e2fb9d17054d6ca069951df73f49d1f8aca87f9878f60",  # key_id
    "2bb3da6b867a972794ebef3282e1befe8bb93db17d648519144e12fde6b449a67a8cd9bec95495b99d37fbb41663cb3cd50513ccad6081be2c8568da7fef6a0b",  # signature
)

EXECUTION_PIN = Pin(
    b"""{
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "ba8112fa4ba3d6f934b2ad2aa06966023d56e1eeb0b2d5b74b5dd6ec152ba690",
    "signature": "f78c1d40379b5a3abd1825ba388fbcaa54c2ac74b574e4ad7075dbb4e3c166a39489c7805b6e82005a47346c111a3a53461756edd293157408cb5b9afb586506"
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
  "metadata_ref": "local:/blank/Metadata/attempts/2026-11-27-signer1/execution.json",
  "observed_by": "local harness session store corroboration in signers/session_observation.py",
  "record_type": "blank-review-execution-v1",
  "review_payload_sha256": "84e0385fbb5c362d2a200101e0243021bdff2b573c0aef45f8ac21ca12a41676",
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
    "3796e7b5421f7c270e83041d67195136bf7cf7f484add728e4273feab6a5ce04",  # record_sha256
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
    "3737333630303b7331323a6d657461646174615f7265667336343a6c6f63616c3a2f626c616e6b2f4d657461"
    "646174612f617474656d7074732f323032362d31312d32372d7369676e6572312f657865637574696f6e2e6a"
    "736f6e7331313a6f627365727665645f62797337353a6c6f63616c206861726e6573732073657373696f6e20"
    "73746f726520636f72726f626f726174696f6e20696e207369676e6572732f73657373696f6e5f6f62736572"
    "766174696f6e2e70797331313a7265636f72645f747970657332353a626c616e6b2d7265766965772d657865"
    "637574696f6e2d76317332313a7265766965775f7061796c6f61645f7368613235367336343a383465303338"
    "3566626235633336326432613230303130316530323433303231626466663262353733633061656634356638"
    "616332316361313261343136373673383a72657669657765726f353a73383a6163746f725f69647332383a75"
    "7365723a70696e2d6f776e65723a436f64652d52657669657765727331373a6964656e746974795f65766964"
    "656e6365733232353a6c6f63616c207069206861726e6573732073746f72652073657373696f6e733a207365"
    "7373696f6e2030316132623363342d386438652d373036312d393632312d3530613963656335393265312028"
    "30316132623363342d386438652d373036312d393632312d35306139636563353932653129207472616e7363"
    "72697074207265666572656e6365732032663663396531613462336435633765386639306131623263336434"
    "6535663630373138323933612c203733333b20616e73776572656420627920616e7468726f7069632f636c61"
    "7564652d736f6e6e65742d352d3573343a726f6c6573383a766572696669657273363a72756e5f6964733631"
    "3a30316132623363342d386438652d373036312d393632312d3530613963656335393265313a323032362d31"
    "312d32375431303a30303a30302e3030305a7331303a73657373696f6e5f69647333363a3031613262336334"
    "2d386438652d373036312d393632312d35306139636563353932653173353a737461746573393a636f6d706c"
    "6574656473373a7665726469637473343a50415353",
    "a3a4d67465aec59fcdfce41046abb7fbb9fef968927f25ca94c6ec4dbb9db837",  # payload_sha256
    "ba8112fa4ba3d6f934b2ad2aa06966023d56e1eeb0b2d5b74b5dd6ec152ba690",  # key_id
    "f78c1d40379b5a3abd1825ba388fbcaa54c2ac74b574e4ad7075dbb4e3c166a39489c7805b6e82005a47346c111a3a53461756edd293157408cb5b9afb586506",  # signature
)

PLAN_APPROVAL_PIN = Pin(
    b"""{
  "approved_at": "2026-11-27T10:00:00Z",
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",
    "signature": "e1b486438e4d0ac487cd13ba6143b21de7d5c1cf1ecc96ccd21ef35986426ab5f652f52072c3d1f1a9f92db0ce40a908fed79d6837272b5f4b0aa7cdeb376f0f"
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
  "packet_id": "PLAN-EXAMPLE-001/SIGNER1",
  "packet_ref": "local:/blank/Metadata/attempts/2026-11-27-signer1/packet.json",
  "packet_sha256": "f302757c4773ed176aa531fd329b72fb7d6bb6637c47dcf82a5f717a5593f553",
  "plan_ref": "local:/blank/Knowledge/Plans/PLAN-EXAMPLE-001-r1-signing.md",
  "plan_sha256": "20ab6960ab5f503542f01a83396d0eeb6e82413b5a12acda67dc58793e2de899",
  "protected_paths_approved": [
    "signers/attest.py",
    "signers/plan_approval.py"
  ],
  "record_type": "blank-plan-approval-v1",
  "reviewer": {
    "actor": "user.pin-owner.plan-reviewer",
    "evidence": "local pi harness store: session 01a2b3c4-8d8e-7061-9621-50a9cec592e1 transcript references the plan and packet digests; answered by anthropic/claude-sonnet-5-5",
    "session": "01a2b3c4-8d8e-7061-9621-50a9cec592e1"
  },
  "verdict": "ACCEPT"
}""",
    "538eb81040c3ae5833d2f70d0898f71570702f59174468ec0e879327f268d999",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f31333a7331313a617070726f7665645f61747332303a32"  # payload, hex
    "3032362d31312d32375431303a30303a30305a7331343a617574686f725f73657373696f6e7333363a303161"
    "33633464352d396539662d373036312d393632312d3530613963656335393265327331363a64656c69766572"
    "65645f636f6d6d697473303a73383a66696e64696e677361313a6f333a73323a696473323a463173383a7365"
    "76657269747973323a503373363a73746174757373383a7265736f6c76656473393a7061636b65745f696473"
    "32343a504c414e2d4558414d504c452d3030312f5349474e4552317331303a7061636b65745f726566733631"
    "3a6c6f63616c3a2f626c616e6b2f4d657461646174612f617474656d7074732f323032362d31312d32372d73"
    "69676e6572312f7061636b65742e6a736f6e7331333a7061636b65745f7368613235367336343a6633303237"
    "3537633437373365643137366161353331666433323962373266623764366262363633376334376463663832"
    "61356637313761353539336635353373383a706c616e5f7265667335393a6c6f63616c3a2f626c616e6b2f4b"
    "6e6f776c656467652f506c616e732f504c414e2d4558414d504c452d3030312d72312d7369676e696e672e6d"
    "647331313a706c616e5f7368613235367336343a323061623639363061623566353033353432663031613833"
    "333936643065656236653832343133623561313261636461363764633538373933653264653839397332343a"
    "70726f7465637465645f70617468735f617070726f76656461323a7331373a7369676e6572732f6174746573"
    "742e70797332343a7369676e6572732f706c616e5f617070726f76616c2e70797331313a7265636f72645f74"
    "7970657332323a626c616e6b2d706c616e2d617070726f76616c2d763173383a72657669657765726f333a73"
    "353a6163746f727332383a757365722e70696e2d6f776e65722e706c616e2d726576696577657273383a6576"
    "6964656e6365733135393a6c6f63616c207069206861726e6573732073746f72653a2073657373696f6e2030"
    "316132623363342d386438652d373036312d393632312d353061396365633539326531207472616e73637269"
    "7074207265666572656e6365732074686520706c616e20616e64207061636b657420646967657374733b2061"
    "6e73776572656420627920616e7468726f7069632f636c617564652d736f6e6e65742d352d3573373a736573"
    "73696f6e7333363a30316132623363342d386438652d373036312d393632312d353061396365633539326531"
    "73373a7665726469637473363a414343455054",
    "857b7cbbb442e240efb11a96d5fd5be1b49347f2135f2272f7bb3ddcc85f0b14",  # payload_sha256
    "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",  # key_id
    "e1b486438e4d0ac487cd13ba6143b21de7d5c1cf1ecc96ccd21ef35986426ab5f652f52072c3d1f1a9f92db0ce40a908fed79d6837272b5f4b0aa7cdeb376f0f",  # signature
)

ACTIVATION_PIN = Pin(
    b"""{
  "attestation": {
    "algorithm": "Ed25519",
    "key_id": "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",
    "signature": "25518b73b5934212420ba3d38266c5400ee26cbc92cb98b0f11cb739eb68eea3caffbe1dcff4bbe22f324fa93d7f3be11ae0e4e196f19ac29c5ab74b147f760e"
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
  "record_type": "blank-activation-v1"
}""",
    "2671e34fce4ad184f257106d2557dd914f678d62995163f9f66679bc721ad16b",  # record_sha256
    "464c4f5753544154452d5245564945572d5631006f333a73363a6578656d707461323a6f323a73383a686561"  # payload, hex
    "645f7368617334303a3266366339653161346233643563376538663930613162326333643465356636303731"
    "383239336173393a70725f6e756d626572693733333b6f323a73383a686561645f7368617334303a39613862"
    "37633664356534663330343135323633373438353936613762386339643065316632613373393a70725f6e75"
    "6d626572693733343b73393a6973737565645f61747332303a323032362d31312d32375431303a30303a3030"
    "5a7331313a7265636f72645f747970657331393a626c616e6b2d61637469766174696f6e2d7631",
    "9355aa962a9b7c4ad68c6d6c653f0586d7d3c64fdc0d9a14f10c3d005691a0a2",  # payload_sha256
    "65b60673d6ed884bf01c2c222d82ada0740f29ac3355d6a925c81f17f47a27b8",  # key_id
    "25518b73b5934212420ba3d38266c5400ee26cbc92cb98b0f11cb739eb68eea3caffbe1dcff4bbe22f324fa93d7f3be11ae0e4e196f19ac29c5ab74b147f760e",  # signature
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
            mock.patch.dict(so.DEFAULT_STORES, {"pi": "sessions"}),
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

    def as_review_signer(self):
        """The running session (`PI_SESSION_ID`) of `review` and `execution`: a third one, a signer turn that names
        the head and the PR."""
        spec.write_session(self.sessions, REVIEW_SIGNER, "factory-signer",
                           ["sign head {0} of PR {1}".format(HEAD_SHA, PR_NUMBER)])
        patcher = mock.patch.dict(os.environ, {"PI_SESSION_ID": REVIEW_SIGNER})  # restored after the test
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
    def setUp(self):
        super().setUp()
        self.as_review_signer()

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
    def setUp(self):
        super().setUp()
        self.as_review_signer()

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


class PlanApprovalReceiptCommandPathPinTest(commands.CommandFixture, PlanApprovalReceiptPinTest):
    """The same receipt, against the same PLAN_APPROVAL_PIN, with the project's work-model commands run instead of the
    embedded programs: the receipt's bytes do not depend on the path."""

    def setUp(self):
        super().setUp()
        self.use()

    def test_the_command_path_ran(self):
        self.assertEqual(self.sign(), 0)
        self.assertRegex(self.stderr.getvalue(), r"^plan-approval: command path; ids=scripts/work_commands\.py ")


class ActivationRecordPinTest(PinFixture, unittest.TestCase):
    def test_activation_record_bytes_are_pinned(self):
        out = os.path.join(self.attempt, "activation.json")
        self.assertEqual(self.activation(out), 0)
        assertPinned(self, "activation record", "ACTIVATION_PIN", spec.read_bytes(out), ACTIVATION_PIN,
                     self.public)


if __name__ == "__main__":
    unittest.main()
