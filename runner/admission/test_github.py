"""The GitHub reader and the Dropbox downloader, offline: GET only, no redirect, pending when Dropbox is unreachable."""
import io
import json
import re
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from runner.admission.github import Dropbox, GitHub, record_readset
from runner.admission.metadata import AdmissionError, AdmissionPending
from runner.admission.test_metadata import REF

PATTERN = re.compile(r"local:/example/.*\.json$")
HEAD = "2" * 40


class Response(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}

    def __enter__(self):
        return self


def download(path="/example/Metadata/attempts/example-01/commit.json", **result):
    meta = dict({".tag": "file", "id": "id:1", "path_display": path}, **result)
    return {"Dropbox-API-Result": json.dumps(meta)}


class GitHubReader(unittest.TestCase):
    def test_the_reader_cannot_publish_status_or_send_writes(self):
        reader = GitHub("example/project", "synthetic")
        self.assertFalse(hasattr(reader, "status"))
        with self.assertRaisesRegex(AdmissionError, "GET"), patch("runner.admission.github.open_no_redirect") as opened:
            reader.request("POST", "/statuses/" + HEAD, {"state": "success"})
        opened.assert_not_called()

    def test_a_missing_token_or_a_bad_repository_is_refused(self):
        for args in (("example/project", ""), ("not a repo", "t"), ("a/b/c", "t")):
            with self.subTest(args=args), self.assertRaises(AdmissionError):
                GitHub(*args)

    def test_a_request_goes_to_the_api_origin_with_the_token_through_the_no_redirect_opener(self):
        with patch("runner.admission.github.open_no_redirect", return_value=Response(b'{"number": 1}')) as opened:
            self.assertEqual(GitHub("example/project", "tok").pr(1), {"number": 1})
        request = opened.call_args[0][0]
        self.assertEqual((request.full_url, request.get_header("Authorization")),
                         ("https://api.github.com/repos/example/project/pulls/1", "Bearer tok"))

    def test_an_unavailable_api_is_a_refusal_that_does_not_name_the_token(self):
        for failure in (HTTPError("u", 500, "x", None, None), URLError("down"), TimeoutError()):
            with self.subTest(failure=failure), patch("runner.admission.github.open_no_redirect", side_effect=failure):
                with self.assertRaises(AdmissionError) as caught:
                    GitHub("example/project", "secret-token").pr(1)
                self.assertNotIn("secret-token", str(caught.exception))


class DropboxDownload(unittest.TestCase):
    def fetch(self, response=None, failure=None, token="synthetic-token"):
        with patch("runner.admission.github.open_no_redirect", side_effect=failure, return_value=response) as opened:
            try:
                return Dropbox(token, PATTERN).record(REF)
            finally:
                self.request = opened.call_args[0][0] if opened.call_args else None

    def test_a_missing_token_is_refused(self):
        with self.assertRaises(AdmissionError):
            Dropbox("", PATTERN)

    def test_a_reference_outside_the_profile_pattern_makes_no_request(self):
        with patch("runner.admission.github.open_no_redirect") as opened:
            for reference in ("local:/other/x.json", "dropbox:/example/x.json", "x"):
                with self.subTest(reference=reference), self.assertRaises(AdmissionError):
                    Dropbox("t", PATTERN).record(reference)
        opened.assert_not_called()

    def test_a_record_is_read_through_the_no_redirect_opener_with_the_path_after_the_colon(self):
        value = self.fetch(Response(b'{"ok": true}', download()))
        self.assertEqual(value, {"ok": True})
        self.assertEqual(json.loads(self.request.get_header("Dropbox-api-arg")), {"path": REF.partition(":")[2]})
        self.assertEqual(self.request.get_header("Authorization"), "Bearer synthetic-token")

    def test_a_rejected_download_is_a_refusal(self):
        for code in (400, 404, 409):
            with self.subTest(code=code), self.assertRaises(AdmissionError) as caught:
                self.fetch(failure=HTTPError("u", code, "not_found", None, None))
            self.assertNotIsInstance(caught.exception, AdmissionPending)

    def test_an_unreachable_dropbox_is_pending_not_a_refusal_or_a_pass(self):
        for failure in (URLError("down"), TimeoutError(), ConnectionResetError(),
                        HTTPError("u", 503, "x", None, None), HTTPError("u", 429, "x", None, None)):
            with self.subTest(failure=failure), self.assertRaises(AdmissionPending):
                self.fetch(failure=failure)

    def test_a_redirect_is_not_followed(self):
        redirect = HTTPError("u", 302, "Found", {"Location": "https://evil.example/"}, None)
        with self.assertRaises(AdmissionError):
            self.fetch(failure=redirect)

    def test_a_wrong_read_back_path_or_a_folder_or_an_oversize_record_is_refused(self):
        wrong = Response(b"{}", download(path="/example/other.json"))
        folder = Response(b"{}", download(**{".tag": "folder"}))
        big = Response(b'"' + b"x" * 131072 + b'"', download())
        for response in (wrong, folder, big):
            with self.subTest(), self.assertRaises(AdmissionError):
                self.fetch(response)


class ReadSet(unittest.TestCase):
    def test_the_same_value_reads_twice_and_a_changed_value_is_refused(self):
        values = iter([{"a": 1}, {"a": 1}, {"a": 2}])
        read, recheck = record_readset(lambda reference: next(values))
        read("r")
        recheck()
        with self.assertRaisesRegex(AdmissionError, "changed"):
            recheck()


if __name__ == "__main__":
    unittest.main()
