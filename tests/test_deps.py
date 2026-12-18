#!/usr/bin/env python3
"""Tests of src/deps.py without the network: versions, cooldown and the edits.

Run: python3 tests/test_deps.py
"""
import datetime
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import deps  # noqa: E402

NOW = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)


def rel(version, days_ago, **extra):
    return {"version": version, "published": NOW - datetime.timedelta(days=days_ago), **extra}


ENV = """# Pinned versions
TERRAFORM_VERSION=1.15.8

TERRAGRUNT_VERSION=1.1.3
TERRAGRUNT_SHA256=d5da6a66741f4ee752aa3b502b57e47fd6d5c178942861b2507f14f083e7606e
"""

YAML = """    env:
      GITLEAKS_VERSION: "8.30.1"
      GITLEAKS_SHA256: 551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
    steps:
      - run: fetch "$gh_dl/gitleaks/releases/download/v$GITLEAKS_VERSION/x.tgz"
"""

ROOT_HCL = """locals {
  account = read_terragrunt_config("account.hcl").locals

  versions = {
    azurerm = "5.4.0"
    azapi   = "2.12.0"

    # Only a unit that needs Microsoft Graph.
    msgraph = "0.6.0"
  }
}

generate "versions" {
  contents = templatefile("versions.tf.tmpl", local.versions)
}
"""

ACCOUNT_HCL = """locals {
  versions = {
    terraform   = ">= 1.13"
    routeros_os = "7.25"
    routeros    = "1.99.1"
  }
}
"""

TMPL = """terraform {
  required_providers {
    azurerm     = { source = "hashicorp/azurerm", version = "${azurerm}" }
    github = {
      source  = "integrations/github"
      version = "${github}"
    }
  }
}
"""

OLD = "3d3c42e5aac5ba805825da76410c181273ba90b1"
NEW = "a" * 40
WORKFLOW = f"""steps:
  - uses: actions/checkout@{OLD} # v7.0.1
  - uses: actions/checkout@{OLD} # v7.0.1 # zizmor: ignore[artipacked]
  - uses: actions/cache/restore@{"b" * 40} # v6.1.0
  - uses: bearclave/ci/.github/workflows/security.yml@v2
  - uses: bearclave/other/action@{"c" * 40} # v1.0.0
"""


class Versions(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(deps.parse("v1.2.3"), (1, 2, 3))
        self.assertEqual(deps.parse("1.26.902.1"), (1, 26, 902, 1))
        self.assertIsNone(deps.parse("v1.2.3-rc1"))
        self.assertIsNone(deps.parse("nightly"))

    def test_cooldown(self):
        same, major = deps.pick("1.0.0", [rel("1.1.0", 6), rel("1.0.5", 7)], NOW)
        self.assertEqual(same["version"], "1.0.5")
        self.assertIsNone(major)

    def test_same_major_and_newer_major(self):
        releases = [rel("1.2.0", 30), rel("2.0.0", 20), rel("2.1.0", 10), rel("1.3.0", 8), rel("0.9.0", 90)]
        same, major = deps.pick("1.1.0", releases, NOW)
        self.assertEqual(same["version"], "1.3.0")
        self.assertEqual(major["version"], "2.1.0")

    def test_nothing_newer(self):
        self.assertEqual(deps.pick("v7.0.1", [rel("v7.0.1", 100), rel("v6.1.0", 100)], NOW), (None, None))

    def test_prerelease_and_unknown_current(self):
        self.assertEqual(deps.pick("1.0.0", [rel("1.1.0-beta", 30)], NOW), (None, None))
        self.assertEqual(deps.pick("latest", [rel("1.1.0", 30)], NOW), (None, None))

    def test_when(self):
        self.assertEqual(deps.when("2026-11-05T12:50:25Z").year, 2026)
        self.assertEqual(deps.when("2026-11-19T09:21:39.1234567").tzinfo, datetime.timezone.utc)


class Tools(unittest.TestCase):
    def test_pins(self):
        self.assertEqual(deps.tool_pins(ENV), {"TERRAFORM": "1.15.8", "TERRAGRUNT": "1.1.3"})
        self.assertEqual(deps.tool_pins(YAML), {"GITLEAKS": "8.30.1"})

    def test_set_env(self):
        out = deps.set_tool(ENV, "TERRAGRUNT", "1.2.2", "f" * 64)
        self.assertIn("TERRAGRUNT_VERSION=1.2.2\n", out)
        self.assertIn("TERRAGRUNT_SHA256=" + "f" * 64 + "\n", out)
        self.assertIn("TERRAFORM_VERSION=1.15.8\n", out)
        out = deps.set_tool(ENV, "TERRAFORM", "1.17.2")
        self.assertIn("TERRAFORM_VERSION=1.17.2\n", out)
        self.assertEqual(out.count("\n"), ENV.count("\n"))

    def test_set_yaml_keeps_quotes_and_uses(self):
        out = deps.set_tool(YAML, "GITLEAKS", "8.31.0", "e" * 64)
        self.assertIn('GITLEAKS_VERSION: "8.31.0"\n', out)
        self.assertIn("GITLEAKS_SHA256: " + "e" * 64 + "\n", out)
        self.assertIn("v$GITLEAKS_VERSION/x.tgz", out)

    def test_missing_key(self):
        with self.assertRaises(KeyError):
            deps.set_tool(ENV, "TFLINT", "1.0.0", "a" * 64)

    def test_sha256_from_digest(self):
        up = deps.Upstream("")
        release = {"version": "1.2.2", "assets": [
            {"name": "terragrunt_linux_amd64", "digest": "sha256:" + "d" * 64, "browser_download_url": "x"}]}
        self.assertEqual(up.sha256("TERRAGRUNT", release), "d" * 64)
        self.assertIsNone(up.sha256("TERRAFORM", release))
        with self.assertRaises(LookupError):
            up.sha256("TRIVY", release)


class Providers(unittest.TestCase):
    def test_pins_exact_only(self):
        self.assertEqual(deps.provider_pins(ROOT_HCL), {"azurerm": "5.4.0", "azapi": "2.12.0", "msgraph": "0.6.0"})
        self.assertEqual(deps.provider_pins(ACCOUNT_HCL), {"routeros": "1.99.1"})
        self.assertEqual(deps.provider_pins("locals {}"), {})

    def test_set_provider(self):
        out = deps.set_provider(ROOT_HCL, "azurerm", "5.13.0")
        self.assertIn('azurerm = "5.13.0"', out)
        self.assertIn('azapi   = "2.12.0"', out)
        self.assertEqual(len(out), len(ROOT_HCL) + 1)
        with self.assertRaises(KeyError):
            deps.set_provider(ROOT_HCL, "github", "6.0.0")

    def test_sources(self):
        self.assertEqual(deps.provider_sources(TMPL), {"azurerm": "hashicorp/azurerm", "github": "integrations/github"})

    def test_module_bounds(self):
        text = 'terraform {\n  required_providers {\n    azurerm = { source = "hashicorp/azurerm", version = ">= 5.0" }\n' \
               '    azapi = {\n      source  = "Azure/azapi"\n      version = "~> 2.12"\n    }\n  }\n}\n'
        self.assertEqual(deps.module_bounds(text),
                         [("azurerm", "hashicorp/azurerm", ">= 5.0"), ("azapi", "Azure/azapi", "~> 2.12")])


class Actions(unittest.TestCase):
    def test_pins(self):
        self.assertEqual(deps.action_pins(WORKFLOW), {("actions/checkout", OLD, "v7.0.1"),
                                                      ("actions/cache", "b" * 40, "v6.1.0")})

    def test_set_action(self):
        out = deps.set_action(WORKFLOW, "actions/checkout", OLD, NEW, "v7.0.2")
        self.assertEqual(out.count(f"actions/checkout@{NEW} # v7.0.2"), 2)
        self.assertIn("v7.0.2 # zizmor: ignore[artipacked]", out)
        self.assertIn(f"actions/cache/restore@{'b' * 40} # v6.1.0", out)
        out = deps.set_action(WORKFLOW, "actions/cache", "b" * 40, NEW, "v6.2.0")
        self.assertIn(f"actions/cache/restore@{NEW} # v6.2.0", out)


class PlanRepo(unittest.TestCase):
    class FakeUp:
        def tool(self, name):
            return {"TERRAFORM": [rel("1.17.2", 20), rel("2.0.0", 30)],
                    "TERRAGRUNT": [rel("1.2.2", 10, assets=[
                        {"name": "terragrunt_linux_amd64", "digest": "sha256:" + "9" * 64},
                        {"name": "terragrunt_linux_arm64", "digest": "sha256:" + "8" * 64}])],
                    "TRIVY": [rel("0.74.0", 30, url="u", assets=[
                        {"name": "trivy_0.74.0_Linux-ARM64.tar.gz", "digest": "sha256:" + "7" * 64}])],
                    "TERRAFORM_DOCS": [rel("0.24.0", 90, assets=[
                        {"name": "terraform-docs-v0.24.0-linux-arm64.tar.gz", "digest": "sha256:" + "6" * 64}]),
                                       rel("0.25.0", 30)]}[name]

        def sha256(self, name, release, asset="asset"):
            return deps.Upstream.sha256(self, name, release, asset)

        def provider(self, source):
            return {"hashicorp/azurerm": [rel("5.13.0", 8), rel("5.14.0", 2)],
                    "Azure/azapi": [rel("2.12.0", 100)],
                    "microsoft/msgraph": [rel("1.0.0", 30)]}[source]

    def test_tools_and_providers(self):
        files = {".github/tool-versions.env": ENV, "root.hcl": ROOT_HCL,
                 "_common/templates/versions.tf.tmpl": TMPL.replace('azurerm     = {', 'azapi = { source = "Azure/azapi" }\n    azurerm     = {')}
        plan, originals = deps.plan_repo("iac-x", files.get, "tools", self.FakeUp(), NOW)
        changed = plan.changed(originals)
        self.assertEqual(sorted(changed), [".github/tool-versions.env", "root.hcl"])
        self.assertIn("TERRAFORM_VERSION=1.17.2", changed[".github/tool-versions.env"])
        self.assertIn("TERRAGRUNT_SHA256=" + "9" * 64 + "\nTERRAGRUNT_SHA256_ARM64=" + "8" * 64 + "\n",
                      changed[".github/tool-versions.env"])
        self.assertIn('azurerm = "5.13.0"', changed["root.hcl"])
        self.assertIn('msgraph = "0.6.0"', changed["root.hcl"])
        self.assertEqual([m[2] for m in plan.majors], ["2.0.0", "1.0.0"])
        body = deps.body(plan, "tools", [])
        for section in ("Why", "What changes", "Impact", "Verification", "Review", "Links"):
            self.assertIn(f"## {section}\n", body)
        self.assertLessEqual(len(deps.TITLES["tools"]), 72)
        self.assertLessEqual(len(deps.TITLES["actions"]), 72)

    def test_arm64_added_without_a_bump(self):
        env = ("TRIVY_VERSION=0.74.0\nTRIVY_SHA256=" + "a" * 64 + "\n\n"
               "TERRAFORM_DOCS_VERSION=0.24.0\nTERRAFORM_DOCS_SHA256=" + "b" * 64 + "\n")
        plan, originals = deps.plan_repo("terraform-modules", {".github/tool-versions.env": env}.get, "tools",
                                         self.FakeUp(), NOW)
        out = plan.changed(originals)[".github/tool-versions.env"]
        self.assertIn("TRIVY_VERSION=0.74.0\nTRIVY_SHA256=" + "a" * 64 + "\nTRIVY_SHA256_ARM64=" + "7" * 64 + "\n", out)
        # bump False: the checksum completed, 0.25.0 not proposed.
        self.assertIn("TERRAFORM_DOCS_VERSION=0.24.0\n", out)
        self.assertIn("TERRAFORM_DOCS_SHA256_ARM64=" + "6" * 64 + "\n", out)
        self.assertEqual(len(plan.changes), 2)
        # Complete already: nothing to do.
        plan, originals = deps.plan_repo("terraform-modules", {".github/tool-versions.env": out}.get, "tools",
                                         self.FakeUp(), NOW)
        self.assertEqual(plan.changed(originals), {})

    def test_set_arm64_yaml(self):
        text = "    env:\n      GH_VERSION: \"2.1.0\"\n      GH_SHA256: " + "a" * 64 + "\n      YQ_VERSION: x\n"
        out = deps.set_arm64(text, "GH", "b" * 64)
        self.assertIn("      GH_SHA256: " + "a" * 64 + "\n      GH_SHA256_ARM64: " + "b" * 64 + "\n      YQ_VERSION", out)
        self.assertIn("GH_SHA256_ARM64: " + "c" * 64, deps.set_tool(out, "GH", "2.2.0", "d" * 64, "c" * 64))

    def test_set_arm64_replaces(self):
        text = "X_SHA256=" + "a" * 64 + "\nX_SHA256_ARM64=" + "b" * 64 + "\n"
        self.assertEqual(deps.set_arm64(text, "X", "c" * 64), "X_SHA256=" + "a" * 64 + "\nX_SHA256_ARM64=" + "c" * 64 + "\n")
        with self.assertRaises(KeyError):
            deps.set_arm64("Y_VERSION=1\n", "Y", "c" * 64)

    def test_actions_only_in_ci(self):
        plan, originals = deps.plan_repo("iac-x", {}.get, "actions", self.FakeUp(), NOW, lambda: [])
        self.assertEqual(plan.changed(originals), {})


LOCK = """# This file is maintained automatically by "terraform init".

provider "registry.terraform.io/azure/azapi" {
  version     = "2.12.0"
  constraints = "2.12.0"
  hashes = [
    "h1:old=",
    "zh:old",
  ]
}

provider "registry.terraform.io/hashicorp/azurerm" {
  version     = "5.4.0"
  constraints = ">= 5.0.0, 5.4.0"
  hashes = [
    "h1:aaa=",
    "zh:bbb",
  ]
}
"""


class Locks(unittest.TestCase):
    def test_set_lock_moves_one_block(self):
        new = deps.set_lock(LOCK, "hashicorp/azurerm", "5.4.0", "5.15.0", ["h1:x=", "h1:y=", "zh:z"])
        self.assertIn('version     = "5.15.0"\n  constraints = ">= 5.0.0, 5.15.0"', new)
        self.assertIn('    "h1:x=",\n    "h1:y=",\n    "zh:z",\n  ]', new)
        self.assertNotIn("h1:aaa=", new)
        self.assertIn('version     = "2.12.0"', new)
        self.assertIn('"h1:old="', new)

    def test_set_lock_other_version_untouched(self):
        self.assertEqual(deps.set_lock(LOCK, "hashicorp/azurerm", "5.3.0", "5.15.0", ["h1:x="]), LOCK)

    def test_dirhash(self):
        import base64, hashlib, io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("terraform-provider-x_v1.0.0", b"binary")
            z.writestr("LICENSE", b"text")
        lines = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in
                        sorted([("LICENSE", b"text"), ("terraform-provider-x_v1.0.0", b"binary")]))
        want = "h1:" + base64.b64encode(hashlib.sha256(lines.encode()).digest()).decode()
        self.assertEqual(deps.dirhash(buf.getvalue()), want)


class UpstreamReleases(unittest.TestCase):
    def test_ip_allow_list_retried_without_token(self):
        from unittest import mock
        calls = []

        def request(method, url, token=""):
            calls.append(token)
            if token:
                raise deps.gh.ApiError("GET x: 403 Forbidden ... has an IP allow list enabled ...")
            return [{"tag_name": "v1.2.3", "published_at": "2026-12-01T00:00:00Z", "assets": []}]

        with mock.patch.object(deps.gh, "request", side_effect=request):
            out = deps.Upstream("t").github("aquasecurity/trivy")
        self.assertEqual(calls, ["t", ""])
        self.assertEqual(out[0]["version"], "1.2.3")

    def test_other_errors_raised(self):
        from unittest import mock
        with mock.patch.object(deps.gh, "request", side_effect=deps.gh.ApiError("GET x: 401 Unauthorized")):
            with self.assertRaises(deps.gh.ApiError):
                deps.Upstream("t").github("aquasecurity/trivy")


class ModulesRef(unittest.TestCase):
    def test_read_and_set(self):
        text = 'locals {\n  modules     = "git::ssh://x"\n  modules_ref = "v8.0.0"\n}\n'
        self.assertEqual(deps.modules_ref(text), "v8.0.0")
        self.assertIn('modules_ref = "v8.2.0"', deps.set_modules_ref(text, "v8.2.0"))
        self.assertIsNone(deps.modules_ref("locals {}"))


class PlanTerragrunt(unittest.TestCase):
    class FakeUp:
        token = "t"

        def tool(self, name):
            return []

        def provider(self, source):
            return {"hashicorp/azurerm": [rel("5.15.0", 30)]}[source]

        def lock_hashes(self, source, version):
            return ["h1:new=", "zh:new"]

        def github(self, repo):
            return [{"version": "8.2.0", "tag": "v8.2.0", "published": NOW, "url": None},
                    {"version": "9.0.0", "tag": "v9.0.0", "published": NOW, "url": None}]

        def modules(self, tag):
            return {"key-vault": "modules/azure/key-vault/schema.json"}

    def test_providers_locks_modules_and_schemas(self):
        from unittest import mock
        account = 'locals {\n  modules_ref = "v8.0.0"\n  versions = {\n    azurerm = "5.4.0"\n  }\n}\n'
        files = {"account.hcl": account, "_common/templates/versions.tf.tmpl":
                 'azurerm = { source = "hashicorp/azurerm" }',
                 "infrastructure/a/.terraform.lock.hcl": LOCK,
                 ".github/schemas/key-vault.schema.json": "{}"}
        with mock.patch.object(deps.gh, "file_text", return_value='{"new": 1}'):
            plan, originals = deps.plan_repo("iac-x", files.get, "tools", self.FakeUp(), NOW,
                                             tree=lambda: list(files))
        changed = plan.changed(originals)
        self.assertEqual(sorted(changed), [".github/schemas/key-vault.schema.json", "account.hcl",
                                           "infrastructure/a/.terraform.lock.hcl"])
        self.assertIn('modules_ref = "v8.2.0"', changed["account.hcl"])
        self.assertIn('azurerm = "5.15.0"', changed["account.hcl"])
        self.assertIn('"h1:new="', changed["infrastructure/a/.terraform.lock.hcl"])
        self.assertEqual(changed[".github/schemas/key-vault.schema.json"], '{"new": 1}')
        self.assertIn("v9.0.0", [m[2] for m in plan.majors])


class CompleteLocks(unittest.TestCase):
    class FakeUp:
        def lock_hashes(self, source, version):
            return {"azure/azapi": ["h1:arm=", "h1:mac=", "h1:old=", "zh:old"],
                    "hashicorp/azurerm": ["h1:x=", "h1:y=", "h1:z=", "zh:other"]}[source]

    def test_missing_platform_added_foreign_hashes_kept(self):
        plan, originals = deps.Plan("iac-x"), {}
        deps.plan_locks(plan, {"a/.terraform.lock.hcl": LOCK}.get, ["a/.terraform.lock.hcl"], self.FakeUp(), originals)
        out = plan.changed(originals)["a/.terraform.lock.hcl"]
        self.assertIn('    "h1:arm=",\n    "h1:mac=",\n    "h1:old=",\n    "zh:old",\n  ]', out)
        self.assertIn('version     = "2.12.0"\n  constraints = "2.12.0"', out)
        # azurerm's hashes are not among the Registry's: left alone, with a note.
        self.assertIn('"h1:aaa="', out)
        self.assertEqual(len(plan.notes), 1)
        self.assertEqual(plan.changes, [("azure/azapi (`.terraform.lock.hcl`, 1 units): all platforms",
                                         "2.12.0", "2.12.0", None)])

    def test_three_h1_without_linux_arm64_completed(self):
        lock = ('provider "registry.terraform.io/azure/azapi" {\n  version     = "2.12.0"\n'
                '  constraints = "2.12.0"\n  hashes = [\n    "h1:amd64mac=",\n    "h1:mac=",\n'
                '    "h1:old=",\n    "zh:old",\n  ]\n}\n')
        plan, originals = deps.Plan("iac-x"), {}
        deps.plan_locks(plan, {"a/.terraform.lock.hcl": lock}.get, ["a/.terraform.lock.hcl"], self.FakeUp(), originals)
        out = plan.changed(originals)["a/.terraform.lock.hcl"]
        self.assertIn('    "h1:amd64mac=",\n    "h1:arm=",\n    "h1:mac=",\n    "h1:old=",\n    "zh:old",\n', out)

    def test_complete_block_untouched(self):
        lock = ('provider "registry.terraform.io/azure/azapi" {\n  version     = "2.12.0"\n'
                '  constraints = "2.12.0"\n  hashes = [\n    "h1:arm=",\n    "h1:mac=",\n'
                '    "h1:old=",\n    "zh:old",\n  ]\n}\n')
        plan, originals = deps.Plan("iac-x"), {}
        deps.plan_locks(plan, {"a/.terraform.lock.hcl": lock}.get, ["a/.terraform.lock.hcl"], self.FakeUp(), originals)
        self.assertEqual(plan.changed(originals), {})
        self.assertEqual(plan.changes, [])

    def test_completed_without_a_provider_bump(self):
        class Up(self.FakeUp):
            token = "t"

            def tool(self, name):
                return []

            def provider(self, source):
                return []

        files = {"account.hcl": 'locals {\n  versions = {\n    azapi = "2.12.0"\n  }\n}\n',
                 "_common/templates/versions.tf.tmpl": 'azapi = { source = "azure/azapi" }',
                 "infrastructure/a/.terraform.lock.hcl": LOCK}
        plan, originals = deps.plan_repo("iac-x", files.get, "tools", Up(), NOW, tree=lambda: list(files))
        self.assertIn('"h1:arm="', plan.changed(originals)["infrastructure/a/.terraform.lock.hcl"])

    def test_lock_blocks(self):
        self.assertEqual(deps.lock_blocks(LOCK), [("azure/azapi", "2.12.0", ["h1:old=", "zh:old"]),
                                                  ("hashicorp/azurerm", "5.4.0", ["h1:aaa=", "zh:bbb"])])


if __name__ == "__main__":
    unittest.main()
