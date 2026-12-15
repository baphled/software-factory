#!/usr/bin/env python3
"""factory_init.py [--defaults FILE] [--worktree DIR]: set a project up, locally (`factory software init`).

Writes one file, `factory.toml`, into the worktree, uncommitted: the text of --defaults FILE (a reviewed profile, which
must pass `profile.py check --file`) with only the values git shows replaced: `name` and `repository.slug` from the
remote `origin` (a URL whose path is exactly OWNER/NAME: `git@host:`, `ssh://[user@]host[:port]/` or
`http(s)://[user@]host[:port]/`; any other URL is refused, never guessed), and the two branches (`next` and `main` when the repository has both, else its default branch,
`refs/remotes/origin/HEAD`, for each). Every other value is FILE's, listed under "defaults, nothing guessed". The file
is written beside its place and linked in (then the temporary name is unlinked), so an existing file, or a symlink, is
never replaced and a failure leaves nothing. Before it is linked in, the parsed text must equal FILE's in every leaf
but the four git values; its line endings are FILE's and its mode is 0666 less the umask. Never commits, fetches or pushes; never runs install.sh (it refuses a linked worktree) or install_hooks.py.

Called again once the profile is at the reviewed ref, it writes nothing and prints what remains: `install.sh --project
DIR --profile-ref REF` for the live checkout, then `install_hooks.py WORKTREE --tip REF`; at `ready` it says so.

Exit 0: written, or nothing to write. Exit 1, one line on stderr, nothing written: no --defaults, an invalid FILE, not a
repository, no remote `origin` naming owner/name, no default branch, values the schema refuses, an existing or linked
factory.toml whose profile is not at the reviewed ref. Exit 2: bad arguments. Standard library only.
"""
import argparse
import json
import os
import re
import shlex
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import factory_detect  # noqa: E402
import profile  # noqa: E402

OWNER_NAME = r"([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9][A-Za-z0-9._-]*?)(?:\.git)?"
HOST = r"[A-Za-z0-9][A-Za-z0-9.-]*"
USER = r"[^@/\s]+@"
# the three forms whose path is exactly OWNER/NAME; matched whole, so a subgroup, file:// or a local path is no match
FORMS = (re.compile(r"(?:%s)?%s:%s" % (USER, HOST, OWNER_NAME)),
         re.compile(r"ssh://(?:%s)?%s(?::[0-9]+)?/%s" % (USER, HOST, OWNER_NAME)),
         re.compile(r"https?://(?:%s)?%s(?::[0-9]+)?/%s" % (USER, HOST, OWNER_NAME)))
SHOWN = 100
NOTE = "defaults, nothing guessed: every other value is copied from %s; review them before the profile goes in"


class Refused(Exception):
    """Nothing is written: the message names why."""


def read_defaults(path):
    try:
        with open(path, "rb") as handle:
            blob = handle.read(profile.MAX_PROFILE_BYTES + 1)
        if len(blob) > profile.MAX_PROFILE_BYTES:
            raise Refused("--defaults %s is over the %d byte bound" % (path, profile.MAX_PROFILE_BYTES))
        data = profile.parse(blob, path, path)
        profile.validate_profile(data, path, path)
    except OSError as error:
        raise Refused("--defaults %s is unreadable: %s" % (path, error.strerror or error)) from None
    except profile.Refusal as error:
        raise Refused("--defaults %s fails profile.py check --file: %s" % (path, " ".join(str(error).split()))) from None
    return blob.decode("utf-8"), data


def exists(top, ref):
    return profile.git("show-ref", "--verify", "--quiet", ref, cwd=top).returncode == 0


def from_git(top):
    """(slug, name, integration branch, release branch) as git shows them, or Refused. The URL is never printed."""
    url = factory_detect.answer(top, "remote", "get-url", "origin")
    if not url:
        raise Refused("the repository has no remote 'origin': add it, then run init again")
    found = next(filter(None, (form.fullmatch(url) for form in FORMS)), None)
    if not found:
        raise Refused("the remote 'origin' names no owner/name (its URL is not printed); fix it with git remote set-url origin")
    owner, name = found.groups()
    both = all(exists(top, "refs/remotes/origin/" + word) or exists(top, "refs/heads/" + word)
               for word in ("next", "main"))
    if both:
        return "%s/%s" % (owner, name), name, "next", "main"
    default = factory_detect.answer(top, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if not default or "/" not in default:
        raise Refused("the repository has not both next and main, and no default branch (refs/remotes/origin/HEAD): "
                      "run `git remote set-head origin -a`, then init again")
    branch = default.split("/", 1)[1]
    return "%s/%s" % (owner, name), name, branch, branch


def fill(text, values):
    """The text with each (section, key) -> value replaced once, comments kept; Refused when a key is not found once."""
    section, seen, out = "", set(), []
    for line in text.splitlines(keepends=True):
        header = re.match(r"\s*\[([^\]]+)\]", line)
        if header:
            section = header.group(1).strip()
        for (where, key), value in values.items():
            match = re.match(r"(%s\s*=\s*)\"[^\"\n]*\"" % re.escape(key), line)
            if match and section == where and (where, key) not in seen:
                line = match.group(1) + json.dumps(value) + line[match.end():]
                seen.add((where, key))
        out.append(line)
    if seen != set(values):
        raise Refused("--defaults has no %s to fill" % ", ".join(sorted(".".join(k).strip(".") for k in set(values) - seen)))
    return "".join(out)


def leaves(data, prefix=""):
    for key, value in data.items():
        if isinstance(value, dict) and value:
            yield from leaves(value, prefix + key + ".")
        else:
            yield prefix + key, value


def refuse_unless_only_git_values_differ(filled, data, values):
    """Refused unless the parsed text equals FILE's data in every leaf but the git values, which it holds exactly."""
    try:
        written = dict(leaves(profile.parse(filled.encode(), "factory.toml", "the new profile")))
    except profile.Refusal as error:
        raise Refused("values from git are refused by the schema: %s" % " ".join(str(error).split())) from None
    expected = dict(leaves(data))
    expected.update({".".join(part for part in key if part): value for key, value in values.items()})
    differs = sorted(key for key in set(written) | set(expected) if written.get(key, expected) != expected.get(key, written))
    if differs:
        raise Refused("the filled profile differs from --defaults in %s, not only in the values from git: nothing "
                      "written" % ", ".join(differs))


def write(top, defaults):
    if not defaults:
        raise Refused("init needs --defaults FILE, a reviewed profile whose values are copied: nothing is guessed")
    text, data = read_defaults(defaults)
    slug, name, integration, release = from_git(top)
    values = {("", "name"): name, ("repository", "slug"): slug, ("repository", "integration_branch"): integration,
              ("repository", "release_branch"): release}
    filled = fill(text, values)
    try:
        profile.validate_profile(profile.parse(filled.encode(), "factory.toml", "the new profile"), "factory.toml",
                                 "the new profile")
    except profile.Refusal as error:
        raise Refused("values from git are refused by the schema: %s" % " ".join(str(error).split())) from None
    refuse_unless_only_git_values_differ(filled, data, values)
    target = os.path.join(top, "factory.toml")
    try:
        fd, temporary = tempfile.mkstemp(dir=top, prefix=".factory.toml.")
    except OSError as error:
        raise Refused("cannot write factory.toml: %s" % (error.strerror or error)) from None
    try:
        mask = os.umask(0)
        os.umask(mask)
        os.fchmod(fd, 0o666 & ~mask)  # mkstemp makes it 0600
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(filled)
        os.link(temporary, target)  # never replaces: an existing file or link is an error
    except FileExistsError:
        raise Refused("factory.toml appeared meanwhile: not replaced") from None
    except OSError as error:
        raise Refused("cannot write factory.toml: %s" % (error.strerror or error)) from None
    finally:
        os.unlink(temporary)
    print("wrote %s (uncommitted; init never commits)" % target)
    print("from git: name = %s, repository.slug = %s, integration_branch = %s, release_branch = %s"
          % (json.dumps(name), json.dumps(slug), json.dumps(integration), json.dumps(release)))
    print(NOTE % defaults)
    fixed = {"name", "repository.slug", "repository.integration_branch", "repository.release_branch"}
    for key, value in leaves(data):
        if key not in fixed:
            shown = json.dumps(value, ensure_ascii=False)
            print("  %s = %s" % (key, shown if len(shown) <= SHOWN else shown[:SHOWN - 3] + "..."))
    print("next: commit factory.toml through the project's own review (a pull request); after it merges, fetch and "
          "run `factory software init` again")


def remaining(found):
    print("project: " + found.state)
    if found.state == "ready":
        print("nothing to do: the factory is set up here")
        return
    print("nothing written. What remains, in order (init runs none of it):")
    print("  1. %s" % ("pipeline/install.sh --project %s --profile-ref %s   (live checkout only)"
                       % (shlex.quote(found.root), found.ref)))
    print("  2. pipeline/install_hooks.py %s --tip %s" % (shlex.quote(found.top), found.ref))
    if found.why:
        print("why: " + found.why)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="factory_init.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--defaults", help="a reviewed profile (an existing project's factory.toml) whose values are copied")
    parser.add_argument("--worktree", default=os.getcwd(), help="the working folder (default: the current one)")
    args = parser.parse_args(argv)
    try:
        found = factory_detect.detect(args.worktree)
        if found.state == "not a repository":
            raise Refused("%s is %s: nothing written" % (args.worktree, found.why or "not in a git repository"))
        target = os.path.join(found.top, "factory.toml")
        if os.path.islink(target):
            raise Refused("factory.toml is a symlink: not replaced, nothing written")
        if found.state == "no factory.toml":
            write(found.top, args.defaults)
        elif found.state == factory_detect.NOT_AT_REF:
            raise Refused("factory.toml exists and is not replaced; its profile is not at the reviewed ref: merge it "
                          "through the project's own review, fetch, then run init again")
        else:
            remaining(found)
    except Refused as refusal:
        print("factory_init: %s" % refusal, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
