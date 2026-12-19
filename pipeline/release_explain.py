"""`factory software release-due`: the due report as release_due.py prints it, then what the policy says and why.

    release_explain.py [--worktree DIR] [--json] [--offline]

Read-only; it never fetches. It asks the forge twice (the policy reads the due report again), so the two can differ.
It writes no bytecode: a plan's validator is loaded from the evidence tree.
The first lines and the exit code (10, 0, 2, 4) are release_due.py's, byte for byte;
with `--json` or `--offline`, or when that exits 2 or 4, nothing is added. Online, it then prints:
  policy: <mode>: go|no (<why>)    release_policy.decide's answer, `policy: cannot tell (<why>)` when it cannot say;
and, under `plan` and whatever the policy answered (a paused record or a release not due included):
  waiting: <plan> N of M packets   an unfinished plan with an unreleased commit;
  rides along: <plan>              a finished plan whose unreleased commits earn nothing;
  kind disagrees / kind unchecked  release_plans.disagreements: a packet's kind against its commit's type;
  plans: cannot tell (<why>)       the plans cannot be read (the exit code does not change).
Mode `off` reads no plan.
"""
import contextlib
import io
import os
import sys
from datetime import datetime, timezone

sys.dont_write_bytecode = True  # a plan's validator is loaded from the evidence tree: write nothing there
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import release_cut as rc  # noqa: E402
import release_due as due  # noqa: E402
import release_plans  # noqa: E402
import release_policy  # noqa: E402
from release_transport import Transport  # noqa: E402

CAUGHT = (due.Cannot, OSError, ValueError, KeyError)
UNEXPECTED = CAUGHT + (IndexError, AttributeError, TypeError, ImportError, SyntaxError)


def plan_lines(loaded, where, run, now):
    """The `waiting`, `rides along` and kind lines; one `plans: cannot tell` line when the plans cannot be read."""
    try:
        ctx = rc.Context.from_profile(loaded, Transport(run), None, lambda: now)
        found = release_plans.plans(loaded, where, ctx)
    except CAUGHT as error:
        return ["plans: cannot tell (%s)" % due.line(error)]
    lines = []
    for plan in found:
        if plan["waits"]:
            lines.append("waiting: %s %d of %d packets" % (
                plan["id"], sum(1 for p in plan["packets"] if p["on_integration"]), len(plan["packets"])))
        elif plan["due"] and plan["level"] == "none":
            lines.append("rides along: %s" % plan["id"])
    return lines + release_plans.disagreements(found, loaded)


def explain(where, run, now):
    """The lines after the due report."""
    try:
        with due.no_fetch():
            loaded = profile.load(where)
    except (profile.Refusal, *CAUGHT) as error:
        return ["policy: cannot tell (%s)" % due.line(error)]
    try:
        answer = release_policy.decide(loaded, where, now, run)
        lines = ["policy: %s: %s (%s)" % (answer["mode"], "go" if answer["go"] else "no", answer["why"])]
    except CAUGHT as error:
        lines = ["policy: cannot tell (%s)" % due.line(error)]
    return lines + (plan_lines(loaded, where, run, now) if loaded["release"]["auto"] == "plan" else [])


def safely(where, run, now):
    """`explain`, but any other failure after the report is written is one `cannot tell` line, never a traceback."""
    try:
        return explain(where, run, now)
    except UNEXPECTED as error:
        return ["policy: cannot tell (%s)" % due.line(error)]


def main(argv=None, run=due.gh_get, now=None):
    args = due.parser().parse_args(argv)
    where = args.worktree or os.getcwd()
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        code = due.main(argv, run=run)
    sys.stdout.write(captured.getvalue())
    if code not in (0, 10) or args.json or args.offline:
        return code
    for text in safely(where, run, now or datetime.now(timezone.utc)):
        print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
