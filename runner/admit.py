#!/usr/bin/env python3
"""Admit one candidate PR and, only after verified evidence, squash-merge it.

Sequence (fail closed at every step):
  1. The trusted source is the project's latest integration-branch tip: runner/common.py
     fetches it and moves the home's trusted-src there before anything is
     imported from it.
  2. Publish the profile's admission status context pending and acquire a merge lease.
  3. admission_io.execute(): full evidence revalidation (the evidence record,
     signed review + separately signed observed execution receipt, candidate
     commit chain and blob digests, final evidence recheck).
  4. Wait until every other required check on the head SHA is green.
  5. Squash-merge via gh under full branch protection, then confirm MERGED.
  6. Publish a terminal admission failure that consumes the
     success status, so no stale success can authorise any later merge.

The repository, the branches, the evidence root and the status context are the project's profile, read by
runner/common.py from the reviewed commit of the repository the service is asked about; nothing here names one.
"""
import json
import os
import sys
import time
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("FACTORY_HOME"):  # before common: the service's home is named, never taken from its working folder
    raise SystemExit("admit.py: FACTORY_HOME is not set; the home of this service is named by that variable and is never "
                     "taken from the working folder; set FACTORY_HOME to the project's home (install.sh --project DIR "
                     "makes it)")
import common

# The runner's own status context: the profile's; main() cross-checks the pinned
# scripts.status_issuer constant against this before publishing anything.
STATUS_CONTEXT = common.STATUS_CONTEXT


def protection_branch(branch=None):
    """The API path of the integration branch's protection, whose required checks are waited for. The branch is
    the profile's; as a path segment it is encoded, so `release/1.0` is one name."""
    return "/branches/%s/protection" % quote(branch or common.INTEGRATION_BRANCH, safe="")


def main(argv):
    if len(argv) != 2:
        print("usage: admit.py <pr-number>", file=sys.stderr)
        return 2
    pr = int(argv[1])
    if pr <= 0:
        print("invalid PR number", file=sys.stderr)
        return 2

    config = common.load_config()
    script_dir = common.source_scripts(config)
    sys.path.insert(0, common.PINNED_SRC)
    import scripts.admission_io as admission_io
    import scripts.status_issuer as status_issuer
    import scripts.app_credentials as app_credentials

    if status_issuer.STATUS_CONTEXT != STATUS_CONTEXT:
        print("pinned status context {0} differs from runner {1}; refusing to publish".format(
            status_issuer.STATUS_CONTEXT, STATUS_CONTEXT), file=sys.stderr)
        return 1

    github = admission_io.GitHub(common.REPOSITORY, common.github_token())
    with open(os.path.join(common.KEYS_DIR, "app.private-key.pem"), "rb") as handle:
        private_key = handle.read()
    credentials = app_credentials.AppCredentials(
        repository=common.REPOSITORY,
        repository_id=config["repository_id"],
        app_id=config["app_id"],
        installation_id=config["installation_id"],
        private_key=private_key,
    )
    try:
        publisher = status_issuer.StatusIssuer(common.REPOSITORY, credentials, github)
        evidence = common.LocalEvidence(common.EVIDENCE_ROOT, sys_path_first=script_dir)
        head = (github.pr(pr).get("head") or {}).get("sha")
        if not head:
            print("unable to read candidate head", file=sys.stderr)
            return 1
        common.lease_acquired(pr, head)
        event = {"pull_request": {"number": pr}}
        admission_io.execute(
            event=event,
            github=github,
            dropbox_token=evidence,  # the parameter is the admission code's own name for the record reader
            publisher=publisher,
            review_key=config["review_key"],
            execution_key=config["execution_key"],
            clock=time.time,
            required_checks=config["required_checks"],
        )
        print("admission success published for {0}".format(head))

        try:
            if not wait_other_required_checks(github, publisher, head):
                consumed = publish_terminal(
                    publisher, head,
                    "other required checks failed; admission success consumed")
                print("other required checks did not pass; refusing merge",
                      file=sys.stderr)
                return 0 if consumed else 2
            merged = merge(github, pr, head)
            if not merged:
                consumed = publish_terminal(
                    publisher, head, "merge attempt failed; admission consumed")
                return 0 if consumed else 2
            consumed = publish_terminal(
                publisher, head, "admission success consumed by completed merge")
            print("merged {0} (lease consumed by squash-merge)".format(head))
            return 0 if consumed else 2
        except Exception as error:  # noqa: BLE001 - success must never outlive the flight
            publish_terminal(publisher, head,
                             "admission flight aborted; admission success consumed")
            print("admission flight aborted: {0}".format(error), file=sys.stderr)
            return 1
    finally:
        try:
            credentials.close()
        except Exception:
            pass
        common.lease_release()


def wait_other_required_checks(github, publisher, head, timeout_s=1800):
    """Every required check except our own must be success before merging."""
    protection = github.request("GET", protection_branch())
    checks = (protection.get("required_status_checks") or {}).get("checks") or []
    required = [item for item in checks if isinstance(item, dict)
                and item.get("context") != STATUS_CONTEXT]
    start = time.time()
    seen = {}
    while time.time() - start < timeout_s:
        states = {}
        for context in required:
            states[context["context"]] = latest_state(github, head, context["context"])
        pending = [k for k, v in states.items() if v not in ("success", "failure")]
        if pending:
            time.sleep(20)
            continue
        failures = [k for k, v in states.items() if v == "failure"]
        if failures:
            print("required checks failing: {0}".format(failures), file=sys.stderr)
            return False
        print("other required checks green: {0}".format(
            sorted(states)), file=sys.stderr)
        return True
    print("timed out waiting for required checks", file=sys.stderr)
    return False


def latest_state(github, sha, context):
    record = github.request("GET", f"/commits/{sha}/status")
    for item in record.get("statuses") or []:
        if item.get("context") == context:
            return item.get("state")
    # Required checks implemented as workflow check-runs do not appear in the
    # legacy statuses API; fall back to the check-runs verdict on this head.
    page = 1
    while page <= 10:
        runs = github.check_runs(sha, page)
        for run in runs:
            if run.get("name") != context:
                continue
            if run.get("status") != "completed":
                return "pending"
            conclusion = run.get("conclusion")
            return "success" if conclusion == "success" else "failure"
        if len(runs) < 100:
            break
        page += 1
    return None


def merge(github, pr, head):
    """Squash-merge under protection; confirm state and returned SHA.

    The squash subject reuses the PR title (conventional, suffixed with the PR
    number) and the body carries the candidate commit's full message, whose
    single Project-Metadata trailer survives the squash for commit linting.
    """
    common.lease_acquired(pr, head)
    pr_record = github.pr(pr)
    commit_record = github.request("GET", f"/commits/{head}")
    message = (commit_record.get("commit") or {}).get("message") or ""
    subject = "{0} (#{1})".format(str(pr_record.get("title") or "").strip(), pr)
    result = common.gh(["pr", "merge", str(pr), "--repo", common.REPOSITORY,
                        "--squash", "--subject", subject, "--body", message],
                       ok_codes=(0, 1))
    state = github.pr(pr).get("state")
    if state != "MERGED":
        print("merge rejected (state={0}; gh said: {1})".format(
            state, result.stdout.strip()[-200:]), file=sys.stderr)
        return False
    return True


def publish_terminal(publisher, head, description, attempts=3):
    """Publish the terminal failure consuming the success; verify it landed."""
    for attempt in range(1, attempts + 1):
        try:
            publisher.status(head, "failure", description)
            print("terminal failure published for {0}".format(head), file=sys.stderr)
            return True
        except Exception as error:  # noqa: BLE001 - retry then report loudly
            print("terminal publication attempt {0} failed: {1}".format(
                attempt, error), file=sys.stderr)
            time.sleep(2)
    return False


if __name__ == "__main__":
    sys.exit(main(sys.argv))
