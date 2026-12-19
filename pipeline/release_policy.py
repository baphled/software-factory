"""Say whether the post-merge gate may release with no human step: the project's `release.auto` policy, then the
due check, then the newest release record, then the mode's own rule.

    release_policy.py [--worktree DIR]

Prints one JSON line `{"mode", "go", "why", "policy_commit"}`. Exit 10 go, 0 no (the line says why), 2 cannot tell (a
ref missing, the release records unreadable, git failing), 4 no profile or an invalid one. It writes nothing and never
fetches: it reads the refs as last fetched, as release_due.py does.

Go needs every one of:
  (1) `release.auto` is not `off` (the default: nothing is ever released unattended);
  (2) the newest release record under the attempts folder is neither failed nor pending: after a failed or an
      unfinished release the policy says no until a later release succeeds (a release by hand, or
      `make release-restore`, which closes a pending record); nothing else records the pause;
  (3) release_due.py says due with every check known (online): a check it cannot answer is no go;
  (4) the mode's rule: `on-merge` any; `daily` the last release tag on the release branch at least 24 hours old (no
      tag is no go); `batch(N)` at least N releasable commits not yet on the release branch; `plan` a finished plan
      whose unreleased commits earn a level (release_plans.py; the commit types decide, never a packet's kind), or,
      when none is finished, a breaking `fix` commit, or one whose age passes `release.max_age_days` (a valve; the
      checks above still apply).
`policy_commit` is the last commit of the integration ref that changed the profile: the reviewed commit that
carried the owner's choice, which the gate writes into its log.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import release_cut as rc  # noqa: E402
import release_due as due  # noqa: E402
import release_plans  # noqa: E402
from release_transport import Transport  # noqa: E402

DAY = 24 * 60 * 60
BATCH = re.compile(r"batch\((\d+)\)")


def newest_record(attempts):
    """(kind, name) of the newest release record: kind is `released`, `failed` or `pending`; None when there is none.
    A folder that cannot be read is `Cannot`: the pause cannot be judged."""
    try:
        found = [(m.group(1), os.stat(os.path.join(attempts, n)).st_mtime, n, m.group(2))
                 for n in os.listdir(attempts) for m in [due.RECORD.match(n)] if m]
    except OSError as error:
        raise due.Cannot("release records cannot be read: " + due.line(error)) from None
    if not found:
        return None
    _, _, name, kind = max(found)
    return ("released" if kind.startswith("v") else kind.split("-")[0]), name


def policy_commit(where, ref):
    """The last commit of the integration ref that changed the profile (empty when none did)."""
    out, err, code = due.git(where, "log", "-1", "--format=%H", ref, "--", profile.DEFAULT_PATH)
    if code:
        raise due.Cannot("git log %s failed: %s" % (ref, due.line(err)))
    return out.strip()


def releasable(where, ctx):
    """How many non-merge commits in release..integration earn a release level."""
    messages = due.unreleased(where, ctx.release_ref, ctx.integration_ref)
    types, breaking, why = due.release_rules(where, ctx.integration_ref)
    if why:
        raise due.Cannot(why)
    return sum(1 for message in messages if due.level_of(message, types, breaking) != "none")


def last_tag_age(where, ctx, now):
    """(tag, seconds since its commit) of the newest tag on the release branch; (None, 0) when it has none."""
    out, _, code = due.git(where, "describe", "--tags", "--abbrev=0", ctx.release_ref)
    tag = out.strip()
    if code or not tag:
        return None, 0
    out, err, code = due.git(where, "log", "-1", "--format=%ct", tag + "^{commit}")
    if code or not out.strip().isdigit():
        raise due.Cannot("the date of tag %s cannot be read: %s" % (tag, due.line(err)))
    return tag, int(now.timestamp()) - int(out.strip())


def plan_answer(loaded, where, ctx):
    """(plan, why): the lowest-id finished plan whose commits earn a level, else (None, the no-go why)."""
    found = release_plans.plans(loaded, where, ctx)
    for plan in found:  # sorted by id
        if plan["due"] and plan["level"] != "none":
            return plan, ""
    waiting = ", ".join(p["id"] for p in found if p["waits"]) or "none"
    return None, "plan: no finished plan earns a release (waiting: %s)" % waiting


def unreleased_dated(where, ctx):
    """[(sha, committer time, message)] of the non-merge commits in release..integration, the release bot's out."""
    out, err, code = due.git(where, "log", "--no-merges", "--format=%x01%H %ct%n%B",
                             ctx.release_ref + ".." + ctx.integration_ref)
    if code:
        raise due.Cannot("git log %s..%s failed: %s" % (ctx.release_ref, ctx.integration_ref, due.line(err)))
    found = []
    for chunk in out.split("\x01")[1:]:
        head, _, message = chunk.partition("\n")
        sha, _, stamp = head.partition(" ")
        if not stamp.strip().isdigit():
            raise due.Cannot("the date of commit %s cannot be read: %r" % (sha[:12], stamp.strip()))
        message = message.strip()
        if not message:
            raise due.Cannot("commit %s has no message" % sha[:12])
        if not due.CHORE_RELEASE.match(message):
            found.append((sha, int(stamp), message))
    return found


def valve(loaded, where, ctx, now):
    """The why of the first valve that opens, or ''. A breaking fix is urgent (the oldest first); otherwise the oldest
    unreleased commit that earns a level, in whole days, past `release.max_age_days`."""
    types, breaking, why = due.release_rules(where, ctx.integration_ref)
    if why:
        raise due.Cannot(why)
    ages, urgent = [], ""
    for sha, stamp, message in sorted(unreleased_dated(where, ctx), key=lambda found: found[1]):
        if due.level_of(message, types, breaking) == "none":
            continue
        ages.append(max(0, (int(now.timestamp()) - stamp) // DAY))
        match = rc.HEADER.match(message.splitlines()[0])
        if not urgent and match and match.group(1) == "fix" and (match.group(3) or rc.BREAKING.search(message)):
            urgent = sha[:7]
    if urgent:
        return "breaking fix %s" % urgent
    allowed = loaded["release"]["max_age_days"]
    if ages and max(ages) > allowed:
        return "the oldest unreleased commit is %d days old; %d are allowed" % (max(ages), allowed)
    return ""


def decide(loaded, where, now, run=due.gh_get):
    """The answer as a dict; `Cannot` when it cannot be worked out."""
    mode = loaded["release"]["auto"]
    answer = {"mode": mode, "go": False, "why": "", "policy_commit": ""}
    if mode == "off":
        answer["why"] = "release.auto is off: nothing is released unattended"
        return answer
    repository = loaded["repository"]
    for name in (repository["integration_branch"], repository["release_branch"], repository["remote"]):
        if not profile.safe_branch(name):
            raise due.Cannot("%r is not a safe branch or remote name" % name)
    ctx = rc.Context.from_profile(loaded, Transport(run), None, lambda: now)
    answer["policy_commit"] = policy_commit(where, ctx.integration_ref)
    newest = newest_record(ctx.attempts)
    if newest and newest[0] != "released":
        answer["why"] = "paused: the newest release record %s is %s; a release that succeeds clears it" % (
            newest[1], newest[0])
        return answer
    count, checks = due.collect(loaded, where, False, run)
    text, is_due = due.render(count, checks, True, False)
    report = json.loads(text)
    if not is_due:
        answer["why"] = "release not due: " + "; ".join(report["reasons"])
        return answer
    if mode == "daily":
        tag, age = last_tag_age(where, ctx, now)
        if tag is None:
            answer["why"] = "daily: no release tag on %s" % ctx.release_ref
            return answer
        if age < DAY:
            answer["why"] = "daily: the last release tag %s is %d hours old; 24 are needed" % (tag, age // 3600)
            return answer
    batch = BATCH.fullmatch(mode)
    if batch:
        have = releasable(where, ctx)
        if have < int(batch.group(1)):
            answer["why"] = "%s: %d releasable commits; %s are needed" % (mode, have, batch.group(1))
            return answer
    detail = ""
    if mode == "plan":
        plan, why = plan_answer(loaded, where, ctx)
        if plan is None:
            opened = valve(loaded, where, ctx, now)
            if not opened:
                answer["why"] = why
                return answer
            detail = opened + "; "
        else:
            sent = sum(1 for packet in plan["packets"] if packet["unreleased"])
            detail = "%s finished (its commits earn %s), %d packets delivered since the last release; " % (
                plan["id"], plan["level"], sent)
    answer["go"] = True
    answer["why"] = "%s: %s%s release, %d unreleased commits" % (mode, detail, report["bump"], report["commits"])
    return answer


def parser():
    parse = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parse.add_argument("--worktree", help="the project worktree (or bare repository); default the working directory")
    return parse


def main(argv=None, now=None):
    args = parser().parse_args(argv)
    where = args.worktree or os.getcwd()
    try:
        with due.no_fetch():
            loaded = profile.load(where)
    except due.Cannot as error:
        print("release policy: %s" % due.line(error), file=sys.stderr)
        return 2
    except (profile.Refusal, OSError) as error:
        print("release policy: %s" % due.line(error, 400), file=sys.stderr)
        return profile.REFUSED
    try:
        answer = decide(loaded, where, now or datetime.now(timezone.utc))
    except (due.Cannot, OSError, ValueError, KeyError) as error:
        print("release policy: %s" % due.line(error), file=sys.stderr)
        return 2
    print(json.dumps({key: answer[key] for key in ("mode", "go", "why", "policy_commit")}, sort_keys=True))
    return 10 if answer["go"] else 0


if __name__ == "__main__":
    sys.exit(main())
