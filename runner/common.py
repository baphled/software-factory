"""Shared plumbing for the project's merge-admission runner and signer.

The runtime files are read from the project's home and from nowhere else: its keys (the profile's paths.keys, else
keys/ in the home), config.json, trusted-src/ and state/ live there, never in the tool's own folder. The home is
FACTORY_HOME when set, else `<project>/.factory` of the repository the program is asked about, which is the one it
runs in (attest.sh cds into the worktree); the loader's home lookup (pipeline/profile.py) is the one place that
knows, and it refuses a home path holding whitespace or ':' and a FACTORY_HOME that is another repository's: an
inherited value from project A never makes project B's signature use A's keys. A program with no home stops when this
module is imported, naming the home and the fix, before any key, config or source is read.

The project's identity is its profile, read through the same loader from the reviewed commit of that repository:
the repository slug, its remote and branches, the evidence root, tree and attempts folder, the reference grammar,
the status context and the record types are the profile's, as module constants below, and nothing in this file
names a project.

The trusted source (the home's `trusted-src`, a worktree of the project's repository) is the tip of the project's
integration branch on its remote, fetched every time a program imports this module: `update_trusted_source` runs
before anything is imported from the worktree and exposes the commit as `SOURCE_COMMIT`. No pin is compared with
it; the commit on the remote is the only authority. A worktree with changes, and a fetch that fails or does not
finish, are refusals naming the fix, never a fallback to the commit already checked out.
"""
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the tool's code folder: runner/, pipeline/, signers/

sys.path.insert(0, os.path.join(BASE, "pipeline"))
import profile  # noqa: E402  (the loader; its home lookup is the one place that knows where the home is)


def project_profile():
    """The home and the profile of the project the program is asked about, or a refusal naming what is missing
    and the fix.

    The signer runs the loader's home checks, as every reader of the profile does, before any key is opened:
    the home is a folder inside no linked worktree, untracked and ignored by git, and its keys folder, when it
    exists, is mode 0700. Two checks are the loader's callers' to make, so they are made here: the home is mode
    0700 and is owned by the current user. Without them a plain checkout whose branch tracks `.factory/` could
    replace the keys, the config or the trusted source once checked out. Then the trusted source must be in the
    home, and last the profile is read from the reviewed commit: a project without one is refused, naming the fix.

    The program is asked about the repository it runs in; started from no repository (a service), it is told its home by
    FACTORY_HOME, which must then sit beside its own repository (the loader's rule for the services). A FACTORY_HOME
    that is another repository's is refused as itself, naming both repositories (profile.WrongProject): it is not
    retried as a service's, which would sign this project's record with the other home's keys.
    """
    given = os.environ.get("FACTORY_HOME") or None
    try:
        cwd = os.getcwd()
        in_repository = in_a_repository(cwd)
        home, common, root, layout = profile.locate(cwd if in_repository else None, given)
    except profile.WrongProject as error:
        raise SystemExit(str(error)) from None
    except (profile.Refusal, OSError) as error:
        raise SystemExit("no home: %s; run install.sh --project DIR from the project's worktree or set FACTORY_HOME"
                         % error) from None
    if os.path.lexists(home) and not os.path.isdir(home):
        raise SystemExit("home %s is not a folder" % home)
    if not os.path.isdir(home):
        raise SystemExit("no home %s: run install.sh --project %s" % (home, os.path.dirname(home)))
    keys = os.path.join(home, "keys")
    try:
        worktree_paths = profile.worktrees(common)
        profile.check_home(home, worktree_paths, root, layout)
    except profile.Refusal as error:  # names the home and the fix
        raise SystemExit(str(error)) from None
    try:
        profile.keys_folder("", home, worktree_paths)
        details = os.stat(home)
    except (profile.Refusal, OSError) as error:  # the loader names the keys folder by its absolute path
        raise SystemExit("home %s: %s" % (home, str(error).replace(keys, "keys"))) from None
    mode = stat.S_IMODE(details.st_mode)
    if mode != 0o700:
        raise SystemExit("home %s has mode %04o: chmod 700 it (the keys are for the owner alone)" % (home, mode))
    if details.st_uid != os.getuid():
        raise SystemExit("home %s is owned by uid %d, not %d: chown it to the account that signs"
                         % (home, details.st_uid, os.getuid()))
    if not os.path.isdir(os.path.join(home, "trusted-src")):
        raise SystemExit("home %s has no trusted-src/: make it a worktree of the project's repository at its "
                         "integration branch (git -C <repository> worktree add %s/trusted-src --detach "
                         "<remote>/<integration-branch>)" % (home, home))
    try:
        # Read where the home checks were made: the repository the program runs in, or the one beside a
        # service's home.
        loaded = profile.read(home, common, root, layout, worktree_paths) if in_repository else profile.load(
            None, given)
    except (profile.Refusal, OSError) as error:
        raise SystemExit("profile: %s" % error) from None
    return home, loaded


def in_a_repository(folder):
    """Whether the program runs inside a git worktree (a project's checkout) or outside every one (a service): the
    loader's own answer about that folder."""
    try:
        profile.common_dir(folder)
        return True
    except (profile.Refusal, OSError):
        return False


def require_records(*keys):
    """Stop, before any signing work, when the profile leaves a records key the program needs empty."""
    try:
        profile.require_records(PROFILE, keys)
    except profile.Refusal as error:
        raise SystemExit("profile: %s" % error) from None


PROJECT_HOME, PROFILE = project_profile()
require_records("signature_domain")  # every signer signs or verifies under it; refused before the source is fetched
PINNED_SRC = os.path.join(PROJECT_HOME, "trusted-src")  # the trusted source's worktree
KEYS_DIR = PROFILE.keys  # the profile's paths.keys, else <home>/keys: the loader resolved and checked it
STATE_DIR = os.path.join(PROJECT_HOME, "state")
CONFIG = os.path.join(PROJECT_HOME, "config.json")

COMMON_DIR = PROFILE.common  # where the profile's commit and the branches are read
REPOSITORY = PROFILE["repository.slug"]
REMOTE = PROFILE["repository.remote"]
INTEGRATION_BRANCH = PROFILE["repository.integration_branch"]
RELEASE_BRANCH = PROFILE["repository.release_branch"]
EVIDENCE_ROOT = PROFILE["evidence.root"]
TREE = PROFILE["evidence.tree"]
ATTEMPTS = os.path.join(EVIDENCE_ROOT, TREE, PROFILE["evidence.attempts"])
REF = re.compile(PROFILE["evidence.ref_pattern"])  # the references a record is read through
REF_SCHEME = PROFILE["evidence.ref_prefix"].partition(":")[0]  # the scheme of the profile's references
STATUS_CONTEXT = PROFILE["checks.admission_context"]

# The trusted source is the profile's remote and integration branch. The remote's branch is fetched straight into
# its remote-tracking ref: `git fetch <remote> <branch>` updates that ref only when the repository's config has a
# fetch refspec for it (a bare clone has none), and the ref would then stay behind, which is the stale commit this
# module refuses to sign against.
COMMIT = re.compile(r"[0-9a-f]{40}")
SOURCE_REMOTE, SOURCE_BRANCH = REMOTE, INTEGRATION_BRANCH
SOURCE_REF = "refs/remotes/%s/%s" % (SOURCE_REMOTE, SOURCE_BRANCH)
SOURCE_REFSPEC = "+refs/heads/%s:%s" % (SOURCE_BRANCH, SOURCE_REF)
FETCH_TIMEOUT = 120  # seconds: a fetch that takes longer is a refusal, never a wait without end
NO_STALE = "nothing is signed against a stale source"


def _git(cwd, *args, timeout=None):
    """git in cwd, as the loader runs it: without the caller's GIT_DIR-family redirects (they would send every call
    to another repository) and without a prompt; with a bounded wait when a timeout is given. Nothing it runs takes
    an optional lock: git status would otherwise rewrite the index of the worktree it inspects."""
    env = {key: value for key, value in os.environ.items() if key not in profile.GIT_REDIRECTS}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(["git", "--no-optional-locks", "-C", cwd, *args], capture_output=True, env=env,
                          timeout=timeout)


def _changes(worktree):
    """What git status lists in the worktree (a tracked file changed, an untracked file): nothing when it is clean."""
    status = _git(worktree, "status", "--porcelain", "--untracked-files=normal")
    if status.returncode:
        raise SystemExit("cannot read the state of trusted-src {0}: {1}; git -C {0} status by hand, then run again"
                         .format(worktree, profile.last_line(status.stderr)))
    return [entry.strip() for entry in status.stdout.decode("utf-8", "replace").splitlines() if entry.strip()]


def _refuse_changes(worktree, entries):
    shown = ", ".join(entries[:5]) + (" and {0} more".format(len(entries) - 5) if len(entries) > 5 else "")
    raise SystemExit("trusted-src {0} has changes ({1}); commit or clean them: the signer imports nothing but a clean "
                     "checkout of {2}".format(worktree, shown, SOURCE_REF))


def update_trusted_source(worktree):
    """Move the home's trusted-src worktree to the tip of the project's integration branch on its remote and return
    that commit id.

    Runs when this module is imported, before anything is imported from the worktree, and prints nothing. The
    worktree must be a worktree of its own; the remote's integration branch is fetched into its repository (the
    common dir), the remote-tracking ref is resolved and the worktree is moved there, detached, when it differs.
    A worktree with changes is refused before anything is fetched and again after the move (the fetch is the long
    window), a fetch that fails or does not finish in FETCH_TIMEOUT seconds is a refusal with no fallback to the
    commit already checked out, and so are a ref that does not resolve and a move that fails: each names the fix.
    """
    worktree = os.path.realpath(worktree)
    top = _git(worktree, "rev-parse", "--show-toplevel")
    if top.returncode:
        raise SystemExit("trusted-src {0} is not a git worktree: {1}; make it a worktree of the project's repository "
                         "(git -C <repository> worktree add {0} --detach {2})".format(
                             worktree, profile.last_line(top.stderr), SOURCE_BRANCH))
    enclosing = os.path.realpath(top.stdout.decode("utf-8", "replace").strip())
    if enclosing != worktree:
        raise SystemExit("trusted-src {0} is a folder inside the worktree {1}, not a worktree of its own; make it a "
                         "worktree of the project's repository".format(worktree, enclosing))
    try:
        common_dir = profile.common_dir(worktree)  # the project's repository: where the fetch lands
    except profile.Refusal as error:  # the loader names the folder and what is wrong with it
        raise SystemExit(str(error)) from None
    entries = _changes(worktree)
    if entries:
        _refuse_changes(worktree, entries)
    try:
        fetched = _git(common_dir, "fetch", SOURCE_REMOTE, SOURCE_REFSPEC, timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise SystemExit("fetch of {0} in {1} did not finish in {2} s; check the network and run again: {3}".format(
            SOURCE_REF, common_dir, FETCH_TIMEOUT, NO_STALE)) from None
    if fetched.returncode:
        raise SystemExit("fetch of {0} in {1} failed: {2}; run git -C {1} fetch {3} {4} by hand and fix what it "
                         "names (the remote, the network, a left-over lock file), then run the signer again: {5}"
                         .format(SOURCE_REF, common_dir, profile.last_line(fetched.stderr),
                                 SOURCE_REMOTE, SOURCE_BRANCH, NO_STALE))
    resolved = _git(common_dir, "rev-parse", "--verify", SOURCE_REF + "^{commit}")
    commit = resolved.stdout.decode("utf-8", "replace").strip()
    if resolved.returncode or not COMMIT.fullmatch(commit):
        raise SystemExit("{0} does not resolve to a commit in {1} after the fetch; fetch it by hand (git -C {1} fetch "
                         "{2} {3}) and run again".format(SOURCE_REF, common_dir, SOURCE_REMOTE, SOURCE_BRANCH))
    head = _git(worktree, "rev-parse", "HEAD")
    if head.returncode or head.stdout.decode("utf-8", "replace").strip() != commit:
        moved = _git(worktree, "checkout", "--detach", commit)
        if moved.returncode:
            raise SystemExit("trusted-src {0} was not moved to {1}: {2}; move it by hand (git -C {0} checkout "
                             "--detach {1}) and run again".format(worktree, commit, profile.last_line(moved.stderr)))
    entries = _changes(worktree)
    if entries:
        _refuse_changes(worktree, entries)
    return commit


SOURCE_COMMIT = update_trusted_source(PINNED_SRC)
# Nothing imported from the trusted source may write bytecode into it: the worktree must be clean for the next run,
# whatever the project's own .gitignore says.
sys.dont_write_bytecode = True
sys.path.insert(0, BASE)  # the factory's own runner.admission, never the project's scripts.*


def strict_json(content):
    """Decode unambiguous JSON without duplicate keys or non-finite numbers."""
    import runner.admission.transport as transport
    return transport.strict_json(content)


def load_config():
    with open(CONFIG, "rb") as handle:
        config = strict_json(handle.read())
    for key in ("repository", "repository_id", "app_id", "installation_id", "review_key", "execution_key"):
        if key not in config:
            raise KeyError("config key {0} missing".format(key))
    return config


def source_scripts(config):
    """The trusted source's scripts folder, for the services that put it on their path: the config must be the
    project's own. The source is at SOURCE_COMMIT, the tip of the integration branch on the remote; no pin is
    compared with it."""
    if config.get("repository") != REPOSITORY:
        raise ValueError("unexpected trusted repository")
    return os.path.join(PINNED_SRC, "scripts")


class LocalEvidence:
    """Read-only adapter against the local mirror of the reference tree: the profile's evidence root.

    A reference is `<scheme>:/<path under the tree>` and must match the profile's reference pattern; a path that
    leaves the tree, or a record over 128 KiB, is refused as the admission code's own error.
    """

    def __init__(self, root, sys_path_first=None):
        if sys_path_first:
            sys.path.insert(0, sys_path_first)
        from runner.admission.transport import strict_json as strict
        from runner.admission.metadata import AdmissionError
        self._strict, self._error, self.root = strict, AdmissionError, os.path.abspath(root)
        self.tree = os.path.join(self.root, TREE)

    def record(self, reference):
        """One record's bytes, read-only, for a reference of the profile's grammar that resolves to a regular file
        inside the tree: through no symlink out of it, over no `..`, and within the bound."""
        if not REF.fullmatch(reference):
            raise self._error("invalid %s reference path" % REF_SCHEME)
        path = os.path.realpath(os.path.join(
            self.root, reference.removeprefix(REF_SCHEME + ":").lstrip("/")))
        if not path.startswith(os.path.realpath(self.tree) + os.sep):
            raise self._error("reference escapes the tree")
        try:
            with open(path, "rb") as handle:
                content = handle.read(131073)
        except OSError as error:
            raise self._error("record missing or unreadable") from error
        if len(content) > 131072:
            raise self._error("record exceeds 128KiB bound")
        return self._strict(content)


def gh(args, ok_codes=(0,)):
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode not in ok_codes:
        raise RuntimeError("gh {0} failed rc={1}: {2}{3}".format(
            args[0], result.returncode, result.stdout[-400:], result.stderr[-400:]))
    return result


def gh_json(args):
    return json.loads(gh(args).stdout)


def github_token():
    return gh(["auth", "token"]).stdout.strip()


def lease_path():
    return os.path.join(STATE_DIR, "lease.json")


def state_folder():
    """The home's state folder, as the loader demands of the keys folder: made mode 0700 when absent, whatever the
    umask; one that exists with another mode, or is not a folder, is refused, never used. The home itself must be
    there (the loader refused it otherwise): a missing parent is not this function's to make."""
    if not os.path.lexists(STATE_DIR):
        try:
            os.mkdir(STATE_DIR, 0o700)
        except FileExistsError:  # another run made it since the check: checked below as any existing folder
            pass
        else:
            os.chmod(STATE_DIR, 0o700)  # the umask may narrow what mkdir was given
            return
    if not os.path.isdir(STATE_DIR):
        raise SystemExit("home %s: state folder is not a folder" % PROJECT_HOME)
    mode = stat.S_IMODE(os.stat(STATE_DIR).st_mode)
    if mode != 0o700:
        raise SystemExit("home %s: state folder has mode %04o: chmod 700 it (the home's files are for the owner alone)"
                         % (PROJECT_HOME, mode))


def lease_acquired(pr, head, minutes=10):
    state_folder()
    record = {"repository": REPOSITORY, "pr": pr, "head": head,
              "published_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "expires": time.time() + minutes * 60 + 30}
    fd = os.open(lease_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, json.dumps(record, sort_keys=True).encode())
    os.close(fd)


def lease_valid(pr=None, head=None):
    try:
        record = json.loads(open(lease_path(), "rb").read())
    except (OSError, ValueError):
        return False
    if record.get("expires", 0) < time.time():
        return False
    if record.get("repository") != REPOSITORY:
        return False
    if pr is not None and record.get("pr") != pr:
        return False
    if head is not None and record.get("head") != head:
        return False
    return True


def lease_release():
    try:
        os.unlink(lease_path())
    except OSError:
        pass
