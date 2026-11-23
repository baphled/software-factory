#!/usr/bin/env python3
"""One-shot GitHub App creation server for the FlowState merge-admission issuer.

Serves a single page that POSTs the App manifest to GitHub, and a callback that
exchanges the manifest code for the new App's credentials (API exchange needs no
authentication). On success it writes:

  app-credentials.json   (0600) App id, slug, urls, PEM
  keys/app.private-key.pem (0600) the App private key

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

BASE = os.path.dirname(os.path.abspath(__file__))
PORT = 8377
APP_NAME = "FlowState Merge Admission"
CREDS_FILE = os.path.join(BASE, "app-credentials.json")
KEY_FILE = os.path.join(BASE, "keys", "app.private-key.pem")

MANIFEST = {
    "name": APP_NAME,
    "url": "https://github.com/baphled/FlowState",
    "redirect_url": "http://127.0.0.1:{0}/callback".format(PORT),
    "request_oauth_on_install": False,
    "public": False,
    "default_permissions": {"statuses": "write", "metadata": "read"},
}


def exchange(code):
    url = "https://api.github.com/app-manifests/" + urllib.parse.quote(code, safe="") + "/conversions"
    request = urllib.request.Request(url, method="POST", data=b"", headers={
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def save(credential):
    app_id = credential["id"]
    slug = credential.get("slug") or re.sub(r"[^a-z0-9-]+", "-", APP_NAME.lower())
    pem = credential["pem"].encode("utf-8")
    os.makedirs(os.path.dirname(KEY_FILE), exist_ok=True)
    for path, blob, mode in (
        (CREDS_FILE, json.dumps({
            "record_type": "flowstate-trusted-issuer-app-v1",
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
        }, indent=2, sort_keys=True).encode(), 0o600),
        (KEY_FILE, pem, 0o600),
    ):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        os.write(fd, blob)
        os.close(fd)
        os.chmod(path, mode)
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
            action = "https://github.com/settings/apps/new"
            if state:
                action += "?" + urllib.parse.urlencode({"state": state})
            manifest = {k: v for k, v in MANIFEST.items() if not k.startswith("_")}
            body = CREATE_PAGE.format(
                name=html.escape(APP_NAME),
                action=html.escape(action),
                manifest=html.escape(json.dumps(manifest), quote=True))
            self._page(body)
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
            install = ("https://github.com/apps/{0}/installations/new").format(slug)
            self._page(
                "<!doctype html><html><body style='font-family:sans-serif'>"
                "<h3>App created ✓</h3><p>App id <b>{0}</b>, slug <b>{1}</b>.</p>"
                "<p>Credentials and private key saved locally (0600).</p>"
                "<p>Next: <a href='{2}'>install the App on baphled/FlowState</a> —"
                " choose “Only select repositories”, pick <b>FlowState</b>, click Install.</p>"
                "<p>After installing, return to the terminal.</p>"
                "</body></html>".format(app_id, slug, install))
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._page("not found", 404)


if __name__ == "__main__":
    if os.path.exists(CREDS_FILE):
        print("credentials already exist; not overwriting", file=sys.stderr)
        sys.exit(1)
    print("serving on http://127.0.0.1:{0}/create".format(PORT))
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.serve_forever()
