#!/usr/bin/env python3
"""new_project.py NAME [--root DIR] [--owner OWNER] [--stack a,b] [--public|--private] [--dry-run]: make a project
the factory's way, offline (no gh, no network: the remote is a later step).

Makes `<root>/NAME.git`, a bare repository with `main` (released) and `next` (integration), one initial commit each,
and a worktree of each inside it (`NAME.git/main`, `NAME.git/next`). The core files of `templates/project/` go into
`next` with {name}, {owner} and {slug} filled and are committed there; `factory.toml` is `profile.py template` made
out for the project. A stack (`--stack`) must have `templates/stacks/<id>/pack.toml`; packs come in a later step, so
none is applied yet. `--public` and `--private` are read for that later step. `--root` defaults to ~/Projects and
`--owner` to the user name. Never overwrites: an existing target is refused (exit 1, nothing written), and a failure
part way removes only what this run made. Exit 2: bad arguments, an unknown stack, or values whose factory.toml `profile.py check` refuses (nothing is made).
"""
import argparse
import getpass
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
TOOL = os.path.dirname(HERE)
TEMPLATES = os.path.join(TOOL, "templates", "project")
# A template that is stored under a name a repository would otherwise treat as its own: stored name, made name.
RENAMED = {"gitignore": ".gitignore", "editorconfig": ".editorconfig"}
NAME = re.compile(r"[a-z][a-z0-9-]*")  # a letter first: the profile makes variable names of it
OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")  # what the profile takes as a slug's owner
STACK = re.compile(r"[a-z0-9][a-z0-9-]*")
IDENTITY = {"GIT_AUTHOR_NAME": "software-factory", "GIT_AUTHOR_EMAIL": "factory@localhost",
            "GIT_COMMITTER_NAME": "software-factory", "GIT_COMMITTER_EMAIL": "factory@localhost"}


def git(*args, cwd=None, env=None, stdin=None):
    """Run git and return its stdout; a failure raises."""
    return subprocess.run(["git", *args], cwd=cwd, env=env, input=stdin, capture_output=True, text=True,
                          check=True).stdout.strip()


def fill(text, values):
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def factory_toml(values, bare):
    """The blank profile with the project's name, slug, branches and release worktree in place of the blank's."""
    blank = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "template"], capture_output=True,
                           text=True, check=True).stdout
    out = []
    for line in blank.splitlines():
        if not line.startswith("#"):
            code, sep, comment = line.partition(" #")
            code = code.replace("example/blank", values["slug"]).replace("blank", values["name"])
            code = code.replace("BLANK", values["name"].upper().replace("-", "_")).replace("Blank", values["name"].title())
            code = code.replace("TRUNK", "NEXT").replace("trunk", "next").replace('"stable"', '"main"')
            code = re.sub(r'^(release_worktree = ).*$', lambda m: m.group(1) + '"%s"' % os.path.join(bare, "main"), code)
            line = code + sep + comment
        out.append(line)
    return "\n".join(out) + "\n"


def profile_refusal(text):
    """What `profile.py check` says against this profile text, or nothing when it accepts it."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "factory.toml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        run = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "check", "--file", path],
                             capture_output=True, text=True)
    return "" if run.returncode == 0 else (run.stderr.strip() or "exit %d" % run.returncode).replace(path, "factory.toml")


def core_files(values, bare):
    """File name -> text of the core set: the template tree filled in, and the profile."""
    files = {}
    for stored in sorted(os.listdir(TEMPLATES)):
        with open(os.path.join(TEMPLATES, stored), encoding="utf-8") as handle:
            files[RENAMED.get(stored, stored)] = fill(handle.read(), values)
    files["factory.toml"] = factory_toml(values, bare)
    return files


def build(bare, files):
    git("init", "--bare", "-q", "-b", "main", bare)
    env = dict(os.environ)
    try:
        git("var", "GIT_COMMITTER_IDENT", cwd=bare)
    except subprocess.CalledProcessError:
        env.update(IDENTITY)
    tree = git("mktree", cwd=bare, stdin="")
    first = git("commit-tree", tree, "-m", "chore: initial commit", cwd=bare, env=env)
    for branch in ("main", "next"):
        git("update-ref", "refs/heads/" + branch, first, cwd=bare)
    for branch in ("main", "next"):
        git("worktree", "add", "-q", os.path.join(bare, branch), branch, cwd=bare)
    wt = os.path.join(bare, "next")
    for name, text in files.items():
        with open(os.path.join(wt, name), "x", encoding="utf-8") as handle:
            handle.write(text)
    git("add", "--", *files, cwd=wt)
    git("commit", "-q", "--no-verify", "-m", "chore: scaffold the project", cwd=wt, env=env)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="new-project.sh", allow_abbrev=False, description=__doc__.splitlines()[0])
    parser.add_argument("name", metavar="NAME", help="lower-case letters, digits and hyphens")
    parser.add_argument("--root", default="~/Projects", help="the folder that holds NAME.git")
    parser.add_argument("--owner", default=None, help="the forge account and the licence holder")
    parser.add_argument("--stack", default="", help="comma-separated stack packs")
    visibility = parser.add_mutually_exclusive_group()
    visibility.add_argument("--public", action="store_true")
    visibility.add_argument("--private", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="print what would be made and make nothing")
    args = parser.parse_args(argv)
    owner = args.owner or getpass.getuser()
    if not NAME.fullmatch(args.name):
        parser.error("NAME must be lower-case letters, digits and hyphens, starting with a letter")
    if not OWNER.fullmatch(owner):
        parser.error("OWNER must be letters, digits and hyphens, not starting or ending with a hyphen")
    for stack in filter(None, args.stack.split(",")):
        if not STACK.fullmatch(stack) or not os.path.isfile(os.path.join(TOOL, "templates", "stacks", stack, "pack.toml")):
            parser.error("unknown stack %s (no templates/stacks/%s/pack.toml)" % (stack, stack))
    bare = os.path.join(os.path.abspath(os.path.expanduser(args.root)), args.name + ".git")
    if re.search(r'["\\\x00-\x1f]', bare):
        parser.error("--root must hold no quote, backslash or control character: it is written into factory.toml")
    values = {"name": args.name, "owner": owner, "slug": owner + "/" + args.name}
    if os.path.lexists(bare):
        print("new-project: %s exists; nothing written" % bare, file=sys.stderr)
        return 1
    files = core_files(values, bare)
    refused = profile_refusal(files["factory.toml"])
    if refused:  # the profile is the judge of its own values: a rule copied here can fall behind it
        parser.error("the factory.toml these values give is refused by the profile: " + refused)
    if args.dry_run:
        print("would make %s with worktrees main and next; files in next: %s" % (bare, ", ".join(files)))
        return 0
    try:
        os.makedirs(os.path.dirname(bare), exist_ok=True)
        build(bare, files)
    except (OSError, subprocess.CalledProcessError) as error:
        shutil.rmtree(bare, ignore_errors=True)  # only what this run made: the target did not exist
        print("new-project: failed (%s); nothing is left at %s" % (getattr(error, "stderr", None) or error, bare), file=sys.stderr)
        return 1
    print("made %s (main, next); worktrees %s and %s" % (bare, os.path.join(bare, "main"), os.path.join(bare, "next")))
    print("next: work in a worktree off next: git -C %s worktree add -b feat/<slug> wt-<slug> next" % shlex.quote(bare))
    return 0


if __name__ == "__main__":
    sys.exit(main())
