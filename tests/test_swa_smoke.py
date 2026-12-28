"""The smoke test after a website deployment, run as the workflow runs it, with a fake curl."""

import os
import pathlib
import subprocess
import tempfile
import textwrap
import unittest

FRAGMENT = pathlib.Path(__file__).parents[1] / "templates/_fragments/swa-deploy-steps.yml"

# Answers from the files in $FAKE: `front`, `own` and `foreign` hold one code per
# line, the last one stays. Every call to the API is logged with its headers.
CURL = """#!/usr/bin/env bash
next() { code=$(head -n1 "$FAKE/$1"); [ "$(wc -l <"$FAKE/$1")" -le 1 ] || sed -i.bak 1d "$FAKE/$1"; printf '%s' "$code"; }
args="$*"
case $args in
  *"-X POST"*) echo "$args" >>"$FAKE/calls"
    case $args in *"Origin: https://example.com "*) next foreign ;; *) next own ;; esac ;;
  *) while [ $# -gt 0 ]; do [ "$1" != -D ] || printf 'x-robots-tag: noindex\\r\\n' >"$2"; shift; done; next front ;;
esac
"""


def step(name):
    """The `run` of one step of the fragment, without a YAML parser (standard library only)."""
    block = FRAGMENT.read_text(encoding="utf-8").split(f"- name: {name}\n", 1)[1]
    return textwrap.dedent(block.split("  run: |\n", 1)[1].split("\n- ", 1)[0].split("\n#", 1)[0])


class SmokeTest(unittest.TestCase):
    def run_step(self, own="204", foreign="403", function=True, api=True, path="/api/v", front="200", url=""):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / "bin").mkdir()
            for name, body in (("curl", CURL), ("sleep", "#!/bin/sh\n")):
                (tmp / "bin" / name).write_text(body, encoding="utf-8")
                (tmp / "bin" / name).chmod(0o755)
            for name, codes in (("front", front), ("own", own), ("foreign", foreign)):
                (tmp / name).write_text(codes.replace(" ", "\n") + "\n", encoding="utf-8")
            (tmp / "site" / ("api/v" if api else "app")).mkdir(parents=True)
            if api and function:
                (tmp / "site/api/v/function.json").write_text("{}", encoding="utf-8")
            env = {
                **os.environ, "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}", "FAKE": str(tmp),
                "RUNNER_TEMP": str(tmp), "GITHUB_STEP_SUMMARY": str(tmp / "summary"),
                "SITE_URL": url, "DEPLOYED": "https://site-pr1.westeurope.4.azurestaticapps.net",
                "NOINDEX": "true", "API_SMOKE_PATH": path,
            }
            done = subprocess.run(["bash", "-c", step("Smoke test")], env=env, capture_output=True, text=True, check=False)
            calls = tmp / "calls"
            return done, calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []

    def test_healthy_api(self):
        done, calls = self.run_step()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(calls), 6)
        for call in calls:
            self.assertIn("DNT: 1", call)
            self.assertTrue(call.endswith("https://site-pr1.westeurope.4.azurestaticapps.net/api/v"), call)
        self.assertIn("Origin: https://site-pr1.westeurope.4.azurestaticapps.net ", calls[0])

    def test_url_of_staging_or_production(self):
        for path in ("/api/v", "api/v"):
            done, calls = self.run_step(url="https://example.cz/", path=path)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("Origin: https://example.cz ", calls[0])
            self.assertTrue(calls[0].endswith(" https://example.cz/api/v"), calls[0])

    def test_url_without_a_scheme_says_why(self):
        done, _ = self.run_step(url="example.cz/")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not an absolute URL", done.stdout)

    def test_previous_build_answers_first(self):
        done, _ = self.run_step(own="204 204 403")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)

    def test_api_refuses_its_own_site(self):
        done, _ = self.run_step(own="403")
        self.assertEqual(done.returncode, 1)
        self.assertIn("::error title=smoke test::", done.stdout)

    def test_api_accepts_a_foreign_site(self):
        self.assertEqual(self.run_step(foreign="204")[0].returncode, 1)

    def test_unreachable_api(self):
        self.assertEqual(self.run_step(own="000", foreign="000")[0].returncode, 1)

    def test_cold_api_is_retried(self):
        done, calls = self.run_step(own="503 403 204", foreign="503 403")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(calls), 10)

    def test_no_api_or_empty_path_is_not_checked(self):
        for case in ({"api": False}, {"path": ""}):
            done, calls = self.run_step(own="403", **case)
            self.assertEqual((done.returncode, calls), (0, []), done.stdout + done.stderr)
            self.assertNotIn("::warning", done.stdout)

    def test_missing_function_warns(self):
        done, calls = self.run_step(own="403", function=False)
        self.assertEqual((done.returncode, calls), (0, []), done.stdout + done.stderr)
        self.assertIn("::warning title=smoke test::", done.stdout)

    def test_front_page_still_decides_first(self):
        done, calls = self.run_step(front="404")
        self.assertEqual((done.returncode, calls), (1, []))


class DeploymentUrl(unittest.TestCase):
    def test_the_url_is_read_from_both_streams(self):
        self.assertIn('2>&1 | tee "$RUNNER_TEMP/deploy.log"', step("Deploy"))


if __name__ == "__main__":
    unittest.main()
