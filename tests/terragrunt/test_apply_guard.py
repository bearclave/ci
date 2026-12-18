#!/usr/bin/env python3
"""Tests of src/terragrunt/apply-guard.sh and plan-deletes.py, with a fake terraform.

Run: python3 -m unittest discover -s tests
"""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src" / "terragrunt"
spec = importlib.util.spec_from_file_location("plan_deletes", SRC / "plan-deletes.py")
plan_deletes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan_deletes)

# A terraform that writes the plan of $FAKE_PLAN, shows it and logs every call.
FAKE = """#!/usr/bin/env bash
set -euo pipefail
echo "$*" >>"$FAKE_LOG"
case "$1" in
  plan)
    for a in "$@"; do case "$a" in -out=*) cp "$FAKE_PLAN" "${a#-out=}" ;; esac; done
    echo "Warning: Check block assertion failed"
    echo "Plan: 0 to add, 0 to change, 1 to destroy."
    ;;
  show) cat "${@: -1}" ;;
esac
"""


def change(address, *actions):
    return {"address": address, "change": {"actions": list(actions)}}


class PlanDeletes(unittest.TestCase):
    def test_delete_and_replace(self):
        plan = {"resource_changes": [change("a", "no-op"), change("b", "delete"),
                                     change("c", "delete", "create"), change("d", "update")]}
        self.assertEqual(plan_deletes.deletes(plan), ["b", "c"])

    def test_nothing(self):
        self.assertEqual(plan_deletes.deletes({}), [])


class Guard(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        for name in ("apply-guard.sh", "plan-deletes.py"):
            shutil.copy(SRC / name, bin_dir / name)
        fake = bin_dir / "terraform"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.log = self.dir / "log"
        self.env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", TF_REAL=str(fake),
                        FAKE_LOG=str(self.log), FAKE_PLAN=str(self.dir / "plan.json"), TMPDIR=str(self.dir))
        self.env.pop("DESTROY_ALLOWED", None)
        self.guard = str(bin_dir / "apply-guard.sh")

    def run_guard(self, plan, *args, allowed=None):
        (self.dir / "plan.json").write_text(json.dumps(plan))
        env = dict(self.env)
        if allowed is not None:
            env["DESTROY_ALLOWED"] = allowed
        return subprocess.run([self.guard, *args], env=env, capture_output=True, text=True)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_other_commands_pass_through(self):
        r = self.run_guard({}, "output", "-json")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.calls(), ["output -json"])

    def test_apply_without_deletes(self):
        r = self.run_guard({"resource_changes": [change("a", "create")]},
                           "apply", "-auto-approve", "-input=false", "-lock-timeout=5m", "-no-color")
        self.assertEqual(r.returncode, 0, r.stderr)
        plan, show, apply = self.calls()
        self.assertTrue(plan.startswith("plan -input=false -lock-timeout=5m -no-color -out="))
        self.assertNotIn("auto-approve", plan)
        self.assertTrue(show.startswith("show -json "))
        self.assertRegex(apply, r"^apply -input=false -lock-timeout=5m -no-color \S+/plan$")
        # The plan's check warnings stay out of the apply log, its summary shows.
        self.assertNotIn("Check block", r.stdout)
        self.assertIn("Plan: 0 to add", r.stdout)

    def test_delete_refused_without_approval(self):
        for allowed in (None, "false", ""):
            r = self.run_guard({"resource_changes": [change("x.y", "delete", "create")]}, "apply", allowed=allowed)
            self.assertEqual(r.returncode, 1)
            self.assertIn("x.y", r.stderr)
            self.assertFalse(any(c.startswith("apply") for c in self.calls()))

    def test_delete_with_approval(self):
        r = self.run_guard({"resource_changes": [change("x.y", "delete")]}, "apply", allowed="true")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.calls()[-1].startswith("apply -input=false "))

    def test_saved_plan_removed(self):
        for allowed in ("true", None):
            self.run_guard({"resource_changes": [change("x.y", "delete")]}, "apply", allowed=allowed)
            self.assertEqual(list(self.dir.glob("apply-guard.*")), [])

    def test_destroy_plans_a_destroy(self):
        r = self.run_guard({"resource_changes": [change("x.y", "delete")]}, "destroy", "-auto-approve")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(self.calls()[0].startswith("plan -input=false -destroy -out="))

    def test_destroy_of_an_empty_state(self):
        r = self.run_guard({}, "destroy", "-auto-approve")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_positional_argument_refused(self):
        r = self.run_guard({}, "apply", "saved.tfplan")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
