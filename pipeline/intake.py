#!/usr/bin/env python3
"""intake.py add KIND TITLE [--link NAME]... | bet ID ROUTE | list: an idea, a bug or a finding is recorded once and
held for the owner's bet. Run in a worktree (profile.load(".")); store files only: a bet is no signature.
Grammar. KIND is bug, feature, finding or research; ROUTE is fix, research, plan or decision. TITLE is 3 to 100
characters: an ASCII letter or digit first, then ASCII letters, digits, space, `,` `.` `'` `(` `)` `/` `-`, with a
word. The id is the created day, `-`, then the first eight lower-cased letter-and-digit parts of the title joined by
`-` (2026-12-24-intake-items-script); a bet's ID must have that shape, so `/` and `..` are refused.
Folders. The store is FACTORY_PLAN_HOME, else evidence.root expanded, as pipeline/next_packet.py reads it; the plans
folder, the store, evidence.tree, evidence.plans; the index, the plans folder, evidence.plan_index; the intake folder,
the plans folder's parent, `Intake`; the jobs folder, `jobs` under the store. A missing jobs folder or index is empty.
Names. A plan file matches PLAN-[A-Z]+-[0-9]+-r[0-9]+-[A-Za-z0-9._-]+.md (PLAN-XY-12-r3-label.md); each plan id's
highest revision counts. A plan's texts: its file name; the second cell of the `| file | title | kind | status ... |`
index row whose first cell is that file name (a `| name | sha256 |` row gives no text). A job: a jobs-folder entry
named with ASCII letters, digits, `.`, `_`, `-` only; text: its name. An item: a file `<id>.md` of the intake folder,
by the id grammar (others skipped); texts: its id, its title. A word: a part of a text, lower-cased, split outside
a-z and 0-9, letters only, three or more long, no stop word. A name matches a title when one of its texts shares two
or more words with it, or every word of a side that has only one. The lookup reads these texts only: never a plan's
or note's body, a job folder's contents, a findings file, the repository or the network.
Item file. `---`, `id:`, `kind:`, `title:`, `status: awaiting-bet`, `created:`, `links: NAME NAME` when linked,
`---`; a bet sets `status: bet` and adds `bet: YYYY-MM-DD` and `route: ROUTE`, keeping every other front-matter
line and every line below the front matter. Each write goes to `.<id>.md.tmp`, then
os.replace (a failed write removes it); only add and bet write.
Output. add prints `added: <id> <kind> awaiting-bet`; bet prints `bet: <id> <day> <route>`, then the next step:
fix, `next: the bug lane: an agent writes FIELDS from the item, then python3 -I pipeline/fix_plan.py FIELDS`;
research, `next: a time-boxed research note in evidence.research; it may end in a plan or an owner decision`;
plan, `next: a plan: a planner turn fills templates/evidence/PLAN-TEMPLATE.md`; decision, `next: an owner decision:
an agent writes "Owner decision: <question>" in a job's decide.md`. For a bug or a finding the agent offers fix first,
unless no command shows the fault at the base or the fix needs more than four paths or 200 lines.
list prints `awaiting-bet: <id> <kind> -- <title>` per item awaiting a bet, by created day then id, or
`awaiting-bet: none`. Exits. 0 done. 1 refused, one stderr line per fault, nothing on stdout or written: a bad
kind, title or route; no link to a match (one `intake: tracked: <plan|job|item> <NAME>` line per match, plan,
job, item, then NAME, and a last line `intake: refused: link a match with --link NAME, or re-word`); a link that is
no printed NAME; a taken id; a bet on an unknown, malformed or already bet id. 2 cannot run, one stderr line, nothing
on stdout: usage, a profile or git that fails, a missing plans folder, a malformed item file (named), a failed write."""
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # pipeline/: the profile loader

import profile  # noqa: E402

KINDS = ("bug", "feature", "finding", "research")
NEXT = {"fix": "next: the bug lane: an agent writes FIELDS from the item, then python3 -I pipeline/fix_plan.py FIELDS",
        "research": "next: a time-boxed research note in evidence.research; it may end in a plan or an owner decision",
        "plan": "next: a plan: a planner turn fills templates/evidence/PLAN-TEMPLATE.md",
        "decision": 'next: an owner decision: an agent writes "Owner decision: <question>" in a job\'s decide.md'}
STOP = ("the", "and", "for", "with", "from", "into", "that", "this", "not", "are", "its", "has", "when", "then",
        "plan", "feature", "fix", "bug", "research", "finding", "docs", "refactor", "chore", "test", "feat")
PLAN = re.compile(r"(PLAN-[A-Z]+-[0-9]+)-r([0-9]+)-[A-Za-z0-9._-]+\.md")
DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
ID = re.compile(DAY + r"-(?:[a-z0-9]+-){0,7}[a-z0-9]+")
TITLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ,.'()/\-]{2,99}")
FIELDS = ("id", "kind", "title", "status", "created")
USAGE = "usage: intake.py add KIND TITLE [--link NAME]... | bet ID ROUTE | list"
UNLINKED = "intake: refused: link a match with --link NAME, or re-word"


class CannotRun(Exception):
    pass


def words(text):
    return {part for part in re.findall(r"[a-z0-9]+", text.lower())
            if part.isalpha() and len(part) >= 3 and part not in STOP}


def folders():
    evidence = profile.load(".").values["evidence"]
    store = os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(evidence["root"])
    plans = os.path.join(store, evidence["tree"], evidence["plans"])
    if not os.path.isdir(plans):
        raise CannotRun("the plans folder %s is missing" % plans)
    return (plans, os.path.join(plans, evidence["plan_index"]), os.path.join(os.path.dirname(plans), "Intake"),
            os.path.join(store, "jobs"))


def items(folder):
    found = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not (name.endswith(".md") and ID.fullmatch(name[:-3])):
            continue
        ident, path = name[:-3], os.path.join(folder, name)
        try:
            with open(path, encoding="utf-8") as handle:
                head, closed, _ = handle.read().partition("\n---\n")
            fields = dict(line.split(": ", 1) for line in head.split("\n")[1:])
            ok = closed and head.startswith("---\n") and all(key in fields for key in FIELDS) and fields["id"] == ident
            ok = ok and fields["kind"] in KINDS and fields["status"] in ("awaiting-bet", "bet")
            ok = ok and re.fullmatch(DAY, fields["created"])
        except (ValueError, TypeError):
            ok = False
        if not ok:
            raise CannotRun("the item file %s is malformed" % name)
        found[ident] = fields
    return found


def names(plans, index, intake, jobs):
    newest, titles, table = {}, {}, False
    for name in sorted(os.listdir(plans)):
        match = PLAN.fullmatch(name)
        if match and int(match[2]) > newest.get(match[1], (0,))[0]:
            newest[match[1]] = (int(match[2]), name)
    try:
        with open(index, encoding="utf-8") as handle:
            for line in handle:
                cells = [cell.strip() for cell in line.split("|")[1:-1]]
                table = cells[:3] == ["file", "title", "kind"] or (table and len(cells) >= 4)
                if table and PLAN.fullmatch(cells[0]):
                    titles[cells[0]] = cells[1]
    except (OSError, ValueError):
        pass
    found = [("plan", name, [name] + ([titles[name]] if name in titles else [])) for _, name in newest.values()]
    found += [("job", name, [name]) for name in (sorted(os.listdir(jobs)) if os.path.isdir(jobs) else [])
              if re.fullmatch(r"[A-Za-z0-9._-]+", name) and os.path.isdir(os.path.join(jobs, name))]
    found += [("item", ident, [ident, fields["title"]]) for ident, fields in items(intake).items()]
    return found


def write(folder, ident, fields, body=""):
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, ".%s.md.tmp" % ident)
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write("---\n" + "".join("%s: %s\n" % pair for pair in fields.items()) + "---\n" + body)
        os.replace(tmp, os.path.join(folder, ident + ".md"))
    except OSError as error:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise CannotRun("cannot write %s.md: %s" % (ident, error)) from None


def add(kind, title, links, plans, index, intake, jobs):
    faults = ["intake: refused: kind %s is not one of %s" % (kind, ", ".join(KINDS))] * (kind not in KINDS)
    faults += ["intake: refused: title off the grammar, or no word"] * (not TITLE.fullmatch(title) or not words(title))
    if faults:
        return 1, faults
    mine, hits = words(title), []
    for source, name, texts in names(plans, index, intake, jobs):
        for text in texts:
            theirs, shared = words(text), words(text) & mine
            if len(shared) >= 2 or (shared and (len(mine) == 1 or len(theirs) == 1)):
                hits.append((source, name))
                break
    hits.sort(key=lambda hit: (("plan", "job", "item").index(hit[0]), hit[1]))
    printed = {name for _, name in hits}
    if hits and not printed & set(links):
        return 1, ["intake: tracked: %s %s" % hit for hit in hits] + [UNLINKED]
    if [link for link in links if link not in printed]:
        return 1, ["intake: refused: link %s is no printed NAME" % link for link in links if link not in printed]
    ident = "%s-%s" % (time.strftime("%Y-%m-%d"), "-".join(re.findall(r"[a-z0-9]+", title.lower())[:8]))
    if ident in items(intake):
        return 1, ["intake: refused: id %s is taken" % ident]
    extra = {"links": " ".join(links)} if links else {}
    fields = dict(zip(FIELDS, (ident, kind, title, "awaiting-bet", ident[:10])), **extra)
    write(intake, ident, fields)
    return 0, ["added: %s %s awaiting-bet" % (ident, kind)]


def bet(ident, route, intake):
    fields = items(intake).get(ident) if ID.fullmatch(ident) else None
    if fields is None or fields["status"] != "awaiting-bet":
        return 1, ["intake: refused: %s is no id awaiting a bet: unknown, malformed or already bet" % ident]
    if route not in NEXT:
        return 1, ["intake: refused: route %s is not one of %s" % (route, ", ".join(NEXT))]
    try:
        with open(os.path.join(intake, ident + ".md"), encoding="utf-8") as handle:
            body = handle.read().partition("\n---\n")[2]
    except (OSError, ValueError) as error:
        raise CannotRun("cannot read %s.md: %s" % (ident, error)) from None
    fields.update(status="bet", bet=time.strftime("%Y-%m-%d"), route=route)
    write(intake, ident, fields, body)
    return 0, ["bet: %s %s %s" % (ident, fields["bet"], route), NEXT[route]]


def main(argv):
    args = argv[1:]
    cut = args.index("--link") if "--link" in args else len(args)
    args, opts, links = args[:cut], args[cut:], args[cut + 1::2]
    try:
        if len(opts) % 2 or opts[::2] != ["--link"] * len(links) or (opts and args[:1] != ["add"]):
            raise CannotRun(USAGE)
        if args == ["list"]:
            found = items(folders()[2])
            rows = sorted((fields["created"], ident, fields["kind"], fields["title"]) for ident, fields in found.items()
                          if fields["status"] == "awaiting-bet")
            code, lines = 0, ["awaiting-bet: %s %s -- %s" % row[1:] for row in rows] or ["awaiting-bet: none"]
        elif len(args) == 3 and args[0] == "add":
            code, lines = add(args[1], args[2], links, *folders())
        elif len(args) == 3 and args[0] == "bet":
            code, lines = bet(args[1], args[2], folders()[2])
        else:
            raise CannotRun(USAGE)
    except (CannotRun, profile.Refusal, OSError) as error:
        code, lines = 2, ["intake: " + " ".join(str(error).split())]
    (sys.stdout if code == 0 else sys.stderr).write("".join(line + "\n" for line in lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
