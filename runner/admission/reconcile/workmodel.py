"""workmodel.py ids | load IDS_JSON | check IDS_JSON PUBLIC_HEX : the work-model commands of a project whose plans,
packets and approvals use the factory's own record shapes (stages/00-plan-approval.md, "The project's commands").

The plan-approval signer runs it as `<python> -I -B <checkout>/runner/admission/reconcile/workmodel.py VERB ...` with
the checkout as working directory, an environment of PATH and LC_ALL alone and the record bytes on stdin. Isolated
mode adds no import path, so the checkout root (three folders up) is put on `sys.path` here. The profile is the
checkout's `factory.toml`, read with `tomllib` (the loader needs a home, and the command has none); the plan layout is
the `plan` table of the policy file it names (`[admission] policy`).

  ids                      stdin: the plan bytes   stdout: {"packet_ids": [the plan id, then <plan id>/<item>, sorted]}
  load IDS_JSON            stdin: a packet record  stdout: {"packet": the decoded record}
  check IDS_JSON PUBHEX    stdin: an approval      stdout: {"key_id": the receipt's key id}, its signature verified
                                                   with PUBHEX over the profile's records.signature_domain

A refusal is one line on stderr and exit 1; a usage error exits 2. Stdout holds the one object and nothing else.
"""
import json
import os
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from runner.admission.metadata import AdmissionError  # noqa: E402
from runner.admission.reconcile.config import ReconcileError  # noqa: E402
from runner.admission.reconcile.gate import PlanLayout  # noqa: E402
from runner.admission.reconcile.records import RecordGrammar, load_approval, load_packet  # noqa: E402
from runner.admission.review.signature import verify_signature  # noqa: E402


class Usage(Exception):
    """The arguments match no verb."""


def profile_values(root):
    """The checkout's profile values, as tomllib reads them; the signer has already validated the profile."""
    with open(os.path.join(root, 'factory.toml'), 'rb') as handle:
        return tomllib.load(handle)


def layout(root, values):
    """The plan layout from the policy file the profile names; no policy is a refusal."""
    policy = values.get('admission', {}).get('policy', '')
    if not policy:
        raise ReconcileError('the profile names no [admission] policy, so no plan layout')
    with open(os.path.join(root, policy), 'rb') as handle:
        return PlanLayout.from_policy(json.load(handle))


def packet_ids(root, values, raw):
    """The plan id and its items, sorted; a heading id given twice is refused (the signer would see one item)."""
    ids = layout(root, values).ids(raw)
    if len(set(ids)) != len(ids):
        repeated = sorted({entry for entry in ids if ids.count(entry) > 1})
        raise ReconcileError('the plan lists an item twice: %s' % ', '.join(repeated))
    return {'packet_ids': sorted(ids)}


def ids_argument(text):
    """The ids the signer passes as one JSON list of strings."""
    ids = json.loads(text)
    if not isinstance(ids, list) or not all(isinstance(entry, str) for entry in ids):
        raise ReconcileError('the ids argument is not a JSON list of strings')
    return tuple(ids)


def run(argv, raw, root=ROOT):
    """The verb's stdout object; raises Usage when the arguments match no verb, another exception on a refusal."""
    values = profile_values(root)
    if argv == ['ids']:
        return packet_ids(root, values, raw)
    grammar = RecordGrammar.from_values(values)
    if len(argv) == 2 and argv[0] == 'load':
        return {'packet': load_packet(raw, ids_argument(argv[1]), grammar)}
    if len(argv) == 3 and argv[0] == 'check':
        receipt = load_approval(raw, ids_argument(argv[1]), grammar)
        verify_signature(receipt, argv[2], values['records']['signature_domain'])
        return {'key_id': receipt['attestation']['key_id']}
    raise Usage('usage: workmodel.py ids | load IDS_JSON | check IDS_JSON PUBLIC_HEX')


def main(argv=None):
    try:
        result = run(sys.argv[1:] if argv is None else argv, sys.stdin.buffer.read())
    except Usage as error:
        print(str(error), file=sys.stderr)
        return 2
    except (ReconcileError, AdmissionError, OSError, KeyError, ValueError, tomllib.TOMLDecodeError) as error:
        print('workmodel: %s' % (str(error).splitlines() or [type(error).__name__])[0], file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
