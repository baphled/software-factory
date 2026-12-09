#!/usr/bin/env python3
"""Print where each delivery stands and the next command, from the files of the profile's work folder alone.

    python3 -I delivery_status.py [--all] [--worktree DIR]

The work folder is the profile's `paths.work` (profile.py: the worktree's, or FACTORY_HOME's without --worktree). A
delivery is every `<slug>-<suffix>` or `<slug>.<sid|num|patch>` file there that a step script writes or reads (the
glue files of stages/*.md); the output is one line per delivery, `slug<TAB>stage<TAB>next command<TAB>age of its newest file`, as
_tools/status.py prints one per job. The stage is the furthest step whose outputs exist:

    closed                      only ship records (records.json, the security gate's log) remain: no live work, finished
    merged                      the attempt's delivery note exists (records.delivery_file), or an attest or merge log
                                holds a `MERGED <sha>` line: finished, listed only with --all
    attested, not merged        an attest log, no merge:                       wait-merge.sh
    review approved / rejected  the newest review output's verdict:            attest.sh / ship.sh ... amend
    review running / timed out  a review output with no verdict:               review-status.sh
    ready to open the pull request   body and task, no review:                 open-pr.sh
    shipped; body and task missing / message written   a ship log / a message: write them / ship.sh

The delivery note is looked up under `<attempts>/<slug>/` and `<attempts>/*-<slug>/`, and a MERGED line is looked for
in the attest logs and `<slug>-merge.log`. A delivery whose key is a short form of its attempt's name cannot be shown
merged from the files, so it lists as live; once its newest file is older than STALE_DAYS (ATTESTED_STALE_DAYS when
attested) its row reads `stale (Nd): ...` and is listed only with --all, counted otherwise. Nothing is written, anywhere. Standard
library only, beside profile.py.
"""
import glob
import os
import re
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

SUFFIX = (r"(?:body\.md|task\.txt|findings\.json|msg\.txt|ship\d*\.log|review\.txt|review\d*\.out|rereview\d*\.out"
          r"|attest\d*\.log|rebase\.(?:out|txt)|confirm\.log|merge\.log|release\.log|bot\.txt|copilot\.txt|records\.json"
          r"|plan[a-z-]*\.out|[a-z][a-z0-9-]*\.session)")
GATE_LOG = "$FACTORY_SLUG-"  # a gate's log is a delivery's file when its name starts so (gates.py binds the slug)


def glue(gates):
    """The pattern of a delivery's file names: the fixed ones, and the log of each gate the profile gives one named
    after the delivery (`log = "$FACTORY_SLUG-NAME"`: the security gate's, for the first project)."""
    logs = sorted({re.escape(gate["log"][len(GATE_LOG):]) for gate in gates
                   if gate.get("log", "").startswith(GATE_LOG) and "$" not in gate["log"][len(GATE_LOG):]})
    suffix = "|".join([SUFFIX] + logs)
    return re.compile(r"^(?P<slug>.+?)(?:-(?:%s)|\.(?:sid|num|patch))$" % suffix)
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
MERGED = re.compile(r"^MERGED [0-9a-f]{7,}", re.M)
VERDICT_LINES = 12  # the reply opens with the verdict; a harness warning or two may come first
FINISHED = "merged"
CLOSED = "closed: only ship records remain"  # records and scan files, no message, body, task or review: no live work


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


def verdict(work, slug, files):
    """The newest review output's verdict: APPROVE, REJECT, TIMED OUT, or "" when there is none yet."""
    outputs = [name for name in files if name.startswith(slug + "-") and REVIEW.match(name)]
    if not outputs:
        return None
    newest = max(outputs, key=lambda name: (files[name], name))
    text = text_of(os.path.join(work, newest))
    if "REVIEW TIMED OUT" in text:
        return "TIMED OUT"
    lines = [line for line in text.splitlines() if line.strip()][:VERDICT_LINES]
    found = VERDICT.search("\n".join(lines))
    if not found:
        return ""
    said = found.group(1) or found.group(2).upper()
    return "APPROVE" if said == "ACCEPT" else said


def merged(work, slug, files, attempts):
    """True when a delivery note exists under the attempt `<slug>` or `<date>-<slug>`, or an attest log or
    `<slug>-merge.log` of the delivery has a MERGED line."""
    if os.path.isfile(os.path.join(attempts, slug, "delivery.json")):
        return True
    # glob.escape: a slug is a file-name word, but `[` or `*` in one must match itself, not other attempts
    pattern = os.path.join(glob.escape(attempts), "*-" + glob.escape(slug), "delivery.json")
    if any(os.path.isfile(path) for path in glob.glob(pattern)):
        return True
    logs = [name for name in files if ATTEST.match(name) or name == MERGE_LOG % slug]
    return any(MERGED.search(text_of(os.path.join(work, name))) for name in logs)


def number(work, slug):
    """The pull request number from `<slug>.num`, or an empty string."""
    return text_of(os.path.join(work, slug + ".num"), 20).strip()


def stage(work, slug, files, attempts, worktree):
    """(stage, next command) of one delivery, from its files alone."""
    wt = worktree or "WORKTREE"
    pr = number(work, slug)
    shown = " (PR %s)" % pr if pr else ""
    if merged(work, slug, files, attempts):
        return FINISHED, "nothing"
    logs = [name for name in files if ATTEST.match(name)]
    if logs:
        newest = max(logs, key=lambda name: (files[name], name))
        lines = [line.strip() for line in text_of(os.path.join(work, newest)).splitlines() if line.strip()]
        last = ": " + lines[-1][:70] if lines else ""  # why the last attest stopped, in its own words
        return "attested, not merged" + shown + last, "pipeline/wait-merge.sh %s %s" % (wt, pr or "PR")
    said = verdict(work, slug, files)
    if said == "APPROVE":
        return "review approved" + shown, ("pipeline/attest.sh %s %s %s SESSION %s-findings.json SUMMARY ORACLE "
                                           "%s-body.md" % (wt, slug, pr or "PR", slug, slug))
    if said == "REJECT":
        return "review rejected" + shown, ("fix it, then pipeline/ship.sh %s %s %s-msg.txt SOURCE amend, then "
                                           "pipeline/open-pr.sh %s %s TITLE BUDGET_MINUTES" % (wt, slug, slug, slug, wt))
    if said == "TIMED OUT":
        return "review timed out", "pipeline/review-status.sh %s, then open-pr.sh again" % slug
    if said == "":
        return "review running", "pipeline/review-status.sh %s" % slug
    body, task = slug + "-body.md" in files, slug + "-task.txt" in files
    if body and task:
        return "ready to open the pull request", "pipeline/open-pr.sh %s %s TITLE BUDGET_MINUTES" % (slug, wt)
    if body or task:
        missing = "task" if body else "body"
        return missing + " missing", "write %s-%s" % (slug, "task.txt" if body else "body.md")
    if any(name.startswith(slug + "-ship") for name in files):
        return "shipped; body and task missing", "write %s-body.md and %s-task.txt" % (slug, slug)
    if slug + "-msg.txt" in files:
        return "message written", "pipeline/ship.sh %s %s %s-msg.txt SOURCE" % (wt, slug, slug)
    if any(name.startswith(slug + "-plan") and name.endswith(".out") for name in files):
        return "plan turn saved", "write %s-msg.txt (new-delivery.sh %s), then ship.sh" % (slug, slug)
    return CLOSED, "nothing"


def stale_after(state):
    """Days after which a row in this state is stale, or None when the state never goes stale."""
    if state.startswith("attested, not merged"):
        return ATTESTED_STALE_DAYS
    waiting = ("review approved", "review rejected", "review running", "review timed out")
    if state.startswith(waiting) or state.endswith(" missing"):
        return STALE_DAYS
    return None


def main(argv):
    args = list(argv[1:])
    show_all = "--all" in args
    if show_all:
        args.remove("--all")
    worktree = ""
    if "--worktree" in args:
        at = args.index("--worktree")
        if at + 1 >= len(args):
            print("usage: delivery_status.py [--all] [--worktree DIR]", file=sys.stderr)
            return 2
        worktree = args[at + 1]
        del args[at:at + 2]
    if args:
        print("usage: delivery_status.py [--all] [--worktree DIR]", file=sys.stderr)
        return 2
    try:
        loaded = profile.load(worktree or None)
    except (profile.Refusal, OSError) as error:
        print("delivery_status: %s" % error, file=sys.stderr)
        return profile.REFUSED
    work = loaded["paths"]["work"]
    evidence = loaded["evidence"]
    attempts = os.path.join(evidence["root"], evidence["tree"], evidence["attempts"])
    found = slugs(work, glue(loaded["gates"]))
    if not found:
        print("no deliveries in %s: start one with new-delivery.sh SLUG" % work)
        return 0
    finished, hidden, now = 0, 0, time.time()
    for slug in sorted(found):
        state, nxt = stage(work, slug, found[slug], attempts, worktree)
        if state in (FINISHED, CLOSED):
            finished += 1
            if not show_all:
                continue
        days = (now - max(found[slug].values()) / 1e9) / 86400
        limit = stale_after(state)
        if limit is not None and days > limit:
            state = "%s (%dd): %s" % (STALE, int(days), state)
            hidden += 1
            if not show_all:
                continue
        print("%s\t%s\t%s\t%s" % (slug, state, nxt, age(found[slug], now)))
    if finished and not show_all:
        print("(%d finished deliveries not listed; --all lists them)" % finished)
    if hidden and not show_all:
        print("(%d stale deliveries not listed; --all lists them)" % hidden)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
