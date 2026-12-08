#!/usr/bin/env python3
"""Revoke lingering admission successes on unmerged candidates.

GitHub commit statuses never expire, so a success published earlier could
otherwise authorise a merge after the evidence, review or candidate state
changed. This watchdog closes that window, over the open pull requests into the
profile's integration branch and under the profile's admission status context
(runner/common.py reads both from the reviewed commit):

  - For every open PR into the integration branch, if the latest status for our
    context on the current head is `success`, and no in-flight merge lease covers
    it, the success is superseded by a terminal failure.
  - Leases (fresh, matching PR+head, held under an exclusive lock) mark an
    active admission/merge flight and are never disturbed.

Run it from a timer while the trusted runner is deployed. Failures to revoke
are reported on stderr with a nonzero exit.
"""
import json
import os
import sys
import time
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
if not os.environ.get("FACTORY_HOME"):  # before common: the service's home is named, never taken from its working folder
    raise SystemExit("watchdog.py: FACTORY_HOME is not set; the home of this service is named by that variable and is never "
                     "taken from the working folder; set FACTORY_HOME to the project's home (install.sh --project DIR "
                     "makes it)")
import common

STATUS_CONTEXT = common.STATUS_CONTEXT  # the profile's admission status context


def open_prs_query(branch=None):
    """The API path of the open pull requests into the integration branch. The branch is the profile's; as a query
    value it is encoded, so `release/1.0` or a `#` is one name."""
    return "/pulls?state=open&base=%s" % quote(branch or common.INTEGRATION_BRANCH, safe="")


def open_prs(github):
    return [pr for pr in github.pages(open_prs_query())]


def latest_status(github, sha, context, bot_login):
    record = github.request("GET", f"/commits/{sha}/status")
    for item in record.get("statuses") or []:
        if item.get("context") == context:
            creator = (item.get("creator") or {}).get("login")
            return (item.get("state"), creator)
    return (None, None)


def main():
    config = common.load_config()
    common.source_scripts(config)
    sys.path.insert(0, common.PINNED_SRC)
    import scripts.admission_io as admission_io
    import scripts.status_issuer as status_issuer
    import scripts.app_credentials as app_credentials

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
    revoked, errors = 0, 0
    try:
        publisher = status_issuer.StatusIssuer(common.REPOSITORY, credentials, github)
        for pr in open_prs(github):
            number = pr.get("number")
            head = (pr.get("head") or {}).get("sha")
            if not isinstance(number, int) or not head:
                continue
            state, creator = latest_status(github, head, status_issuer.STATUS_CONTEXT, credentials.bot_login)
            if state != "success":
                continue
            if creator != credentials.bot_login:
                print("pr {0}: success status not issued by trusted issuer ({1})".format(
                    number, creator), file=sys.stderr)
                errors += 1
                continue
            if common.lease_valid(pr, head):
                print("pr {0}: merge flight lease active; leaving success in place".format(number),
                      file=sys.stderr)
                continue
            try:
                publisher.status(head, "failure", "stale admission success revoked; re-run admission to merge")
                revoked += 1
                print("pr {0}: stale success revoked".format(number), file=sys.stderr)
            except Exception as error:  # noqa: BLE001 - each PR is independent
                print("pr {0}: revocation failed: {1}".format(number, error), file=sys.stderr)
                errors += 1
    finally:
        try:
            credentials.close()
        except Exception:
            pass
    print("watchdog done: revoked={0} errors={1}".format(revoked, errors), file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
