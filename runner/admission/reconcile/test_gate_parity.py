"""Parity: the gate decides what the source project's gate decided at its frozen commit, on recorded inputs.

`RECORDED` holds recipes (named mutations of the example fixtures of test_gate.py) and, per step, the
decision the source project's gate made on the same recipe, recorded at commit e1636b98 by the generator kept in
the job folder. The refusal text is compared with the attempt folder and the trailer name replaced by placeholders.
"""
import json
import tempfile
import unittest
from types import SimpleNamespace
from runner.admission.reconcile import test_gate
from runner.admission.reconcile.config import ReconcileError
from runner.admission.reconcile.gate import World, decide

RECORDED = r'''
[
{"expect":[{"code":0,"record":{"checkpoint":"pre-push","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}}],"name":"clean pre-push","steps":[{"checkpoint":"pre-push"}]},
{"expect":[{"code":0,"record":null}],"name":"activation signed","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"signed"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation unsigned","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"unsigned"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation other-key","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"other-key"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation future","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"future"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation bad-moment","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"bad-moment"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation other-head","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"other-head"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation extra-key","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"extra-key"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"activation malformed-entry","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","mutate":{"activation":"malformed-entry"}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"no activation ref","steps":[{"checkpoint":"pre-push","message":"feat: no trailer","options":{"activation_ref":""}}]},
{"expect":[{"code":1,"error":"evidence refused: one valid <TRAILER> reference required per commit"}],"name":"no trailer","steps":[{"checkpoint":"pre-push","message":"feat: no trailer"}]},
{"expect":[{"code":1,"error":"the admission record's packet_id does not bind this packet to the candidate commit: <ATTEMPT>admission.json"}],"name":"another packet in the admission record","steps":[{"checkpoint":"pre-push","mutate":{"admission":1}}]},
{"expect":[{"code":1,"error":"the stored packet is PLAN-X-001/OTHER1, not the requested one"}],"name":"another stored packet","steps":[{"checkpoint":"pre-push","mutate":{"stored":1}}]},
{"expect":[{"code":1,"error":"the admission record's packet_sha256 does not bind this packet to the candidate commit: <ATTEMPT>admission.json"}],"name":"changed packet bytes","steps":[{"checkpoint":"pre-push","mutate":{"packet":1}}]},
{"expect":[{"code":1,"error":"approval receipt keys must be exactly record_type, packet_id, packet_ref, packet_sha256, plan_ref, plan_sha256, reviewer, author_session, protected_paths_approved, verdict, findings, approved_at, delivered_commit, attestation: missing ['approved_at', 'attestation', 'author_session', 'delivered_commit', 'findings', 'packet_id', 'packet_ref', 'packet_sha256', 'plan_ref', 'plan_sha256', 'protected_paths_approved', 'record_type', 'reviewer', 'verdict'], unexpected []"}],"name":"no approval","steps":[{"checkpoint":"pre-push","mutate":{"approval":"empty"}}]},
{"expect":[{"code":1,"error":"approval receipt refused: verdict is not ACCEPT"}],"name":"rejected verdict","steps":[{"checkpoint":"pre-push","mutate":{"approval":"reject"}}]},
{"expect":[{"code":1,"error":"scope refused: changed path outside allowed_paths: internal/app/rogue.go"}],"name":"out of scope change","steps":[{"checkpoint":"pre-push","diffs":[["TIP","HEAD",["internal/app/rogue.go"]]]}]},
{"expect":[{"code":1,"error":"scope refused: changed path outside allowed_paths: <PROTECTED>"}],"name":"protected path unapproved","steps":[{"checkpoint":"pre-push","diffs":[["TIP","HEAD",["docs/gate.md","PROTECTED"]]]}]},
{"expect":[{"code":1,"error":"decide failed: OSError"}],"name":"unreadable plan","steps":[{"checkpoint":"pre-push","mutate":{"plan":1}}]},
{"expect":[{"code":1,"error":"duplicate work refused: deliverable already on the live target: docs/gate.md"}],"name":"deliverable already on target at pre-merge","steps":[{"checkpoint":"pre-merge","tree":{"docs/gate.md":"100644"}}]},
{"expect":[{"code":1,"error":"duplicate work refused: deliverable already on the live target: docs/gate.md"}],"name":"deliverable already on target at preflight","steps":[{"checkpoint":"preflight","tree":{"docs/gate.md":"100644"}}]},
{"expect":[{"code":0,"record":{"checkpoint":"pre-push","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}}],"name":"deliverable already on target at pre-push","steps":[{"checkpoint":"pre-push","tree":{"docs/gate.md":"100644"}}]},
{"expect":[{"code":0,"record":{"checkpoint":"closeout","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}}],"name":"deliverable already on target at closeout","steps":[{"checkpoint":"closeout","tree":{"docs/gate.md":"100644"}}]},
{"expect":[{"code":0,"record":{"checkpoint":"dispatch","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}}],"name":"deliverable already on target at dispatch","steps":[{"checkpoint":"dispatch","tree":{"docs/gate.md":"100644"}}]},
{"expect":[{"code":0,"record":{"checkpoint":"resume","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}}],"name":"deliverable already on target at resume","steps":[{"checkpoint":"resume","tree":{"docs/gate.md":"100644"}}]},
{"expect":[{"code":0,"record":null}],"name":"ci context","steps":[{"checkpoint":"pre-push","context":"ci","message":"feat: no trailer"}]},
{"expect":[{"code":0,"record":null}],"name":"no stored-record check at release-prepare","steps":[{"checkpoint":"release-prepare","message":"feat: no trailer"}]},
{"expect":[{"code":0,"record":null}],"name":"no stored-record check at release-publish","steps":[{"checkpoint":"release-publish","message":"feat: no trailer"}]},
{"expect":[{"code":0,"record":null}],"name":"no stored-record check at release-verify","steps":[{"checkpoint":"release-verify","message":"feat: no trailer"}]},
{"expect":[{"code":0,"record":null}],"name":"no stored-record check at session","steps":[{"checkpoint":"session","message":"feat: no trailer"}]},
{"expect":[{"code":0,"record":{"checkpoint":"pre-push","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}}],"name":"one retry succeeds","steps":[{"checkpoint":"pre-push","tips":["TIP","MOVED","TIP","TIP"]}]},
{"expect":[{"code":1,"error":"target moved between resolutions"}],"name":"moved twice is refused","steps":[{"checkpoint":"pre-push","tips":["TIP","MOVED","TIP","MOVED"]}]},
{"expect":[{"code":1,"error":"candidate must be a full 40-character lowercase SHA"}],"name":"short candidate","steps":[{"candidate":"abc","checkpoint":"pre-push"}]},
{"expect":[{"code":1,"error":"decide failed: KeyError"}],"name":"unknown checkpoint","steps":[{"checkpoint":"bogus"}]},
{"expect":[{"code":0,"record":{"checkpoint":"pre-push","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}},{"code":1,"record":{"checkpoint":"pre-push","outcome":"material","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["WATCHED_PATH_CHANGED"],"resolved_sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","upstream_paths":["Makefile"]}},{"code":1,"record":{"checkpoint":"pre-push","outcome":"material","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["WATCHED_PATH_CHANGED"],"resolved_sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","upstream_paths":["Makefile"]}}],"name":"watched change blocks the next run","steps":[{"checkpoint":"pre-push"},{"checkpoint":"pre-push","diffs":[["TIP","HEAD",[]],["TIP","MOVED",["Makefile"]]],"tips":["MOVED","MOVED"]},{"checkpoint":"pre-push","diffs":[["TIP","MOVED",["Makefile"]]],"tips":["MOVED","MOVED"]}]},
{"expect":[{"code":0,"record":{"checkpoint":"pre-push","outcome":"current","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["SHA_EQUAL"],"resolved_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","upstream_paths":[]}},{"code":0,"record":{"checkpoint":"pre-push","outcome":"non_material","packet_id":"PLAN-X-001/GATE1","previous_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","reasons":["NO_WATCHED_CHANGE"],"resolved_sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","upstream_paths":["docs/other.md"]}}],"name":"unwatched advance allows","steps":[{"checkpoint":"pre-push"},{"checkpoint":"pre-push","diffs":[["TIP","MOVED",["docs/other.md"]]],"tips":["MOVED","MOVED"]}]}
]
'''
FX = SimpleNamespace(**vars(test_gate), ACTIVATION_TYPE="example-activation-v1", PROTECTED="profile.toml")


def _fake(fx, step):
    """The recording fake and Dropbox tree for one step, built from the recipe's named mutations."""
    names = {"TIP": fx.TIP, "MOVED": fx.MOVED, "HEAD": fx.HEAD, "STRANGER": fx.STRANGER, "PROTECTED": fx.PROTECTED}
    sym = lambda value: names.get(value, value)
    mutate, files, extra = step.get("mutate", {}), {}, {}
    if "stored" in mutate:
        other = fx.raw(dict(fx.PACKET_RECORD, packet_id="PLAN-X-001/OTHER1"))
        files.update({fx.PACKET_REF: other, fx.ADMISSION: fx.raw(dict(fx.ADMISSION_RECORD, packet_sha256=fx.sha(other))),
                      fx.APPROVAL_REF: fx.signed(dict(fx.RECEIPT, packet_id="PLAN-X-001/OTHER1", packet_sha256=fx.sha(other)))})
    if "admission" in mutate:
        files[fx.ADMISSION] = fx.raw(dict(fx.ADMISSION_RECORD, packet_id="PLAN-X-001/OTHER"))
    if "packet" in mutate:
        files[fx.PACKET_REF] = fx.raw(dict(fx.PACKET_RECORD, title="Other"))
    if "approval" in mutate:
        files[fx.APPROVAL_REF] = {"empty": b"{}", "reject": fx.signed(dict(fx.RECEIPT, verdict="REJECT"))}[mutate["approval"]]
    if "plan" in mutate:
        files[fx.PLAN_REF] = OSError("down")
    if "activation" in mutate:
        listed = {"record_type": fx.ACTIVATION_TYPE, "exempt": [{"pr_number": 7, "head_sha": fx.HEAD}], "issued_at": "2026-11-27T11:00:00Z"}
        files[fx.ACTIVATION_REF] = {
            "signed": lambda: fx.signed(listed), "unsigned": lambda: fx.raw(dict(listed, attestation={})),
            "other-key": lambda: fx.signed(listed, fx.OTHER), "future": lambda: fx.signed(dict(listed, issued_at="2026-11-27T12:00:01Z")),
            "bad-moment": lambda: fx.signed(dict(listed, issued_at="2026-11-27")),
            "other-head": lambda: fx.signed(dict(listed, exempt=[{"pr_number": 7, "head_sha": fx.STRANGER}])),
            "extra-key": lambda: fx.signed(dict(listed, note="x")),
            "malformed-entry": lambda: fx.signed(dict(listed, exempt=[{"head_sha": fx.HEAD}]))}[mutate["activation"]]()
    if "message" in step:
        extra["message"] = step["message"]
    diffs = {(sym(a), sym(b)): [sym(p) for p in paths] for a, b, paths in step.get("diffs", [])}
    return fx.Fake(tips=[sym(t) for t in step["tips"]] if "tips" in step else None, diffs=diffs, tree=step.get("tree"), **extra, **files)


def observe(fx, build, decide, reconcile_error, step, cache):
    """What one step decides, as plain data: the exit code, the record's decision fields or the refusal."""
    fake = _fake(fx, step)
    names = {"HEAD": fx.HEAD}
    candidate = names.get(step.get("candidate", "HEAD"), step.get("candidate"))
    try:
        record, _ = decide(build(fake, step["checkpoint"], candidate, cache, step.get("options", {})), step.get("context"))
    except reconcile_error as error:
        return {"code": 1, "error": str(error)}
    if record is None:
        return {"code": 0, "record": None, "reads": fake.reads}
    keys = ("outcome", "reasons", "previous_sha", "resolved_sha", "upstream_paths", "checkpoint", "packet_id")
    return {"code": int(record["outcome"] not in ("current", "non_material")), "record": {key: record[key] for key in keys}, "reads": fake.reads}


def build(fake, checkpoint, candidate, cache, options):
    return World(test_gate.config(**options), test_gate.RULES, checkpoint, test_gate.PACKET, candidate, fake, fake.read, cache,
                 lambda: test_gate.NOW, fake)


def normal(text):
    """Project names out of a refusal: the attempt folder, the trailer name and the protected path."""
    return text.replace(test_gate.ATTEMPT, "<ATTEMPT>").replace("Example-Metadata", "<TRAILER>").replace(FX.PROTECTED, "<PROTECTED>")


@test_gate.NEEDS
class ParityTest(unittest.TestCase):
    def test_every_recorded_recipe_decides_as_the_frozen_gate_did(self):
        scenarios = json.loads(RECORDED)
        self.assertGreaterEqual(len(scenarios), 36)
        for scenario in scenarios:
            with self.subTest(name=scenario["name"]), tempfile.TemporaryDirectory() as cache:
                steps = [observe(FX, build, decide, ReconcileError, step, cache) for step in scenario["steps"]]
                for step in steps:
                    step.pop("reads", None)
                    step["error"] = normal(step["error"]) if "error" in step else None
                expected = [dict(step, error=step.get("error")) for step in scenario["expect"]]
                self.assertEqual(steps, expected)


if __name__ == "__main__":
    unittest.main()
