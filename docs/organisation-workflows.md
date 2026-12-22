# Workflows for the whole organisation

The workflows of this repository that act on other repositories, all as the
GitHub App `bearclave-bot`: each job signs in to Azure by OIDC on its own
environment, reads the App's key from `kv-githubbot-sec-weu-001`
(`src/github_bot.py`) and narrows the installation token to what it needs.
No secret in GitHub. The identities: [identities.md](identities.md).

| Workflow | When | Environment, identity | What |
|---|---|---|---|
| `deps.yml` (`src/deps.py`) | quarterly, the 2nd of January, April, July and October | `deps`, `sp-ci-deps` | one `deps` pull request per repository and scope |
| `release.yml` (`src/release.py`) | the push of a merge to `main` of `ci`, `terraform-modules`, `office-templates` | `release`, `sp-ci-release` | tags and publishes a minor or patch release, in `ci` moves `v2` ([releasing.md](releasing.md)) |
| `project-sync.yml` (`src/project_sync.py`) | daily 06:15 UTC | `project-sync`, `sp-project-sync` | adds every open issue and pull request to the Project of its repository's group |
| `housekeeping.yml` (`src/housekeeping.py`) | Mondays | `project-sync`, `sp-project-sync` | the stale branches and pull requests of every repository, in one issue per repository |

A manual run of `deps.yml` and `housekeeping.yml` is a dry run
by default. The pull requests and issues are assigned to `vars.OWNER` (the
organisation variable); without it to nobody.

## deps.yml

Opens one `deps` pull request per repository and scope, from `deps/tools` or
`deps/actions`, labelled `type:deps`, assigned to the owner, who approves and
merges it:

| Scope | When | What |
|---|---|---|
| `actions` | quarterly | the actions pinned in `templates/` and in this repository's own workflows, then `tools/build.py` |
| `tools` | quarterly | `.github/tool-versions.env` of every repository (version and sha256, and `NAME_SHA256_ARM64` of the tools the Mac mini runner installs, added where it is missing; `TERRAFORM_DOCS` gets only its checksums, a new version changes the README tables), the security tools in `templates/security.yml`, the providers pinned in `root.hcl`/`account.hcl` of the Terragrunt repositories with their block in every `.terraform.lock.hcl` (the hashes of `linux_amd64`, `darwin_arm64` and `linux_arm64` from the Registry, each zip checked against its shasum; a block without the hash of a platform is completed), `modules_ref` to the newest release of `terraform-modules` of the same major with the schema copies in `.github/schemas/`; the lower bounds of the module repositories only in the run summary |

A version is proposed when it is a release at least 7 days old and of the
same major; a newer major is only listed. A pull request still open on the
branch is left alone. The
markdownlint image of `pr.yml` (version and digest) is bumped by hand.

It replaces Dependabot in this repository (#12): Dependabot bumped the
generated workflows, not `templates/`. Dependabot security updates stay on.

```bash
gh workflow run deps.yml -f scope=all                  # dry run
GH_TOKEN=$(gh auth token) python3 src/deps.py --dry-run --scope tools --repo iac-azure   # locally
```

## project-sync.yml

The group is the repository's
custom property `group`, read on every run, so a new repository needs nothing:

| `group` | Project |
|---|---|
| `bearclave-infrastructure` | 1 |
| `applications` | 2 |
| `dev-infrastructure` | 3 |
| `bearclave-knowhow` | 4 |
| `soctrine` | 5 |

Archived repositories and repositories without a group are skipped; items
already in a Project stay and nothing is removed. A group with no Project
fails the run. The token: Projects write, issues, pull requests and metadata
read.

```bash
AZURE_CONFIG_DIR=~/.azure-bearclave-matej python3 src/project_sync.py --dry-run
```

## housekeeping.yml

One run for the organisation instead of a caller in every repository
(governance `workflow.md#housekeeping`): in every repository that is not
archived and has issues, branches without a pull request over 30 days and
pull requests without an update over 14 days (`status:blocked` listed apart),
in one issue of that repository (type Debt) that every run updates and that
closes itself once nothing is stale. It deletes nothing.

```bash
GH_TOKEN=$(gh auth token) python3 src/housekeeping.py --repo bearclave/ci --dry-run
```

## bot-gh

For `bot-gh pr create` in a Bearclave IaC repository, push the branch
first. The wrapper reads its `account.hcl` and verifies the module tag
on GitHub using the local gh account before obtaining the App token.
Use `--head` for a branch other than the current one. Wait for the
release job before retrying a missing tag. The shared PR check also
rejects an empty file list after a branch update.

`tools/bot-gh.py` runs `gh` as `bearclave-bot` on the owner's machine, so
that the agents' pull requests are not the owner's own and he can approve
them. The commits stay the owner's and signed: push the branch with git, then
open the pull request through it. It reads the App's key with the current
`az` sign-in (`AZURE_CONFIG_DIR`, default `~/.azure-bearclave-matej`; reader
group `sg-azure-vault-githubbot-readers`), makes a JWT, exchanges it for an
installation token (one hour) and runs `gh` with `GH_TOKEN`. Nothing is
printed.

```bash
ln -sf ~/Repositories/Bearclave.GitHub/bearclave-infrastructure/ci/tools/bot-gh.py ~/.local/bin/bot-gh   # once

git push -u origin feat/my-change
bot-gh pr create --draft --head feat/my-change --title "feat(x): ..." --body-file /tmp/pr.md
```

`pr / check` assigns a pull request of the App to the owner.
