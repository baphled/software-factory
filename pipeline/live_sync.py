"""Move the live checkout to a release tag and reinstall, or say why not (the step stage 07 leaves to the owner).

    live_sync.py [--worktree DIR] [--tag vX.Y.Z | --integration] [--wait SECONDS] [--report]

Off (`live sync: off`, exit 0) while the profile's `release.live_checkout` is empty. Refuses (exit 2, a notice) a path
that is not a checkout of its own, is a linked worktree (the `live` worktree of a bare repository excepted), goes
through a symlink or lies in the evidence root, an origin that is not the profile's repository, and a tag that is not
`vN.N.N` or not on the release branch (default: its latest). Defers (exit 0, `sync pending` notice) while the release
lock is held or a delivery script runs (waits up to --wait seconds first). Else, holding the lock:
`git fetch --tags`, `git checkout --detach TAG` WITHOUT --force (an
edit git can carry stays; one it would overwrite makes git refuse, the notice names the files, nothing is stashed,
reset or copied), then `pipeline/install.sh` and `pipeline/factory.sh software install --force` from the checkout, then the publisher:
`python3 -I pipeline/publisher_install.py --release TAG --commit SHA` (the installer's own dry run) and, only when it
lists changed files, the same with `--go`. A live checkout with local edits at that point stops there with a notice to
land them by pull request (nothing is stashed or reset, the installer is not run); a tag without the installer skips it.
A failure or a signal writes a notice with the previous tag and both commands, exit 2, no rollback.
--integration (the owner's word only; not with --tag, exit 2) takes the tip of the profile's integration branch,
`refs/remotes/<remote>/<branch>` after the fetch (a missing ref refuses with the checkout unchanged), through that
same block: both installs, the publisher skipped with its pin on the last release; logged under
`<attempts>/<day>-release-sync-integration/`.
Every line is logged with its time to `<attempts>/<day>-release-sync-<tag>/sync.out`; `notice.txt` beside it is whole
or absent and a success removes the earlier sync notices. --report prints, read-only, where the checkout stands and
the newest notice no later release has outdated. Commands are argv lists with GIT_*, FACTORY_* removed.
Exit codes: 0 done, off, pending, already there; 2 refused or failed; 4 no profile.
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import NamedTuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import profile  # noqa: E402
import release_cli  # noqa: E402
import release_due as due  # noqa: E402

TAG = re.compile(r"v\d+\.\d+\.\d+")
WAIT = 1800          # seconds to wait for a running delivery before deferring
POLL = 1.0
HERE = os.path.dirname(os.path.abspath(__file__))
PROC = "/proc"      # where the process list is read (a spec points it at a folder it controls)
GIT_TIMEOUT = 300
DELIVERY_SCRIPTS = ("ship.sh", "attest.sh", "wait-merge.sh", "open-pr.sh", "precheck.sh", "rebase-confirm.sh",
                    "pi-review.sh")
SHELLS = ("bash", "sh", "dash")
INSTALL = ("pipeline/install.sh",)
FACTORY_INSTALL = ("pipeline/factory.sh", "software", "install", "--force")
PUBLISHER = "pipeline/publisher_install.py"
CHANGED = re.compile(r"^changed since the current pin \((\d+)\):", re.M)
SLUG_OF_URL = re.compile(r"[:/]([^/:]+/[^/:]+?)(?:\.git)?/?$")


class Config(NamedTuple):
    slug: str
    live: str
    remote: str
    release_branch: str
    work: str
    attempts: str
    evidence_root: str
    integration: str = ""  # the profile's integration branch; a default, so a spec's Config builds as before


class Terminated(Exception):
    """SIGTERM arrived where stopping is safe."""


def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "FACTORY_")) and k != "PIPELINE_DIR"}


def line(text, limit=300):
    return re.sub(r"[\x00-\x1f\x7f]", "?", " ".join(str(text).split()))[:limit]


def git(where, *args):
    """(exit code, stdout, stderr) of git in ``where``; a git that cannot run answers 127."""
    try:
        done = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True, env=clean_env(),
                              stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 127, "", str(error)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def project_folders(where):
    """The paths of the worktrees of the repository of ``where`` (its bare folder left out), or None when git
    cannot say (or there is none)."""
    rows = [block.splitlines() for block in git(where, "worktree", "list", "--porcelain")[1].split("\n\n")]
    return [row[0][len("worktree "):] for row in rows if row and "bare" not in row] or None


def in_project(path, cwd, own):
    """True when the script ``path`` (a relative one is read from ``cwd``, and counts when that is None) lies, symlinks
    resolved, in one of the folders ``own``."""
    if not os.path.isabs(path):
        if cwd is None:
            return True
        path = os.path.join(cwd, path)
    real = os.path.realpath(path)
    return any(real.startswith(folder + os.sep) for folder in own)


def delivery_running(proc=None, own=None):
    """True when a delivery script of the factory runs: each ``<proc>/<pid>/cmdline`` is split at its NUL bytes (an
    argument may hold spaces and newlines), and only the program, or the script a shell was given, counts, when it
    lies in a folder of ``own`` (default: the worktrees of this repository; every script counts when none are known)."""
    me, proc = str(os.getpid()), proc or PROC
    own = project_folders(HERE) if own is None else own
    try:
        entries = os.listdir(proc)
    except OSError:
        return False
    for entry in entries:
        if not entry.isdigit() or entry == me:
            continue
        try:
            with open(os.path.join(proc, entry, "cmdline"), "rb") as handle:
                argv = [a.decode("utf-8", "replace") for a in handle.read().split(b"\0") if a]
        except OSError:
            continue
        if not argv:
            continue
        script = argv[0]
        if os.path.basename(script) in SHELLS:
            script = ""
            for arg in argv[1:]:
                if arg == "-c":
                    break
                if not arg.startswith("-"):
                    script = arg
                    break
        if os.path.basename(script) not in DELIVERY_SCRIPTS:
            continue
        try:
            cwd = os.readlink(os.path.join(proc, entry, "cwd"))
        except OSError:
            cwd = None
        if own is None or in_project(script, cwd, own):
            return True
    return False


class Run:
    """One sync: its log, its notices and its signal state."""

    def __init__(self, cfg, tag, integration=False):
        self.cfg = cfg
        if integration:
            name = "integration"  # fixed: a branch name may hold a slash
        else:
            name = tag if tag and TAG.fullmatch(tag) else ("latest" if not tag else "unknown")
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.folder = os.path.join(cfg.attempts, "%s-release-sync-%s" % (day, name))
        self.phase = "before"   # before the checkout, checkout, after it
        self.pending = False
        self.output = []

    def say(self, text):
        print(text, flush=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(os.path.join(self.folder, "sync.out"), "a", encoding="utf-8") as handle:
                handle.write("%s %s\n" % (stamp, text))
        except OSError:
            pass

    def notice(self, first, *more):
        """Leave notice.txt, whole or absent (written under another name, then renamed)."""
        self.say(first)
        text = "\n".join((first,) + more) + "\n"
        try:
            os.makedirs(self.folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".notice.")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(tmp, os.path.join(self.folder, "notice.txt"))
        except OSError:
            pass

    def refuse(self, why, *more):
        self.notice("release sync: refused: " + why, *more)
        return 2

    def clear_notices(self):
        try:
            names = os.listdir(self.cfg.attempts)
        except OSError:
            return
        for name in names:
            if "-release-sync-" in name:
                try:
                    os.remove(os.path.join(self.cfg.attempts, name, "notice.txt"))
                except OSError:
                    pass

    def command(self, argv, program=("bash",)):
        """Run argv in the live checkout, logging its output line by line (kept in ``self.output``); (exit code, why
        it ended). The script argv[0] runs under ``program``."""
        self.say("run: " + " ".join(argv))
        self.output = []
        try:
            child = subprocess.Popen(list(program) + [os.path.join(self.cfg.live, argv[0])] + list(argv[1:]),
                                     cwd=self.cfg.live, env=clean_env(), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     start_new_session=True)
        except OSError as error:
            return 127, line(error)
        try:
            for text in child.stdout:
                self.output.append(text)
                self.say("  " + text.rstrip())
            return child.wait(), ""
        except Terminated:
            self.stop(child)
            raise
        finally:
            child.stdout.close()

    @staticmethod
    def stop(child):
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(child.pid, sig)
                child.wait(timeout=5)
                return
            except (OSError, subprocess.TimeoutExpired):
                continue


def slug_of(url):
    found = SLUG_OF_URL.search(url.strip())
    return found.group(1) if found else ""


def live_worktree(live, common):
    """True for the linked worktree named `live` of a bare repository: the rule of bundle.py's live_worktree and
    install.sh, mirrored because bundle's git keeps FACTORY_*. A git that cannot say answers no."""
    if os.path.basename(live) != "live":
        return False
    code, out, _ = git(live, "--git-dir=" + common, "rev-parse", "--is-bare-repository")
    return code == 0 and out == "true"


def check_checkout(run, tag):
    """The refusal (its text) for a live checkout that must not be moved, or ''."""
    cfg = run.cfg
    live = cfg.live
    if os.path.realpath(live) != os.path.normpath(live):
        return "%s goes through a symlink; the profile must name the real path" % live
    root = os.path.normpath(cfg.evidence_root)
    if os.path.normpath(live) == root or os.path.normpath(live).startswith(root.rstrip("/") + "/"):
        return "%s is the evidence root or inside it" % live
    code, out, _ = git(live, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir", "--git-dir")
    parts = out.splitlines()
    if code or len(parts) != 3 or os.path.realpath(parts[0]) != live:
        return "%s is not a git checkout (of its own)" % live
    if parts[1] != parts[2] and not live_worktree(live, parts[1]):
        return "%s is a linked worktree; the live checkout is the repository's own" % live
    code, url, _ = git(live, "remote", "get-url", cfg.remote)
    if code or slug_of(url) != cfg.slug:
        return "the origin of %s is %s, not %s" % (live, slug_of(url) or "unreadable", cfg.slug)
    if tag and not TAG.fullmatch(tag):
        return "the tag %r does not match vN.N.N" % line(tag, 60)
    return ""


def wait_for_delivery(wait, own=None):
    """True when no delivery script runs (now or within ``wait`` seconds)."""
    deadline = time.monotonic() + wait
    while delivery_running(own=own):
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL)
    return True


def pending(run, why):
    run.notice("release sync: sync pending: " + why, "next: factory software release-sync")
    return 0


def publisher(run, tag, commit, previous):
    """The publisher step after both installs; 0 when done or not needed, else the notice and 2."""
    live = run.cfg.live
    head = "release sync: the live checkout moved from %s to %s and reinstalled, but " % (previous, tag)
    if not os.path.isfile(os.path.join(live, PUBLISHER)):
        run.say("publisher: %s is missing at %s; skipped" % (PUBLISHER, tag))
        return 0
    base = [PUBLISHER, "--release", tag, "--commit", commit]
    shown = "python3 -I %s --release %s --commit %s [--go] (in %s)" % (PUBLISHER, tag, commit, live)
    code, status, _ = git(live, "status", "--porcelain", "--ignored=no")
    if code or status:
        run.notice(head + "the live checkout has local edits, so the publisher was not installed: land them by pull "
                   "request, then run the installer", "edits: " + (line(status, 200) or "git status failed"),
                   "command: " + shown, "nothing was stashed or reset")
        return 2
    for argv, last in ((base, False), (base + ["--go"], True)):
        try:
            found, why = run.command(argv, program=("python3", "-I"))
        except Terminated:
            run.notice(head + "the publisher install was interrupted by a signal", "command: " + shown)
            return 2
        if found:
            run.notice(head + "%s failed (exit %s%s)" % (" ".join(argv), found, ": " + why if why else ""),
                       "command: " + shown, "nothing was rolled back")
            return 2
        listed = CHANGED.search("".join(run.output))
        if not last and not (listed and int(listed.group(1))):
            run.say("publisher: the installer lists no changed files; not installed")
            return 0
    run.say("publisher: installed %s (%s)" % (tag, commit))
    return 0


def moved(run, tag, previous, commit, integration=False):
    """After the checkout: both install commands, then the publisher; 0 when all pass, else the notice and 2."""
    live = run.cfg.live
    commands = "pipeline/install.sh; then pipeline/factory.sh software install --force (in %s)" % live
    head = "release sync: the live checkout moved from %s to %s, but " % (previous, tag)
    tail = ("previous tag: " + previous, "commands: " + commands, "nothing was rolled back")
    if not os.path.isfile(os.path.join(live, INSTALL[0])):
        run.notice(head + "pipeline/install.sh is missing at the tag", *tail)
        return 2
    for argv in (INSTALL, FACTORY_INSTALL):
        try:
            code, why = run.command(argv)
        except Terminated:
            run.notice(head + "the install was interrupted by a signal", *tail)
            return 2
        if code:
            run.notice(head + "%s failed (exit %s%s)" % (" ".join(argv), code, ": " + why if why else ""), *tail)
            return 2
    if integration:  # the publisher's installer refuses a commit that is not on the release branch
        run.say("publisher: skipped at %s; its pin stays on the last release" % tag)
    elif publisher(run, tag, commit, previous):
        return 2
    run.clear_notices()
    run.say("live checkout: moved %s -> %s and reinstalled" % (previous, tag))
    return 0


def locked(run, tag, integration=False):
    cfg, live = run.cfg, run.cfg.live
    code, _, err = git(live, "fetch", "-q", "--tags", cfg.remote)
    if code:
        return run.refuse("git fetch failed: " + line(err))
    if integration:  # the branch's tip, inside this one block: the phase, the checkout and a refusal are a tag's lines
        where = "refs/remotes/%s/%s" % (cfg.remote, cfg.integration)
        tag = cfg.integration
        code, commit, _ = git(live, "rev-parse", "-q", "--verify", where + "^{commit}")
        if code:
            return run.refuse("the integration branch %s is not on %s; the live checkout is unchanged"
                              % (tag, cfg.remote))
    else:
        ref = "refs/remotes/%s/%s" % (cfg.remote, cfg.release_branch)
        if not tag:
            code, tag, err = git(live, "describe", "--tags", "--abbrev=0", ref)
            if code:
                return run.refuse("no release tag on %s: %s" % (ref, line(err)))
            if not TAG.fullmatch(tag):
                return run.refuse("the latest tag %r does not match vN.N.N" % line(tag, 60))
        where = "refs/tags/" + tag
        code, commit, _ = git(live, "rev-parse", "-q", "--verify", where + "^{commit}")
        if code:
            return run.refuse("the tag %s does not exist in %s" % (tag, live))
        code, _, err = git(live, "merge-base", "--is-ancestor", commit, ref)
        if code:
            return run.refuse("the tag %s is not on %s" % (tag, cfg.release_branch) if code == 1
                              else "cannot tell whether %s is on %s: %s" % (tag, cfg.release_branch, line(err)))
    _, head, _ = git(live, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    code, previous, _ = git(live, "describe", "--tags", "--exact-match", "HEAD")
    if code:
        previous = head[:12] or "unknown"
    if head == commit:
        run.clear_notices()
        run.say("live checkout: at " + tag)
        return 0
    run.phase = "checkout"
    code, _, err = git(live, "checkout", "--detach", where)
    _, now, _ = git(live, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    if code and now != commit:  # a failing hook can fail git after it has moved HEAD: only an unmoved HEAD is "unchanged"
        run.phase = "before"
        names = [part.strip() for part in err.splitlines() if part.startswith(("\t", " "))]
        return run.refuse("git would not move the live checkout from %s to %s; it is unchanged" % (previous, tag),
                          "files: " + (", ".join(names) or line(err)), "git said: " + line(err, 600))
    run.phase = "after"
    run.say("checked out %s (was %s)%s" % (tag, previous, "; git exited %d after moving" % code if code else ""))
    if run.pending:
        raise Terminated
    return moved(run, tag, previous, commit, integration)


def sync(cfg, tag=None, wait=WAIT, integration=False):
    """The whole sync as an exit code (see the module docstring)."""
    if not cfg.live:
        print("live sync: off")
        return 0
    run = Run(cfg, tag, integration)
    previous = {}

    def on_term(_number, _frame):
        if run.phase == "checkout":
            run.pending = True  # let git finish the move, then stop
        else:
            raise Terminated

    try:
        previous[signal.SIGTERM] = signal.signal(signal.SIGTERM, on_term)
    except ValueError:
        pass  # not the main thread
    try:
        why = check_checkout(run, tag)
        if why:
            return run.refuse(why)
        if not wait_for_delivery(wait, project_folders(cfg.live)):
            return pending(run, "a delivery script is still running after %d seconds" % wait)
        try:
            with release_cli.run_lock(cfg.work, cfg.slug):
                return locked(run, tag, integration)
        except release_cli.LockError as error:
            return pending(run, line(error)) if error.held else run.refuse(line(error))
    except Terminated:
        if run.phase == "after":
            run.notice("release sync: the live checkout moved but the sync was stopped by a signal before the "
                       "install", "commands: pipeline/install.sh; then pipeline/factory.sh software install --force")
        else:
            run.notice("release sync: stopped by a signal before the checkout; nothing was moved")
        return 2
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def newest_notice(attempts):
    """(folder, text) of the newest notice of the gate or the sync that no later release outdates; None otherwise."""
    try:
        names = os.listdir(attempts)
    except OSError:
        return None
    released = [os.path.getmtime(os.path.join(attempts, n)) for n in names
                if re.search(r"-release-v\d+\.\d+\.\d+$", n)]
    newest = None
    for name in names:
        if not re.search(r"-release-(gate|sync-.*)$", name):
            continue
        path = os.path.join(attempts, name, "notice.txt")
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            continue
        if released and stamp < max(released):
            continue
        if newest is None or stamp > newest[0]:
            newest = (stamp, name, path)
    if newest is None:
        return None
    try:
        with open(newest[2], encoding="utf-8", errors="replace") as handle:
            return newest[1], handle.read()
    except OSError:
        return None


def report(cfg):
    """Print where the live checkout stands and the newest notice; reads only."""
    if not cfg.live:
        print("live sync: off")
    else:
        ref = "refs/remotes/%s/%s" % (cfg.remote, cfg.release_branch)
        code, head, _ = git(cfg.live, "rev-parse", "--short", "HEAD")
        if code:
            print("live checkout: unknown (%s is not a git checkout)" % line(cfg.live, 100))
        else:
            tagged, current, _ = git(cfg.live, "describe", "--tags", "--exact-match", "HEAD")
            latest_code, latest, _ = git(cfg.live, "describe", "--tags", "--abbrev=0", ref)
            print("live checkout: %s (latest %s)" % (current if not tagged else head + ", no tag",
                                                     latest if not latest_code else "unknown"))
    found = newest_notice(cfg.attempts)
    if found:
        print("release notice (%s):" % found[0])
        for text in found[1].splitlines()[:8]:
            print("  " + line(text, 200))


def from_profile(loaded):
    repository, evidence = loaded["repository"], loaded["evidence"]
    for name in (repository["release_branch"], repository["remote"], repository["integration_branch"]):
        if not profile.safe_branch(name):
            raise due.Cannot("%r is not a safe branch or remote name" % name)
    return Config(slug=repository["slug"], live=loaded["release"]["live_checkout"], remote=repository["remote"],
                  release_branch=repository["release_branch"], work=loaded["paths"]["work"],
                  attempts=os.path.join(evidence["root"], evidence["tree"], evidence["attempts"]),
                  evidence_root=evidence["root"], integration=repository["integration_branch"])


def parser():
    parse = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parse.add_argument("--worktree", help="the project worktree (or bare repository); default the working directory")
    either = parse.add_mutually_exclusive_group()  # a tag, or the integration branch for a test
    either.add_argument("--tag", help="the release tag to move to; default the latest on the release branch")
    either.add_argument("--integration", action="store_true",
                        help="move to the tip of the integration branch for a test; the publisher is not installed")
    parse.add_argument("--wait", type=int, default=WAIT, help="seconds to wait for a running delivery")
    parse.add_argument("--report", action="store_true", help="print where the live checkout stands; change nothing")
    return parse


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        with due.no_fetch():
            cfg = from_profile(profile.load(args.worktree or os.getcwd()))
    except due.Cannot as error:
        print("live sync: %s" % line(error), file=sys.stderr)
        return 2
    except (profile.Refusal, OSError) as error:
        print("live sync: %s" % line(error, 400), file=sys.stderr)
        return profile.REFUSED
    if args.report:
        report(cfg)
        return 0
    return sync(cfg, args.tag, max(args.wait, 0), args.integration)


if __name__ == "__main__":
    sys.exit(main())
