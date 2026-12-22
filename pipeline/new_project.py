#!/usr/bin/env python3
"""new_project.py NAME --evidence-root DIR [--evidence-tree NAME] [--root DIR] [--owner OWNER] [--stack a,b] [--origin URL]
[--public|--private] [--dry-run]: make a project the factory's way. Offline unless --origin names a remote (no gh, ever).
new_project.py --check DIR: list what an existing project lacks, one gap per line, and edit nothing. Exit 0 when there
is none, 1 when there is. So far it knows one conformance rule, the home's virtualenv: a home or profile that cannot be
read, a missing `<home>/venv`, a declared module the venv cannot import, and a venv installed from another version of
the profile's requirements file (the record `<home>/venv-installed.txt` names its sha256) are each a gap.

Makes `<root>/NAME.git`, a bare repository with `main` (released) and `next` (integration), one initial commit each,
and a worktree of each inside it (`NAME.git/main`, `NAME.git/next`). The core files of `templates/project/` go into
`next` with {name}, {owner} and {slug} filled and are committed there; `factory.toml` is `profile.py template` made
out for the project. A stack (`--stack`) must have `templates/stacks/<id>/pack.toml`; packs come in a later step, so
none is applied yet. `--public` and `--private` are read for that later step. `--root` defaults to ~/Projects and
`--owner` to the user name. `--evidence-root DIR` (no default: nothing assumes a store) is the existing folder outside the repository that holds the
project's records; the tree `DIR/<tree>/` (`--evidence-tree`, default NAME) is made there by evidence_tree.py after the
scaffold commit and before any push, and the profile names both, with `docs/adr` and the `adr` and `evidence-tree` gates.
Without it nothing is made (exit 2, one line). A refused tree (a link out of it) removes the repository, not the folders
made. Never overwrites: an existing target is refused (exit 1, nothing written), and a failure
part way removes only what this run made. Exit 2: bad arguments, an unknown stack, or values whose factory.toml `profile.py check` refuses (nothing is made).

`--origin URL` (a path or URL of an empty repository, or one without `main` and `next`) goes on after the scaffold
commit: remote `origin` = URL, `main` and `next` pushed (one atomic push, never forced) with upstreams set, a fetch so
refs/remotes/origin/next exists. The existing scripts do their own work as subprocesses: `install.sh --project <bare>
--profile-ref refs/remotes/origin/next` makes the runtime home (before the push: it needs no ref, so its refusal leaves
the origin untouched) and `install_hooks.py <next worktree> --tip refs/remotes/origin/next` the hooks (last: the
pre-push hook it writes fetches origin's next, which exists only after the push). The generated entry files then say to fetch and start from origin/next. Refused
before anything is made: a URL that is empty, starts with `-` or holds a quote, backslash or control character (exit 2); a
root whose home `profile.py` refuses, e.g. one with whitespace or `:` (exit 2); an origin that cannot be reached or
already has `main` or `next` (exit 1). A failure after that removes the local repository (exit 1); if the push had
happened, the message names the command that removes those two branches from the origin: this script never does.
Without `--origin`, the closing output lists the commands to run once a remote exists. `install.sh` refuses to run from
a linked worktree (set PIPELINE_DIR for a test run).
"""
import argparse
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import evidence_tree  # noqa: E402  (beside this file's real path)
import profile  # noqa: E402  (the factory's loader, not the standard library's)

TOOL = os.path.dirname(HERE)
TEMPLATES = os.path.join(TOOL, "templates", "project")
# A template that is stored under a name a repository would otherwise treat as its own: stored name, made name.
RENAMED = {"gitignore": ".gitignore", "editorconfig": ".editorconfig"}
NAME = re.compile(r"[a-z][a-z0-9-]*")  # a letter first: the profile makes variable names of it
OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")  # what the profile takes as a slug's owner
STACK = re.compile(r"[a-z0-9][a-z0-9-]*")
INSTALL = os.path.join(HERE, "install.sh")
INSTALL_HOOKS = os.path.join(HERE, "install_hooks.py")
TIP = "refs/remotes/origin/next"
BAD_PATH = re.compile(r'["\\\x00-\x1f\x7f]')  # written into factory.toml between quotes
TREE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
NO_STORE = ("new-project: name the evidence store with --evidence-root DIR: the folder outside the repository that holds "
            "the project's records (any shared or synced folder)")
ADR_LOG = """# Decision log

This log lists the decisions of this project: one line for each ADR, with its title and its status.

<!-- toc -->

<!-- tocstop -->

To record a decision, copy [template.md](template.md) to `NNNN-title.md` with the next number, and add its line to
the list. An accepted decision is never edited. A later ADR supersedes it.
"""
BAD_URL = re.compile(r'["\'\\\x00-\x1f\x7f]')  # becomes an argument only, but is echoed back: keep it plain
NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0"}
IDENTITY = {"GIT_AUTHOR_NAME": "software-factory", "GIT_AUTHOR_EMAIL": "factory@localhost",
            "GIT_COMMITTER_NAME": "software-factory", "GIT_COMMITTER_EMAIL": "factory@localhost"}


def git(*args, cwd=None, env=None, stdin=None):
    """Run git and return its stdout; a failure raises."""
    return subprocess.run(["git", *args], cwd=cwd, env=env, input=stdin, capture_output=True, text=True,
                          check=True).stdout.strip()


def home_refusal(bare):
    """What `profile.py home` says about the home this project would have, or nothing when it accepts the path."""
    run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "profile.py"), "home", "--home",
                          os.path.join(bare, ".factory")], capture_output=True, text=True)
    return "" if run.returncode == 0 else (run.stderr.strip() or "exit %d" % run.returncode)


def origin_refusal(url):
    """Why the origin cannot take main and next, or nothing: asked of git itself (read only)."""
    try:
        run = subprocess.run(["git", "ls-remote", "--heads", "--", url, "refs/heads/main", "refs/heads/next"],
                             capture_output=True, text=True, timeout=120, env=dict(os.environ, **NO_PROMPT))
    except subprocess.TimeoutExpired:
        return "origin %s did not answer in 120 s" % url
    if run.returncode:
        return "cannot reach origin %s: %s" % (url, run.stderr.strip())
    if run.stdout.strip():
        return "origin %s already has %s; it is never touched" % (
            url, " and ".join(sorted(line.split("refs/heads/")[1] for line in run.stdout.splitlines())))
    return ""


def python_declaration(project):
    """(the `key=value` lines of `profile.py python --worktree PROJECT`, the home) or a refusal text as (None, text)."""
    run = subprocess.run([sys.executable, "-I", os.path.join(HERE, "profile.py"), "python", "--worktree", project],
                         capture_output=True, text=True)
    if run.returncode:
        return None, (run.stderr.strip().splitlines() or ["exit %d" % run.returncode])[0]
    home = subprocess.run([sys.executable, "-I", os.path.join(HERE, "profile.py"), "home", "--worktree", project],
                          capture_output=True, text=True, check=True).stdout.strip()
    return run.stdout, home


def venv_gaps(project):
    """The gaps in a project's virtualenv, one text each; empty when it conforms."""
    declaration, home = python_declaration(project)
    if declaration is None:
        return ["venv: the project's profile cannot be read, so its venv cannot be checked (%s)" % home]
    fields = dict(line.partition("=")[::2] for line in declaration.splitlines())
    imports = [line[len("import="):] for line in declaration.splitlines() if line.startswith("import=")]
    fix = "run install.sh --project %s" % shlex.quote(project)
    python = os.path.join(home, "venv", "bin", "python")
    if not os.access(python, os.X_OK):
        return ["venv: %s is missing: %s" % (os.path.join(home, "venv"), fix)]
    gaps = []
    for name in imports:
        if subprocess.run([python, "-I", "-c", "import importlib, sys; importlib.import_module(sys.argv[1])", name],
                          capture_output=True).returncode:
            gaps.append("venv: it cannot import %s, which the profile declares: %s" % (name, fix))
    try:
        with open(os.path.join(home, "venv-installed.txt"), encoding="utf-8") as handle:
            recorded = handle.readline().strip()
    except OSError:
        recorded = ""
    if recorded != "requirements-sha256 " + fields.get("sha256", "-"):
        gaps.append("venv: it was installed from another version of the requirements file (stale): %s" % fix)
    return gaps


def check(project):
    """--check: print each gap and return 1, or print that there is none and return 0. Edits nothing."""
    project = os.path.abspath(os.path.expanduser(project))
    gaps = venv_gaps(project)
    for gap in gaps:
        print("gap: " + gap)
    if not gaps:
        print("no gaps: %s conforms" % project)
    return 1 if gaps else 0


def fill(text, values):
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text


def evidence_lines(values):
    """(table, key) -> the value text a new project's profile gives, in place of the blank's."""
    tree = values["tree"]
    quoted = lambda *words: "[%s]" % ", ".join('"/%s/%s"' % (tree, word) for word in words)  # noqa: E731
    return {("evidence", "root"): '"%s"' % values["root"], ("evidence", "tree"): '"%s"' % tree,
            ("evidence", "ref_prefix"): '"local:/%s"' % tree,
            ("evidence", "ref_pattern"): "'local:/%s/.*\\.json$'" % re.escape(tree),
            ("evidence", "repair_hint"): '"repair the pack under local:/%s/Dev/CHANGE-LEDGER.md"' % tree,
            ("evidence", "research"): '"Knowledge/Research"', ("evidence", "notes"): '"Knowledge/Notes"',
            ("evidence", "reports"): '"Reports"', ("evidence", "read_roots"): quoted("Metadata", "Knowledge/Plans"),
            ("adr", "dir"): '"docs/adr"'}


def gate_blocks():
    """The two project gates of the profile, as TOML: the ADR freeze (blocking) and the tree report (not blocking)."""
    tree = ["python3", "-I", "$FACTORY_PIPELINE/evidence_tree.py", "--check", "--worktree", ".", "--base",
            "$FACTORY_BASE_SHA"]
    return "".join('\n[[gates]]\nname = "%s"\nargv = %s\nphase = "pre-push"\nblocking = %s\n' % (
        name, json.dumps(list(argv)), "true" if blocking else "false")
        for name, argv, blocking in (("adr", profile.ADR_GATE_INSTALLED["argv"], True), ("evidence-tree", tree, False)))


def factory_toml(values, bare):
    """The blank profile with the project's name, slug, branches, release worktree and evidence tree in place of the
    blank's, and its two gates."""
    blank = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "template"], capture_output=True,
                           text=True, check=True).stdout
    own = evidence_lines(values)
    out, table = [], ""
    for line in blank.splitlines():
        if line.startswith("["):
            table = line[1:line.index("]")]
        if line.startswith("gates = []"):
            continue
        if not line.startswith("#"):
            code, sep, comment = line.partition(" #")
            code = code.replace("example/blank", values["slug"]).replace("blank", values["name"])
            code = code.replace("BLANK", values["name"].upper().replace("-", "_")).replace("Blank", values["name"].title())
            code = code.replace("TRUNK", "NEXT").replace("trunk", "next").replace('"stable"', '"main"')
            code = re.sub(r'^(release_worktree = ).*$', lambda m: m.group(1) + '"%s"' % os.path.join(bare, "main"), code)
            key = code.partition(" = ")[0]
            if (table, key) in own:
                code = "%s = %s" % (key, own[(table, key)])
            line = code + sep + comment
        out.append(line)
    return "\n".join(out) + "\n" + gate_blocks()


def profile_refusal(text):
    """What `profile.py check` says against this profile text, or nothing when it accepts it."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "factory.toml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        run = subprocess.run([sys.executable, os.path.join(HERE, "profile.py"), "check", "--file", path],
                             capture_output=True, text=True)
    return "" if run.returncode == 0 else (run.stderr.strip() or "exit %d" % run.returncode).replace(path, "factory.toml")


def profile_values(text):
    """The validated values of the profile text (`~` expanded), as evidence_tree.py takes them."""
    return profile.validate_profile(profile.parse(text.encode(), "factory.toml", "new project"), "factory.toml",
                                    "new project")


def core_files(values, bare):
    """File name -> text of the core set: the template tree filled in, and the profile."""
    files = {}
    for stored in sorted(os.listdir(TEMPLATES)):
        with open(os.path.join(TEMPLATES, stored), encoding="utf-8") as handle:
            files[RENAMED.get(stored, stored)] = fill(handle.read(), values)
    files["factory.toml"] = factory_toml(values, bare)
    files["docs/adr/README.md"] = ADR_LOG
    with open(os.path.join(TOOL, "docs", "adr", "template.md"), encoding="utf-8") as handle:
        files["docs/adr/template.md"] = handle.read()
    return files


def run_script(*argv):
    subprocess.run(argv, capture_output=True, text=True, check=True)


def publish(bare, url, done):
    """Add the origin, make the home with install.sh (it needs no remote ref, so a refusal leaves the origin
    untouched), push main and next (one atomic push, upstreams set), fetch, and install the hooks last: the pre-push
    hook fetches the tip's branch, which the origin has only after the push. `done` gets "pushed" once it holds them."""
    env = dict(os.environ, **NO_PROMPT)
    git("remote", "add", "origin", url, cwd=bare)
    run_script("bash", INSTALL, "--project", bare, "--profile-ref", TIP)
    git("push", "-q", "--atomic", "-u", "origin", "main", "next", cwd=bare, env=env)
    done.append("pushed")
    git("fetch", "-q", "origin", cwd=bare, env=env)
    run_script(sys.executable, INSTALL_HOOKS, os.path.join(bare, "next"), "--tip", TIP)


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
        os.makedirs(os.path.dirname(os.path.join(wt, name)), exist_ok=True)
        with open(os.path.join(wt, name), "x", encoding="utf-8") as handle:
            handle.write(text)
    git("add", "--", *files, cwd=wt)
    git("commit", "-q", "--no-verify", "-m", "chore: scaffold the project", cwd=wt, env=env)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="new-project.sh", allow_abbrev=False, description=__doc__.splitlines()[0])
    parser.add_argument("name", metavar="NAME", nargs="?", help="lower-case letters, digits and hyphens")
    parser.add_argument("--check", metavar="DIR", default=None, help="list what the project at DIR lacks; edit nothing")
    parser.add_argument("--root", default="~/Projects", help="the folder that holds NAME.git")
    parser.add_argument("--evidence-root", default=None, metavar="DIR", help="the existing folder that holds the "
                        "project's records, outside the repository (no default)")
    parser.add_argument("--evidence-tree", default=None, metavar="NAME", help="the project's folder under it (NAME)")
    parser.add_argument("--owner", default=None, help="the forge account and the licence holder")
    parser.add_argument("--origin", default=None, metavar="URL", help="push main and next here; make the home and hooks")
    parser.add_argument("--stack", default="", help="comma-separated stack packs")
    visibility = parser.add_mutually_exclusive_group()
    visibility.add_argument("--public", action="store_true")
    visibility.add_argument("--private", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="print what would be made and make nothing")
    args = parser.parse_args(argv)
    if args.check is not None:
        if args.name is not None:
            parser.error("--check takes a directory and no NAME")
        return check(args.check)
    if args.name is None:
        parser.error("NAME is required (or --check DIR)")
    if args.evidence_root is None:  # printed by hand: parser.error would put a usage line first
        print(NO_STORE, file=sys.stderr)
        return 2
    owner = args.owner or getpass.getuser()
    tree = args.evidence_tree if args.evidence_tree is not None else args.name
    if not TREE.fullmatch(tree):
        parser.error("--evidence-tree must be letters, digits and hyphens, starting with a letter or digit")
    typed = args.evidence_root
    if not typed.strip("/"):
        parser.error("--evidence-root must name a folder: an empty value or / alone is refused")
    if BAD_URL.search(typed):
        parser.error("--evidence-root must hold no quote, backslash or control character: it is written into factory.toml")
    typed = typed.rstrip("/")
    store = os.path.abspath(os.path.expanduser(typed))
    if not os.path.isdir(store):
        parser.error("--evidence-root %s is not an existing folder (it is never made here)" % shlex.quote(store))
    if not NAME.fullmatch(args.name):
        parser.error("NAME must be lower-case letters, digits and hyphens, starting with a letter")
    if not OWNER.fullmatch(owner):
        parser.error("OWNER must be letters, digits and hyphens, not starting or ending with a hyphen")
    for stack in filter(None, args.stack.split(",")):
        if not STACK.fullmatch(stack) or not os.path.isfile(os.path.join(TOOL, "templates", "stacks", stack, "pack.toml")):
            parser.error("unknown stack %s (no templates/stacks/%s/pack.toml)" % (stack, stack))
    bare = os.path.join(os.path.abspath(os.path.expanduser(args.root)), args.name + ".git")
    if BAD_PATH.search(bare):
        parser.error("--root must hold no quote, backslash or control character: it is written into factory.toml")
    if args.origin is not None and (not args.origin or args.origin.startswith("-") or BAD_URL.search(args.origin)):
        parser.error("--origin must be a path or URL that does not start with '-' and holds no quote, backslash or "
                     "control character")
    if args.origin is not None:
        if os.path.exists(os.path.expanduser(args.origin)):  # a local path: git would read it from the bare directory
            args.origin = os.path.abspath(os.path.expanduser(args.origin))
        refused = home_refusal(bare)  # the profile judges its own home path (whitespace, ':'): ask it, do not copy it
        if refused:
            parser.error("--origin needs a root whose home path the profile accepts: " + refused)
    values = {"name": args.name, "owner": owner, "slug": owner + "/" + args.name,
              "base": "origin/next" if args.origin else "next",
              "fetch": "git -C <bare> fetch origin && " if args.origin else "", "tree": tree,
              "root": typed if typed == "~" or typed.startswith("~/") else store}
    if os.path.lexists(bare):
        print("new-project: %s exists; nothing written" % bare, file=sys.stderr)
        return 1
    files = core_files(values, bare)
    refused = profile_refusal(files["factory.toml"])
    if refused:  # the profile is the judge of its own values: a rule copied here can fall behind it
        parser.error("the factory.toml these values give is refused by the profile: " + refused)
    if args.dry_run:
        print("would make %s with worktrees main and next; files in next: %s" % (bare, ", ".join(files)))
        try:
            made = evidence_tree.missing(profile_values(files["factory.toml"]))
        except OSError as error:
            print("new-project: the evidence tree would be refused: %s" % error, file=sys.stderr)
            return 1
        print("and in the evidence store: %s" % (", ".join(made) or "nothing (the tree is complete)"))
        if args.origin:
            print("then push main and next to %s, make the home and install the hooks" % shlex.quote(args.origin))
        return 0
    if args.origin:
        refused = origin_refusal(args.origin)
        if refused:
            print("new-project: %s; nothing written" % refused, file=sys.stderr)
            return 1
    done = []
    try:
        os.makedirs(os.path.dirname(bare), exist_ok=True)
        build(bare, files)
        evidence_tree.make(profile_values(files["factory.toml"]))  # after the scaffold commit, before any push
        if args.origin:
            publish(bare, args.origin, done)
    except (OSError, subprocess.SubprocessError) as error:
        shutil.rmtree(bare, ignore_errors=True)  # only what this run made: the target did not exist
        print("new-project: failed (%s); nothing is left at %s" % (getattr(error, "stderr", None) or error, bare), file=sys.stderr)
        if done:
            print("new-project: main and next were already pushed to %s; this script never force-pushes or deletes "
                  "there: if you do not want them, run: git push %s --delete main next"
                  % (shlex.quote(args.origin), shlex.quote(args.origin)), file=sys.stderr)
        return 1
    print("made %s (main, next); worktrees %s and %s" % (bare, os.path.join(bare, "main"), os.path.join(bare, "next")))
    if args.origin:
        print("home %s and the hooks are in place; origin %s has main and next" % (
            os.path.join(bare, ".factory"), shlex.quote(args.origin)))
        print("next: work in a worktree off origin/next: git -C %s fetch origin && git -C %s worktree add -b "
              "<type>/<slug> wt-<slug> origin/next" % (shlex.quote(bare), shlex.quote(bare)))
        return 0
    print("next: work in a worktree off next: git -C %s worktree add -b <type>/<slug> wt-<slug> next" % shlex.quote(bare))
    print("once a remote exists, run (install.sh from the live checkout), then say so in AGENTS.md and CONTRIBUTING.md "
          "(fetch, then origin/next):")
    print("  git -C %s remote add origin <URL> && git -C %s push --atomic -u origin main next && git -C %s fetch origin"
          % ((shlex.quote(bare),) * 3))
    print("  bash %s --project %s --profile-ref %s" % (shlex.quote(INSTALL), shlex.quote(bare), TIP))
    print("  python3 -I %s %s --tip %s" % (shlex.quote(INSTALL_HOOKS), shlex.quote(os.path.join(bare, "next")), TIP))
    return 0


if __name__ == "__main__":
    sys.exit(main())
