"""Read-only GitHub and Dropbox adapters for admission. Both go through `transport.open_no_redirect`, so a credential
never follows a redirect; GitHub allows GET only. A Dropbox that cannot be reached is pending, never a refusal or a pass."""
import base64
import binascii
import json
import re
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request
from runner.admission.checks import check_runs_page
from runner.admission.metadata import AdmissionError, AdmissionPending
from runner.admission.transport import open_no_redirect, response_json, strict_json
from runner.admission.trees import TreeModes

RECORD_BOUND = 131072
RESET_WAIT = 60  # seconds to wait for a rate limit that names no reset


class RateLimited(AdmissionError):
    """GitHub's quota is spent (403 or 429 with `x-ratelimit-remaining: 0` or `retry-after`): wait `wait` seconds."""
    def __init__(self, wait):
        super().__init__("GitHub rate limit reached")
        self.wait = wait


class PermissionDenied(AdmissionError):
    """Any other 403: the token lacks a permission, which waiting does not cure."""


def header_table(headers):
    return {str(key).lower(): value for key, value in (headers.items() if headers else ())}


def rate_limit_wait(headers, now):
    """Seconds to wait when the response says the quota is spent, else None (never a negative number)."""
    seen = header_table(headers)
    try:
        if seen.get("retry-after") is not None:
            return max(0, int(seen["retry-after"]))
        if seen.get("x-ratelimit-remaining") == "0":
            return max(0, int(seen["x-ratelimit-reset"]) - int(now)) if "x-ratelimit-reset" in seen else RESET_WAIT
    except ValueError:
        return RESET_WAIT
    return None


class GitHub:
    def __init__(self, repository, token):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise AdmissionError("invalid repository")
        if not token:
            raise AdmissionError("missing GitHub token")
        self.base = "https://api.github.com/repos/" + repository
        self.repository = repository
        self.token = token
        self.trees = TreeModes(lambda method, path: self.request(method, path))
        self.remaining, self.offset = None, 0.0  # the read quota left and GitHub's clock minus ours, as last answered

    def observe(self, headers):
        """Keep the quota and GitHub's `Date` from a response, so the worker can judge expiry by GitHub's clock."""
        seen = header_table(headers)
        if str(seen.get("x-ratelimit-remaining", "")).isdecimal():
            self.remaining = int(seen["x-ratelimit-remaining"])
        try:
            self.offset = parsedate_to_datetime(seen["date"]).timestamp() - time.time()
        except (KeyError, TypeError, ValueError):
            pass

    def request(self, method, path, body=None):
        if method != "GET" or body is not None:
            raise AdmissionError("GitHub reader permits GET requests only")
        request = Request(self.base + path, method=method,
                          headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                                   "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
        try:
            with open_no_redirect(request) as response:
                self.observe(response.headers)
                return response_json(response)
        except HTTPError as error:
            self.observe(error.headers)
            wait = rate_limit_wait(error.headers, time.time()) if error.code in (403, 429) else None
            if wait is not None:
                raise RateLimited(wait) from None
            if error.code == 403:
                raise PermissionDenied("GitHub API refused the read token: permission denied") from None
            raise AdmissionError("GitHub API unavailable or rejected request") from error
        except (URLError, ValueError, TimeoutError) as error:
            raise AdmissionError("GitHub API unavailable or rejected request") from error

    def pages(self, path):
        items = []
        for page in range(1, 11):
            suffix = ("&" if "?" in path else "?") + f"per_page=100&page={page}"
            chunk = self.request("GET", path + suffix)
            if not isinstance(chunk, list):
                raise AdmissionError("invalid GitHub list response")
            items.extend(chunk)
            if len(chunk) < 100:
                return items
        raise AdmissionError("GitHub pagination exceeds safety bound")

    def commit_files(self, sha):
        """The commit's changed-file rows after proving each is a regular blob at `sha`; the modes come from the
        commit's own tree (sha taken from the verified `/commits/{sha}` record), never a ref."""
        files, records = [], []
        for page in range(1, 11):
            record = self.request("GET", f"/commits/{sha}?per_page=100&page={page}")
            chunk = record.get("files")
            if record.get("sha") != sha or not isinstance(chunk, list):
                raise AdmissionError("incomplete GitHub commit file evidence")
            records.append(record)
            files.extend(chunk)
            if len(chunk) < 100:
                return self.trees.checked(sha, files, records[0])
        raise AdmissionError("GitHub commit files exceed page bound")

    def blob(self, sha):
        record = self.request("GET", "/git/blobs/" + sha)
        if record.get("encoding") != "base64":
            raise AdmissionError("GitHub blob encoding unavailable")
        try:
            encoded = record["content"].replace("\n", "").replace("\r", "")
            return base64.b64decode(encoded, validate=True)
        except (KeyError, AttributeError, TypeError, ValueError, binascii.Error) as error:
            raise AdmissionError("invalid GitHub blob") from error

    def pr(self, number):
        return self.request("GET", f"/pulls/{number}")

    def check_runs(self, sha, page=1):
        return check_runs_page(self.request, sha, page)


class Dropbox:
    """Read-only Dropbox download of evidence records; no PR-controlled commands or URLs. `reference` is the profile's
    compiled reference pattern; the Dropbox path is what follows the reference's first colon."""
    def __init__(self, token, reference):
        if not token:
            raise AdmissionError("Dropbox read token not configured")
        self.token = token
        self.reference = reference

    def record(self, reference):
        if not self.reference.fullmatch(reference):
            raise AdmissionError("invalid Dropbox record path")
        path = reference.partition(":")[2]
        request = Request("https://content.dropboxapi.com/2/files/download",
                          headers={"Authorization": "Bearer " + self.token,
                                   "Dropbox-API-Arg": json.dumps({"path": path}),
                                   "Content-Type": "application/octet-stream"})
        try:
            with open_no_redirect(request) as response:
                metadata = strict_json(response.headers["Dropbox-API-Result"])
                if metadata.get("path_display", "").casefold() != path.casefold():
                    raise AdmissionError("Dropbox read-back path differs from reference")
                if metadata.get(".tag") != "file" or not metadata.get("id"):
                    raise AdmissionError("Dropbox record is not a downloadable file")
                content = response.read(RECORD_BOUND + 1)
                if len(content) > RECORD_BOUND:
                    raise AdmissionError("Dropbox record exceeds 128KiB bound")
                return strict_json(content)
        except AdmissionError:
            raise
        except HTTPError as error:
            if error.code == 429 or error.code >= 500:
                raise AdmissionPending("Dropbox unreachable: HTTP " + str(error.code)) from error
            raise AdmissionError("Dropbox record missing, invalid or inaccessible") from error
        except (URLError, TimeoutError, OSError) as error:
            raise AdmissionPending("Dropbox unreachable") from error
        except (ValueError, KeyError, UnicodeError) as error:
            raise AdmissionError("Dropbox record missing, invalid or inaccessible") from error


def record_readset(fetch):
    """Track exact JSON values and re-read them before the decision."""
    observed = {}

    def read(reference):
        value = fetch(reference)
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if observed.setdefault(reference, encoded) != encoded:
            raise AdmissionError("Dropbox evidence changed during admission")
        return value

    def recheck():
        for reference in tuple(observed):
            read(reference)
    return read, recheck
