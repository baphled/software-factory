"""Say whether a release is due, and how big: a read-only report over the refs as last fetched.

    release_due.py [--worktree DIR] [--json] [--offline]

Checks, each one function returning a ``Check`` (pass, fail or unknown with its reason, or info):
(1) commits: the non-merge commits of ``release..integration`` that are not ``chore(release)``; (2) bump: the highest
of major, minor and patch they earn under the ``releaseRules`` of ``.releaserc.json`` read from the integration ref
(the release tool's ``RELEASABLE`` types when the file names none; a ``!`` or ``BREAKING CHANGE:`` is major), ``none``
when nothing is releasable; (3) ci: green on the required checks at the integration tip, by the release tool's own
``required_contexts`` and ``ci_green`` (GET); (4) pending: no pending release record under the attempts folder
(``release_record.pending``); (5) pulls: the open pull requests into the integration branch (GET), reported and no
condition (only a pull request mid-merge blocks a release); (6) sets: no half-merged release set, one with a packet
delivered on the integration branch and unreleased while another is not delivered there (an absent sets file is "no
sets"); (7) latest: the newest release record, reported and no condition. Due means (2) is not ``none`` and (3), (4)
and (6) pass; a check that is unknown means not due, and its reason is printed. ``--offline`` makes no forge call and
marks (3) and (5) unknown.

The program never fetches (not even the profile's reviewed ref) and writes nothing. It runs argv lists with no shell, validates branch names with
``profile.safe_branch`` before any argv, treats commit messages as data, and bounds every ``gh`` call by
``GH_TIMEOUT`` (and allows ``gh api`` GET only). The report prints once, after every check has returned: one line
``release due: yes|no (<bump>, <n> commits): <reasons>``, then one line per check; ``--json`` prints one object.
Exit 10 due, 0 not due, 2 cannot tell (a ref missing, git failing), 4 no profile.
"""
import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import release_cut as rc  # noqa: E402
import release_gate  # noqa: E402
import release_record as rec  # noqa: E402
from release_transport import Transport, TransportError  # noqa: E402

GH_TIMEOUT = 30   # seconds per gh call: a hanging gh ends as "unknown"
GIT_TIMEOUT = 60
LEVELS = ("none", "patch", "minor", "major")
CHORE_RELEASE = re.compile(r"^chore\(release\)[:!]")
RECORD = re.compile(r"^(\d{4}-\d{2}-\d{2})-release-(v\d+\.\d+\.\d+|failed-.+|pending-.+)$")
WRITING = ("--method", "-X", "--input", "-f", "-F", "--field", "--raw-field")


class Cannot(Exception):
    """The answer cannot be worked out at all (a ref missing, git failing): one line, exit 2, no report."""


class Check(NamedTuple):
    name: str
    state: str   # pass, fail, unknown or info
    detail: str


def line(text, limit=200):
    """One bounded printable line from any text (a failure message may hold newlines or control characters)."""
    return re.sub(r"[\x00-\x1f\x7f]", "?", " ".join(str(text).split()))[:limit]


def git(where, *args):
    """git's answer in ``where`` (stdout text, stderr text, exit code); a git that cannot run is ``Cannot``."""
    try:
        done = profile.git(*args, cwd=where, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Cannot("git %s: %s" % (args[0], line(error))) from None
    return done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace"), done.returncode


def gh_get(args, stdin=None):
    """``gh api`` GET only, with a timeout; the ``run`` the release transport expects. Anything else is refused."""
    if stdin is not None or args[:1] != ["api"] or any(a in WRITING or a.startswith("--method=") for a in args):
        raise TransportError("refused: the due check only reads (gh api, GET)")
    try:
        done = subprocess.run(["gh", *args], capture_output=True, text=True, check=False, timeout=GH_TIMEOUT,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise TransportError("gh gave no answer in %s s" % GH_TIMEOUT) from None
    except OSError as error:
        raise TransportError("gh cannot run: %s" % line(error)) from None
    if done.returncode != 0:
        raise TransportError("gh failed: " + line(done.stderr), done.stderr)
    return done.stdout


@contextlib.contextmanager
def no_fetch():
    """``profile.load`` fetches a branch ref named by ``source.toml`` before it reads the profile; this program
    never fetches, so the ref is resolved as last fetched (a missing ref is ``Cannot``)."""
    saved = profile.resolve_commit

    def resolve_only(common, ref):
        done = profile.git("rev-parse", "--verify", "--quiet", ref + "^{commit}", cwd=common)
        found = done.stdout.decode().strip()
        if done.returncode or not profile.COMMIT_ID.fullmatch(found):
            raise Cannot("the profile ref %s is missing: fetch it first (this check never fetches)" % ref)
        return found, "", ""

    profile.resolve_commit = resolve_only
    try:
        yield
    finally:
        profile.resolve_commit = saved


def resolve(where, ref):
    """The commit a ref names; a ref that is missing (never fetched) is ``Cannot``."""
    out, _, code = git(where, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if code or not rc.COMMIT_SHA.fullmatch(out.strip()):
        raise Cannot("%s is missing: fetch it first (this check never fetches)" % ref)
    return out.strip()


def unreleased(where, release_ref, integration_ref):
    """The full messages of the non-merge commits in ``release..integration`` that are not ``chore(release)``."""
    out, err, code = git(where, "rev-list", "--no-merges", "--format=%B%x00", "--no-commit-header",
                         release_ref + ".." + integration_ref)
    if code:
        raise Cannot("git rev-list %s..%s failed: %s" % (release_ref, integration_ref, line(err)))
    messages = [message.strip() for message in out.split("\0") if message.strip()]
    return [message for message in messages if not CHORE_RELEASE.match(message)]


def release_rules(where, ref):
    """(levels by type, level of a breaking change, ''), or (None, None, reason) when the rules cannot be read. The
    file is read from ``ref``; absent, or naming no rule, it is the release tool's RELEASABLE types."""
    out, err, code = git(where, "ls-tree", "--name-only", ref, "--", ".releaserc.json")
    if code:
        raise Cannot("git ls-tree %s failed: %s" % (ref, line(err)))
    default = ({kind: "minor" if kind == "feat" else "patch" for kind in rc.RELEASABLE}, "major", "")
    if not out.strip():
        return default
    out, err, code = git(where, "show", "%s:.releaserc.json" % ref)
    try:
        if code:
            raise ValueError(line(err))
        found = [p[1] for p in json.loads(out)["plugins"]
                 if isinstance(p, list) and len(p) > 1 and p[0] == "@semantic-release/commit-analyzer"]
        listed = [rule for options in found for rule in options.get("releaseRules") or []]
        if not listed:
            return default
        types, breaking = {}, "major"
        for rule in listed:
            level = rule["release"] or "none"
            if level not in LEVELS:
                raise ValueError("release level %r" % (level,))
            if rule.get("breaking"):
                breaking = level
            elif "type" in rule:
                types[rule["type"]] = level
        return types, breaking, ""
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return None, None, ".releaserc.json cannot be read: " + line(error)


def level_of(message, types, breaking):
    """The release level one commit earns: its type's, or the breaking level for a ``!`` or a BREAKING CHANGE."""
    match = rc.HEADER.match(message.splitlines()[0])
    found = ["none"]
    if match and match.group(1) in types:
        found.append(types[match.group(1)])
    if (match and match.group(3)) or rc.BREAKING.search(message):
        found.append(breaking)
    return max(found, key=LEVELS.index)


def bump_check(messages, types, breaking, why):
    """The bump: the highest level any commit earns, ``none`` when nothing is releasable."""
    if why:
        return Check("bump", "unknown", why)
    level = max((level_of(m, types, breaking) for m in messages), key=LEVELS.index, default="none")
    return Check("bump", "pass" if level != "none" else "fail", level)


def ci_check(ctx, sha):
    """Green on the required checks at ``sha``, by the release tool's own functions (its log lines are dropped:
    this program writes nothing)."""
    try:
        with mute_log():
            required = rc.required_contexts(ctx, None)
        statuses = ctx.transport.combined_status(ctx.repo, sha).get("statuses") or []
        runs = ctx.transport.check_runs(ctx.repo, sha)
        if rc.ci_green(required, statuses, runs):
            return Check("ci", "pass", "green on [%s]" % ", ".join(required))
        failing = ", ".join(rc.failing_checks(required, statuses, runs)) or "no required checks configured"
    except (TransportError, rc.ReleaseError, AttributeError, KeyError, TypeError, ValueError) as error:
        return Check("ci", "unknown", "forge answer unusable: " + line(error))  # a malformed answer is "cannot tell"
    return Check("ci", "fail", "not green on [%s]" % failing)


@contextlib.contextmanager
def mute_log():
    """``release_record.log`` appends to a record file; here there is no record, so it does nothing."""
    saved = rec.log
    rec.log = lambda *args, **kwargs: None
    try:
        yield
    finally:
        rec.log = saved


def pending_check(attempts):
    """No pending release record under the attempts folder; an absent folder is unknown."""
    if not os.path.isdir(attempts):
        return Check("pending", "unknown", "no attempts folder: " + attempts)
    try:
        found = rec.pending(attempts)
    except OSError as error:
        return Check("pending", "unknown", line(error))
    return Check("pending", "fail", "; ".join(found)) if found else Check("pending", "pass", "none")


def pulls_check(run, repo, branch):
    """The open pull requests into the integration branch (GET): a reported line and no condition (only a pull request
    mid-merge blocks a release)."""
    try:
        found = json.loads(run(["api", "repos/%s/pulls?state=open&per_page=100&base=%s"
                                % (repo, urllib.parse.quote(branch, safe="/"))]))
    except (TransportError, ValueError) as error:
        return Check("pulls", "unknown", line(error))
    if not isinstance(found, list):
        return Check("pulls", "unknown", "gh returned no list")
    return Check("pulls", "info", "%d open into %s" % (len(found), branch)) if found else Check("pulls", "pass", "none")


def sets_check(loaded, where, attempts, integration_ref, release_ref):
    """No half-merged release set. An absent sets file is "no sets"; an absent attempts folder or a file that
    cannot be read is unknown."""
    if not os.path.isdir(attempts):
        return Check("sets", "unknown", "no attempts folder: " + attempts)
    evidence = loaded["evidence"]
    path = os.path.join(evidence["root"], evidence["tree"], evidence["plans"], evidence["release_sets"])
    try:
        with open(path, encoding="utf-8") as handle:
            sets = json.load(handle)["sets"]
    except FileNotFoundError:
        return Check("sets", "pass", "no sets file: no sets")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return Check("sets", "unknown", "sets file cannot be read: " + line(error))
    try:
        delivered = release_gate.deliveries(attempts, loaded["records"])
        half = []
        for entry in sets:
            commits = {p: delivered.get(p) for p in entry["packets"]}
            merged = [p for p, c in commits.items() if c and rc.COMMIT_SHA.fullmatch(c)
                      and release_gate.on(where, c, integration_ref)]
            waiting = [p for p in merged if not release_gate.on(where, commits[p], release_ref)]
            if waiting and len(merged) < len(commits):
                half.append("%s (%s unreleased)" % (entry["id"], ", ".join(waiting)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return Check("sets", "unknown", "deliveries cannot be read: " + line(error))
    return Check("sets", "fail", "half-merged: " + "; ".join(half)) if half else Check("sets", "pass", "none")


def latest_check(attempts):
    """The newest release record (released tag, failed or pending): reported, never a condition."""
    try:
        names = [(m.group(1), os.stat(os.path.join(attempts, n)).st_mtime, n, m.group(2))
                 for n in os.listdir(attempts) for m in [RECORD.match(n)] if m]
    except OSError as error:
        return Check("latest", "unknown", line(error))
    if not names:
        return Check("latest", "info", "no release record")
    _, _, name, kind = max(names)
    return Check("latest", "info", "%s (%s)" % (kind if kind.startswith("v") else kind.split("-")[0], name))


def collect(loaded, where, offline, run=gh_get):
    """Every check, in order; the report is made from the whole list or not at all."""
    repository = loaded["repository"]
    for name in (repository["integration_branch"], repository["release_branch"], repository["remote"]):
        if not profile.safe_branch(name):
            raise Cannot("%r is not a safe branch or remote name" % name)
    ctx = rc.Context.from_profile(loaded, Transport(run), None, lambda: datetime.now(timezone.utc))
    tip = resolve(where, ctx.integration_ref)
    resolve(where, ctx.release_ref)
    messages = unreleased(where, ctx.release_ref, ctx.integration_ref)
    bump = bump_check(messages, *release_rules(where, ctx.integration_ref))
    off = "offline: no forge call"
    ci = Check("ci", "unknown", off) if offline else ci_check(ctx, tip)
    pulls = (Check("pulls", "unknown", off) if offline
             else pulls_check(run, ctx.repo, ctx.integration_branch))
    checks = [Check("commits", "info", "%d unreleased in %s..%s" % (len(messages), ctx.release_ref,
                                                                    ctx.integration_ref)),
              bump, ci, pending_check(ctx.attempts), pulls,
              sets_check(loaded, where, ctx.attempts, ctx.integration_ref, ctx.release_ref),
              latest_check(ctx.attempts)]
    return len(messages), checks


def render(count, checks, as_json, offline):
    """(the report text, due), once every check has returned."""
    conditions = [c for c in checks if c.state != "info" and c.name != "latest"]
    reasons = ["%s: %s" % (c.name, c.detail) if c.state == "unknown" else "%s %s" % (c.name, c.detail)
               for c in conditions if c.state != "pass"]
    due = not reasons
    bump = next(c for c in checks if c.name == "bump")
    word = bump.detail if bump.state != "unknown" else "unknown"
    if as_json:
        text = json.dumps({"due": due, "bump": word, "commits": count, "offline": offline, "reasons": reasons,
                           "checks": [c._asdict() for c in checks]}, sort_keys=True)
    else:
        head = "release due: %s (%s, %d commits): %s" % ("yes" if due else "no", word, count,
                                                         "; ".join(reasons) or "every check passes")
        text = "\n".join([head] + ["%s: %s - %s" % c for c in checks])
    return text, due


def parser():
    parse = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parse.add_argument("--worktree", help="the project worktree (or bare repository); default the working directory")
    parse.add_argument("--json", action="store_true", help="print one JSON object")
    parse.add_argument("--offline", action="store_true", help="make no forge call; its checks are unknown")
    return parse


def main(argv=None, run=gh_get):
    args = parser().parse_args(argv)
    where = args.worktree or os.getcwd()
    try:
        with no_fetch():
            loaded = profile.load(where)
    except Cannot as error:
        print("release due: %s" % line(error), file=sys.stderr)
        return 2
    except (profile.Refusal, OSError) as error:
        print("release due: %s" % line(error, 400), file=sys.stderr)
        return profile.REFUSED
    try:
        count, checks = collect(loaded, where, args.offline, run)
    except (Cannot, OSError, ValueError, KeyError) as error:
        print("release due: %s" % line(error), file=sys.stderr)
        return 2
    text, due = render(count, checks, args.json, args.offline)
    print(text)
    return 10 if due else 0


if __name__ == "__main__":
    sys.exit(main())
