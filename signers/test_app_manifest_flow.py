"""app_manifest_flow.py: the one-off GitHub App registration reads the project's profile and writes the credentials
and the key into the project's home.

Every project here is pipeline/test_profile_home.py's (a plain checkout with a copy of the blank profile committed,
its home installed), with the [app] table replaced by this test's own names. Nothing reaches GitHub: the manifest,
the pages and the saved files are the functions' own output.
"""
import contextlib
import io
import json
import os
import stat
import sys
import unittest
from unittest import mock

import test_attest_plan_approval as spec  # noqa: E402  (the trusted-source gate, and the loader on the path)

sys.path.insert(0, spec.BASE)
import app_manifest_flow as flow  # noqa: E402

APP = {"name": "Example Issuer", "url": "https://github.com/example/blank", "record_type": "example-issuer-app-v1",
       "install_text": "Install the App on example/blank."}


def profile_text(text):
    for key, value in APP.items():
        text = spec.fixture.set_key(text, "app", key, value)
    return text


def configure(worktree):
    """`app_manifest_flow.py WORKTREE` in a clean environment: FACTORY_HOME names no other project's home, as it
    does in the process that imported the signer."""
    with mock.patch.dict(os.environ), contextlib.redirect_stderr(io.StringIO()) as err:
        os.environ.pop("FACTORY_HOME", None)
        code = flow.configure([worktree])
    return code, err.getvalue()


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.project = spec.fixture.Project(profile_text)
        self.addCleanup(self.project.remove)

    def test_the_manifest_and_the_record_type_are_the_profiles(self):
        self.assertEqual(self.configure(self.project.worktree), (0, ''))
        app = flow.APP
        self.assertEqual((app["name"], app["url"], app["record_type"], app["install_text"]),
                         (APP["name"], APP["url"], APP["record_type"], APP["install_text"]))
        self.assertEqual(flow.MANIFEST, {
            "name": APP["name"], "url": APP["url"],
            "redirect_url": "http://127.0.0.1:%d/callback" % flow.PORT,
            "request_oauth_on_install": False, "public": False,
            "default_permissions": {"statuses": "write", "metadata": "read"},
        })
        self.assertEqual((flow.CREDS_FILE, flow.KEY_FILE),
                         (os.path.join(self.project.home, "app-credentials.json"),
                          os.path.join(self.project.home, "keys", "app.private-key.pem")))

    def test_the_saved_credentials_and_key_land_in_the_home_at_mode_0600(self):
        self.assertEqual(self.configure(self.project.worktree), (0, ''))
        app_id, slug = flow.save({"id": 42, "slug": "example-issuer", "name": APP["name"],
                                  "html_url": "https://github.com/apps/example-issuer", "node_id": "n1",
                                  "pem": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n",
                                  "_created_utc": "2026-12-08T00:00:00Z"})
        self.assertEqual((app_id, slug), (42, "example-issuer"))
        self.assertEqual(stat.S_IMODE(os.stat(flow.CREDS_FILE).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(flow.KEY_FILE).st_mode), 0o600)
        with open(flow.CREDS_FILE, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual(saved["record_type"], APP["record_type"])
        self.assertEqual((saved["app_id"], saved["slug"], saved["name"]), (42, "example-issuer", APP["name"]))
        self.assertEqual(saved["permissions_requested"], {
            "name": APP["name"], "url": APP["url"], "redirect_url": "http://127.0.0.1:%d/callback" % flow.PORT})
        self.assertEqual(sorted(os.listdir(self.project.home)), [".gitignore", "app-credentials.json", "keys",
                                                                  "source.toml"])

    def test_the_done_page_escapes_what_github_answers_and_quotes_it_in_the_link(self):
        """The slug comes from GitHub's answer: it is text in the page and a path in the link, never markup."""
        self.assertEqual(self.configure(self.project.worktree), (0, ''))
        done = flow.done_page(7, "sl<'ug")
        self.assertIn("<b>7</b>, slug <b>sl&lt;&#x27;ug</b>.", done)
        self.assertIn("<a href='https://github.com/apps/sl%3C%27ug/installations/new'>", done)

    def test_a_slug_is_derived_from_the_apps_name_when_github_gives_none(self):
        self.assertEqual(self.configure(self.project.worktree), (0, ''))
        _app_id, slug = flow.save({"id": 7, "pem": "pem"})
        self.assertEqual(slug, "example-issuer")

    def test_the_pages_carry_the_profiles_names(self):
        self.assertEqual(self.configure(self.project.worktree), (0, ''))
        page = flow.create_page()
        self.assertIn("<h3>Create GitHub App: Example Issuer</h3>", page)
        self.assertIn('<input type="hidden" name="manifest" value=', page)
        self.assertIn('&quot;name&quot;: &quot;Example Issuer&quot;', page)  # the manifest JSON, HTML-escaped
        self.assertIn('&quot;default_permissions&quot;: {&quot;statuses&quot;: &quot;write&quot;', page)
        done = flow.done_page(42, "example-issuer")
        self.assertIn("<p>Next: <a href='https://github.com/apps/example-issuer/installations/new'>"
                      "Install the App on example/blank.</a></p>", done)

    def configure(self, worktree):
        return configure(worktree)

    def test_a_project_without_a_profile_exits_four_naming_the_fix(self):
        project = spec.fixture.Project(with_profile=False)
        self.addCleanup(project.remove)
        code, err = self.configure(project.worktree)
        self.assertEqual(code, 4)
        self.assertIn("has no factory.toml at %s" % project.head, err)
        self.assertIn("add one through the project's own review", err)

    def test_the_wrong_number_of_arguments_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(flow.configure(["a", "b"]), 2)
        self.assertIn("usage: app_manifest_flow.py", err.getvalue())


if __name__ == "__main__":
    unittest.main()
