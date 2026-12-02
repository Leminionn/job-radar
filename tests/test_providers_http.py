import _support

import unittest
import urllib.error
from unittest.mock import Mock

from job_radar.http import FetchError, request_json
from job_radar.models import Board
from job_radar.providers import ashby, greenhouse, lever


class ProviderParserTests(unittest.TestCase):
    def test_greenhouse_fixture(self):
        board = Board("greenhouse", "acme", "Acme")
        jobs = greenhouse.parse_jobs(_support.fixture("greenhouse.json"), board)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_id, "12345")
        self.assertEqual(jobs[0].location, "Ho Chi Minh City, Vietnam")
        self.assertEqual(jobs[0].description, "Build Python and SQL services.")
        self.assertIsNone(jobs[0].posted_at)

    def test_lever_fixture(self):
        board = Board("lever", "acme", "Acme")
        jobs = lever.parse_jobs(_support.fixture("lever.json"), board)
        self.assertEqual(jobs[0].employment_type, "Internship")
        self.assertEqual(jobs[0].apply_url, "https://jobs.lever.co/acme/posting-1/apply")
        self.assertEqual(jobs[0].posted_at.year, 2026)
        self.assertIsNone(jobs[0].remote)

    def test_ashby_fixture(self):
        board = Board("ashby", "acme", "Acme")
        jobs = ashby.parse_jobs(_support.fixture("ashby.json"), board)
        self.assertFalse(jobs[0].remote)
        self.assertEqual(jobs[0].posted_at.year, 2026)
        self.assertEqual(jobs[0].source_id, "ashby-id-1")

    def test_malformed_provider_payload_is_not_successful_empty_result(self):
        with self.assertRaises(ValueError):
            greenhouse.parse_jobs({"jobs": None}, Board("greenhouse", "acme", "Acme"))


class HttpGuardTests(unittest.TestCase):
    def test_non_allowlisted_host_is_blocked_without_opening(self):
        opener = Mock()
        with self.assertRaises(FetchError):
            request_json("https://example.com/jobs", {"api.ashbyhq.com"}, opener=opener)
        opener.assert_not_called()

    def test_oversized_response_is_rejected(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, size):
                return b"x" * size

        with self.assertRaisesRegex(FetchError, "exceeds"):
            request_json(
                "https://api.ashbyhq.com/jobs",
                {"api.ashbyhq.com"},
                max_bytes=8,
                opener=lambda *_args, **_kwargs: Response(),
            )

    def test_retries_temporary_server_error_only(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        response.read.return_value = b'{"ok": true}'
        calls = []

        def opener(*_args, **_kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.HTTPError("url", 503, "busy", {}, None)
            return response

        sleeps = []
        result = request_json(
            "https://api.ashbyhq.com/jobs",
            {"api.ashbyhq.com"},
            retries=1,
            opener=opener,
            sleep=sleeps.append,
        )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [0.25])

    def test_forbidden_response_is_not_retried(self):
        calls = []

        def opener(*_args, **_kwargs):
            calls.append(1)
            raise urllib.error.HTTPError("url", 403, "forbidden", {}, None)

        with self.assertRaisesRegex(FetchError, "HTTP 403"):
            request_json(
                "https://api.ashbyhq.com/jobs",
                {"api.ashbyhq.com"},
                retries=3,
                opener=opener,
                sleep=lambda _delay: self.fail("403 must not be retried"),
            )
        self.assertEqual(len(calls), 1)

    def test_redirect_is_not_retried_or_followed(self):
        calls = []

        def opener(*_args, **_kwargs):
            calls.append(1)
            raise urllib.error.HTTPError(
                "https://api.ashbyhq.com/jobs", 302, "redirect",
                {"Location": "https://example.com/collect"}, None,
            )

        with self.assertRaisesRegex(FetchError, "HTTP 302"):
            request_json(
                "https://api.ashbyhq.com/jobs",
                {"api.ashbyhq.com"},
                retries=3,
                opener=opener,
                sleep=lambda _delay: self.fail("redirect must not be retried"),
            )
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
