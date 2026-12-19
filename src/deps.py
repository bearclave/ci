#!/usr/bin/env python3
"""Keeps the pinned tools, Terraform providers and actions current.

Run quarterly by .github/workflows/deps.yml as the GitHub App
bearclave-bot (see github_bot.py). Dependabot reads none of these pins, or
(the actions of this repository) bumps the generated workflows instead of
templates/:

  tools      NAME_VERSION / NAME_SHA256 in .github/tool-versions.env of every
             repository, and the security tools in templates/security.yml;
             NAME_SHA256_ARM64 for the tools a runner of the Mac mini
             installs (install-tools.sh), added where it is missing
  providers  the exact versions in `versions = { ... }` of root.hcl or
             account.hcl (Terragrunt repositories), with the provider's
             block in every .terraform.lock.hcl (hashes of linux_amd64,
             darwin_arm64 and linux_arm64, as `terraform providers lock`
             writes them), and the blocks that lack a platform completed;
             module lower bounds (`>= 5.0`) are only reported
  modules    modules_ref in account.hcl: the newest vX.Y.Z of
             terraform-modules of the same major (no cooldown: our own
             releases), with the copies in .github/schemas/
  actions    `uses: owner/repo@<sha> # vX.Y.Z` in templates/ and the
             workflows of this repository that are not generated; then
             tools/build.py writes the generated ones

A new version is proposed when it is a release (no pre-release), at least
COOLDOWN_DAYS old - a compromised release is usually pulled within days -
and of the same major version. A newer major is only listed in the pull
request: it is its own pull request, by hand, with the upgrade guide. The
sha256 of a tool comes from the release asset's `digest`, or from
downloading the asset when GitHub has none.

One pull request per repository and scope, from branch deps/<scope>,
assigned to the owner and labelled type:deps; the owner approves and
merges. A pull request still open on that branch is left alone: nothing
new is proposed there until it is merged or closed.

Usage: deps.py [--scope all|tools|actions] [--dry-run] [--repo NAME ...]

  --scope tools    tools, providers and modules_ref
  --scope actions  actions of this repository
  --dry-run        read only and print the changes as diffs; reads with
                   GH_TOKEN when it is set, else as the bot
  --repo NAME      only these repositories (repeatable)
"""
import base64
import datetime
import difflib
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.parse
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import github_bot as gh  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
THIS_REPO = "ci"
COOLDOWN_DAYS = 7
GH_DL = "https://github.com"
# NAME of NAME_VERSION -> where its releases are, and the asset whose sha256
# is pinned ({v}: the version without the v). No asset: only the version.
# asset_arm64: the linux arm64 asset, pinned as NAME_SHA256_ARM64 (the Mac
# mini runner, install-tools.sh). bump False: only the checksums are kept
# complete, a new version is proposed by hand.
TOOLS = {
    "TERRAFORM": {"github": "hashicorp/terraform"},
    "TERRAGRUNT": {"github": "gruntwork-io/terragrunt", "asset": "terragrunt_linux_amd64",
                   "asset_arm64": "terragrunt_linux_arm64"},
    "TRIVY": {"github": "aquasecurity/trivy", "asset": "trivy_{v}_Linux-64bit.tar.gz",
              "asset_arm64": "trivy_{v}_Linux-ARM64.tar.gz"},
    "TFLINT": {"github": "terraform-linters/tflint", "asset": "tflint_linux_amd64.zip",
               "asset_arm64": "tflint_linux_arm64.zip"},
    # A new terraform-docs changes the README tables of every module, so its
    # bump is a pull request of its own with the tables regenerated.
    "TERRAFORM_DOCS": {"github": "terraform-docs/terraform-docs",
                       "asset": "terraform-docs-v{v}-linux-amd64.tar.gz",
                       "asset_arm64": "terraform-docs-v{v}-linux-arm64.tar.gz", "bump": False},
    "GITLEAKS": {"github": "gitleaks/gitleaks", "asset": "gitleaks_{v}_linux_x64.tar.gz",
                 "asset_arm64": "gitleaks_{v}_linux_arm64.tar.gz"},
    "ACTIONLINT": {"github": "rhysd/actionlint", "asset": "actionlint_{v}_linux_amd64.tar.gz",
                   "asset_arm64": "actionlint_{v}_linux_arm64.tar.gz"},
    "ZIZMOR": {"github": "zizmorcore/zizmor", "asset": "zizmor-x86_64-unknown-linux-gnu.tar.gz",
               "asset_arm64": "zizmor-aarch64-unknown-linux-gnu.tar.gz"},
    "SHELLCHECK": {"github": "koalaman/shellcheck", "asset": "shellcheck-v{v}.linux.x86_64.tar.gz",
                   "asset_arm64": "shellcheck-v{v}.linux.aarch64.tar.gz"},
    # gh and yq of a self-hosted runner (templates/_fragments/self-hosted-cli.yml).
    "GH": {"github": "cli/cli", "asset": "gh_{v}_linux_amd64.tar.gz", "asset_arm64": "gh_{v}_linux_arm64.tar.gz"},
    "YQ": {"github": "mikefarah/yq", "asset": "yq_linux_amd64", "asset_arm64": "yq_linux_arm64"},
}
# Providers whose source is not in _common/templates/*.tmpl (a unit
# generates it itself).
PROVIDER_SOURCES = {"msgraph": "microsoft/msgraph"}

TOOL_FILES = (".github/tool-versions.env",)
PROVIDER_FILES = ("root.hcl", "account.hcl")
SOURCE_FILES = ("_common/templates/versions.tf.tmpl",)
CI_TOOL_FILES = ("templates/security.yml", "templates/_fragments/self-hosted-cli.yml")
LOCK_FILE = ".terraform.lock.hcl"
# The platforms whose h1 hash a lock file carries (toolchain.md): GitHub's
# runners and the NAS, the Mac, the Mac mini runner. Terraform checks a
# provider from terragrunt's provider cache against the h1 hashes only.
LOCK_PLATFORMS = (("linux", "amd64"), ("darwin", "arm64"), ("linux", "arm64"))
MODULES_REPOSITORY = "terraform-modules"
SCHEMAS = ".github/schemas/"


# --- versions ------------------------------------------------------------------

STABLE = re.compile(r"^v?(\d+(?:\.\d+)+)$")


def parse(version: str):
    """(1, 2, 3) of a release version, else None (pre-releases, other tags)."""
    m = STABLE.match(version.strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def when(text: str) -> datetime.datetime:
    text = text.strip().replace("Z", "+00:00")
    text = re.sub(r"\.(\d{6})\d+", r".\1", text)  # PSGallery: 7 decimal places
    d = datetime.datetime.fromisoformat(text)
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def pick(current: str, releases: list, now: datetime.datetime, cooldown: int = COOLDOWN_DAYS):
    """(newest of the same major, newest of a newer major) - each a release
    dict or None - among releases ({"version", "published"} at least) that
    are newer than current and at least cooldown days old."""
    cur = parse(current)
    if cur is None:
        return None, None
    ready = [r for r in releases
             if parse(r["version"]) and r.get("published")
             and now - r["published"] >= datetime.timedelta(days=cooldown)
             and parse(r["version"]) > cur]
    same = [r for r in ready if parse(r["version"])[0] == cur[0]]
    major = [r for r in ready if parse(r["version"])[0] > cur[0]]
    top = lambda rs: max(rs, key=lambda r: parse(r["version"])) if rs else None  # noqa: E731
    return top(same), top(major)


# --- the pins in a file (pure, see tests/test_deps.py) ---------------------------

def tool_pins(text: str) -> dict:
    """{NAME: version} of NAME_VERSION=x (env) or NAME_VERSION: "x" (YAML)."""
    found = {}
    for m in re.finditer(r'^\s*([A-Z0-9][A-Z0-9_]*)_VERSION\s*[=:]\s*"?([^"\s#]+)"?\s*(?:#.*)?$', text, re.M):
        found[m.group(1)] = m.group(2)
    return found


def set_value(text: str, key: str, value: str) -> str:
    """text with the value of KEY=... or KEY: ... replaced, quotes kept."""
    pattern = re.compile(r'^(\s*' + re.escape(key) + r'\s*[=:]\s*"?)([^"\s#]+)', re.M)
    new, n = pattern.subn(lambda m: m.group(1) + value, text)
    if n == 0:
        raise KeyError(key)
    return new


def set_tool(text: str, name: str, version: str, sha256=None, sha256_arm64=None) -> str:
    text = set_value(text, f"{name}_VERSION", version)
    if sha256 is not None:
        text = set_value(text, f"{name}_SHA256", sha256)
    if sha256_arm64 is not None:
        text = set_arm64(text, name, sha256_arm64)
    return text


def has_key(text: str, key: str) -> bool:
    return re.search(r'^\s*' + re.escape(key) + r'\s*[=:]', text, re.M) is not None


def set_arm64(text: str, name: str, sha256: str) -> str:
    """text with NAME_SHA256_ARM64 set, added after NAME_SHA256 (env or YAML,
    its indentation kept) when missing."""
    key = f"{name}_SHA256_ARM64"
    if has_key(text, key):
        return set_value(text, key, sha256)
    m = re.search(r'^([ \t]*)' + re.escape(name) + r'_SHA256(\s*[=:]\s*).*$', text, re.M)
    if not m:
        raise KeyError(f"{name}_SHA256")
    return text[:m.end()] + f"\n{m.group(1)}{key}{m.group(2)}{sha256}" + text[m.end():]


VERSIONS_BLOCK = re.compile(r"^([ \t]*)versions\s*=\s*\{(.*?)^\1\}", re.M | re.S)
EXACT = re.compile(r'^\s*([a-z0-9_-]+)\s*=\s*"(\d+\.\d+\.\d+)"', re.M)


def provider_pins(text: str) -> dict:
    """{name: version} of the exact versions in a `versions = { ... }` block."""
    m = VERSIONS_BLOCK.search(text)
    return dict(EXACT.findall(m.group(2))) if m else {}


def set_provider(text: str, name: str, version: str) -> str:
    m = VERSIONS_BLOCK.search(text)
    if not m:
        raise KeyError(name)
    block = m.group(2)
    pattern = re.compile(r'^(\s*' + re.escape(name) + r'\s*=\s*")(\d+\.\d+\.\d+)(")', re.M)
    new_block, n = pattern.subn(lambda x: x.group(1) + version + x.group(3), block)
    if n != 1:
        raise KeyError(name)
    return text[:m.start(2)] + new_block + text[m.end(2):]


LOCK_BLOCK = re.compile(r'provider "registry\.terraform\.io/([^"]+)" \{\n  version     = "([^"]+)"'
                        r'.*?\n  hashes = \[\n(.*?)\n  \]\n\}', re.S)


def lock_blocks(text: str) -> list:
    """(source, version, [hashes]) of every provider block of a lock file."""
    return [(m.group(1), m.group(2), re.findall(r'"([^"]+)"', m.group(3))) for m in LOCK_BLOCK.finditer(text)]


def set_lock(text: str, source: str, old: str, new: str, hashes: list) -> str:
    """text of a .terraform.lock.hcl with the block of source moved from old to new."""
    pattern = re.compile(r'(provider "registry\.terraform\.io/' + re.escape(source.lower())
                         + r'" \{\n  version     = ")' + re.escape(old)
                         + r'("\n  constraints = ")([^"]*)("\n  hashes = \[\n).*?(\n  \]\n\})', re.S)

    def repl(m):
        constraints = re.sub(r"(?<![\d.])" + re.escape(old) + r"(?![\d.])", new, m.group(3))
        lines = ",\n".join(f'    "{h}"' for h in hashes) + ","
        return m.group(1) + new + m.group(2) + constraints + m.group(4) + lines + m.group(5)
    return pattern.sub(repl, text)


def dirhash(data: bytes) -> str:
    """The h1 hash of a provider zip (Go dirhash.Hash1 over its files)."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    h = hashlib.sha256()
    for name in sorted(n for n in archive.namelist() if not n.endswith("/")):
        h.update(f"{hashlib.sha256(archive.read(name)).hexdigest()}  {name}\n".encode())
    return "h1:" + base64.b64encode(h.digest()).decode()


MODULES_REF = re.compile(r'^(\s*modules_ref\s*=\s*")(v\d+\.\d+\.\d+)(")', re.M)


def modules_ref(text: str):
    m = MODULES_REF.search(text)
    return m.group(2) if m else None


def set_modules_ref(text: str, ref: str) -> str:
    new, n = MODULES_REF.subn(lambda m: m.group(1) + ref + m.group(3), text)
    if n != 1:
        raise KeyError("modules_ref")
    return new


SOURCE = re.compile(r'([a-z0-9_-]+)\s*=\s*\{\s*source\s*=\s*"([^"]+)"', re.S)
BOUND = re.compile(r'([a-z0-9_-]+)\s*=\s*\{\s*source\s*=\s*"([^"]+)"\s*,?\s*version\s*=\s*"([^"]+)"', re.S)


def provider_sources(text: str) -> dict:
    return {name: source for name, source in SOURCE.findall(text)}


def module_bounds(text: str) -> list:
    """[(name, source, constraint)] of required_providers in a module."""
    return BOUND.findall(text)


ACTION = re.compile(r"(uses:\s*)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)((?:/[^@\s]*)?)@([0-9a-f]{40})(\s*#\s*)(v?[0-9][\w.-]*)")


def action_pins(text: str) -> set:
    """{(owner/repo, sha, version tag)} of the actions pinned to a commit."""
    return {(m.group(2), m.group(4), m.group(6)) for m in ACTION.finditer(text)
            if not m.group(2).lower().startswith("bearclave/")}


def set_action(text: str, repo: str, old_sha: str, sha: str, tag: str) -> str:
    def repl(m):
        if m.group(2).lower() != repo.lower() or m.group(4) != old_sha:
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}{m.group(3)}@{sha}{m.group(5)}{tag}"
    return ACTION.sub(repl, text)


# --- upstream --------------------------------------------------------------------

class Upstream:
    """Releases of tools, providers and actions, each looked up once."""

    def __init__(self, token: str):
        self.token = token
        self.cache = {}

    def _once(self, key, fn):
        if key not in self.cache:
            self.cache[key] = fn()
        return self.cache[key]

    def github(self, repo: str) -> list:
        def fetch():
            path = f"/repos/{repo}/releases?per_page=100"
            try:
                releases = gh.request("GET", path, self.token)
            except gh.ApiError as e:
                # An owner with an IP allow list refuses tokens from elsewhere; its public releases need none.
                if "IP allow list" not in str(e):
                    raise
                releases = gh.request("GET", path)
            out = []
            for r in releases:
                if r.get("draft") or r.get("prerelease") or not r.get("published_at"):
                    continue
                out.append({"version": r["tag_name"].lstrip("v"), "tag": r["tag_name"],
                            "published": when(r["published_at"]), "assets": r.get("assets", []),
                            "url": r.get("html_url")})
            return out
        return self._once(("github", repo), fetch)

    def provider(self, source: str) -> list:
        def fetch():
            ns, name = source.lower().split("/")
            body = gh.request("GET", f"https://registry.terraform.io/v2/providers/{ns}/{name}?include=provider-versions")
            return [{"version": i["attributes"]["version"], "published": when(i["attributes"]["published-at"]),
                     "url": f"https://registry.terraform.io/providers/{ns}/{name}/{i['attributes']['version']}"}
                    for i in body.get("included", []) if i.get("type") == "provider-versions"]
        return self._once(("provider", source.lower()), fetch)

    def tool(self, name: str) -> list:
        spec = TOOLS[name]
        return self.github(spec["github"])

    def sha256(self, name: str, release: dict, asset: str = "asset"):
        """sha256 of the tool's pinned asset (or asset_arm64) in a release;
        None for a tool that pins no checksum."""
        asset_name = TOOLS[name].get(asset)
        if not asset_name:
            return None
        want = asset_name.format(v=release["version"])
        for asset in release.get("assets", []):
            if asset["name"] != want:
                continue
            digest = asset.get("digest") or ""
            if digest.startswith("sha256:"):
                return digest.split(":", 1)[1]
            data = gh.request("GET", asset["browser_download_url"], raw=True)
            return hashlib.sha256(data).hexdigest()
        raise LookupError(f"{name} {release['version']}: no asset {want}")

    def lock_hashes(self, source: str, version: str) -> list:
        """The hashes terraform providers lock writes for LOCK_PLATFORMS:
        h1 of each platform's zip (its shasum checked), zh of every file in
        the release's SHA256SUMS."""
        def fetch():
            ns, name = source.lower().split("/")
            base = f"https://registry.terraform.io/v1/providers/{ns}/{name}/{version}/download"
            hashes, sums_url = [], None
            for os_name, arch in LOCK_PLATFORMS:
                meta = json.loads(gh.request("GET", f"{base}/{os_name}/{arch}", raw=True))
                data = gh.request("GET", meta["download_url"], raw=True)
                if hashlib.sha256(data).hexdigest() != meta["shasum"]:
                    raise LookupError(f"{source} {version} {os_name}_{arch}: shasum does not match")
                hashes.append(dirhash(data))
                sums_url = meta["shasums_url"]
            for line in gh.request("GET", sums_url, raw=True).decode().splitlines():
                if line.strip():
                    hashes.append("zh:" + line.split()[0])
            return sorted(hashes)
        return self._once(("lock", source.lower(), version), fetch)

    def modules(self, tag: str) -> dict:
        """{module directory name: path of its schema.json} in terraform-modules at tag."""
        def fetch():
            tree = gh.request("GET", f"/repos/{gh.ORG}/{MODULES_REPOSITORY}/git/trees/{tag}?recursive=1", self.token)
            return {item["path"].split("/")[-2]: item["path"] for item in tree.get("tree", [])
                    if item["type"] == "blob" and item["path"].endswith("/schema.json")}
        return self._once(("modules", tag), fetch)

    def commit(self, repo: str, tag: str) -> str:
        def fetch():
            obj = gh.request("GET", f"/repos/{repo}/git/ref/tags/{tag}", self.token)["object"]
            while obj["type"] == "tag":
                obj = gh.request("GET", f"/repos/{repo}/git/tags/{obj['sha']}", self.token)["object"]
            return obj["sha"]
        return self._once(("commit", repo, tag), fetch)


# --- what changes in a repository -------------------------------------------------

class Plan:
    """The new text of the files of one repository and what changed."""

    def __init__(self, repo: str):
        self.repo = repo
        self.files = {}      # path -> new text
        self.changes = []    # (what, old, new, link)
        self.majors = []     # (what, current, newer major, link)
        self.notes = []
        self.providers = []  # (source, old, new) bumped

    def edit(self, path: str, original: str, fn):
        self.files[path] = fn(self.files.get(path, original))

    def changed(self, originals: dict) -> dict:
        return {p: t for p, t in self.files.items() if t != originals.get(p)}


def plan_tools(plan: Plan, path: str, text: str, up: Upstream, now) -> None:
    for name, current in sorted(tool_pins(text).items()):
        if name not in TOOLS:
            plan.notes.append(f"`{name}` in `{path}`: not a known tool, not checked")
            continue
        spec = TOOLS[name]
        # The arm64 checksum wherever the file pins the amd64 one.
        arm64 = "asset_arm64" in spec and has_key(text, f"{name}_SHA256")
        try:
            releases = up.tool(name)
            same, major = pick(current, releases, now) if spec.get("bump", True) else (None, None)
            if major:
                plan.majors.append((f"{name} (`{path}`)", current, major["version"], major.get("url")))
            if same:
                sha = up.sha256(name, same)
                sha_arm64 = up.sha256(name, same, "asset_arm64") if arm64 else None
                plan.edit(path, text, lambda t, n=name, v=same["version"], s=sha, a=sha_arm64: set_tool(t, n, v, s, a))
                plan.changes.append((f"{name} (`{path}`)", current, same["version"], same.get("url")))
            elif arm64 and not has_key(text, f"{name}_SHA256_ARM64"):
                release = next((r for r in releases if r["version"] == current), None)
                if release is None:
                    raise LookupError(f"no release {current}")
                sha_arm64 = up.sha256(name, release, "asset_arm64")
                plan.edit(path, text, lambda t, n=name, a=sha_arm64: set_arm64(t, n, a))
                plan.changes.append((f"{name} arm64 checksum (`{path}`)", current, current, release.get("url")))
        except (gh.ApiError, gh.NotFound, LookupError, KeyError) as e:
            plan.notes.append(f"`{name}` in `{path}`: not checked ({e})")


def plan_providers(plan: Plan, path: str, text: str, sources: dict, up: Upstream, now) -> None:
    for name, current in sorted(provider_pins(text).items()):
        source = sources.get(name) or PROVIDER_SOURCES.get(name)
        if not source:
            continue  # not a provider (e.g. routeros_os)
        try:
            same, major = pick(current, up.provider(source), now)
            if major:
                plan.majors.append((f"{source} (`{path}`)", current, major["version"], major.get("url")))
            if same:
                plan.edit(path, text, lambda t, n=name, v=same["version"]: set_provider(t, n, v))
                plan.changes.append((f"{source} (`{path}`)", current, same["version"], same.get("url")))
                plan.providers.append((source, current, same["version"]))
        except (gh.ApiError, gh.NotFound, KeyError) as e:
            plan.notes.append(f"`{source}` in `{path}`: not checked ({e})")


def plan_locks(plan: Plan, read, lock_paths: list, up: Upstream, originals: dict) -> None:
    """The bumped providers' blocks in every lock file of the repository."""
    for source, old, new in plan.providers:
        try:
            hashes = up.lock_hashes(source, new)
        except (gh.ApiError, gh.NotFound, LookupError, KeyError, ValueError) as e:
            plan.notes.append(f"lock files of `{source}` {new}: not refreshed ({e}); the pipeline fails until they are")
            continue
        count = 0
        for path in lock_paths:
            text = read(path)
            if text is None:
                continue
            originals.setdefault(path, text)
            before = plan.files.get(path, text)
            after = set_lock(before, source, old, new, hashes)
            if after != before:
                plan.files[path] = after
                count += 1
        if count:
            plan.changes.append((f"{source} (`{LOCK_FILE}`, {count} units)", old, new, None))
    # A block that lacks the h1 hash of a platform of LOCK_PLATFORMS gets it,
    # when its zh hashes are the Registry's (the same release); the hashes it
    # has stay, those of another platform too.
    completed = {}
    for path in lock_paths:
        text = plan.files.get(path, read(path))
        if text is None:
            continue
        for source, version, hashes in lock_blocks(text):
            try:
                full = up.lock_hashes(source, version)
            except (gh.ApiError, gh.NotFound, LookupError, KeyError, ValueError) as e:
                plan.notes.append(f"lock files of `{source}` {version}: not completed ({e})")
                continue
            if {h for h in full if h.startswith("h1:")} <= set(hashes):
                continue
            if not {h for h in hashes if h.startswith("zh:")} <= set(full):
                plan.notes.append(f"`{path}`: `{source}` {version} has hashes the Registry does not serve; not completed")
                continue
            full = sorted(set(hashes) | set(full))
            originals.setdefault(path, read(path))
            text = set_lock(text, source, version, version, full)
            plan.files[path] = text
            completed.setdefault((source, version), 0)
            completed[(source, version)] += 1
    for (source, version), count in sorted(completed.items()):
        plan.changes.append((f"{source} (`{LOCK_FILE}`, {count} units): all platforms", version, version, None))


def plan_modules(plan: Plan, read, path: str, text: str, schema_paths: list, up: Upstream,
                 originals: dict) -> None:
    """modules_ref to the newest release of terraform-modules of its major, with the schema copies."""
    current = modules_ref(text)
    if not current:
        return
    try:
        same, major = pick(current, up.github(f"{gh.ORG}/{MODULES_REPOSITORY}"),
                           datetime.datetime.now(datetime.timezone.utc), cooldown=0)
    except (gh.ApiError, gh.NotFound) as e:
        plan.notes.append(f"`modules_ref` in `{path}`: not checked ({e})")
        return
    if major:
        plan.majors.append((f"terraform-modules (`{path}` modules_ref)", current, major["tag"], major.get("url")))
    if not same:
        return
    ref = same["tag"]
    plan.edit(path, text, lambda t: set_modules_ref(t, ref))
    plan.changes.append((f"terraform-modules (`{path}` modules_ref)", current, ref, same.get("url")))
    modules = up.modules(ref)
    for schema in schema_paths:
        module = schema[len(SCHEMAS):-len(".schema.json")]
        if module not in modules:
            plan.notes.append(f"`{schema}`: no module `{module}` at {ref}, not refreshed")
            continue
        new = gh.file_text(f"{gh.ORG}/{MODULES_REPOSITORY}", modules[module], ref, up.token)
        old = read(schema)
        if new is not None and old is not None and new != old:
            originals.setdefault(schema, old)
            plan.files[schema] = new


def plan_actions(plan: Plan, texts: dict, up: Upstream, now) -> None:
    pins = {}
    for path, text in texts.items():
        for repo, sha, tag in action_pins(text):
            pins.setdefault((repo, sha, tag), []).append(path)
    for (repo, sha, tag), paths in sorted(pins.items()):
        try:
            same, major = pick(tag, up.github(repo), now)
            if major:
                plan.majors.append((repo, tag, major["tag"], major.get("url")))
            if not same:
                continue
            new_sha = up.commit(repo, same["tag"])
            for path in paths:
                plan.edit(path, texts[path], lambda t, r=repo, o=sha, n=new_sha, g=same["tag"]: set_action(t, r, o, n, g))
            plan.changes.append((repo, tag, same["tag"], same.get("url")))
        except (gh.ApiError, gh.NotFound) as e:
            plan.notes.append(f"`{repo}`: not checked ({e})")


# --- repositories -------------------------------------------------------------------

def remote_reader(repo: str, ref: str, token: str):
    cache = {}

    def read(path: str):
        if path not in cache:
            cache[path] = gh.file_text(f"{gh.ORG}/{repo}", path, ref, token)
        return cache[path]
    return read


def remote_tree(repo: str, ref: str, token: str):
    def paths():
        tree = gh.request("GET", f"/repos/{gh.ORG}/{repo}/git/trees/{ref}?recursive=1", token)
        return [item["path"] for item in tree.get("tree", []) if item["type"] == "blob"]
    return paths


def local_reader(root: pathlib.Path):
    def read(path: str):
        p = root / path
        return p.read_text(encoding="utf-8") if p.is_file() else None
    return read


def own_workflows(root: pathlib.Path) -> list:
    """templates/ and the workflows of this repository build.py does not write."""
    paths = sorted(str(p.relative_to(root)) for p in (root / "templates").rglob("*.yml"))
    for p in sorted((root / ".github" / "workflows").glob("*.yml")):
        if not p.read_text(encoding="utf-8").startswith("# GENERATED by tools/build.py"):
            paths.append(str(p.relative_to(root)))
    return paths


def plan_repo(repo: str, read, scope: str, up: Upstream, now, list_files=None, tree=None) -> tuple:
    """(Plan, original texts) of one repository."""
    plan, originals = Plan(repo), {}

    def load(path):
        text = read(path)
        if text is not None:
            originals[path] = text
        return text

    if scope == "tools":
        for path in TOOL_FILES + (CI_TOOL_FILES if repo == THIS_REPO else ()):
            text = load(path)
            if text:
                plan_tools(plan, path, text, up, now)
        sources = {}
        for path in SOURCE_FILES:
            sources.update(provider_sources(read(path) or ""))
        for path in PROVIDER_FILES:
            text = load(path)
            if text:
                plan_providers(plan, path, text, sources, up, now)
        paths = tree() if tree else []
        locks = [p for p in paths if p.split("/")[-1] == LOCK_FILE]
        # Also without a bump: the blocks that lack a platform are completed.
        if locks:
            plan_locks(plan, read, locks, up, originals)
        account = load("account.hcl")
        if account and repo != MODULES_REPOSITORY:
            plan_modules(plan, read, "account.hcl", plan.files.get("account.hcl", account),
                         [p for p in paths if p.startswith(SCHEMAS) and p.endswith(".schema.json")], up, originals)
    elif scope == "actions" and repo == THIS_REPO and list_files:
        texts = {p: load(p) for p in list_files()}
        plan_actions(plan, {p: t for p, t in texts.items() if t}, up, now)
    return plan, originals


def bounds_report(repo: str, token: str, ref: str, up: Upstream, now) -> list:
    """Lines on the provider lower bounds of a module repository."""
    tree = gh.request("GET", f"/repos/{gh.ORG}/{repo}/git/trees/{ref}?recursive=1", token)
    seen = {}
    for item in tree.get("tree", []):
        if item["type"] == "blob" and item["path"].endswith("versions.tf"):
            text = gh.file_text(f"{gh.ORG}/{repo}", item["path"], ref, token) or ""
            for _, source, constraint in module_bounds(text):
                seen.setdefault((source.lower(), constraint), 0)
                seen[(source.lower(), constraint)] += 1
    lines = []
    for (source, constraint), count in sorted(seen.items()):
        try:
            latest = max((r for r in up.provider(source) if parse(r["version"])), key=lambda r: parse(r["version"]))
        except (gh.ApiError, ValueError):
            continue
        lines.append(f"| {repo} | {source} | `{constraint}` ({count}x) | {latest['version']} |")
    return lines


# --- the pull request ---------------------------------------------------------------

TITLES = {"tools": "deps: bump pinned tools, providers and modules",
          "actions": "deps: bump the actions of the shared workflows"}


def link(text: str, url) -> str:
    return f"[{text}]({url})" if url else text


def body(plan: Plan, scope: str, generated: list) -> str:
    rows = "\n".join(f"| {what} | {old} | {link(new, url)} |" for what, old, new, url in plan.changes)
    majors = "\n".join(f"- {what}: {old} -> {link(new, url)}" for what, old, new, url in plan.majors) or "none"
    notes = "\n".join(f"- {n}" for n in plan.notes)
    why = ("Quarterly check of the pinned tools, Terraform providers and `modules_ref` against their releases "
           if scope == "tools" else
           "Quarterly check of the actions pinned in the shared workflows against their releases ")
    production = ("yes: the plan of this pull request shows what the new versions change"
                  if scope == "tools" and any(p in plan.files for p in PROVIDER_FILES + TOOL_FILES) else "no")
    parts = [
        "## Why", "",
        why + f"(`deps.yml` in `bearclave/ci`). Only releases at least {COOLDOWN_DAYS} days old, "
        "within the same major version.", "",
        "## What changes", "",
        "| What | From | To |", "|---|---|---|", rows, "",
        "Newer major versions, not proposed (a pull request of their own, with the upgrade guide):", "", majors, "",
    ]
    if generated:
        parts += ["Regenerated by `tools/build.py`: " + ", ".join(f"`{g}`" for g in generated), ""]
    if notes:
        parts += ["Not checked:", "", notes, ""]
    parts += [
        "## Impact", "",
        f"- Production: {production}",
        "- Destroyed or replaced: see the plan" if production != "no" else "- Destroyed or replaced: none",
        "- Manual steps after merge: none", "",
        "## Verification", "",
        "The checksums are the `digest` GitHub publishes for each release asset (or the downloaded asset's own); "
        "the lock files carry the hashes of the provider zips the Registry serves, each checked against its shasum. "
        "The pipeline of this pull request runs with the new versions.", "",
        "## Review", "",
        "Read the release notes linked above. Opened by `bearclave-bot`; the owner approves and merges.", "",
        "## Links", "",
        "bearclave/governance standards/toolchain.md, standards/security.md#supply-chain", "",
    ]
    return "\n".join(parts)


def commit_message(plan: Plan, scope: str) -> str:
    lines = [f"- {what}: {old} -> {new}" for what, old, new, _ in plan.changes]
    return TITLES[scope] + "\n\n" + "\n".join(lines).replace("`", "") + "\n"


def regenerate(root: pathlib.Path, plan: Plan, originals: dict) -> list:
    """Write the edited templates, run tools/build.py and add what it changed."""
    for path, text in plan.files.items():
        (root / path).write_text(text, encoding="utf-8")
    try:
        subprocess.run([sys.executable, str(root / "tools" / "build.py")], cwd=root, check=True)
        out = subprocess.run(["git", "status", "--porcelain", "--", ".github/workflows"], cwd=root,
                             capture_output=True, text=True, check=True).stdout
        generated = sorted(line[3:] for line in out.splitlines())
        for path in generated:
            originals.setdefault(path, subprocess.run(["git", "show", f"HEAD:{path}"], cwd=root,
                                                      capture_output=True, text=True).stdout)
            plan.files[path] = (root / path).read_text(encoding="utf-8")
        return generated
    finally:
        subprocess.run(["git", "checkout", "--", "templates", ".github/workflows"], cwd=root, check=False)


def main(argv: list) -> int:
    dry_run = "--dry-run" in argv
    scope, only = "all", []
    args = [a for a in argv if a != "--dry-run"]
    while args:
        a = args.pop(0)
        if a == "--scope" and args:
            scope = args.pop(0)
        elif a == "--repo" and args:
            only.append(args.pop(0))
        else:
            sys.exit(__doc__)
    if scope not in ("all", "tools", "actions"):
        sys.exit(__doc__)
    scopes = ["tools", "actions"] if scope == "all" else [scope]

    bot = None
    if dry_run and os.environ.get("GH_TOKEN"):
        read_token = os.environ["GH_TOKEN"]
    else:
        bot = gh.Bot()
        read_token = bot.token(gh.READ)
    up = Upstream(read_token)
    now = datetime.datetime.now(datetime.timezone.utc)

    repos = [r for r in gh.repositories(read_token) if not r.get("fork")]
    if only:
        repos = [r for r in repos if r["name"] in only]

    gh.say(f"## Dependencies ({', '.join(scopes)}{', dry run' if dry_run else ''})")
    gh.say()
    opened, bounds = [], []
    for scope_ in scopes:
        for r in repos:
            name, base = r["name"], r["default_branch"]
            if scope_ == "actions" and name != THIS_REPO:
                continue
            if name == THIS_REPO:
                read, list_files = local_reader(ROOT), (lambda: own_workflows(ROOT))
                base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                          text=True, check=True).stdout.strip()
            else:
                base_sha = gh.request("GET", f"/repos/{gh.ORG}/{name}/commits/{base}", read_token)["sha"]
                read, list_files = remote_reader(name, base_sha, read_token), None
            tree = remote_tree(name, base_sha, read_token) if name != THIS_REPO else None
            plan, originals = plan_repo(name, read, scope_, up, now, list_files, tree)
            if scope_ == "tools" and name.endswith("-modules"):
                bounds += bounds_report(name, read_token, base_sha, up, now)
            generated = []
            if name == THIS_REPO and plan.changed(originals) and any(p.startswith("templates/") for p in plan.files):
                generated = regenerate(ROOT, plan, originals)
            changed = plan.changed(originals)
            for what, old, new, _ in plan.changes:
                gh.say(f"- {name}: {what} {old} -> {new}")
            for what, old, new, _ in plan.majors:
                gh.say(f"- {name}: {what} {old}, new major {new} not proposed")
            for note in plan.notes:
                gh.say(f"- {name}: {note}")
            if not changed:
                continue
            branch = f"deps/{scope_}"
            if dry_run:
                for path, text in sorted(changed.items()):
                    sys.stdout.writelines(difflib.unified_diff(
                        originals.get(path, "").splitlines(True), text.splitlines(True),
                        f"a/{name}/{path}", f"b/{name}/{path}"))
                gh.say(f"- {name}: would open `{TITLES[scope_]}` from `{branch}` ({len(changed)} files)")
                continue
            token = bot.token(gh.WRITE, [name])
            existing = gh.open_pull(f"{gh.ORG}/{name}", branch, token)
            if existing:
                gh.say(f"- {name}: #{existing['number']} is still open on `{branch}`; merge or close it first")
                continue
            gh.commit_files(f"{gh.ORG}/{name}", token, base_sha, branch, changed, commit_message(plan, scope_))
            pr = gh.create_pull(f"{gh.ORG}/{name}", token, branch, base, TITLES[scope_], body(plan, scope_, generated))
            opened.append(pr["html_url"])
            gh.say(f"- {name}: opened {pr['html_url']}")
    if bounds:
        gh.say()
        gh.say("### Module lower bounds (information only)")
        gh.say()
        gh.say("| Repository | Provider | Constraint | Latest |")
        gh.say("|---|---|---|---|")
        for line in bounds:
            gh.say(line)
    gh.say()
    gh.say(f"Pull requests opened: {len(opened)}" if not dry_run else "Dry run: nothing written.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
