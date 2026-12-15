#!/usr/bin/env python3
"""factory_detect.py [--worktree DIR]: name the state of the project under the working folder (`factory software detect`).

Read-only, offline and silent about secrets: it runs local `git` queries (rev-parse, config, ls-tree, cat-file) and the
project's venv interpreter, and never fetches, pushes or writes. It reads no remote URL and no environment value except
FACTORY_SETUP (printed only as the fixed text `FACTORY_SETUP=owner-session`) and FACTORY_HOME (`profile.placed_home`). Output, one line each:

  project: STATE        the first of these that holds (each wins over the later ones):
                          not a repository             no worktree here: `git rev-parse --git-common-dir` or
                                                       `--show-toplevel` fails (a bare root, the .git folder)
                          no factory.toml              the worktree holds none
                          profile not at the reviewed ref   the remote copy of the integration branch (refs/remotes/
                                                       <remote>/<branch>, as the repository already holds it) has no
                                                       valid factory.toml, or the worktree's cannot be read
                          runtime home missing         the home fails the loader's home checks (not a folder, tracked
                                                       or not ignored: its interpreter is then never run), has no
                                                       source.toml, or its ref is not in the repository
                          venv gap                     the rules of `new-project.sh --check`, applied to the profile at
                                                       the commit source.toml names (no fetch)
                          hooks missing                a commit-msg, pre-commit or pre-push stub is not a regular file
                                                       the user can execute in the hooks folder (`core.hooksPath`,
                                                       read as git reads a path, so `~/hooks` works; else <git dir>/hooks);
                                                       git ignores a hook that is not executable
                          ready
  why: DETAIL           only when the state has one
  next: COMMAND         what to run next
  ask: yes | no (FACTORY_SETUP=owner-session)
                        `no` only when FACTORY_SETUP is exactly `owner-session`; unset or any other value is `yes`
  question: TEXT        only with `ask: yes` and a state that is neither `ready` nor `not a repository`: ask it once per
                        session, and write nothing without a yes

Exit 0 for every state, whatever the input: a FIFO, a folder or a link at factory.toml, a profile too deeply nested to
parse, a folder or a non-program at <home>/venv/bin/python each give a state, never a traceback or a hang. 2 for bad
arguments. Standard library only, beside profile.py.
"""
import argparse
import hashlib
import os
import shlex
import stat
import subprocess
import sys
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402

OVERRIDE = "FACTORY_SETUP"
OWNER_SESSION = "owner-session"
HOOKS = ("commit-msg", "pre-commit", "pre-push")
WRITE_QUESTION = "Set the factory up in this project? it writes factory.toml, uncommitted"
OTHER_QUESTION = "Set the factory up in this project? nothing is written; the commands that remain are printed"
NOT_AT_REF = "profile not at the reviewed ref"


class Found(NamedTuple):
    state: str
    next: str
    why: str = ""
    top: str = ""
    common: str = ""
    root: str = ""
    ref: str = ""


def ask():
    return os.environ.get(OVERRIDE) != OWNER_SESSION


def answer(cwd, *args):
    """The stripped stdout of a local git query, or None when it fails."""
    run = profile.git(*args, cwd=cwd)
    return run.stdout.decode().strip() if run.returncode == 0 else None


def resolve(common, ref):
    """The commit a ref names in the repository as it is (never fetched), or a Refusal."""
    commit = answer(common, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if not commit:
        raise profile.Refusal("%s is not in the repository" % ref)
    return commit


def declared_branch(toml):
    """(remote, integration branch) the worktree's factory.toml names; the file is opened without following a link."""
    fd = os.open(toml, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)  # a FIFO must not block the open
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise profile.Refusal("factory.toml is not a regular file")
        data = profile.parse(handle.read(profile.MAX_PROFILE_BYTES + 1), "factory.toml", "the worktree")
    repository = data["repository"]
    remote, branch = repository["remote"], repository["integration_branch"]
    if not (isinstance(remote, str) and profile.REMOTE.fullmatch(remote) and isinstance(branch, str)
            and profile.safe_branch(branch)):
        raise profile.Refusal("the remote or the integration branch is refused")
    return remote, branch


def profile_at(common, commit, path, root):
    return profile.validate_profile(profile.parse(profile.read_blob(common, commit, path, profile.project_name(root)),
                                                  path, commit), path, commit)


def venv_gaps(root, home, python, sha):
    """The gaps in the home's venv, in the words of new_project.venv_gaps; empty when it conforms."""
    fix = "run install.sh --project %s" % shlex.quote(root)
    interpreter = os.path.join(home, "venv", "bin", "python")
    if not (os.path.isfile(interpreter) and os.access(interpreter, os.X_OK)):
        return ["venv: %s is missing: %s" % (os.path.join(home, "venv"), fix)]
    gaps = []
    for name in python.get("imports", ()):
        probe = "import importlib, sys; importlib.import_module(sys.argv[1])"
        try:
            failed = subprocess.run([interpreter, "-I", "-c", probe, name], capture_output=True).returncode
        except OSError:  # not a program (exec format error, a bad interpreter line)
            return gaps + ["venv: %s cannot run: %s" % (interpreter, fix)]
        if failed:
            gaps.append("venv: it cannot import %s, which the profile declares: %s" % (name, fix))
    try:
        with open(os.path.join(home, "venv-installed.txt"), encoding="utf-8") as handle:
            recorded = handle.readline().strip()
    except OSError:
        recorded = ""
    if recorded != "requirements-sha256 " + sha:
        gaps.append("venv: it was installed from another version of the requirements file (stale): %s" % fix)
    return gaps


def hooks_folder(top, common):
    configured = answer(top, "config", "--type=path", "--get", "core.hooksPath")
    if not configured:
        return os.path.join(common, "hooks")
    return configured if os.path.isabs(configured) else os.path.join(top, configured)


def hook_fault(folder, hook):
    """Why git would not run this hook, or "" when it would: only a regular file the user can execute runs."""
    path = os.path.join(folder, hook)
    if not os.path.isfile(path):
        return "%s: not a file in %s" % (hook, folder)
    if not os.access(path, os.X_OK):
        return "%s: not executable in %s" % (hook, folder)
    return ""


def detect(start):
    try:
        common = profile.common_dir(start)
    except profile.Refusal:
        return Found("not a repository", "factory software project NAME   (makes a new project)")
    top = answer(start, "rev-parse", "--show-toplevel")
    if not top:
        return Found("not a repository", "run it from a worktree of the project (not the bare root or the .git folder)",
                     "inside a repository but in no worktree")
    root = profile.project_root(common)[0]
    where = dict(top=top, common=common, root=root)
    toml = os.path.join(top, "factory.toml")
    if not os.path.lexists(toml):
        return Found("no factory.toml", "factory software init --defaults FILE   (writes factory.toml, uncommitted)",
                     **where)
    try:
        remote, integration = declared_branch(toml)
        ref = "refs/remotes/%s/%s" % (remote, integration)
        profile_at(common, resolve(common, ref), profile.DEFAULT_PATH, root)
    except (profile.Refusal, OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        return Found(NOT_AT_REF, "open factory.toml as the project's own pull request; after it merges, fetch and run "
                     "`factory software init` again", " ".join(str(error).split())[:200], **where)
    where["ref"] = ref
    install = ("pipeline/install.sh --project %s --profile-ref %s   (from the live checkout, never a worktree)"
               % (shlex.quote(root), ref))
    try:
        home = profile.placed_home(top, None)[0]
        profile.check_home(home, profile.worktrees(common), root, profile.project_root(common)[1])
        source_ref, path = profile.read_source(home)
        commit = resolve(common, source_ref)
        python = profile_at(common, commit, path, root).get("python", {})
        sha = "-"
        if python.get("requirements"):
            blob = profile.read_blob(common, commit, python["requirements"], profile.project_name(root))
            sha = hashlib.sha256(blob).hexdigest()
    except profile.Refusal as error:
        return Found("runtime home missing", install, " ".join(str(error).split())[:200], **where)
    gaps = venv_gaps(root, home, python, sha)
    if gaps:
        return Found("venv gap", install, " | ".join(gaps), **where)
    folder = hooks_folder(top, common)
    faults = [hook_fault(folder, hook) for hook in HOOKS]
    faults = [fault for fault in faults if fault]
    if faults:
        return Found("hooks missing", "pipeline/install_hooks.py %s --tip %s" % (shlex.quote(top), ref),
                     "; ".join(faults), **where)
    return Found("ready", "factory software resume", **where)


def report(found):
    lines = ["project: " + found.state]
    if found.why:
        lines.append("why: " + found.why)
    lines.append("next: " + found.next)
    lines.append("ask: " + ("yes" if ask() else "no (%s=%s)" % (OVERRIDE, OWNER_SESSION)))
    if ask() and found.state not in ("ready", "not a repository"):
        lines.append("question: " + (WRITE_QUESTION if found.state == "no factory.toml" else OTHER_QUESTION))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="factory_detect.py", description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("--worktree", default=os.getcwd(), help="the working folder (default: the current one)")
    args = parser.parse_args(argv)
    print(report(detect(args.worktree)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
