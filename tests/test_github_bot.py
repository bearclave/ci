"""Tests of the retries of src/github_bot.py request."""
import email.message
import io
import pathlib
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import github_bot as gh  # noqa: E402


def http_error(code: int, retry_after: str = "") -> urllib.error.HTTPError:
    headers = email.message.Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://x", code, "err", headers, io.BytesIO(b"body"))


class Ok:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b'{"ok": 1}'


class Retries(unittest.TestCase):
    def test_rate_limit_waits_and_retries(self):
        with mock.patch.object(gh.urllib.request, "urlopen", side_effect=[http_error(429, "7"), Ok()]), \
                mock.patch.object(gh.time, "sleep") as sleep:
            self.assertEqual(gh.request("GET", "https://registry.example/x"), {"ok": 1})
        sleep.assert_called_once_with(7)

    def test_rate_limit_without_header_and_long_wait_capped(self):
        with mock.patch.object(gh.urllib.request, "urlopen",
                               side_effect=[http_error(429), http_error(429, "3600"), Ok()]), \
                mock.patch.object(gh.time, "sleep") as sleep:
            gh.request("GET", "https://registry.example/x")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [15, 60])

    def test_rate_limit_gives_up_after_three(self):
        with mock.patch.object(gh.urllib.request, "urlopen", side_effect=[http_error(429)] * 3), \
                mock.patch.object(gh.time, "sleep"):
            with self.assertRaises(gh.ApiError):
                gh.request("GET", "https://registry.example/x")

    def test_client_error_not_retried(self):
        with mock.patch.object(gh.urllib.request, "urlopen", side_effect=[http_error(403)]) as urlopen, \
                mock.patch.object(gh.time, "sleep") as sleep:
            with self.assertRaises(gh.ApiError):
                gh.request("GET", "https://registry.example/x")
        self.assertEqual(urlopen.call_count, 1)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
