#!/usr/bin/env python3
"""One-shot GitHub App creation server for a project's merge-admission issuer.

    app_manifest_flow.py [WORKTREE]

WORKTREE is the project's worktree (the working directory by default): its repository's reviewed commit holds the
profile and its home is where the files go.

Serves a single page that POSTs the App manifest to GitHub, and a callback that
exchanges the manifest code for the new App's credentials (API exchange needs no
authentication). On success it writes, into the project's home (the loader's:
FACTORY_HOME, else <project>/.factory of the worktree's repository):

  app-credentials.json          (0600) App id, slug, urls, PEM
  keys/app.private-key.pem      (0600) the App private key, where the runner reads it (runner/common.py)

The App's name, the project's URL, the record type of the credentials file and
the callback page's next step are the profile's `[app]` table (pipeline/profile.py,
read from the reviewed commit); nothing names a project here.

The manifest page renders the JSON-encoded manifest server-side into a hidden
`manifest` field of a real urlencoded form POST to
https://github.com/settings/apps/new. Auto-submit runs via JS, but a visible
"Continue to GitHub" button (+ <noscript>) guarantees the POST still happens
when JavaScript is blocked — GitHub then shows its confirmation page with the
NAME field prefilled.
"""
import hashlib
import html
import json
import os
import re
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, "pipeline"))

import profile  # noqa: E402  (the loader: the home and the profile)

PORT = 8377
USAGE = "usage: app_manifest_flow.py [WORKTREE]"  # the project's worktree; else the working directory
APP = {}  # the profile's [app] table, set by configure()
MANIFEST = {}
CREDS_FILE = KEY_FILE = ""


def configure(argv=None):
    """Read the profile of the project the program is asked about and place the manifest and the output files."""
    global APP, MANIFEST, CREDS_FILE, KEY_FILE
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        loaded = profile.load(argv[0] if argv else os.getcwd())
    except profile.Refusal as error:
        print("app_manifest_flow: %s" % error, file=sys.stderr)
        return profile.REFUSED
    APP = dict(loaded["app"])
    MANIFEST = {
        "name": APP["name"],
        "url": APP["url"],
        "redirect_url": "http://127.0.0.1:{0}/callback".format(PORT),
        "request_oauth_on_install": False,
        "public": False,
        "default_permissions": {"statuses": "write", "metadata": "read"},
    }
    CREDS_FILE = os.path.join(loaded.home, "app-credentials.json")
    KEY_FILE = os.path.join(loaded.home, "keys", "app.private-key.pem")
    return 0


def exchange(code):
    url = "https://api.github.com/app-manifests/" + urllib.parse.quote(code, safe="") + "/conversions"
    request = urllib.request.Request(url, method="POST", data=b"", headers={
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _write(path, blob, mode):
    """Write a file readable by its owner only, never through a symlink that exists already."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as handle:
        os.fchmod(handle.fileno(), mode)
        handle.write(blob)


def save(credential):
    """The credentials and the private key, owner-only, in the home; the keys folder is made mode 0700 when absent.
    Returns (app id, slug)."""
    app_id = credential["id"]
    slug = credential.get("slug") or re.sub(r"[^a-z0-9-]+", "-", APP["name"].lower())
    pem = credential["pem"].encode("utf-8")
    keys = os.path.dirname(KEY_FILE)
    if not os.path.lexists(keys):  # made as the loader demands; one that exists is the loader's to check
        os.mkdir(keys, 0o700)
        os.chmod(keys, 0o700)  # the umask may narrow what mkdir was given; the keys are for the owner alone
    _write(CREDS_FILE, json.dumps({
        "record_type": APP["record_type"],
        "created_utc": credential.get("_created_utc"),
        "app_id": app_id,
        "slug": credential.get("slug"),
        "name": credential.get("name"),
        "html_url": credential.get("html_url"),
        "node_id": credential.get("node_id"),
        "permissions_requested": {
            k: v for k, v in MANIFEST.items() if isinstance(v, str)
        },
        "public_key_fingerprint_sha256": hashlib
            .sha256(pem).hexdigest(),
    }, indent=2, sort_keys=True).encode("utf-8"), 0o600)
    _write(KEY_FILE, pem, 0o600)
    return app_id, slug


CREATE_PAGE = """<!doctype html><html><body style="font-family:sans-serif">
<h3>Create GitHub App: {name}</h3>
<p>Click below to hand off to GitHub. GitHub will show a <b>confirmation</b>
page with the app name prefilled — verify it and click “Create GitHub App”.</p>
<form id="f" method="POST" action="{action}">
<input type="hidden" name="manifest" value='{manifest}'>
<button type="submit" style="padding:8px 16px;font-size:16px">Continue to GitHub →</button>
</form>
<noscript><p>JavaScript is disabled — use the button above.</p></noscript>
<script>window.addEventListener('load',function(){{document.getElementById("f").submit();}});</script>
</body></html>"""


def create_page(state=""):
    """The manifest page; `state` is handed to GitHub unchanged when given."""
    action = "https://github.com/settings/apps/new"
    if state:
        action += "?" + urllib.parse.urlencode({"state": state})
    manifest = {k: v for k, v in MANIFEST.items() if not k.startswith("_")}
    return CREATE_PAGE.format(
        name=html.escape(APP["name"]),
        action=html.escape(action),
        manifest=html.escape(json.dumps(manifest), quote=True))


def done_page(app_id, slug):
    """The callback's page: what was made, and the profile's next step as a link to the installation. The id and
    the slug are GitHub's answer: text in the page, a path in the link, never markup."""
    install = "https://github.com/apps/{0}/installations/new".format(quote(slug, safe=""))
    return (
        "<!doctype html><html><body style='font-family:sans-serif'>"
        "<h3>App created ✓</h3><p>App id <b>{0}</b>, slug <b>{1}</b>.</p>"
        "<p>Credentials and private key saved in the project's home (0600).</p>"
        "<p>Next: <a href='{2}'>{3}</a></p>"
        "<p>After installing, return to the terminal.</p>"
        "</body></html>".format(html.escape(str(app_id)), html.escape(slug), install, APP["install_text"]))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _page(self, body, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_GET(self):
        path = urllib.parse.urlparse(self.path)
        if path.path == "/create":
            params = urllib.parse.parse_qs(path.query)
            state = (params.get("state") or [""])[0]
            self._page(create_page(state))
        elif path.path == "/callback":
            params = urllib.parse.parse_qs(path.query)
            code = (params.get("code") or [None])[0]
            if not code:
                self._page("<h3>Missing code</h3>", 400)
                return
            try:
                credential = exchange(code)
                app_id, slug = save(credential)
            except Exception as error:  # noqa: BLE001 - surface any exchange failure to the page
                self._page("<h3>Exchange failed</h3><pre>" + html.escape(str(error)) + "</pre>", 500)
                return
            self._page(done_page(app_id, slug))
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._page("not found", 404)


if __name__ == "__main__":
    code = configure()
    if code:
        sys.exit(code)
    if os.path.lexists(CREDS_FILE):
        print("credentials already exist; not overwriting", file=sys.stderr)
        sys.exit(1)
    print("serving on http://127.0.0.1:{0}/create".format(PORT))
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.serve_forever()
