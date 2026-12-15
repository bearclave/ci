#!/usr/bin/env python3
"""Publishes the release of a merge on main as the GitHub App bearclave-bot.

Run by release.yml, the last job on main of ci, terraform-modules and
office-templates, after src/release_version.py worked out VERSION and BUMP
from the pull request titles since the last tag (bearclave/governance
standards/versioning.md). The job signs in to Azure as sp-ci-release by OIDC
(environment release, main only) and github_bot.Bot reads the App's key from
kv-githubbot. No secret in GitHub, nothing printed.

- no version: nothing to release;
- a major: nothing is tagged, the summary gives the owner's commands;
- otherwise the annotated tag VERSION on GITHUB_SHA (a commit of main), the
  release with notes generated from the pull requests, and in ci the major
  tag (v2) moved forward to it. A tag that already points at the commit is
  left alone and what is missing after it is done (release.yml passes the
  tag of the commit when nothing new calls for a release), so a rerun
  finishes a half-done release; a tag that points elsewhere is refused.

Usage: release.py              (env GITHUB_REPOSITORY, GITHUB_SHA, VERSION, BUMP)
       release.py --dry-run    read with GH_TOKEN and say what would happen
"""
import os
import re
import sys

import github_bot as gh

RELEASE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# The major tag moves only in the repository callers pin by it.
MAJOR_TAG_REPOSITORY = "bearclave/ci"
# Creating a tag or moving one onto a commit that changes .github/workflows
# needs workflows as well.
PERMISSIONS = {"contents": "write", "workflows": "write", "metadata": "read"}
TOOLS = "~/Repositories/Bearclave.GitHub/bearclave-infrastructure/ci/tools"


class Refused(Exception):
    pass


def major_of(version: str) -> str:
    m = RELEASE.match(version)
    if not m:
        raise Refused(f"not a release version: {version!r} (vX.Y.Z)")
    return f"v{m.group(1)}"


def owner_commands(repo: str, version: str) -> list:
    name = repo.split("/", 1)[1]
    lines = [f"**{version} is a major release: the owner makes it.**", "", "```bash",
             f"{TOOLS}/release.sh <path of {name}> --dry-run",
             f"{TOOLS}/release.sh <path of {name}> {version}"]
    if repo == MAJOR_TAG_REPOSITORY:
        lines.append(f"{TOOLS}/move-major-tag.sh {version}")
    return lines + ["```"]


def peel(repo: str, token: str, ref: dict) -> str:
    """The commit a tag ref points at, through annotated tags."""
    obj = ref["object"]
    while obj["type"] == "tag":
        obj = gh.request("GET", f"/repos/{repo}/git/tags/{obj['sha']}", token)["object"]
    return obj["sha"]


def tag_commit(repo: str, token: str, tag: str):
    """The commit tag points at, or None when it does not exist."""
    try:
        ref = gh.request("GET", f"/repos/{repo}/git/ref/tags/{tag}", token)
    except gh.NotFound:
        return None
    return peel(repo, token, ref)


def compare(repo: str, token: str, base: str, head: str) -> str:
    """identical, ahead (head is after base), behind or diverged."""
    return gh.request("GET", f"/repos/{repo}/compare/{base}...{head}", token)["status"]


def plan(repo: str, sha: str, version: str, token: str) -> dict:
    """What to do: {tag, release, major}, each a value or None; Refused when it must not."""
    todo = {"tag": None, "release": None, "major": None}
    major = major_of(version)
    if compare(repo, token, sha, "main") not in ("identical", "ahead"):
        raise Refused(f"{sha[:7]} is not on main")
    existing = tag_commit(repo, token, version)
    if existing and existing != sha:
        raise Refused(f"{version} already points at {existing[:7]}, not {sha[:7]}")
    if not existing:
        todo["tag"] = version
    try:
        gh.request("GET", f"/repos/{repo}/releases/tags/{version}", token)
    except gh.NotFound:
        todo["release"] = version
    if repo == MAJOR_TAG_REPOSITORY:
        current = tag_commit(repo, token, major)
        if current is None:
            raise Refused(f"no major tag {major} yet: the owner creates it (tools/move-major-tag.sh)")
        if current != sha:
            status = compare(repo, token, current, sha)
            if status != "ahead":
                raise Refused(f"{major} at {current[:7]} is not behind {sha[:7]} ({status}); it only moves forward")
            todo["major"] = major
    return todo


def main(argv: list) -> int:
    dry_run = "--dry-run" in argv
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    version = os.environ.get("VERSION", "").strip()
    bump = os.environ.get("BUMP", "").strip()
    if not version:
        gh.say("No release: nothing since the last tag calls for one.")
        return 0
    if bump == "major":
        for line in owner_commands(repo, version):
            gh.say(line)
        return 0
    if dry_run:
        token = os.environ.get("GH_TOKEN") or sys.exit("--dry-run reads with GH_TOKEN")
    else:
        token = gh.Bot().token(PERMISSIONS, repositories=[repo.split("/", 1)[1]])
    try:
        todo = plan(repo, sha, version, token)
    except Refused as e:
        print(f"::error title=release::{e}")
        gh.say(f"**Not released:** {e}")
        return 1
    if dry_run:
        gh.say(f"Would release {version} on {sha[:7]}: {todo}")
        return 0
    if todo["tag"]:
        tag = gh.request("POST", f"/repos/{repo}/git/tags", token,
                         {"tag": version, "message": version, "object": sha, "type": "commit"})
        gh.request("POST", f"/repos/{repo}/git/refs", token, {"ref": f"refs/tags/{version}", "sha": tag["sha"]})
        gh.say(f"Tagged {version} on {sha[:7]}.")
    if todo["release"]:
        rel = gh.request("POST", f"/repos/{repo}/releases", token,
                         {"tag_name": version, "name": version, "generate_release_notes": True,
                          "make_latest": "true"})
        gh.say(f"Release {version}: {rel.get('html_url')}")
    else:
        gh.say(f"Release {version}: already published.")
    if todo["major"]:
        gh.request("PATCH", f"/repos/{repo}/git/refs/tags/{todo['major']}", token, {"sha": sha, "force": True})
        gh.say(f"Moved {todo['major']} to {version}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
