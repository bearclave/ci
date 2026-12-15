# Releasing

How `ci` is versioned and released. The rules for every repository are in
[versioning.md](https://github.com/bearclave/governance/blob/main/standards/versioning.md);
this page holds what is specific to `ci`.

## Versions

- Every release is an annotated tag `v2.Y.Z` and a GitHub release; the
  major tag `v2` moves to the newest.
- Every caller uses `@v2`, the production repositories included: a release
  reaches every repository with its next run, and no pin is bumped anywhere.
- A change that would break callers (a new required input, a renamed job
  and with it the check name) is a major version.
- `v1` stays where it is for anything that still calls it; it gets no
  changes.

## Pins

Everything the workflows use is pinned to a commit (`sha_pinning_required`).
The downloaded tools are release binaries checked against a sha256:

| Tools | Pinned in |
|---|---|
| gitleaks, actionlint, zizmor, shellcheck | the `env` of `templates/security.yml` |
| markdownlint-cli2 | the image digest in `templates/pr.yml` |
| Terraform, Terragrunt, TFLint, Trivy, ... | the caller's `.github/tool-versions.env` |

The sha256 of a release asset:

```bash
gh api repos/gitleaks/gitleaks/releases/tags/v8.30.1 \
  --jq '.assets[] | select(.name | test("linux_x64")) | .digest'
```

## Making a release

**Minor and patch: by themselves.** A merge to `main` runs `ci.yml` on the
push, whose only job is `release` (`release.yml`, the same reusable workflow
`terraform-modules` and `office-templates` call): it works out the version
from the pull request titles since the last tag (`src/release_version.py`)
and, when there is one, signs in as `sp-ci-release` (environment `release`),
reads the key of `bearclave-bot` from `kv-githubbot`, creates the annotated
tag on the merged commit, publishes the release with generated notes and
moves `v2` forward to it (`src/release.py`). The title of the pull request
decides: `feat` minor, `fix`/`perf`/`refactor`/`deps`/`revert` patch,
`docs`/`test`/`ci`/`chore` nothing. A failed job is fixed by the next merge.

Check it with `gh run list --repo bearclave/ci --workflow ci.yml --branch main --limit 1`.

**Major: the owner.** The job stops at a `!` title and puts the commands in
its summary:

```bash
tools/release.sh <repo-path> --dry-run   # the checks and the version
tools/release.sh <repo-path>             # type the version to confirm
tools/move-major-tag.sh v3.0.0           # the first tag of the new major
```

The script is described in the [README](../README.md). Both force-push or
sign as the owner, so an agent never runs them.
