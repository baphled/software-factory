#!/usr/bin/env python3
"""factory_project.py [--project SLUG] [--start DIR] [--print KEY]: the project a `factory software` verb serves.

The project is its slug, worked out from git alone and offline: the git common dir of the working folder, the `owner/name`
of `origin`, checked against `repository.slug` of the profile on the integration branch (the worktree's declared remote
and branch, else origin's HEAD, next, main). The folder name is never the identity: a plain checkout and a bare
repository with one slug are one project. `--project SLUG` or FACTORY_PROJECT names the project from any folder (the
repository is found under FACTORY_PROJECTS, default ~/Projects). The home is FACTORY_HOME, else `<root>/.factory`; the
plan folder is FACTORY_PLAN_HOME, else the profile's evidence.root. Nothing is written, fetched or created.

Refusals, checked in this order and each one line on stderr with exit 2: not a worktree, a bare repository, the home
folder, no origin, an origin with no owner/name, no factory.toml, a slug that differs. Output: `key: value` lines, or
the one value of `--print slug|root|home|plan|worktree|note`. Standard library and git only.
"""
import argparse
import os
import re
import subprocess
import sys
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
TIMEOUT = 20
KEYS = ("slug", "root", "home", "plan", "worktree")
NOTE = "note"  # --print note: `home: PATH (also OTHER)` when a second home exists for the slug, else nothing
Refusal = profile.Refusal


class NoWorktree(Refusal):
    """A repository the folder is in, but no worktree (a bare root, the .git folder)."""


class Project(NamedTuple):
    slug: str
    root: str
    layout: str
    common: str
    ref: str
    home: str
    plan: str
    worktree: str
    also: str = ""


def answer(cwd, *args):
    """The stripped stdout of a bounded local git query, or None when it fails; no git is a refusal."""
    try:
        run = profile.git(*args, cwd=cwd, timeout=TIMEOUT)
    except FileNotFoundError:
        raise Refusal("git is not available") from None
    except (subprocess.TimeoutExpired, OSError):
        raise Refusal("git did not answer in %d seconds" % TIMEOUT) from None
    return run.stdout.decode("utf-8", "replace").strip() if run.returncode == 0 else None


def hung():
    return Refusal("git did not answer in %d seconds" % TIMEOUT)


def locate(start):
    """(common dir, toplevel, project root) of the folder: the working folder must be a worktree."""
    try:
        common = profile.common_dir(start, TIMEOUT)
    except FileNotFoundError:
        raise Refusal("git is not available") from None
    except subprocess.TimeoutExpired:
        raise hung() from None
    top = answer(start, "rev-parse", "--show-toplevel")
    if not top:
        raise NoWorktree("%s is a bare repository or a .git folder, not a worktree: run it from a worktree, or pass "
                         "--project SLUG" % start)
    top = os.path.realpath(top)
    if top == os.path.realpath(os.path.expanduser("~")):
        raise Refusal("%s is the home folder, not a project: run it from a project's worktree" % top)
    return common, top, profile.project_root(common)[0]


def origin_slug(common):
    """owner/name of origin, as factory_init reads it, or a refusal; the URL is never printed."""
    import factory_init  # late: factory_init imports factory_detect, which imports this module
    url = answer(common, "config", "--get", "remote.origin.url")
    if not url:
        raise Refusal("the repository has no remote 'origin': add it, or pass --project SLUG")
    found = next(filter(None, (form.fullmatch(url) for form in factory_init.FORMS)), None)
    if not found:
        raise Refusal("the remote 'origin' names no owner/name (its URL is not printed); fix it with git remote "
                      "set-url origin")
    return "%s/%s" % found.groups()


def candidate_refs(common, top):
    """The refs that may hold the profile, in order: the worktree's declared one, origin's HEAD, next, main."""
    refs = []
    toml = os.path.join(top, "factory.toml") if top else ""
    if toml and os.path.lexists(toml):
        import factory_detect
        try:
            remote, branch = factory_detect.declared_branch(toml)
            refs.append("refs/remotes/%s/%s" % (remote, branch))
        except (Refusal, OSError, KeyError, TypeError, ValueError, RecursionError):
            pass
    return refs + ["refs/remotes/origin/HEAD", "refs/remotes/origin/next", "refs/remotes/origin/main"]


def profile_on_branch(common, top, slug):
    """(profile values, ref) from the first candidate ref that holds a factory.toml, or a refusal."""
    held = []
    for ref in candidate_refs(common, top):
        commit = answer(common, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if not commit:
            continue
        held.append(ref)
        try:
            blob = profile.read_blob(common, commit, profile.DEFAULT_PATH, slug, TIMEOUT)
        except Refusal:
            continue
        except subprocess.TimeoutExpired:
            raise hung() from None
        data = profile.parse(blob, profile.DEFAULT_PATH, ref)
        return profile.validate_profile(data, profile.DEFAULT_PATH, ref), ref
    raise Refusal("not a factory project: %s has no factory.toml on %s" % (slug, (held or ["refs/remotes/origin/next"])[0]))


def repositories(projects):
    """The common dirs of the plain and bare repositories one folder down in the projects folder."""
    found = []
    try:
        names = sorted(os.listdir(projects))
    except OSError:
        return found
    for name in names:
        path = os.path.join(projects, name)
        if os.path.isdir(os.path.join(path, ".git")):
            found.append(os.path.realpath(os.path.join(path, ".git")))
        elif name.endswith(".git") and os.path.isdir(os.path.join(path, "objects")):
            found.append(os.path.realpath(path))
    return found


def same_slug(slug, projects, skip):
    """The other repositories under the projects folder whose origin is the slug."""
    return [common for common in repositories(projects) if common != skip and origin_slug_or_none(common) == slug]


def resolve(start, override=None, projects=None):
    """The Project the folder serves, or a Refusal that is one line."""
    projects = projects or os.environ.get("FACTORY_PROJECTS") or os.path.join(os.path.expanduser("~"), "Projects")
    override = override or os.environ.get("FACTORY_PROJECT") or None
    if override is not None and not SLUG.fullmatch(override):
        raise Refusal("--project %r is not an owner/name slug" % override[:60])
    common, top = None, ""
    try:
        common, top, _ = locate(start)
    except NoWorktree:
        if override is None:
            raise
        common = profile.common_dir(start, TIMEOUT)
    except Refusal:
        if override is None:
            raise
    if override is not None and (common is None or origin_slug_or_none(common) != override):
        found = [other for other in repositories(projects) if origin_slug_or_none(other) == override]
        held = [other for other in found if os.path.isdir(os.path.join(profile.project_root(other)[0], profile.HOME_NAME))]
        common, top = min(held or found, key=lambda other: os.path.basename(other) == ".git", default=None), ""
        if common is None:
            raise Refusal("no project %s under %s" % (override, projects))
    root = profile.project_root(common)[0]
    slug = origin_slug(common)
    values, ref = profile_on_branch(common, top, slug)
    if values["repository"]["slug"] != slug:
        raise Refusal("the profile on %s names %s, the origin names %s" % (ref, values["repository"]["slug"], slug))
    given = os.environ.get("FACTORY_HOME")
    home = given or os.path.join(root, profile.HOME_NAME)
    also = "" if given else " ".join(os.path.join(profile.project_root(other)[0], profile.HOME_NAME)
                                     for other in same_slug(slug, projects, common))
    plan = os.environ.get("FACTORY_PLAN_HOME") or os.path.expanduser(values["evidence"]["root"])
    layout = "bare" if not top else "linked" if top != root else "plain"
    return Project(slug, root, layout, common, ref, home, plan, top or root, also)


def origin_slug_or_none(common):
    try:
        return origin_slug(common)
    except Refusal:
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(prog="factory_project.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--project", help="the project's owner/name slug (else FACTORY_PROJECT)")
    parser.add_argument("--start", default=os.getcwd(), help="the working folder (default: the current one)")
    parser.add_argument("--print", dest="key", choices=KEYS + (NOTE,), help="print one value only")
    args = parser.parse_args(argv)
    try:
        found = resolve(args.start, args.project)
    except Refusal as error:
        print(" ".join(str(error).split())[:300], file=sys.stderr)
        return 2
    note = "home: %s (also %s)" % (found.home, found.also) if found.also else ""
    if args.key == NOTE:
        print(note)
    elif args.key:
        print(getattr(found, args.key))
    else:
        named = args.project or os.environ.get("FACTORY_PROJECT")
        print("project: %s%s" % (found.slug, " (from --project)" if named else ""))
        for key in KEYS[1:]:
            print("%s: %s" % (key, getattr(found, key)))
        if note:
            print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
