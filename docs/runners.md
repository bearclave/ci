# Runners

Where the jobs of the shared workflows run. GitHub's hosted runners by
default; two self-hosted runners at home:

- **the NAS** (`[self-hosted, nas]`, amd64) for the jobs that have to be in
  the home network;
- **the Mac mini** (`[self-hosted, macmini]`, arm64, a Linux VM) for the
  heavy read-only jobs of pull requests in private repositories, so that
  they do not spend the organisation's Actions minutes.

The runners themselves (VM, image, launcher, GitHub App, hardening) are
described in `bearclave/app-nas`:
[runner.md](https://github.com/bearclave/app-nas/blob/main/docs/runner.md)
(NAS) and
[macmini.md](https://github.com/bearclave/app-nas/blob/main/docs/macmini.md)
(Mac mini).

## What runs where

| Job | Runner | Why |
|---|---|---|
| `terragrunt-home.yml` plan (`plan-shard`) and `apply` of `iac-home` | NAS: `[self-hosted, nas]` (`network-runner`) | the router's REST API is in the home network; without the WireGuard tunnel there is no VPN peer of the runners and no tunnel to come up |
| `container.yml` `deploy` of `app-home` (staging, prod) | NAS: `[self-hosted, nas]` (`deploy-runner`) | the app runs on the NAS; the job reaches it over SSH on the LAN and smoke-tests it through the router's reverse proxy |
| A **pull request** of a repository in `RUNNER_MACMINI`: `validate` and `plan-shard` of `terragrunt.yml`, `terraform` of `terraform-modules.yml` | Mac mini: `[self-hosted, macmini]` | the long jobs (Terraform init, validate, plan, tests): most of the minutes of a pull request |
| Everything else: every job of a push to `main`, a schedule or a manual run (plan, apply, drift, release, publish, deploy), `security`, `pr`, `select`, the plan and apply comments, `destroy`, `verify`, `build`, `gate`, every public repository | GitHub, `ubuntu-24.04` | below |

## How a job finds its runner

The shared workflow decides; a caller never writes `runs-on`. A job that
may go to the Mac mini carries
[`_fragments/pull-request-runner.yml`](../templates/_fragments/pull-request-runner.yml)
(`plan-shard` the same condition inline, after `network-runner`):

```text
event is pull_request
and the repository is private
and its name is in the organisation variable RUNNER_MACMINI (a JSON array)
  -> ["self-hosted", "macmini"]
otherwise -> ubuntu-24.04
```

`RUNNER_MACMINI` is set in `iac-github` from the same list as the
repositories of the runner group `macmini`, so a repository that is not in
the group is never sent there (its job would wait in the queue for a
runner that never comes). A pull request from a fork never goes there
(forks of private repositories are off anyway).

**A repository joins the list only when it is ready for arm64**: its
`tool-versions.env` has every `NAME_SHA256_ARM64` and its lock files the
`linux_arm64` hashes, both written by the `deps` pull request
([below](#what-a-job-on-a-self-hosted-runner-has)). Without them its jobs on
the Mac mini fail at the tool install or the lock file check.

## Why only pull requests, and which repositories

The Mac mini also runs the owner's AI agent, which must not reach an
identity that writes. So only jobs that write nothing go there:

- **Pull request jobs only.** Everything a run of `main` leaves behind feeds
  the apply, which signs in as the identity that writes: `select` names the
  units the apply destroys (`deleted`), the plan's verdict decides whether
  destroys need an approval, and a cache saved on `main` (the tools
  directory, whose binaries `install-tools.sh` takes without a new checksum
  check) is restored by the apply. A pull request's caches are visible to
  that pull request only, and its plan is never applied.
- **No job with a write permission.** The plan comment and `pr / check`
  (labels) write to the pull request; `select`, `destroy` and the gates are
  short and read the API with `gh` (`select` the conventions with `yq`),
  which the bare image lacks. They stay on GitHub. `validate` and
  `plan-shard` sign in, where at all, as the read-only plan identity
  federated on `pull_request`; the apply identity is federated on the
  environment only, which no pull request job has.
- **No Tier-0 repository** (`iac-identity`, `iac-conditional-access`): their
  plan identity reads the whole directory, every application and its
  credentials' metadata, and the state of the identities that write; that
  stays off a machine an agent shares. Their pull requests run on GitHub.
- **Not `iac-home`**: its configuration reads the router's password while it
  is parsed, so its `validate` signs in, and the password writes the router.
  It keeps the NAS for plan and apply and GitHub for the rest.
- **Not `iac-azure`**: its plan identity reads the deployment tokens of the
  static web apps (azurerm reads them on every refresh), and a token
  deploys a website.
- **Not `iac-github`**: its plan signs in as the App
  `bearclave-iac-github-read`, which holds Organization and Repository
  Administration write (GitHub shows rulesets and merge settings to nothing
  less).
- What every plan identity still holds is Storage Blob Data Contributor on
  its own state container (the lease of a lock): a pull request job could
  change that repository's state. The plan of `main`, on GitHub, shows what
  the apply would do with it.
- **No public repository**, ever: the runner group admits private
  repositories only, the workflow checks `repository.private`, and the
  variable lists none.
- **No Docker socket**: builds of images run on GitHub (`container.yml`),
  for the NAS (amd64) as before.

What the Mac mini still decides: the result of the checks it runs and what
the plan comment of a pull request shows, including whether the plan
destroys anything. A compromised Mac mini could hide a destroy there. The
diff stays what the owner approves, and the plan of `main`, on GitHub, is
what the apply goes by.

## The rules

- **Two runner groups.** `nas`, visible to `iac-home`, `app-home` and
  `app-nas`; `macmini`, visible to the repositories of `RUNNER_MACMINI`.
  Neither admits public repositories (`iac-github`, `runner-groups`). The
  organisation allows self-hosted runners in exactly the repositories of
  both groups (`iac-github` `docs/manual-steps.md`). A job of any other
  repository that asks for `nas` or `macmini` finds no runner, waits in the
  queue until GitHub gives up on it, and never runs at home.
- **Ephemeral.** Each runner registers for one job (a just-in-time
  configuration) in a fresh container and is gone when the job ends:
  nothing a job leaves behind reaches the next one.
- **No Docker socket, no secret in the runner.** The job gets a container of
  the official image `ghcr.io/actions/actions-runner`. The key of the GitHub
  App that registers runners stays on the NAS; the Mac mini gets each
  just-in-time configuration for its own group from the NAS over SSH, so a
  compromised Mac mini cannot register a runner in `nas`.
- **One job at a time** on each runner; jobs queue. The NAS gives a job
  1 GB (`TG_PARALLELISM=2`), the Mac mini 3 GB of its 4 GB VM
  (`TG_PARALLELISM=4`, set by its launcher).

## What a job on a self-hosted runner has

The image brings bash, coreutils, curl, jq, git, unzip, openssh-client,
python3 (3.12) and sudo, the same Ubuntu 24.04 as `ubuntu-24.04`; no `gh`,
no `yq`. What it lacks a job installs: the Azure CLI at a pinned version for
the machine's architecture
([`self-hosted-tools.yml`](../templates/_fragments/self-hosted-tools.yml),
about a minute), Terraform (`setup-terraform`), Terragrunt, trivy, tflint and
terraform-docs as on GitHub (`install-tools.sh`). On the Mac mini they are
the arm64 builds: `install-tools.sh` checks them against
`NAME_SHA256_ARM64` of the caller's `tool-versions.env`, which `deps.yml`
adds and keeps current. The lock files carry the `linux_arm64` hashes as
well: terraform checks a provider from terragrunt's provider cache against
the `h1` hashes only, and `deps.yml` completes a lock that lacks them.
The cache keys name the architecture (`tools-Linux-ARM64-...`), so the two
never share a cache. `actions/cache` and artifacts work as on GitHub.

The network position: the NAS's in VLAN trusted (the router's management,
the LAN, the internet; the router's resolver for the internal names); the
Mac mini's jobs the internet only (the VM drops their traffic to private
addresses).

## When a runner is down

- **The Mac mini**: one switch moves every pull request job back to GitHub:
  `gh variable set RUNNER_MACMINI --org bearclave --visibility all --body '[]'`
  (by hand, because a pull request of `iac-github` itself would wait for the
  Mac mini). Queued jobs keep waiting: cancel and push again, or re-run them
  after the switch. When the outage lasts, a pull request in `iac-github`
  sets the list empty in code too, or the next apply there restores it; its
  plan shows the difference until then. Back: the list in code again
  (`iac-github` apply, or the same command with the list).
- **The NAS**: `iac-home`'s caller drops `network-runner` and `vpn-script`,
  and plan and apply run on GitHub through WireGuard again (peer `ci`, kept
  for this). `app-home`'s deployments wait until the runner is back. The Mac
  mini gets no new runner either (its configurations come from the NAS): the
  switch above.

## Keeping it current

| What | Where | Who |
|---|---|---|
| Runner image (digest), both runners | `app-nas` `deploy/runner/compose.yaml`, `deploy/macmini/compose.yaml` | Dependabot (`docker-compose`), monthly; the owner deploys it. GitHub stops giving jobs to a runner 63 days after a newer runner release - well inside the monthly bump |
| Azure CLI | `templates/_fragments/self-hosted-tools.yml` here | by hand, with a tool bump (deps.yml does not read it) |
| arm64 checksums of the tools, `linux_arm64` lock hashes | `tool-versions.env` and the lock files of the callers | `deps.yml`, quarterly, with the bumps |
| Which repositories use the Mac mini | `RUNNER_MACMINI` and the group `macmini` in `iac-github` | a pull request there |
