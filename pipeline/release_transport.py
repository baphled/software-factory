"""GitHub transport for the release tool, over the ``gh`` CLI.

The release tool needs more of the GitHub API than a read-only transport: it reads and writes branch
protection, reads a commit's combined status and check runs, finds the Release workflow run on a pushed
commit, and resolves a tag. ``Transport`` provides those, plus the ``api`` and ``release_assets`` methods the
release checks (release_verify) expect. Every call goes through an injected ``run(args, stdin=None)`` that
shells ``gh`` and returns its stdout, so the command construction is testable with a fake. ``gh`` holds the
token itself (its own login, or GH_TOKEN in the environment); this module never reads, passes or prints it,
and a protection PUT sends its body on stdin, never on the command line. ``gh_runner`` binds the real ``gh``.

A repository on a free private plan cannot protect a branch: GitHub answers the protection API with 403
("Upgrade to GitHub Pro") and an unprotected branch with 404 ("Branch not protected"). Those two answers are
reported as ``ProtectionUnavailable`` with the reason, so the release can go on without lifting or restoring
anything; any other failure is a ``TransportError``.
"""
import json
import re
import subprocess

# What gh prints for a branch the forge cannot protect, and how the record names each.
UNPROTECTED = ((re.compile(r"Branch not protected \(HTTP 404\)"), "the forge answers 404: the branch is not protected"),
               (re.compile(r"Upgrade to GitHub Pro.*\(HTTP 403\)"),
                "the forge answers 403: upgrade to GitHub Pro or make the repository public"))


class TransportError(RuntimeError):
    """A ``gh`` call that failed or returned something that could not be parsed; ``stderr`` is gh's own text."""

    def __init__(self, message, stderr=""):
        super().__init__(message)
        self.stderr = stderr


class ProtectionUnavailable(TransportError):
    """The forge cannot protect the branch (a free private plan, or no protection on it): nothing to lift or
    restore."""


def unavailable_reason(error):
    """Why the forge cannot protect a branch, from gh's error text; '' for any other failure."""
    text = getattr(error, "stderr", "") or str(error)
    for pattern, reason in UNPROTECTED:
        if pattern.search(text):
            return reason
    return ""


def gh_runner():
    """A ``run(args, stdin=None)`` that executes ``gh <args>`` and returns stdout, raising on a non-zero exit."""
    def run(args, stdin=None):
        done = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise TransportError("gh " + " ".join(args) + ": " + done.stderr.strip(), done.stderr)
        return done.stdout
    return run


class Transport:
    """GitHub operations the release tool needs, over an injected ``gh`` runner."""

    def __init__(self, run):
        self.run = run

    def _json(self, args, stdin=None):
        """The JSON object gh printed; anything else (no JSON, a list, a bare value) is a TransportError."""
        try:
            body = json.loads(self.run(args, stdin=stdin))
        except ValueError as error:
            raise TransportError("gh returned no JSON for " + " ".join(args) + ": " + str(error)) from None
        if not isinstance(body, dict):
            raise TransportError("gh returned no JSON object for " + " ".join(args))
        return body

    def api(self, repo, branch):
        """Return (repository full_name, branch commit sha): the candidate check's contract."""
        full_name = self._json(["api", "repos/" + repo])["full_name"]
        sha = self._json(["api", "repos/%s/branches/%s" % (repo, branch)])["commit"]["sha"]
        return full_name, sha

    def release_assets(self, repo, tag):
        """The asset names of the published release for a tag; an empty list when it has none."""
        release = self._json(["api", "repos/%s/releases/tags/%s" % (repo, tag)])
        return [asset["name"] for asset in release.get("assets", [])]

    def get_protection(self, repo, branch):
        """The live branch-protection body (the GET shape); ``ProtectionUnavailable`` when the forge cannot
        protect the branch, ``TransportError`` for any other failure."""
        args = ["api", "repos/%s/branches/%s/protection" % (repo, branch)]
        try:
            return self._json(args)
        except TransportError as error:
            reason = unavailable_reason(error)
            if reason:
                raise ProtectionUnavailable("%s: %s" % (branch, reason)) from None
            raise

    def put_protection(self, repo, branch, body):
        """Replace the branch protection; the PUT body is sent on stdin, never on the command line."""
        self.run(["api", "--method", "PUT", "repos/%s/branches/%s/protection" % (repo, branch), "--input", "-"],
                 stdin=json.dumps(body))

    def combined_status(self, repo, sha):
        """The combined commit status: ``{"state": ..., "statuses": [...]}``."""
        return self._json(["api", "repos/%s/commits/%s/status" % (repo, sha)])

    def check_runs(self, repo, sha):
        """The check runs for a commit; none when the forge lists none or nothing."""
        return self._json(["api", "repos/%s/commits/%s/check-runs" % (repo, sha)]).get("check_runs") or []

    def release_runs(self, repo, head_sha):
        """The workflow runs whose head is ``head_sha`` (the release tool filters these for the Release run)."""
        return self._json(["api", "repos/%s/actions/runs?head_sha=%s" % (repo, head_sha)]).get("workflow_runs") or []

    def rerun_failed(self, repo, run_id):
        """Rerun the failed jobs of one workflow run; the id must be digits, so nothing else reaches ``gh``."""
        if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]+", run_id):
            raise TransportError("run id is not digits: %r" % (run_id,))
        self.run(["run", "rerun", run_id, "--failed", "--repo", repo])

    def tag_sha(self, repo, tag):
        """The commit SHA a tag points at."""
        return self._json(["api", "repos/%s/git/ref/tags/%s" % (repo, tag)])["object"]["sha"]
