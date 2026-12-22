# Security

<!-- Standard of bearclave/governance (standards/security.md). In other repositories this is a managed copy - change it in governance. -->

## Secrets

- **No secret in a repository**, ever - not in code, not in a test fixture,
  not in a commented-out line, not in history. gitleaks scans the whole
  history on every pull request (`security / scan`); the push ruleset
  `push-restricted-files` refuses `*.tfstate*`, `.terraform/`, `*.tfvars`, `*.tfvars.json`, `*.pfx`, `*.p12`, `*.pem`, `*.key`, `*.p8`, `*.ppk`, `*.jks`, `*.keystore`, `id_rsa`, `id_ecdsa`, `id_ed25519`, `*.kdbx`, `*.ovpn`, `.env*` and files over 5 MB.
  `*.mobileconfig` is allowed: Intune profiles are configuration, not
  secrets.
- **No secret in GitHub either**, where avoidable. Pipelines sign in to Azure
  by workload identity federation (OIDC) and read what they need from a Key
  Vault (GitHub App keys included). The GitHub secrets are two SSH keys,
  which cannot be federated:
  - `MODULES_DEPLOY_KEY` in the Terragrunt repositories: the private half of
    a read-only deploy key of `terraform-modules`, one key per consuming
    repository, declared in `iac-github` (`deploy_keys` of
    `repositories/terraform-modules`). Rotation: once a year or at once on
    suspicion, by the procedure in `iac-github` `docs/deploy-keys.md` - a new
    key pair, the public key in code, the secret set by the owner, the old
    key removed by the next merge.
  - `DEPLOY_KEY` of an application on the NAS (`app-home`): an **environment**
    secret of `staging` and of `prod`, one key each, whose forced command on
    the NAS deploys that application to that environment and takes only an
    image tag (`app-nas` `docs/runner.md`, with the rotation).
- Identifiers that are not secret (tenant, client and subscription IDs) are
  repository variables, never hard-coded in a workflow.
- A false positive of gitleaks goes into `.gitleaks.toml` with the reason
  and a review date ([pipelines.md](https://github.com/bearclave/governance/blob/main/standards/pipelines.md#checks-and-their-exceptions));
  the step is never switched off.
- A secret that reached a commit is **rotated**, not only removed: history
  is public to everyone with read access.

## Identities

- One identity per pipeline and purpose, least privilege
  ([identities.md](https://github.com/bearclave/governance/blob/main/standards/identities.md)). A pull request and the drift plan as a
  read-only identity federated on `pull_request` and `main`; apply runs as
  the write identity federated **only** on the production environment.
- Federated credentials use the immutable subject with the organisation and
  repository IDs, so a credential cannot pass to a re-created repository.
- Every identity is declared in `iac-identity` (one file per application,
  with its federated credentials and permissions) with a description of what
  it may do, documented in `docs/identities.md` of its repository
  ([identities.md](https://github.com/bearclave/governance/blob/main/standards/identities.md#documented-in-the-repository)) and listed in
  `bearclave/ci` `docs/identities.md`.
- GitHub Apps get the permissions their purpose needs (procedure in
  `iac-github` `docs/setup.md`); an App installed on all repositories with
  write access (such as `claude`) is limited to the repositories it works in.

## Supply chain

- Actions are pinned to a full commit SHA with the version in a comment;
  the organisation allows only GitHub-owned (`actions/*`, `github/*`),
  `azure/*` and `hashicorp/*` actions - not "verified
  creators" (`verified_allowed = false`); everything else is a pinned
  binary.
- Other tools are downloaded as release binaries and checked against a
  sha256 from the repository's `.github/tool-versions.env`, or from
  `security.yml` of `bearclave/ci` for the security tools
  ([toolchain.md](https://github.com/bearclave/governance/blob/main/standards/toolchain.md)).
- Updates come as pull requests the owner approves and merges, only for
  releases at least 7 days old; who opens which is in
  [toolchain.md](https://github.com/bearclave/governance/blob/main/standards/toolchain.md#dependency-updates). Dependabot security
  updates are on in every repository and come at once, whatever the
  schedule.
- Terraform providers are pinned to exact versions and verified by the
  committed `.terraform.lock.hcl`; a bump is a
  `deps` pull request with its plan ([toolchain.md](https://github.com/bearclave/governance/blob/main/standards/toolchain.md)).

## Workflows

- `permissions: contents: read` at the top, more only on the job that needs
  it.
- `persist-credentials: false` on every checkout unless the job pushes.
- No `${{ }}` of untrusted input inside `run:`; pass it through `env:`.
  zizmor and actionlint check this on every pull request.
- No `pull_request_target`; `runs-on: ubuntu-24.04`, set only in the
  shared workflows of `ci`.
- **Self-hosted runners only at home, in two runner groups**
  (`iac-github`), and the organisation allows them in exactly those
  repositories. The jobs that run there are named in `ci`
  (`docs/runners.md`):
  - `nas`, of `iac-home`, `app-home` and `app-nas`: only what needs the home
    network - the plan and apply of `iac-home`, the deployments of
    `app-home`.
  - `macmini`, a VM on the Mac mini, which the owner's agent shares: every
    job that writes nothing (select, validate, plan, drift, the module
    checks, the security scan), of pull requests and of `main`, in the
    repositories of `RUNNER_MACMINI` - every private repository but Tier-0
    and `iac-home`. Accepted with it: the agent reaches the plan identities
    of those repositories, the read App of `iac-github` (Administration
    write) among them, and can fake what runs there.

  The apply, the approval of destroys, the gates, the `pr` check, builds,
  publishing and everything with a write identity stay on GitHub. The apply
  trusts no verdict of a job before it on destroys: terraform runs behind
  `apply-guard.sh` of `ci`, which deletes or replaces only with the
  approval found on GitHub, and the apply restores no cache, since one saved
  on `main` may come from the Mac mini. A runner is ephemeral (one job, a fresh
  container of the official image, registered just in time), has no Docker
  socket and no secret of its own; the key of the GitHub App that registers
  runners stays on the NAS, which also mints the Mac mini's configurations
  for the group `macmini` only. Never on a public repository, never for a
  repository whose branches anyone but the owner and `bearclave-bot` can
  push.
- A job that signs in with a write identity runs in its environment
  (deployment branches `main` only); nothing a pull request runs can reach
  it.
- Every caller, production included, calls `bearclave/ci` at the major tag
  `@v2`. What vouches for it is the `ci` pull request the owner approved and
  the tag ruleset: only the owner and `bearclave-bot` create or move `v*`
  tags in `ci`, and the bot only from the job `release` on `main`.

## Reviews and what GitHub enforces

- Every pull request: one approval of the final diff, review threads
  resolved, the three required checks, signed commits (rulesets in
  `iac-github`); `CODEOWNERS` (`@bearclave/owners`) requests the review.
- An agent runs `/code-review`, and `/security-review` where
  `touches-production=true` ([workflow.md](https://github.com/bearclave/governance/blob/main/standards/workflow.md#review)).
- GitHub Team has no secret scanning, push protection or code scanning for
  private repositories (paid add-ons, not bought): gitleaks on every pull
  request and the push ruleset stand in for them. A public repository (`ci`,
  `terraform-provider-scc`) gets no push ruleset (GitHub applies them to
  private repositories only) and has secret scanning, push protection and
  private vulnerability reporting on (free there), and immutable releases where
  it publishes releases; gitleaks is its guard too.
- The rules a repository's `.claude/settings.json` denies are enforced for
  any session by the owner's hook, keyed on the bearclave remote
  ([agents.md](https://github.com/bearclave/governance/blob/main/standards/agents.md#where-the-instructions-are)).

## Reporting

A weakness found in code or in a managed tenant is a `Security` issue
([issues.md](https://github.com/bearclave/governance/blob/main/standards/issues.md)); one with real exposure is `prio:high` and is
fixed before other work.
