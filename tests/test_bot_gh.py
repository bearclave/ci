"""Check the release gate without network access or App credentials."""
import pathlib
import runpy
import subprocess
import unittest
from unittest.mock import patch

preflight = runpy.run_path(str(pathlib.Path(__file__).resolve().parents[1] / "tools/bot-gh.py"))["module_preflight"]
ARGS = ["-R", "bearclave/iac-home", "--head", "fix/test"]


class ModuleTagTest(unittest.TestCase):
    @patch("subprocess.run")
    def test_other_repository(self, run):
        preflight(["-R", "bearclave/ci"])
        run.assert_not_called()

    @patch("subprocess.run")
    def test_missing_or_published_tag(self, run):
        for code in (1, 0):
            run.side_effect = [
                subprocess.CompletedProcess([], 0, '  modules_ref = "v8.1.2"'),
                subprocess.CompletedProcess([], code),
            ]
            if code:
                with self.assertRaisesRegex(SystemExit, "v8.1.2"):
                    preflight(ARGS)
            else:
                preflight(ARGS)
            self.assertIn("refs%2Fheads%2Ffix%2Ftest", run.call_args_list[-2].args[0][2])
            self.assertTrue(run.call_args.args[0][-1].endswith("/git/ref/tags/v8.1.2"))

    @patch("subprocess.run")
    def test_unpinned(self, run):
        run.return_value.stdout = 'modules_ref = "main"'
        with self.assertRaisesRegex(SystemExit, "release tag"):
            preflight(ARGS)
