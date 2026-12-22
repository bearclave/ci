# Versioning and releases

<!-- Standard of bearclave/governance (standards/versioning.md). In other repositories this is a managed copy - change it in governance. -->

A version exists where something is **consumed by reference** or **handed
over**. Configuration that is applied from `main` has no version: `main` is
what runs, and the apply run is its record.

## Which repositories release

| Repository | Versioned | Consumers pin |
|---|---|---|
| `ci` | yes | `@v2`, the major tag, everywhere |
| `terraform-modules` | yes | `modules_ref` in `account.hcl` of every Terragrunt repository, always a tag `vX.Y.Z`, raised quarterly by `deps.yml` |
| `terraform-provider-scc` | yes | the `bearclave/scc` version in `account.hcl` of `iac-purview`, from the Terraform Registry |
| `app-home` | yes | the image `:vX.Y.Z` its release publishes; a release is a promotion ([below](#applications)) |
| `app-web-*` | yes | nobody pins: `prod` is what runs, the tag records each promotion ([below](#applications)) |
| `office-templates` | yes | the generated templates handed to the website |
| `vs-code-extensions` | per extension | the `version` in each extension's `package.json`, built into its VSIX; no git tag ([below](#vs-code-extensions)) |
| `iac-*` | no | applied from `main` |
| `governance`, `knowhow`, `.github`, `content-sentinel` | no | read, not consumed |

## Repositories without a tag yet

A versioned repository without a tag gets `v1.0.0` from its first merge
with a release effect, like any other release ([Releasing](#releasing)).

## When to release

| Repository | Release when | Who |
|---|---|---|
| `ci`, `terraform-modules`, `office-templates` | every merge to `main` with a release effect (below), at once | the pipeline on `main`: `release.yml` of `bearclave/ci` as `bearclave-bot` ([Releasing](#releasing)); a major by the owner |
| `terraform-provider-scc` | a change `iac-purview` needs | the owner, `tools/release.sh` of that repository |
| `app-home`, `app-web-*` | the change is to run in production: `promote` ([below](#applications)) | the owner starts `promote`; the App `bearclave-promote` tags |
| `vs-code-extensions` | in the pull request that changes an extension: its `package.json` version is bumped there | the author |

- No release for `docs`, `test`, `ci` and `chore` alone.
- An agent never tags or publishes a release (the settings deny `git tag`,
  `gh release create`). The title of a pull request decides its release, so
  the agent picks the type with that in mind and names the version in the
  description; a major it leaves to the owner with the commands of
  [Releasing](#releasing).
- The consumers follow on their own: `@v2` moves with each release of `ci`,
  `modules_ref` is raised by the quarterly `deps` pull request or by the pull
  request that needs the module change.

Before opening a consumer pull request, wait for the module release job
to finish and verify the tag exists on the remote. A predicted version
or a merged module pull request alone cannot satisfy checkout.

## Version numbers

[Semantic Versioning 2.0](https://semver.org/): `vMAJOR.MINOR.PATCH`, always
with the `v`.

The next version follows from the pull request titles merged since the last
tag (see [workflow.md](https://github.com/bearclave/governance/blob/main/standards/workflow.md#commits)):

- any `!` / `BREAKING CHANGE` → **major** (`v2.4.1` → `v3.0.0`)
- otherwise any `feat` → **minor** (`v2.4.1` → `v2.5.0`)
- otherwise `fix`, `perf`, `refactor`, `deps`, `revert` → **patch** (`v2.4.1` → `v2.4.2`)
- only `docs`, `test`, `ci`, `chore` → no release needed

Before `v1.0.0` (a new repository), breaking changes bump the minor.

## Tags

- **Release tag** `vX.Y.Z`: annotated, on a commit of `main`, never moved or
  deleted (the tag ruleset in `iac-github` refuses an update or deletion).
  Made by the App `bearclave-bot` (`ci`, `terraform-modules`,
  `office-templates`) or `bearclave-promote` (applications), unsigned: the
  rulesets let only an owner and that App create `v*` tags in those
  repositories. A major release and `terraform-provider-scc` keep the
  owner's tag signed by his key.
- **Major tag** `vX` (only in `ci`): moves to the newest `vX.Y.Z`, so that
  every caller on `@v2` gets it at once. Only the owner and the GitHub App
  `bearclave-bot` may move it (tag ruleset); `vX` is a lightweight ref to
  the release's commit, moved only forward.
- No other tags. No `latest`, no date tags.

## Releasing

**Minor and patch: by themselves.** In `ci`, `terraform-modules` and
`office-templates` the pipeline on `main` ends with the job `release`
(`release.yml` of `bearclave/ci`). After the checks of the merge passed it:

1. works out the version from the pull request titles since the last tag
   (`src/release_version.py`, the rules above); nothing to release, it ends;
2. for a major, ends with the commands for the owner in the run summary
   and releases nothing;
3. otherwise signs in to Azure as `sp-ci-release` (environment `release`,
   `main` only), reads the key of `bearclave-bot` from `kv-githubbot`,
   creates the annotated tag on the merged commit and publishes the release
   with notes generated from the pull requests;
4. in `ci`, moves the major tag `v2` to it.

A failed `release` job is fixed by a new merge, never by a tag by hand.

**Major: the owner.** `tools/release.sh <repo-path> --dry-run` of
`bearclave/ci`, then without `--dry-run`: it checks that the clone is a clean
copy of `origin/main`, computes the version, makes the signed tag, pushes it
and publishes the release. In `ci` the first tag of the new major (`v3`) is
`tools/move-major-tag.sh v3.0.0`, run by the owner. Never a chain of
`git tag`, `git push` and `gh release create`.

The release notes are grouped by the `type:*` labels of the pull requests
(`.github/release.yml`, managed): Breaking changes, Features, Fixes,
Performance, Dependencies, Other. Edit the generated notes only to add
upgrade steps for a breaking change.

`terraform-provider-scc` has its own `tools/release.sh vX.Y.Z` (in that
repository, run by the owner on his Mac): the tag, then goreleaser signs the
artefacts with the key from Key Vault and publishes them for the Registry
(its README, Pipeline).

## Applications

`app-web-bearclave`, `app-web-matejhrabalek`, `app-web-matejkamila` and
`app-home` are released by promoting a commit of `staging` to production
([workflow.md](https://github.com/bearclave/governance/blob/main/standards/workflow.md#applications-staging-and-prod)), never by hand.
The workflow `promote` (`bearclave/ci` `promote.yml`, run by the owner from
`staging`):

1. works out the version from the pull request titles since the last tag, by
   the rules above, or takes the one given; only `docs`, `test`, `ci` and
   `chore` since the last tag is refused unless a version is given;
2. checks that the staging run of the commit succeeded and deployed staging;
3. as the GitHub App `bearclave-promote`, fast-forwards `prod` to the commit;
4. waits for the production deployment of the commit and, only when it
   succeeded, creates the annotated tag `vX.Y.Z` on it and publishes the
   release with notes generated from the pull requests. A version is what
   runs in production; a failed production deployment gets no tag.

**An application's tag is an unsigned tag of the App**, not signed by the
owner: the release is a click, and a workflow cannot sign with the owner's
key. What vouches for it is the rulesets (only an owner and
`bearclave-promote` create `v*` tags in an application, only
`bearclave-promote` moves `prod`), the App being installed on the
applications only, and the staging and production runs it checked.
A rollback
is a revert and a new promotion, so a version is never re-tagged or reused.

## vs-code-extensions

Each extension is versioned on its own, SemVer in its `package.json`, by the
same rules as the titles above; the pull request that changes an extension
bumps its version, and its README table follows. The VSIX is built locally
(`tools/build.py`) and installed by that version; nothing is published to the
Marketplace and no git tag is made, because one tag cannot carry six
versions.

## Changelog

The GitHub releases are the changelog; no `CHANGELOG.md` is kept. A
repository whose consumers cannot read GitHub (templates handed to a
customer) writes the release notes into the handover instead.
