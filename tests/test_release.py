#!/usr/bin/env python3
"""Tests of src/release.py: what a merge on main releases, without GitHub.

Run: python3 -m unittest discover -s tests
"""
import io
import os
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import github_bot as gh  # noqa: E402
import release  # noqa: E402

SHA = "a" * 40
OLD = "b" * 40


class FakeGitHub:
    """GET answers of the API by path (a key ending in / by prefix); NotFound for anything else."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls = []

    def __call__(self, method, path, token="", payload=None, **_):
        self.calls.append((method, path, payload))
        if method != "GET":
            return {"sha": "c" * 40, "html_url": "https://github.com/x/releases/1"}
        if path in self.answers:
            return self.answers[path]
        for prefix, answer in self.answers.items():
            if prefix.endswith("/") and path.startswith(prefix):
                return answer
        raise gh.NotFound(path)


def compare(status):
    return {"status": status}


class Plan(unittest.TestCase):
    def test_new_release_in_a_module_repository(self):
        fake = FakeGitHub({"/repos/bearclave/terraform-modules/compare/": compare("identical")})
        with mock.patch.object(gh, "request", fake):
            todo = release.plan("bearclave/terraform-modules", SHA, "v8.2.0", "t")
        self.assertEqual(todo, {"tag": "v8.2.0", "release": "v8.2.0", "major": None})

    def test_ci_moves_the_major_tag_forward(self):
        fake = FakeGitHub({
            f"/repos/bearclave/ci/compare/{SHA}...main": compare("identical"),
            "/repos/bearclave/ci/git/ref/tags/v2": {"object": {"type": "commit", "sha": OLD}},
            f"/repos/bearclave/ci/compare/{OLD}...{SHA}": compare("ahead"),
        })
        with mock.patch.object(gh, "request", fake):
            todo = release.plan("bearclave/ci", SHA, "v2.15.0", "t")
        self.assertEqual(todo["major"], "v2")

    def test_major_tag_never_moves_back(self):
        fake = FakeGitHub({
            f"/repos/bearclave/ci/compare/{SHA}...main": compare("ahead"),
            "/repos/bearclave/ci/git/ref/tags/v2": {"object": {"type": "commit", "sha": OLD}},
            f"/repos/bearclave/ci/compare/{OLD}...{SHA}": compare("behind"),
        })
        with mock.patch.object(gh, "request", fake), self.assertRaises(release.Refused):
            release.plan("bearclave/ci", SHA, "v2.15.0", "t")

    def test_existing_tag_elsewhere_is_refused(self):
        fake = FakeGitHub({
            "/repos/bearclave/office-templates/compare/": compare("identical"),
            "/repos/bearclave/office-templates/git/ref/tags/v1.0.0": {"object": {"type": "commit", "sha": OLD}},
        })
        with mock.patch.object(gh, "request", fake), self.assertRaises(release.Refused):
            release.plan("bearclave/office-templates", SHA, "v1.0.0", "t")

    def test_rerun_is_a_no_op(self):
        fake = FakeGitHub({
            "/repos/bearclave/terraform-modules/compare/": compare("identical"),
            "/repos/bearclave/terraform-modules/git/ref/tags/v8.2.0": {"object": {"type": "commit", "sha": SHA}},
            "/repos/bearclave/terraform-modules/releases/tags/v8.2.0": {"tag_name": "v8.2.0"},
        })
        with mock.patch.object(gh, "request", fake):
            todo = release.plan("bearclave/terraform-modules", SHA, "v8.2.0", "t")
        self.assertEqual(todo, {"tag": None, "release": None, "major": None})

    def test_commit_not_on_main_is_refused(self):
        fake = FakeGitHub({"/repos/bearclave/ci/compare/": compare("diverged")})
        with mock.patch.object(gh, "request", fake), self.assertRaises(release.Refused):
            release.plan("bearclave/ci", SHA, "v2.15.0", "t")


class Main(unittest.TestCase):
    def run_main(self, version, bump):
        env = {"GITHUB_REPOSITORY": "bearclave/ci", "GITHUB_SHA": SHA, "VERSION": version, "BUMP": bump}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(gh, "Bot") as bot, \
                redirect_stdout(out):
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
            code = release.main([])
        return code, out.getvalue(), bot

    def test_nothing_to_release(self):
        code, out, bot = self.run_main("", "none")
        self.assertEqual(code, 0)
        self.assertIn("No release", out)
        bot.assert_not_called()

    def test_major_is_left_to_the_owner(self):
        code, out, bot = self.run_main("v3.0.0", "major")
        self.assertEqual(code, 0)
        self.assertIn("release.sh", out)
        self.assertIn("move-major-tag.sh v3.0.0", out)
        bot.assert_not_called()


if __name__ == "__main__":
    unittest.main()
