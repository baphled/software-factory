"""The command line of the admission checks: `gate`, `packet` and `preflight`, for hooks, make targets and CI.

`python3 -B -m runner.admission.cli <gate|packet|preflight> ARGS...` from the checkout root. This is the glue the
modules leave out on purpose: it is the one place that loads the project's profile (`pipeline/profile.py`, the
factory's one loader; the service home comes from the loader's home lookup, FACTORY_HOME for a service), reads the
policy file the profile names from the checkout and builds the gate's `Rules` from both. Each subcommand's own
`main` then takes them as arguments, so no admission module imports the loader. Exit codes are the subcommand's;
a refused profile or policy is 2 with the reason on stderr, never a pass.
"""
import json
import os
import sys

from runner.admission.preflight import Project, main as preflight_main
from runner.admission.reconcile import gate, wiring
from runner.admission.reconcile.config import ReconcileError

COMMANDS = ("gate", "packet", "preflight")
USAGE = "usage: cli.py <%s> [arguments]" % "|".join(COMMANDS)
POLICY_LIMIT = 1 << 20


def load_project(cwd):
    """`(values, home, rules)` of the repository at `cwd`: the profile's values as plain data, its service home and the
    gate's rules from the profile and the policy file it names (read from `cwd`, a regular file of at most 1 MiB)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "pipeline"))
    import profile  # noqa: E402  (the loader; found through the line above)
    loaded = profile.load(cwd)
    values = profile.thaw(loaded.values)
    name = values["admission"]["policy"]
    if not name:
        raise ReconcileError("the profile names no admission.policy")
    with open(os.path.join(cwd, name), "rb") as handle:
        policy = json.loads(handle.read(POLICY_LIMIT))
    return values, loaded.home, gate.Rules.from_values(values, policy, loaded.path)


def main(argv, cwd=None):
    """Dispatch `argv[0]`; 2 on a usage error or a profile, policy or rule the loader refuses."""
    if not argv or argv[0] not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return 2
    cwd = cwd or os.getcwd()
    try:
        values, home, rules = load_project(cwd)
    except Exception as error:  # a refused profile, a missing policy file or a bad rule: named by its text, exit 2
        print("admission refused: %s: %s" % (type(error).__name__, error), file=sys.stderr)
        return 2
    if argv[0] == "gate":
        return gate.main(argv[1:], rules, values, home, cwd)
    if argv[0] == "packet":
        return wiring.main(argv[1:], rules, home, cwd)
    return preflight_main(argv[1:], Project(values, rules, home))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
