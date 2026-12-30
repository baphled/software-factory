#!/usr/bin/env python3
"""triage.py [--json | --bet]: the items awaiting a bet, judged against the settled decisions, in one report. Run in a
worktree; takes no argument but -h, --json and --bet (not both; a usage fault is exit 2). Without --bet it writes no file.
Rule. A `hold:` line keeps any item for the owner: `held: <the value>`, or `held: no reason written` when empty.
Any other item awaiting a bet is judged by its kind, and for a feature or finding by the decision entries that name
its id, never by a `route:` or any other line in the item, nor by its title. A kind in COVERED is to bet: its route (bug
fix, research research) and the decision that gives it. A feature or finding is judged in this order, the first that
applies winning, so the owner sees one point: no entry names it (the kind's reason in OWNER); no naming entry counts
(the first one's page, name and why it does not); a counting naming entry says a doubt phrase (the first such one's
page, name and phrase); else it is bet to plan, with every counting naming entry's page and name. Every kind of
intake.KINDS is a key of exactly one table, and every route of COVERED is a key of intake.NEXT.
Reads. The profile through intake.folders(), inside release_due.no_fetch(): the profile ref is read as last fetched
and no `git fetch` runs, so no network is used; a missing ref is exit 2. Then the Decisions pages beside the intake
folder, once, through decision_match.entries (a missing folder is no entries), and then the intake folder through
intake.items(): the item files by name, front matter only, all before anything is printed or bet. The only processes
started are the `git` children of that profile read, with no timeout, as intake.py's and the release check's are;
triage starts none of its own.
Output, printed once after the whole folder is read and judged, items by created day then id (as `intake.py list`):
`triage: N to bet, M for the owner`; `bet: <id> <route> -- <title>: <decision>` per item to bet; `owner: <id> <kind>
-- <title>: <reason>` per item for the owner; and, when one is printed, a last line `next: the owner bets one:
python3 -I pipeline/intake.py bet ID ROUTE (fix, research, plan or decision)`. A title or hold value: one line.
--bet. The same judgement and read, then each item to bet goes through intake.bet (the only write, which keeps its
body) in that order, each bet's two lines printed in turn. A refused bet (made by another run since the read) is its
refusal line on stderr, and the rest go on. A bet that raises (a failed write) stops the run: the lines of the bets
made stay on stdout, one stderr line `triage: ...` names the item, and nothing more is printed or written. Then
`triage: N bet, M for the owner`, the owner lines and the `next:` line. Exits 0 every bet made (none included), 1 one
or more refused, 2 a failed write; a held item, and a feature or finding not bet, is never written.
--json. One object, not the text, with the report's exit: {"bet": [{"created", "id", "kind", "route", "title", "why"}...],
"owner": [{"created", "id", "kind", "title", "why"}...]}, for a board. Not with --bet (a usage fault).
Exits. 10 one or more items to bet. 0 none to bet. 2 cannot run, one stderr line `triage: ...` and nothing on stdout:
usage; the profile ref missing as last fetched; a missing plans folder; a decision page or folder that cannot be read
(named, as `triage: cannot read the decision page bad.md`); a malformed item file (named); any OSError (an item file
that cannot be read, a folder named as an item, git missing, a folder that cannot be listed). 4 the profile
is refused."""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # pipeline/: the profile loader, intake

import decision_match  # noqa: E402
import intake  # noqa: E402
import profile  # noqa: E402
import release_due  # noqa: E402

COVERED = {"bug": ("fix", "a bug goes to the fix lane (the owner, 25 and 27 December)"),
           "research": ("research", "research goes to the research route (the owner, 27 December)")}
OWNER = {"feature": "no settled decision names this item, so the owner bets it (a feature is shaped into a pitch "
                    "first)",
         "finding": "no settled decision names this item, so the owner picks fix, research, plan or decision"}
HINT = "next: the owner bets one: python3 -I pipeline/intake.py bet ID ROUTE (fix, research, plan or decision)"


def label(entry):
    return "%s %s" % (release_due.line(entry.page), release_due.line(entry.name))


def match(ident, kind, decisions):
    """(`plan` or None, why) for a feature or finding with no hold, from the entries that name it."""
    named = decision_match.naming(decisions, ident)
    counting = [e for e in named if e.counts]
    if not named:
        return None, OWNER[kind]
    if not counting:
        return None, "%s names it, but %s" % (label(named[0]), named[0].why_not)
    for entry in counting:
        if phrase := decision_match.doubt(entry):
            return None, '%s names it, but says "%s"' % (label(entry), phrase)
    return "plan", "%s names this item" % "; ".join(label(e) for e in counting)


def rows(found, decisions):
    """The items awaiting a bet, by created day then id, each a dict; `route` only on an item to bet."""
    out = []
    for created, ident, kind, title, hold in sorted((f["created"], ident, f["kind"], release_due.line(f["title"]),
                                                     f.get("hold")) for ident, f in found.items()
                                                    if f["status"] == "awaiting-bet"):
        row = {"created": created, "id": ident, "kind": kind, "title": title}
        if kind in COVERED and hold is None:
            row["route"], row["why"] = COVERED[kind]
        elif hold is None:
            route, row["why"] = match(ident, kind, decisions)
            if route:
                row["route"] = route
        else:
            row["why"] = "held: " + (release_due.line(hold) or "no reason written")
        out.append(row)
    return out


def judge(found):
    """(the (id, route, line) of the items to bet, the lines of the items for the owner), by created day then id."""
    bets = [(r["id"], r["route"], "bet: %(id)s %(route)s -- %(title)s: %(why)s" % r) for r in found if "route" in r]
    return bets, ["owner: %(id)s %(kind)s -- %(title)s: %(why)s" % r for r in found if "route" not in r]


def bet_all(bets, folder):
    """Bet each item through intake.bet, printing each; (bets made, refusals). A fault raises after the bets made."""
    made = refused = 0
    for ident, route, _ in bets:
        try:
            code, lines = intake.bet(ident, route, folder)
        except OSError as error:
            raise intake.CannotRun("%s: %s" % (ident, error)) from None
        (sys.stderr if code else sys.stdout).write("".join(text + "\n" for text in lines))
        made, refused = made + (not code), refused + bool(code)
    return made, refused


class Parser(argparse.ArgumentParser):
    def error(self, message):  # a usage fault is one `triage:` line and exit 2, as every other fault is
        raise intake.CannotRun("%s: %s" % (" ".join(self.format_usage().split()), message))


def main(argv=None):
    parser = Parser(prog="triage.py", description=__doc__.split(". ")[0] + ".", allow_abbrev=False)
    parser.add_argument("--bet", action="store_true")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
        if args.json and args.bet:
            parser.error("--json and --bet cannot be used together")
        with release_due.no_fetch():
            folder = intake.folders()[2]
            decisions = decision_match.entries(os.path.join(os.path.dirname(folder), "Decisions"))
            found = rows(intake.items(folder), decisions)
            bets, owner = judge(found)
        made, refused = bet_all(bets, folder) if args.bet else (0, 0)
    except profile.Refusal as error:
        sys.stderr.write("triage: %s\n" % release_due.line(error, 400))
        return profile.REFUSED
    except decision_match.Unreadable as error:
        sys.stderr.write("triage: cannot read %s\n" % release_due.line(error, 400))
        return 2
    except (release_due.Cannot, intake.CannotRun, OSError) as error:
        sys.stderr.write("triage: %s\n" % release_due.line(error, 400))
        return 2
    if args.json:
        report = {"bet": [r for r in found if "route" in r], "owner": [r for r in found if "route" not in r]}
        sys.stdout.write(json.dumps(report, sort_keys=True) + "\n")
        return 10 * bool(bets)
    if args.bet:
        head, shown, code = "triage: %d bet, %d for the owner" % (made, len(owner)), [], int(bool(refused))
    else:
        head, shown, code = "triage: %d to bet, %d for the owner" % (len(bets), len(owner)), bets, 10 * bool(bets)
    sys.stdout.write("".join(text + "\n" for text in [head, *[line for *_, line in shown], *owner]
                             + [HINT] * bool(owner)))
    return code

if __name__ == "__main__":
    sys.exit(main())
