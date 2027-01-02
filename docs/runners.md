# Runners

Where the jobs of the shared workflows run. Two self-hosted runners at home
and GitHub's hosted runners for the rest:

- **the NAS** (`[self-hosted, nas]`, amd64) for the jobs that have to be in
  the home network;
- **the Mac mini** (`[self-hosted, macmini]`, arm64, a Linux VM with two
  runners) for every job that writes nothing, in the repositories of
  `RUNNER_MACMINI`, so that they do not spend the organisation's Actions
  minutes;
- **GitHub** (`ubuntu-24.04`) for everything that writes or deploys, and for
  the repositories that are not on the list.

The runners themselves (VM, image, launcher, GitHub App, hardening) are
described in `bearclave/app-nas`:
[runner.md](https://github.com/bearclave/app-nas/blob/main/docs/runner.md)
(NAS) and
[macmini.md](https://github.com/bearclave/app-nas/blob/main/docs/macmini.md)
(Mac mini).

## What runs where

| Job | Runner | Why |
|---|---|---|
| `terragrunt-home.yml` plan (`plan-shard`) and `apply` of `iac-home` | NAS (`network-runner`) | the router's REST API is in the home network |
| `container.yml` `deploy` of `app-home` | NAS (`deploy-runner`) | the app runs on the NAS |
| `test` of `container-app.yml` (its gate on GitHub) - in a repository of `RUNNER_MACMINI`, every event but a pull request from a fork | Mac mini | lint, type check, tests and build write nothing |
| `select`, `validate`, `plan-shard`, `plan`, `report` of `terragrunt.yml`; `drift` of `terragrunt-drift.yml`; `terraform` and `conventions` of `terraform-modules.yml`; `scan` of `security.yml` - in a repository of `RUNNER_MACMINI`, every event but a pull request from a fork | Mac mini | the long jobs: most of the minutes, of pull requests and of `main` alike |
| `apply`, `destroy / approved`, `verify`, the gates, `release`, `pr / check`, `checks.yml`, `static-web-app.yml`, `container.yml` (but the NAS deploy), `promote.yml`, `destroy-review.yml`, the workflows of `ci` itself | GitHub | they write (an identity in an environment, a label, a tag, an issue), decide what may merge, build images with Docker, or run in a public repository |
| the checks and tests of the own `ci.yml` of a `dev-app-*` repository - when it is in `RUNNER_MACMINI` | Mac mini | lint, type check and tests write nothing; its image job builds with Docker and stays on GitHub |
| Everything of a repository outside `RUNNER_MACMINI` | GitHub | Tier-0, `iac-home`, the public repositories |

## How a job finds its runner

The shared workflow decides; a caller never writes `runs-on`. A job that may
go to the Mac mini carries
[`_fragments/macmini-runner.yml`](../templates/_fragments/macmini-runner.yml)
(`plan-shard` the same condition inline, after `network-runner`):

```text
the repository (owner/name) is in the organisation variable RUNNER_MACMINI
and the run is not a pull request from a fork
  -> ["self-hosted", "macmini"]
otherwise -> ubuntu-24.04
```

`RUNNER_MACMINI` comes from `iac-github` (`runner_macmini` in `account.hcl`),
the same list as the repositories of the runner group `macmini`, so a
repository is never sent where no runner serves it. On the Mac mini a plan
has at most two shares, one per runner.

The one exception is a `dev-app-*` repository (an application before its
first deployment): it calls no shared workflow, so its own `ci.yml` carries
the same condition inline, on the jobs that write nothing.

**A Terragrunt repository joins the list only when it is ready for arm64**:
its `tool-versions.env` has every `NAME_SHA256_ARM64` and its lock files the
`linux_arm64` hashes, both written by the `deps` pull request
([below](#what-a-job-on-a-self-hosted-runner-has)). Without them its jobs on
the Mac mini fail at the tool install or the lock file check.

## What the Mac mini may and may not decide

The Mac mini also runs the owner's AI agent, which controls the VM. So what
runs there is treated as untrusted by everything that writes:

- **The apply checks destroys itself.** Terraform runs through
  `apply-guard.sh` in the apply job: every unit's plan is saved and a delete
  or replace goes through only with the approval the job
  `destroy / approved` found on GitHub (or `allow-destroy`, or the renewal
  of a schedule). The plan job's `has_destroys` and the deleted units of
  `select` no longer decide it ([terragrunt.md](terragrunt.md#apply)).
- **The apply checks its inputs and restores no cache.** The base of the
  deleted units is worked out again on GitHub, and each unit must be gone
  from the commit and a unit of that base. A cache saved on `main` may come
  from the Mac mini, so the apply downloads terragrunt and the providers
  itself.
- **The approval stays on GitHub.** The gates (with the check "Destroys
  approved after the plan") and `destroy / approved` run on GitHub.
- **No job with a write identity.** The jobs on the Mac mini sign in, where
  at all, as the plan identity federated on `pull_request` and `main`; the
  apply identity is federated on the environment of the apply job alone.

What a compromised Mac mini can still do, and is accepted:

| What | Reach |
|---|---|
| Use the plan identities of the listed repositories | read their tenant or subscription; write their own state (Storage Blob Data Contributor, for the lease); in `iac-azure` read the deployment tokens of the static web apps (bearclave/iac-azure#141) |
| Use the read App of `iac-github` (`bearclave-iac-github-read`) | Organization and Repository Administration **write**: GitHub shows rulesets and merge settings to nothing less. It can change rulesets and repository settings. The largest risk; the drift of `iac-github` runs on the Mac mini too, so the organisation's audit log is what shows such a change |
| Fake the result of what it runs | a pull request's plan comment, `security / scan`, the module checks; the owner's review of the diff stays the guard, and the plan of `main` decides nothing alone |
| Fake the report of an apply | the apply comment; the run's own verification is on GitHub |

Never on the Mac mini: Tier-0 (`iac-identity`, `iac-conditional-access`),
whose plan identity reads the whole directory, and `iac-home`, whose
configuration reads the router's password. No public repository.

**The code of a `dev-app-*` repository runs on the Mac mini and no review
follows.** Code of a pull request runs there before its review too, but
reaches `main` only with it; a `dev-app-*` repository is written straight to
`main`. Its checks and tests, npm packages included, run in the container of
one job, with no identity, no secret and no Docker socket, and reach only the
internet. Code that escaped the container would be in the VM, with the reach
of the table above; that is accepted too.

## The rules

- **Two runner groups.** `nas`, visible to `iac-home`, `app-home` and
  `app-nas`; `macmini`, visible to the repositories of `RUNNER_MACMINI`.
  Neither admits public repositories (`iac-github`, `runner-groups`). The
  organisation allows self-hosted runners in exactly the repositories of
  both groups (`iac-github` `docs/manual-steps.md`).
- **Ephemeral.** Each runner registers for one job (a just-in-time
  configuration) in a fresh container and is gone when the job ends.
- **No Docker socket, no secret in the runner.** The key of the GitHub App
  that registers runners stays on the NAS; the Mac mini gets each
  configuration for its own group from the NAS over SSH, so it cannot
  register a runner in `nas`.
- **One job per runner.** The NAS runs one (1 GB, `TG_PARALLELISM=2`), the
  Mac mini two (2.5 GB each of its 6 GB VM, `TG_PARALLELISM=3`). The checks
  and the tests of a `dev-app-*` repository run at once, each on a runner of
  its own. The tests hold theirs for several minutes (178 s in a clean
  container with 4 CPUs and 2.5 GB, 874 MiB at the peak); other jobs
  meanwhile wait for the second one.

## What a job on a self-hosted runner has

The image brings bash, coreutils, curl, jq, git, unzip, openssh-client,
python3 (3.12) and sudo, the same Ubuntu 24.04 as `ubuntu-24.04`. What it
lacks a job installs for the machine's architecture, each checked against a
pinned sha256:

| Tool | Where | Pinned in |
|---|---|---|
| Azure CLI | [`self-hosted-tools.yml`](../templates/_fragments/self-hosted-tools.yml), from Microsoft's apt repository (about a minute) | the fragment, by hand |
| gh, yq | [`self-hosted-cli.yml`](../templates/_fragments/self-hosted-cli.yml) | the fragment, by `deps.yml` |
| Terraform | `setup-terraform` | `tool-versions.env` of the caller |
| Terragrunt, trivy, tflint, terraform-docs | `install-tools.sh` | `tool-versions.env` of the caller, `NAME_SHA256_ARM64` on arm64, by `deps.yml` |
| gitleaks, actionlint, zizmor, shellcheck | `security.yml` | `security.yml`, both architectures, by `deps.yml` |

The lock files carry the `linux_arm64` hashes: terraform checks a provider
from terragrunt's provider cache against the `h1` hashes only, and
`deps.yml` completes a lock that lacks them. The cache keys name the
architecture (`tools-Linux-ARM64-...`). The jobs' network is the internet and
DNS only: the VM rejects their traffic to private addresses.

## When a runner is down

- **The Mac mini** (or the NAS, which issues its configurations): one switch
  moves every job back to GitHub:
  `gh variable set RUNNER_MACMINI --org bearclave --visibility all --body '[]'`
  (by hand, because a pull request of `iac-github` itself would wait for the
  Mac mini). Queued jobs keep waiting: cancel and push again. When the
  outage lasts, a pull request in `iac-github` sets the list empty in code
  too, or its next apply restores it. Back: the list in code again.
- **The NAS**: `iac-home`'s caller drops `network-runner` and `vpn-script`,
  and plan and apply run on GitHub through WireGuard again (peer `ci`).
  `app-home`'s deployments wait until the runner is back.

## Keeping it current

| What | Where | Who |
|---|---|---|
| Runner image (digest), both runners | `app-nas` `deploy/runner/compose.yaml`, `deploy/macmini/compose.yaml` | Dependabot, monthly; the owner deploys it |
| Azure CLI | `templates/_fragments/self-hosted-tools.yml` | by hand |
| gh, yq, the security tools, the arm64 checksums, `linux_arm64` lock hashes | the fragments and `security.yml` here, `tool-versions.env` and the lock files of the callers | `deps.yml`, quarterly |
| Which repositories use the Mac mini | `runner_macmini` in `iac-github` | a pull request there |
