#!/usr/bin/env python3
"""Print where each delivery stands and the next command, from the files of the profile's work folder and, with
`evidence.deliveries = "store"`, of each attempt's `<attempts>/<slug>/work` folder (the store's copy of a name wins).

    python3 -I delivery_status.py [--all] [--forge] [--worktree DIR]

The work folder is the profile's `paths.work` (profile.py: the worktree's, or FACTORY_HOME's without --worktree). A
delivery is every `<slug>-<suffix>` or `<slug>.<sid|num|patch>` file there that a step script writes or reads (the
glue files of stages/*.md); the output is one line per delivery,
`slug<TAB>stage<TAB>next command<TAB>age of its newest file<TAB>title`, as _tools/status.py prints one per job; the
first four columns are those of the rows before the title existed, which next_packet.py reads by index. The title is the
`title` of `<attempts>/<slug>/<records.packet_file>`, with control characters made spaces, or `-` when there is none (no
record, one over evidence_store.MAX_RECORD, a slug holding `..` or `/`). The stage is the furthest step whose outputs exist:

    closed                      only ship records (records.json, the security gate's log) remain: no live work, finished
    merged                      the attempt's delivery note exists (records.delivery_file), or an attest or merge log
                                holds a `MERGED <sha>` line: finished, listed only with --all
    attested, not merged        an attest log, no merge:                       wait-merge.sh
    review approved / rejected  the newest review output's verdict:            attest.sh (signer turn) / ship.sh ... amend
    review running / timed out  a review output with no verdict:               review-status.sh
    ready to open the pull request   body and task, no review:                 open-pr.sh
    shipped; body and task missing / message written   a ship log / a message: write them / ship.sh

The delivery note is looked up under `<attempts>/<slug>/` and `<attempts>/*-<slug>/`, and a MERGED line is looked for
in the attest logs and `<slug>-merge.log`. A delivery whose key is a short form of its attempt's name cannot be shown
merged from the files, so it lists as live; once its newest file is older than STALE_DAYS (ATTESTED_STALE_DAYS when
attested) its row reads `stale (Nd): ...` and is listed only with --all, counted otherwise.

When the profile's evidence store exists (evidence_store.py), each delivery is matched to its attempt by slug,
`<date>-<slug>`, alias, attest pointer or pull request number; the row's sixth column (after the title) says which store answered and
how, a flag in brackets names drift (`merged, but no delivery record was saved`, `evidence was saved in another
folder`, `attested, not on branch (waiting)`), rows of another project are counted (--all lists them), and a stale
duplicate store is named once. A delivery with no number takes that of the delivery whose files name the same branch
(`feat/x` in a review prompt or ship log). A delivery with a later revision `<key>-rN` reads `superseded by <key>-rN`,
or `continued as PR #N` when it holds only a plan turn and that revision has a number.
A pull request number found in the integration branch's local subjects (`... (#N)`) shows a delivery merged. --forge
alone asks GitHub (`gh pr view N`, GET only) for each known number. Nothing is written, anywhere. Standard library only,
beside profile.py.
"""
import os
import re
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import evidence_store  # noqa: E402
import pr_title  # noqa: E402
import profile  # noqa: E402

SUFFIX = (r"(?:body\.md|task\.txt|findings\.json|msg\.txt|ship\d*\.log|review\.txt|review\d*\.out|rereview\d*\.out"
          r"|attest\d*\.log|rebase\.(?:out|txt)|confirm\.log|merge\.log|release\.log|bot\.txt|copilot\.txt|records\.json"
          r"|plan(?:-[a-z]+)?[0-9]*\.out|plan-(?:review|findings)[0-9]*\.(?:txt|json)|(?:plan-review[0-9]*|[a-z]+)\.session)")
GATE_LOG = "$FACTORY_SLUG-"  # a gate's log is a delivery's file when its name starts so (gates.py binds the slug)


def glue(gates):
    """The pattern of a delivery's file names: the fixed ones, and the log of each gate the profile gives one named
    after the delivery (`log = "$FACTORY_SLUG-NAME"`: the security gate's, for the first project)."""
    logs = sorted({re.escape(gate["log"][len(GATE_LOG):]) for gate in gates
                   if gate.get("log", "").startswith(GATE_LOG) and "$" not in gate["log"][len(GATE_LOG):]})
    suffix = "|".join([SUFFIX] + logs)
    return re.compile(r"^(?P<slug>.+?)(?:-(?:%s)|\.(?:sid|num|patch))$" % suffix)


REVISION = re.compile(r"^(.+)-r([0-9]+)$")  # `ka5-adr-gate-on-r2`: the second revision of `ka5-adr-gate-on`
# the branch a review or ship record names: `(feat/x, head d45d654)` in a review prompt, `Plain labels OK: feat/x`
BRANCH_TEXT = re.compile(r"\(([a-z]+/[A-Za-z0-9._/-]+), head |Plain labels OK: ([a-z]+/[A-Za-z0-9._/-]+)")
REVIEW = re.compile(r"^.+?-(?:re)?review\d*\.out$")
ATTEST = re.compile(r"^.+?-attest\d*\.log$")
VERDICT = re.compile(r"\b(APPROVE|REJECT|ACCEPT)\b|(?i:\bverdict:\s*(approve))\b")
MERGE_LOG = "%s-merge.log"
# A delivery waiting at review or before is followed by its next step within minutes to a day (every live one
# in the first project was <= 1d); one still there after STALE_DAYS is abandoned or merged under another name.
STALE_DAYS = 3
# An attested delivery waits for CI and the merge, which takes 3 to 6 days for real ones, so it is stale later.
ATTESTED_STALE_DAYS = 7
STALE = "stale"
SILENT_SECONDS = 3600  # a review output with no verdict that has not changed for an hour is not running
NO_VERDICT = "review output has no verdict"
PLAN_TURN = "plan turn saved"
PR_TEXT = re.compile(r"(?:\bPR #?|/pull/|pull request #)([0-9]{1,9})\b")
# a pull request, issue or commit page of a repository: the repository the delivery's text names
REPO_TEXT = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:pull|issues|commit)/")
NOTES = ("evidence store", "no evidence store", "stale duplicate store", "no local ref", "gh ")
MERGED = re.compile(r"^MERGED [0-9a-f]{7,}", re.M)
VERDICT_LINES = 12  # the reply opens with the verdict; a harness warning or two may come first
FINISHED = "merged"
CLOSED = "closed: only ship records remain"  # records and scan files, no message, body, task or review: no live work


def title_of(attempts, packet_file, slug):
    """The `title` of `<attempts>/<slug>/<packet_file>`, control characters and lone surrogates made spaces; `-` when there is none (no
    record, an unreadable or over-large one, no text title) or SLUG would leave the attempts folder."""
    if not slug or slug in (".", "..") or "/" in slug or ".." in slug:
        return "-"
    title = (evidence_store.read_json(os.path.join(attempts, slug, packet_file)) or {}).get("title")
    text = " ".join(pr_title.plain(title).split()) if isinstance(title, str) else ""
    try:
        text.encode("utf-8")  # a title that cannot be printed must never fail the status
    except UnicodeEncodeError:
        return "-"
    return text or "-"


def text_of(path, limit=None):
    """A file's text, or an empty string when it cannot be read; `limit` is a count of bytes from the start."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read(limit)
    except OSError:
        return ""


def age(files, now):
    """How long ago the delivery's newest file was written: `3d`, or `5h` under a day."""
    hours = int((now - max(files.values()) / 1e9) / 3600)
    return "%dd ago" % (hours // 24) if hours >= 24 else "%dh ago" % max(hours, 0)


STORE_SLUG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")  # the slug rule of delivery_dir.sh, with no leading dot in store mode


def path_of(folders, name):
    """The path of NAME in the first of FOLDERS that holds it (a plain string is one folder), else in the last."""
    folders = (folders,) if isinstance(folders, str) else folders
    for folder in folders:
        if os.path.isfile(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return os.path.join(folders[-1], name)


def slugs(work, pattern):
    """{slug: {file name: modification time}} for every delivery file of the work folder."""
    found = {}
    try:
        names = os.listdir(work)
    except OSError:
        return found
    for name in names:
        match = pattern.match(name)
        if not match:
            continue
        try:
            seen = os.stat(os.path.join(work, name))
        except OSError:  # removed between the listing and the stat
            continue
        if stat.S_ISREG(seen.st_mode):
            found.setdefault(match.group("slug"), {})[name] = seen.st_mtime_ns
    return found


def stored(evidence, pattern):
    """{slug: (store folder, {file name: modification time})} of each plain-slug `<attempts>/<slug>/work` of the
    evidence tree, with the names whose slug is its own; a folder whose real path leaves the tree is skipped."""
    tree = os.path.realpath(os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"]))
    base, found = os.path.join(tree, evidence["attempts"]), {}
    try:
        names = os.listdir(base)
    except OSError:
        return found
    for name in names:
        folder = os.path.join(base, name, "work")
        if STORE_SLUG.fullmatch(name) and profile.under(os.path.realpath(folder), tree):
            own = slugs(folder, pattern).get(name)
            if own:
                found[name] = (folder, own)
    return found


def verdict(folders, slug, files):
    """The newest review output's verdict: APPROVE, REJECT, TIMED OUT, NO VERDICT (none readable and the file has not
    changed for an hour), or "" when there is none yet. A plan review (`<slug>-plan*`) is not the delivery's review."""
    outputs = [name for name in files if name.startswith(slug + "-") and REVIEW.match(name)
               and not name.startswith(slug + "-plan")]
    if not outputs:
        return None
    newest = max(outputs, key=lambda name: (files[name], name))
    text = text_of(path_of(folders, newest))
    if "REVIEW TIMED OUT" in text:
        return "TIMED OUT"
    lines = [line for line in text.splitlines() if line.strip()][:VERDICT_LINES]
    found = VERDICT.search("\n".join(lines))
    if not found:
        return "NO VERDICT" if time.time() - files[newest] / 1e9 > SILENT_SECONDS else ""
    said = found.group(1) or found.group(2).upper()
    return "APPROVE" if said == "ACCEPT" else said


def number(folders, slug):
    """The pull request number from `<slug>.num`, or an empty string."""
    return evidence_store.number_of(text_of(path_of(folders, slug + ".num"), 20).strip())


def branches_of(folders, files):
    """The branch names the delivery's review prompt and ship logs name; a delivery's review can run under the
    branch's own name while its number sits in the file set of the delivery that opened the pull request."""
    found = set()
    for name in files:
        if name.endswith("-review.txt") or (name.endswith(".log") and "-ship" in name):
            found.update(one or two for one, two in BRANCH_TEXT.findall(text_of(path_of(folders, name),
                                                                              evidence_store.MAX_RECORD)))
    return found


def newest_revision(slug, known):
    """The newest later revision of the delivery (`<base>-rN`, N above its own; a key with no suffix is r1) that has
    files of its own, or ''."""
    found = REVISION.match(slug)
    base, own = (found.group(1), int(found.group(2))) if found else (slug, 1)
    later = [(int(match.group(2)), name) for name in known for match in [REVISION.match(name)]
             if match and match.group(1) == base and int(match.group(2)) > own]
    return max(later)[1] if later else ""


def stage(folders, slug, files, worktree, pr):
    """(stage, next command) of one delivery, from its files alone; `pr` is its pull request number, or ''."""
    wt = worktree or "WORKTREE"
    shown = " (PR %s)" % pr if pr else ""
    logs = [name for name in files if ATTEST.match(name)]
    if logs:
        newest = max(logs, key=lambda name: (files[name], name))
        lines = [line.strip() for line in text_of(path_of(folders, newest)).splitlines() if line.strip()]
        last = ": " + lines[-1][:70] if lines else ""  # why the last attest stopped, in its own words
        return "attested, not merged" + shown + last, "pipeline/wait-merge.sh %s %s" % (wt, pr or "PR")
    said = verdict(folders, slug, files)
    if said == "APPROVE":
        return "review approved" + shown, ("pipeline/pi-review.sh --turn --slug %s --role sign factory-signer %s "
                                           "PROMPT, the prompt naming the head sha and the PR and running only "
                                           "pipeline/attest.sh %s %s %s REVIEWER_SESSION IMPLEMENTER_SESSION "
                                           "%s-findings.json SUMMARY ORACLE %s-body.md"
                                           % (slug, wt, wt, slug, pr or "PR", slug, slug))
    if said == "REJECT":
        return "review rejected" + shown, ("fix it, then pipeline/ship.sh %s %s %s-msg.txt SOURCE amend, then "
                                           "pipeline/open-pr.sh %s %s BUDGET_MINUTES" % (wt, slug, slug, slug, wt))
    if said == "TIMED OUT":
        return "review timed out", "pipeline/review-status.sh %s, then open-pr.sh again" % slug
    if said == "NO VERDICT":
        return NO_VERDICT, "pipeline/review-status.sh %s" % slug
    if said == "":
        return "review running", "pipeline/review-status.sh %s" % slug
    body, task = slug + "-body.md" in files, slug + "-task.txt" in files
    if body and task:
        return "ready to open the pull request", "pipeline/open-pr.sh %s %s BUDGET_MINUTES" % (slug, wt)
    if body or task:
        missing = "task" if body else "body"
        return missing + " missing", "write %s-%s" % (slug, "task.txt" if body else "body.md")
    if any(name.startswith(slug + "-ship") for name in files):
        return "shipped; body and task missing", "write %s-body.md and %s-task.txt" % (slug, slug)
    if slug + "-msg.txt" in files:
        return "message written", "pipeline/ship.sh %s %s %s-msg.txt SOURCE" % (wt, slug, slug)
    if any(name.startswith(slug + "-plan") and name.endswith(".out") for name in files):
        return PLAN_TURN, "write %s-msg.txt (new-delivery.sh %s), then ship.sh" % (slug, slug)
    return CLOSED, "nothing"


def stale_after(state):
    """Days after which a row in this state is stale, or None when the state never goes stale."""
    if state.startswith("attested, not merged"):
        return ATTESTED_STALE_DAYS
    waiting = ("review approved", "review rejected", "review running", "review timed out", NO_VERDICT, PLAN_TURN,
               "message written")
    if state.startswith(waiting) or state.endswith(" missing"):
        return STALE_DAYS
    return None


def logs_of(folders, slug, files):
    """[(name, text)] of the delivery's attest logs and merge log, each read once."""
    return [(name, text_of(path_of(folders, name))) for name in sorted(files)
            if ATTEST.match(name) or name == MERGE_LOG % slug]


def pointers_of(logs, attempts):
    """[(store folder, attempt name)] the attest logs name: `wrote <store>/<attempts>/<name>/<file>`."""
    found = re.compile(r"wrote (/[^\s\x00]+?)/%s/([A-Za-z0-9][A-Za-z0-9._-]*)/" % re.escape(attempts))
    return sorted({pair for _, text in logs for pair in found.findall(text)})


class Reading:
    """What one run knows besides the work folder: the project, its stores, the branch's merged numbers, the forge."""

    def __init__(self, project, store, branch, states, attempts, aliases=None, known=()):
        self.project, self.store, self.branch, self.states, self.attempts = project, store, branch, states, attempts
        self.aliases, self.known = aliases or {}, known  # {branch name: [pull request numbers]}, the delivery keys


def examine(folders, slug, files, logs, reading, worktree):
    """(stage, next command, notes) of one delivery: the file reading, reconciled with the store, the branch and
    the forge. Flags go in brackets after the stage; none changes what the stage means."""
    store, flags, notes = reading.store, [], []
    own = number(folders, slug)
    texts = [text for _, text in logs]
    wanted = ([own] if own else []) + [n for t in texts for n in dict.fromkeys(PR_TEXT.findall(t))]
    if not wanted:  # no number of its own: the one the delivery that opened this branch's pull request holds
        wanted = sorted({n for name in branches_of(folders, files) for n in reading.aliases.get(name, ())}, key=int)[-1:]
    pairs = pointers_of(logs, reading.attempts)
    got = store.match(slug, list(dict.fromkeys(wanted)), {name for _, name in pairs})
    record = store.record(got[0]) if got else evidence_store.Record(False, set(), [])
    numbers = list(dict.fromkeys(wanted + record.numbers))
    pr = own or (wanted[-1] if wanted else "") or (record.numbers[-1] if record.numbers else "")
    state, nxt = stage(folders, slug, files, worktree, pr)
    forge = reading.states.get(pr, "")
    logged = any(MERGED.search(text) for text in texts)
    branch = reading.branch is not None and any(n in reading.branch for n in numbers)
    later = [n for n in record.numbers if n != own]
    newer = newest_revision(slug, reading.known)
    noted = store.note_pr(slug) if store.stores and not pr else ""
    if noted or (state.startswith(PLAN_TURN) and later):
        state, nxt = "continued as PR #%s" % (noted or later[-1]), "nothing"
    elif record.delivery or logged or branch or forge == "merged":
        state, nxt = FINISHED, "nothing"
        if store.stores and not record.delivery:
            flags.append("merged on GitHub, no delivery record saved" if forge == "merged" and not (logged or branch)
                         else "merged, but no delivery record was saved")
    elif newer:
        later_pr = number(folders, newer)
        state, nxt = ("continued as PR #" + later_pr if state.startswith(PLAN_TURN) and later_pr
                      else "superseded by " + newer), "nothing"
    elif forge in ("open", "closed"):
        flags.append("forge: " + forge)
    if record.delivery and forge == "open":
        flags.append("delivery record exists, but the files look unfinished")
    if any(not store.is_own(base, reading.attempts) for base, _ in pairs) and (store.stores or store.foreign):
        flags.append("evidence was saved in another folder")
    if state.startswith("attested, not merged") and reading.branch is not None and pr and pr not in reading.branch:
        flags.append("attested, not on branch (waiting)")
    if got:
        notes.append("store %s (%s)" % (got[0].store, got[1]))
    named = {repo for text in [text_of(path_of(folders, name), evidence_store.MAX_RECORD)
                               for name in sorted(files) if name.endswith("-body.md")] + texts
             for repo in REPO_TEXT.findall(text)}
    if record.repos:
        who = "this" if reading.project in record.repos else "other"
    elif (got and got[0].role != "stale duplicate") or any(store.is_own(base, reading.attempts) for base, _ in pairs):
        who = "this"
    elif any(base in store.foreign for base, _ in pairs):
        who = "other"
    elif reading.project in named:
        who = "this"
    else:
        who = "other" if named else "unowned"
    if who != "this":
        notes.append("other project" if who == "other" else "unowned")
    return state + (" [%s]" % ", ".join(flags) if flags else ""), nxt, notes, who, numbers


def main(argv):
    args = list(argv[1:])
    flags = {flag: flag in args for flag in ("--all", "--forge")}
    args = [arg for arg in args if arg not in flags]
    show_all, ask_forge = flags["--all"], flags["--forge"]
    usage = "usage: delivery_status.py [--all] [--forge] [--worktree DIR]"
    worktree = ""
    if "--worktree" in args:
        at = args.index("--worktree")
        if at + 1 >= len(args):
            print(usage, file=sys.stderr)
            return 2
        worktree = args[at + 1]
        del args[at:at + 2]
    if args:
        print(usage, file=sys.stderr)
        return 2
    try:
        loaded = profile.load(worktree or None)
    except (profile.Refusal, OSError) as error:
        print("delivery_status: %s" % error, file=sys.stderr)
        return profile.REFUSED
    listed, closing = rows(loaded, worktree, show_all, ask_forge)
    for _, columns, _ in listed:
        print("\t".join(columns))
    for line in closing:
        print(line)
    return 0


def rows(loaded, worktree, show_all=False, ask_forge=False):
    """What main prints, as data for its reader, pipeline/dispatcher.py: (listed, closing).
    `listed` holds, in the order main prints them, one (slug, columns, files) per row: the cells of its line and
    the delivery's {file name: modification time}; `closing` the lines printed after the rows, or the one line
    that says no delivery was found."""
    work = loaded["paths"]["work"]
    evidence = loaded["evidence"]
    pattern, where = glue(loaded["gates"]), {}
    found = slugs(work, pattern)
    if evidence["deliveries"] == "store":  # the store's copy of a name wins, with its time
        for slug, (folder, own) in stored(evidence, pattern).items():
            found[slug], where[slug] = {**found.get(slug, {}), **own}, (folder, work)
    if not found:
        return [], ["no deliveries in %s: start one with new-delivery.sh SLUG" % work]
    folders = {slug: where.get(slug, work) for slug in found}  # store folder, then paths.work
    project = loaded["repository"]["slug"]
    logs = {slug: logs_of(folders[slug], slug, found[slug]) for slug in found}
    pairs = {slug: pointers_of(logs[slug], evidence["attempts"]) for slug in found}
    store = evidence_store.Evidence(loaded.values, {base for each in pairs.values() for base, _ in each})
    branch = evidence_store.merged_numbers(loaded.common, loaded["repository"]["remote"],
                                           loaded["repository"]["integration_branch"])
    states, problem = {}, ""
    if ask_forge:
        known = {number(folders[slug], slug) for slug in found} | {n for slug in found for _, text in logs[slug]
                                                          for n in PR_TEXT.findall(text)}
        states, problem = evidence_store.forge(sorted(known - {""}), project)
    aliases = {}
    for slug in found:
        if number(folders[slug], slug):
            for name in branches_of(folders[slug], found[slug]):
                aliases.setdefault(name, []).append(number(folders[slug], slug))
    reading = Reading(project, store, branch, states, evidence["attempts"], aliases, set(found))
    attempts = os.path.join(os.path.expanduser(evidence["root"]), evidence["tree"], evidence["attempts"])
    packet_file = loaded["records"]["packet_file"]
    finished, hidden, others, now = 0, 0, 0, time.time()
    listed, closing = [], []
    for slug in sorted(found):
        state, nxt, notes, who, _ = examine(folders[slug], slug, found[slug], logs[slug], reading, worktree)
        if who == "other":
            others += 1
            if not show_all:
                continue
        if state.startswith((FINISHED, "continued as", "superseded by", CLOSED)):
            finished += 1
            if not show_all:
                continue
        days = (now - max(found[slug].values()) / 1e9) / 86400
        limit = stale_after(state.split(" [")[0])  # a flag never changes what a stage means
        if limit is not None and days > limit:
            state = "%s (%dd): %s" % (STALE, int(days), state)
            hidden += 1
            if not show_all:
                continue
        listed.append((slug, [slug, state, nxt, age(found[slug], now), title_of(attempts, packet_file, slug)]
                       + ["; ".join(notes)] * bool(notes), found[slug]))
    if finished and not show_all:
        closing.append("(%d finished deliveries not listed; --all lists them)" % finished)
    if hidden and not show_all:
        closing.append("(%d stale deliveries not listed; --all lists them)" % hidden)
    if others and not show_all:
        closing.append("(%d deliveries of other projects not listed; --all lists them)" % others)
    if not store.stores:
        closing.append("no evidence store (looked in %s)" % evidence_store.shown(os.path.join(
            evidence["root"], evidence["tree"], evidence["attempts"])))
    elif len([one for one in store.stores if one.role != "stale duplicate"]) > 1:  # one root is in each row's column 6
        closing.append("evidence stores: %s" % ", ".join("%s (%s)" % (one.label, one.role) for one in store.stores
                                                         if one.role != "stale duplicate"))
    for one in (one for one in store.stores if one.role == "stale duplicate"):
        count = sum(1 for each in pairs.values() for base, _ in each if evidence_store.shown(base) == one.label)
        closing.append("stale duplicate store: %s (%d pointers; read-only, nothing deleted)" % (one.label, count))
    if branch is None:
        closing.append("no local ref for the integration branch: merges are not checked against it")
    if problem:
        closing.append(problem)
    return listed, closing


if __name__ == "__main__":
    sys.exit(main(sys.argv))
