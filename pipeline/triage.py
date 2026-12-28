#!/usr/bin/env python3
"""triage.py [--bet]: the items awaiting a bet, judged against the settled decisions, in one report. Run in a
worktree; takes no argument but -h and --bet (a usage fault is exit 2). Without --bet it writes no file.
Rule. A `hold:` line keeps any item for the owner: `held: <the value>`, or `held: no reason written` when empty.
Any other item awaiting a bet is judged by its kind alone, never by a `route:` or any other line in the item. A kind
in COVERED is to bet: its route (bug fix, research research) and the decision that gives it. Every other kind is for
the owner, with its reason in OWNER: a feature is shaped into a pitch, a finding has no settled route. Every kind of
intake.KINDS is a key of exactly one table, and every route of COVERED is a key of intake.NEXT.
Reads. The profile through intake.folders(), inside release_due.no_fetch(): the profile ref is read as last fetched
and no `git fetch` runs, so no network is used; a missing ref is exit 2. Then the intake folder through
intake.items(): the item files by name, front matter only. The only processes started are the `git` children of that
profile read, with no timeout, as intake.py's and the release check's are; triage starts none of its own.
Output, printed once after the whole folder is read and judged, items by created day then id (as `intake.py list`):
`triage: N to bet, M for the owner`; `bet: <id> <route> -- <title>: <decision>` per item to bet; `owner: <id> <kind>
-- <title>: <reason>` per item for the owner; and, when one is printed, a last line `next: the owner bets one:
python3 -I pipeline/intake.py bet ID ROUTE (fix, research, plan or decision)`. A title or hold value: one line.
--bet. The same judgement and read, then each item to bet goes through intake.bet (the only write, which keeps its
body) in that order, each bet's two lines printed in turn. A refused bet (made by another run since the read) is its
refusal line on stderr, and the rest go on. A bet that raises (a failed write) stops the run: the lines of the bets
made stay on stdout, one stderr line `triage: ...` names the item, and nothing more is printed or written. Then
`triage: N bet, M for the owner`, the owner lines and the `next:` line. Exits 0 every bet made (none included), 1 one
or more refused, 2 a failed write; a held, feature or finding item is never written.
Exits. 10 one or more items to bet. 0 none to bet. 2 cannot run, one stderr line `triage: ...` and nothing on stdout:
usage; the profile ref missing as last fetched; a missing plans folder; a malformed item file (named); any OSError (an
item file that cannot be read, a folder named as an item, git missing, a folder that cannot be listed). 4 the profile
is refused."""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # pipeline/: the profile loader, intake

import intake  # noqa: E402
import profile  # noqa: E402
import release_due  # noqa: E402

COVERED = {"bug": ("fix", "a bug goes to the fix lane (the owner, 25 and 27 December)"),
           "research": ("research", "research goes to the research route (the owner, 27 December)")}
OWNER = {"feature": "a feature is shaped into a pitch and bet by the owner (the owner, 25 December)",
         "finding": "no settled decision routes a finding: the owner picks fix, research, plan or decision"}
HINT = "next: the owner bets one: python3 -I pipeline/intake.py bet ID ROUTE (fix, research, plan or decision)"


def judge(found):
    """(the (id, route, line) of the items to bet, the lines of the items for the owner), by created day then id."""
    rows = sorted((f["created"], ident, f["kind"], release_due.line(f["title"]), f.get("hold"))
                  for ident, f in found.items() if f["status"] == "awaiting-bet")
    bets = [(ident, COVERED[kind][0], "bet: %s %s -- %s: %s" % (ident, COVERED[kind][0], title, COVERED[kind][1]))
            for _, ident, kind, title, hold in rows if kind in COVERED and hold is None]
    owner = ["owner: %s %s -- %s: %s" % (ident, kind, title, OWNER[kind] if hold is None else
                                         "held: " + (release_due.line(hold) or "no reason written"))
             for _, ident, kind, title, hold in rows if kind not in COVERED or hold is not None]
    return bets, owner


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
        raise intake.CannotRun(message)


def main(argv=None):
    parser = Parser(prog="triage.py", description=__doc__.split(". ")[0] + ".", allow_abbrev=False)
    parser.add_argument("--bet", action="store_true")
    try:
        args = parser.parse_args(argv)
        with release_due.no_fetch():
            folder = intake.folders()[2]
            bets, owner = judge(intake.items(folder))
        made, refused = bet_all(bets, folder) if args.bet else (0, 0)
    except profile.Refusal as error:
        sys.stderr.write("triage: %s\n" % release_due.line(error, 400))
        return profile.REFUSED
    except (release_due.Cannot, intake.CannotRun, OSError) as error:
        sys.stderr.write("triage: %s\n" % release_due.line(error, 400))
        return 2
    if args.bet:
        head, shown, code = "triage: %d bet, %d for the owner" % (made, len(owner)), [], int(bool(refused))
    else:
        head, shown, code = "triage: %d to bet, %d for the owner" % (len(bets), len(owner)), bets, 10 * bool(bets)
    sys.stdout.write("".join(text + "\n" for text in [head, *[line for *_, line in shown], *owner]
                             + [HINT] * bool(owner)))
    return code

if __name__ == "__main__":
    sys.exit(main())
