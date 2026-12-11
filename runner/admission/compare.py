"""Compare the old and the shadow publisher's final states per head; read-only, GET only, nothing is published.

`python -B -m runner.admission.compare --project NAME [--home DIR] [--replay FILE]` from the checkout root.

A head's final state per context is the newest status of that context whose creator login is exactly one of that
publisher's logins (old: the profile's `checks.admission_bot_logins`; shadow: the project config's `bot_login`), so the
two publishers' results are never mixed and a lookalike login counts for nothing. Every head whose two final states
differ is listed. A difference is `required-checks-stricter` only when the old publisher said `success`, shadow
reported another state (not silence) and a required check is not green on that head (plan section 1); the reverse, or any other difference, is
`unexplained`. `--replay` runs recorded cases of the six negative classes through the same filter. Exit 0 nothing
unexplained, 1 an unexplained difference or a recorded negative that shadow admitted, 2 a refusal."""
import argparse
import json
import os
import sys
from collections import Counter
from typing import NamedTuple
from urllib.parse import quote

from runner.admission.checks import collect_check_verdicts, required_check_names
from runner.admission.metadata import AdmissionError

NEGATIVE_CLASSES = ("stale-head", "bad-signature", "expired-review", "missing-evidence", "drift", "protected-path")
STRICTER = "required-checks-stricter"
NONE = "none"
# The frozen publisher leaves only an absent review line pending; the five other classes fail.
PENDING_CLASSES = ("missing-evidence",)
LIMIT = 1 << 22
STATES = ("failure", "pending", "success")


class Tally:
    """Heads seen live, those whose two final states agree (by that state) and the window their statuses cover."""

    def __init__(self):
        self.heads, self.equal, self.first, self.last = 0, Counter(), None, None

    def window(self, statuses):
        for status in statuses:
            when = status.get("updated_at") or status.get("created_at")
            if isinstance(when, str):
                self.first = when if self.first is None else min(self.first, when)
                self.last = when if self.last is None else max(self.last, when)

    def summary(self):
        counts = " ".join("%s=%d" % (state, self.equal[state]) for state in STATES)
        return "heads=%d equal: %s window %s .. %s" % (self.heads, counts, self.first or "none", self.last or "none")


class Difference(NamedTuple):
    head: str
    old: str
    shadow: str
    label: str


def final_state(statuses, context, logins):
    """The state of the newest `context` status created by exactly one of `logins`; `none` when that publisher has
    not reported. Newest is by `created_at` (ISO UTC, so text order is time order), the listed order breaking a tie
    or a missing time: the list's own order is not trusted. Any other creator is ignored."""
    best, state = None, NONE
    for status in statuses:
        creator = status.get("creator")
        if status.get("context") == context and isinstance(creator, dict) and creator.get("login") in logins:
            when = status.get("created_at")
            when = when if isinstance(when, str) else ""
            if best is None or when > best:
                best, state = when, str(status.get("state"))
    return state


def label(old, shadow, not_green):
    """`required-checks-stricter` only where shadow is the stricter side and a required check explains it."""
    return STRICTER if old == "success" and shadow != "success" and not_green else "unexplained"


def compare(reader, branch, contexts, logins, required, tally=None):
    """Every open head of `branch` whose old and shadow final states differ, as `Difference` rows.
    `contexts` and `logins` are (old, shadow) pairs; `required` the profile's required check names; a `tally`
    collects the head count, the equal final states and the time window."""
    names = required_check_names(tuple(required))
    rows = []
    for pr in reader.pages("/pulls?state=open&base=" + quote(branch, safe="")):
        head = (pr.get("head") or {}).get("sha")
        if not head:
            continue
        statuses = reader.pages("/statuses/" + str(head))
        if tally is not None:
            tally.heads += 1
            tally.window(statuses)
        old, shadow = (final_state(statuses, context, bots) for context, bots in zip(contexts, logins))
        if old == shadow:
            if tally is not None and old != NONE:
                tally.equal[old] += 1
            continue
        if old == "success" and shadow not in ("success", NONE):
            verdicts = collect_check_verdicts(reader, head, names)
            stricter = any(verdicts.get(name) != "success" for name in names)
        else:
            stricter = False
        rows.append(Difference(head, old, shadow, label(old, shadow, stricter)))
    return rows


def replay(cases, contexts, logins):
    """Run recorded cases `{class, head, old, shadow}` through the creator filter: (lines, failed, uncovered).
    A case passes only when old and shadow ended in the same state: failure, or pending for a pending class.
    Any difference, a shared success or silence fails and is printed; so does a class not among the six."""
    lines, failed, seen = [], False, set()
    for case in cases:
        kind = case.get("class")
        old, shadow = (final_state(case.get(side) or [], context, bots)
                       for side, context, bots in zip(("old", "shadow"), contexts, logins))
        agreed = old == shadow and (old == "failure" or (old == "pending" and kind in PENDING_CLASSES))
        bad = kind not in NEGATIVE_CLASSES or not agreed
        failed = failed or bad
        seen.add(kind)
        lines.append("replay %s %s old=%s shadow=%s %s" % (kind, case.get("head"), old, shadow, "FAIL" if bad else "ok"))
    return lines, failed, [kind for kind in NEGATIVE_CLASSES if kind not in seen]


def logins_of(values, config):
    """(old, shadow) login tuples, refused unless both exist and share none."""
    old = tuple((values.get("checks") or {}).get("admission_bot_logins") or ())
    new = config.get("bot_login")
    if not old or not isinstance(new, str) or not new:
        raise AdmissionError("old logins (checks.admission_bot_logins) and the config's bot_login are both required")
    if new in old:
        raise AdmissionError("the shadow login is also an old login: the two results would mix")
    return old, (new,)


def report(rows, cases=None, contexts=None, logins=None, tally=None):
    """`(lines, exit code)` for the listed differences and, with `cases`, the replay."""
    lines = ["%s old=%s shadow=%s %s" % row for row in rows] or ["no head differs"]
    code = 1 if any(row.label == "unexplained" for row in rows) else 0
    if tally is not None:
        lines.append(tally.summary())
    if cases is not None:
        extra, failed, uncovered = replay(cases, contexts, logins)
        lines += extra + ["classes not covered: " + (", ".join(uncovered) or "none")]
        code = code or int(failed)
    return lines, code


def main(argv, cwd=None, reader=None):
    """Load the project (profile from `cwd`, service config from the home) and print the comparison."""
    parser = argparse.ArgumentParser(prog="compare")
    parser.add_argument("--project", required=True)
    parser.add_argument("--home")
    parser.add_argument("--replay")
    args = parser.parse_args(argv)
    try:
        from runner.admission.cli import load_project
        from runner.admission.scan import profile_module
        from runner.admission.supervisor import build_project, load_projects
        values, home, _ = load_project(cwd or os.getcwd())
        home = args.home or home
        entry = next((e for e in load_projects(home) if e.name == args.project), None)
        if entry is None:
            raise AdmissionError("no such project in projects.toml: " + args.project)
        project = build_project(home, entry)
        logins = logins_of(values, project.config)
        live = values["checks"]["admission_context"]
        contexts = (live, profile_module().shadow_context(live))
        if reader is None:
            from runner.admission.github import GitHub
            reader = GitHub(project.config["repository"], project.config["github_read_token"])
        cases = None
        if args.replay:
            with open(args.replay, "rb") as handle:
                cases = json.loads(handle.read(LIMIT))
            if not isinstance(cases, list) or not all(isinstance(case, dict) for case in cases):
                raise AdmissionError("replay file must be a list of cases")
        tally = Tally()
        rows = compare(reader, project.branch, contexts, logins, values["checks"]["required"], tally)
        lines, code = report(rows, cases, contexts, logins, tally)
    except Exception as error:  # a refusal or an unreadable input: named by its text, exit 2, never a pass
        print("compare refused: %s: %s" % (type(error).__name__, error), file=sys.stderr)
        return 2
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
